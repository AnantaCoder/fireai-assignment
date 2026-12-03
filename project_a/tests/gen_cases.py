"""Generate the frozen test suite: tests/cases_fy2024_25.json and cases_fy2025_26.json.

Run once (python -m project_a.tests.gen_cases); the JSON files are committed and
the implementations are graded against them. Expected values come from the
independent oracle, not from any implementation under test.

Categories: threshold edges for every slab / rebate / surcharge boundary in both
regimes and all three age bands, deduction caps at cap-1 / cap / cap+1, every
HRA branch, home-loan cap, deductions larger than income, and seeded random
realistic profiles.
"""
import json
import random
from pathlib import Path

from project_a.tests.golden_cases import BASE
from project_a.tests.oracle import expected

OUT = Path(__file__).parent


def mk(cases, cat, note, **kw):
    inp = {**BASE, **kw}
    cases.append({"id": f"{inp['fy']}-{len(cases) + 1:03d}", "category": cat, "note": note,
                  "input": inp, "expected": expected(inp)})


def build(fy: str, n_random: int, seed: int):
    c: list = []
    new_sd, old_sd = 75000, 50000
    deltas = [-10, 0, 5, 10]  # +5 exercises the Sec 288A "5 rounds up" rule

    # New-regime slab, rebate and surcharge edges (taxable income = gross - 75,000)
    if fy == "2024-25":
        new_edges = [300000, 700000, 722220, 1000000, 1200000, 1500000, 5000000, 10000000, 20000000]
    else:
        new_edges = [400000, 800000, 1200000, 1270590, 1600000, 2000000, 2400000, 5000000, 10000000, 20000000]
    for b in new_edges:
        for d in deltas:
            mk(c, "edge-new", f"new-regime taxable income {b}{d:+d}", fy=fy, gross_salary=b + new_sd + d)

    # Old-regime edges per age band (taxable income = gross - 50,000)
    for age, edges in [(30, [250000, 500000, 1000000, 5000000, 10000000, 20000000, 50000000]),
                       (65, [300000, 500000, 1000000]),
                       (85, [500000, 1000000])]:
        for b in edges:
            for d in [-10, 0, 10]:
                mk(c, "edge-old", f"old-regime age {age} taxable {b}{d:+d}", fy=fy, age=age,
                   gross_salary=b + old_sd + d)
    # Age boundaries 59/60, 79/80
    for age in [59, 60, 79, 80]:
        mk(c, "edge-age", f"age {age}", fy=fy, age=age, gross_salary=900000, sec80d_self=40000)

    # Deduction caps: cap - 1, cap, cap + 1 (and well above)
    for key, cap in [("sec80c", 150000), ("sec80ccd_1b", 50000), ("home_loan_interest", 200000)]:
        for amt in [cap - 1, cap, cap + 1, cap * 2]:
            mk(c, "cap", f"{key}={amt}", fy=fy, gross_salary=1500000, **{key: amt})
    for self_amt, par_amt, age, ps in [(25000, 25000, 30, False), (30000, 30000, 30, False),
                                       (25000, 50000, 30, True), (30000, 60000, 30, True),
                                       (50000, 50000, 62, True), (60000, 10000, 62, False),
                                       (24999, 49999, 45, True), (25001, 50001, 45, True)]:
        mk(c, "cap-80d", f"80D self {self_amt} parents {par_amt} age {age} parents_senior {ps}",
           fy=fy, age=age, gross_salary=1400000, sec80d_self=self_amt, sec80d_parents=par_amt,
           parents_senior=ps)

    # HRA: make each of the three limbs the binding one, metro and non-metro
    for metro in [True, False]:
        mk(c, "hra", f"HRA received binds metro={metro}", fy=fy, gross_salary=1200000, basic_da=600000,
           hra_received=100000, rent_paid=400000, metro=metro)
        mk(c, "hra", f"rent-10% binds metro={metro}", fy=fy, gross_salary=1200000, basic_da=600000,
           hra_received=300000, rent_paid=200000, metro=metro)
        mk(c, "hra", f"50/40% of salary binds metro={metro}", fy=fy, gross_salary=1500000, basic_da=500000,
           hra_received=300000, rent_paid=600000, metro=metro)
        mk(c, "hra", f"rent below 10% of salary -> 0 metro={metro}", fy=fy, gross_salary=1200000,
           basic_da=600000, hra_received=200000, rent_paid=50000, metro=metro)
        mk(c, "hra", f"HRA received but no rent -> 0 metro={metro}", fy=fy, gross_salary=1200000,
           basic_da=600000, hra_received=200000, rent_paid=0, metro=metro)

    # Deductions larger than income; zero income; tie between regimes
    mk(c, "floor", "deductions exceed income", fy=fy, gross_salary=300000, sec80c=150000,
       sec80d_self=25000, home_loan_interest=200000)
    mk(c, "floor", "zero salary", fy=fy, gross_salary=0)
    mk(c, "floor", "salary below standard deduction", fy=fy, gross_salary=40000)
    mk(c, "combo", "everything maxed, metro", fy=fy, age=40, gross_salary=2500000, basic_da=1000000,
       hra_received=400000, rent_paid=480000, metro=True, sec80c=150000, sec80ccd_1b=50000,
       sec80d_self=25000, sec80d_parents=50000, parents_senior=True, home_loan_interest=200000)

    # Seeded random realistic profiles
    rng = random.Random(seed)
    for i in range(n_random):
        gross = rng.choice([rng.randrange(300000, 1500000, 1000), rng.randrange(1500000, 6000000, 5000),
                            rng.randrange(6000000, 60000000, 50000)])
        basic = int(gross * rng.choice([0.4, 0.5]))
        has_rent = rng.random() < 0.5
        hra = int(basic * rng.choice([0.4, 0.5])) if has_rent else 0
        age = rng.choice([25, 28, 33, 41, 52, 58, 61, 67, 74, 82])
        mk(c, "random", f"random profile {i}", fy=fy, age=age, gross_salary=gross, basic_da=basic,
           hra_received=hra, rent_paid=int(hra * rng.uniform(0.6, 1.6)) if has_rent else 0,
           metro=rng.random() < 0.5,
           sec80c=rng.choice([0, 50000, 100000, 150000, 200000]),
           sec80ccd_1b=rng.choice([0, 0, 25000, 50000]),
           sec80d_self=rng.choice([0, 15000, 25000, 40000]),
           sec80d_parents=rng.choice([0, 0, 20000, 35000, 50000]),
           parents_senior=rng.random() < 0.5,
           home_loan_interest=rng.choice([0, 0, 0, 150000, 200000, 250000]))

    # Added after reviewing the LLM-compiled FY 2025-26 code (see compiled/REVIEW.md): points ACROSS each
    # surcharge marginal-relief zone, not just +/-10 around the threshold. The zone above Rs 5 crore is
    # ~Rs 30 lakh wide; the generated code only looked 20 lakh above each threshold and no case caught it.
    # Appended at the end so earlier case ids (and the recorded LLM sample) are unchanged.
    for b in [5000000, 10000000, 20000000, 50000000]:
        for extra in [50000, 150000, 500000, 1500000, 2500000, 2900000]:
            mk(c, "edge-old", f"old-regime surcharge relief zone {b}+{extra}", fy=fy, gross_salary=b + old_sd + extra)
    for b in [5000000, 10000000, 20000000]:
        for extra in [50000, 150000, 500000, 1500000]:
            mk(c, "edge-new", f"new-regime surcharge relief zone {b}+{extra}", fy=fy, gross_salary=b + new_sd + extra)
    return c


def main():
    for fy, n_random, seed in [("2024-25", 100, 2024), ("2025-26", 60, 2025)]:
        cases = build(fy, n_random, seed)
        path = OUT / f"cases_fy{fy.replace('-', '_')}.json"
        path.write_text(json.dumps(cases, indent=1), encoding="utf-8")
        print(f"{path.name}: {len(cases)} cases")


if __name__ == "__main__":
    main()
