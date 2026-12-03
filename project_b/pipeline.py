"""Task 5: the hybrid data-quality pipeline.

    python -m project_b.pipeline

Each stage holds the detector family that WON for that problem in the detector table
(RESULTS_B.md section 2); the LLM is used only where the cheaper checks cannot decide.

Stage 1  SCHEMA GATE (rules, per batch)       a columns, b dtypes. A failing batch is quarantined whole:
                                              every later check would be unreliable on it.
Stage 2  ROW RULES (every row)                c ISO dates, d bounding box, e exact duplicates,
                                              f near-duplicates (same request key within 10 min),
                                              h closed < created, i ZIP prefix vs borough,
                                              (l regex hits go to stage 4)
Stage 3  BATCH STATISTICS (learned)           g null drift per agency vs history, k P(status | resolution template),
                                              j descriptor flagged only if BOTH the allow-list rule and the
                                              classifier agree (fewer false alarms than either alone)
Stage 4  LLM REVIEW (escalated rows only)     l: every PII candidate (regex phone/email hits outside the allow-list
                                              + novel name-like tokens). The LLM confirms or dismisses each;
                                              in real 2023 text almost all candidates are official numbers.
                                              Capped at LLM_CAP rows per batch; overflow stays as unconfirmed alerts.
"""
from __future__ import annotations

import json
import time

import pandas as pd

from common import llm
from project_b import injector
from project_b.detectors import llm_review, rules, stats
from project_b.detectors.base import Alert
from project_b.evaluate import CPU_USD_PER_HOUR, RESULTS, setup

LLM_CAP = 60                       # max PII candidates per batch sent to the LLM (3 calls of 20)
N_PIPELINE_BATCHES = 3


class Pipeline:
    def __init__(self, ref: pd.DataFrame, profile: stats.Profile, use_llm: bool = True):
        self.r = rules.build(ref)
        self.s = stats.build(profile)
        self.use_llm = use_llm

    def run(self, df: pd.DataFrame, tag: str = "b_pipeline") -> dict:
        t0 = time.perf_counter()

        # Stage 1: schema gate. A broken schema makes every later check unreliable, so stop here.
        gate = self.r["a"](df) + self.r["b"](df)
        if gate:
            return {"quarantined": True, "alerts": gate, "cpu_s": time.perf_counter() - t0, "llm": [], "llm_rows": 0}

        # Stage 2: row rules (exact, cheap)
        alerts: list[Alert] = []
        for p in ("c", "d", "e", "f", "h", "i", "l"):
            alerts += self.r[p](df)

        # Stage 3: batch statistics (learned from history)
        for p in ("g", "k"):
            alerts += self.s[p](df)
        # j: flag a row only if the allow-list rule AND the classifier both flag it
        j_rule = {r for a in self.r["j"](df) for r in a.rows}
        j_stat = {r for a in self.s["j"](df) for r in a.rows}
        both = sorted(j_rule & j_stat)
        if both:
            alerts.append(Alert("j", "hybrid", f"{len(both)} rows: descriptor not allowed for the complaint type AND unlikely under the classifier",
                                rows=both, column="complaint_type/descriptor",
                                observed=f"{df.at[both[0], 'complaint_type']} / {df.at[both[0], 'descriptor']}",
                                expected="allowed and likely pair"))

        # PII candidates = regex hits (phones/emails not on the allow-list) + novel name-like tokens.
        # They are held back from the alerts: stage 4 decides which are real.
        regex_alerts = [a for a in alerts if a.problem == "l"]
        alerts = [a for a in alerts if a.problem != "l"]
        regex_rows = {r for a in regex_alerts for r in a.rows}
        candidates = sorted(regex_rows | {r for a in self.s["l"](df) for r in a.rows})
        cpu = time.perf_counter() - t0

        # Stage 4: the LLM confirms or dismisses each PII candidate
        answer = self.ask_llm(df, candidates) if self.use_llm else None
        if answer is None:
            # no LLM (or its answer is not recorded): every candidate goes to a human, unconfirmed
            llm_results = []
            alerts += regex_alerts
            name_only = sorted(set(candidates) - regex_rows)
            if name_only:
                alerts.append(Alert("l", "stat", f"{len(name_only)} rows with novel name-like tokens (unconfirmed)",
                                    rows=name_only, column="resolution_description"))
        else:
            llm_results, llm_alerts = answer
            alerts += llm_alerts
        return {"quarantined": False, "alerts": alerts, "cpu_s": cpu, "llm": llm_results,
                "llm_rows": len(candidates[:LLM_CAP]) if llm_results else 0}

    def ask_llm(self, df: pd.DataFrame, candidates: list[int]):
        """Stage 4. Send up to LLM_CAP candidates to the LLM, 20 rows per call.
        Returns (LLM call results, alerts), or None if an answer is not in the replay cache."""
        to_review, overflow = candidates[:LLM_CAP], candidates[LLM_CAP:]
        results, confirmed, evidence = [], [], {}
        try:
            for k in range(0, len(to_review), llm_review.CHUNK):
                c, ev, res = llm_review.confirm_pii(df, to_review[k:k + llm_review.CHUNK])
                confirmed += c
                evidence.update(ev)
                results.append(res)
        except llm.CacheMiss:
            return None
        alerts = []
        if confirmed:
            ev = evidence.get(confirmed[0], "")
            alerts.append(Alert("l", "hybrid", f"{len(confirmed)} rows: personal data confirmed by LLM (e.g. '{ev}')",
                                rows=sorted(confirmed), column="resolution_description", observed=ev,
                                expected="no personal data"))
        if overflow:                               # over the cap: never silently dropped
            alerts.append(Alert("l", "stat", f"{len(overflow)} more candidate rows over the LLM cap (unconfirmed)",
                                rows=overflow, column="resolution_description"))
        return results, alerts


def real_data_pii_review(ref, profile) -> str:
    """The LLM's real job: adjudicate PII candidates in REAL Sep-Dec 2023 text, where the cheap
    checks fire mostly on official numbers of agencies outside the allow-list."""
    from project_b.schema import load_raw, split_reference_and_test, to_typed
    _, test = split_reference_and_test(to_typed(load_raw()))
    pipe = Pipeline(ref, profile)
    regex = {r for a in pipe.r["l"](test) for r in a.rows}
    cands = sorted(regex | {r for a in pipe.s["l"](test) for r in a.rows})
    confirmed, evidence, cost, calls = [], {}, 0.0, 0
    try:
        for k in range(0, len(cands), llm_review.CHUNK):
            c, ev, res = llm_review.confirm_pii(test, cands[k:k + llm_review.CHUNK], tag="b_real_pii")
            confirmed += c
            evidence.update(ev)
            cost += res.cost_usd
            calls += 1
    except llm.CacheMiss:
        return f"Real-data PII review not recorded yet ({len(cands)} candidates in {len(test):,} real rows)."
    ex = "; ".join(f"row {r}: '{evidence[r]}'" for r in confirmed[:3]) or "none"
    return (f"**LLM on real flagged rows (Sep-Dec 2023, {len(test):,} rows):** cheap checks nominated {len(cands)} rows "
            f"({len(regex)} regex, {len(cands) - len(regex)} name-like only); the LLM confirmed **{len(confirmed)}** as personal data "
            f"and dismissed {len(cands) - len(confirmed)} (agency hotlines, state-agency numbers, boilerplate). "
            f"Confirmed examples: {ex}. Cost: {calls} calls, ${cost:.4f}.")


def measure(pipe: Pipeline, ref, batches) -> dict:
    totals = {"cpu_s": 0.0, "llm_usd": 0.0, "llm_rows": 0, "rows": 0, "llm_latency_s": 0.0, "llm_calls": 0}
    per_problem = {p: {"caught": 0, "total": 0} for p in injector.PROBLEMS}
    clean_alerts = {p: 0 for p in injector.PROBLEMS}
    clean_rows = 0

    def account(out, n):
        totals["cpu_s"] += out["cpu_s"]
        totals["rows"] += n
        totals["llm_rows"] += out.get("llm_rows", 0)
        totals["llm_calls"] += len(out["llm"])
        totals["llm_usd"] += sum(r.cost_usd for r in out["llm"])
        totals["llm_latency_s"] += sum(r.latency_s for r in out["llm"])

    for i, b in enumerate(batches):
        for p in injector.PROBLEMS:            # one corrupted copy of the batch per problem type
            bad, truth = injector.inject(b, p, rate=0.02, seed=5000 + i, reference=ref)
            out = pipe.run(bad)
            account(out, len(bad))
            mine = [a for a in out["alerts"] if a.problem == p]
            if p in injector.BATCH_LEVEL:
                per_problem[p]["total"] += 1
                per_problem[p]["caught"] += bool(mine) or (out["quarantined"] and p in "ab")
            else:
                fl = {r for a in mine for r in a.rows}
                if "pairs" in truth:
                    per_problem[p]["caught"] += sum(bool(fl & set(pr)) for pr in truth["pairs"])
                    per_problem[p]["total"] += len(truth["pairs"])
                else:
                    per_problem[p]["caught"] += len(fl & set(truth["rows"]))
                    per_problem[p]["total"] += len(truth["rows"])
        out = pipe.run(b)                      # and the clean batch itself
        account(out, len(b))
        clean_rows += len(b)
        for a in out["alerts"]:
            clean_alerts[a.problem] += len(a.rows) if a.rows else 1
    totals["cpu_per_m"] = totals["cpu_s"] / totals["rows"] * 1e6 / 3600 * CPU_USD_PER_HOUR
    totals["llm_per_m"] = totals["llm_usd"] / totals["rows"] * 1e6
    totals["cpu_rows_s"] = totals["rows"] / totals["cpu_s"]
    return {"per_problem": per_problem, "clean_alerts": clean_alerts, "clean_rows": clean_rows, "totals": totals}


def run():
    ref, test_clean, profile, dets, clean_batches = setup()
    batches = clean_batches[:N_PIPELINE_BATCHES]
    res = {"no_llm": measure(Pipeline(ref, profile, use_llm=False), ref, batches),
           "with_llm": measure(Pipeline(ref, profile, use_llm=True), ref, batches)}
    a, b = res["no_llm"], res["with_llm"]
    lines = [f"{len(batches)} clean test batches x 2,000 rows; each corrupted once per problem type (2% of rows), plus the clean batch.",
             "", "| Problem | Caught: rules + stats only | Caught: full hybrid (with LLM) | False alarms on clean rows: without LLM / with LLM |",
             "|---|---|---|---|"]
    for p, name in injector.PROBLEMS.items():
        cells = []
        for r in (a, b):
            d = r["per_problem"][p]
            cells.append(f"{d['caught']}/{d['total']} ({100 * d['caught'] / max(1, d['total']):.0f}%)")
        lines.append(f"| {p}. {name} | {cells[0]} | {cells[1]} | {a['clean_alerts'][p]} / {b['clean_alerts'][p]} "
                     f"(of {a['clean_rows']:,}) |")
    for label, r in (("Rules + stats only", a), ("Full hybrid", b)):
        t = r["totals"]
        lines.append(f"\n**{label}:** CPU ${t['cpu_per_m']:.4f} + LLM ${t['llm_per_m']:.2f} = **${t['cpu_per_m'] + t['llm_per_m']:.2f} per 1M rows**; "
                     f"LLM saw {100 * t['llm_rows'] / max(1, t['rows']):.2f}% of rows ({t['llm_calls']} calls, {t['llm_latency_s']:.0f}s); "
                     f"CPU throughput {t['cpu_rows_s']:,.0f} rows/s on this laptop.")
    lines += ["", real_data_pii_review(ref, profile)]
    md = "\n".join(lines)
    RESULTS.mkdir(exist_ok=True)
    (RESULTS / "project_b_pipeline.md").write_text(md, encoding="utf-8")
    (RESULTS / "project_b_pipeline.json").write_text(json.dumps(res, indent=1))
    print(md)


if __name__ == "__main__":
    run()
