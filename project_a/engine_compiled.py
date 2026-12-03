"""Implementation (c), step 2: run the reviewed, LLM-compiled rules. No LLM at runtime.

Loads compiled/fy<year>.py (the human-approved copy of the generated module).
"""
from __future__ import annotations

import importlib.util
from functools import lru_cache
from pathlib import Path

from project_a.models import TaxInput

COMPILED_DIR = Path(__file__).parent / "compiled"


class UnsupportedYear(ValueError):
    pass


@lru_cache(maxsize=None)
def load_module(fy: str, variant: str = ""):
    """variant="" -> reviewed file; variant="_generated" -> raw LLM output (for measuring review value)."""
    path = COMPILED_DIR / f"fy{fy.replace('-', '_')}{variant}.py"
    if not path.exists():
        raise UnsupportedYear(f"No compiled rules for FY {fy} ({path.name})")
    spec = importlib.util.spec_from_file_location(f"compiled_{fy.replace('-', '_')}{variant}", path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def compute(inp: TaxInput, variant: str = "") -> dict:
    p = {k: v for k, v in inp.to_dict().items() if k != "fy"}
    out = load_module(inp.fy, variant).compute(p)
    for reg in ("old", "new"):
        out[reg]["taxable_income"] = int(out[reg]["taxable_income"])
        out[reg]["total_tax"] = int(out[reg]["total_tax"])
    return out
