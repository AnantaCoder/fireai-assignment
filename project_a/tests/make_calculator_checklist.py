"""Pick cases to verify by hand on the Income Tax Department's official calculator
(incometax.gov.in -> Income and Tax Calculator) and write them to
official_calculator_checks.csv. Fill the `official_old` / `official_new` columns
with what the official calculator shows; test_official_checks.py then asserts
our expected values match every filled row.

Inputs are given in the calculator's own terms: exempt HRA and eligible 80D are
entered as the amounts the calculator asks for.
"""
import csv
import json
from pathlib import Path

from project_a.engine_rules import hra_exemption, load_rules, sec80d_amount
from project_a.models import TaxInput

HERE = Path(__file__).parent
PICKS = {  # category -> how many (spread evenly across that category)
    "edge-new": 12, "edge-old": 8, "edge-age": 2, "cap": 3, "cap-80d": 3, "hra": 2, "combo": 1, "random": 4,
}
FIELDS = ["id", "assessment_year", "age", "gross_salary", "hra_exempt_u_s_10_13A", "interest_self_occupied_house",
          "sec80c", "sec80ccd_1b", "sec80d_eligible", "expected_old", "expected_new", "official_old", "official_new"]


def main():
    rows = []
    for fy, ay, scale in [("2024-25", "2025-26", 1.0), ("2025-26", "2026-27", 0.25)]:
        cases = json.loads((HERE / f"cases_fy{fy.replace('-', '_')}.json").read_text(encoding="utf-8"))
        ded = load_rules("2024-25")["deductions"]
        for cat, n in PICKS.items():
            pool = [c for c in cases if c["category"] == cat]
            k = max(1, round(n * scale)) if scale < 1 else n
            step = max(1, len(pool) // k)
            for c in pool[::step][:k]:
                inp = TaxInput.from_dict(c["input"])
                rows.append({
                    "id": c["id"], "assessment_year": ay, "age": inp.age, "gross_salary": inp.gross_salary,
                    "hra_exempt_u_s_10_13A": int(hra_exemption(inp, ded["hra"])),
                    "interest_self_occupied_house": min(inp.home_loan_interest, 200000),
                    "sec80c": min(inp.sec80c, 150000), "sec80ccd_1b": min(inp.sec80ccd_1b, 50000),
                    "sec80d_eligible": int(sec80d_amount(inp, ded["sec80d"])),
                    "expected_old": c["expected"]["old_tax"], "expected_new": c["expected"]["new_tax"],
                    "official_old": "", "official_new": ""})
    path = HERE / "official_calculator_checks.csv"
    if path.exists():  # never overwrite values someone already typed in
        filled = {r["id"]: r for r in csv.DictReader(path.open(encoding="utf-8"))}
        for r in rows:
            if r["id"] in filled:
                r["official_old"] = filled[r["id"]]["official_old"]
                r["official_new"] = filled[r["id"]]["official_new"]
    with path.open("w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=FIELDS)
        w.writeheader()
        w.writerows(rows)
    print(f"{path.name}: {len(rows)} rows")


if __name__ == "__main__":
    main()
