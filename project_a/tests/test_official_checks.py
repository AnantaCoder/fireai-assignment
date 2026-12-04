"""Every case checked by hand on the official calculator must match our expected value.

The official calculator shows tax to the rupee; the law (Sec 288B) rounds tax payable to
the nearest Rs 10, and so does our engine. So we round the calculator's figure to the
nearest 10 before comparing - e.g. calculator 59,797 -> 59,800 = ours.
"""
import csv
from pathlib import Path

import pytest

ROWS = list(csv.DictReader((Path(__file__).parent / "official_calculator_checks.csv").open(encoding="utf-8")))
FILLED = [r for r in ROWS if r["official_old"].strip() and r["official_new"].strip()]
MIN_CHECKED = 30  # the assignment asks for at least 30


def round_288b(x: float) -> int:
    """Nearest multiple of 10; a last digit of 5 or more rounds up."""
    return int((int(x) + 5) // 10 * 10)


@pytest.mark.parametrize("row", FILLED, ids=lambda r: r["id"])
def test_matches_official_calculator(row):
    assert int(row["expected_old"]) == round_288b(float(row["official_old"]))
    assert int(row["expected_new"]) == round_288b(float(row["official_new"]))


def test_enough_rows_checked():
    assert len(FILLED) >= MIN_CHECKED, f"only {len(FILLED)} rows verified on the official calculator so far"
