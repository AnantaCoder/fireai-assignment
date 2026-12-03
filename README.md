# Rules vs LLMs — Fire AI take-home

Two systems, each built three ways and measured, to decide where a deterministic rule is the right tool,
where an LLM earns its cost, and where the answer is both.

| | Project A — Income-tax engine | Project B — Data-quality checks (NYC 311, 2023) |
|---|---|---|
| Ways built | (a) hand-coded rules, (b) LLM at query time, (c) LLM-compiled rules + human review | (a) rules / schema checks, (b) statistical detectors, (c) LLM review — for each of 12 problem types |
| What ships | Rules engine for all arithmetic; LLM only to read plain language; rules decide when to ask | Rules on every row, statistics per batch, LLM only to confirm PII candidates |
| Results | [RESULTS_A.md](RESULTS_A.md) | [RESULTS_B.md](RESULTS_B.md) |

Also: [DECISION_MATRIX.md](DECISION_MATRIX.md) (every choice with its measurement) and [AI_USAGE.md](AI_USAGE.md).

## Run everything (one command)

```bash
pip install -r requirements.txt
python run_all.py            # reproduces every number; replays recorded Gemini answers, no API key needed
```

`python run_all.py --record` calls Gemini for anything not yet recorded (put `GEMINI_API_KEY=...` in `.env`, see `.env.example`).
Tables in the result documents are regenerated between `<!-- BEGIN:... -->` / `<!-- END:... -->` markers.

Individual pieces:

```bash
python -m pytest project_a/tests project_b/tests      # 600+ tests
python -m project_a.engine_rules                       # worked example: both regimes, every rupee with its clause
python -m project_a.evaluate                           # Project A comparison table
python -m project_b.evaluate                           # 12 problems x 3 detector families
python -m project_b.pipeline                           # hybrid pipeline end to end
```

## Layout

```
common/llm.py                 the only code that calls an LLM; records every call to llm_cache/
project_a/
  rules/fy2024_25.yaml        tax law as data (slabs, caps, rates) with the clause for each number
  rules/fy2025_26.yaml        Finance Act 2025 change (Task 5): 6 values, no code
  rules/text/*.md             rule text read by the LLM implementations
  engine_rules.py             (a) hand-coded rules
  engine_llm.py               (b) LLM computes tax for each request
  compile_rules.py            (c) LLM compiles rule text to Python once ...
  compiled/                   ... raw output, reviewed copy, REVIEW.md
  engine_compiled.py          (c) runs the reviewed module, no LLM at runtime
  parser.py                   plain language -> structured input or a clarifying question
  evaluate.py                 Task 4 measurements
  TASK5_LOG.md                law-change log
  tests/                      oracle, hand-worked cases, 210 + 174 frozen cases, 50 descriptions,
                              official-calculator checks
project_b/
  download.py                 seeded 219k-row sample of 2023 (committed as data/sample_2023.csv.gz)
  profile.py                  Task 1: real quality problems, full-year counts + sample examples
  injector.py                 Task 2: 12 corruption types at a controlled rate
  detectors/rules.py|stats.py|llm_review.py   Task 3: three detector families
  evaluate.py                 Task 4 measurements
  pipeline.py                 Task 5: hybrid pipeline
results/                      generated tables and JSON
llm_cache/                    recorded Gemini responses (prompt hash -> response, latency, tokens)
```

Python 3.10+. Data: Income Tax Department / Finance Acts (Project A), NYC Open Data 311 Service Requests (Project B).
