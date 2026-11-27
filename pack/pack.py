"""Assemble and validate ``submission.zip``.

The grader matches files *by name* inside the archive, so the layout is the whole
contract:

    invsqrt.kmb|kmx
    dqi.kmb|kmx
    dfthcsos/angle_k_0.kmb|kmx ... dfthcsos/angle_k_<n-1>.kmb|kmx   (contiguous)
    dfthcsos/submission.npz   with U, W, H2_I, H1_I, Hsym_lower, tree_edges

This module checks that contract, re-reads every circuit with kickmix (so a corrupt
file fails here rather than in the grader), enforces the 128-qubit width limit on ANGLE
circuits, scores the tasks it has inputs for, and writes the archive plus a JSON report.

Usage::

    python -m pack.pack                       # strict: all three tasks required
    python -m pack.pack --allow-partial       # build with whatever exists, say what is missing
"""

from __future__ import annotations

import argparse
import hashlib
import json
import sys
import zipfile
from pathlib import Path

TASKS = ("invsqrt", "dqi", "dfthcsos")
EXT = (".kmb", ".kmx")
ANGLE_STEM = "angle_k_"
NPZ_ARRAYS = ("U", "W", "H2_I", "H1_I", "Hsym_lower", "tree_edges")
ANGLE_MAX_QUBITS = 128


def _find(directory: Path, stem: str) -> Path | None:
    for ext in EXT:
        path = directory / f"{stem}{ext}"
        if path.is_file():
            return path
    return None


def collect(artifacts: Path) -> dict:
    """Locate the submission payload inside ``artifacts``."""
    dfthc = artifacts / "dfthcsos"
    angles = []
    if dfthc.is_dir():
        i = 0
        while True:
            path = _find(dfthc, f"{ANGLE_STEM}{i}")
            if path is None:
                break
            angles.append(path)
            i += 1
        seen = sorted(
            p.stem[len(ANGLE_STEM):]
            for p in dfthc.iterdir()
            if p.is_file() and p.suffix in EXT and p.stem.startswith(ANGLE_STEM)
        )
        stray = [s for s in seen if not s.isdigit() or int(s) >= i]
        if stray:
            raise SystemExit(
                f"error: {dfthc}/ has unexpected ANGLE files {stray}: the ANGLE "
                f"circuits must be contiguous from 0 to {ANGLE_STEM}{i - 1}"
            )
    npz = dfthc / "submission.npz"
    return {
        "invsqrt": _find(artifacts, "invsqrt"),
        "dqi": _find(artifacts, "dqi"),
        "angles": angles,
        "npz": npz if npz.is_file() else None,
    }


def check_npz(path: Path) -> dict:
    import numpy as np

    with np.load(path) as data:
        missing = [name for name in NPZ_ARRAYS if name not in data]
        if missing:
            raise SystemExit(f"error: {path} is missing arrays {missing}")
        shapes = {name: list(data[name].shape) for name in NPZ_ARRAYS}
        dtypes = {name: str(data[name].dtype) for name in NPZ_ARRAYS}
    for name in ("U", "W", "H2_I", "H1_I"):
        if len(shapes[name]) != 2:
            raise SystemExit(f"error: {name} must be 2-D, got {shapes[name]}")
    return {"arrays": shapes, "dtypes": dtypes}


def inspect_circuit(path: Path, max_qubits: int | None = None) -> dict:
    """Load a circuit with kickmix and summarise it; raises if the file is unusable."""
    import kickmix as km

    from score.cost import cost_of

    try:
        circuit = km.Circuit.from_file(str(path))
        stats = circuit.operation_statistics()
        cost = cost_of(circuit)
        info = {
            "file": path.name,
            "bytes": path.stat().st_size,
            "qubits": circuit.num_qubits,
            "bits": circuit.num_bits,
            "registers": circuit.num_registers,
            "toffoli_like": stats.num_toffoli_like,
            "t_like": stats.num_t_like,
            "instructions": stats.num_instructions,
            "fine_rotations": cost.num_fine_rotations,
        }
    except Exception as exc:  # noqa: BLE001 - any failure means the file is unusable
        raise SystemExit(f"error: {path} is not a readable circuit: {exc}") from exc
    if max_qubits is not None and info["qubits"] > max_qubits:
        raise SystemExit(
            f"error: {path} is {info['qubits']} qubits wide, "
            f"the limit for this task is {max_qubits}"
        )
    return info


def score_tasks(found: dict, eps_phase: float | None, eps_dqi: float | None) -> dict:
    from score.cost import cost_of, dqi_cost, invsqrt_cost, invsqrt_score
    from score.metric import TaskResult, summarise

    results = []
    detail_inv, detail_dqi = {}, {}
    if found["invsqrt"] is not None:
        detail_inv = inspect_circuit(found["invsqrt"])
        if eps_phase is None:
            detail_inv["warning"] = "no phase margin given: cost is a lower bound"
            eps_phase = 0.0
        cost = cost_of(found["invsqrt"])
        results.append(
            TaskResult("invsqrt", invsqrt_score(cost, eps_phase), _ref_invsqrt(),
                       {**detail_inv, "C": invsqrt_cost(cost, eps_phase)})
        )
    if found["dqi"] is not None:
        detail_dqi = inspect_circuit(found["dqi"])
        if eps_dqi is None:
            detail_dqi["warning"] = "no certified eps+ given: task left unscored"
            results.append(TaskResult("dqi", None, _ref_dqi(), detail_dqi))
        else:
            score = dqi_cost(detail_dqi["qubits"], detail_dqi["toffoli_like"],
                             eps_dqi, detail_dqi["t_like"])
            results.append(
                TaskResult("dqi", score, _ref_dqi(), {**detail_dqi, "eps_plus": eps_dqi})
            )
    if found["angles"] or found["npz"] is not None:
        detail = {"angles": [p.name for p in found["angles"]]}
        if found["npz"] is not None:
            detail.update(check_npz(found["npz"]))
        results.append(TaskResult("dfthcsos", None, None, detail))
    return summarise(results)


def _ref_invsqrt() -> float | None:
    from score.metric import reference_costs

    return reference_costs()["invsqrt"]


def _ref_dqi() -> float | None:
    from score.metric import reference_costs

    return reference_costs()["dqi"]


def build_zip(found: dict, out: Path) -> dict:
    """Write the archive deterministically (fixed timestamps, sorted names)."""
    entries: list[tuple[str, Path]] = []
    for task in TASKS:
        if found.get(task) is not None:
            entries.append((f"{task}{found[task].suffix}", found[task]))
    for index, path in enumerate(found["angles"]):
        entries.append((f"dfthcsos/{ANGLE_STEM}{index}{path.suffix}", path))
    if found["npz"] is not None:
        entries.append(("dfthcsos/submission.npz", found["npz"]))
    out.parent.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(out, "w", compression=zipfile.ZIP_DEFLATED) as archive:
        for name, path in sorted(entries):
            info = zipfile.ZipInfo(name, date_time=(2027, 1, 1, 0, 0, 0))
            info.compress_type = zipfile.ZIP_DEFLATED
            info.external_attr = 0o644 << 16
            archive.writestr(info, path.read_bytes())
    digest = hashlib.sha256(out.read_bytes()).hexdigest()
    return {
        "path": str(out),
        "bytes": out.stat().st_size,
        "sha256": digest,
        "entries": [name for name, _ in sorted(entries)],
    }


def verify_zip(path: Path, found: dict) -> None:
    """Re-open the archive and check it contains exactly what we meant to ship."""
    with zipfile.ZipFile(path) as archive:
        names = sorted(archive.namelist())
        bad = [n for n in names if not n.endswith(EXT + ("submission.npz",))]
        if bad:
            raise SystemExit(f"error: unexpected entries in {path}: {bad}")
        if archive.testzip() is not None:
            raise SystemExit(f"error: {path} is corrupted")
    expected = sorted(
        [f"{t}{found[t].suffix}" for t in TASKS if found.get(t) is not None]
        + [f"dfthcsos/{ANGLE_STEM}{i}{p.suffix}" for i, p in enumerate(found["angles"])]
        + (["dfthcsos/submission.npz"] if found["npz"] is not None else [])
    )
    if names != expected:
        raise SystemExit(f"error: {path} entries {names} != expected {expected}")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--artifacts", type=Path, default=Path("out"))
    parser.add_argument("--out", type=Path, default=Path("out/submission.zip"))
    parser.add_argument("--report", type=Path, default=Path("out/submission_report.json"))
    parser.add_argument("--eps-phase", type=float, default=None,
                        help="phase margin (turns) used by the invsqrt score")
    parser.add_argument("--eps-plus", type=float, default=None,
                        help="certified failure bound used by the dqi score")
    parser.add_argument("--allow-partial", action="store_true",
                        help="build the archive even if a task is missing")
    args = parser.parse_args(argv)

    found = collect(args.artifacts)
    missing = [t for t in ("invsqrt", "dqi") if found[t] is None]
    if not found["angles"]:
        missing.append("dfthcsos/angle_k_*")
    if found["npz"] is None:
        missing.append("dfthcsos/submission.npz")

    for path in [found["invsqrt"], found["dqi"]]:
        if path is not None:
            inspect_circuit(path)
    for path in found["angles"]:
        inspect_circuit(path, max_qubits=ANGLE_MAX_QUBITS)

    if missing and not args.allow_partial:
        print("error: submission is incomplete, missing:", ", ".join(missing),
              file=sys.stderr)
        print("hint: the reference artifacts live in the competition Data tab "
              "(see BLOCKERS.md B1 / HUMAN_STEPS.md); use --allow-partial to build "
              "a partial archive for testing.", file=sys.stderr)
        return 2

    report = {
        "artifacts": str(args.artifacts),
        "missing": missing,
        "score": score_tasks(found, args.eps_phase, args.eps_plus),
    }
    if missing:
        report["warning"] = ("partial submission: the grader needs all three tasks, so "
                            "this archive is for local testing only")
    report["zip"] = build_zip(found, args.out)
    verify_zip(args.out, found)
    args.report.parent.mkdir(parents=True, exist_ok=True)
    args.report.write_text(json.dumps(report, indent=2) + "\n")
    scored = report["score"]["n_tasks_scored"]
    gm = report["score"]["geometric_mean_ratio"]
    print(f"wrote {args.out} ({report['zip']['bytes']} bytes, sha256 "
          f"{report['zip']['sha256'][:16]}...)")
    print(f"entries: {', '.join(report['zip']['entries'])}")
    print(f"tasks scored locally: {scored}/3"
          + (f", geometric mean ratio {gm:.3f}" if gm is not None else ""))
    if missing:
        print("missing: " + ", ".join(missing))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
