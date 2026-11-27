# BLOCKERS

Verbatim errors, in the order they were hit. Per project rules a path that fails
twice is abandoned here and work continues elsewhere.

## B1 — Kaggle competition Data (reference circuits, `submission.npz`) is not reachable anonymously

```
$ curl -sS -X POST -H 'Content-Type: application/json' \
    -d '{"competitionName":"google-verifiable-quantum-circuit-compilation"}' \
    "https://www.kaggle.com/api/i/competitions.CompetitionService/GetCompetitionRules"
HTTP 404 (Kaggle SPA "Your Home for Data Science" shell, 5370 bytes)
```

The Data tab (and therefore the official reference `invsqrt`/`dqi` circuits and
`dfthcsos/submission.npz`) requires an authenticated session that has accepted the
competition rules. Consequence and mitigation:

* Baselines are taken from the companion paper (arXiv:2610.23832 §III), which states
  them explicitly: invsqrt `Q=260, Toffolis=7735, T=1, n_fine_rot=37, C=7988`; dqi
  `Q=1893, T=5,730,597, eps+=8.7e-4`; dfthcsos `lambda_eff*T*Q` with the arrays in
  `submission.npz`.
* `score/` implements the cost formulas and is validated against those published
  numbers plus the public `kickmix/testdata/*.kmx` circuits.
* `dfthcsos` and `dqi` cannot be *fully* regenerated as submit-ready artifacts without
  their input data; this project ships the generators/cost models and records honestly
  which tasks have a verified circuit and which do not (`PROGRESS.md`).
* A human must download the Data tab files into `data/` after accepting the rules;
  see `HUMAN_STEPS.md` step 4.

## B2 — metric notebook source is not fetchable anonymously

```
$ curl -sS -X POST -H 'Content-Type: application/json' \
    -d '{"ownerSlug":"metric","kernelSlug":"google-quantum-ai-metric"}' \
    "https://www.kaggle.com/api/i/kernels.KernelsService/GetKernel"
HTTP 403
{"error":{"code":403,"message":"Permission \u0027kernels.get\u0027 was denied","status":"PERMISSION_DENIED"}}
```

No retry (project rule for 401/403). The metric was instead reconstructed from the
competition's published metric description as quoted in the organiser brief and
cross-checked line by line against arXiv:2610.23832 §III (invsqrt `Q*C` with
`C=Toffolis+T/4`, dqi `R(eps+)*Q^2*T` with `R(eps)=ln2-ln(1/2+2*sqrt(eps))`,
dfthcsos `lambda_eff*T*Q`, `min{qubits,128}` cap, `eps+>=1/16` -> no finite score).
Where the exact metric implementation could differ from the paper, this is flagged in
`score/cost.py` docstrings so a mismatch is easy to locate later.

## B3 — README badge/licence visibility is not verifiable from here

`gh api repos/afei8732-hub/kickmix-compiler/license` is used instead of the web UI;
if the GitHub licence detector has not run yet it reports `null` for a few minutes.
Not a functional problem.
