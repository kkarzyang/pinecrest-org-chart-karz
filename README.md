# Pinecrest Org Structure

This repository infers Pinecrest's current org structure from a messy employee export. It
outputs each active employee's most likely manager and a confidence for that reporting line.

- The case brief is in [CASE.md](CASE.md), and the company background is in [COMPANY.md](COMPANY.md).
- The result is in [submission.csv](submission.csv): 719 active employees.
- To inspect the result, open [output/org_viewer.html](output/org_viewer.html) in a browser.
- The judgment calls behind the result are in [ASSUMPTIONS.md](ASSUMPTIONS.md).

## Quick start

All you need is Python 3 (tested with 3.15.2). Steps 1 to 6 use only the standard library,
and you do not need an API key to reproduce the result. Run every command from the project
folder.

```bash
python3 scripts/step1_deduplicate.py all
```
```bash
python3 scripts/step2_find_active.py all
```
```bash
python3 scripts/step3_match_managers.py all
```
```bash
python3 scripts/step4_read_with_llm.py validate
```
```bash
python3 scripts/step5_build_submission.py all
```
```bash
python3 scripts/step6_build_viewer.py
```

Each step checks its input and output and prints `=> All checks passed.` It stops if a file
is missing, out of date, or fails a check.

Step 4 `validate` makes no LLM calls. It checks the saved LLM answers in
`output/llm_evidence.csv`, and Step 5 then reads them. Running the steps above gives the
same files as the ones in this repository, byte for byte.

## How it works

The pipeline answers one question at a time. Code makes every decision. The LLM is only
used to read free text that the rules cannot read, and code checks each of its answers.

| Step | Question | Method | Output |
|---|---|---|---|
| 1 | Which rows are the same person? | Rules: same last name, start date, title, and office, plus matching first names or nicknames (Jen / Jennifer). Each person gets a main row, preferring the primary HRIS. | `output/deduplicated_employees.csv`: 915 rows become 799 people |
| 2 | Who is active? | Last activity within 180 days of the case date (2026-05-21). An inactive person is added back if a newer employee names them as manager. | `output/active_employees.csv`: 719 people |
| 3 | Who does the HR manager text refer to? | Rules: a full name, a title, or a title with an office, allowing one typo. A rule is used only if exactly one person fits. | `output/manager_matches.csv` |
| 4 | What does the remaining text say? | The LLM (`claude-haiku-5-5`) reads the HR text that the rules could not match, and every document in `data/communications/` and `COMPANY.md`. It only reports evidence with an exact quote. | `output/llm_evidence.csv`: 241 rows |
| 5 | Who is the current manager, and how sure are we? | Fixed order: HR rules, then HR text read by the LLM, then documents, then a guess from coworkers in the same department and office. Confidence starts from how strong the evidence is. Conflicts and known risks, such as stale plant records, only lower it. | `submission.csv`, `output/trace.csv` |
| 6 | How can a reviewer check it? | A self-contained HTML page | `output/org_viewer.html` |

Where each manager came from:

| Source (Step 5 level) | Employees |
|---|---:|
| Level 0: HR text matched by rules | 434 |
| Level 1: HR text read by the LLM | 39 |
| Level 2: Documents | 4 |
| Level 3: Guess from coworkers | 108 |
| No manager (131 not found, plus 3 in a reporting loop) | 134 |

Confidence in `submission.csv`: 205 `high`, 265 `medium`, 115 `low`, 134 `unknown`. The 134
blank managers include the CEO, a 3-person reporting loop, and people whose manager is not
in the data. Confidence shows how strong the evidence is. It is not a measured accuracy.

## Inspecting the result

- **`output/org_viewer.html`** needs no server or internet connection. It shows the org as
  a chart or a list. You can search by name or ID, and filter by confidence, department, and
  office. Each person's card shows the HR manager text, what the LLM found, the reasoning,
  and warnings such as "Evidence conflicts", "Records form a loop", and "Appears inactive".
- **`output/trace.csv`** has one row per employee. It shows what each level found, the
  starting confidence, each risk that lowered it, and the final result. Use it to audit any
  row in `submission.csv`.
- **`submission.csv`** has a `reasoning_summary` on every row.

## Re-running the LLM (optional, costs money)

Only Step 4 `run` calls an API. Its answers can differ from the saved ones, and it replaces
`output/llm_evidence.csv`.

```bash
python3 -m venv .venv
```
```bash
.venv/bin/python -m pip install -r requirements.txt
```
```bash
cp -n .env.example .env
```

Add your key after `ANTHROPIC_API_KEY=` in `.env`, then run Step 4 and Steps 5 and 6 again:

```bash
.venv/bin/python scripts/step4_read_with_llm.py run
```

## Repository layout

```
CASE.md, COMPANY.md        The case brief and company background (given)
data/                      The employee export and communications (given, never changed)
config/source_systems.csv  Our label for each source system (primary, acquired, supplementary)
scripts/step1-6_*.py       The pipeline. Each file starts with its purpose, input, output,
                           flow, and run commands.
scripts/viewer_template.html  The viewer design, without data
output/                    Results of Steps 1 to 6
submission.csv             The final result
ASSUMPTIONS.md             The judgment calls, and what changes if each one is wrong
```

## Sharing this repository

`.env` holds the API key. `.gitignore` keeps it out of Git, but not out of a zip file. When
you make a zip, leave out `.env`, `.venv/`, `__pycache__/`, and `.DS_Store`.
