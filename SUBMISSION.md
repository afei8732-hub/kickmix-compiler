# SUBMISSION — what to upload and what it is worth

## The archive

`submission.zip` is built only by `pack/pack.py`, which validates the grader's layout
before writing it:

```bash
.venv/bin/python -m gen.invsqrt --out out/invsqrt.kmb          # 1. generate
.venv/bin/python -m score.cli score-invsqrt out/invsqrt.kmb --shots 24   # 2. verify
.venv/bin/python -m pack.pack --allow-partial --eps-phase 2.71e-11       # 3. pack
```

Contents today (partial, see below):

```
invsqrt.kmb        868,914 bytes   Q=249, 5014 Toffoli-like, 35 fine rotations
```

`out/submission.zip`: 74,999 bytes, sha256 recorded in `out/submission_report.json`.
The archive is byte-for-byte reproducible (fixed timestamps, sorted entries).

## Expected leaderboard numbers

| task | candidate cost | reference cost | ratio |
|---|---|---|---|
| invsqrt | `Q*C = 249 * 5248.2 = 1.307e6` | 260 * 7988.0 = 2.077e6 | **1.589** |
| dqi | — (needs `data/`, `BLOCKERS.md` B1) | 2.44e13 | — |
| dfthcsos | — (needs `data/`, `BLOCKERS.md` B1) | — | — |

Leaderboard score = geometric mean of the three ratios. With only `invsqrt` shipped the
archive does not score, because the grader needs all three tasks. That is a *data*
problem, not a circuit problem: `HUMAN_STEPS.md` §4 (download the competition Data into
`data/`) unblocks both remaining tasks, since they are optimisation tasks over the
reference instances shipped there.

The plan once `data/` is populated, in order of value per hour:

1. `dfthcsos`: fill the `npz` straight from the reference (`U, W, H2_I, H1_I,
   Hsym_lower, tree_edges`), synthesise `angle_k_*`, then minimise the Toffoli count of
   the angle circuits under the hard 128-qubit cap (`score = lambda_eff*T*min(Q,128)`,
   so qubits are free up to 128 and Toffolis are not).
2. `dqi`: re-synthesise the decoder's expensive rotations and QROMs. `Q^2` in the score
   means one saved qubit is worth two saved Toffolis per unit of `T`; the reference is
   Toffoli-dominated (5,730,597 of them), so a divisor on `T` is the main lever.
3. `invsqrt`: the barrel-shifter rewrite sketched in `WRITEUP.md` §4 (+5 % on the task,
   worth +1.7 % on the entry score), then Booth recoding in the multiplier.

## Uploading (a human must do this; 5 submissions/day, 2 are scored)

1. Kaggle → the competition → *Submit Predictions* / *Upload* → `submission.zip`.
2. Wait for the metric kernel (the full score takes ~45 min per the rules notes).
3. Record the score in `results/results.csv` next to the local prediction. If local and
   leaderboard disagree, the local scorer's missing piece is the metric kernel
   (`BLOCKERS.md` B2) — the ratio between them is the correction factor to apply.
4. Keep a note of which of the ≤5 daily submissions is which: only 2 are finally scored,
   and both must be selected before **2027-01-20 23:59 UTC**.

## What is *not* in the archive, and why

* `dqi.kmb` — the reference circuit lives in the competition Data. Generating a decoder
  from scratch would have to guess the 840-qubit / 49140-bit interface that the grader
  matches on; a file with the wrong register layout is rejected outright, so shipping one
  would only lose the other two tasks' worth of attempts.
* `dfthcsos/*` — the six arrays are instance data, not something that can be
  reconstructed from the paper.

Both gaps are recorded in `BLOCKERS.md` with the exact endpoint that fails
(`/competitions/.../data` → sign-in) and the one-step fix in `HUMAN_STEPS.md` §4.
