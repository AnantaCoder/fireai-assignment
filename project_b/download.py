"""Download a reproducible sample of NYC 311 Service Requests created in 2023.

    python -m project_b.download

Source: NYC Open Data, dataset erm2-nwe9 (Socrata API, no key needed).
The full year is ~3.2M rows, too large to commit. We take one block of
ROWS_PER_DAY consecutive requests at a seeded random offset inside EVERY day
of 2023, so the sample covers all days, seasons and times of day.
Output: project_b/data/sample_2023.csv.gz (committed) + day_counts.json.
"""
from __future__ import annotations

import io
import json
import random
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import pandas as pd
import requests

API = "https://data.cityofnewyork.us/resource/erm2-nwe9"
DATA = Path(__file__).parent / "data"
ROWS_PER_DAY = 600
SEED = 311
COLUMNS = ["unique_key", "created_date", "closed_date", "agency", "complaint_type", "descriptor",
           "location_type", "incident_zip", "incident_address", "city", "status", "resolution_description",
           "resolution_action_updated_date", "borough", "latitude", "longitude", "open_data_channel_type",
           "community_board"]
YEAR = "created_date between '2023-01-01T00:00:00' and '2023-12-31T23:59:59'"


def get(url, params, as_json=True, tries=6):
    for i in range(tries):
        try:
            r = requests.get(url, params=params, timeout=180)
            if r.status_code == 200:
                return r.json() if as_json else r.text
            print(f"  HTTP {r.status_code}: {r.text[:120]}")
        except requests.RequestException as e:
            print(f"  {e}")
        time.sleep(5 * (i + 1))
    raise RuntimeError(f"failed: {params}")


def day_counts() -> dict[str, int]:
    path = DATA / "day_counts.json"
    if path.exists():
        return json.loads(path.read_text())
    rows = get(f"{API}.json", {"$select": "date_trunc_ymd(created_date) as d, count(*) as n",
                               "$where": YEAR, "$group": "d", "$order": "d", "$limit": 400})
    counts = {r["d"][:10]: int(r["n"]) for r in rows}
    path.write_text(json.dumps(counts, indent=0))
    return counts


def main():
    DATA.mkdir(parents=True, exist_ok=True)
    out = DATA / "sample_2023.csv.gz"
    counts = day_counts()
    rng = random.Random(SEED)
    parts_dir = DATA / "raw" / "days"
    parts_dir.mkdir(parents=True, exist_ok=True)
    # Offsets are drawn for every day up front, so they never depend on what is cached.
    jobs = [(day, rng.randint(0, max(0, n - ROWS_PER_DAY))) for day, n in sorted(counts.items())]

    def fetch(job):
        day, offset = job
        part = parts_dir / f"{day}.csv"
        if part.exists():
            return
        text = get(f"{API}.csv", {"$select": ",".join(COLUMNS),
                                  "$where": f"created_date between '{day}T00:00:00' and '{day}T23:59:59'",
                                  "$order": "unique_key", "$limit": ROWS_PER_DAY, "$offset": offset}, as_json=False)
        part.write_text(text, encoding="utf-8")
        print(f"{day}: offset {offset}", flush=True)

    with ThreadPoolExecutor(max_workers=8) as pool:
        list(pool.map(fetch, jobs))
    frames = [pd.read_csv(p, dtype=str, keep_default_na=False) for p in sorted(parts_dir.glob("*.csv"))]
    df = pd.concat(frames, ignore_index=True)
    df.to_csv(out, index=False, compression="gzip")
    print(f"wrote {out}: {len(df):,} rows, {out.stat().st_size / 1e6:.1f} MB")


if __name__ == "__main__":
    main()
