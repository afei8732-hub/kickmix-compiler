"""Command line entry point: ``python -m score.cli <command>``.

Commands
--------
cost FILE...            resource counts + per-task cost of each circuit file
score-invsqrt FILE      fuzz-verify an invsqrt candidate, then score it
leaderboard             print the geometric-mean score of the stored candidates
"""

from __future__ import annotations

import argparse
import json
import pathlib
import sys

from .cost import (
    BASELINES,
    cost_of,
    dqi_baseline_cost,
    dqi_cost,
    invsqrt_baseline_cost,
    invsqrt_baseline_margin,
    invsqrt_cost,
    r_factor,
    rotation_synth_cost,
)
from .metric import TaskResult, reference_costs, summarise
from .verify import fuzz_circuit

INVSQRT_MAX_X = 3 * (2**10 - 2) ** 2  # 3_133_452


def cmd_cost(args: argparse.Namespace) -> int:
    rows = []
    for f in args.files:
        c = cost_of(f)
        rows.append(
            c.as_dict()
            | {
                "invsqrt_C_min": invsqrt_cost(c, 1e-12),
                "rotation_cost_at_1e-12": rotation_synth_cost(1e-12),
            }
        )
    print(json.dumps(rows, indent=2))
    return 0


def invsqrt_sampler(seed: int, shots: int):
    import random

    rng = random.Random(seed)
    # bias towards the boundaries and the published worst case (x = 2588411)
    fixed = [1, 2, 3, 4, 5, 8, 9, 15, 16, 17, 2**21, 2**22 - 1, INVSQRT_MAX_X, 2588411]
    pool = [x for x in fixed if x <= INVSQRT_MAX_X]
    queue = list(pool)

    def sampler(r: "random.Random") -> dict[str, int]:
        if queue:
            x = queue.pop(0)
        elif r is rng:  # pragma: no cover - defensive
            x = rng.randint(1, INVSQRT_MAX_X)
        else:
            x = r.randint(1, INVSQRT_MAX_X)
        return {"x": x}

    return sampler


def cmd_score_invsqrt(args: argparse.Namespace) -> int:
    path = pathlib.Path(args.file)
    c = cost_of(path)
    data = path.read_bytes()
    from .verify import fiat_shamir_seed

    seed = fiat_shamir_seed(data, extra=args.extra_seed)
    print(f"# seed={seed} shots={args.shots}", file=sys.stderr)
    import kickmix as km

    res = fuzz_circuit(
        km.Circuit.from_file(str(path)),
        input_sampler=_make_sampler(seed, args.shots),
        target_phase_turns=_target_turns,
        tolerance_turns=_tolerance,
        shots=args.shots,
        seed=seed,
    )
    margin = res.min_margin_turns if res.min_margin_turns is not None else 0.0
    eps_phase = 3.141592653589793 * max(margin, 1e-18)
    cost = invsqrt_cost(c, eps_phase)
    score = c.num_qubits * cost
    ref = BASELINES["invsqrt"]["num_qubits"] * (BASELINES["invsqrt"]["c_published"])
    out = {
        "file": str(path),
        "circuit": c.as_dict(),
        "fuzz": res.as_dict(),
        "first_failure": res.first_failure,
        "phase_margin_turns": margin,
        "C": cost,
        "score": score,
        "ref_score": ref,
        "ratio": ref / score,
    }
    print(json.dumps(out, indent=2))
    return 0 if res.ok else 1


def _target_turns(inputs: dict[str, int]) -> float:
    x = inputs["x"]
    return (1.0 / x) ** 0.5


def _tolerance(inputs: dict[str, int]) -> float:
    """2**-24 relative accuracy on 1/sqrt(x), converted to turns."""
    x = inputs["x"]
    return 2.0**-24 / x**0.5


def _make_sampler(seed: int, shots: int):
    """Deterministic sampler: seeded uniform draws over [1, max_x] + fixed edge cases."""
    import random

    edge = [1, 2, 3, 4, 5, 8, 9, 15, 16, 17, 2**21, 2**22 - 1, INVSQRT_MAX_X, 2588411]
    edge = [x for x in edge if 1 <= x <= INVSQRT_MAX_X]
    pending = list(edge)

    def sampler(rng: "random.Random") -> dict[str, int]:
        if pending:
            return {"x": pending.pop(0)}
        return {"x": rng.randint(1, INVSQRT_MAX_X)}

    return sampler


def cmd_leaderboard(args: argparse.Namespace) -> int:
    refs = reference_costs()
    results: list[TaskResult] = []
    for task, path in (
        ("invsqrt", args.invsqrt),
        ("dqi", args.dqi),
        ("dfthcsos", args.dfthc),
    ):
        if not path:
            results.append(TaskResult(task, None, refs[task], {"status": "not provided"}))
            continue
        c = cost_of(path)
        if task == "invsqrt":
            cost = c.num_qubits * invsqrt_cost(c, args.phase_margin)
        elif task == "dqi":
            cost = dqi_cost(c.num_qubits, c.toffoli_like, args.dqi_eps, c.t_like)
        else:
            cost = args.dfthc_lambda * c.toffoli_like * min(c.num_qubits, 128)
        results.append(TaskResult(task, cost, refs[task], {"circuit": c.as_dict()}))
    print(json.dumps(summarise(results), indent=2))
    return 0


def cmd_baselines(args: argparse.Namespace) -> int:
    """Check that the local scorer reproduces the published reference costs."""
    from .cost import BASELINES

    refs = reference_costs()
    published = {
        "invsqrt": BASELINES["invsqrt"]["score_published"],
        "dqi": dqi_baseline_cost(),
        "dfthcsos": None,  # needs the competition data instance (BLOCKERS.md B1)
    }
    out = {
        "invsqrt": {
            "C_local": invsqrt_baseline_cost(),
            "C_published": BASELINES["invsqrt"]["c_published"],
            "score_local": refs["invsqrt"],
            "score_published": published["invsqrt"],
            "ratio_local_over_published": refs["invsqrt"] / published["invsqrt"],
            "phase_margin_recovered": invsqrt_baseline_margin(),
        },
        "dqi": {
            "score_local": refs["dqi"],
            "Q": BASELINES["dqi"]["num_qubits"],
            "T": BASELINES["dqi"]["toffoli_like"],
            "eps_plus": BASELINES["dqi"]["eps_plus"],
            "R": r_factor(BASELINES["dqi"]["eps_plus"]),
        },
        "dfthcsos": {"status": "reference cost requires the competition data (BLOCKERS.md B1)"},
    }
    print(json.dumps(out, indent=2))
    return 0


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(prog="score.cli", description=__doc__)
    sub = p.add_subparsers(dest="command", required=True)

    c1 = sub.add_parser("cost", help="resource counts of circuit files")
    c1.add_argument("files", nargs="+")
    c1.set_defaults(func=cmd_cost)

    c2 = sub.add_parser("score-invsqrt", help="fuzz + score one invsqrt candidate")
    c2.add_argument("file")
    c2.add_argument("--shots", type=int, default=1024)
    c2.add_argument("--extra-seed", default="")
    c2.set_defaults(func=cmd_score_invsqrt)

    c3 = sub.add_parser("leaderboard", help="geometric-mean score of the candidates")
    c3.add_argument("--invsqrt")
    c3.add_argument("--dqi")
    c3.add_argument("--dfthc")
    c3.add_argument("--phase-margin", type=float, default=1e-12)
    c3.add_argument("--dqi-eps", type=float, default=8.7e-4)
    c3.add_argument("--dfthc-lambda", type=float, default=1.0)
    c3.set_defaults(func=cmd_leaderboard)

    c4 = sub.add_parser("baselines", help="reproduce the published reference costs")
    c4.set_defaults(func=cmd_baselines)

    args = p.parse_args(argv)
    return args.func(args)


if __name__ == "__main__":  # pragma: no cover
    raise SystemExit(main())
