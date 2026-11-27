# PROGRESS

| milestone | status | evidence |
|---|---|---|
| M1 rules + env + licence + public repo | done | `RULES_NOTES.md`, `scripts/setup_env.sh`, extension builds, Apache-2.0 visible on GitHub |
| M2 local scorer + verifier + tests | done | `score/{cost,verify,metric,cli}.py`, `tests/test_score.py` (21 passed), `python -m score.cli baselines` |

## M2 evidence — scorer reproduces the published baselines

```
$ .venv/bin/python -m score.cli baselines
invsqrt: C_local = 7988.0 == C_published = 7988.0
         score_local = 2,076,880 vs score_published = 2.08e6  (ratio 0.9985, the paper rounds)
         implied total phase margin recovered from C: 5.36e-11
dqi    : score_local = 2.6178e13  (Q=1893, T=5,730,597, eps+=8.7e-4, R=1.2748)
dfthcsos: reference cost needs the competition data (BLOCKERS.md B1)
$ .venv/bin/python -m pytest
21 passed
```

Baseline ratio 1.0 is produced by feeding the reference resource counts to the same
`invsqrt_cost`/`dqi_cost` functions the candidate pipeline uses:
`cost_ref / cost_ref = 1.0` by construction, and the reference cost itself agrees with
the published numbers to the rounding of the paper — which is the only check available
without the Kaggle metric kernel (`BLOCKERS.md` B2).

The verifier (`score/verify.py`) is validated in both directions: it accepts a correct
measurement-based-uncomputation circuit and rejects (a) a circuit that leaves a scratch
qubit dirty and (b) a circuit with the wrong phase.
