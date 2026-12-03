"""Detector family (a): declarative rules and schema checks.

Each function takes a batch DataFrame and returns Alerts. No learning, no
history: every check is a fixed statement about what valid data looks like,
so every alert names the exact column, value and rule it broke.
"""
from __future__ import annotations

import re

import pandas as pd

from project_b.detectors.base import Alert, _has
from project_b.schema import (BOROUGHS, EXPECTED_COLUMNS, EXPECTED_DTYPES, ISO_RE, LAT_RANGE, LON_RANGE,
                              ZIP_PREFIX_BOROUGH, parse_dates)

OPEN_STATUSES = {"Open", "In Progress", "Assigned", "Pending", "Started"}
# Phrases that only appear once a request has been dealt with.
CLOSURE_RE = re.compile(r"\b(?:closed|has been resolved|was resolved|responded to the complaint|took action|"
                        r"issued a (?:summons|notice|violation)|no evidence of the violation|determined that|"
                        r"could not find|did not observe|fixed|repaired|completed)\b", re.I)
PHONE_RE = re.compile(r"(?<!\d)\(?\d{3}\)?[-.\s]?\d{3}[-.\s]?\d{4}(?!\d)")
EMAIL_RE = re.compile(r"[\w.+-]+@[\w-]+\.[\w.]+")
TITLE_NAME_RE = re.compile(r"\b(?:Mr|Mrs|Ms|Miss|Dr)\.?\s+[A-Z][a-z]+")


def a_schema(df):
    missing = [c for c in EXPECTED_COLUMNS if c not in df.columns]
    extra = [c for c in df.columns if c not in EXPECTED_DTYPES]
    if not (missing or extra):
        return []
    return [Alert("a", "rule", f"Schema mismatch: missing {missing}, unexpected {extra}",
                  column=", ".join(missing + extra), observed=f"extra={extra}", expected=f"missing={missing}")]


def b_dtypes(df):
    out = []
    for c, t in EXPECTED_DTYPES.items():
        if c in df.columns and str(df[c].dtype) != t:
            out.append(Alert("b", "rule", f"Column {c} has type {df[c].dtype}, contract says {t}",
                             column=c, observed=str(df[c].dtype), expected=t))
    return out


def c_date_format(df):
    out = []
    for c in ("created_date", "closed_date"):
        if c not in df.columns:
            continue
        s = df[c].astype("string")
        bad = s.notna() & ~s.str.fullmatch(ISO_RE).fillna(False)
        if bad.any():
            rows = list(map(int, bad[bad].index))
            out.append(Alert("c", "rule", f"{len(rows)} values in {c} are not ISO-8601 (first: {s[bad].iloc[0]!r})",
                             rows=rows, column=c, observed=str(s[bad].iloc[0]), expected="YYYY-MM-DDTHH:MM:SS.fff"))
    return out


def d_latlon(df):
    if not _has(df, "latitude", "longitude") or df["latitude"].dtype == object or df["longitude"].dtype == object:
        return []
    lat, lon = df["latitude"], df["longitude"]
    outside = lat.notna() & ~(lat.between(*LAT_RANGE) & lon.between(*LON_RANGE))
    if not outside.any():
        return []
    swapped = outside & lon.between(*LAT_RANGE) & lat.between(*LON_RANGE)
    rows = list(map(int, outside[outside].index))
    return [Alert("d", "rule", f"{len(rows)} rows outside the NYC bounding box ({int(swapped.sum())} look exactly swapped)",
                  rows=rows, column="latitude/longitude", observed=f"({lat[outside].iloc[0]}, {lon[outside].iloc[0]})",
                  expected=f"lat in {LAT_RANGE}, lon in {LON_RANGE}")]


def e_exact_duplicates(df):
    dup = df.duplicated(keep="first")
    if not dup.any():
        return []
    rows = list(map(int, dup[dup].index))
    return [Alert("e", "rule", f"{len(rows)} rows are exact copies of an earlier row", rows=rows,
                  column="all columns", observed=f"unique_key {df.loc[rows[0], 'unique_key'] if 'unique_key' in df else '?'} repeated",
                  expected="each row unique")]


def f_near_duplicates(df, window_s: int = 600):
    """Same agency + complaint + descriptor + normalised address, created within 10 minutes, different key."""
    if not _has(df, "created_date", "incident_address", "complaint_type", "agency"):
        return []
    d = df.assign(_t=parse_dates(df["created_date"]),
                  _addr=df["incident_address"].fillna("").str.upper().str.split().str.join(" "))
    d = d[d["_t"].notna() & (d["_addr"] != "")]
    d = d.drop_duplicates(keep="first")          # exact copies are problem (e), not (f)
    key = ["agency", "complaint_type", "descriptor", "_addr"]
    rows = []
    for _, g in d.groupby(key, dropna=False, sort=False):
        if len(g) < 2:
            continue
        g = g.sort_values("_t")
        gap = g["_t"].diff().dt.total_seconds()
        rows += list(map(int, g.index[(gap <= window_s).to_numpy()]))
    if not rows:
        return []
    return [Alert("f", "rule", f"{len(rows)} rows repeat an earlier request (same agency/complaint/address within {window_s // 60} min)",
                  rows=sorted(rows), column="agency+complaint_type+descriptor+incident_address+created_date",
                  observed=f"row {rows[0]}", expected=f"no repeat within {window_s}s")]


REQUIRED_NON_NULL = ["complaint_type", "incident_zip", "incident_address", "borough", "latitude", "descriptor", "location_type"]


def g_null_spike(df, threshold: float = 0.5, min_rows: int = 20):
    if "agency" not in df.columns:
        return []
    out = []
    for agency, g in df.groupby("agency"):
        if len(g) < min_rows:
            continue
        for c in REQUIRED_NON_NULL:
            if c in g.columns:
                rate = g[c].isna().mean()
                if rate > threshold:
                    out.append(Alert("g", "rule", f"{agency}: {rate:.0%} of {c} is null (limit {threshold:.0%})",
                                     rows=list(map(int, g.index[g[c].isna()])), column=c,
                                     observed=f"{agency} null rate {rate:.0%}", expected=f"<= {threshold:.0%}"))
    return out


def h_closed_before_created(df):
    if not _has(df, "created_date", "closed_date"):
        return []
    created, closed = parse_dates(df["created_date"]), parse_dates(df["closed_date"])
    bad = closed.notna() & created.notna() & (closed < created)
    if not bad.any():
        return []
    rows = list(map(int, bad[bad].index))
    return [Alert("h", "rule", f"{len(rows)} rows closed before they were created", rows=rows,
                  column="closed_date", observed=f"{df.loc[rows[0], 'closed_date']} < {df.loc[rows[0], 'created_date']}",
                  expected="closed_date >= created_date")]


def i_zip_borough(df):
    if not _has(df, "incident_zip", "borough") or df["incident_zip"].dtype != object:
        return []
    pref = df["incident_zip"].astype("string").str[:3].map(ZIP_PREFIX_BOROUGH)
    bad = pref.notna() & df["borough"].isin(BOROUGHS) & (pref != df["borough"])
    if not bad.any():
        return []
    rows = list(map(int, bad[bad].index))
    r = rows[0]
    return [Alert("i", "rule", f"{len(rows)} rows whose ZIP prefix belongs to another borough", rows=rows,
                  column="incident_zip/borough", observed=f"{df.at[r, 'incident_zip']} in {df.at[r, 'borough']}",
                  expected=f"ZIP {str(df.at[r, 'incident_zip'])[:3]}xx -> {pref[r]}")]


class JAllowList:
    """(j) Allow-list of (complaint_type, descriptor) pairs - a declarative lookup table
    built once from the reference period and then versioned like any other config."""

    def __init__(self, reference: pd.DataFrame):
        self.pairs = set(map(tuple, reference[["complaint_type", "descriptor"]].dropna().drop_duplicates().to_numpy()))

    def __call__(self, df):
        if not _has(df, "complaint_type", "descriptor"):
            return []
        sub = df[["complaint_type", "descriptor"]]
        ok = sub.isna().any(axis=1) | pd.Series([tuple(x) in self.pairs for x in sub.to_numpy()], index=df.index)
        bad = ~ok
        if not bad.any():
            return []
        rows = list(map(int, bad[bad].index))
        r = rows[0]
        return [Alert("j", "rule", f"{len(rows)} rows with a descriptor never allowed for their complaint type", rows=rows,
                      column="complaint_type/descriptor", observed=f"{df.at[r, 'complaint_type']} / {df.at[r, 'descriptor']}",
                      expected="pair present in allow-list")]


def k_status_resolution(df):
    if not _has(df, "status", "resolution_description"):
        return []
    text = df["resolution_description"].fillna("")
    bad = df["status"].isin(OPEN_STATUSES) & text.str.contains(CLOSURE_RE)
    if not bad.any():
        return []
    rows = list(map(int, bad[bad].index))
    r = rows[0]
    return [Alert("k", "rule", f"{len(rows)} open-status rows whose resolution text says the work is done", rows=rows,
                  column="status/resolution_description", observed=f"{df.at[r, 'status']}: {text[r][:60]}...",
                  expected="closure wording only with status Closed")]


def _digits(phone: str) -> str:
    return re.sub(r"\D", "", phone)


class LPii:
    """(l) Phone / email / titled-name patterns, minus an allow-list of official agency
    contact details (e.g. "(212) 639-9675", "@health.nyc.gov"). Profiling showed agencies
    put their own numbers in resolution text; without the allow-list this rule fires on
    ~3% of clean rows. The allow-list is built once from history and kept as config."""

    def __init__(self, reference: pd.DataFrame, min_count: int = 20):
        from collections import Counter
        c = Counter(_digits(m) for s in reference["resolution_description"].dropna() for m in PHONE_RE.findall(s))
        self.official_phones = {num for num, k in c.items() if k >= min_count}

    def __call__(self, df):
        out = []
        for c in ("resolution_description", "descriptor"):
            if c not in df.columns:
                continue
            rows, example = [], None
            for i, s in df[c].items():
                if not isinstance(s, str):
                    continue
                phones = [p for p in PHONE_RE.findall(s) if _digits(p) not in self.official_phones]
                emails = [e for e in EMAIL_RE.findall(s) if not e.lower().rstrip(".").split("@")[-1].endswith(".gov")]
                names = TITLE_NAME_RE.findall(s)
                if phones or emails or names:
                    rows.append(int(i))
                    example = example or (phones + emails + names)[0]
            if rows:
                out.append(Alert("l", "rule", f"{len(rows)} rows in {c} contain a non-official phone number, email or titled name",
                                 rows=rows, column=c, observed=example, expected="no personal data (official agency contacts allowed)"))
        return out


def build(reference: pd.DataFrame) -> dict:
    return {"a": a_schema, "b": b_dtypes, "c": c_date_format, "d": d_latlon, "e": e_exact_duplicates,
            "f": f_near_duplicates, "g": g_null_spike, "h": h_closed_before_created, "i": i_zip_borough,
            "j": JAllowList(reference), "k": k_status_resolution, "l": LPii(reference)}
