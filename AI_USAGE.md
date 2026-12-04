# AI usage

## Tools and what they did

| Tool | Used for |
|---|---|
| **Claude Code** (Anthropic, Claude Opus) | Wrote most of the code in this repo under my direction: the tax engine and its YAML rules, the test-suite generator and the independent oracle, the Gemini client with record/replay, both projects' evaluation harnesses, the 311 injector and detectors, the hybrid pipeline, and first drafts of the result documents. I chose the architecture (rules for arithmetic, LLM for language, rules decide when to ask; rules, then stats, then LLM only on escalated rows), reviewed the code, and checked the numbers. |
| **Gemini 2.5 Flash** (free tier, via `google-genai`) | The LLM *inside* the systems being measured: Project A implementation (b) (computes tax at query time), implementation (c) (compiles rule text to Python once), the plain-language parser; Project B LLM review and PII confirmation. Every call is recorded in `llm_cache/` with latency and token counts, so `python run_all.py` reproduces every number without an API key. |
| Income Tax Department calculator (manual) | Independent check of 30+ test cases (`project_a/tests/official_calculator_checks.csv`). |

## Where the AI was wrong, and how it was caught

**1. Gemini's compiled tax rules had five silent defects (Project A, implementation c).**
The generated module ran without errors and produced plausible numbers, but was rupee-exact on only 171 of 210 cases (the suite at the time; 183/246 on today's extended suite).
The worst: `HP_LOSS_SET_OFF_CAP = 2_000_000`, a home-loan cap of Rs 20 lakh instead of Rs 2 lakh, and a
surcharge "marginal relief" that used an invented `threshold * 1.15` range. **Caught by** the frozen test suite
(expected values from an independent oracle, anchored by hand-worked cases and the official calculator): failures
clustered in the `cap` and surcharge-edge categories, which pointed straight at the faulty code.
Details: `project_a/compiled/REVIEW.md`.

**2. Claude Code's own LLM-response parser silently dropped Gemini's answers (Project B).**
The first LLM-review run reported 0% detection for personal data and for closed-before-created dates, which is
implausible. Reading the recorded raw responses in `llm_cache/b_llm_rows/` showed Gemini often returned a bare JSON
list `[...]` instead of the requested `{"flags": [...]}`; the parser called `.get()` on a list, the exception was
swallowed, and every flag was discarded. **Caught by** sanity-checking an impossible number against the raw cached
output. Fixed in `llm_review._items()`; scores re-computed from the same recorded responses (no new calls).

**3. A prompt written by Claude Code made the LLM dismiss every escalated PII row (Project B pipeline).**
The pipeline first reused the general row-review prompt ("most rows are fine, only flag when confident") to confirm
rows that the statistics had already flagged as possible names. Gemini confirmed **0** names, including
"Spoke with Carlos Kim, building super". The prior in the prompt was wrong for a population where every row is
suspicious. **Caught by** comparing the pipeline's PII recall (69%) with the stand-alone LLM detector (85%) and
printing the dismissed rows. Fixed with a dedicated yes/no prompt; its v2 definition of personal data was written
after seeing v1's misses on the test set, which is disclosed in RESULTS_B.md.

## What I verified myself

- Hand-worked derivations in `project_a/tests/golden_cases.py`, and the official-calculator comparisons.
- The real-data PII candidates the LLM dismissed (all official agency numbers or boilerplate).
- That every number in RESULTS_A.md / RESULTS_B.md is produced by code (`run_all.py`), not typed by hand.
