# PROGRESS

| milestone | status | evidence |
|---|---|---|
| M1 rules + env + licence + public repo | in progress | RULES_NOTES.md, scripts/setup_env.sh, Kickmix extension built |

## Best costs (local scorer)

none yet.

## Environment facts

* kickmix pybind11 extension built from Qualtran `f559b12` (99 translation units,
  `-std=c++20 -O3`, 4 jobs, ~4 min wall clock on this host, CPU only).
* No GPU, no paid service, no network access needed at scoring time.
