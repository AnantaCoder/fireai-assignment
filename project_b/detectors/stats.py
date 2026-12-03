"""Detector family (b): statistical / ML detectors.

Nothing here is hand-declared: each detector LEARNS what normal looks like from
the reference period (Jan-Aug 2023) and flags deviations. They adapt to a new
customer's data without anyone writing rules, at the cost of needing history
and producing scores rather than hard verdicts.
"""
from __future__ import annotations

import math
import re
from collections import Counter, defaultdict

import numpy as np
import pandas as pd

from project_b.detectors.base import Alert, _has
from project_b.schema import EXPECTED_COLUMNS, parse_dates


def signature(v) -> str:
    """Shape of a value: digits -> 9, letters -> A. '2023-06-29T04:25:30.000' -> '9999-99-99A99:99:99.999'."""
    return re.sub(r"[A-Za-z]", "A", re.sub(r"\d", "9", str(v)))


def template(text) -> str:
    """Resolution descriptions are templated; collapse numbers and dates to compare templates."""
    return re.sub(r"\d+", "#", str(text)).strip().lower()


def tokens(text) -> list[str]:
    return re.findall(r"[a-z]+", str(text).lower())


class Profile:
    """Everything the statistical detectors learn from the reference period."""

    def __init__(self, ref: pd.DataFrame, batch_size: int = 2000, seed: int = 0):
        self.columns = {}
        for c in EXPECTED_COLUMNS:
            s = ref[c]
            self.columns[c] = {
                "dtype": str(s.dtype), "null": float(s.isna().mean()),
                "numeric_share": float(pd.to_numeric(s.dropna().astype(str), errors="coerce").notna().mean()) if s.notna().any() else 0.0,
                "top": set(s.dropna().astype(str).value_counts().head(20).index),
            }
        # (c) date-value shapes seen in history
        self.date_sigs = {c: set(ref[c].dropna().map(signature).unique()) for c in ("created_date", "closed_date")}
        # (d) robust centre and spread of coordinates per borough
        geo = ref.dropna(subset=["latitude", "longitude"])
        self.geo = {}
        for b, g in geo.groupby("borough"):
            med = g[["latitude", "longitude"]].median()
            mad = (g[["latitude", "longitude"]] - med).abs().median() + 1e-4
            self.geo[b] = (med.to_numpy(), mad.to_numpy())
        all_med = geo[["latitude", "longitude"]].median()
        self.geo["_all"] = (all_med.to_numpy(), ((geo[["latitude", "longitude"]] - all_med).abs().median() + 1e-4).to_numpy())
        # (e) baseline duplicate-key rate per batch
        rng = np.random.default_rng(seed)
        rates = [ref["unique_key"].iloc[rng.choice(len(ref), batch_size, replace=False)].duplicated().mean() for _ in range(30)]
        self.dup_mean, self.dup_std = float(np.mean(rates)), float(np.std(rates) + 1e-4)
        # (g) null rate per agency x column
        self.agency_null = {(a, c): (float(g[c].isna().mean()), len(g)) for a, g in ref.groupby("agency") for c in EXPECTED_COLUMNS}
        # (h) log-duration by complaint type
        dur = (parse_dates(ref["closed_date"]) - parse_dates(ref["created_date"])).dt.total_seconds()
        d = pd.DataFrame({"ct": ref["complaint_type"], "ld": np.log10(dur.clip(lower=1))})[dur > 0]
        self.dur = {ct: (g["ld"].median(), (g["ld"] - g["ld"].median()).abs().median() + 0.05) for ct, g in d.groupby("ct") if len(g) >= 20}
        # (i) P(borough | zip)
        zb = ref.dropna(subset=["incident_zip", "borough"])
        zb = zb[zb["borough"] != "Unspecified"]
        self.zip_borough = zb.groupby("incident_zip")["borough"].value_counts(normalize=True).to_dict()
        self.zip_count = zb["incident_zip"].value_counts().to_dict()
        # (j) naive Bayes: descriptor tokens -> complaint type
        cd = ref.dropna(subset=["complaint_type", "descriptor"])
        self.ct_prior = cd["complaint_type"].value_counts(normalize=True).to_dict()
        self.tok_ct = defaultdict(Counter)
        self.ct_tokens = Counter()
        for ct, desc in cd[["complaint_type", "descriptor"]].itertuples(index=False):
            for t in tokens(desc):
                self.tok_ct[ct][t] += 1
                self.ct_tokens[ct] += 1
        self.vocab = {t for c in self.tok_ct.values() for t in c}
        # (k) P(status | resolution template)
        sr = ref.dropna(subset=["status", "resolution_description"]).assign(t=lambda x: x["resolution_description"].map(template))
        self.tmpl_status = sr.groupby("t")["status"].value_counts(normalize=True).to_dict()
        self.tmpl_count = sr["t"].value_counts().to_dict()
        # (l) vocabulary of free text: anything novel and name/number-shaped is suspicious
        self.text_vocab = Counter(w for s in ref["resolution_description"].dropna() for w in re.findall(r"\S+", s))


def a_column_fingerprint(df, p: Profile):
    """Missing columns, and for each unexpected column the expected column whose
    learned fingerprint (null rate, numeric share, top values) it most resembles."""
    missing = [c for c in EXPECTED_COLUMNS if c not in df.columns]
    extra = [c for c in df.columns if c not in p.columns]
    if not (missing or extra):
        return []
    guesses = []
    for e in extra:
        s = df[e]
        top = set(s.dropna().astype(str).value_counts().head(20).index)
        best = max(missing or EXPECTED_COLUMNS, key=lambda m: len(top & p.columns[m]["top"]) - abs(s.isna().mean() - p.columns[m]["null"]))
        guesses.append(f"{e}~{best}")
    return [Alert("a", "stat", f"Columns missing {missing}; unexpected columns resemble: {guesses}",
                  column=", ".join(missing), observed=", ".join(extra) or None, expected=", ".join(guesses) or None)]


def b_type_profile(df, p: Profile, tol: float = 0.5):
    out = []
    for c in df.columns:
        if c not in p.columns:
            continue
        ref = p.columns[c]
        s = df[c]
        num_share = float(pd.to_numeric(s.dropna().astype(str), errors="coerce").notna().mean()) if s.notna().any() else 0.0
        kind_changed = (s.dtype == object) != (ref["dtype"] == "object")
        if kind_changed or abs(num_share - ref["numeric_share"]) > tol:
            out.append(Alert("b", "stat", f"{c}: storage kind or numeric share drifted from history",
                             column=c, observed=f"{s.dtype}, numeric {num_share:.0%}",
                             expected=f"{ref['dtype']}, numeric {ref['numeric_share']:.0%}"))
    return out


def c_unseen_signature(df, p: Profile):
    out = []
    for c in ("created_date", "closed_date"):
        if c not in df.columns:
            continue
        sig = df[c].map(lambda v: None if pd.isna(v) else signature(v))
        bad = sig.notna() & ~sig.isin(p.date_sigs[c])
        if bad.any():
            rows = list(map(int, bad[bad].index))
            out.append(Alert("c", "stat", f"{len(rows)} {c} values have a shape never seen in history (starting row {rows[0]})",
                             rows=rows, column=c, observed=sig[bad].iloc[0], expected=" | ".join(sorted(p.date_sigs[c]))[:60]))
    return out


def d_geo_outlier(df, p: Profile, k: float = 25.0):
    if not _has(df, "latitude", "longitude") or df["latitude"].dtype == object or df["longitude"].dtype == object:
        return []
    rows = []
    for b, g in df.dropna(subset=["latitude", "longitude"]).groupby(df["borough"].fillna("_all")):
        med, mad = p.geo.get(b, p.geo["_all"])
        z = (np.abs(g[["latitude", "longitude"]].to_numpy() - med) / mad).max(axis=1)
        rows += list(map(int, g.index[z > k]))
    if not rows:
        return []
    r = rows[0]
    return [Alert("d", "stat", f"{len(rows)} rows are > {k:.0f} MADs from their borough's centre", rows=sorted(rows),
                  column="latitude/longitude", observed=f"({df.at[r, 'latitude']:.4f}, {df.at[r, 'longitude']:.4f})",
                  expected=f"near borough median")]


def e_duplicate_rate(df, p: Profile, z: float = 6.0):
    if "unique_key" not in df.columns:
        return []
    dup = df["unique_key"].duplicated()
    rate = dup.mean()
    if (rate - p.dup_mean) / p.dup_std <= z:
        return []
    return [Alert("e", "stat", f"Duplicate-key rate {rate:.2%} vs historical {p.dup_mean:.2%}",
                  rows=list(map(int, dup[dup].index)), column="unique_key", observed=f"{rate:.2%}",
                  expected=f"{p.dup_mean:.2%} +/- {p.dup_std:.2%}")]


def _shingles(s: str, k: int = 3) -> set:
    s = re.sub(r"\s+", " ", s.lower()).strip()
    return {s[i:i + k] for i in range(max(1, len(s) - k + 1))}


def f_similarity(df, p: Profile, window_s: int = 900, threshold: float = 0.8):
    """Score pairs of rows in the same agency+complaint type created close in time:
    text similarity (3-gram Jaccard over address/descriptor/zip/location) x time proximity."""
    if not _has(df, "created_date", "complaint_type", "agency"):
        return []
    d = df.drop_duplicates(keep="first").assign(_t=parse_dates(df["created_date"]))
    d = d[d["_t"].notna()]
    text = (d["incident_address"].fillna("") + "|" + d["descriptor"].fillna("") + "|" +
            d["incident_zip"].fillna("").astype(str) + "|" + d["location_type"].fillna(""))
    rows = set()
    for _, g in d.groupby(["agency", "complaint_type"], sort=False):
        if len(g) < 2:
            continue
        g = g.sort_values("_t")
        idx, ts = g.index.to_numpy(), g["_t"].to_numpy()
        sh = {i: _shingles(text[i]) for i in idx}
        for a in range(len(idx)):
            for b in range(a + 1, len(idx)):
                dt = (ts[b] - ts[a]) / np.timedelta64(1, "s")
                if dt > window_s:
                    break
                A, B = sh[idx[a]], sh[idx[b]]
                jac = len(A & B) / max(1, len(A | B))
                score = jac * (1 - dt / window_s / 2)
                if score >= threshold:
                    rows.add(int(idx[b]))
    if not rows:
        return []
    rows = sorted(rows)
    return [Alert("f", "stat", f"{len(rows)} rows have a near-identical earlier row (similarity >= {threshold})",
                  rows=rows, column="address/descriptor/zip/location + time", observed=f"row {rows[0]}",
                  expected=f"similarity < {threshold}")]


# Filled in only when a request is worked on: legitimately null while it is open, and recent
# batches always have more open requests (right-censoring), so they are excluded from null drift.
LIFECYCLE_COLUMNS = {"closed_date", "resolution_description", "resolution_action_updated_date"}


def g_null_drift(df, p: Profile, z_thr: float = 5.0, min_delta: float = 0.2, min_rows: int = 20):
    if "agency" not in df.columns:
        return []
    out = []
    for agency, g in df.groupby("agency"):
        if len(g) < min_rows:
            continue
        for c in g.columns:
            if c in LIFECYCLE_COLUMNS or (agency, c) not in p.agency_null:
                continue
            base, _ = p.agency_null[(agency, c)]
            rate = g[c].isna().mean()
            se = math.sqrt(max(base * (1 - base), 1e-3) / len(g))
            if rate - base > min_delta and (rate - base) / se > z_thr:
                out.append(Alert("g", "stat", f"{agency}: {c} null rate {rate:.0%} vs usual {base:.0%}",
                                 rows=list(map(int, g.index[g[c].isna()])), column=c,
                                 observed=f"{rate:.0%} of {len(g)} rows", expected=f"{base:.0%} (history)"))
    return out


def h_duration_outlier(df, p: Profile, k: float = 8.0):
    if not _has(df, "created_date", "closed_date", "complaint_type"):
        return []
    dur = (parse_dates(df["closed_date"]) - parse_dates(df["created_date"])).dt.total_seconds()
    rows = []
    for i, (ct, s) in enumerate(zip(df["complaint_type"], dur)):
        if pd.isna(s):
            continue
        if s < 0:
            rows.append(i)
            continue
        if ct in p.dur:
            med, mad = p.dur[ct]
            if abs(math.log10(max(s, 1)) - med) / mad > k:
                rows.append(i)
    if not rows:
        return []
    r = rows[0]
    return [Alert("h", "stat", f"{len(rows)} rows with a resolution time far outside their complaint type's history",
                  rows=rows, column="closed_date - created_date", observed=f"{dur[r] / 3600:.1f} h",
                  expected="within history for this complaint type")]


def i_zip_borough_prob(df, p: Profile, min_p: float = 0.02, min_n: int = 20):
    if not _has(df, "incident_zip", "borough") or df["incident_zip"].dtype != object:
        return []
    rows = []
    for i, (z, b) in enumerate(zip(df["incident_zip"], df["borough"])):
        if pd.isna(z) or pd.isna(b) or b == "Unspecified" or p.zip_count.get(z, 0) < min_n:
            continue
        if p.zip_borough.get((z, b), 0.0) < min_p:
            rows.append(i)
    if not rows:
        return []
    r = rows[0]
    return [Alert("i", "stat", f"{len(rows)} rows pair a ZIP with a borough it is rarely seen in", rows=rows,
                  column="incident_zip/borough", observed=f"{df.at[r, 'incident_zip']} in {df.at[r, 'borough']}",
                  expected=f"P(borough|zip) >= {min_p:.0%}")]


def j_descriptor_classifier(df, p: Profile, min_ratio: float = 1e-3):
    """Naive Bayes on descriptor words: flag rows where the stated complaint type is
    far less likely than the best type given the descriptor."""
    if not _has(df, "complaint_type", "descriptor"):
        return []
    V = len(p.vocab) + 1
    rows = []
    cache = {}
    for i, (ct, desc) in enumerate(zip(df["complaint_type"], df["descriptor"])):
        if pd.isna(ct) or pd.isna(desc) or ct not in p.ct_prior:
            continue
        toks = tuple(t for t in tokens(desc) if t in p.vocab)
        if not toks:
            continue
        if toks not in cache:
            scores = {c: math.log(pr) + sum(math.log((p.tok_ct[c][t] + 0.1) / (p.ct_tokens[c] + 0.1 * V)) for t in toks)
                      for c, pr in p.ct_prior.items()}
            cache[toks] = scores
        scores = cache[toks]
        if scores[ct] - max(scores.values()) < math.log(min_ratio):
            rows.append(i)
    if not rows:
        return []
    r = rows[0]
    return [Alert("j", "stat", f"{len(rows)} rows whose descriptor is very unlikely for the stated complaint type",
                  rows=rows, column="complaint_type/descriptor", observed=f"{df.at[r, 'complaint_type']} / {df.at[r, 'descriptor']}",
                  expected="descriptor typical for this complaint type")]


def k_template_status(df, p: Profile, min_p: float = 0.02, min_n: int = 5):
    if not _has(df, "status", "resolution_description"):
        return []
    rows = []
    for i, (st, txt) in enumerate(zip(df["status"], df["resolution_description"])):
        if pd.isna(st) or pd.isna(txt):
            continue
        t = template(txt)
        if p.tmpl_count.get(t, 0) >= min_n and p.tmpl_status.get((t, st), 0.0) < min_p:
            rows.append(i)
    if not rows:
        return []
    r = rows[0]
    return [Alert("k", "stat", f"{len(rows)} rows whose status is rarely seen with this resolution text", rows=rows,
                  column="status/resolution_description", observed=f"{df.at[r, 'status']}: {str(df.at[r, 'resolution_description'])[:50]}...",
                  expected=f"P(status|text) >= {min_p:.0%}")]


def l_novel_tokens(df, p: Profile):
    """Flag free text containing tokens never seen in history that look like PII:
    digit runs, '@', or capitalised words."""
    rows, example = [], None
    for c in ("resolution_description",):
        if c not in df.columns:
            continue
        for i, s in enumerate(df[c]):
            if pd.isna(s):
                continue
            novel = [w for w in re.findall(r"\S+", s) if w not in p.text_vocab and
                     (re.search(r"\d{3}", w) or "@" in w or re.fullmatch(r"[A-Z][a-z]+[.,]?", w))]
            if novel:
                rows.append(i)
                example = example or " ".join(novel[:3])
    if not rows:
        return []
    return [Alert("l", "stat", f"{len(rows)} free-text rows contain novel name/number-like tokens", rows=rows,
                  column="resolution_description", observed=example, expected="tokens seen in historical text")]


def build(profile: Profile) -> dict:
    fns = {"a": a_column_fingerprint, "b": b_type_profile, "c": c_unseen_signature, "d": d_geo_outlier,
           "e": e_duplicate_rate, "f": f_similarity, "g": g_null_drift, "h": h_duration_outlier,
           "i": i_zip_borough_prob, "j": j_descriptor_classifier, "k": k_template_status, "l": l_novel_tokens}
    return {k: (lambda df, f=f: f(df, profile)) for k, f in fns.items()}
