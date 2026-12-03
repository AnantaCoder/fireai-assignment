"""Detector family (c): LLM review (Gemini), per row-chunk or per batch summary.

Row review: 20 rows per call, the model labels each row with any of the
row-level problem types and says why. Batch review: the model sees the schema,
dtypes, per-agency null rates and a few sample rows, and reports batch-level
problems. Both go through common/llm.py, so they are recorded and replayable.
"""
from __future__ import annotations

import json

import pandas as pd

from common import llm
from project_b.detectors.base import Alert

REVIEW_COLS = ["unique_key", "created_date", "closed_date", "agency", "complaint_type", "descriptor",
               "incident_address", "incident_zip", "borough", "latitude", "longitude", "status", "resolution_description"]
CHUNK = 20
THINKING_BUDGET = 0   # high-volume review: no thinking tokens (they are billed as output)

ROW_PROMPT = """You are a data-quality reviewer for NYC 311 service-request records (2023).
Check each row for these problems:
 c: a date not in ISO format YYYY-MM-DDTHH:MM:SS.fff
 d: latitude and longitude swapped or not in New York City
 e: exact duplicate of another row in this list
 f: near-duplicate of another row (same request, slightly different time or text, different unique_key)
 h: closed_date earlier than created_date
 i: incident_zip does not belong to the stated borough
 j: descriptor does not fit the complaint_type
 k: resolution_description contradicts status (e.g. text says resolved/inspected/closed but status is Open)
 l: personal data (phone number, email address, person's name) in free text
Most rows are fine. Only flag a row when you are confident.

Rows (JSON, one object per row, "row" is its id):
{rows}

Return JSON: {{"flags": [{{"row": int, "problems": [letters], "reason": "short explanation naming the field and value"}}]}}
Return {{"flags": []}} if nothing is wrong."""

BATCH_PROMPT = """You are a data-quality reviewer for a daily batch of NYC 311 service requests.
Expected schema (column: dtype): {schema}

This batch:
- columns and dtypes: {dtypes}
- null rate per agency for each column (only agencies with >= 20 rows, only columns with any nulls):
{nulls}
- sample rows: {sample}

Report batch-level problems from this list:
 a: a column renamed or dropped compared with the expected schema
 b: a column's type changed (e.g. numbers arriving as strings)
 c: date format switches partway through the batch
 g: null spike: one agency has an unusually high share of nulls in a column
Return JSON: {{"problems": [{{"type": letter, "column": str, "reason": str}}]}} or {{"problems": []}}."""


def _jsonable(v):
    if v is None or (isinstance(v, float) and pd.isna(v)):
        return None
    return v.item() if hasattr(v, "item") else v


CONFIRM_PII_PROMPT = """Each text below is from the free-text "resolution_description" field of an NYC 311
service request. A cheap filter pre-selected it because it contains words never seen before in this field.
For EACH text, decide whether it contains personal data about a private individual: a person's name,
a personal phone number or a personal email address. Names of agencies, streets, businesses or buildings,
and official agency phone numbers / *.gov emails, are NOT personal data.
Definitions (policy v2):
- A phone number or email counts as personal UNLESS the text explicitly attributes it to a government
  agency or organisation (e.g. "call the Department of State at ...", "visit op.nysed.gov").
- A named individual counts as personal even when a role is given (e.g. "John Smith, building super").

Texts (JSON, "row" is the id):
{rows}

Return JSON: {{"results": [{{"row": int, "personal_data": true|false, "evidence": "the exact words, or empty"}}]}}
with one entry per row."""


def confirm_pii(df: pd.DataFrame, row_ids: list[int], tag: str = "b_pipeline_pii"):
    """Focused yes/no check for rows the statistics escalated. Returns (confirmed rows, evidence, LLMResult).
    A dedicated prompt, because the general reviewer's 'most rows are fine' prior made it dismiss
    every escalated row (all of which are suspicious by construction)."""
    rows = [{"row": int(r), "text": df.at[r, "resolution_description"]} for r in row_ids]
    res = llm.call(CONFIRM_PII_PROMPT.format(rows="\n".join(json.dumps(x) for x in rows)), tag=tag,
                   thinking_budget=THINKING_BUDGET)
    confirmed, evidence = [], {}
    for item in _items(res, "results"):
        if item.get("personal_data") is True:
            confirmed.append(int(item.get("row", -1)))
            evidence[int(item.get("row", -1))] = item.get("evidence", "")
    return [r for r in confirmed if r in set(row_ids)], evidence, res


def _items(res, key: str) -> list:
    """The model sometimes returns the bare list instead of {key: [...]}; accept both.
    (Found when LLM PII detection scored an implausible 0%: answers were being dropped.)"""
    try:
        data = res.json()
    except Exception:
        return []
    if isinstance(data, list):
        return [x for x in data if isinstance(x, dict)]
    return data.get(key, []) if isinstance(data, dict) else []


def review_rows(df: pd.DataFrame, row_ids: list[int], tag: str = "b_llm_rows"):
    """Review the given rows in chunks. Returns (alerts, list of LLMResult)."""
    alerts, results = [], []
    cols = [c for c in REVIEW_COLS if c in df.columns]
    for start in range(0, len(row_ids), CHUNK):
        chunk = row_ids[start:start + CHUNK]
        rows = [{"row": int(r), **{c: _jsonable(df.at[r, c]) for c in cols}} for r in chunk]
        res = llm.call(ROW_PROMPT.format(rows="\n".join(json.dumps(x, default=str) for x in rows)),
                       tag=tag, thinking_budget=THINKING_BUDGET)
        results.append(res)
        flags = _items(res, "flags")
        for f in flags:
            for prob in f.get("problems", []):
                alerts.append(Alert(str(prob).lower()[:1], "llm", f.get("reason", ""), rows=[int(f.get("row", -1))]))
    return alerts, results


def review_batch(df: pd.DataFrame, expected_dtypes: dict, tag: str = "b_llm_batch", sample_n: int = 8):
    nulls = []
    if "agency" in df.columns:
        for agency, g in df.groupby("agency"):
            if len(g) >= 20:
                rates = {c: round(float(g[c].isna().mean()), 2) for c in g.columns if g[c].isna().any()}
                nulls.append(f"  {agency} (n={len(g)}): {rates}")
    sample = df.iloc[:: max(1, len(df) // sample_n)].head(sample_n)
    prompt = BATCH_PROMPT.format(schema=json.dumps(expected_dtypes), dtypes=json.dumps({c: str(t) for c, t in df.dtypes.items()}),
                                 nulls="\n".join(nulls), sample=sample.to_json(orient="records", default_handler=str))
    res = llm.call(prompt, tag=tag, thinking_budget=THINKING_BUDGET)
    probs = _items(res, "problems")
    alerts = [Alert(str(p.get("type", "?")).lower()[:1], "llm", p.get("reason", ""), column=p.get("column"))
              for p in probs]
    return alerts, res
