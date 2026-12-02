# Case Study: Inferring Pinecrest's Org Structure

Please read this document and [COMPANY.md](COMPANY.md) before you start.

## Context

Pinecrest Industrial Components, Inc. (see [COMPANY.md](COMPANY.md)) is an ~800-person specialty manufacturer that has grown through both organic expansion and four bolt-on acquisitions over the past three years. Integration has been uneven, and the company does not currently have a reliable, up-to-date view of its own organizational structure. The CFO and Head of Operations have been asking for one for some time.

You have been given access to an export of Pinecrest's employee records. The export was assembled from multiple source systems — the primary HRIS, partially-migrated systems from acquired companies, and at least one supplementary source — and has not been comprehensively cleaned. It is representative of the kind of data Pinecrest actually has to work with.

## The task

Build a system that produces Pinecrest's most likely organizational structure from this data, with a stated confidence on each inferred reporting line.

Concretely, your deliverables should include:

- **An inferred org structure.** For each employee you believe is currently active, your best guess at who they report to, and a confidence value (or category — your choice) for that reporting line.
- **A way to inspect the result.** A reviewer should be able to look at the structure and understand both what you inferred and how confident you are in each piece. The form is up to you (interactive UI, static visualization, structured export, or some combination).
- **A clear account of what you did about the messiness.** You will encounter aspects of the data that complicate the task. We expect you to make judgment calls; we want to see what those calls were and why.

You are not expected to produce a perfect org chart. You are expected to produce a defensible one, with the uncertainty visible rather than hidden.

## Data

You will find the data under `data/`:

- `employees.csv` — approximately 1,000 employee records with the following columns:
  - `employee_id` — primary identifier in the source export
  - `name_prefix` — honorific prefix as recorded (often blank)
  - `first_name` — first name as recorded
  - `last_name` — last name as recorded (may be hyphenated or compound)
  - `name_suffix` — name suffix as recorded (often blank)
  - `email` — work email as recorded
  - `title` — job title as recorded
  - `department` — department or function as recorded (sometimes blank)
  - `manager_name_raw` — free-text manager reference; may be a person's name, a title, a department, blank, or a short prose snippet describing the reporting relationship
  - `office_location` — primary work location
  - `start_date` — date the employee was first recorded
  - `last_active_date` — date of last recorded activity for this employee
  - `source_system` — which source system this record came from
- `communications/` — a small corpus of unstructured internal documents (Slack snippets, email excerpts, all-hands announcements, meeting transcripts) that mention some employees and may reference reporting relationships. Organized in subfolders by document type. These are optional inputs — use them if they help, ignore them if they don't.

Treat what you see as ground truth for the case; do not assume any of these fields are clean.

## Deliverables

The core deliverables for this case are:

1. **A working code repository.** A reviewer should be able to read your code and, if they wanted to, reproduce your output. Reasonable instructions in a README are sufficient — we are not looking for production-grade packaging. The code repository can be sent as a github link or zip file.
2. **A** `submission.csv` **file** containing your inferred org structure. See [Submission format](#submission-format) below for the exact schema. A header-only template is provided at [`submission_template.csv`](submission_template.csv).
3. **A** `ASSUMPTIONS.md` **file in the code repository** listing the assumptions that shaped your output. The data is messy enough that any submission is built on a stack of judgment calls — we want to see them named. Focus on assumptions that, if wrong, would change which employees end up with which managers. Keep it as long as it needs to be and no longer; organize it however you think makes the most sense.
4. **A 3–4 slide presentation.** Your audience is Pinecrest's CFO and Head of Operations — capable business leaders who are not data scientists. Your presentation should include your approach, key insights & results, recommendations, and next steps for further refinement.

During our meeting, you will present your slides and we will discuss your submission. You are welcome to share a live demo of your solution, but this is optional.

### Submission format

Your `submission.csv` should contain **one row per currently-active employee** at Pinecrest, as you have inferred them from the data. This implies you have already decided how to handle apparent duplicates and stale records.

| Column                         | Required                    | Description                                                                                                                       |
| ------------------------------ | --------------------------- | --------------------------------------------------------------------------------------------------------------------------------- |
| `employee_id`                  | yes                         | The `employee_id` from the source data. Pick the one canonical `employee_id` for each person; the others are duplicates.          |
| `inferred_manager_employee_id` | no (leave blank if unknown) | The `employee_id` of the person you believe this employee reports to. Leave blank if you cannot determine it.                     |
| `confidence`                   | yes                         | One of: `high, medium, low, unknown`. Use `unknown` for rows where you have left `inferred_manager_employee_id` blank.            |
| `reasoning_summary`            | no                          | Optional 1–2 sentence note. Most useful for `low`-confidence or unusual cases (e.g., "manager appears to have left the company"). |

A few specific things to note:

- **One row per person, not per record.** If you believe two records refer to the same person, your submission should have only one row for them, using whichever `employee_id` you consider canonical.
- **Focus on the current org structure.** Past employees should not be included.
- **Blank** `inferred_manager_employee_id` **is acceptable** and is the right answer when you cannot confidently identify the manager from the data. Pair it with `confidence = unknown` and (recommended) a `reasoning_summary` explaining why.
- **The CSV is the structured artifact** but it is not the whole submission. The deck and demo should make your reasoning, methodology, and judgment calls visible — the CSV alone cannot.

## Evaluation criteria

We will be evaluating on:

- **Problem solving.** How you framed the problem and developed an analytic approach to solving it. How you overcame data & other challenges.  
- **Technical execution.** Whether your tools, methods, and code you used fit the problem — including where (and where not) to use LLMs. How robust the system is end-to-end.
- **Business acumen.** How well the final solution & recommendation reflects the business problem. Is the output something Pinecrest's CFO and Head of Operations could actually use.
- **Communication and presentation.** How well your materials and presentation highlight the approach you took and insights you found.

## Constraints and ground rules

- **Time budget:** Please do not exceed **10 hours** of focused work. We expect strong submissions in **7–10 hours**.
- **Tools and models:** Use whatever tools, libraries, and models you prefer. Open-source, commercial, frontier, local — your choice.
- **AI assistants:** You may use AI coding assistants. Please be ready to discuss the design decisions you made and would defend in production — that is what we will ask about.
- **Data:** All of the data required is included in the case and synthetic. Do not use any additional/external data.
- **Document your assumptions in** `ASSUMPTIONS.md` (see Deliverables). Anywhere you made a judgment call that meaningfully shaped the output, we want to see it named.

## Submission and live session

- **One day before your interview**, please send your code repository (zip or link) and your deck.
- The live session is **60 minutes**: roughly 20 minutes for you to present, 20 minutes of Q&A on the work, and 20 minutes of broader discussion.

## Scope notes

- **Pinecrest is fictional.** The company, its history, and its data are all invented for the purposes of this exercise. Any resemblance to a real company is coincidence.
- **Don't worry about productionization.** We are interested in your thinking, your judgment, and your ability to communicate the work. A clean prototype is more valuable than a half-built production system.
- **If you have clarifying questions** as you work, please email us. Reasonable assumptions made in the absence of a response are fine — just note them.

---

*Case version: v1.3*
