import json
from pathlib import Path

import pytest

from project_a.engine_rules import UnsupportedYear, compute, trace_ok
from project_a.models import TaxInput
from project_a.tests.golden_cases import GOLDEN
from project_a.tests.oracle import expected

HERE = Path(__file__).parent
CASES_2425 = json.loads((HERE / "cases_fy2024_25.json").read_text(encoding="utf-8"))


@pytest.mark.parametrize("g", GOLDEN, ids=lambda g: str(g["input"]["gross_salary"]))
def test_oracle_matches_hand_worked(g):
    e = expected(g["input"])
    assert (e["old_tax"], e["new_tax"]) == (g["old_tax"], g["new_tax"]), g["derivation"]


@pytest.mark.parametrize("g", GOLDEN, ids=lambda g: str(g["input"]["gross_salary"]))
def test_engine_matches_hand_worked(g):
    r = compute(TaxInput.from_dict(g["input"]))
    assert (r.old.total_tax, r.new.total_tax) == (g["old_tax"], g["new_tax"]), g["derivation"]


@pytest.mark.parametrize("case", CASES_2425, ids=lambda c: c["id"])
def test_engine_fy2425_rupee_exact(case):
    r = compute(TaxInput.from_dict(case["input"]))
    e = case["expected"]
    assert r.old.taxable_income == e["old_taxable"]
    assert r.new.taxable_income == e["new_taxable"]
    assert r.old.total_tax == e["old_tax"]
    assert r.new.total_tax == e["new_tax"]
    assert r.recommended == e["recommended"]


@pytest.mark.parametrize("case", CASES_2425, ids=lambda c: c["id"])
def test_every_rupee_traced(case):
    r = compute(TaxInput.from_dict(case["input"]))
    assert trace_ok(r.old) and trace_ok(r.new)


def test_unknown_year_fails_loudly():
    with pytest.raises(UnsupportedYear):
        compute(TaxInput(fy="2030-31", gross_salary=1000000))


def test_suite_size():
    assert len(CASES_2425) >= 200
