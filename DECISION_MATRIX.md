# Decision matrix

One row per component or check. **Choice** is what ships; **evidence** is the measurement that justifies it
(all numbers regenerate with `python run_all.py`; sources: `results/project_a_tables.md`,
`results/project_b_tables.md`, `results/project_b_pipeline.md`).

## Project A — Income-tax engine

| Component | Choice | Evidence | Why, including the trade-off |
|---|---|---|---|
| Tax computation (both regimes, all deductions, rebate, surcharge, cess, rounding) | **Rule** — YAML per financial year + ~200-line engine | (a) 246/246 rupee-exact, deterministic, 0.3 ms, $0, 100% of lines cite a clause and reconcile. (b) LLM at query time: 10/40 exact; 7–9 different answers in 10 runs of the same input, none correct; 2.5 s; $2.78 per 1,000 | Tax must be exact to the rupee and auditable. The LLM's errors look plausible, so a user can't spot them. |
| Rule authoring for a new year | **Hybrid** — LLM may draft, a person reviews, the oracle suite + official calculator gate release | (c) raw compile: 171/210 (FY24-25, 5 silent bugs incl. a Rs 20 lakh home-loan cap), 174/174 (FY25-26) yet still one silent bug the suite missed; after review 100% | Drafting is cheap ($0.02) and gets the common paths right; rare paths (marginal relief, caps, 80+ slabs) are where it invents heuristics. Review + independent tests are mandatory. For production, the LLM should draft the *YAML diff*, not code, because it's smaller to review. |
| Applying a law change | **Rule** (config file per year) | FY 2025-26 = 6 values in one YAML, no code, 174/174 first run; unknown year raises | Loudest failure mode, fastest change, nothing to re-review except the diff. |
| Plain-language extraction | **LLM** (Gemini Flash, fixed JSON schema, "record only what is stated") | Fully correct on 46/50 (hybrid) vs 18/50 regex-only; ~1.0 s; $0.78 per 1,000; final outcome identical across 10 runs | Hinglish, "65k pm", "twenty lakh", "CTC nahi gross" defeat regex. Determinism risk is contained by the rule layer below. |
| Units, monthly → annual, city → metro, bonus added to gross | **Rule** | Gurgaon/Noida/Bengaluru = non-metro is statutory, not semantic | An LLM's idea of "metro" isn't Sec 10(13A)'s. |
| Whether to ask a clarifying question | **Hybrid** — the rules engine evaluates every plausible value of a missing fact; ask only if the tax changes | Hybrid 46/50 vs "LLM decides everything" 40/50; guessed instead of asking: 3 (both) | Deterministic and minimal: the NCR tenant isn't asked for a city because the HRA exemption is identical either way. Remaining misses: 2 contradictions the LLM didn't surface (fix: extract every salary mention and let a rule compare them), 1 "turning 60 soon". |
| Out-of-scope detection (business income, capital gains, let-out property) | **LLM flag → rule refusal** | 3/3 out-of-scope descriptions refused by the hybrid; regex baseline missed all 3 | Recognising "freelancing" or "sold shares" is language; refusing is policy. |
| Explanation and recommendation | **Rule** (template over the computed, cited lines) | 100% of explanations consistent with the numbers by construction | No number in the text can disagree with the computation. |

## Project B — Data-quality checks

Detection = share of corrupted rows (or batches for a, b, g) caught; FA = false alarms on clean batches.
Cost per 1M rows: rules/stats are CPU time at $0.05/vCPU-hour; LLM is Gemini 2.5 Flash list price, thinking off.

| # | Check | Choice | Evidence (rule / stat / LLM) | Why, including the trade-off |
|---|---|---|---|---|
| a | Renamed or dropped column | **Rule** (schema contract) | 100% / 100% / 67% of batches; 0% FA for all; rule 25M rows/s | Exact, instant, explains itself (names the missing column). The LLM missed a third of renames. Stat fingerprint adds only a "looks like column X" hint. |
| b | Column type change | **Rule** (dtype contract) | 100% / 100% / 100%; 0% FA | All three catch it, the rule costs ~nothing and is deterministic. LLM is $0.84/M rows for no gain. |
| c | Date format switch mid-batch | **Rule** (ISO regex per value) | 100% / 100% / 0% of rows | The LLM did not flag US-format dates at all: it reads them as valid dates. A format contract is a rule by nature. |
| d | Lat/long swapped | **Rule** (NYC bounding box) | 100% / 100% / 100% of rows; 0% FA | Rule is ~940k rows/s and says *which* bound was broken; LLM is $139/M rows and 12 rows/s for the same answer. |
| e | Exact duplicates | **Rule** (row hash) | 100% / 100% / 31% | Duplicates need the whole batch in view; an LLM sees 20 rows at a time and found under a third. |
| f | Near-duplicates | **Rule** (same agency+complaint+descriptor+address within 10 min) | 96% / 60% / 20%; FA 0.03% / 0.05% / 0% | The blocking-key rule beat the learned similarity score and the LLM. Trade-off: real 311 data has 1.2% genuine repeat callers that this rule also surfaces (profile); they are real "double count" risks for dashboards, so we report them as a separate, lower-severity alert. |
| g | Null spike in one agency | **Statistical** (per-agency null rate vs history, z > 5 and +20 pts) | 100% / 100% / 100% of batches; FA **100%** / 0% / **100%** | The deciding number is false alarms: a fixed "50% null" rule fires on every clean batch because some agencies never fill some fields (DOB `location_type` is 100% null). Only the learned baseline knows what is normal per agency. Lifecycle fields (closed date, resolution) are excluded: they are legitimately null while a request is open. |
| h | Closed before created | **Rule** | 100% / 100% / 85%; FA 0% / 1.1% / 0% | Hard logical constraint. The duration-outlier model also flags legitimately long cases (1.1% FA). Real data: 4,313 such rows in 2023. |
| i | ZIP inconsistent with borough | **Rule** (USPS 3-digit prefix table) | 100% / 99.8% / 95%; 0% FA | A fixed, public mapping beats both. The learned P(borough given ZIP) is a good fallback for customers without a reference table. |
| j | Complaint type vs descriptor | **Hybrid: rule AND statistic must agree** | allow-list 98% (FA 1.0%), classifier 97% (FA 0.5%), LLM 45% (FA 0%) | Allow-list alone over-fires on pairs that are new but valid; the classifier alone misses a few. Requiring both keeps ~95% detection. The LLM was precise but missed more than half, at ~$100/M rows. |
| k | Resolution text contradicts status | **Statistical** (P(status given resolution template) from history) | 60% / **99.8%** / 10%; FA 0% / 0.04% / 0% | Resolution texts are templated: the learned template-status table catches almost everything. Keyword rules miss wording variants; the LLM rarely judged "In Progress + 'inspected'" as a contradiction. |
| l | Personal data in free text | **Hybrid: regex (phones/emails, official-contact allow-list) + statistical novel-token candidates → LLM confirms or dismisses each candidate** | Alone: 68% / 100% / 85%. Pipeline on synthetic PII: 100% recall without LLM vs 85% with; false alarms 4 → 0 per 6,000 clean rows. **Real Sep–Dec text: 100 candidates, LLM dismissed all 100 (all verified official numbers/boilerplate) for $0.01** | The cheap checks find candidates; only the LLM can tell "call the Dept of State at (800)…" from a caller's number. Raw regex fires on 3.1% of real rows; the allow-list cuts that to 0.06%; the LLM removes the rest. Trade-off: 15 points of recall on bare call-back numbers. If a missed number is worse than a human review, run stage 4 without the LLM (supported, measured). |
| — | LLM review of every row (rejected) | — | $79–143 per 1M rows, 10–18 rows/s; 0% FA but weaker detection on 9 of 12 types | At 50M rows/day this would be ~$5,000/day and impossible on rate limits. The LLM is kept for the one task where it adds something (names). |
