"""Tests for the submission packer (``pack.pack``)."""

from __future__ import annotations

import json
import zipfile

import numpy as np
import pytest

import kickmix as km
from pack import pack


def _circuit(width: int, path):
    b = km.CircuitBuilder()
    reg = b.create_quantum_register(width, "q")
    b.x(reg[0])
    if width >= 3:  # a real cost so the toy circuit is scorable
        b.ccx(reg[0], reg[1], reg[2])
    b.finish_circuit().to_file(str(path))


@pytest.fixture
def artifacts(tmp_path):
    root = tmp_path / "out"
    (root / "dfthcsos").mkdir(parents=True)
    _circuit(3, root / "invsqrt.kmb")
    _circuit(2, root / "dqi.kmx")
    for index in range(2):
        _circuit(4, root / "dfthcsos" / f"angle_k_{index}.kmb")
    np.savez(
        root / "dfthcsos" / "submission.npz",
        U=np.eye(4), W=np.eye(4), H2_I=np.zeros((4, 4)),
        H1_I=np.zeros((4, 4)), Hsym_lower=np.zeros((4, 4)),
        tree_edges=np.array([[0, 1], [1, 2]]),
    )
    return root


def test_collect_and_round_trip(artifacts, tmp_path):
    found = pack.collect(artifacts)
    assert found["invsqrt"].name == "invsqrt.kmb"
    assert found["dqi"].suffix == ".kmx"
    assert [p.name for p in found["angles"]] == ["angle_k_0.kmb", "angle_k_1.kmb"]
    assert found["npz"] is not None

    out = tmp_path / "submission.zip"
    first = pack.build_zip(found, out)
    pack.verify_zip(out, found)
    assert first["entries"] == [
        "dfthcsos/angle_k_0.kmb",
        "dfthcsos/angle_k_1.kmb",
        "dfthcsos/submission.npz",
        "dqi.kmx",
        "invsqrt.kmb",
    ]
    # deterministic: byte-identical archive on a rebuild
    second = pack.build_zip(found, tmp_path / "again.zip")
    assert second["sha256"] == first["sha256"]
    with zipfile.ZipFile(out) as archive:
        assert archive.read("invsqrt.kmb") == (artifacts / "invsqrt.kmb").read_bytes()


def test_strict_mode_requires_every_task(artifacts, tmp_path):
    (artifacts / "dqi.kmx").unlink()
    report = tmp_path / "report.json"
    code = pack.main(["--artifacts", str(artifacts), "--out", str(tmp_path / "s.zip"),
                      "--report", str(report)])
    assert code == 2
    assert not report.exists()
    assert not (tmp_path / "s.zip").exists()


def test_partial_mode_builds_and_reports_gaps(artifacts, tmp_path):
    (artifacts / "dqi.kmx").unlink()
    out, report = tmp_path / "s.zip", tmp_path / "report.json"
    assert pack.main(["--artifacts", str(artifacts), "--out", str(out),
                      "--report", str(report), "--allow-partial"]) == 0
    data = json.loads(report.read_text())
    assert data["missing"] == ["dqi"]
    assert data["warning"]
    assert data["score"]["n_tasks_scored"] == 1  # invsqrt only (no eps given)
    assert data["score"]["tasks"]["invsqrt"]["cost"] > 0
    assert out.is_file()


def test_angle_names_must_be_contiguous(artifacts, tmp_path):
    _circuit(4, artifacts / "dfthcsos" / "angle_k_3.kmb")
    with pytest.raises(SystemExit, match="contiguous"):
        pack.collect(artifacts)


def test_angle_width_limit(artifacts):
    _circuit(129, artifacts / "dfthcsos" / "angle_k_1.kmb")
    with pytest.raises(SystemExit, match="limit"):
        pack.inspect_circuit(artifacts / "dfthcsos" / "angle_k_1.kmb",
                             max_qubits=pack.ANGLE_MAX_QUBITS)


def test_npz_arrays_are_required(artifacts):
    np.savez(artifacts / "dfthcsos" / "submission.npz", U=np.eye(4), W=np.eye(4))
    with pytest.raises(SystemExit, match="missing arrays"):
        pack.check_npz(artifacts / "dfthcsos" / "submission.npz")


def test_unreadable_circuit_is_rejected(tmp_path):
    bad = tmp_path / "invsqrt.kmb"
    bad.write_text("not a circuit")
    with pytest.raises(SystemExit, match="not a readable circuit"):
        pack.inspect_circuit(bad)


def test_zip_rejects_unknown_entries(artifacts, tmp_path):
    out = tmp_path / "s.zip"
    found = pack.collect(artifacts)
    pack.build_zip(found, out)
    with zipfile.ZipFile(out, "a") as archive:
        archive.writestr("notes.txt", "hello")
    with pytest.raises(SystemExit, match="unexpected entries"):
        pack.verify_zip(out, found)
