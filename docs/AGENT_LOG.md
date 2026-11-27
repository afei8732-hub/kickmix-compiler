# AGENT_LOG — provenance and working rules

This entry was produced by an AI agent (pi, sandboxed to `/root/hackathons/quantum-kickmix`)
between 2026-11-28 and the dates in `PROGRESS.md`. This file records what the agent did
and did not do, so the work can be judged as original work in the sense of the competition
rules.

## Sources used

* Competition pages and the public Kaggle metadata endpoint (`RULES_NOTES.md` §1 quotes
  the requests and the verbatim fields: deadlines, submission limits, metric id, licence).
* The competition paper, arXiv:2610.23832 — the task definitions, the cost formulas, the
  rotation-synthesis price (`0.56*log2(1/eps) + 5.3`) and the reference resource counts.
  Where the paper's numbers are rounded, `score/cost.py` says so in a docstring.
* The kickmix SDK, pinned at upstream commit `f559b12af459e7e97e6c6c382434431c03b903c9`,
  vendored under `vendor/` (git-ignored) and used as a library. Its pybind11 extension is
  built from source by `scripts/setup_env.sh`.

Nothing else was consulted. No other team's submission, notebook or discussion was read
or copied, and no leaderboard probing was done: the tuning target is the *cost model*,
never the public score.

## What the agent did not do

* No account was created, no file was submitted to Kaggle, no personal or identity
  information was entered.
* No paid API, cloud resource or accelerator was used — CPU only, ≤4 of 8 cores for
  builds.
* No secret was printed or committed. The GitHub push token is read at push time from
  `~/.config/gh/hosts.yml` into an environment variable, never echoed.
* Files outside the work directory were not modified.

## Honesty notes

* `BLOCKERS.md` B1/B2 record that the competition Data tab and the metric notebook are
  not reachable from this machine, so the reference costs come from the paper and the
  local scorer is calibrated against those published numbers rather than against the
  grader's own output. The one check that *is* possible — feeding the reference resource
  counts through the candidate cost functions — is automated (`score.cli baselines`,
  `tests/test_score.py`) and reproduces `C = 7988.0` exactly.
* `invsqrt` is the only task whose artifact is generated and verified. The other two are
  blocked on data, not on design; `WRITEUP.md` §6 says what would be done next.
* Every claim in the README/WRITEUP about a circuit is reproducible with the commands in
  `README.md` and pinned by a test in `tests/`.
