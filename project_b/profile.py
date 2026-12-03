"""Task 1: profile the real 2023 data and document quality problems that already exist.

    python -m project_b.profile

Two sources of evidence:
  * full year (3.2M rows): counts computed server-side with SoQL aggregate
    queries, cached in data/full_year_counts.json so re-runs need no network;
  * the committed 219k-row sample: checks that need row-level logic
    (ZIP prefix vs borough, bounding box, near-duplicates, PII, ...), with
    example unique_keys so every finding can be looked up on NYC Open Data.
"""
from __future__ import annotations

import json
import re
from pathlib import Path

import pandas as pd

from project_b.detectors import rules
from project_b.schema import BOROUGHS, DATA, LAT_RANGE, LON_RANGE, ZIP_PREFIX_BOROUGH, load_raw, parse_dates, to_typed

ROOT = Path(__file__).resolve().parent.parent
RESULTS = ROOT / "results"
API = "https://data.cityofnewyork.us/resource/erm2-nwe9.json"
YEAR = "created_date between '2023-01-01T00:00:00' and '2023-12-31T23:59:59'"

FULL_YEAR_QUERIES = {
    "total rows": "",
    "closed_date before created_date": "closed_date < created_date",
    "closed_date equals created_date (zero duration)": "closed_date = created_date",
    "closed_date missing": "closed_date IS NULL",
    "status Closed but no closed_date": "status = 'Closed' AND closed_date IS NULL",
    "closed_date set but status not Closed": "status != 'Closed' AND closed_date IS NOT NULL",
    "closed_date after 2024-12-31": "closed_date > '2024-12-31T23:59:59'",
    "incident_zip missing": "incident_zip IS NULL",
    "latitude/longitude missing": "latitude IS NULL",
    "borough Unspecified": "borough = 'Unspecified'",
    "created exactly at midnight (time lost)": "date_extract_hh(created_date) = 0 AND date_extract_mm(created_date) = 0 AND date_extract_ss(created_date) = 0",
}


def full_year_counts() -> dict:
    path = DATA / "full_year_counts.json"
    cached = json.loads(path.read_text()) if path.exists() else {}
    todo = {k: v for k, v in FULL_YEAR_QUERIES.items() if not isinstance(cached.get(k), int)}  # retry failures
    if todo:
        import requests
        for name, cond in todo.items():
            where = YEAR + (f" AND {cond}" if cond else "")
            try:
                r = requests.get(API, params={"$select": "count(*) as n", "$where": where}, timeout=600)
                cached[name] = int(r.json()[0]["n"]) if r.status_code == 200 else f"query failed ({r.status_code})"
            except Exception as e:
                cached[name] = f"query failed ({type(e).__name__})"
            print(f"  {name}: {cached[name]}")
        path.write_text(json.dumps(cached, indent=1))
    return cached


def ex(df, mask, cols, n=3):
    return df.loc[mask, ["unique_key"] + cols].head(n).to_dict("records")


def sample_findings(df: pd.DataFrame) -> list[dict]:
    raw_zip = df["incident_zip"].fillna("")
    created, closed = parse_dates(df["created_date"]), parse_dates(df["closed_date"])
    dur_h = (closed - created).dt.total_seconds() / 3600
    out = []

    def add(name, mask, cols, note=""):
        out.append({"issue": name, "count": int(mask.sum()), "share": float(mask.mean()),
                    "examples": ex(df, mask, cols), "note": note})

    add("closed_date before created_date", closed.notna() & (closed < created), ["created_date", "closed_date", "agency", "complaint_type"])
    add("zero-duration requests (closed == created)", closed.notna() & (closed == created), ["created_date", "closed_date", "agency", "complaint_type"],
        "often auto-closed or bulk-closed; skews 'time to resolve' dashboards")
    add("resolved after > 1 year", dur_h > 24 * 365, ["created_date", "closed_date", "agency", "complaint_type"])
    add("ZIP not 5 digits (but present)", (raw_zip != "") & ~raw_zip.str.fullmatch(r"\d{5}"), ["incident_zip", "borough"])
    add("ZIP missing", raw_zip == "", ["agency", "complaint_type", "borough"])
    pref = raw_zip.str[:3].map(ZIP_PREFIX_BOROUGH)
    add("ZIP prefix belongs to a different borough", pref.notna() & df["borough"].isin(BOROUGHS) & (pref != df["borough"]),
        ["incident_zip", "borough", "incident_address"])
    add("ZIP outside NYC prefixes", (raw_zip.str.fullmatch(r"\d{5}")) & pref.isna(), ["incident_zip", "borough", "city"])
    add("borough 'Unspecified'", df["borough"] == "Unspecified", ["agency", "incident_zip", "city"])
    add("coordinates missing", df["latitude"].isna(), ["agency", "incident_address", "borough"])
    add("coordinates outside NYC bounding box", df["latitude"].notna() & ~(df["latitude"].between(*LAT_RANGE) & df["longitude"].between(*LON_RANGE)),
        ["latitude", "longitude", "borough"])
    add("status Closed with no closed_date", (df["status"] == "Closed") & closed.isna(), ["status", "closed_date", "agency"])
    add("closed_date present but status not Closed", (df["status"] != "Closed") & closed.notna(), ["status", "closed_date", "agency"])
    add("open status but resolution text says work is done", df["status"].isin(rules.OPEN_STATUSES) &
        df["resolution_description"].fillna("").str.contains(rules.CLOSURE_RE), ["status", "resolution_description"])
    add("resolution_description missing on a Closed request", (df["status"] == "Closed") & df["resolution_description"].isna(), ["agency", "complaint_type"])
    add("descriptor missing", df["descriptor"].isna(), ["agency", "complaint_type"])
    txt = df["resolution_description"].fillna("")
    add("phone/email pattern in resolution text (raw regex)", txt.str.contains(rules.PHONE_RE) | txt.str.contains(rules.EMAIL_RE), ["resolution_description"],
        "almost all are agency hotlines / *.nyc.gov addresses, not personal data")
    pii = pd.Series(False, index=df.index)
    for a in rules.LPii(df)(df):
        pii.loc[a.rows] = True
    add("possible personal data after allow-listing official contacts", pii, ["resolution_description"],
        "remaining hits need human/LLM review")
    add("exact duplicate rows (all fields but unique_key)", df.drop(columns="unique_key").duplicated(), ["created_date", "complaint_type", "incident_address"])
    near = pd.Series(False, index=df.index)
    for a in rules.f_near_duplicates(df):
        near.loc[a.rows] = True
    add("repeat reports: same agency/complaint/descriptor/address within 10 min", near, ["created_date", "complaint_type", "incident_address"],
        "mostly genuine multiple callers - a dashboard counting 'requests' double-counts incidents")
    city_upper = df["city"].fillna("").str.upper()
    add("city field disagrees with borough (Manhattan rows with city != NEW YORK)", (df["borough"] == "MANHATTAN") & (city_upper != "") & (city_upper != "NEW YORK"),
        ["city", "borough", "incident_zip"])
    add("created_date exactly midnight (time component lost)", df["created_date"].str.endswith("T00:00:00.000"), ["created_date", "agency", "complaint_type"])
    return out


def run():
    RESULTS.mkdir(exist_ok=True)
    raw = load_raw()
    df = to_typed(raw)
    full = full_year_counts()
    findings = sample_findings(df)
    # null spike by agency in the real data: worst agency/column null rates
    nulls = (df.groupby("agency")[["incident_zip", "latitude", "descriptor", "location_type", "resolution_description"]]
             .apply(lambda g: g.isna().mean()).round(3))
    (RESULTS / "project_b_profile.json").write_text(json.dumps({"full_year": full, "sample_rows": len(df), "findings": findings,
                                                                "null_rate_by_agency": nulls.to_dict()}, indent=1, default=str))
    total = full.get("total rows")
    lines = ["**Full year 2023 (server-side counts over all rows):**", "", "| Issue | Rows | Share |", "|---|---|---|"]
    for k, v in full.items():
        share = f"{100 * v / total:.2f}%" if isinstance(v, int) and isinstance(total, int) and k != "total rows" else ""
        lines.append(f"| {k} | {v:,} | {share} |" if isinstance(v, int) else f"| {k} | {v} | |")
    lines += ["", f"**Sample ({len(df):,} rows, one random block per day):**", "",
              "| Issue | Rows in sample | Share | Example unique_keys |", "|---|---|---|---|"]
    for f in findings:
        keys = ", ".join(str(e["unique_key"]) for e in f["examples"])
        lines.append(f"| {f['issue']} | {f['count']:,} | {100 * f['share']:.2f}% | {keys} |")
    lines += ["", "**Share of nulls by agency (sample)** — the 'null spike' baseline:", "",
              "| agency | " + " | ".join(nulls.columns) + " |", "|---" * (len(nulls.columns) + 1) + "|"]
    lines += [f"| {a} | " + " | ".join(f"{v:.0%}" for v in row) + " |" for a, row in nulls.iterrows()]
    md = "\n".join(lines)
    (RESULTS / "project_b_profile.md").write_text(md, encoding="utf-8")
    print(md)


if __name__ == "__main__":
    run()
