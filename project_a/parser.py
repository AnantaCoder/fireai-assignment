"""Task 3: plain-language description -> TaxInput, or a clarifying question.

Hybrid design:
  1. EXTRACT (LLM): Gemini turns free text (English, Hinglish, terse, messy) into
     a fixed JSON schema of *facts the user stated*. It is told never to infer.
  2. DECIDE (rules): deterministic code converts units, maps city -> metro, and
     decides whether to ask a question. A missing fact triggers a question only
     if it would change the tax: we run the rules engine for every plausible
     value and ask only when the answers differ.

A regex-only extractor (`extract_regex`) is kept as the rules-only baseline, and
the LLM's own suggested question (`llm_question`) is kept so we can measure
"LLM decides everything" against "LLM extracts, rules decide".
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field, replace

from common import llm
from project_a import engine_rules
from project_a.models import TaxInput

CURRENT_FY = "2024-25"
# Sec 10(13A): only these four cities get the 50% limit. Gurgaon/Noida/Bengaluru are NOT metro for HRA.
METRO_CITIES = {"mumbai", "bombay", "delhi", "new delhi", "kolkata", "calcutta", "chennai", "madras"}
NON_METRO_CITIES = {"bangalore", "bengaluru", "pune", "hyderabad", "gurgaon", "gurugram", "noida", "ghaziabad",
                    "ahmedabad", "jaipur", "lucknow", "kochi", "chandigarh", "indore", "navi mumbai", "thane"}


def city_is_metro(city: str) -> bool | None:
    """True / False for a known city, None when we can't tell (e.g. "NCR") - never guess."""
    c = city.lower().strip()
    if c in METRO_CITIES:
        return True
    if c in NON_METRO_CITIES:
        return False
    return None

EXTRACT_PROMPT = """Extract facts from a salaried Indian taxpayer's message. Output JSON only.
Record ONLY what the user actually stated. Use null for anything not mentioned. Never guess.
Understand English, Hindi/Hinglish, abbreviations (L/lakh/LPA = 100000, k/hazaar = 1000, cr/crore = 10000000,
pm/mahina = per month, hl = home loan, "80c full"/"maxed" = 150000).

Return exactly this JSON object (same keys, fill in values):
{{"fy": null, "age": null, "age_category": null,
 "salary": {{"amount": null, "per": null, "kind": null}},
 "annual_bonus": null, "basic_da": null, "hra_received": null, "rent_paid": null,
 "cities": [], "sec80c": null, "sec80ccd_1b": null, "sec80d_self": null, "sec80d_parents": null,
 "parents_senior": null, "home_loan_interest": null, "home_loan_property": null,
 "other_income": [], "contradictions": [], "llm_question": null}}

Field rules:
- fy: "2024-25" or "2025-26" if stated, else null.
- age: integer if an exact age is stated. age_category: "below_60" | "60_to_79" | "80_plus" only if the user states
  a category instead of an age (e.g. "super senior citizen").
- salary.amount: number in rupees as stated; salary.per: "year" or "month";
  salary.kind: "gross" (salary/gross/package stated as salary), "ctc" (CTC), "in_hand" (take-home/net), "unspecified".
- basic_da, hra_received, rent_paid: null, or {{"amount": number, "per": "year" or "month"}}.
  rent_paid amount is 0 if the user says they pay no rent.
- cities: every city where the user lives or rents, as written.
- sec80c, sec80ccd_1b (extra NPS), sec80d_self (insurance for self/spouse/children), sec80d_parents,
  home_loan_interest: annual number, or the string "unknown" if mentioned without an amount, or null if not mentioned.
- parents_senior: true/false if the age of an insured parent is stated, else null.
- home_loan_property: "self_occupied" or "let_out" if stated.
- other_income: list of any of "business", "capital_gains", "rental", "interest", "other" the user mentions.
- contradictions: statements that conflict with each other. A clear self-correction ("actually it's X") is NOT a
  contradiction: use the corrected value.
- llm_question: if YOU think a clarifying question is needed before computing tax, write it; else null.

Message:
\"\"\"{text}\"\"\"
"""


@dataclass
class ParseOutcome:
    action: str                       # "compute" | "clarify" | "out_of_scope"
    inp: TaxInput | None = None
    ask: list[str] = field(default_factory=list)   # fields we need
    question: str | None = None
    assumptions: list[str] = field(default_factory=list)


# ---------------------------------------------------------------- extraction

def extract_llm(text: str, repeat: int = 0) -> tuple[dict, llm.LLMResult]:
    res = llm.call(EXTRACT_PROMPT.format(text=text), tag="a_parser", model=llm.DEFAULT_MODEL,
                   repeat=repeat)
    try:
        ext = res.json()
    except ValueError:
        ext = {}            # malformed answer: decide() will ask for the salary rather than guess
    return ext if isinstance(ext, dict) else {}, res


_NUM = r"(\d+(?:\.\d+)?)\s*(lakh|lac|l|lpa|k|cr|crore|thousand|hazaar)?"


def _amount(num: str, unit: str | None) -> float:
    n = float(num)
    unit = (unit or "").lower()
    if unit in ("lakh", "lac", "l", "lpa"):
        return n * 100000
    if unit in ("k", "thousand", "hazaar"):
        return n * 1000
    if unit in ("cr", "crore"):
        return n * 10000000
    return n


def extract_regex(text: str) -> dict:
    """Rules-only baseline: keyword + number patterns. Deliberately reasonable, not a straw man."""
    t = text.lower().replace(",", "").replace("₹", "").replace("rs.", "").replace("rs ", "")
    out: dict = {"fy": None, "age": None, "age_category": None,
                 "salary": {"amount": None, "per": None, "kind": None}, "annual_bonus": None,
                 "basic_da": None, "hra_received": None, "rent_paid": None, "cities": [],
                 "sec80c": None, "sec80ccd_1b": None, "sec80d_self": None, "sec80d_parents": None,
                 "parents_senior": None, "home_loan_interest": None, "home_loan_property": None,
                 "other_income": [], "contradictions": []}
    if m := re.search(r"fy\s*(20\d\d)-(\d\d)", t):
        out["fy"] = f"{m.group(1)}-{m.group(2)}"
    if m := re.search(r"(?:age|umar)\s*(\d{2})|(\d{2})\s*(?:years? old|y/o|yrs|saal)", t):
        out["age"] = int(m.group(1) or m.group(2))
    per = lambda s: "month" if re.search(r"^\s*(pm|per month|a month|/month|mahin|every month)", s) else "year"
    if m := re.search(r"(?:salary|gross|ctc|package|sal|earn|make)\D{0,25}?" + _NUM, t):
        rest = t[m.end():m.end() + 15]
        kind = "ctc" if "ctc" in t[max(0, m.start() - 20):m.end() + 10] else "gross"
        out["salary"] = {"amount": _amount(m.group(1), m.group(2)), "per": per(rest), "kind": kind}
    for key, pat in [("basic_da", r"basic"), ("hra_received", r"hra"), ("rent_paid", r"rent|kiraya")]:
        if m := re.search(f"(?:{pat})" + r"\D{0,15}?" + _NUM, t):
            out[key] = {"amount": _amount(m.group(1), m.group(2)), "per": per(t[m.end():m.end() + 15])}
    if re.search(r"no rent|rent nahi|don't pay any rent|own (house|flat)", t) and out["rent_paid"] is None:
        out["rent_paid"] = {"amount": 0, "per": "year"}
    for key, pat in [("sec80c", r"80c"), ("sec80ccd_1b", r"nps|80ccd"), ("home_loan_interest", r"interest|hl int")]:
        if m := re.search(f"(?:{pat})" + r"\D{0,15}?" + _NUM, t):
            out[key] = _amount(m.group(1), m.group(2))
    if re.search(r"80c (full|maxed)|maxed out", t):
        out["sec80c"] = 150000
    out["cities"] = [c for c in ["mumbai", "delhi", "kolkata", "chennai", "bangalore", "pune", "hyderabad",
                                 "gurgaon", "noida", "ncr"] if c in t]
    return out


# ---------------------------------------------------------------- decision (rules)

def _annual(v) -> int | None:
    if v is None:
        return None
    if isinstance(v, dict):
        if v.get("amount") is None:
            return None
        return int(round(v["amount"] * (12 if v.get("per") == "month" else 1)))
    return int(round(v))


QUESTIONS = {
    "gross_salary": "What is your annual GROSS salary (as on Form 16, before tax and PF - not CTC or take-home)?",
    "age": "How old are you (or were you on 31 March of the financial year)? Under 60, 60-79 and 80+ are taxed differently in the old regime.",
    "basic_da": "What is your annual basic salary plus DA? It is needed to compute your HRA exemption.",
    "hra_received": "How much HRA does your employer pay you per year (0 if none)?",
    "metro": "Which city is your rented home in? HRA is 50% of basic in Mumbai/Delhi/Kolkata/Chennai and 40% elsewhere.",
    "parents_senior": "Is either of your parents covered by that health insurance aged 60 or above? The 80D limit doubles to Rs 50,000 if so.",
    "sec80c": "How much did you invest under Section 80C (PPF, ELSS, EPF, LIC, etc.) this year?",
    "sec80ccd_1b": "How much did you contribute to NPS beyond 80C (Section 80CCD(1B))?",
    "sec80d_self": "How much health-insurance premium did you pay for yourself and family?",
    "sec80d_parents": "How much health-insurance premium did you pay for your parents?",
    "home_loan_interest": "How much home-loan interest did you pay this year on the house you live in?",
    "rent_paid": "Do you pay rent? If so, how much per month?",
}


def _taxes(inp: TaxInput) -> tuple[int, int]:
    r = engine_rules.compute(inp)
    return r.old.total_tax, r.new.total_tax


def _matters(base: TaxInput, field_name: str, candidates: list) -> bool:
    """Would the answer change depending on this unknown? Run the rules engine for each value."""
    results = {_taxes(replace(base, **{field_name: c})) for c in candidates}
    return len(results) > 1


def decide(ext: dict) -> ParseOutcome:
    assumptions: list[str] = []

    # 1. Out of scope: income heads or property types we do not handle
    other = [o for o in (ext.get("other_income") or []) if o]
    if other or ext.get("home_loan_property") == "let_out":
        what = ", ".join(other) or "a let-out property"
        return ParseOutcome("out_of_scope", question=f"This calculator covers salary income only; it can't handle {what}.")

    # 2. Contradictions are never resolved by guessing
    contradictions = ext.get("contradictions") or []
    if contradictions:
        field_guess = _contradiction_field(" ".join(contradictions))
        return ParseOutcome("clarify", ask=[field_guess],
                            question=f"You said: {contradictions[0]} Which is correct? " + QUESTIONS.get(field_guess, ""))

    # 3. Salary must be an unambiguous annual gross
    sal = ext.get("salary") or {}
    amount = sal.get("amount")
    if amount is None or sal.get("kind") in ("ctc", "in_hand") or amount < 1000:
        return ParseOutcome("clarify", ask=["gross_salary"], question=QUESTIONS["gross_salary"])
    gross = _annual(sal) + int(ext.get("annual_bonus") or 0)

    # 4. Unknown-but-mentioned amounts -> ask
    for key in ("sec80c", "sec80ccd_1b", "sec80d_self", "sec80d_parents", "home_loan_interest"):
        if ext.get(key) == "unknown":
            return ParseOutcome("clarify", ask=[key], question=QUESTIONS[key])

    fy = ext.get("fy") or CURRENT_FY
    if not ext.get("fy"):
        assumptions.append(f"Financial year not stated: computed for FY {CURRENT_FY}.")

    rent = _annual(ext.get("rent_paid"))
    if rent is None:
        rent = 0
        assumptions.append("No rent mentioned: assumed you pay no rent (no HRA exemption).")
    hra = _annual(ext.get("hra_received"))
    basic = _annual(ext.get("basic_da"))
    flags = {city_is_metro(c) for c in (ext.get("cities") or [])}
    metro = flags.pop() if len(flags) == 1 else None   # 0 cities, unknown city, or metro+non-metro -> unknown

    def num(key):
        v = ext.get(key)
        if v is None:
            return 0
        return int(round(v))

    age = ext.get("age")
    age_unknown = age is None
    if age is None and ext.get("age_category"):
        age = {"below_60": 30, "60_to_79": 65, "80_plus": 85}[ext["age_category"]]
        age_unknown = False
    parents_senior = ext.get("parents_senior")

    base = TaxInput(fy=fy, age=age or 30, gross_salary=gross,
                    basic_da=basic if basic is not None else int(gross * 0.4),
                    hra_received=hra if hra is not None else 0, rent_paid=rent, metro=bool(metro),
                    sec80c=num("sec80c"), sec80ccd_1b=num("sec80ccd_1b"), sec80d_self=num("sec80d_self"),
                    sec80d_parents=num("sec80d_parents"), parents_senior=bool(parents_senior),
                    home_loan_interest=num("home_loan_interest"))

    # 5. Ask only about unknowns that change the tax (checked with the rules engine)
    checks = [
        ("age", age_unknown, [30, 65, 85]),
        ("hra_received", rent > 0 and hra is None, [0, int(gross * 0.2)]),
        ("basic_da", rent > 0 and (hra or 0) > 0 and basic is None, [int(gross * f) for f in (0.3, 0.4, 0.5)]),
        ("metro", rent > 0 and metro is None, [True, False]),
        ("parents_senior", parents_senior is None and num("sec80d_parents") > 0, [True, False]),
    ]
    for name, unknown, cands in checks:
        if unknown:
            if _matters(base, name, cands):
                return ParseOutcome("clarify", ask=[name], question=QUESTIONS[name])
            assumptions.append(f"{name} not stated, but it does not change your tax.")
    return ParseOutcome("compute", inp=base, assumptions=assumptions)


def _contradiction_field(text: str) -> str:
    t = text.lower()
    for words, f in [(("age", "senior", "years old", "turn"), "age"), (("rent",), "rent_paid"),
                     (("hra",), "hra_received"), (("80c",), "sec80c"), (("city", "chennai", "pune", "delhi", "mumbai"), "metro")]:
        if any(w in t for w in words):
            return f
    return "gross_salary"


def parse(text: str, repeat: int = 0) -> ParseOutcome:
    """Production path: LLM extraction + rule-based decision."""
    ext, _ = extract_llm(text, repeat)
    return decide(ext)
