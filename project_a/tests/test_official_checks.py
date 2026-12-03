"""Every case checked by hand on the official calculator must match our expected value."""
import csv
from pathlib import Path

import pytest

ROWS = list(csv.DictReader((Path(__file__).parent / "official_calculator_checks.csv").open(encoding="utf-8")))
FILLED = [r for r in ROWS if r["official_old"].strip() and r["official_new"].strip()]


@pytest.mark.parametrize("row", FILLED, ids=lambda r: r["id"])
def test_matches_official_calculator(row):
    assert int(row["expected_old"]) == int(float(row["official_old"]))
    assert int(row["expected_new"]) == int(float(row["official_new"]))


def test_at_least_30_checked():
    assert len(FILLED) >= 30, f"only {len(FILLED)} rows verified on the official calculator so far"
