"""Task 5: the FY 2025-26 suite (written before the change was applied)."""
import json
from pathlib import Path

import pytest

from project_a.engine_rules import compute, trace_ok
from project_a.models import TaxInput

CASES = json.loads((Path(__file__).parent / "cases_fy2025_26.json").read_text(encoding="utf-8"))


@pytest.mark.parametrize("case", CASES, ids=lambda c: c["id"])
def test_engine_fy2526_rupee_exact(case):
    r = compute(TaxInput.from_dict(case["input"]))
    e = case["expected"]
    assert (r.old.taxable_income, r.new.taxable_income) == (e["old_taxable"], e["new_taxable"])
    assert (r.old.total_tax, r.new.total_tax) == (e["old_tax"], e["new_tax"])
    assert trace_ok(r.old) and trace_ok(r.new)
