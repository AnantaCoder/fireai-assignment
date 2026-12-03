"""Task 2: corruption injector.

    corrupted, truth = inject(clean_batch, problem="d", rate=0.02, seed=7)

`problem` is one of the 12 letters from the assignment. `rate` is the share of
rows corrupted (row-level problems) or of an agency's rows nulled (g). `truth`
says exactly what was done so detection can be scored:
    truth = {"problem": "d", "batch": True, "rows": [row positions], "detail": {...}}
Row positions refer to the returned (corrupted) DataFrame.
"""
from __future__ import annotations

import numpy as np
import pandas as pd

PROBLEMS = {
    "a": "Renamed or dropped column",
    "b": "Column type change",
    "c": "Date format switch partway through batch",
    "d": "Latitude and longitude swapped",
    "e": "Exact duplicates",
    "f": "Near-duplicates",
    "g": "Null spike in one agency's records",
    "h": "Closed date earlier than created date",
    "i": "ZIP code inconsistent with borough",
    "j": "Complaint Type inconsistent with Descriptor",
    "k": "Resolution Description contradicting Status",
    "l": "Personal data in free text",
}
BATCH_LEVEL = {"a", "b", "g"}     # the problem is a property of the batch, not of rows
NULL_SPIKE_SHARE = 0.6            # (g) share of the chosen agency's rows nulled in one column

# Synthetic PII for injection only (not real people).
FIRST = ["John", "Maria", "Wei", "Aisha", "Carlos", "Priya", "David", "Fatima", "Kevin", "Olga", "Luis", "Grace"]
LAST = ["Smith", "Gonzalez", "Chen", "Khan", "Rodriguez", "Patel", "Cohen", "Ali", "O'Brien", "Ivanova", "Diaz", "Kim"]
PII_TEMPLATES = [
    "Caller {first} {last} can be reached at {phone}.",
    "Please contact {first} {last} for access.",
    "Complainant email {email}.",
    "Tenant {first} {last} ({phone}) reported again.",
    "Call back at {phone}.",
    "Spoke with {first} {last}, building super.",
]


def _rows(n_total: int, rate: float, rng, eligible: np.ndarray | None = None) -> np.ndarray:
    pool = np.arange(n_total) if eligible is None else np.flatnonzero(eligible)
    k = max(1, int(round(rate * n_total)))
    return np.sort(rng.choice(pool, size=min(k, len(pool)), replace=False))


def _iso_to_us(s: str | None) -> str | None:
    if not s:
        return s
    return pd.Timestamp(s).strftime("%m/%d/%Y %I:%M:%S %p")


def _shift(s: str | None, seconds: float) -> str | None:
    if not s:
        return s
    return (pd.Timestamp(s) + pd.Timedelta(seconds=seconds)).strftime("%Y-%m-%dT%H:%M:%S.000")


def inject(batch: pd.DataFrame, problem: str, rate: float = 0.02, seed: int = 0,
           reference: pd.DataFrame | None = None):
    rng = np.random.default_rng(seed)
    df = batch.copy().reset_index(drop=True)
    n = len(df)
    truth = {"problem": problem, "batch": True, "rows": [], "detail": {}}

    if problem == "a":
        col = rng.choice(["complaint_type", "descriptor", "incident_zip", "borough", "status", "closed_date", "latitude"])
        if rng.random() < 0.5:
            new = {"complaint_type": "Complaint Type", "descriptor": "descriptor_1", "incident_zip": "zip",
                   "borough": "Borough", "status": "request_status", "closed_date": "close_date",
                   "latitude": "lat"}[col]
            df = df.rename(columns={col: new})
            truth["detail"] = {"renamed": col, "to": new}
        else:
            df = df.drop(columns=[col])
            truth["detail"] = {"dropped": col}

    elif problem == "b":
        col = rng.choice(["latitude", "longitude", "unique_key", "incident_zip"])
        if col == "incident_zip":   # text ZIPs arrive as floats: "11236" -> 11236.0
            df[col] = pd.to_numeric(df[col], errors="coerce")
        else:                       # numbers arrive as strings
            df[col] = df[col].map(lambda v: None if pd.isna(v) else str(v))
        truth["detail"] = {"column": col, "now": str(df[col].dtype)}

    elif problem == "c":
        start = int(n * rng.uniform(0.3, 0.7))
        for c in ("created_date", "closed_date"):
            df.loc[start:, c] = df.loc[start:, c].map(_iso_to_us)
        truth["rows"] = list(range(start, n))
        truth["detail"] = {"from_row": start, "format": "%m/%d/%Y %I:%M:%S %p"}

    elif problem == "d":
        rows = _rows(n, rate, rng, df["latitude"].notna().to_numpy())
        df.loc[rows, ["latitude", "longitude"]] = df.loc[rows, ["longitude", "latitude"]].to_numpy()
        truth["rows"] = rows.tolist()

    elif problem in ("e", "f"):
        src = _rows(n, rate, rng)
        copies = df.loc[src].copy()
        if problem == "f":
            next_key = int(df["unique_key"].max()) + 1
            copies["unique_key"] = np.arange(next_key, next_key + len(copies))
            for i, idx in enumerate(copies.index):
                secs = float(rng.choice([-1, 1]) * rng.integers(5, 600))
                copies.at[idx, "created_date"] = _shift(copies.at[idx, "created_date"], secs)
                copies.at[idx, "closed_date"] = _shift(copies.at[idx, "closed_date"], secs)
                if rng.random() < 0.5 and isinstance(copies.at[idx, "incident_address"], str):
                    a = copies.at[idx, "incident_address"]
                    copies.at[idx, "incident_address"] = rng.choice([a.title(), a.replace(" ", "  ", 1), a.rstrip() + " "])
        df["__src"] = np.arange(n)            # remember which original each copy came from
        copies["__src"] = src
        df["__inj"] = False
        copies["__inj"] = True
        df = pd.concat([df, copies]).sample(frac=1, random_state=int(rng.integers(1 << 31))).reset_index(drop=True)
        inj = df.pop("__inj").to_numpy()
        srcs = df.pop("__src").to_numpy()
        pos_of_original = {s: i for i, (s, c) in enumerate(zip(srcs, inj)) if not c}
        truth["rows"] = np.flatnonzero(inj).tolist()
        # a duplicate is caught if EITHER member of the (original, copy) pair is flagged
        truth["pairs"] = [(pos_of_original[srcs[i]], int(i)) for i in truth["rows"]]

    elif problem == "g":
        counts = df["agency"].value_counts()
        agency = rng.choice(counts[counts >= 30].index.to_numpy())
        col = rng.choice(["incident_zip", "incident_address", "latitude", "descriptor", "location_type", "borough"])
        idx = np.flatnonzero((df["agency"] == agency).to_numpy())
        rows = np.sort(rng.choice(idx, size=int(len(idx) * NULL_SPIKE_SHARE), replace=False))
        df.loc[rows, col] = None if df[col].dtype == object else np.nan
        if col == "latitude":
            df.loc[rows, "longitude"] = np.nan
        truth["rows"] = rows.tolist()
        truth["detail"] = {"agency": agency, "column": col, "share_nulled": NULL_SPIKE_SHARE}

    elif problem == "h":
        rows = _rows(n, rate, rng, df["closed_date"].notna().to_numpy())
        for r in rows:
            back = float(rng.integers(3600, 30 * 86400))
            df.at[r, "closed_date"] = _shift(df.at[r, "created_date"], -back)
        truth["rows"] = rows.tolist()

    elif problem == "i":
        ok = df["incident_zip"].fillna("").str.fullmatch(r"\d{5}") & df["borough"].isin(
            ["MANHATTAN", "BRONX", "BROOKLYN", "QUEENS", "STATEN ISLAND"])
        rows = _rows(n, rate, rng, ok.to_numpy())
        pool = (reference if reference is not None else df)
        pool = pool[pool["incident_zip"].fillna("").str.fullmatch(r"\d{5}")]
        for r in rows:
            others = pool.loc[pool["borough"] != df.at[r, "borough"], "incident_zip"]
            df.at[r, "incident_zip"] = others.iloc[int(rng.integers(len(others)))]
        truth["rows"] = rows.tolist()

    elif problem == "j":
        rows = _rows(n, rate, rng, df["descriptor"].notna().to_numpy())
        pool = (reference if reference is not None else df)[["complaint_type", "descriptor"]].dropna()
        for r in rows:
            others = pool.loc[pool["complaint_type"] != df.at[r, "complaint_type"], "descriptor"]
            df.at[r, "descriptor"] = others.iloc[int(rng.integers(len(others)))]
        truth["rows"] = rows.tolist()

    elif problem == "k":
        closed = (df["status"] == "Closed") & df["resolution_description"].notna()
        rows = _rows(n, rate, rng, closed.to_numpy())
        for r in rows:
            df.at[r, "status"] = rng.choice(["Open", "In Progress", "Assigned"])
        truth["rows"] = rows.tolist()

    elif problem == "l":
        rows = _rows(n, rate, rng, df["resolution_description"].notna().to_numpy())
        for r in rows:
            first, last = rng.choice(FIRST), rng.choice(LAST)
            phone = f"{rng.choice(['718', '347', '917', '212'])}-{rng.integers(200, 999)}-{rng.integers(1000, 9999)}"
            email = f"{first.lower()}.{last.lower().replace(chr(39), '')}{rng.integers(1, 99)}@{rng.choice(['gmail.com', 'yahoo.com', 'aol.com'])}"
            text = rng.choice(PII_TEMPLATES).format(first=first, last=last, phone=phone, email=email)
            df.at[r, "resolution_description"] = f"{df.at[r, 'resolution_description']} {text}"
        truth["rows"] = rows.tolist()
    else:
        raise ValueError(problem)

    return df, truth
