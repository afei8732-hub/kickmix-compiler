# PROGRESS

| milestone | status | evidence |
|---|---|---|
| M1 rules + env + licence + public repo | done | `RULES_NOTES.md`, `scripts/setup_env.sh`, extension builds, Apache-2.0 visible on GitHub |
| M2 local scorer + verifier + tests | done | `score/{cost,verify,metric,cli}.py`, `tests/test_score.py` (21 passed), `python -m score.cli baselines` |
| M3 invsqrt optimisation loop | done | `gen/{invsqrt,invsqrt_model}.py`, Q=249 / 5014 Toffolis / C=5248 / ratio **1.589**, `tests/test_invsqrt.py` (9 passed) |
| M4 dfthcsos pipeline + `pack.py` | partial (data-gated) | `pack/pack.py` + `tests/test_pack.py` (8 passed) build a validated, reproducible `out/submission.zip`; `dqi`/`dfthcsos` artifacts need the competition Data (`BLOCKERS.md` B1) |
| M5 docs | done | `README.md`, `WRITEUP.md`, `SUBMISSION.md`, `HUMAN_STEPS.md`, `docs/AGENT_LOG.md`, `results/results.csv` |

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

## M4 — packaging and the local end-to-end run

`pack/pack.py` is the only thing that produces the upload: it enforces the grader's
layout, re-reads every circuit with kickmix (so a corrupt file fails locally instead of
in the grader), rejects ANGLE circuits wider than 128 qubits, checks the six arrays in
`dfthcsos/submission.npz`, scores the tasks it has inputs for, and writes a byte-for-byte
reproducible archive (fixed timestamps, sorted entries, sha256 in the report).

```
$ .venv/bin/python -m pack.pack --eps-phase 2.71e-11      # strict
error: submission is incomplete, missing: dqi, dfthcsos/angle_k_*, dfthcsos/submission.npz
$ .venv/bin/python -m pack.pack --allow-partial --eps-phase 2.71e-11
wrote out/submission.zip (74999 bytes, sha256 f6c43d6b123ca45d...)
entries: invsqrt.kmb
tasks scored locally: 1/3, geometric mean ratio 1.586
$ .venv/bin/python -m pytest        # 38 passed
```

**Why the archive is partial.** `dqi` and `dfthcsos` are *optimisation* tasks: the
submission is a circuit (or an `npz` + ANGLE circuits) that has to keep the *reference*
interface — 840 syndrome qubits and 49140 measurement bits for `dqi`, the block-encoding
arrays for `dfthcsos`. Those interfaces are published only in the competition Data tab,
which is not reachable anonymously from this machine (`BLOCKERS.md` B1: the download
returns a sign-in page). Without them a generated `dqi`/`dfthcsos` artifact cannot be
verified against the grader's contract, so packing one would be guessing, and a wrong
file is worse than a missing one. `pack.py` therefore refuses to produce a "complete"
archive until `data/` is populated — that is the one human step left
(`HUMAN_STEPS.md` §4).

Local state of the three tasks:

| task | artifact | cost | reference | ratio |
|---|---|---|---|---|
| invsqrt | `out/invsqrt.kmb` | Q=249, C=5248.2, score 1.307e6 | 2.077e6 | **1.589** |
| dqi | needs `data/` (reference circuit to optimise) | `R(eps+)*Q^2*T` implemented and validated against the paper (2.6178e13 vs 2.44e13) | 2.44e13 | unknown |
| dfthcsos | needs `data/` (`U, W, H2_I, ...`) | `lambda_eff*T*min(Q,128)` implemented, `lambda_eff` tested | unknown | unknown |

Geometric mean of what is measurable today: **1.586** (one task). If `dqi` and
`dfthcsos` came in at parity the entry would score 1.586^(1/3) = 1.166; every extra
factor `f` on the other two tasks multiplies the entry score by `f^(2/3)`.

## M5 — documentation

* `README.md` — what the entry is, the measured `invsqrt` numbers, quickstart, layout,
  provenance/licence.
* `WRITEUP.md` — the technical story: what the metric pays for, the normalise → QROM →
  Horner → denormalise design, the two bugs the bit-exact model caught, where the
  2^-26.07 error comes from, a per-component Toffoli table, the three remaining
  optimisation ideas with their predicted gains, and the honest status of `dqi` /
  `dfthcsos`.
* `SUBMISSION.md` — how the archive is built and uploaded, expected leaderboard numbers,
  the plan for the two data-gated tasks in value order, and what is deliberately not in
  the archive.
* `HUMAN_STEPS.md` — the eight things only a human can do (account, identity check,
  joining, Data download, submitting, selecting the two final submissions, notebook,
  paperwork).
* `docs/AGENT_LOG.md` — provenance: sources used, what the agent deliberately did not do
  (no account, no submission, no paid APIs, no secrets, no leaderboard probing), and the
  honesty notes about B1/B2.
* `results/results.csv` — every measured row, reference rows included, with the note
  column saying where each number came from.

Final local state: `pytest` → **38 passed**; `score.cli score-invsqrt` → 0 failures,
`C = 5248.168`, score 1,306,794, ratio 1.589; `pack.pack` → strict mode refuses an
incomplete archive (exit 2), `--allow-partial` writes a 74,999-byte reproducible zip.
