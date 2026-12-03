"""The data contract for an NYC 311 batch, and loading / splitting helpers.

A batch arrives as a pandas DataFrame the way an ingestion job would hand it to
us: dates as ISO strings, latitude/longitude/unique_key numeric, everything else text.
"""
from __future__ import annotations

from pathlib import Path

import numpy as np
import pandas as pd

DATA = Path(__file__).parent / "data"

EXPECTED_DTYPES = {
    "unique_key": "int64", "created_date": "object", "closed_date": "object", "agency": "object",
    "complaint_type": "object", "descriptor": "object", "location_type": "object", "incident_zip": "object",
    "incident_address": "object", "city": "object", "status": "object", "resolution_description": "object",
    "resolution_action_updated_date": "object", "borough": "object", "latitude": "float64",
    "longitude": "float64", "open_data_channel_type": "object", "community_board": "object",
}
EXPECTED_COLUMNS = list(EXPECTED_DTYPES)
NUMERIC_COLUMNS = [c for c, t in EXPECTED_DTYPES.items() if t != "object"]
DATE_COLUMNS = ["created_date", "closed_date", "resolution_action_updated_date"]
ISO_RE = r"^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}(\.\d{3})?$"
TEXT_COLUMNS = ["descriptor", "resolution_description"]

# NYC bounding box (generous): anything outside is not in the five boroughs.
LAT_RANGE = (40.45, 40.95)
LON_RANGE = (-74.30, -73.65)

# USPS 3-digit ZIP prefixes per borough (public USPS scheme; 11004/11005 are Queens/Nassau border).
ZIP_PREFIX_BOROUGH = {
    "100": "MANHATTAN", "101": "MANHATTAN", "102": "MANHATTAN",
    "103": "STATEN ISLAND", "104": "BRONX", "112": "BROOKLYN",
    "110": "QUEENS", "111": "QUEENS", "113": "QUEENS", "114": "QUEENS", "116": "QUEENS",
}
BOROUGHS = {"MANHATTAN", "BRONX", "BROOKLYN", "QUEENS", "STATEN ISLAND"}


def load_raw() -> pd.DataFrame:
    """The committed sample, all columns as text exactly as published."""
    return pd.read_csv(DATA / "sample_2023.csv.gz", dtype=str, keep_default_na=False)


def to_typed(raw: pd.DataFrame) -> pd.DataFrame:
    df = raw.copy()
    df["unique_key"] = pd.to_numeric(df["unique_key"], errors="coerce").astype("int64")
    for c in ("latitude", "longitude"):
        df[c] = pd.to_numeric(df[c].replace("", np.nan), errors="coerce").astype("float64")
    for c in df.columns:
        if df[c].dtype == object:
            df[c] = df[c].replace("", None)
    return df[EXPECTED_COLUMNS]


def parse_dates(s: pd.Series) -> pd.Series:
    return pd.to_datetime(s, format="%Y-%m-%dT%H:%M:%S.%f", errors="coerce")


def natural_issue_mask(df: pd.DataFrame) -> pd.Series:
    """Rows that already violate a hard constraint in the published data.
    Removed when we build 'clean' batches, so injected problems can be measured
    against a clean background (the real issues are reported by profile.py)."""
    created, closed = parse_dates(df["created_date"]), parse_dates(df["closed_date"])
    bad_dates = closed.notna() & (closed < created)
    has_geo = df["latitude"].notna()
    bad_geo = has_geo & ~(df["latitude"].between(*LAT_RANGE) & df["longitude"].between(*LON_RANGE))
    zip_pref = df["incident_zip"].fillna("").str[:3].map(ZIP_PREFIX_BOROUGH)
    bad_zip = zip_pref.notna() & df["borough"].isin(BOROUGHS) & (zip_pref != df["borough"])
    dup = df.duplicated(subset=[c for c in df.columns if c != "unique_key"], keep="first")
    return bad_dates | bad_geo | bad_zip | dup | df["unique_key"].duplicated()


def split_reference_and_test(df: pd.DataFrame):
    """Time split: Jan-Aug is history the statistical detectors learn from;
    Sep-Dec is where test batches come from (so seasonal drift is real)."""
    month = df["created_date"].str[5:7].astype(int)
    return df[month <= 8].reset_index(drop=True), df[month > 8].reset_index(drop=True)


def make_batches(df: pd.DataFrame, size: int, n: int, seed: int) -> list[pd.DataFrame]:
    rng = np.random.default_rng(seed)
    out = []
    for _ in range(n):
        idx = rng.choice(len(df), size=size, replace=False)
        out.append(df.iloc[np.sort(idx)].reset_index(drop=True))
    return out
