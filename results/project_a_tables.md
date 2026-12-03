**FY 2024-25**

| Implementation | Rupee-exact | Deterministic (10 runs) | Latency p50 / p95 | Cost per 1,000 requests* | Every line cites a clause / lines reconcile to the tax |
|---|---|---|---|---|---|
| (a) Hand-coded rules | 246/246 (100.0%) | yes (3 inputs x 10: 1 distinct answer each) | 0.35 ms / 0.72 ms | ~$0 (CPU only) | 100.0% / 100.0% |
| (b) LLM at query time | 10/40 (25.0%) | 2024-25-077: 9 distinct / 10 runs (0 correct); 2024-25-089: 7 distinct / 10 runs (0 correct); 2024-25-110: 7 distinct / 10 runs (0 correct) | 2.5 s / 3.1 s | $2.78 | 95.0% / 30.0% |
| (c) LLM-compiled, raw (before review) | 183/246 (74.4%) | yes (3 inputs x 10) | 0.05 ms / 0.08 ms | ~$0 at runtime (one-time compile) | 100.0% / 13.0% |
| (c) LLM-compiled, after review | 246/246 (100.0%) | yes (3 inputs x 10) | 0.06 ms / 0.09 ms | ~$0 at runtime (one-time compile) | 100.0% / 13.0% |

**FY 2025-26**

| Implementation | Rupee-exact | Deterministic (10 runs) | Latency p50 / p95 | Cost per 1,000 requests* | Every line cites a clause / lines reconcile to the tax |
|---|---|---|---|---|---|
| (a) Hand-coded rules | 210/210 (100.0%) | yes (3 inputs x 10: 1 distinct answer each) | 0.24 ms / 0.42 ms | ~$0 (CPU only) | 100.0% / 100.0% |
| (b) LLM at query time | 11/40 (27.5%) | 2025-26-081: 8 distinct / 10 runs (0 correct); 2025-26-093: 7 distinct / 10 runs (0 correct); 2025-26-114: 10 distinct / 10 runs (0 correct) | 2.4 s / 2.9 s | $2.66 | 97.5% / 30.0% |
| (c) LLM-compiled, raw (before review) | 208/210 (99.0%) | yes (3 inputs x 10) | 0.04 ms / 0.09 ms | ~$0 at runtime (one-time compile) | 100.0% / 10.5% |
| (c) LLM-compiled, after review | 210/210 (100.0%) | yes (3 inputs x 10) | 0.05 ms / 0.08 ms | ~$0 at runtime (one-time compile) | 100.0% / 10.5% |

**Task 5 silent-failure probe** — (b) asked FY 2025-26 questions with the *old* FY 2024-25 rule text (i.e. someone forgot to update it): 5/20 correct, 15 wrong answers returned with no error.

| Parser variant | Correct action (compute / clarify / out-of-scope) | Fully correct (fields or right question) | Guessed instead of asking |
|---|---|---|---|
| regex + rules | 35/50 | 18/50 | 4 |
| LLM only | 46/50 | 40/50 | 3 |
| LLM extract + rules decide (hybrid) | 46/50 | 46/50 | 3 |

LLM extraction: p50 latency 1.0 s, $0.78 per 1,000 descriptions (list price). Determinism of final outcome over 10 runs: d01: 1 distinct / 10; d02: 1 distinct / 10; d03: 1 distinct / 10.