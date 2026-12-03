"""Data shapes shared by every implementation: the input profile and the answer."""
from __future__ import annotations

from dataclasses import asdict, dataclass, field, fields


@dataclass(frozen=True)
class TaxInput:
    """One salaried person's year. All money is annual, in whole rupees."""
    fy: str = "2024-25"
    age: int = 30
    gross_salary: int = 0          # total salary incl. basic, DA, HRA, allowances (Form 16 gross)
    basic_da: int = 0              # basic + DA, needed only for the HRA formula
    hra_received: int = 0
    rent_paid: int = 0
    metro: bool = False            # Delhi / Mumbai / Kolkata / Chennai
    sec80c: int = 0
    sec80ccd_1b: int = 0
    sec80d_self: int = 0           # premium for self / spouse / children
    sec80d_parents: int = 0
    parents_senior: bool = False
    home_loan_interest: int = 0    # self-occupied house

    def to_dict(self) -> dict:
        return asdict(self)

    @classmethod
    def from_dict(cls, d: dict) -> "TaxInput":
        known = {f.name for f in fields(cls)}
        return cls(**{k: v for k, v in d.items() if k in known})


@dataclass
class Line:
    """One step of the computation. `amount` is signed: + adds to the running
    figure, - reduces it. `clause` is the provision that justifies it.
    Amounts are in rupees to 2 decimals (e.g. 5% of Rs 1,23,455 is fractional);
    the final tax is rounded to Rs 10 by a separate, cited rounding line."""
    label: str
    amount: float
    clause: str


@dataclass
class RegimeResult:
    regime: str
    taxable_income: int
    total_tax: int
    income_lines: list[Line] = field(default_factory=list)   # gross -> taxable income
    tax_lines: list[Line] = field(default_factory=list)      # slab tax -> final tax


@dataclass
class TaxResult:
    fy: str
    old: RegimeResult
    new: RegimeResult
    recommended: str
    saving: int
    explanation: str

    def to_dict(self) -> dict:
        return asdict(self)
