# HUMAN_STEPS — what only a human can do

Deadlines are UTC with the Beijing equivalent in brackets.

## 1. Kaggle account + identity verification (needed before scoring anything)
1. Open https://www.kaggle.com and sign in (or create the account). Phone verification
   is required for competition entry.
2. Accept the **identity verification** step when Kaggle asks for it — the competition
   metadata has `requiresIdentityVerification: true`, so submissions are rejected until
   it is done. Budget a day: it can take time to be approved.

## 2. Join the competition (deadline 2027-01-13 23:59 UTC = 2027-01-14 07:59 Beijing)
1. Go to
   https://www.kaggle.com/competitions/google-verifiable-quantum-circuit-compilation/rules
2. Click **Join Competition** / "I Understand and Accept" to accept the rules.
   Team merges are also only possible until this same deadline.

## 3. Optional: Kaggle API token (only needed for scripted submissions)
1. https://www.kaggle.com/settings -> API -> **Create New Token** (downloads
   `kaggle.json`).
2. Put it where the `kaggle` CLI expects it (`~/.kaggle/kaggle.json`, mode 600) and
   never commit it. Then `kaggle competitions submit -c
   google-verifiable-quantum-circuit-compilation -f out/submission.zip -m "..."`.
   Without a token, use the web UI as in step 5.

## 4. Download the competition Data (needed for the dfthcsos and dqi artifacts)
1. On the competition page open the **Data** tab.
2. Download the provided files (reference circuits / `submission.npz`) into
   `/root/hackathons/quantum-kickmix/data/` (create the directory if needed).
   `data/` is gitignored; the files are licensed Apache-2.0 by the competition.
3. Run `python -m pack.validate --data data/` to confirm nothing is missing.

## 5. Submit (max 5 per day, deadline 2027-01-20 23:59 UTC = 2027-01-21 07:59 Beijing)
1. Locally: `bash scripts/make_submission.sh` -> `out/submission.zip` (validated).
2. On the competition page click **Submit Prediction**, drop `out/submission.zip`,
   write a one-line description, click **Submit**. Scoring takes ~45 min.
3. Repeat for other candidates while the daily allowance lasts (5/day).

## 6. Select the two final submissions (before the same deadline)
1. Competition page -> **My Submissions** tab.
2. Tick exactly **2** submissions (the metadata has `numScoredSubmissions: 2`) and
   click **Submit** / "Select for final scoring". Unselected submissions do not count.
   The last selection made before the deadline is what gets scored.

## 7. Longest Leader notebook (optional, deadline 2027-01-04 23:59 UTC)
Publish a public notebook version before that date to be eligible for the
Longest Leader prize.

## 8. Tax / prize paperwork — only if a prize is won
Kaggle will email the winner with a tax form + payment setup. Nothing to do before
then, and no residence/identity data is stored in this repository.
