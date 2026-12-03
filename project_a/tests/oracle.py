"""Independent reference calculator used ONLY to produce expected values for the test suite.

It is deliberately written differently from engine_rules.py: no YAML, no shared
helpers, plain if/else with the numbers typed in from the Finance Acts. If the
config-driven engine and this oracle agree on 200+ cases, a typo in either one
would have to be repeated identically in the other to go unnoticed. The oracle
itself is anchored by hand-worked cases (golden_cases.py) and by the cases
checked against the official Income Tax Department calculator.
"""
from fractions import Fraction as F
import math


def _r10(x):
    x = math.floor(x)
    q, r = divmod(x, 10)
    return (q + (1 if r >= 5 else 0)) * 10


def _progressive(income, cuts, rates):
    """cuts = upper bounds of each band (last None), rates = matching rates."""
    tax, lower = F(0), 0
    for upper, rate in zip(cuts, rates):
        if upper is None or income > upper:
            band_top = income if upper is None else upper
        else:
            band_top = income
        if band_top > lower:
            tax += (band_top - lower) * rate
        if upper is None or income <= upper:
            break
        lower = upper
    return tax


def old_slab(income, age):
    p = F(1, 20)  # 5%
    if age >= 80:
        return _progressive(income, [500000, 1000000, None], [0, F(1, 5), F(3, 10)])
    first = 300000 if age >= 60 else 250000
    return _progressive(income, [first, 500000, 1000000, None], [0, p, F(1, 5), F(3, 10)])


def new_slab(income, fy):
    if fy == "2024-25":
        return _progressive(income, [300000, 700000, 1000000, 1200000, 1500000, None],
                            [0, F(5, 100), F(10, 100), F(15, 100), F(20, 100), F(30, 100)])
    if fy == "2025-26":
        return _progressive(income, [400000, 800000, 1200000, 1600000, 2000000, 2400000, None],
                            [0, F(5, 100), F(10, 100), F(15, 100), F(20, 100), F(25, 100), F(30, 100)])
    raise ValueError(fy)


def _surcharge_with_relief(ti, tax, slab_fn, bands):
    """bands: list of (threshold, rate) ascending."""
    applicable = [(t, r) for t, r in bands if ti > t]
    if not applicable:
        return F(0)
    idx = len(applicable) - 1
    t, r = applicable[idx]
    prev_r = bands[idx - 1][1] if idx > 0 else 0
    s = tax * r
    cap = slab_fn(t) * (1 + prev_r) + (ti - t)
    if tax + s > cap:
        s = cap - tax
    return s


def tax_old(p):
    age = p["age"]
    gross = p["gross_salary"]
    hra = 0
    if p["hra_received"] > 0 and p["rent_paid"] > 0:
        basic = p["basic_da"]
        hra = max(0, min(p["hra_received"], p["rent_paid"] - F(basic, 10),
                         F(basic, 2) if p["metro"] else F(basic * 2, 5)))
    sal = gross - min(hra, gross)
    sal = sal - min(50000, sal)
    hp = min(p["home_loan_interest"], 200000, sal)
    gti = sal - hp
    d80d = min(p["sec80d_self"], 50000 if age >= 60 else 25000) + \
           min(p["sec80d_parents"], 50000 if p["parents_senior"] else 25000)
    via = min(p["sec80c"], 150000) + min(p["sec80ccd_1b"], 50000) + d80d
    ti = _r10(max(F(0), gti - via))
    tax = old_slab(ti, age)
    if ti <= 500000:
        tax = tax - min(tax, 12500)
    s = _surcharge_with_relief(ti, tax, lambda x: old_slab(x, age),
                               [(5000000, F(10, 100)), (10000000, F(15, 100)),
                                (20000000, F(25, 100)), (50000000, F(37, 100))])
    return ti, _r10((tax + s) * F(104, 100))


def tax_new(p):
    fy = p["fy"]
    gross = p["gross_salary"]
    ti = _r10(max(0, gross - 75000))
    tax = new_slab(ti, fy)
    limit, max_rebate = (700000, 25000) if fy == "2024-25" else (1200000, 60000)
    if ti <= limit:
        tax = tax - min(tax, max_rebate)
    else:
        tax = min(tax, ti - limit)  # marginal relief on the rebate
    s = _surcharge_with_relief(ti, tax, lambda x: new_slab(x, fy),
                               [(5000000, F(10, 100)), (10000000, F(15, 100)), (20000000, F(25, 100))])
    return ti, _r10((tax + s) * F(104, 100))


def expected(p: dict) -> dict:
    ti_old, t_old = tax_old(p)
    ti_new, t_new = tax_new(p)
    return {"old_taxable": int(ti_old), "old_tax": int(t_old),
            "new_taxable": int(ti_new), "new_tax": int(t_new),
            "recommended": "old" if t_old < t_new else "new"}
