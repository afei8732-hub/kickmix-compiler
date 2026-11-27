"""Cost model for the three Google Quantum AI / Kaggle benchmark tasks.

The formulas are the ones published for the competition (see ``RULES_NOTES.md`` §3)
and re-derived from the companion paper arXiv:2610.23832 §III:

* invsqrt : ``score = Q * C``,  ``C = Toffolis + T/4``
  where ``T = n_T + sum_i (0.56*log2(1/eps) + 5.3)`` over the ``n_fine``
  non-Clifford ``Z_POW`` rotations, with
  ``eps = pi * min_x(tol(x) - |error(x)|) / n_fine``.
* dqi     : ``score = R(eps+) * Q^2 * T``,  ``R(e) = ln2 - ln(1/2 + 2*sqrt(e))``.
* dfthcsos: ``score = lambda_eff * T * Q``, ``lambda_eff = sqrt(E_gap*(2*Lambda-E_gap))``,
  ``Q = min(qubits, 128)``.

Everything is "lower is better"; the leaderboard score is the geometric mean of
``cost_ref / cost_candidate`` over the three tasks.

Cost accounting conventions used here (and the only places they could differ from
the official metric kernel, which is not publicly fetchable - see ``BLOCKERS.md`` B2):

* a Toffoli-equivalent is a ``CCX``/``CCZ``/``CSWAP`` (``OperationStatistics.num_toffoli_like``);
* a ``T`` is a Clifford-hierarchy-level-3 ``Z_POW`` (``num_t_like``);
* a *fine* rotation is a ``Z_POW`` of level >= 4, i.e. any non-Clifford non-T angle.
"""

from __future__ import annotations

import math
import os
from dataclasses import dataclass, field
from fractions import Fraction
from typing import Any

#: T-gate price of one arbitrary-angle rotation synthesised to accuracy ``eps``
#: (mixed fallback synthesis, arXiv:2610.23832 eq. after (26)).
ROTATION_SYNTH_A = 0.56
ROTATION_SYNTH_B = 5.3

#: invsqrt accuracy contract: 2**-24 relative error.
INVSQRT_TOL = 2.0**-24
#: dqi: a certified failure rate at or above this scores nothing.
DQI_MAX_EPS = 1.0 / 16.0


def rotation_synth_cost(eps: float) -> float:
    """T gates needed for one arbitrary-angle rotation to accuracy ``eps``.

    ``0.56*log2(1/eps) + 5.3``. For ``eps >= 1/2`` the formula would predict less
    than one T gate, so we clamp to 0 (the rotation is dropped, which is only
    legitimate when the caller has that much margin left); this never triggers for
    any candidate in ``results/results.csv``.
    """
    if eps <= 0:
        raise ValueError(f"eps must be > 0, got {eps!r}")
    if eps >= 0.5:
        return 0.0
    return ROTATION_SYNTH_A * math.log2(1.0 / eps) + ROTATION_SYNTH_B


@dataclass(frozen=True)
class CircuitCost:
    """Resource counts of one kickmix circuit."""

    num_qubits: int
    num_bits: int
    toffoli_like: int
    t_like: int
    z_pow_by_level: dict[int, int] = field(default_factory=dict)
    num_instructions: int = 0
    label: str = ""

    @property
    def num_fine_rotations(self) -> int:
        """``Z_POW`` gates that are neither Clifford nor T."""
        return sum(n for lvl, n in self.z_pow_by_level.items() if lvl >= 4)

    @property
    def num_clifford_z_pow(self) -> int:
        return sum(n for lvl, n in self.z_pow_by_level.items() if lvl <= 2)

    def as_dict(self) -> dict[str, Any]:
        return {
            "label": self.label,
            "num_qubits": self.num_qubits,
            "num_bits": self.num_bits,
            "toffoli_like": self.toffoli_like,
            "t_like": self.t_like,
            "num_fine_rotations": self.num_fine_rotations,
            "num_instructions": self.num_instructions,
        }


def cost_from_stats(num_qubits: int, num_bits: int, stats: Any, label: str = "") -> CircuitCost:
    """Build a :class:`CircuitCost` from a ``kickmix.OperationStatistics`` object."""
    levels = stats.z_pow_clifford_hierarchy_counts
    if callable(levels):
        levels = levels()
    levels = dict(levels)
    return CircuitCost(
        num_qubits=int(num_qubits),
        num_bits=int(num_bits),
        toffoli_like=int(stats.num_toffoli_like),
        t_like=int(stats.num_t_like),
        z_pow_by_level={int(k): int(v) for k, v in levels.items()},
        num_instructions=int(stats.num_instructions),
        label=label,
    )


def cost_of(circuit_or_path: Any, label: str = "") -> CircuitCost:
    """Measure a ``kickmix.Circuit`` or a ``.kmx``/``.kmb`` path."""
    import kickmix as km

    if isinstance(circuit_or_path, (str, bytes, os.PathLike)):
        c = km.Circuit.from_file(circuit_or_path)
        label = label or str(circuit_or_path)
    else:
        c = circuit_or_path
    return cost_from_stats(c.num_qubits, c.num_bits, c.operation_statistics(), label=label)


# --------------------------------------------------------------------------------------
# per-task score formulas
# --------------------------------------------------------------------------------------


def invsqrt_cost(cost: CircuitCost, eps_phase: float) -> float:
    """``C = Toffolis + T/4`` with fine rotations priced by their phase-error margin.

    ``eps_phase`` is the *total* remaining phase-error margin (in turns) that is
    split evenly over the ``n_fine`` rotations, i.e. the caller passes
    ``pi * min_x (tol(x) - |error(x)|)`` and this function does the ``/ n_fine``.
    """
    n_fine = cost.num_fine_rotations
    t_total = float(cost.t_like)
    if n_fine:
        r = rotation_synth_cost(eps_phase / n_fine)
        t_total += n_fine * r
    return cost.toffoli_like + t_total / 4.0


def invsqrt_score(cost: CircuitCost, eps_phase: float) -> float:
    """``Q * C`` (lower is better)."""
    return cost.num_qubits * invsqrt_cost(cost, eps_phase)


def r_factor(eps: float) -> float:
    """``R(eps) = ln2 - ln(1/2 + 2*sqrt(eps))`` - DQI repetition overhead."""
    if not 0.0 <= eps < DQI_MAX_EPS:
        raise ValueError(f"eps must be in [0, {DQI_MAX_EPS}), got {eps!r}")
    return math.log(2.0) - math.log(0.5 + 2.0 * math.sqrt(eps))


def dqi_cost(num_qubits: int, toffoli: int, eps_plus: float, t_like: int = 0) -> float:
    """``R(eps+) * Q^2 * T`` (lower is better).

    ``T`` is the Toffoli count; ``T/4`` of T gates is added for completeness because
    a T gate costs a quarter of a Toffoli in this price model.
    """
    t = toffoli + t_like / 4.0
    return r_factor(eps_plus) * float(num_qubits) ** 2 * float(t)


def dfthc_cost(lambda_eff: float, toffoli: int, num_qubits: int, t_like: int = 0) -> float:
    """``lambda_eff * T * min(qubits, 128)`` (lower is better)."""
    width = min(int(num_qubits), 128)
    return lambda_eff * (toffoli + t_like / 4.0) * width


def lambda_eff(e_gap: float, one_norm: float) -> float:
    """``sqrt(E_gap * (2*Lambda - E_gap))``."""
    v = e_gap * (2.0 * one_norm - e_gap)
    if v <= 0:
        raise ValueError(f"non-positive lambda_eff: E_gap={e_gap!r}, Lambda={one_norm!r}")
    return math.sqrt(v)


# --------------------------------------------------------------------------------------
# published reference (baseline) costs
# --------------------------------------------------------------------------------------

#: Reference implementations of the organiser (arXiv:2610.23832 §III.1.2, §III.2.2,
#: §III.3). Used as ``cost_ref`` in the leaderboard ratio. Where a figure was not
#: printed in the paper it is marked ``None`` and this project computes it from the
#: locally reconstructed instance instead (see ``PROGRESS.md``).
BASELINES: dict[str, dict[str, Any]] = {
    "invsqrt": {
        "num_qubits": 260,
        "toffoli_like": 7735,
        "t_like": 1,
        "num_fine_rotations": 37,
        # C = Toffolis + T/4 with 37 rotations priced at 0.56*log2(1/eps)+5.3
        # -> the paper quotes C = 7988, i.e. T_total = 4*(7988-7735) = 1012 = 1 + 37*27.32
        # -> eps_total = 2**-39.3. We recover that margin rather than hard-coding C.
        "c_published": 7988.0,
        "score_published": 2.08e6,
        "worst_relative_error": 2.84e-8,
    },
    "dqi": {
        "num_qubits": 1893,
        "toffoli_like": 5_730_597,
        "eps_plus": 8.7e-4,
    },
    "dfthcsos": {
        "num_qubits": None,  # from the competition data instance
        "toffoli_like": None,
        "lambda_eff": None,
    },
}


def invsqrt_baseline_margin() -> float:
    """Recover the *total* phase-error margin implied by the published ``C = 7988``.

    ``C = 7735 + (1 + 37*(0.56*log2(1/eps)+5.3))/4 = 7988``
    -> ``log2(1/eps) = (4*(7988-7735) - 1 - 37*5.3) / (37*0.56)`` for the
    per-rotation accuracy ``eps``; the return value is ``37*eps`` because
    :func:`invsqrt_cost` splits the total margin evenly over the rotations.
    """
    b = BASELINES["invsqrt"]
    t_total = 4.0 * (b["c_published"] - b["toffoli_like"])
    per = (t_total - b["t_like"]) / b["num_fine_rotations"]
    log2_inv_eps = (per - ROTATION_SYNTH_B) / ROTATION_SYNTH_A
    return b["num_fine_rotations"] * 2.0 ** (-log2_inv_eps)


def invsqrt_baseline_cost() -> float:
    b = BASELINES["invsqrt"]
    cost = CircuitCost(
        num_qubits=b["num_qubits"],
        num_bits=0,
        toffoli_like=b["toffoli_like"],
        t_like=b["t_like"],
        z_pow_by_level={3: b["t_like"], 128: b["num_fine_rotations"]},
    )
    return invsqrt_cost(cost, invsqrt_baseline_margin())


def dqi_baseline_cost() -> float:
    b = BASELINES["dqi"]
    return dqi_cost(b["num_qubits"], b["toffoli_like"], b["eps_plus"])


def phase_error_turns(errors: list[Fraction | float], tolerances: list[float]) -> float:
    """``pi * min_x (tol(x) - |error(x)|)`` in the units used by the metric."""
    if len(errors) != len(tolerances):
        raise ValueError("errors and tolerances must have the same length")
    margin = min(t - abs(float(e)) for e, t in zip(errors, tolerances))
    return math.pi * margin
