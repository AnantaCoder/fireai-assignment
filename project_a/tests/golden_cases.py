"""Hand-worked cases. Each derivation is written out so a reviewer can redo it
on paper; these anchor the oracle (and therefore the whole test suite)."""

BASE = dict(fy="2024-25", age=30, gross_salary=0, basic_da=0, hra_received=0, rent_paid=0,
            metro=False, sec80c=0, sec80ccd_1b=0, sec80d_self=0, sec80d_parents=0,
            parents_senior=False, home_loan_interest=0)


def case(derivation, old_tax, new_tax, **kw):
    return {"input": {**BASE, **kw}, "old_tax": old_tax, "new_tax": new_tax, "derivation": derivation}


GOLDEN = [
    case("New: TI 7,00,000 -> slab 20,000 -> 87A rebate 20,000 -> 0. "
         "Old: TI 7,25,000 -> 12,500 + 20% of 2,25,000 = 57,500 -> +4% = 59,800",
         59800, 0, gross_salary=775000),
    case("New: TI 7,00,010 -> slab 20,001; marginal relief caps tax at 10 -> +4% = 10.4 -> 10. "
         "Old: TI 7,25,010 -> 57,502 -> 59,802.08 -> 59,800",
         59800, 10, gross_salary=775010),
    case("New: TI 7,15,000 -> slab 21,500; relief caps at 15,000 -> 15,600. "
         "Old: TI 7,40,000 -> 12,500 + 48,000 = 60,500 -> 62,920",
         62920, 15600, gross_salary=790000),
    case("New: TI 7,25,000 -> slab 22,500 < excess 25,000, no relief -> 23,400. "
         "Old: TI 7,50,000 -> 62,500 -> 65,000",
         65000, 23400, gross_salary=800000),
    case("Old: TI 5,00,000 -> 12,500 -> 87A rebate -> 0. New: TI 4,75,000 -> 8,750 -> rebate -> 0",
         0, 0, gross_salary=550000),
    case("Old: TI 5,00,010 -> 12,502, no rebate (no marginal relief in old) -> 13,002.08 -> 13,000. New: 0",
         13000, 0, gross_salary=550010),
    case("Old, age 65: TI 5,00,000 -> 5% of 2,00,000 = 10,000 -> rebate -> 0. New: TI 4,75,000 -> 0",
         0, 0, age=65, gross_salary=550000),
    case("Old, age 85: TI 10,00,000 -> 20% of 5,00,000 = 1,00,000 -> 1,04,000. "
         "New: TI 9,75,000 -> 20,000 + 27,500 = 47,500 -> 49,400",
         104000, 49400, age=85, gross_salary=1050000),
    case("New: TI exactly 50,00,000 -> 11,90,000, no surcharge -> 12,37,600. "
         "Old: TI 50,25,000 -> 1,12,500 + 30% of 40,25,000 = 13,20,000; surcharge 10% = 1,32,000 "
         "capped at (tax@50L 13,12,500) + 25,000 = 13,37,500 -> surcharge 17,500 -> 13,37,500 -> 13,91,000",
         1391000, 1237600, gross_salary=5075000),
    case("New: TI 50,10,000 -> 11,93,000; surcharge 1,19,300 but cap 11,90,000 + 10,000 = 12,00,000 "
         "-> surcharge 7,000 -> 12,00,000 -> 12,48,000. "
         "Old: TI 50,35,000 -> 13,23,000; cap 13,12,500 + 35,000 = 13,47,500 -> 13,47,500 -> 14,01,400",
         1401400, 1248000, gross_salary=5085000),
    case("Old: TI = 10,00,000 - 50,000 - 80C capped 1,50,000 = 8,00,000 -> 72,500 -> 75,400. "
         "New: TI 9,25,000 -> 20,000 + 22,500 = 42,500 -> 44,200",
         75400, 44200, gross_salary=1000000, sec80c=200000),
    case("Old metro HRA: least of 2,40,000 / 3,00,000 - 60,000 = 2,40,000 / 50% of 6,00,000 = 3,00,000 -> 2,40,000. "
         "TI = 12,00,000 - 2,40,000 - 50,000 = 9,10,000 -> 12,500 + 82,000 = 94,500 -> 98,280. "
         "New: TI 11,25,000 -> 20,000 + 30,000 + 18,750 = 68,750 -> 71,500",
         98280, 71500, gross_salary=1200000, basic_da=600000, hra_received=240000, rent_paid=300000, metro=True),
]
