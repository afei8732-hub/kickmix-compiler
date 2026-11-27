"""Tests for the local cost model and the fuzz verifier.

Run with ``.venv/bin/python -m pytest -q`` (needs the built kickmix extension).
"""

from __future__ import annotations

import math
import pathlib
import subprocess
import sys

import pytest

import kickmix as km

from score.cost import (
    BASELINES,
    CircuitCost,
    cost_of,
    dfthc_cost,
    dqi_baseline_cost,
    dqi_cost,
    invsqrt_baseline_cost,
    invsqrt_baseline_margin,
    invsqrt_cost,
    lambda_eff,
    r_factor,
    rotation_synth_cost,
)
from score.verify import cp_upper_bound, fiat_shamir_seed, fuzz_circuit

TESTDATA = pathlib.Path(__file__).resolve().parents[1] / "vendor/Qualtran/kickmix/testdata"


# ----------------------------------------------------------------------------------
# cost model
# ----------------------------------------------------------------------------------


def test_cost_of_inc8_matches_its_hand_count():
    """inc8.kmx increments an 8-bit register: 6 CCX, 17 qubits, 1 classical bit."""
    c = cost_of(TESTDATA / "inc8.kmx")
    assert c.num_qubits == 17
    assert c.toffoli_like == 6
    assert c.num_bits == 1
    assert c.t_like == 0
    assert c.num_fine_rotations == 0


def test_kmb_and_kmx_agree():
    """The binary format must score identically to the text format."""
    a = cost_of(TESTDATA / "big_circuit.kmb")
    b = cost_of(TESTDATA / "big_circuit.kmx")
    assert a.as_dict() | {"label": ""} == b.as_dict() | {"label": ""}
    assert a.toffoli_like == 16756
    assert a.num_qubits == 152


def test_qft_measurement_has_t_and_fine_rotations():
    c = cost_of(TESTDATA / "qft_measurement.kmx")
    assert c.t_like == 3
    assert c.num_fine_rotations == 3
    assert c.num_clifford_z_pow >= 0


def test_rotation_synth_cost_formula():
    assert rotation_synth_cost(0.25) == pytest.approx(0.56 * 2 + 5.3)
    assert rotation_synth_cost(1e-12) > rotation_synth_cost(1e-6)
    with pytest.raises(ValueError):
        rotation_synth_cost(0.0)


def test_invsqrt_cost_reproduces_published_7988():
    """The published reference is C = 7988 at Q = 260, Toffolis = 7735, T = 1, 37 rots."""
    assert invsqrt_baseline_cost() == pytest.approx(7988.0, abs=1e-9)


def test_invsqrt_score_reproduces_published_208e6():
    score = BASELINES["invsqrt"]["num_qubits"] * invsqrt_baseline_cost()
    assert score == pytest.approx(2.08e6, rel=0.005)


def test_invsqrt_cost_edge_cases():
    no_rot = CircuitCost(num_qubits=10, num_bits=0, toffoli_like=100, t_like=4, z_pow_by_level={})
    assert invsqrt_cost(no_rot, 1e-9) == pytest.approx(100 + 4 / 4)
    with_rot = CircuitCost(
        num_qubits=10, num_bits=0, toffoli_like=100, t_like=0, z_pow_by_level={3: 0, 128: 2}
    )
    per = rotation_synth_cost(1e-9 / 2)
    assert invsqrt_cost(with_rot, 1e-9) == pytest.approx(100 + 2 * per / 4)


def test_r_factor_endpoints():
    # eps -> 0 gives R = ln2 - ln(1/2) = 2*ln2 (two repetitions needed)
    assert r_factor(0.0) == pytest.approx(2 * math.log(2))
    assert r_factor(0.01) == pytest.approx(math.log(2) - math.log(0.5 + 2 * 0.1))
    assert r_factor(0.01) < r_factor(0.0)
    with pytest.raises(ValueError):
        r_factor(1 / 16)


def test_dqi_score_matches_formula_and_baseline_magnitude():
    b = BASELINES["dqi"]
    expect = r_factor(b["eps_plus"]) * b["num_qubits"] ** 2 * b["toffoli_like"]
    assert dqi_baseline_cost() == pytest.approx(expect)
    assert 2.0e13 < dqi_baseline_cost() < 3.0e13


def test_dqi_quadratic_in_qubits_and_linear_in_toffoli():
    base = dqi_cost(1000, 10_000, 1e-4)
    assert dqi_cost(2000, 10_000, 1e-4) == pytest.approx(4 * base)
    assert dqi_cost(1000, 20_000, 1e-4) == pytest.approx(2 * base)
    # trading accuracy for cost: a larger eps+ must be cheaper
    assert dqi_cost(1000, 10_000, 10e-4) < base


def test_dfthc_caps_width_at_128():
    a = dfthc_cost(1.5, 10_000, 128)
    b = dfthc_cost(1.5, 10_000, 4096)
    assert a == b == pytest.approx(1.5 * 10_000 * 128)


def test_lambda_eff_formula():
    assert lambda_eff(0.5, 10.0) == pytest.approx(math.sqrt(0.5 * 19.5))
    with pytest.raises(ValueError):
        lambda_eff(1.0, 0.4)


# ----------------------------------------------------------------------------------
# seed + statistics helpers
# ----------------------------------------------------------------------------------


def test_fiat_shamir_seed_is_deterministic_and_input_dependent():
    s1 = fiat_shamir_seed(b"circuit a")
    assert s1 == fiat_shamir_seed(b"circuit a")
    assert s1 != fiat_shamir_seed(b"circuit b")
    assert s1 != fiat_shamir_seed(b"circuit a", "extra")
    assert 0 <= s1 < 2**64


def test_cp_upper_bound_zero_failures():
    assert cp_upper_bound(0, 1000) == pytest.approx(1 - 0.05 ** (1 / 1000))
    assert cp_upper_bound(0, 10_000) < cp_upper_bound(0, 1_000)
    assert cp_upper_bound(5, 1000) > 0.005


# ----------------------------------------------------------------------------------
# verifier: positive and negative cases
# ----------------------------------------------------------------------------------


def _and_phase_circuit(broken: bool = False, wrong_phase: bool = False) -> km.Circuit:
    """Phases by 1/2 turn (pi) iff x[0] and x[1] are both set."""
    b = km.CircuitBuilder()
    x = b.create_quantum_register(4, "x")
    t = b.alloc_qubits(1)[0]
    b.init_and(x[0], x[1], t)
    b.z_pow(t, 0.5 if wrong_phase else 1.0)  # exponent is in half turns: 1.0 == Z
    if not broken:
        b.del_and(x[0], x[1], t)
    b.free(t)
    return b.finish_circuit()


def _and_phase_target(inputs: dict[str, int]) -> float:
    x = inputs["x"]
    return 0.5 if (x & 1) and ((x >> 1) & 1) else 0.0


def test_fuzz_accepts_correct_circuit():
    res = fuzz_circuit(
        _and_phase_circuit(),
        input_sampler=lambda rng: {"x": rng.randrange(16)},
        target_phase_turns=_and_phase_target,
        shots=64,
        seed=7,
    )
    assert res.ok, res.first_failure
    assert res.max_error_turns == 0.0


def test_fuzz_detects_missing_uncompute():
    res = fuzz_circuit(
        _and_phase_circuit(broken=True),
        input_sampler=lambda rng: {"x": rng.randrange(16)},
        target_phase_turns=_and_phase_target,
        shots=32,
        seed=7,
    )
    assert not res.ok
    assert res.failures > 0
    assert "dirty" in (res.first_failure or "")


def test_fuzz_detects_wrong_phase():
    res = fuzz_circuit(
        _and_phase_circuit(wrong_phase=True),
        input_sampler=lambda rng: {"x": rng.randrange(16)},
        target_phase_turns=_and_phase_target,
        shots=32,
        seed=7,
    )
    assert not res.ok
    assert "phase" in (res.first_failure or "")


def test_fuzz_requires_named_register():
    c = km.Circuit("X q0")
    with pytest.raises(ValueError):
        fuzz_circuit(c, input_sampler=lambda rng: {}, target_phase_turns=lambda i: 0.0, shots=1)


def test_fuzz_reports_eps_bound():
    res = fuzz_circuit(
        _and_phase_circuit(),
        input_sampler=lambda rng: {"x": rng.randrange(16)},
        target_phase_turns=_and_phase_target,
        shots=256,
        seed=3,
    )
    assert res.ok
    assert 0 < res.eps_plus < 1 / 16


# ----------------------------------------------------------------------------------
# library sanity (the extension actually simulates)
# ----------------------------------------------------------------------------------


def test_kickmix_extension_is_built():
    c = km.Circuit("CCX q0 q1 q2\nZ_POW q2 0.25")
    s = c.operation_statistics()
    assert s.num_toffoli_like == 1
    assert s.num_t_like == 1


def test_cli_help_runs():
    """The scoring CLI must be importable as a module."""
    out = subprocess.run(
        [sys.executable, "-m", "score.cli", "--help"], capture_output=True, text=True
    )
    assert out.returncode == 0, out.stderr
    assert "invsqrt" in out.stdout
