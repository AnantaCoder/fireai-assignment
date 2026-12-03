"""Fill official_calculator_checks.csv one profile at a time, without editing the CSV by hand.

    py -m project_a.tests.fill_official_checks

For each row it shows what to type into the official calculator, asks for the two
tax figures the calculator shows, saves the file straight away and only THEN reveals
whether they match our expected value (so the expected number can't bias you).
Quit any time with q; run it again to carry on where you left off.
"""
import csv
from pathlib import Path

PATH = Path(__file__).parent / "official_calculator_checks.csv"
TARGET = 30


def inr(n) -> str:
    """Indian digit grouping: 1234567 -> 12,34,567."""
    s = str(int(float(n)))
    if len(s) <= 3:
        return s
    head, tail = s[:-3], s[-3:]
    parts = []
    while len(head) > 2:
        parts.insert(0, head[-2:])
        head = head[:-2]
    if head:
        parts.insert(0, head)
    return ",".join(parts) + "," + tail


def ask(prompt: str):
    """Returns an int, 's' (skip) or 'q' (quit)."""
    while True:
        raw = input(prompt).strip().lower().replace(",", "").replace("rs", "").replace(" ", "")
        if raw in ("s", "q"):
            return raw
        try:
            return int(round(float(raw)))
        except ValueError:
            print("   Type the number the calculator shows (commas are fine), s to skip this row, q to quit.")


def save(rows, fields):
    tmp = PATH.with_suffix(".tmp")
    with tmp.open("w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=fields)
        w.writeheader()
        w.writerows(rows)
    tmp.replace(PATH)


def main():
    with PATH.open(encoding="utf-8") as f:
        reader = csv.DictReader(f)
        fields, rows = reader.fieldnames, list(reader)
    done = lambda: sum(1 for r in rows if r["official_old"].strip() and r["official_new"].strip())
    todo = [r for r in rows if not (r["official_old"].strip() and r["official_new"].strip())]
    print(f"\n{done()} of {len(rows)} rows already checked (need {TARGET}). {len(todo)} to go.")
    print("Official calculator: incometax.gov.in -> Quick Links -> Income and Tax Calculator\n")

    for r in todo:
        fy = "FY 2024-25" if r["assessment_year"] == "2025-26" else "FY 2025-26"
        print("=" * 64)
        print(f"Row {r['id']}   ({done()} of {TARGET} done)")
        print(f"  Assessment year .......... AY {r['assessment_year']}  ({fy})")
        print(f"  Age ...................... {r['age']}   (individual, resident)")
        print(f"  Gross salary ............. Rs {inr(r['gross_salary'])}")
        extras = [("HRA exempt u/s 10(13A)", "hra_exempt_u_s_10_13A"),
                  ("Home-loan interest, self-occupied", "interest_self_occupied_house"),
                  ("80C", "sec80c"), ("80CCD(1B) extra NPS", "sec80ccd_1b"), ("80D health insurance", "sec80d_eligible")]
        shown = False
        for label, key in extras:
            if int(float(r[key])):
                print(f"  {label:.<25} Rs {inr(r[key])}   (old regime only)")
                shown = True
        if not shown:
            print("  Nothing else: leave every other field at 0.")
        print("  The calculator applies the standard deduction itself; if it asks, it's 50,000 (old) / 75,000 (new).")

        old = ask("  Tax payable, OLD regime (s = skip, q = quit): ")
        if old == "q":
            break
        if old == "s":
            continue
        new = ask("  Tax payable, NEW regime: ")
        if new == "q":
            break
        if new == "s":
            continue
        r["official_old"], r["official_new"] = str(old), str(new)
        save(rows, fields)

        ok_old, ok_new = old == int(r["expected_old"]), new == int(r["expected_new"])
        if ok_old and ok_new:
            print("  MATCH on both regimes. Saved.")
        else:
            for name, ok, got, exp in [("old", ok_old, old, r["expected_old"]), ("new", ok_new, new, r["expected_new"])]:
                if not ok:
                    print(f"  MISMATCH {name}: calculator Rs {inr(got)}, our expected Rs {inr(exp)} "
                          f"(difference {inr(abs(got - int(exp)))}).")
            print("  Saved anyway. Re-check your typing first; if it still differs, note the row id and ask Claude.")
        if done() == TARGET:
            print(f"\n  That's {TARGET}. The test will pass now; keep going if you have time.")

    print(f"\n{done()} of {len(rows)} rows checked. Run the test with:")
    print("  py -m pytest project_a/tests/test_official_checks.py -q")


if __name__ == "__main__":
    main()
