"""Tests for the generated invsqrt circuit (``gen.invsqrt``).

The circuit is designed so that a purely classical integer model
(``gen.invsqrt_model``) predicts every intermediate value bit for bit; the tests
below pin that equivalence down, then check the accuracy contract of the task.
"""

from __future__ import annotations

import math
import random

import pytest

from gen.invsqrt import CircuitPlan, build, coefficient_table, mul_into
from gen.invsqrt_model import (
    MFRAC,
    MAX_X,
    Plan,
    exhaustive_margin,
    leading_zero_pairs,
    m_register,
    mul_window,
    phase_register,
)

CP = CircuitPlan()
EDGE = [1, 2, 3, 4, 5, 8, 15, 16, 17, 255, 256, 4095, 4096, MAX_X - 1, MAX_X]


@pytest.fixture(scope="module")
def plan() -> Plan:
    return Plan(
        addr_bits=CP.addr_bits,
        deg=CP.deg,
        y_frac=CP.y_frac,
        acc_frac=CP.acc_frac,
        phase_bits=CP.phase_bits,
        first_phase_bit=CP.first_phase_bit,
    ).fit().debias()


@pytest.fixture(scope="module")
def circuit():
    return build(CP)


@pytest.fixture(scope="module")
def sim(circuit):
    import kickmix as km

    xs = EDGE + random.Random(1234).sample(range(1, MAX_X + 1), 40)
    simulator = km.Simulator(batch_size=len(xs), debug_print=False)
    simulator.use_same_registers_as(circuit)
    for shot, x in enumerate(xs):
        simulator.write_within_shot("x", shot, x)
    simulator.do(circuit)
    return simulator, xs


def test_normalisation_is_exact():
    for x in (1, 2, 3, 4, 7, 16, 255, 1 << 21, MAX_X):
        s = leading_zero_pairs(x)
        assert 4**s <= x < 4 ** (s + 1)
    for x in range(1, 4000):
        big, s = m_register(x)
        assert big == x * (1 << MFRAC) >> (2 * s)
        assert (1 << MFRAC) <= big < (1 << (MFRAC + 2))


def test_mul_window_is_the_truncated_product():
    """Without a shift the window is exact; with a shift it only loses low terms."""
    rng = random.Random(7)
    for _ in range(200):
        src = rng.randrange(0, 1 << 12)
        mult = rng.randrange(0, 1 << 6)
        assert mul_window(src, mult, 0, 20) == src * mult
        low = rng.randrange(1, 5)
        loss = (src * mult >> low) - mul_window(src, mult, low, 20)
        assert 0 <= loss <= mult.bit_count()


def test_mul_into_matches_mul_window():
    """The quantum multiplier must implement exactly ``mul_window``."""
    import kickmix as km

    src_w, mult_w, low, width = 12, 5, 3, 14
    b = km.CircuitBuilder()
    src = b.create_quantum_register(src_w, "s")
    mult = b.create_quantum_register(mult_w, "v")
    acc = b.create_quantum_register(width, "a")
    mul_into(b, src, mult, acc, low)
    circ = b.finish_circuit()

    rng = random.Random(99)
    cases = [(rng.randrange(1 << src_w), rng.randrange(1 << mult_w)) for _ in range(12)]
    sim = km.Simulator(batch_size=len(cases), debug_print=False)
    sim.use_same_registers_as(circ)
    for shot, (s, v) in enumerate(cases):
        sim.write_within_shot("s", shot, s)
        sim.write_within_shot("v", shot, v)
    sim.do(circ)
    for shot, (s, v) in enumerate(cases):
        assert sim.read_within_shot("a", shot, out=int) == mul_window(s, v, low, width)


def test_coefficient_table_packs_layout_words(plan):
    table, raw, lay = coefficient_table(CP)
    assert len(table) == plan.n_regions
    mask2 = (1 << lay.w2) - 1
    mask1 = (1 << lay.wM) - 1
    for addr in (128, 200, 384, 511):
        word = table[addr]
        assert word & mask2 == int(raw[addr, 2]) & mask2
        assert (word >> lay.w2) & mask1 == (-int(raw[addr, 1])) & mask1
        assert word >> (lay.w2 + lay.wM) == int(raw[addr, 0]) >> 0


def test_circuit_phase_equals_classical_model(sim, plan):
    simulator, xs = sim
    for shot, x in enumerate(xs):
        expected = phase_register(plan, x)
        expected = (expected >> CP.first_phase_bit) << CP.first_phase_bit
        got = float(simulator.read_shot_phase(shot))  # in half turns
        assert got == pytest.approx(2.0 * expected * 2.0**-CP.phase_bits, abs=1e-9)


def test_circuit_meets_task_tolerance(sim):
    simulator, xs = sim
    for shot, x in enumerate(xs):
        exact = 1.0 / math.sqrt(x)
        assert float(simulator.read_shot_phase(shot)) / 2 == pytest.approx(
            exact, rel=2.0**-24
        )


def test_exhaustive_accuracy_and_margin(plan):
    worst, at, margin = exhaustive_margin(plan)
    assert worst < 2.0**-25, (worst, at)
    assert margin > 0.0


def test_circuit_is_clean(circuit):
    """No scratch qubit may be left dirty (the submission requires |0> ancillas)."""
    import kickmix as km
    from score.verify import fuzz_circuit

    sim = km.Simulator(batch_size=4, debug_print=False)
    sim.use_same_registers_as(circuit)
    for shot, x in enumerate([1, 7, 1024, MAX_X]):
        sim.write_within_shot("x", shot, x)
    sim.do(circuit)
    res = fuzz_circuit(
        circuit,
        input_sampler=lambda rng: {"x": rng.randint(1, MAX_X)},
        target_phase_turns=lambda inp: (1.0 / inp["x"]) ** 0.5,
        tolerance_turns=lambda inp: 2.0**-24 / inp["x"] ** 0.5,
        shots=4,
        seed=5,
    )
    assert res.ok, res.first_failure


def test_cost_regression():
    from score.cost import cost_of, invsqrt_cost

    cost = cost_of(build(CP))
    assert cost.num_qubits == 249
    assert cost.toffoli_like == 5014
    assert cost.num_fine_rotations == 35
    c = invsqrt_cost(cost, math.pi * 2.7e-11)
    assert c < 5260.0
