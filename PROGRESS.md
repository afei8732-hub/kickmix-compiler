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

## M3 — invsqrt: generated circuit, verified, 1.59x better than the reference

Design (all arithmetic is integer/fixed point so the circuit and the classical model
can be compared bit for bit): **normalise** `x` by `4**s` (`s = floor(log4 x)`, so
`m = x/4**s in [1,4)`, materialised by `s`-controlled CSWAPs), **look up** a
per-region quadratic seed in a `2**9`-entry QROM (`m` is exactly representable, so the
QROM address+`v` split loses nothing), **evaluate** `c0 + c1*v + c2*v**2` with a
non-negative Horner form (`t = |c1| - (c2*v)>>13`, `A = c0 - (t*v)>>13`, so no
two's-complement wrap is possible), then **denormalise** `A` into a 40-bit phase
register with `s`-controlled CSWAPs and apply `Z_POW` rotations.

| measurement | value |
|---|---|
| qubits | **249** (reference 260) |
| Toffoli-like | **5014** (reference 7735) |
| T-like / fine rotations | 1 / 35 (reference 1 / 37) |
| cost `C = Toffolis + T/4` | **5248.2** (reference 7988.0) |
| score `Q*C` | **1.307e6** (reference 2.077e6) |
| ratio | **1.589** |
| worst relative phase error (exhaustive over all 3,133,452 inputs) | 2^-26.07 at x=1,032,831 (bar: 2^-24) |
| phase margin left for rotation synthesis | 2.71e-11 turns |

Exhaustive check of the *classical model* over every legal input, plus a bit-exact
circuit/model comparison in `tests/test_invsqrt.py` (`10` tests) and an end-to-end
fuzz of the emitted `.kmb` file:

```
$ .venv/bin/python -m gen.invsqrt --out out/invsqrt.kmb     # -> Q=249, 5014 Toffolis, C=5248.2
$ .venv/bin/python -m score.cli score-invsqrt out/invsqrt.kmb --shots 24
  failures 0, max_error_turns 7.45e-09, min_margin_turns 3.35e-11, score 1.3068e6, ratio 1.589
$ .venv/bin/python -m pytest        # 30 passed
```

Optimisation log (each row is a measured change, `cost_of` on the built circuit):

| change | Q | Toffolis | C | score |
|---|---|---|---|---|
| first working Horner build (`acc_frac=32`, target `t` 24 bits) | 261 | 5230 | 5482 | 1.431e6 |
| drop the `>>2` between `A` and `y` (`acc_frac=28`), narrower coefficients | 249 | 5014 | 5249 | 1.307e6 |
| add per-region de-biasing of `c0` (fixes the truncating multiplier's bias) | 249 | 5014 | 5248 | 1.307e6 |

Two bugs found by the model/circuit comparison and worth recording: (1) the `Z_POW`
kicks were applied *after* the phase register had been un-shifted, which multiplied the
phase by `2**s`; (2) the copy `y -> R` was never undone, which left 29 scratch qubits
dirty and made every fuzz shot fail with `dirty scratch qubits`.
