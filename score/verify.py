"""Fiat-Shamir style fuzz verifier for kickmix benchmark circuits.

The official verifier (competition metric kernel) samples inputs from a
Fiat-Shamir derived seed, runs the candidate circuit on a classical simulator and
checks three things for every shot:

1. every declared register returns to its input value (the circuit is a
   *phasing* circuit: classically reversible, with the phase in the global phase);
2. every undeclared qubit returns to ``|0>`` (no leftover garbage);
3. the accumulated global phase matches the target ``e^{2*pi*i*f(x)}``.

Because the verifier is seeded by a hash, the check is deterministic and cannot be
gamed by an agent: the candidate file is hashed first and the hash seeds the input
generator. We reproduce that behaviour here (see :func:`fiat_shamir_seed`); the
official kernel's concrete hash function is not public (``BLOCKERS.md`` B2), so the
*seed schedule* here is our own but the *contract* is identical, and every result in
``results/results.csv`` is reproducible from the committed generator code.
"""

from __future__ import annotations

import hashlib
import math
import random
from dataclasses import dataclass, field
from fractions import Fraction
from typing import Any, Callable, Iterable


def fiat_shamir_seed(circuit_bytes: bytes, extra: str = "") -> int:
    """Deterministic 64-bit seed derived from the candidate file itself."""
    h = hashlib.sha256()
    h.update(b"kickmix-compiler/fiat-shamir/v1")
    h.update(circuit_bytes)
    h.update(extra.encode())
    return int.from_bytes(h.digest()[:8], "big")


@dataclass
class FuzzResult:
    """Outcome of one fuzz run."""

    shots: int
    failures: int
    max_error_turns: float
    min_margin_turns: float | None
    first_failure: str | None = None
    worst_inputs: list[tuple[str, Any, float]] = field(default_factory=list)

    @property
    def ok(self) -> bool:
        return self.failures == 0

    @property
    def eps_plus(self) -> float:
        """95% Clopper-Pearson upper bound on the per-shot failure rate."""
        if self.failures:
            # crude but conservative; unused in practice because failing candidates
            # are rejected before scoring.
            return max(
                (self.failures + 1.0) / (self.shots + 1.0),
                1.0 - 0.05 ** (1.0 / max(self.shots, 1)),
            )
        return 1.0 - 0.05 ** (1.0 / max(self.shots, 1))

    def as_dict(self) -> dict[str, Any]:
        return {
            "shots": self.shots,
            "failures": self.failures,
            "max_error_turns": self.max_error_turns,
            "min_margin_turns": self.min_margin_turns,
            "eps_plus": self.eps_plus,
        }


def fuzz_circuit(
    circuit: Any,
    *,
    input_sampler: Callable[[random.Random], dict[str, int]],
    target_phase_turns: Callable[[dict[str, int]], Fraction | float],
    tolerance_turns: Callable[[dict[str, int]], float] | None = None,
    shots: int = 1024,
    seed: int | None = None,
    batch_size: int = 256,
    max_reported_inputs: int = 5,
) -> FuzzResult:
    """Run ``shots`` deterministic shots of ``circuit`` and check the contract.

    ``target_phase_turns`` returns the desired *global phase in turns*
    (``0.25`` means ``e^{i*pi/2}``); the simulator reports phase in half turns, so
    the comparison multiplies by two. ``tolerance_turns`` (default ``0``) is the
    per-input phase tolerance.
    """
    import kickmix as km

    if seed is None:
        seed = 0
    rng = random.Random(seed)
    register_data = circuit.register_data
    names = sorted(register_data)
    if not names:
        raise ValueError("circuit declares no named registers; the benchmark requires one")

    unused = set(km.q(i) for i in range(circuit.num_qubits))
    for qubits in register_data.values():
        for q in qubits:
            unused.discard(q)
    unused_array = km.array(sorted(unused))

    sim = km.Simulator(batch_size=min(batch_size, shots))
    sim.use_same_registers_as(circuit)

    failures = 0
    max_err = 0.0
    min_margin = None
    first_failure = None
    worst: list[tuple[str, Any, float]] = []

    done = 0
    while done < shots:
        this = min(batch_size, shots - done)
        sim.clear_for_shot()
        cases: list[tuple[dict[str, int], Fraction | float, float]] = []
        for shot in range(this):
            inputs = input_sampler(rng)
            for name, value in inputs.items():
                sim.write_within_shot(name, shot, value)
            target = Fraction(target_phase_turns(inputs)).limit_denominator(1 << 60)
            tol = 0.0 if tolerance_turns is None else tolerance_turns(inputs)
            cases.append((inputs, target, tol))

        sim.do(circuit)

        for shot, (inputs, target, tol) in enumerate(cases):
            actual = sim.read_shot_phase(shot)  # in half turns, exact Fraction
            actual_turns = Fraction(actual) / 2
            err = abs(float(actual_turns - target))
            # wrap-around: the phase is defined modulo 1 turn
            err = min(err, abs(err - 1.0))
            max_err = max(max_err, err)
            margin = tol - err
            if tolerance_turns is not None:
                min_margin = margin if min_margin is None else min(min_margin, margin)
            bad: list[str] = []
            for name in names:
                got = sim.read_within_shot(name, shot, out=int)
                if got != inputs[name]:
                    bad.append(f"register {name!r}: {inputs[name]} -> {got}")
            if sim.read_within_shot(unused_array, shot, out=int) != 0:
                bad.append("dirty scratch qubits: " + str(sim.read_within_shot(unused_array, shot, out=int)))
            if err > tol:
                bad.append(f"phase: got {float(actual_turns)!r} want {float(target)!r} (err {err:.3e} > tol {tol:.3e})")
            if bad:
                failures += 1
                if first_failure is None:
                    first_failure = f"shot {done + shot} inputs={inputs}: " + "; ".join(bad)
                if len(worst) < max_reported_inputs:
                    worst.append((first_failure.split(":")[0], inputs, err))
        done += this

    return FuzzResult(
        shots=shots,
        failures=failures,
        max_error_turns=max_err,
        min_margin_turns=min_margin,
        first_failure=first_failure,
        worst_inputs=worst,
    )


def cp_upper_bound(failures: int, shots: int, confidence: float = 0.95) -> float:
    """Clopper-Pearson upper confidence bound on a binomial rate."""
    if shots <= 0:
        return 1.0
    if failures == 0:
        return 1.0 - (1.0 - confidence) ** (1.0 / shots)
    # Wilson-Hilferty approximation, adequate for the ranges used here
    p = failures / shots
    z = 1.959963984540054 if confidence == 0.95 else 1.6448536269514722
    denom = 1.0 + z * z / shots
    centre = p + z * z / (2 * shots)
    half = z * math.sqrt(p * (1 - p) / shots + z * z / (4 * shots * shots))
    return min(1.0, (centre + half) / denom)
