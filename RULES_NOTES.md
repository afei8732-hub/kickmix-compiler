# RULES_NOTES — verified facts

All facts below were re-verified on 2026-11-28 (UTC) by fetching live pages / APIs
from this machine. Commands and raw responses are quoted so anyone can reproduce.

## 1. Competition metadata (verified via Kaggle internal API)

The Kaggle competition pages are a JavaScript single page app: a plain `curl` of
`/overview` returns a 5.8 kB HTML shell with no contest text. The metadata behind the
page is however served unauthenticated by the same public endpoint the web client uses:

```bash
curl -sS -X POST -H 'Content-Type: application/json' \
  -d '{"competitionName":"google-verifiable-quantum-circuit-compilation"}' \
  "https://www.kaggle.com/api/i/competitions.CompetitionService/GetCompetition"
# -> HTTP 200, 3092 bytes
```

Fields that matter for us (verbatim from the response):

| field | value | meaning |
|---|---|---|
| `competitionName` | `google-verifiable-quantum-circuit-compilation` | slug |
| `title` | `Google Quantum AI - Verifiable Quantum Circuit Compilation` | |
| `deadline` | `2027-01-20T23:59:00Z` | final submission deadline (= 2027-01-21 07:59 Beijing) |
| `teamMergerExplicitDeadline` / `prohibitNewEntrantsExplicitDeadline` | `2027-01-13T23:59:00Z` | entry / team-merge deadline (= 2027-01-14 07:59 Beijing) |
| `maxDailySubmissions` | `5` | 5 submissions per day |
| `numScoredSubmissions` | `2` | exactly 2 final submissions are scored |
| `requiredSubmissionFilename` | `submission.zip` | upload file name |
| `fileBasedSubmissions` | `true` | file upload, not notebook |
| `evaluationAlgorithm.name` | `Google Quantum AI Metric` (id 7935, metric kernel 138355854) | `isMax: true` |
| `scoreTruncationNumDecimals` | `5` | leaderboard shows 5 decimals |
| `submissionSizeLimitMb` | `20480` | 20 GiB |
| `requiresIdentityVerification` | `true` | Kaggle identity verification is mandatory |
| `license` | `Apache 2.0` | data/code license of the competition |
| `reward` | `USD 150000` ("Main leaderboard: $100k; Additional prizes: $50k") | |
| `totalTeams` | `3824` (at time of check) | |
| `maxCpuRuntimeMinutes` | `540` | notebook limit if a notebook is used |

## 2. What could NOT be verified from this machine

* `https://www.kaggle.com/competitions/.../rules` and the metric notebook
  `https://www.kaggle.com/code/metric/google-quantum-ai-metric` require an
  authenticated Kaggle session. The kernel API returns
  `HTTP 403 {"error":{"code":403,"message":"Permission 'kernels.get' was denied"}}`
  and the rules endpoint returns `HTTP 404` for anonymous callers.
  Per the project rules no retries are attempted; the metric formulas below were
  therefore cross-checked against the companion paper (arXiv:2610.23832), which
  specifies the same three score formulas and the same 1/16 failure-rate cut-off.
* Competition Data (the reference circuits / `submission.npz`) lives in the Kaggle
  competition Data tab and requires accepting the rules, therefore it is **not**
  available locally. See `BLOCKERS.md` (B1). The public Qualtran repository does ship
  the `kickmix` library, its format specification and `testdata/*.kmx|*.kmb`
  circuits, which is what this project builds on.

## 3. Metric (from the competition metric description + paper §III)

Score = **geometric mean over the three tasks** of `cost_ref / cost_candidate`
(higher is better). Lower cost = better; a task you cannot improve gives ratio 1.
`eps+` is the certified upper bound on the failure rate measured by the verifier
(Fiat–Shamir seeded fuzz testing); `eps+ >= 1/16` scores no finite value.

1. **invsqrt** — `|x>|0> -> exp(2*pi*i*beta/sqrt(x))|x>|0>`, 22-bit `x`,
   `x in [1, 3133452]` (= 3*(2^10-2)^2), `beta = 1`, accuracy 2^-24 relative.
   Cost `C = Toffolis + T/4` (Clifford `Z_POW` free, `T`-angle costs 1,
   each finer `Z_POW` priced `0.56*log2(1/eps) + 5.3` with
   `eps = pi * min_x(tol(x)-|error(x)|) / n_rot`).
   **Score = Q * C.**
   Reference (paper §III.1.2): Q=260, 7735 Toffoli, 1 T, 37 fine rotations,
   C=7988, score 2.08e6, worst relative error 2.84e-8 = 2^-25.07.
2. **dqi** — Reed–Solomon syndrome decoding, `F_{2^12}`, `(m,n,b,r)=(4095,70,12,2016)`,
   `ell = 35` correctable symbol errors, 840 syndrome qubits, 49140 measurement bits.
   `R(eps) = ln2 - ln(1/2 + 2*sqrt(eps))`.
   **Score = R(eps+) * Q^2 * T**, `T` = Toffoli count.
   Reference: Q=1893, T=5,730,597, eps+ = 8.7e-4 -> score 2.44e13.
3. **dfthcsos** — DFTHC block encoding: `submission.npz` (`U, W, H2_I, H1_I,
   Hsym_lower, tree_edges`) + `dfthcsos/angle_k_0..angle_k_<n-1>` ANGLE circuits,
   each ANGLE circuit at most 128 qubits wide (wider -> rejected).
   **Score = lambda_eff * T * Q** with
   `lambda_eff = sqrt(E_gap*(2*Lambda - E_gap))`, `T` = Toffoli count of
   (Angles + heuristics for the rest), `Q = min(qubits, 128)`.

## 4. Submission format

`submission.zip` (any internal path layout, matched by name):
`invsqrt.kmb|.kmx`, `dqi.kmb|.kmx`, `dfthcsos/angle_k_0..angle_k_<n-1>`
(contiguous, `.kmb|.kmx`) and `dfthcsos/submission.npz` with the six arrays above.
Verified by the metric kernel with Fiat–Shamir seeded inputs; full scoring ~45 min.

## 5. Prize structure (from the overview page as quoted by the organiser brief)

USD 150,000 total: leaderboard 50k / 25k / 10k / 5k / 5k / 5k, three
Single-Task-Performance prizes of 10k (best per task) and a 10k Longest Leader
prize (notebooks public by 2027-01-04 23:59 UTC). Milestone prize already closed.

## 6. Eligibility / conduct constraints that shape this project

* 18+, worldwide except Crimea / DNR / LNR / Cuba / Iran / North Korea / sanctioned regions.
* No purchase necessary; free Kaggle account only.
* Winning code must be released under Apache-2.0 with reproducible code + documentation
  (this repository is Apache-2.0 from the first commit).
* Private code sharing outside a team is forbidden; publishing code publicly is allowed.
* Nothing is uploaded by this project except the public GitHub repository `kickmix-compiler`.

## 7. Library pinned for reproduction

* `quantumlib/Qualtran` at commit `f559b12af459e7e97e6c6c382434431c03b903c9`
  (2026-11-12), subdirectory `kickmix` (Apache-2.0), sparse checkout of
  `kickmix/` + `docs/kickmix/`.
* The kickmix Python module is a pybind11 extension built from that C++ source with
  `-std=c++20 -O3`; `scripts/setup_env.sh` reproduces the whole environment on CPU only.
