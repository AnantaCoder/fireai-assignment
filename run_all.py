"""One command reproduces every number in RESULTS_A.md, RESULTS_B.md and DECISION_MATRIX.md.

    python run_all.py            # replays recorded Gemini answers from llm_cache/ (no API key needed)
    python run_all.py --record   # calls Gemini for anything not yet recorded (needs GEMINI_API_KEY in .env)

Steps: unit tests -> Project A evaluation (FY 2024-25 and FY 2025-26) -> Project B profile ->
Project B detector evaluation -> Project B hybrid pipeline -> tables pasted into the result docs
between <!-- BEGIN:name --> / <!-- END:name --> markers.
"""
from __future__ import annotations

import os
import re
import subprocess
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent
RESULTS = ROOT / "results"


def step(title):
    print(f"\n{'=' * 70}\n{title}\n{'=' * 70}", flush=True)


def paste(doc: str, name: str, content: str):
    path = ROOT / doc
    if not path.exists():
        return
    text = path.read_text(encoding="utf-8")
    pat = re.compile(rf"(<!-- BEGIN:{name} -->)(.*?)(<!-- END:{name} -->)", re.S)
    if pat.search(text):
        text = pat.sub(lambda m: f"{m.group(1)}\n{content.strip()}\n{m.group(3)}", text)
        path.write_text(text, encoding="utf-8")


def main():
    if "--record" in sys.argv:
        os.environ["LLM_MODE"] = "record"
    t0 = time.time()

    step("1. Unit tests (tax engine + oracle + hand-worked cases + FY 2025-26; detectors + injector)")
    subprocess.run([sys.executable, "-m", "pytest", "project_a/tests", "project_b/tests", "-q", "-p", "no:cacheprovider",
                    "-W", "ignore"], cwd=ROOT)

    step("2. Project A: three implementations x two financial years + parser")
    from project_a import evaluate as eval_a
    eval_a.run(fys=("2024-25", "2025-26"))

    step("3. Project B: profile of the real 2023 data")
    from project_b import profile
    profile.run()

    step("4. Project B: 12 problem types x 3 detector families")
    from project_b import evaluate as eval_b
    eval_b.run()

    step("5. Project B: hybrid pipeline end to end")
    from project_b import pipeline
    pipeline.run()

    step("6. Paste tables into result documents")
    for doc, name, file in [("RESULTS_A.md", "a_tables", "project_a_tables.md"),
                            ("RESULTS_B.md", "b_profile", "project_b_profile.md"),
                            ("RESULTS_B.md", "b_tables", "project_b_tables.md"),
                            ("RESULTS_B.md", "b_pipeline", "project_b_pipeline.md")]:
        f = RESULTS / file
        if f.exists():
            paste(doc, name, f.read_text(encoding="utf-8"))
            print(f"  {doc} <- {file}")
    print(f"\nDone in {time.time() - t0:.0f}s")


if __name__ == "__main__":
    main()
