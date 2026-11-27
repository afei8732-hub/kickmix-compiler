# kickmix-compiler

An agent-built, **verification-first** entry for
[Google Quantum AI – Verifiable Quantum Circuit Compilation](https://www.kaggle.com/competitions/google-verifiable-quantum-circuit-compilation)
(Kaggle, deadline 2027-01-20 23:59 UTC). The job: compile three quantum subroutines
(`invsqrt`, `dqi`, `dfthcsos`) into kickmix circuits that are as cheap as possible while
staying inside a certified error bound. The leaderboard is the geometric mean of
`cost_reference / cost_candidate` over the three tasks.

Nothing here is tuned against the leaderboard. Every number below is produced by the
local scorer in [`score/`](score) from the artifact in `out/`, and every claim about a
circuit is backed by a test in [`tests/`](tests).

## Status

| task | what | status |
|---|---|---|
| `invsqrt` | phase kickback `|x>|0> -> e^{2*pi*i/sqrt(x)}|x>|0>`, 22-bit `x`, 2^-24 relative accuracy | **generated, verified, 1.59x cheaper than the published reference** |
| `dqi` | Reed–Solomon syndrome decoding over `F_{2^12}`, 840 syndrome qubits | cost model validated against the paper; circuit needs the competition Data (see below) |
| `dfthcsos` | DFTHC block encoding, ANGLE circuits ≤ 128 qubits | cost model validated; instance needs the competition Data |

`invsqrt` result (measured, not estimated):

```
Q = 249 qubits          (reference 260)
   5014 Toffoli-like    (reference 7735)
     35 fine rotations  (reference 37)
C = 5248.2 = Toffolis + T/4        (reference 7988.0)
score = Q * C = 1.307e6            (reference 2.077e6)  ->  ratio 1.589
worst relative phase error 2^-26.07  (bar: 2^-24), checked on all 3,133,452 legal inputs
```

`dqi` and `dfthcsos` are *optimisation* tasks whose artifacts must keep a reference
interface (register layout, `submission.npz` arrays) that is published only in the
competition Data tab. That download is not reachable anonymously
([`BLOCKERS.md`](BLOCKERS.md) B1), so those two artifacts are not in the archive yet;
[`HUMAN_STEPS.md`](HUMAN_STEPS.md) §4 is the one-step fix.

## Quickstart

```bash
bash scripts/setup_env.sh          # uv venv + build the kickmix extension (CPU only, ~4 min)
.venv/bin/python -m pytest         # 38 tests: cost model, verifier, generator, packer

.venv/bin/python -m score.cli baselines            # reproduces the published baselines
.venv/bin/python -m gen.invsqrt --out out/invsqrt.kmb
.venv/bin/python -m score.cli score-invsqrt out/invsqrt.kmb --shots 24
.venv/bin/python -m pack.pack --allow-partial --eps-phase 2.71e-11
```

## How it works

* [`score/cost.py`](score/cost.py) — the three cost functions from the paper, with the
  reference resource counts as constants. Feeding the reference counts back through the
  functions gives `cost_ref / cost_ref = 1.0` and reproduces the published scores to the
  paper's rounding (`invsqrt` 7988.0 = 7988, 2,076,880 vs 2.08e6).
* [`score/verify.py`](score/verify.py) — the Fiat–Shamir fuzz verifier: random inputs,
  shot-by-shot phase readback, illegal/dirty ancilla detection, and a certified bound on
  the failure rate. Validated in both directions (accepts a correct circuit, rejects a
  missing uncompute and a wrong phase).
* [`gen/invsqrt_model.py`](gen/invsqrt_model.py) — the *classical* integer model of the
  circuit: piecewise-quadratic fit of `1/sqrt(m)` on `m ∈ [1,4)`, per-region de-biasing,
  and an `exhaustive_margin()` that sweeps all 3,133,452 legal inputs in about 7 s.
* [`gen/invsqrt.py`](gen/invsqrt.py) — the kickmix generator. It performs the *same*
  integer operations as the model, so the circuit and the model agree bit for bit
  (`tests/test_invsqrt.py`), and the only approximation left is the polynomial fit plus
  the phase truncation, both counted in the margin.
* [`pack/pack.py`](pack/pack.py) — submission layout validation and a reproducible
  `submission.zip` (fixed timestamps, sorted entries, sha256 in the report).

## Repository layout

```
score/   cost model, fuzz verifier, metric, CLI
gen/     invsqrt circuit generator + classical model of it
pack/    submission archive builder/validator
tests/   38 pytest cases
docs, RULES_NOTES.md, PROGRESS.md, WRITEUP.md, SUBMISSION.md, HUMAN_STEPS.md, BLOCKERS.md
```

`vendor/` (the kickmix SDK) and `.venv/` are git-ignored; `scripts/setup_env.sh`
re-creates both from the pinned upstream commit.

## Provenance

The code, the analysis and the write-up were produced by an AI agent working from
public sources (the competition pages and the paper, arXiv:2610.23832), with the
restrictions recorded in [`docs/AGENT_LOG.md`](docs/AGENT_LOG.md). The entry is original
work; it does not copy or re-use other teams' submissions. The upstream kickmix SDK
stays under its own licence in `vendor/`.

Licensed under [Apache-2.0](LICENSE). The competition's own code and data are licensed
Apache-2.0 as well.
