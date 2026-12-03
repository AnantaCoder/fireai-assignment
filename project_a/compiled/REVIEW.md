# Review of the LLM-compiled rules (implementation c)

`fy2024_25_generated.py` is the raw output of Gemini 2.5 Flash for `rules/text/fy2024_25.md`
(one call: 2,445 input / 5,742 output tokens, 12 s, $0.015 at list price). It is never edited.
`fy2024_25.py` is the reviewed copy that actually runs; every change is marked `# REVIEW FIX`.

## How it was reviewed

1. Ran the raw module against the frozen FY 2024-25 suite: **171/210 rupee-exact (81%)** on the original suite
   (183/246 on the extended suite below), no crashes.
2. Grouped the 39 failures by test category (surcharge edges, deduction caps, random high incomes),
   then read the code paths those categories exercise.
3. Fixed each defect, re-ran the suite after each fix: **210/210** (and 246/246 on the extended suite).

## What the LLM got wrong

| # | Defect in generated code | Effect | Silent? | Caught by |
|---|---|---|---|---|
| 1 | `HP_LOSS_SET_OFF_CAP = 2_000_000` (Rs 20 lakh instead of Rs 2 lakh) | Home-loan interest above Rs 2L deducted in full; old-regime tax too low | **Yes** - plausible numbers, no error | `cap` cases `home_loan_interest=400000`, random profiles with Rs 2.5L interest |
| 2 | Super-senior (80+) slabs missing the 30% band above Rs 10L | All income above Rs 5L taxed at 20% for 80+ taxpayers | **Yes** | random profiles aged 82 with high salary (threshold cases differ by only Rs 1 before rounding) |
| 3 | `apply_marginal_relief()` is a stub that returns its input ("handled by caller") | Dead code that looks like it does the job | - | code reading |
| 4 | Old-regime surcharge relief uses an invented "heuristic range" (`threshold * 1.15`) and assumes zero surcharge at every threshold | Tax too low just above Rs 1Cr / 2Cr / 5Cr | **Yes** | `edge-old` cases at 1Cr+10, 2Cr+10, 5Cr+10 |
| 5 | New regime applies no surcharge marginal relief at all | Tax ~Rs 1.2 lakh too high just above Rs 50L | **Yes** | `edge-new` cases at 50L+5, 50L+10 |

Also noted, left as is (harmless): `p.get(" hra_received", ...)` with a stray leading space falls back to the right key;
floating-point arithmetic instead of exact fractions (no case in the suite is affected after rounding to Rs 10).

## Lessons

- Every defect produced **plausible numbers with no error**: the only defence is an independent test suite.
- The LLM was right about the easy, well-known parts (slabs, 87A, cess, HRA) and wrong about the rare, fiddly parts
  (marginal relief, a cap's order of magnitude, the 80+ table) - exactly where human review time should go.
- Review took ~15 minutes *because* the suite pointed at the failing categories; without it, defects 1, 2, 4 and 5
  would likely have shipped.

## FY 2025-26 (Task 5): recompiled from `rules/text/fy2025_26.md`

- One call: 2,470 in / 6,728 out tokens, 13 s, $0.018. Before recompiling, a FY 2025-26 request raised
  `UnsupportedYear` (loud): compiled modules are keyed by year.
- The raw module passed **174/174** cases of the original FY 2025-26 suite, i.e. the tests said "ship it".
- **Code review still found a silent defect:** surcharge relief was only applied within an arbitrary
  Rs 20 lakh window above each threshold (`total_income <= t_limit + 2000000`). The relief zone above Rs 5 crore
  is ~Rs 30 lakh wide, so incomes of Rs 5.21-5.30 crore were overtaxed by up to Rs 5.6 lakh, with no error.
  A probe against the oracle confirmed 10 wrong points out of 41 between 5Cr and 5.4Cr.
- Fix: relief computed against the threshold of the band the income is in (`# REVIEW FIX 1` in `fy2025_26.py`).
- **The test suite was extended** with points across every relief zone (24 old-regime + 12 new-regime cases per year,
  appended so earlier ids are unchanged). The raw FY 2025-26 module now fails 2 of 210; the reviewed one passes
  210/210, and a dense sweep (every Rs 50,000 up to Rs 40 lakh above each threshold, both years, both regimes)
  shows 0 mismatches.
- Time: recompile to green, ~1.5 minutes wall clock (AI-assisted review), plus writing this log.

**Takeaway:** compiled-code quality varies run to run (5 defects in one compile, 1 in the next), and a green
test suite is necessary but not sufficient. The review must target the rare paths (marginal relief, caps,
age bands) where the generated code invents heuristics.
