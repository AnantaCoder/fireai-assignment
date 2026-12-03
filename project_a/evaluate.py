"""Task 4 (and Task 5 measurements): grade every implementation on the frozen test suite.

    python -m project_a.evaluate            # replay recorded LLM answers (default)
    LLM_MODE=record python -m project_a.evaluate   # call Gemini for anything not yet recorded

Writes results/project_a.json and results/project_a_tables.md.
LLM variants run on a fixed stratified sample (free-tier quota); the sample ids
are deterministic so replay always grades the same cases.
"""
from __future__ import annotations

import json
import os
import statistics
import time
from collections import defaultdict
from pathlib import Path

from common import llm
from project_a import engine_compiled, engine_llm, engine_rules, parser
from project_a.models import TaxInput

ROOT = Path(__file__).resolve().parent.parent
TESTS = Path(__file__).parent / "tests"
RESULTS = ROOT / "results"
LLM_SAMPLE = int(os.getenv("A_LLM_SAMPLE", "40"))
REPEATS = 10
DETERMINISM_IDS = 3          # how many inputs get the 10x repeat test


def load_cases(fy: str) -> list[dict]:
    return json.loads((TESTS / f"cases_fy{fy.replace('-', '_')}.json").read_text(encoding="utf-8"))


def stratified_sample(cases: list[dict], n: int) -> list[dict]:
    """Round-robin over categories so every kind of edge case is represented."""
    by_cat = defaultdict(list)
    for c in cases:
        by_cat[c["category"]].append(c)
    out, i = [], 0
    while len(out) < min(n, len(cases)):
        for cat in sorted(by_cat):
            if i < len(by_cat[cat]) and len(out) < n:
                out.append(by_cat[cat][i])
        i += 1
    return out


def is_exact(got: dict, exp: dict) -> bool:
    try:
        return (got["old"]["total_tax"] == exp["old_tax"] and got["new"]["total_tax"] == exp["new_tax"]
                and got["old"]["taxable_income"] == exp["old_taxable"]
                and got["new"]["taxable_income"] == exp["new_taxable"])
    except (KeyError, TypeError):
        return False


def pct(a, b):
    return f"{100 * a / b:.1f}%" if b else "n/a"


# ---------------------------------------------------------------- per implementation

def eval_rules(cases):
    lat, ok, traced, wrong = [], 0, 0, []
    for c in cases:
        t0 = time.perf_counter()
        r = engine_rules.compute(TaxInput.from_dict(c["input"]))
        lat.append(time.perf_counter() - t0)
        got = {"old": {"total_tax": r.old.total_tax, "taxable_income": r.old.taxable_income},
               "new": {"total_tax": r.new.total_tax, "taxable_income": r.new.taxable_income}}
        if is_exact(got, c["expected"]):
            ok += 1
        else:
            wrong.append(c["id"])
        traced += engine_rules.trace_ok(r.old) and engine_rules.trace_ok(r.new)
    # determinism: 10 runs on the same inputs
    det = all(len({engine_rules.compute(TaxInput.from_dict(c["input"])).old.total_tax for _ in range(REPEATS)}) == 1
              for c in cases[:DETERMINISM_IDS])
    return {"n": len(cases), "exact": ok, "traced": traced, "cited": traced, "wrong_ids": wrong,
            "deterministic": f"yes ({DETERMINISM_IDS} inputs x {REPEATS}: 1 distinct answer each)" if det else "NO",
            "latency_ms_p50": 1000 * statistics.median(lat), "latency_ms_p95": 1000 * sorted(lat)[int(0.95 * len(lat))],
            "cost_per_1000_usd": 0.0}


def eval_compiled(cases, variant=""):
    lat, ok, traced, wrong, errors, cited = [], 0, 0, [], 0, 0
    for c in cases:
        t0 = time.perf_counter()
        try:
            got = engine_compiled.compute(TaxInput.from_dict(c["input"]), variant)
        except engine_compiled.UnsupportedYear:
            raise
        except Exception as e:  # generated code may crash on an input: a loud failure
            got, errors = {"error": str(e)}, errors + 1
        lat.append(time.perf_counter() - t0)
        if is_exact(got, c["expected"]):
            ok += 1
        else:
            wrong.append(c["id"])
        if "error" not in got:
            fy = c["input"]["fy"]
            parts = [engine_llm.trace_parts(got[r], fy) for r in ("old", "new")]
            cited += all(p[0] for p in parts)
            traced += all(p[0] and p[1] for p in parts)
    det = all(len({json.dumps(engine_compiled.compute(TaxInput.from_dict(c["input"]), variant), sort_keys=True)
                   for _ in range(REPEATS)}) == 1 for c in cases[:DETERMINISM_IDS])
    return {"n": len(cases), "exact": ok, "traced": traced, "cited": cited, "wrong_ids": wrong, "crashes": errors,
            "deterministic": f"yes ({DETERMINISM_IDS} inputs x {REPEATS})" if det else "NO",
            "latency_ms_p50": 1000 * statistics.median(lat), "latency_ms_p95": 1000 * sorted(lat)[int(0.95 * len(lat))],
            "cost_per_1000_usd": 0.0}


def eval_llm_query(cases, tag="a_query_time", rules_override=None, n=None):
    sample = stratified_sample(cases, n or LLM_SAMPLE)
    ok, traced, wrong, lat, costs, errors, missing, cited = 0, 0, [], [], [], 0, 0, 0
    for c in sample:
        try:
            got, res = engine_llm.compute(TaxInput.from_dict(c["input"]), tag=tag, rules_override=rules_override)
        except llm.CacheMiss:
            missing += 1
            continue
        lat.append(res.latency_s)
        costs.append(res.cost_usd)
        if "error" in got:
            errors += 1
        if is_exact(got, c["expected"]):
            ok += 1
        else:
            wrong.append({"id": c["id"], "category": c["category"], "expected": c["expected"],
                          "got": {r: {k: got.get(r, {}).get(k) for k in ("taxable_income", "total_tax")}
                                  for r in ("old", "new")} if "error" not in got else got})
        if "error" not in got:
            fy = c["input"]["fy"]
            parts = [engine_llm.trace_parts(got.get(r, {}), fy) for r in ("old", "new")]
            cited += all(p[0] for p in parts)
            traced += all(p[0] and p[1] for p in parts)
    graded = len(sample) - missing
    # determinism: same input 10x (repeat index makes each a separate live call)
    det_rows = []
    for c in sample[:DETERMINISM_IDS]:
        answers = []
        for k in range(REPEATS):
            try:
                got, _ = engine_llm.compute(TaxInput.from_dict(c["input"]), repeat=k, tag=tag,
                                            rules_override=rules_override)
                answers.append((got.get("old", {}).get("total_tax"), got.get("new", {}).get("total_tax")))
            except llm.CacheMiss:
                pass
        if answers:
            exp = (c["expected"]["old_tax"], c["expected"]["new_tax"])
            det_rows.append({"id": c["id"], "runs": len(answers), "distinct": len(set(answers)),
                             "correct_runs": sum(a == exp for a in answers)})
    return {"n": graded, "not_recorded": missing, "exact": ok, "traced": traced, "cited": cited, "wrong": wrong,
            "unparseable": errors, "determinism": det_rows,
            "latency_s_p50": statistics.median(lat) if lat else None,
            "latency_s_p95": sorted(lat)[int(0.95 * len(lat))] if lat else None,
            "cost_per_1000_usd": 1000 * statistics.mean(costs) if costs else None,
            "tokens_note": "list-price estimate; actual spend on free tier is $0"}


# ---------------------------------------------------------------- parser

def _band(age):
    return None if age is None else ("below_60" if age < 60 else "60_to_79" if age < 80 else "80_plus")


def _fields_match(inp: TaxInput | None, exp: dict) -> bool:
    if inp is None:
        return False
    d = inp.to_dict()
    for k, v in exp.items():
        if k == "age_band":
            if _band(inp.age) != v:
                return False
        elif d.get(k) != v:
            return False
    return True


def _llm_only_outcome(ext: dict) -> parser.ParseOutcome:
    """'LLM decides everything': trust the LLM's own question/flags, no rule checks."""
    if ext.get("other_income") or ext.get("home_loan_property") == "let_out":
        return parser.ParseOutcome("out_of_scope")
    if ext.get("llm_question"):
        return parser.ParseOutcome("clarify", ask=[parser._contradiction_field(ext["llm_question"])],
                                   question=ext["llm_question"])
    sal = ext.get("salary") or {}
    def a(v):
        return parser._annual(v) or 0
    def n(k):
        v = ext.get(k)
        return int(v) if isinstance(v, (int, float)) else 0
    age = ext.get("age") or {"below_60": 30, "60_to_79": 65, "80_plus": 85}.get(ext.get("age_category"), 30)
    flags = {parser.city_is_metro(c) for c in ext.get("cities") or []}
    return parser.ParseOutcome("compute", inp=TaxInput(
        fy=ext.get("fy") or parser.CURRENT_FY, age=age,
        gross_salary=a(sal) + int(ext.get("annual_bonus") or 0), basic_da=a(ext.get("basic_da")),
        hra_received=a(ext.get("hra_received")), rent_paid=a(ext.get("rent_paid")), metro=True in flags,
        sec80c=n("sec80c"), sec80ccd_1b=n("sec80ccd_1b"), sec80d_self=n("sec80d_self"),
        sec80d_parents=n("sec80d_parents"), parents_senior=bool(ext.get("parents_senior")),
        home_loan_interest=n("home_loan_interest")))


def score_outcome(o: parser.ParseOutcome, exp: dict) -> dict:
    action_ok = o.action == exp["action"]
    if exp["action"] == "compute":
        full_ok = action_ok and _fields_match(o.inp, exp["fields"])
    elif exp["action"] == "clarify":
        full_ok = action_ok and bool(set(o.ask) & set(exp["ask"]))
    else:
        full_ok = action_ok
    return {"action_ok": action_ok, "full_ok": full_ok,
            "guessed": exp["action"] != "compute" and o.action == "compute"}


def eval_parser():
    descs = json.loads((TESTS / "descriptions.json").read_text(encoding="utf-8"))
    variants = {"regex + rules": [], "LLM only": [], "LLM extract + rules decide (hybrid)": []}
    lat, costs, missing, details = [], [], 0, []
    for d in descs:
        variants["regex + rules"].append(score_outcome(parser.decide(parser.extract_regex(d["text"])), d["expect"]))
        try:
            ext, res = parser.extract_llm(d["text"])
        except llm.CacheMiss:
            missing += 1
            continue
        lat.append(res.latency_s)
        costs.append(res.cost_usd)
        hyb = parser.decide(ext)
        variants["LLM only"].append(score_outcome(_llm_only_outcome(ext), d["expect"]))
        s = score_outcome(hyb, d["expect"])
        variants["LLM extract + rules decide (hybrid)"].append(s)
        if not s["full_ok"]:
            details.append({"id": d["id"], "style": d["style"], "expected": d["expect"],
                            "got": {"action": hyb.action, "ask": hyb.ask,
                                    "inp": hyb.inp.to_dict() if hyb.inp else None}})
    # determinism of extraction: 10 repeats on 3 descriptions
    det = []
    for d in descs[:DETERMINISM_IDS]:
        outs = []
        for k in range(REPEATS):
            try:
                ext, _ = parser.extract_llm(d["text"], repeat=k)
                o = parser.decide(ext)
                outs.append(json.dumps([o.action, o.ask, o.inp.to_dict() if o.inp else None], sort_keys=True))
            except llm.CacheMiss:
                pass
        if outs:
            det.append({"id": d["id"], "runs": len(outs), "distinct": len(set(outs))})
    summary = {}
    for name, rows in variants.items():
        n = len(rows)
        summary[name] = {"n": n, "action_acc": sum(r["action_ok"] for r in rows), "full_acc": sum(r["full_ok"] for r in rows),
                         "guessed_instead_of_asking": sum(r["guessed"] for r in rows)}
    return {"variants": summary, "not_recorded": missing, "failures_hybrid": details, "determinism": det,
            "latency_s_p50": statistics.median(lat) if lat else None,
            "cost_per_1000_usd": 1000 * statistics.mean(costs) if costs else None}


# ---------------------------------------------------------------- report

def table_main(res: dict, fy: str) -> str:
    rows = ["| Implementation | Rupee-exact | Deterministic (10 runs) | Latency p50 / p95 | Cost per 1,000 requests* | Every line cites a clause / lines reconcile to the tax |",
            "|---|---|---|---|---|---|"]
    r = res["rules"]
    rows.append(f"| (a) Hand-coded rules | {r['exact']}/{r['n']} ({pct(r['exact'], r['n'])}) | {r['deterministic']} | "
                f"{r['latency_ms_p50']:.2f} ms / {r['latency_ms_p95']:.2f} ms | ~$0 (CPU only) | {pct(r['cited'], r['n'])} / {pct(r['traced'], r['n'])} |")
    q = res.get("llm_query")
    if q and q["n"]:
        det = "; ".join(f"{d['id']}: {d['distinct']} distinct / {d['runs']} runs ({d['correct_runs']} correct)" for d in q["determinism"]) or "not recorded"
        rows.append(f"| (b) LLM at query time | {q['exact']}/{q['n']} ({pct(q['exact'], q['n'])}) | {det} | "
                    f"{q['latency_s_p50']:.1f} s / {q['latency_s_p95']:.1f} s | ${q['cost_per_1000_usd']:.2f} | {pct(q['cited'], q['n'])} / {pct(q['traced'], q['n'])} |")
    else:
        rows.append("| (b) LLM at query time | not recorded yet | | | | |")
    for key, label in [("compiled_raw", "(c) LLM-compiled, raw (before review)"), ("compiled", "(c) LLM-compiled, after review")]:
        c = res.get(key)
        if c:
            rows.append(f"| {label} | {c['exact']}/{c['n']} ({pct(c['exact'], c['n'])}) | {c['deterministic']} | "
                        f"{c['latency_ms_p50']:.2f} ms / {c['latency_ms_p95']:.2f} ms | ~$0 at runtime (one-time compile) | {pct(c['cited'], c['n'])} / {pct(c['traced'], c['n'])} |")
        else:
            rows.append(f"| {label} | not built yet | | | | |")
    return f"**FY {fy}**\n\n" + "\n".join(rows)


def table_parser(p: dict) -> str:
    rows = ["| Parser variant | Correct action (compute / clarify / out-of-scope) | Fully correct (fields or right question) | Guessed instead of asking |",
            "|---|---|---|---|"]
    for name, s in p["variants"].items():
        if s["n"]:
            rows.append(f"| {name} | {s['action_acc']}/{s['n']} | {s['full_acc']}/{s['n']} | {s['guessed_instead_of_asking']} |")
    extra = ""
    if p["latency_s_p50"] is not None:
        det = "; ".join(f"{d['id']}: {d['distinct']} distinct / {d['runs']}" for d in p["determinism"])
        extra = (f"\n\nLLM extraction: p50 latency {p['latency_s_p50']:.1f} s, ${p['cost_per_1000_usd']:.2f} per 1,000 "
                 f"descriptions (list price). Determinism of final outcome over {REPEATS} runs: {det}.")
    if p["not_recorded"]:
        extra += f"\n\n({p['not_recorded']} descriptions not yet recorded with the LLM.)"
    return "\n".join(rows) + extra


def run(fys=("2024-25",)) -> dict:
    RESULTS.mkdir(exist_ok=True)
    out = {}
    for fy in fys:
        cases = load_cases(fy)
        res = {"rules": eval_rules(cases), "llm_query": eval_llm_query(cases)}
        for key, variant in [("compiled_raw", "_generated"), ("compiled", "")]:
            try:
                res[key] = eval_compiled(cases, variant)
            except engine_compiled.UnsupportedYear:
                res[key] = None
        out[fy] = res
    md_task5 = ""
    if "2025-26" in fys:
        # Task 5 silent-failure probe: FY 2025-26 questions, but nobody updated the LLM's rule text.
        stale = eval_llm_query(load_cases("2025-26"), tag="a_query_time_stale",
                               rules_override=engine_llm.rule_text("2024-25"), n=20)
        out["task5_stale_llm"] = stale
        if stale["n"]:
            silent = sum(1 for w in stale["wrong"] if "error" not in w["got"])
            md_task5 = (f"\n\n**Task 5 silent-failure probe** — (b) asked FY 2025-26 questions with the *old* FY 2024-25 rule text "
                        f"(i.e. someone forgot to update it): {stale['exact']}/{stale['n']} correct, "
                        f"{silent} wrong answers returned with no error.")
    out["parser"] = eval_parser()
    (RESULTS / "project_a.json").write_text(json.dumps(out, indent=1, default=str), encoding="utf-8")
    md = "\n\n".join(table_main(out[fy], fy) for fy in fys) + md_task5 + "\n\n" + table_parser(out["parser"])
    (RESULTS / "project_a_tables.md").write_text(md, encoding="utf-8")
    print(md)
    return out


if __name__ == "__main__":
    run()
