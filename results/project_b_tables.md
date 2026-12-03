10 test batches x 2,000 rows from Sep-Dec 2023, row-level corruption rate 2%. Statistical detectors learned from Jan-Aug 2023.

| Problem | Family | Detection | False alarm (clean) | Cost / 1M rows | Throughput (rows/s) | Explains (0-3) |
|---|---|---|---|---|---|---|
| a. Renamed or dropped column | rule | 100.0% of batches | 0.0% | $0.0000 | 24,411,083 | 3.0 |
| a. Renamed or dropped column | stat | 100.0% of batches | 0.0% | $0.0000 | 3,379,434 | 2.0 |
| a. Renamed or dropped column | llm | 66.7% of batches | 0.0% | $0.82 | 1,440 | 3.0 |
| b. Column type change | rule | 100.0% of batches | 0.0% | $0.0000 | 1,830,111 | 3.0 |
| b. Column type change | stat | 100.0% of batches | 0.0% | $0.0006 | 21,999 | 3.0 |
| b. Column type change | llm | 100.0% of batches | 0.0% | $0.84 | 1,361 | 3.0 |
| c. Date format switch partway through batch | rule | 100.0% of rows | 0.0% | $0.0001 | 194,360 | 3.0 |
| c. Date format switch partway through batch | stat | 100.0% of rows | 0.0% | $0.0003 | 40,698 | 3.0 |
| c. Date format switch partway through batch | llm | 0.0% of rows | 0.0% | $78.61 | 18 | – |
| d. Latitude and longitude swapped | rule | 100.0% of rows | 0.0% | $0.0000 | 627,982 | 3.0 |
| d. Latitude and longitude swapped | stat | 100.0% of rows | 0.0% | $0.0001 | 154,243 | 3.0 |
| d. Latitude and longitude swapped | llm | 100.0% of rows | 0.0% | $139.44 | 12 | 2.0 |
| e. Exact duplicates | rule | 100.0% of rows | 0.0% | $0.0001 | 198,573 | 3.0 |
| e. Exact duplicates | stat | 100.0% of rows | 0.0% | $0.0000 | 3,438,122 | 3.0 |
| e. Exact duplicates | llm | 30.8% of rows | 0.0% | $102.55 | 15 | 2.0 |
| f. Near-duplicates | rule | 96.0% of rows | 0.0% | $0.0010 | 14,181 | 3.0 |
| f. Near-duplicates | stat | 59.5% of rows | 0.1% | $0.0014 | 9,734 | 3.0 |
| f. Near-duplicates | llm | 20.0% of rows | 0.0% | $89.15 | 17 | 2.0 |
| g. Null spike in one agency's records | rule | 100.0% of batches | 100.0% | $0.0001 | 234,645 | 3.0 |
| g. Null spike in one agency's records | stat | 100.0% of batches | 0.0% | $0.0003 | 45,267 | 3.0 |
| g. Null spike in one agency's records | llm | 100.0% of batches | 100.0% | $0.84 | 1,255 | 2.0 |
| h. Closed date earlier than created date | rule | 100.0% of rows | 0.0% | $0.0000 | 737,034 | 3.0 |
| h. Closed date earlier than created date | stat | 100.0% of rows | 1.1% | $0.0001 | 178,210 | 3.0 |
| h. Closed date earlier than created date | llm | 85.0% of rows | 0.0% | $142.77 | 10 | 3.0 |
| i. ZIP code inconsistent with borough | rule | 100.0% of rows | 0.0% | $0.0000 | 1,042,796 | 3.0 |
| i. ZIP code inconsistent with borough | stat | 99.8% of rows | 0.0% | $0.0000 | 576,792 | 3.0 |
| i. ZIP code inconsistent with borough | llm | 95.0% of rows | 0.0% | $138.55 | 10 | 3.0 |
| j. Complaint Type inconsistent with Descriptor | rule | 98.2% of rows | 1.0% | $0.0000 | 561,795 | 3.0 |
| j. Complaint Type inconsistent with Descriptor | stat | 96.5% of rows | 0.5% | $0.0014 | 10,058 | 3.0 |
| j. Complaint Type inconsistent with Descriptor | llm | 45.0% of rows | 0.0% | $104.40 | 15 | 3.0 |
| k. Resolution Description contradicting Status | rule | 60.2% of rows | 0.0% | $0.0001 | 128,377 | 3.0 |
| k. Resolution Description contradicting Status | stat | 99.8% of rows | 0.0% | $0.0002 | 81,810 | 3.0 |
| k. Resolution Description contradicting Status | llm | 10.0% of rows | 0.0% | $78.87 | 17 | 2.0 |
| l. Personal data in free text | rule | 67.5% of rows | 0.1% | $0.0004 | 38,069 | 3.0 |
| l. Personal data in free text | stat | 100.0% of rows | 0.0% | $0.0003 | 45,966 | 3.0 |
| l. Personal data in free text | llm | 85.0% of rows | 0.0% | $140.35 | 11 | 2.0 |