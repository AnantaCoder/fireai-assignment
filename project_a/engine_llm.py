"""Implementation (b): LLM at query time.

For every request, Gemini reads the rule text for the financial year plus the
user's structured profile and computes both regimes itself. No arithmetic is
done in Python - that is the point of this variant.

Returns a dict shaped like TaxResult (old/new taxable_income, total_tax, lines,
recommended) plus the raw LLMResult so latency, tokens and cost can be measured.
"""
from __future__ import annotations

import json
import re
from pathlib import Path

from common import llm
from project_a.models import TaxInput

TEXT_DIR = Path(__file__).parent / "rules" / "text"

PROMPT = """You are an Indian income-tax calculator for a resident salaried individual.
Use ONLY the rule text below. Compute tax for FY {fy} under BOTH the old regime and the new regime.

=== RULE TEXT ===
{rules}
=== END RULE TEXT ===

Taxpayer profile (annual amounts in rupees):
{profile}

Field meanings: gross_salary = total salary incl. HRA; basic_da = basic + DA (salary for HRA);
metro = lives in Mumbai/Kolkata/Delhi/Chennai; sec80d_self = premium for self/spouse/children;
sec80d_parents = premium for parents; parents_senior = a parent is 60+;
home_loan_interest = interest on a self-occupied house.

Return ONLY JSON with this shape:
{{
 "old": {{"taxable_income": int, "total_tax": int,
          "lines": [{{"label": str, "amount": number, "clause": "<clause ID in square brackets from the rule text, e.g. S80C>"}}]}},
 "new": {{ same shape }},
 "recommended": "old" | "new",
 "explanation": str
}}
"lines" must list every step from gross salary to taxable income and from slab tax to the final tax
(signed amounts: deductions and rebates negative), so that the steps reproduce the totals exactly.
total_tax is the final tax payable after rebate, surcharge, cess and rounding.
"""


def rule_text(fy: str) -> str:
    path = TEXT_DIR / f"fy{fy.replace('-', '_')}.md"
    if not path.exists():
        # Deliberately NOT raising: this mirrors how a naive query-time LLM design
        # behaves when nobody updates its source text - the model answers anyway.
        return "(No rule text supplied for this year. Use your knowledge of the law.)"
    return path.read_text(encoding="utf-8")


def build_prompt(inp: TaxInput, rules_override: str | None = None) -> str:
    profile = {k: v for k, v in inp.to_dict().items() if k != "fy"}
    return PROMPT.format(fy=inp.fy, rules=rules_override or rule_text(inp.fy),
                         profile=json.dumps(profile, indent=1))


def compute(inp: TaxInput, repeat: int = 0, tag: str = "a_query_time",
            rules_override: str | None = None, model: str | None = None):
    res = llm.call(build_prompt(inp, rules_override), tag=tag, repeat=repeat, model=model)
    try:
        out = res.json()
        for reg in ("old", "new"):
            out[reg]["taxable_income"] = int(round(float(out[reg]["taxable_income"])))
            out[reg]["total_tax"] = int(round(float(out[reg]["total_tax"])))
    except Exception as e:  # malformed output is a (loud) failure, counted as wrong
        out = {"error": f"unparseable LLM output: {e}"}
    return out, res


def trace_parts(reg: dict, fy: str) -> tuple[bool, bool]:
    """Two separate questions: (1) does every line cite a real clause ID from the rule text?
    (2) do the tax lines add up exactly to the reported tax (no subtotal lines, nothing missing)?"""
    valid = set(re.findall(r"## \[([^\]]+)\]", rule_text(fy)))
    lines = reg.get("lines") or []
    if not lines:
        return False, False
    ids = [str(l.get("clause", "")).strip("[] ") for l in lines]
    cited = all(i in valid for i in ids)
    income_ids = ("S17", "S10", "S16", "S24", "S80", "S288A")
    try:
        tax_total = sum(float(l["amount"]) for l, i in zip(lines, ids) if not i.startswith(income_ids))
        sums = abs(tax_total - reg["total_tax"]) < 1
    except Exception:
        sums = False
    return cited, sums


def trace_ok(reg: dict, fy: str) -> bool:
    """Same standard as the rules engine: every line cites a real clause AND the lines reconcile."""
    return all(trace_parts(reg, fy))
