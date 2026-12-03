"""Implementation (a): hand-coded rules.

The numbers (slabs, caps, rates) live in rules/fy*.yaml. This file holds the
*order* of the computation, which the Income-tax Act fixes:

  gross salary
  - HRA exemption           (old regime only)
  - standard deduction
  - home-loan interest      (old regime only)
  = gross total income
  - Chapter VI-A deductions (old regime only: 80C, 80CCD(1B), 80D)
  = total income, rounded to Rs 10
  -> slab tax -> 87A rebate -> surcharge (with marginal relief) -> 4% cess
  = tax, rounded to Rs 10

All arithmetic uses fractions so there is no floating-point drift; every
rupee is recorded as a Line with the clause that produced it.
"""
from __future__ import annotations

import math
from fractions import Fraction as F
from functools import lru_cache
from pathlib import Path

import yaml

from project_a.models import Line, RegimeResult, TaxInput, TaxResult

RULES_DIR = Path(__file__).parent / "rules"


class UnsupportedYear(ValueError):
    """Raised for a financial year we have no rules for - fail loudly, never guess."""


@lru_cache(maxsize=None)
def load_rules(fy: str) -> dict:
    path = RULES_DIR / f"fy{fy.replace('-', '_')}.yaml"
    if not path.exists():
        raise UnsupportedYear(f"No rules file for FY {fy} (expected {path.name})")
    return yaml.safe_load(path.read_text(encoding="utf-8"))


# ---------------------------------------------------------------- helpers

def round_to_10(x: F) -> int:
    """Sec 288A/288B: drop paise, then round to the nearest Rs 10 (5 rounds up)."""
    rupees = math.floor(x)
    return int(F(rupees, 10) + F(1, 2)) * 10 if rupees >= 0 else 0


def slab_tax(income: F, slabs: list) -> tuple[F, list[tuple[int, int | None, float, F]]]:
    """Tax on `income` under progressive slabs. Returns total and per-slab parts."""
    total, parts = F(0), []
    for lo, hi, rate in slabs:
        if income <= lo:
            break
        top = income if hi is None else min(income, F(hi))
        part = (top - lo) * F(str(rate))
        parts.append((lo, hi, rate, part))
        total += part
    return total, parts


def age_band(age: int) -> str:
    return "below_60" if age < 60 else ("60_to_79" if age < 80 else "80_plus")


def money(x: F) -> float:
    return round(float(x), 2)


def fmt(n) -> str:
    """Indian digit grouping: 1234567 -> 12,34,567."""
    n = int(round(n))
    s, neg = str(abs(n)), n < 0
    if len(s) > 3:
        head, tail = s[:-3], s[-3:]
        groups = []
        while len(head) > 2:
            groups.insert(0, head[-2:])
            head = head[:-2]
        if head:
            groups.insert(0, head)
        s = ",".join(groups + [tail])
    return ("-" if neg else "") + s


# ---------------------------------------------------------------- deductions

def hra_exemption(inp: TaxInput, rule: dict) -> F:
    if inp.hra_received <= 0 or inp.rent_paid <= 0:
        return F(0)
    salary = F(inp.basic_da)
    pct = rule["metro_pct"] if inp.metro else rule["non_metro_pct"]
    return max(F(0), min(
        F(inp.hra_received),
        F(inp.rent_paid) - salary * F(str(rule["rent_excess_pct"])),
        salary * F(str(pct)),
    ))


def sec80d_amount(inp: TaxInput, rule: dict) -> F:
    self_cap = rule["self_senior_cap"] if inp.age >= 60 else rule["self_cap"]
    parents_cap = rule["parents_senior_cap"] if inp.parents_senior else rule["parents_cap"]
    return F(min(inp.sec80d_self, self_cap) + min(inp.sec80d_parents, parents_cap))


# ---------------------------------------------------------------- one regime

def income_steps(inp: TaxInput, rules: dict, regime: str) -> tuple[int, list[Line]]:
    """Part 1: gross salary -> taxable income. Returns (taxable income, lines)."""
    rc = rules["regimes"][regime]
    ded = rules["deductions"]
    allowed = set(rc["allowed"])          # old regime: everything; new regime: standard deduction only
    lines: list[Line] = []

    # Step 1: start from gross salary
    gross = F(inp.gross_salary)
    lines.append(Line("Gross salary", money(gross), "Sec 15/17(1) - salary income"))
    salary = gross

    # Step 2: HRA exemption (old regime only)
    if "hra" in allowed:
        hra = min(hra_exemption(inp, ded["hra"]), salary)
        if hra:
            salary -= hra
            lines.append(Line("HRA exemption", -money(hra), ded["hra"]["clause"]))

    # Step 3: standard deduction (50,000 old / 75,000 new)
    sd = min(F(rc["standard_deduction"]["amount"]), salary)
    if sd:
        salary -= sd
        lines.append(Line("Standard deduction", -money(sd), rc["standard_deduction"]["clause"]))

    # Step 4: home-loan interest on a self-occupied house (old regime only), set off against salary
    gti = salary
    if "home_loan_interest" in allowed and inp.home_loan_interest > 0:
        hp = min(F(inp.home_loan_interest), F(ded["home_loan_interest"]["cap"]), gti)
        gti -= hp
        lines.append(Line("Home-loan interest (self-occupied)", -money(hp), ded["home_loan_interest"]["clause"]))

    # Step 5: Chapter VI-A deductions (old regime only), each capped, never below zero income
    chapter_via = [
        ("sec80c", "Sec 80C investments", F(min(inp.sec80c, ded["sec80c"]["cap"]))),
        ("sec80ccd_1b", "Sec 80CCD(1B) NPS", F(min(inp.sec80ccd_1b, ded["sec80ccd_1b"]["cap"]))),
        ("sec80d", "Sec 80D health insurance", sec80d_amount(inp, ded["sec80d"])),
    ]
    total_income = gti
    for key, label, amt in chapter_via:
        if key in allowed and amt > 0:
            amt = min(amt, total_income)
            total_income -= amt
            lines.append(Line(label, -money(amt), ded[key]["clause"]))

    # Step 6: round taxable income to the nearest Rs 10
    taxable = round_to_10(total_income)
    if taxable != total_income:
        lines.append(Line("Rounding of total income", money(taxable - total_income), rules["rounding"]["income_clause"]))
    return taxable, lines


def tax_steps(taxable: int, inp: TaxInput, rules: dict, regime: str) -> tuple[int, list[Line]]:
    """Part 2: taxable income -> tax. Returns (tax, lines)."""
    rc = rules["regimes"][regime]
    ti = F(taxable)
    lines: list[Line] = []

    # Step 7: slab tax (old regime: the slabs depend on age)
    slab_block = rc["slabs_by_age"][age_band(inp.age)] if "slabs_by_age" in rc else rc["slabs"]
    tax, parts = slab_tax(ti, slab_block["slabs"])
    for lo, hi, rate, part in parts:
        if part:
            band = f"{fmt(lo)}-{fmt(hi) if hi else 'above'} @ {rate:.0%}"
            lines.append(Line(f"Slab tax {band}", money(part), slab_block["clause"]))

    # Step 8: Sec 87A rebate. At or below the limit the tax is cut (up to max_rebate).
    # New regime only: just above the limit, tax may not exceed the income above the limit (marginal relief).
    rb = rc["rebate_87a"]
    if ti <= rb["income_limit"]:
        rebate = min(tax, F(rb["max_rebate"]))
        if rebate:
            lines.append(Line("Rebate u/s 87A", -money(rebate), rb["clause"]))
            tax -= rebate
    elif rb["marginal_relief"] and tax > ti - rb["income_limit"]:
        relief = tax - (ti - rb["income_limit"])
        lines.append(Line("Marginal relief on 87A rebate", -money(relief), rb["relief_clause"]))
        tax -= relief

    # Step 9: surcharge above 50L / 1Cr / 2Cr / 5Cr, with marginal relief
    surcharge = F(0)
    bands = rc["surcharge"]["bands"]                       # [[threshold, rate], ...] lowest first
    crossed = [i for i, (threshold, _) in enumerate(bands) if ti > threshold]
    if crossed:
        i = crossed[-1]                                    # the highest band this income is above
        threshold, rate = bands[i]
        surcharge = tax * F(str(rate))
        lines.append(Line(f"Surcharge @ {rate:.0%}", money(surcharge), rc["surcharge"]["clause"]))
        # Marginal relief: crossing a threshold by Rs X may not cost more than Rs X extra.
        # Ceiling = (tax + surcharge AT the threshold, at the lower band's rate) + (income above the threshold)
        lower_rate = F(str(bands[i - 1][1])) if i > 0 else F(0)
        tax_at_threshold, _ = slab_tax(F(threshold), slab_block["slabs"])
        ceiling = tax_at_threshold * (1 + lower_rate) + (ti - threshold)
        if tax + surcharge > ceiling:
            relief = tax + surcharge - ceiling
            surcharge -= relief
            lines.append(Line("Marginal relief on surcharge", -money(relief), rc["surcharge"]["relief_clause"]))

    # Step 10: 4% health and education cess on (tax + surcharge)
    cess = (tax + surcharge) * F(str(rules["cess"]["rate"]))
    if cess:
        lines.append(Line("Health & Education Cess @ 4%", money(cess), rules["cess"]["clause"]))

    # Step 11: round the final tax to the nearest Rs 10
    exact = tax + surcharge + cess
    final = round_to_10(exact)
    if final != exact:
        lines.append(Line("Rounding of tax", money(final - exact), rules["rounding"]["tax_clause"]))
    return final, lines


def compute_regime(inp: TaxInput, rules: dict, regime: str) -> RegimeResult:
    taxable, income_lines = income_steps(inp, rules, regime)
    tax, tax_lines = tax_steps(taxable, inp, rules, regime)
    return RegimeResult(regime=regime, taxable_income=taxable, total_tax=tax,
                        income_lines=income_lines, tax_lines=tax_lines)


# ---------------------------------------------------------------- both regimes

def compute(inp: TaxInput) -> TaxResult:
    rules = load_rules(inp.fy)
    old = compute_regime(inp, rules, "old")
    new = compute_regime(inp, rules, "new")
    # Tie goes to the new regime: it is the default under Sec 115BAC(1A).
    recommended = "old" if old.total_tax < new.total_tax else "new"
    saving = abs(old.total_tax - new.total_tax)
    return TaxResult(fy=inp.fy, old=old, new=new, recommended=recommended, saving=saving,
                     explanation=explain(old, new, recommended, saving))


def explain(old: RegimeResult, new: RegimeResult, rec: str, saving: int) -> str:
    """Plain-English reason, built only from computed lines (no free text)."""
    winner, loser = (old, new) if rec == "old" else (new, old)
    if saving == 0:
        head = (f"Both regimes give the same tax (Rs {fmt(new.total_tax)}); choose the new regime, "
                f"which is the default under Sec 115BAC(1A).")
    else:
        head = (f"Choose the {'old' if rec == 'old' else 'new'} regime: tax Rs {fmt(winner.total_tax)} "
                f"vs Rs {fmt(loser.total_tax)}, saving Rs {fmt(saving)}.")
    old_ded = -sum(l.amount for l in old.income_lines[1:])
    new_ded = -sum(l.amount for l in new.income_lines[1:])
    why = (f" Old regime deductions total Rs {fmt(old_ded)} (taxable income Rs {fmt(old.taxable_income)}); "
           f"new regime allows Rs {fmt(new_ded)} (taxable income Rs {fmt(new.taxable_income)}) but has lower slab rates.")
    return head + why


def trace_ok(r: RegimeResult) -> bool:
    """Every rupee traces to a clause: all lines cite one, and the lines add up exactly."""
    lines = r.income_lines + r.tax_lines
    cited = all(l.clause.strip() for l in lines)
    income_ok = abs(sum(l.amount for l in r.income_lines) - r.taxable_income) < 0.01
    tax_ok = abs(sum(l.amount for l in r.tax_lines) - r.total_tax) < 0.01
    return cited and income_ok and tax_ok


if __name__ == "__main__":
    demo = TaxInput(age=32, gross_salary=1800000, basic_da=720000, hra_received=288000,
                    rent_paid=300000, metro=True, sec80c=150000, sec80d_self=25000)
    res = compute(demo)
    for r in (res.old, res.new):
        print(f"\n== {r.regime}: taxable {fmt(r.taxable_income)}  tax {fmt(r.total_tax)}  traced={trace_ok(r)}")
        for l in r.income_lines + r.tax_lines:
            print(f"  {l.label:<40} {l.amount:>14,.2f}   [{l.clause}]")
    print("\n" + res.explanation)
