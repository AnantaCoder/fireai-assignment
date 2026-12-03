**Full year 2023 (server-side counts over all rows):**

| Issue | Rows | Share |
|---|---|---|
| total rows | 3,224,723 |  |
| closed_date before created_date | 4,313 | 0.13% |
| closed_date equals created_date (zero duration) | 62,611 | 1.94% |
| closed_date missing | 61,845 | 1.92% |
| status Closed but no closed_date | 20,251 | 0.63% |
| closed_date set but status not Closed | 6,875 | 0.21% |
| closed_date after 2024-12-31 | 26,986 | 0.84% |
| incident_zip missing | 38,520 | 1.19% |
| latitude/longitude missing | 48,579 | 1.51% |
| borough Unspecified | 5,994 | 0.19% |
| created exactly at midnight (time lost) | 2,439 | 0.08% |

**Sample (219,000 rows, one random block per day):**

| Issue | Rows in sample | Share | Example unique_keys |
|---|---|---|---|
| closed_date before created_date | 327 | 0.15% | 56432915, 56432916, 56433013 |
| zero-duration requests (closed == created) | 4,178 | 1.91% | 56414995, 56415067, 56415154 |
| resolved after > 1 year | 3,531 | 1.61% | 56415073, 56415147, 56415175 |
| ZIP not 5 digits (but present) | 0 | 0.00% |  |
| ZIP missing | 2,701 | 1.23% | 56415008, 56415027, 56415061 |
| ZIP prefix belongs to a different borough | 125 | 0.06% | 56464606, 56464617, 56482608 |
| ZIP outside NYC prefixes | 16 | 0.01% | 56482573, 56581119, 56765889 |
| borough 'Unspecified' | 584 | 0.27% | 56421509, 56421597, 56421679 |
| coordinates missing | 3,197 | 1.46% | 56414988, 56415011, 56415021 |
| coordinates outside NYC bounding box | 0 | 0.00% |  |
| status Closed with no closed_date | 1,118 | 0.51% | 57953980, 57954004, 58017778 |
| closed_date present but status not Closed | 452 | 0.21% | 56421800, 56432915, 56432916 |
| open status but resolution text says work is done | 136 | 0.06% | 56458759, 56682160, 56707515 |
| resolution_description missing on a Closed request | 919 | 0.42% | 56421744, 56421749, 56482575 |
| descriptor missing | 2,428 | 1.11% | 56415082, 56415183, 56415656 |
| phone/email pattern in resolution text (raw regex) | 6,800 | 3.11% | 56414973, 56415038, 56415090 |
| possible personal data after allow-listing official contacts | 132 | 0.06% | 56433409, 56448666, 56448705 |
| exact duplicate rows (all fields but unique_key) | 168 | 0.08% | 56487664, 56487783, 56541158 |
| repeat reports: same agency/complaint/descriptor/address within 10 min | 2,587 | 1.18% | 56415034, 56415109, 56415369 |
| city field disagrees with borough (Manhattan rows with city != NEW YORK) | 1,646 | 0.75% | 56414986, 56415080, 56415479 |
| created_date exactly midnight (time component lost) | 153 | 0.07% | 56436349, 56458658, 56472896 |

**Share of nulls by agency (sample)** — the 'null spike' baseline:

| agency | incident_zip | latitude | descriptor | location_type | resolution_description |
|---|---|---|---|---|---|
| DCWP | 0% | 2% | 0% | 0% | 0% |
| DEP | 0% | 1% | 0% | 97% | 3% |
| DHS | 27% | 1% | 83% | 0% | 0% |
| DOB | 0% | 0% | 0% | 100% | 0% |
| DOE | 1% | 0% | 0% | 0% | 0% |
| DOHMH | 0% | 0% | 0% | 0% | 4% |
| DOT | 5% | 14% | 0% | 56% | 0% |
| DPR | 0% | 0% | 0% | 0% | 1% |
| DSNY | 2% | 3% | 0% | 1% | 2% |
| EDC | 0% | 0% | 0% | 0% | 26% |
| HPD | 0% | 0% | 0% | 0% | 1% |
| NYPD | 1% | 1% | 0% | 0% | 0% |
| OTI | 0% | 0% | 0% | 0% | 22% |
| TLC | 2% | 2% | 0% | 11% | 5% |