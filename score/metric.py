"""Leaderboard score: geometric mean of ``cost_ref / cost_candidate`` over 3 tasks."""

from __future__ import annotations

import math
from dataclasses import dataclass
from typing import Any

from .cost import BASELINES, dqi_baseline_cost, invsqrt_baseline_cost

TASKS = ("invsqrt", "dqi", "dfthcsos")


@dataclass
class TaskResult:
    task: str
    cost: float | None
    ref: float | None
    detail: dict[str, Any]

    @property
    def ratio(self) -> float | None:
        if self.cost is None or self.ref is None or self.cost <= 0:
            return None
        return self.ref / self.cost


def reference_costs() -> dict[str, float | None]:
    """Reference (baseline) cost per task, from the paper or a local instance."""
    return {
        "invsqrt": invsqrt_baseline_cost() * BASELINES["invsqrt"]["num_qubits"],
        "dqi": dqi_baseline_cost(),
        "dfthcsos": None,
    }


def geometric_mean_ratio(results: list[TaskResult]) -> float | None:
    """Geometric mean over the tasks that have both a candidate and a reference."""
    ratios = [r.ratio for r in results if r.ratio is not None]
    if not ratios:
        return None
    return math.exp(sum(math.log(r) for r in ratios) / len(ratios))


def summarise(results: list[TaskResult]) -> dict[str, Any]:
    gm = geometric_mean_ratio(results)
    return {
        "tasks": {
            r.task: {
                "cost": r.cost,
                "ref": r.ref,
                "ratio": r.ratio,
                **r.detail,
            }
            for r in results
        },
        "geometric_mean_ratio": gm,
        "n_tasks_scored": sum(1 for r in results if r.ratio is not None),
    }
