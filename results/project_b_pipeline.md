3 clean test batches x 2,000 rows; each corrupted once per problem type (2% of rows), plus the clean batch.

| Problem | Caught: rules + stats only | Caught: full hybrid (with LLM) | False alarms on clean rows: without LLM / with LLM |
|---|---|---|---|
| a. Renamed or dropped column | 3/3 (100%) | 3/3 (100%) | 0 / 0 (of 6,000) |
| b. Column type change | 3/3 (100%) | 3/3 (100%) | 0 / 0 (of 6,000) |
| c. Date format switch partway through batch | 3610/3610 (100%) | 3610/3610 (100%) | 0 / 0 (of 6,000) |
| d. Latitude and longitude swapped | 120/120 (100%) | 120/120 (100%) | 0 / 0 (of 6,000) |
| e. Exact duplicates | 120/120 (100%) | 120/120 (100%) | 0 / 0 (of 6,000) |
| f. Near-duplicates | 118/120 (98%) | 118/120 (98%) | 3 / 3 (of 6,000) |
| g. Null spike in one agency's records | 3/3 (100%) | 3/3 (100%) | 0 / 0 (of 6,000) |
| h. Closed date earlier than created date | 120/120 (100%) | 120/120 (100%) | 0 / 0 (of 6,000) |
| i. ZIP code inconsistent with borough | 120/120 (100%) | 120/120 (100%) | 0 / 0 (of 6,000) |
| j. Complaint Type inconsistent with Descriptor | 114/120 (95%) | 114/120 (95%) | 31 / 31 (of 6,000) |
| k. Resolution Description contradicting Status | 119/120 (99%) | 119/120 (99%) | 3 / 3 (of 6,000) |
| l. Personal data in free text | 120/120 (100%) | 102/120 (85%) | 4 / 0 (of 6,000) |

**Rules + stats only:** CPU $0.0036 + LLM $0.00 = **$0.00 per 1M rows**; LLM saw 0.00% of rows (0 calls, 0s); CPU throughput 3,889 rows/s on this laptop.

**Full hybrid:** CPU $0.0019 + LLM $0.27 = **$0.27 per 1M rows**; LLM saw 0.21% of rows (28 calls, 32s); CPU throughput 7,426 rows/s on this laptop.

**LLM on real flagged rows (Sep-Dec 2023, 73,200 rows):** cheap checks nominated 100 rows (88 regex, 12 name-like only); the LLM confirmed **0** as personal data and dismissed 100 (agency hotlines, state-agency numbers, boilerplate). Confirmed examples: none. Cost: 5 calls, $0.0099.