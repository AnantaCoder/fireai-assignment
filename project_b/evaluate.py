"""Task 4: measure every detector family on every problem type.

    python -m project_b.evaluate

For each problem (a-l): N clean test batches are corrupted at a controlled rate,
every rule / statistical detector runs on every batch, and the LLM reviewer runs
on a fixed sample (free-tier quota; recorded in llm_cache/). The same N batches
WITHOUT corruption measure false alarms.

Metrics
  detection   batch-level problems (a, b, g): share of corrupted batches alerted
              row-level problems: share of corrupted rows flagged (recall)
  false alarm share of clean batches alerted (batch-level) / share of clean rows flagged (row-level)
  cost / 1M rows   rules+stats: CPU time at $0.05 per vCPU-hour; LLM: tokens at list price
  throughput  rows per second on this laptop
  explains    mean 0-3: does the alert name the column, the observed value, the expectation?
"""
from __future__ import annotations

import json
import os
import re
import time
from pathlib import Path

import numpy as np
import pandas as pd

from common import llm
from project_b import injector
from project_b.detectors import llm_review, rules, stats
from project_b.schema import EXPECTED_DTYPES, load_raw, make_batches, natural_issue_mask, split_reference_and_test, to_typed

ROOT = Path(__file__).resolve().parent.parent
RESULTS = ROOT / "results"
N_BATCHES = int(os.getenv("B_BATCHES", "10"))
BATCH_SIZE = 2000
RATE = 0.02
CPU_USD_PER_HOUR = 0.05
BATCH_PROBLEMS = {"a", "b", "g"}          # scored per batch
LLM_ROWS_PER_PROBLEM = 40                 # rows the LLM reviews per row-level problem
LLM_BATCHES = 3                           # corrupted batches the LLM reviews per batch-level problem


def setup():
    df = to_typed(load_raw())
    ref, test = split_reference_and_test(df)
    test_clean = test[~natural_issue_mask(test)].reset_index(drop=True)
    profile = stats.Profile(ref, batch_size=BATCH_SIZE)
    dets = {"rule": rules.build(ref), "stat": stats.build(profile)}
    clean_batches = make_batches(test_clean, BATCH_SIZE, N_BATCHES, seed=42)
    return ref, test_clean, profile, dets, clean_batches


def flagged_rows(alerts, problem):
    return {r for a in alerts if a.problem == problem for r in a.rows}


def run_cpu_detectors(ref, dets, clean_batches):
    rows = []
    for fam, table in dets.items():
        for p in injector.PROBLEMS:
            det = table[p]
            tp = n_truth = fp_rows = neg_rows = det_batches = 0
            fa_batches = fa_rows = clean_rows = 0
            secs, nrows, expl = 0.0, 0, []
            for i, b in enumerate(clean_batches):
                bad, truth = injector.inject(b, p, rate=RATE, seed=1000 + i, reference=ref)
                t0 = time.perf_counter()
                alerts = [a for a in det(bad) if a.problem == p]
                secs += time.perf_counter() - t0
                nrows += len(bad)
                expl += [a.explain_score for a in alerts]
                det_batches += bool(alerts)
                fl, tr = flagged_rows(alerts, p), set(truth["rows"])
                if "pairs" in truth:      # duplicates: either member of the pair counts
                    members = {r for pr in truth["pairs"] for r in pr}
                    tp += sum(bool(fl & set(pr)) for pr in truth["pairs"])
                    fp_rows += len(fl - members)
                else:
                    tp += len(fl & tr)
                    fp_rows += len(fl - tr)
                n_truth += len(tr)
                neg_rows += len(bad) - len(tr)
                # same batch, uncorrupted
                t0 = time.perf_counter()
                clean_alerts = [a for a in det(b) if a.problem == p]
                secs += time.perf_counter() - t0
                nrows += len(b)
                fa_batches += bool(clean_alerts)
                fa_rows += len(flagged_rows(clean_alerts, p))
                clean_rows += len(b)
            batch_level = p in BATCH_PROBLEMS
            rows.append({
                "problem": p, "family": fam,
                "detection": det_batches / len(clean_batches) if batch_level else (tp / n_truth if n_truth else None),
                "false_alarm": fa_batches / len(clean_batches) if batch_level else fa_rows / clean_rows,
                "fp_rows_in_corrupted": fp_rows / max(1, neg_rows),
                "throughput_rows_s": nrows / secs if secs else float("inf"),
                "cost_per_m_usd": (secs / nrows) * 1e6 / 3600 * CPU_USD_PER_HOUR,
                "explains": float(np.mean(expl)) if expl else None,
                "unit": "batch" if batch_level else "row",
            })
    return rows


def _llm_explain_score(msg: str) -> int:
    cols = r"(date|latitude|longitude|zip|borough|descriptor|complaint|status|resolution|key|null|column|agency|address)"
    return int(bool(re.search(cols, msg, re.I))) + int(bool(re.search(r"\d|'[^']+'|\"[^\"]+\"", msg))) + \
        int(bool(re.search(r"should|expected|not |instead|but|belongs|contradict|earlier|before|outside", msg, re.I)))


def run_llm(ref, clean_batches):
    """LLM review on a fixed sample. Returns rows + a list of problems not yet recorded."""
    out, missing = [], []
    rng = np.random.default_rng(7)
    # Clean reference: the LLM reviews 40 clean rows and 3 clean batches -> false-alarm rates.
    clean_ids = sorted(rng.choice(BATCH_SIZE, LLM_ROWS_PER_PROBLEM, replace=False).tolist())
    try:
        clean_alerts, clean_res = llm_review.review_rows(clean_batches[0], clean_ids)
    except llm.CacheMiss:
        clean_alerts, clean_res = None, []
        missing.append("clean rows")
    clean_batch_alerts = []
    for b in clean_batches[:LLM_BATCHES]:
        try:
            clean_batch_alerts.append(llm_review.review_batch(b, EXPECTED_DTYPES)[0])
        except llm.CacheMiss:
            missing.append("clean batch")
    for p in injector.PROBLEMS:
        results, expl = [], []
        if p in BATCH_PROBLEMS:
            hits = 0
            n = 0
            for i, b in enumerate(clean_batches[:LLM_BATCHES]):
                bad, _ = injector.inject(b, p, rate=RATE, seed=1000 + i, reference=ref)
                try:
                    alerts, res = llm_review.review_batch(bad, EXPECTED_DTYPES)
                except llm.CacheMiss:
                    missing.append(f"{p} batch {i}")
                    continue
                n += 1
                results.append(res)
                mine = [a for a in alerts if a.problem == p]
                hits += bool(mine)
                expl += [_llm_explain_score(a.message) for a in mine]
            fa = (sum(any(a.problem == p for a in al) for al in clean_batch_alerts) / len(clean_batch_alerts)
                  if clean_batch_alerts else None)
            detection = hits / n if n else None
            rows_reviewed = n * BATCH_SIZE
        else:
            bad, truth = injector.inject(clean_batches[0], p, rate=0.05 if p != "c" else RATE, seed=2000, reference=ref)
            tr = truth["rows"]
            if p in ("e", "f"):
                # put each copy next to its likely original so the reviewer can compare them
                key = bad[["agency", "complaint_type", "incident_address"]].astype(str).agg("|".join, axis=1)
                order = key.sort_values(kind="stable").index.tolist()
                pos = {r: k for k, r in enumerate(order)}
                ids = sorted({order[j] for t in tr[:10] for j in range(max(0, pos[t] - 2), min(len(order), pos[t] + 3))})
                ids = ids[:LLM_ROWS_PER_PROBLEM]
                ids = sorted(ids, key=lambda r: pos[r])
            else:
                take = tr[: LLM_ROWS_PER_PROBLEM // 2]
                rest = [r for r in rng.choice(len(bad), LLM_ROWS_PER_PROBLEM * 2, replace=False).tolist() if r not in tr]
                ids = sorted(take + rest[: LLM_ROWS_PER_PROBLEM - len(take)])
            try:
                alerts, results = llm_review.review_rows(bad, ids)
            except llm.CacheMiss:
                missing.append(f"{p} rows")
                out.append({"problem": p, "family": "llm", "detection": None})
                continue
            fl = flagged_rows(alerts, p)
            trs = set(tr) & set(ids)
            detection = len(fl & trs) / len(trs) if trs else None
            fa = (len(flagged_rows(clean_alerts, p)) / len(clean_ids)) if clean_alerts is not None else None
            expl = [_llm_explain_score(a.message) for a in alerts if a.problem == p]
            rows_reviewed = len(ids)
        if not results:
            out.append({"problem": p, "family": "llm", "detection": None})
            continue
        tokens_cost = sum(r.cost_usd for r in results)
        latency = sum(r.latency_s for r in results)
        # batch-level review cost is per batch; express it per row of the batch it covers
        out.append({"problem": p, "family": "llm", "detection": detection, "false_alarm": fa,
                    "throughput_rows_s": rows_reviewed / latency if latency else None,
                    "cost_per_m_usd": tokens_cost / rows_reviewed * 1e6,
                    "explains": float(np.mean(expl)) if expl else None,
                    "unit": "batch" if p in BATCH_PROBLEMS else "row", "n_reviewed": rows_reviewed,
                    "calls": len(results)})
    return out, missing


def fmt(v, kind):
    if v is None:
        return "–"
    if kind == "pct":
        return f"{100 * v:.1f}%"
    if kind == "money":
        return f"${v:,.2f}" if v >= 0.01 else f"${v:.4f}"
    if kind == "tp":
        return f"{v:,.0f}" if v < 1e9 else "∞"
    return f"{v:.1f}"


def table(rows) -> str:
    lines = ["| Problem | Family | Detection | False alarm (clean) | Cost / 1M rows | Throughput (rows/s) | Explains (0-3) |",
             "|---|---|---|---|---|---|---|"]
    for p, name in injector.PROBLEMS.items():
        for fam in ("rule", "stat", "llm"):
            r = next((x for x in rows if x["problem"] == p and x["family"] == fam), None)
            if not r or r.get("detection") is None and fam == "llm" and "false_alarm" not in r:
                lines.append(f"| {p}. {name} | {fam} | not recorded | | | | |")
                continue
            unit = "batches" if r.get("unit") == "batch" else "rows"
            lines.append(f"| {p}. {name} | {fam} | {fmt(r['detection'], 'pct')} of {unit} | {fmt(r.get('false_alarm'), 'pct')} | "
                         f"{fmt(r.get('cost_per_m_usd'), 'money')} | {fmt(r.get('throughput_rows_s'), 'tp')} | {fmt(r.get('explains'), 'x')} |")
    return "\n".join(lines)


def run():
    RESULTS.mkdir(exist_ok=True)
    ref, test_clean, profile, dets, clean_batches = setup()
    cpu_rows = run_cpu_detectors(ref, dets, clean_batches)
    llm_rows, missing = run_llm(ref, clean_batches)
    all_rows = cpu_rows + llm_rows
    (RESULTS / "project_b_detectors.json").write_text(json.dumps({"rows": all_rows, "llm_missing": missing}, indent=1, default=str))
    md = (f"{N_BATCHES} test batches x {BATCH_SIZE:,} rows from Sep-Dec 2023, row-level corruption rate {RATE:.0%}. "
          f"Statistical detectors learned from Jan-Aug 2023.\n\n" + table(all_rows))
    if missing:
        md += f"\n\nLLM review not yet recorded for: {', '.join(sorted(set(missing)))}"
    (RESULTS / "project_b_tables.md").write_text(md, encoding="utf-8")
    print(md)
    return all_rows


if __name__ == "__main__":
    run()
