#!/usr/bin/env python3
"""Step 5: Choose each employee's current manager, and say how sure we are.

PURPOSE
    Look for each manager one level at a time, then set the confidence and explain the
    result. Fixed rules do all of this. This step does not call an LLM.

INPUT
    output/active_employees.csv         The employees. Only they can be chosen as managers.
    output/deduplicated_employees.csv   Details about everyone, including inactive people.
    output/manager_matches.csv          What the rules found in Step 3.
    output/llm_evidence.csv             What the LLM found in Step 4.
    The files that Steps 1 to 4 read are also used, to check the files above.

OUTPUT
    submission.csv                      One row for each active employee: their manager,
                                        the confidence, and a short reason.
    output/trace.csv                    One row for each active employee: what happened at
                                        each level, the starting confidence, the risks,
                                        and the final result.

FLOW
    # 1. Load and check the files.
    LOAD the results of Steps 1 to 4
    IF a file is missing, out of date, or fails a check:
        STOP

    # 2. Collect the evidence for each employee.
    FOR each match from a Step 3 rule:
        it is CLEAR
    FOR each LLM answer, use the first line that fits:
        the chosen manager does not fit the quoted text      -> drop the manager
        the HR record has only one name, such as "Jordan"    -> drop the manager
                                                   # See "fits the text" below
        a document answer about a whole department           -> a CLUE for its head
                                                   # Such as "HR reports into the CFO"
        a document answer does not identify the employee     -> do not use it
        relationship is dotted_line or not_manager           -> do not use it
        match_status is ambiguous or no_specific_person      -> do not use it
        a document answer with relationship possible         -> it is a CLUE
        match_status is likely                               -> it is a CLUE
        not_in_list, with only one name, such as "Chris"     -> it is a CLUE
        anything else                                        -> it is CLEAR
    # not_in_list has no ID, so that person can never be chosen.
    # Fits the text: the quote or mention has the manager's first or last name, or their
    # title, and that title is unique, or the office in the text is theirs, or the text
    # names no office and they work in the employee's office. This stops an answer like
    # "Robert's supply chain team" -> Lori Ingram, or "Plant Manager - Birmingham" ->
    # the Findlay plant manager.
    # In HR, possible counts like direct, such as "weekly check-ins with Ethan Adams".
    # The HR field is meant for the manager, so naming someone there is a strong signal.

    # 3. Look for each manager. Stop at the first level that finds one.
    FOR each employee:
        can_choose = all active people, except the employee

        Level 0, rules:
            IF a Step 3 rule matches someone in can_choose: FOUND
            ELSE IF a rule matches someone we cannot choose: go to Level 2
            ELSE IF HR is blank:                            go to Level 2
            ELSE:                                           go to Level 1

        Level 1, HR text that the LLM read:
            IF CLEAR evidence or a CLUE points to someone in can_choose: FOUND
            ELSE:                                           go to Level 2

        Level 2, documents that the LLM read:
            IF CLEAR documents point to only one person in can_choose: FOUND
            ELSE: leave the manager blank for now           # Part 6 can use Level 3
            # A CLUE in a document cannot choose the manager. It can show a conflict.

    # 4. Set the confidence. Do this for every manager that is found, also at Level 3.
    start = high      Level 0, with the exact full name in HR, even if a title follows it
            medium    Level 0, with only a title or with a typing mistake
                      Level 1, with CLEAR evidence
                      Level 2
            low       Level 1, with only a CLUE
                      Level 3

    risks = low       any evidence points to someone else   # Check every document
            medium    the employee is in Manufacturing Operations or Manufacturing
                      Engineering                           # See COMPANY.md
                      If the department is blank, use the departments of people with the
                      same title.

    confidence = the lowest of start and all the risks      # Risks never raise it
    IF the manager is blank:
        confidence = unknown

    # 5. Remove loops, such as A -> B -> C -> A.
    FOR each loop:
        leave the manager blank for everyone in it          # We cannot tell which is wrong

    # 6. Level 3, team: guess from similar employees.
    department = the employee's department
                 IF it is blank: the department of everyone with the same title
                                 # Also used for the risk in part 4
    FOR each employee who still has no manager and is not in a loop:
        IF the records point to a specific person:          # We must not replace them
                - any CLEAR evidence names someone, even someone we cannot choose
                - or HR has only one word, such as "Pat"
            do not guess
        IF the employee has reports:        # Their manager is a level higher than their
            do not guess                    # team's. This also means no loop is possible.
        IF there is no department:          # Blank, and the title does not give one
            do not guess
        similar = HR records with a manager's exact full name, even if a title follows it,
                  from employees who have the same department and office, no reports,
                  and are not in a loop         # A loop's records cannot all be right
        IF there are at least 5, they all give the same person, and that person is in
                can_choose:
            FOUND                                           # Always low
        ELSE:
            leave the manager blank

    # 7. Explain, check, and write the result.
    Code writes one or two sentences for each employee:
        1. where the manager was found, or why the manager is blank
        2. the risks that set the final confidence, if there are any
    IF there is only one CEO, and their manager is blank:
        say that we assume the CEO is at the top            # Still unknown
    CHECK the columns, employees, managers, loops, confidence, and reasons
    IF a check fails:
        STOP                                                # Do not write either file
    WRITE trace.csv and submission.csv

    # 8. Validate.
    CHECK submission.csv again, and compare both files with a fresh run
    PRINT PASS or FAIL for each check

    # The confidence shows how strong the evidence is. It does not measure accuracy.

RUN (from the project folder, after Steps 1 to 4)
    python3 scripts/step5_build_submission.py all

    all runs these parts in order. You can also run one part at a time:
        build        Do parts 1 to 7.                                   Writes both files.
        validate     Make the results again in memory, then do part 8.  Writes nothing.
"""

from __future__ import annotations

import argparse
import json
import re
import sys
from collections import Counter, defaultdict
from dataclasses import dataclass, field, replace

from step1_deduplicate import (
    DEFAULT_OUTPUT_DIR, PROJECT_ROOT, DataError, Record, finding, full_name,
    normalize, percent, read_csv, table, write_csv,
)
from step2_find_active import CUTOFF_DATE
from step3_match_managers import (
    BLANK, MATCHES_FILE, NAME, NAME_TITLE, RULES, TYPO, People, load_input,
    match_managers,
)
from step4_read_with_llm import (
    DIRECT, HR, MATCHED, NOT_IN_LIST, POSSIBLE, load_evidence,
)

DEFAULT_SUBMISSION = PROJECT_ROOT / "submission.csv"
COLUMNS = (
    "employee_id", "inferred_manager_employee_id", "confidence", "reasoning_summary",
)

HIGH, MEDIUM, LOW, UNKNOWN = LEVELS = ("high", "medium", "low", "unknown")

# COMPANY.md says that reporting lines in these teams can be out of date or recorded
# inconsistently. Limiting them to medium is our judgment.
LESS_CERTAIN_DEPARTMENTS = {
    "Manufacturing Operations": "plant records can be outdated",
    "Manufacturing Engineering": "manufacturing engineering records can be inconsistent",
}

TRACE_FILE = "trace.csv"
LEVEL_0, LEVEL_1, LEVEL_2, LEVEL_3 = SEARCH_LEVELS = (
    "level_0_rules", "level_1_hr", "level_2_documents", "level_3_team",
)
LEVEL_NAMES = dict(zip(SEARCH_LEVELS, (
    "Level 0: Rules", "Level 1: HR, read by the LLM", "Level 2: Documents", "Level 3: Team",
)))
NOT_FOUND = "Not found"
TRACE_COLUMNS = (
    "employee_id", "employee_name", "hr_text", *SEARCH_LEVELS, "found_at",
    "found_manager_id", "found_manager_name", "starting_confidence", "risks", "quote",
    "loop", "final_manager_id", "final_confidence", "reasoning_summary",
)

LLM = "llm"  # How the manager was found, if it was not a Step 3 rule.

# Level 3 needs at least this many similar employees. This is our judgment.
MIN_SIMILAR = 5

TOP_TITLE = "CEO"

# The head of a department has one of these titles. A sentence about a whole department,
# such as "HR reports into the CFO", is only used for its head, and only as a clue.
LEADER_TITLE = re.compile(r"\b(CEO|CFO|CIO|VP|Director|Chief|Head|General Counsel)\b")

# Longer HR text is described instead of copied, so the reasoning stays short.
MAX_TEXT_LENGTH = 60


@dataclass(frozen=True)
class Evidence:
    """One source that points to one person as the manager."""
    source: str       # HR, or the path of the document.
    manager_id: str   # Blank if the person has no employee record.
    text: str         # The HR text, or how the document refers to the manager.
    found_by: str     # The Step 3 rule, or LLM.
    is_clear: bool
    quote: str = ""   # From the source, if the LLM found it.


@dataclass(frozen=True)
class Case:
    """Everything we know about one employee's manager."""
    employee: Record
    evidence: list[Evidence]  # HR is first.
    hr_note: str              # Why HR does not point to anyone, if it does not.
    match: dict[str, str]     # The employee's row from Step 3.
    hr_answer: dict[str, str] | None  # What the LLM found in the HR text, if it read it.


@dataclass(frozen=True)
class Search:
    """What Levels 0 to 2 found for one employee."""
    level: str                 # Where the manager was found, or a blank.
    evidence: Evidence | None  # The evidence for that manager.
    notes: dict[str, str]      # What happened at each level.


@dataclass(frozen=True)
class Decision:
    employee_id: str
    manager_id: str
    confidence: str
    reasoning: str
    basis: str  # What decided the result. Only used in the summary.
    trace: dict[str, str] = field(default_factory=dict)  # Part of the row in trace.csv.

    def row(self) -> dict[str, str]:
        values = (self.employee_id, self.manager_id, self.confidence, self.reasoning)
        return dict(zip(COLUMNS, values))


class Directory:
    """Facts about people that affect who can be chosen and the confidence."""

    def __init__(self, people: People):
        self.people = {person["employee_id"]: person for person in people.everyone}
        self.active_ids = {person["employee_id"] for person in people.active}
        self.restored_ids = {
            person["employee_id"] for person in people.active
            if person["last_active_date"] < CUTOFF_DATE
        }
        self.title_departments = defaultdict(set)
        for person in people.everyone:
            self.title_departments[person["title"]].add(person["department"])

    def describe(self, person_id: str) -> str:
        person = self.people[person_id]
        text = f"{full_name(person)} ({person_id})"
        if person_id in self.active_ids:
            return text
        return f"{text}, who appears inactive (last active: {person['last_active_date']})"

    def department_head(self, department: str) -> str:
        """The one active person in this department with a leader's title, or a blank."""
        heads = [
            i for i in sorted(self.active_ids) if self.people[i]["department"] == department
            and LEADER_TITLE.search(self.people[i]["title"])
        ]
        return heads[0] if len(heads) == 1 else ""

    def departments(self, person: Record) -> set[str]:
        """The person's department. If it is blank, the departments of the same title."""
        if person["department"]:
            return {person["department"]}
        return self.title_departments.get(person["title"], set()) - {""}

    def department_limit(self, person: Record) -> str:
        """Return why this person's reporting line is less certain, or a blank."""
        departments = self.departments(person)
        reasons = [LESS_CERTAIN_DEPARTMENTS[d] for d in LESS_CERTAIN_DEPARTMENTS
                   if d in departments]
        return reasons[0] if reasons else ""


# --------------------------------------------------------------------------
# Write short, clear text
# --------------------------------------------------------------------------

def count_sentences(text: str) -> int:
    """Count sentence endings. Do not count initials or common short forms, like 'Sr.'."""
    text = re.sub(r"\b([A-Z]|Sr|Jr|Dr|Mr|Ms|Mrs|St|vs|etc)\.", r"\1", text)
    return len(re.findall(r"[.!?]+[\"'”’)\]]*(?=\s|$)", text))


def quote_text(text: str, instead: str) -> str:
    """Quote short text. Describe longer text, or text with a full sentence, instead."""
    text = " ".join(text.split())
    if len(text) > MAX_TEXT_LENGTH or count_sentences(text):
        return instead
    return '"' + text.replace('"', "'") + '"'


def is_one_name(text: str) -> bool:
    """Check for one name, such as "Chris". A username like "jo.lee" has two."""
    return len(normalize(text).split()) < 2


def start_sentence(text: str) -> str:
    """Start with a capital letter, but do not change the path of a document."""
    return text if re.match(r"\S+\.md\b", text) else text[:1].upper() + text[1:]


def describe_manager(evidence: Evidence, directory: Directory) -> str:
    if evidence.manager_id:
        return directory.describe(evidence.manager_id)
    if is_one_name(evidence.text):
        return f"{quote_text(evidence.text, 'one name')}, which is only a first name"
    return f"{quote_text(evidence.text, 'someone')}, who is not in the employee list"


def describe_evidence(evidence: Evidence, manager: str) -> str:
    """Say what one source shows, without a capital letter or a period."""
    verb = "says" if evidence.is_clear else "suggests"
    if evidence.source != HR:
        return f"{evidence.source} {verb} the manager is {manager}"
    if not evidence.manager_id and is_one_name(evidence.text):
        return f"the HR record says the manager is {manager}"
    if evidence.found_by == LLM:
        if evidence.is_clear and evidence.manager_id:
            return f"the HR record names {manager} as the manager"
        return f"the HR record {verb} the manager is {manager}"
    if evidence.found_by in (NAME, NAME_TITLE):
        return f"the HR record says the manager is {manager}"
    if evidence.found_by == TYPO:
        text = quote_text(evidence.text, "a name")
        return f"the HR record says {text}, which looks like a typo for {manager}"
    text = quote_text(evidence.text, "a title")
    return f"the HR record gives only a title, {text}, which matches {manager}"


def explain_choice(case: Case, search: Search, directory: Directory) -> str:
    """Write the first sentence, for a manager found at Levels 0 to 2."""
    evidence = search.evidence
    name = full_name(directory.people[evidence.manager_id])
    sentence = describe_evidence(evidence, name)
    if search.level == LEVEL_2:
        return start_sentence(f"{explain_hr_gap(case, directory)}, but {sentence}.")
    quote = " ".join(evidence.quote.split()).rstrip(".!?").replace('"', "'")
    if quote and not count_sentences(quote):
        sentence += f': "{quote}"'
    return start_sentence(f"{sentence}.")


def explain_hr_gap(case: Case, directory: Directory) -> str:
    """Say briefly why HR was not enough, so that we had to use a document."""
    hr = next((item for item in case.evidence if item.source == HR), None)
    if hr:
        return describe_evidence(hr, describe_manager(hr, directory))
    if case.match["match_case"] == BLANK:
        return case.hr_note
    text = quote_text(case.match["manager_name_raw"], "")
    return f"the HR record says only {text}" if text else case.hr_note


def add_risks(sentence: str, reasons: list[str], level: str) -> str:
    """Add the second sentence, but do not repeat anything in the first one.

    At Level 2, the first sentence already has the word "but".
    """
    reasons = [reason for reason in reasons if reason.lower() not in sentence.lower()]
    if not reasons:
        return sentence
    text = ", and ".join(reasons)
    return f"{sentence} {start_sentence(text) if level == LEVEL_2 else f'But {text}'}."


# --------------------------------------------------------------------------
# Put all the evidence for each employee together
# --------------------------------------------------------------------------

def fits_text(row: dict[str, str], employee: Record, directory: Directory) -> bool:
    """Check that the manager the LLM chose matches what the source says."""
    person = directory.people[row["manager_employee_id"]]
    text = normalize(" ".join([row["manager_mentioned"], *json.loads(row["quotes"])]))
    words = set(text.split())
    names = {normalize(person["first_name"]), *normalize(person["last_name"]).split()}
    if names & words:
        return True
    title = normalize(person["title"])
    if not title or f" {title} " not in f" {text} ":
        return False
    same_title = [i for i in directory.active_ids
                  if normalize(directory.people[i]["title"]) == title]
    if len(same_title) == 1:
        return True
    city = normalize(person["office_location"].split(",")[0])
    cities = {normalize(p["office_location"].split(",")[0]) for p in directory.people.values()}
    named = {c for c in cities if c and f" {c} " in f" {text} "}
    if named:
        return city in named
    return person["office_location"] == employee["office_location"]


def read_llm_row(row: dict[str, str], text: str) -> Evidence | None:
    """Turn an LLM answer into evidence, if it points to one person as the manager."""
    manager_id = row["manager_employee_id"]
    points_to_someone = manager_id or row["match_status"] == NOT_IN_LIST
    if row["relationship"] not in (DIRECT, POSSIBLE) or not points_to_someone:
        return None
    # The HR field is meant for the manager, so a check-in or "under" counts there.
    reports_to = row["relationship"] == DIRECT or (
        row["source"] == HR and row["relationship"] == POSSIBLE
    )
    is_clear = (
        reports_to
        and row["match_status"] in (MATCHED, NOT_IN_LIST)
        and bool(manager_id or not is_one_name(text))
    )
    # A quote with one or two words is often only a name, so use a longer one if possible.
    quotes = json.loads(row["quotes"])
    quote = next((q for q in quotes if len(q.split()) > 2), quotes[0])
    return Evidence(row["source"], manager_id, text, LLM, is_clear, quote)


def explain_no_hr_evidence(
    match: dict[str, str], row: dict[str, str] | None, directory: Directory
) -> str:
    if match["match_case"] == BLANK:
        return "the HR record has no manager"
    if row["relationship"] not in (DIRECT, POSSIBLE) and row["manager_employee_id"]:
        manager = directory.describe(row["manager_employee_id"])
        return f"the HR record mentions {manager}, but not clearly as the manager"
    text = quote_text(match["manager_name_raw"], "")
    if not text:
        return "the HR record does not clearly name the manager"
    if is_one_name(match["manager_name_raw"]):
        return f"the HR record says {text}, which is only a first name"
    return f"the HR record says {text}, which does not name one person"


def build_cases(
    people: People, matches: list[dict[str, str]], llm_rows: list[dict[str, str]],
    directory: Directory,
) -> list[Case]:
    hr_rows = {row["employee_id"]: row for row in llm_rows if row["source"] == HR}
    document_rows = defaultdict(list)
    departments = {normalize(p["department"]): p["department"] for p in people.active}
    for row in llm_rows:
        if row["source"] == HR:
            continue
        if not row["employee_id"]:
            # A sentence about a whole department is a clue about its head.
            department = departments.get(normalize(row["employee_mentioned"]), "")
            head = directory.department_head(department) if department else ""
            if not head or head == row["manager_employee_id"]:
                continue
            row = {**row, "employee_id": head, "relationship": POSSIBLE}
        document_rows[row["employee_id"]].append(row)

    def checked(row: dict[str, str] | None, employee: Record) -> dict[str, str] | None:
        """Drop a manager the LLM chose if they do not fit the quoted text, or if the HR
        record has only one name, such as "Jordan". One name is never enough, even if the
        LLM narrows it down by office, so the result does not change when the LLM runs
        again."""
        if not row or not row["manager_employee_id"]:
            return row
        one_name = row["source"] == HR and is_one_name(employee["manager_name_raw"])
        if one_name or not fits_text(row, employee, directory):
            return {**row, "manager_employee_id": ""}
        return row

    cases = []
    for employee, match in zip(people.active, matches):  # Both are in the same order.
        employee_id, text = employee["employee_id"], match["manager_name_raw"]
        row = checked(hr_rows.get(employee_id), employee)
        hr = None
        if match["match_case"] in RULES:
            hr = Evidence(
                HR, match["manager_employee_id"], text, match["match_case"], True
            )
        elif row:
            # If no one matches, use the name the LLM found instead of all the HR text.
            found = row["manager_employee_id"]
            hr = read_llm_row(row, text if found else row["manager_mentioned"] or text)
        documents = [
            read_llm_row(r, r["manager_mentioned"])
            for r in (checked(r, employee) for r in document_rows[employee_id])
        ]
        evidence = [item for item in (hr, *documents) if item]
        note = "" if hr else explain_no_hr_evidence(match, row, directory)
        cases.append(Case(employee, evidence, note, match, row))
    return cases


# --------------------------------------------------------------------------
# Levels 0 to 2: look in HR, then in the documents
# --------------------------------------------------------------------------

def search_sources(case: Case, directory: Directory) -> Search:
    """Look one level at a time, and stop at the first one that finds one active person."""
    can_choose = directory.active_ids - {case.employee["employee_id"]}
    match_case = case.match["match_case"]
    is_rule = match_case in RULES
    hr = next((item for item in case.evidence if item.source == HR), None)
    found, level = (hr, LEVEL_0 if is_rule else LEVEL_1) if (
        hr and hr.manager_id in can_choose
    ) else (None, "")
    notes = {}

    if level == LEVEL_0:
        notes[LEVEL_0] = (
            f"Found {directory.describe(hr.manager_id)} with the rule {match_case}. Stop."
        )
    elif is_rule:
        notes[LEVEL_0] = (
            f"The rule {match_case} matches {directory.describe(hr.manager_id)}. This "
            "person cannot be chosen. Go to Level 2."
        )
    elif match_case == BLANK:
        notes[LEVEL_0] = "HR is blank. Go to Level 2."
    else:
        notes[LEVEL_0] = f"{case.match['reason']}. Go to Level 1."

    if level == LEVEL_0:
        notes[LEVEL_1] = "Not needed."
    elif is_rule or match_case == BLANK:
        notes[LEVEL_1] = (
            "Skipped, because a rule has already read the HR text." if is_rule
            else "Skipped, because HR is blank."
        )
    else:
        answer = f"({case.hr_answer['match_status']}, {case.hr_answer['relationship']})"
        if found:
            kind = "clear evidence" if hr.is_clear else "a clue"
            notes[LEVEL_1] = (
                f"Found {directory.describe(hr.manager_id)} from {kind} {answer}. Stop."
            )
        else:
            why = describe_evidence(hr, describe_manager(hr, directory)) if hr else case.hr_note
            notes[LEVEL_1] = f"{start_sentence(why)} {answer}. Go to Level 2."

    documents = [item for item in case.evidence if item.source != HR]
    said = "; ".join(dict.fromkeys(
        describe_evidence(item, describe_manager(item, directory)) for item in documents
    ))
    if found:
        notes[LEVEL_2] = "Only used to check for conflicts. " + (
            f"{start_sentence(said)}." if said else "There is no document evidence."
        )
        return Search(level, found, notes)

    usable = [item for item in documents if item.is_clear and item.manager_id in can_choose]
    if len({item.manager_id for item in usable}) == 1:
        found = usable[0]
        notes[LEVEL_2] = (
            f"Found {directory.describe(found.manager_id)} in {found.source}. Stop."
        )
        if len(documents) > 1:
            notes[LEVEL_2] += f" All document evidence: {said}."
        return Search(LEVEL_2, found, notes)

    if usable:
        why = f"Clear documents point to different active people: {said}"
    elif said:
        why = start_sentence(said)
        if not any(item.is_clear for item in documents):
            why = f"Only a clue: {said}"
    else:
        why = "There is no document evidence"
    notes[LEVEL_2] = f"{why}. Go to Level 3."
    return Search("", None, notes)


# --------------------------------------------------------------------------
# Set the confidence and write the reasoning
# --------------------------------------------------------------------------

def find_starting_confidence(search: Search) -> str:
    """The level and the evidence decide where the confidence starts."""
    evidence = search.evidence
    if not evidence.is_clear:
        return LOW
    if search.level == LEVEL_0 and evidence.found_by in (NAME, NAME_TITLE):
        return HIGH
    return MEDIUM


def find_risks(
    case: Case, manager_id: str, directory: Directory
) -> list[tuple[str, str]]:
    """Return each risk, as the highest confidence it allows and the reason for it."""
    risks = []
    department_limit = directory.department_limit(case.employee)
    if department_limit:
        risks.append((MEDIUM, department_limit))

    others = [item for item in case.evidence if item.manager_id != manager_id]
    risks += [
        (LOW, describe_evidence(item, describe_manager(item, directory))) for item in others
    ]
    return list(dict.fromkeys(risks))  # Remove repeats, but keep the order.


def conclude(
    case: Case, level: str, manager_id: str, start: str, sentence: str, basis: str,
    trace: dict[str, str], directory: Directory,
) -> Decision:
    """Lower the starting confidence if there are risks, then write the reasoning."""
    risks = find_risks(case, manager_id, directory)
    confidence = max([start, *(risk for risk, _ in risks)], key=LEVELS.index)
    reasons = [reason for risk, reason in risks if risk == confidence]
    return Decision(
        case.employee["employee_id"], manager_id, confidence,
        add_risks(sentence, reasons, level), basis,
        {
            **trace, "found_at": LEVEL_NAMES[level], "found_manager_id": manager_id,
            "found_manager_name": full_name(directory.people[manager_id]),
            "starting_confidence": start,
            "risks": "; ".join(f"{reason} ({risk})" for risk, reason in risks),
        },
    )


def leave_blank(case: Case, search: Search, directory: Directory) -> Decision:
    """Explain why there is no manager, and name any manager recorded in the sources."""
    notes, agree, seen = [case.hr_note] if case.hr_note else [], [], set()
    for item in case.evidence:
        who = item.manager_id or " ".join(normalize(item.text).split()[:2])
        if who in seen:
            agree.append(item.source)  # The same person as an earlier source.
            continue
        seen.add(who)
        notes.append(describe_evidence(item, describe_manager(item, directory)))
    reasoning = start_sentence("; ".join(dict.fromkeys(notes))) + "."
    if agree:
        sources = list(dict.fromkeys(agree))
        verb = "does" if len(sources) == 1 else "do"
        reasoning += f" So {verb} {' and '.join(sources)}."
    if case.match["match_case"] == BLANK and not case.evidence:
        reasoning = (
            "The HR record has no manager, and no document or coworker points to one."
        )

    deciding = [item for item in case.evidence if item.is_clear] or case.evidence
    active = {item.manager_id for item in deciding} & directory.active_ids
    if len(active) > 1 and any(item.is_clear for item in deciding):
        basis = "Documents name different active managers"
    elif active:
        basis = "A document gives only a clue"
    elif any(item.manager_id for item in deciding):
        basis = "The recorded manager is inactive"
    elif any(not is_one_name(item.text) for item in deciding):
        basis = "The recorded manager has no employee record"
    else:
        basis = "No source identifies a manager"
    return Decision(
        case.employee["employee_id"], "", UNKNOWN, reasoning, basis,
        {**search.notes, "found_at": NOT_FOUND},
    )


def decide(case: Case, search: Search, directory: Directory) -> Decision:
    if not search.evidence:
        return leave_blank(case, search, directory)
    evidence = search.evidence
    basis = LEVEL_NAMES[search.level]
    if search.level == LEVEL_0:
        basis += f" ({evidence.found_by})"
    elif not evidence.is_clear:
        basis += " (clue)"
    trace = {**search.notes, LEVEL_3: "Not needed.", "quote": evidence.quote}
    return conclude(
        case, search.level, evidence.manager_id, find_starting_confidence(search),
        explain_choice(case, search, directory), basis, trace, directory,
    )


def find_loops(managers: dict[str, str]) -> list[list[str]]:
    """Follow each person's managers upwards. Return the people in each loop once."""
    loops, done = [], set()
    for start in managers:
        path, person = [], start
        while person and person not in done and person not in path:
            path.append(person)
            person = managers.get(person, "")
        if person and person in path:
            loops.append(path[path.index(person):])
        done.update(path)
    return loops


def remove_loops(
    decisions: list[Decision], directory: Directory
) -> tuple[list[Decision], list[list[str]]]:
    """Leave the manager blank for everyone in a loop.

    We cannot tell which line is wrong. Removing lines cannot create another loop.
    """
    by_id = {decision.employee_id: decision for decision in decisions}
    loops = find_loops({d.employee_id: d.manager_id for d in decisions})
    for loop in loops:
        names = [full_name(directory.people[person]) for person in (*loop, loop[0])]
        for person in loop:
            manager = directory.describe(by_id[person].manager_id)
            trace = {
                **by_id[person].trace, "loop": " -> ".join(names),
                LEVEL_3: "Not used, because this person is in a loop.",
            }
            by_id[person] = replace(
                by_id[person], manager_id="", confidence=UNKNOWN, basis="In a loop",
                trace=trace,
                reasoning=(
                    f"The records point to {manager}, but that would make a loop "
                    f"({' -> '.join(names)}), so we left it blank."
                ),
            )
    return [by_id[decision.employee_id] for decision in decisions], loops


# --------------------------------------------------------------------------
# Level 3: use the manager of similar employees
# --------------------------------------------------------------------------

def find_group(employee: Record, directory: Directory) -> tuple[str, str] | None:
    """The department and office. None if the department is blank and cannot be found."""
    departments = directory.departments(employee)
    if len(departments) != 1:
        return None
    return next(iter(departments)), employee["office_location"]


def find_team_records(
    cases: list[Case], skip: set[str], directory: Directory
) -> dict[tuple[str, str], list[str]]:
    """For each department and office, list the managers that HR gives by full name.

    Skip people with reports, and people in a loop, whose records cannot all be right.
    """
    records = defaultdict(list)
    for case in cases:
        employee = case.employee
        group = find_group(employee, directory)
        if group and employee["employee_id"] not in skip:
            records[group] += [
                item.manager_id for item in case.evidence
                if item.source == HR and item.found_by in (NAME, NAME_TITLE)
            ]
    return records


def explain_no_guess(
    case: Case, has_reports: set[str], group: tuple[str, str] | None, records: list[str],
    directory: Directory,
) -> str:
    """Return why Level 3 cannot be used, or a blank if it can."""
    employee = case.employee
    names_someone = any(item.is_clear for item in case.evidence)
    if names_someone or len(employee["manager_name_raw"].split()) == 1:
        return "Not used, because the records point to a specific person"
    if employee["employee_id"] in has_reports:
        return "Not used, because this person has reports"
    if group is None:
        return "Not used, because the department is blank, and the title is in several"
    if len(records) < MIN_SIMILAR:
        return f"Only {len(records)} similar HR records give a full name. {MIN_SIMILAR} are needed"
    if len(set(records)) > 1:
        return f"The {len(records)} similar HR records do not all give the same manager"
    if records[0] not in directory.active_ids - {employee["employee_id"]}:
        return (
            f"Similar HR records give {directory.describe(records[0])}. This person cannot "
            "be chosen"
        )
    return ""


def add_team_guesses(
    cases: list[Case], decisions: list[Decision], directory: Directory
) -> list[Decision]:
    """Use Level 3 for anyone who still has no manager, except people in a loop.

    This cannot create a loop. A guess is only made for someone without reports, and the
    manager it uses already has reports.
    """
    has_reports = {decision.manager_id for decision in decisions if decision.manager_id}
    in_loop = {decision.employee_id for decision in decisions if decision.trace.get("loop")}
    team_records = find_team_records(cases, has_reports | in_loop, directory)
    result = []
    for case, decision in zip(cases, decisions):  # In the same order.
        if decision.manager_id or decision.trace.get("loop"):
            result.append(decision)
            continue
        group = find_group(case.employee, directory)
        records = team_records.get(group, [])
        why_not = explain_no_guess(case, has_reports, group, records, directory)
        if why_not:
            trace = {**decision.trace, LEVEL_3: f"{why_not}. Stop."}
            result.append(replace(decision, trace=trace))
            continue

        manager_id = records[0]
        place = f"{group[0]} in {group[1].split(',')[0]}"
        sentence = (
            "No record names the manager, so this is a guess: all "
            f"{len(records)} coworkers in {place} have "
            f"{full_name(directory.people[manager_id])} as their manager"
        )
        sources = dict.fromkeys(
            item.source for item in case.evidence if item.manager_id == manager_id
        )
        if sources:
            verb = "hints" if len(sources) == 1 else "hint"
            sentence += f", and {' and '.join(sources)} also {verb} at this"
        trace = {**decision.trace, LEVEL_3: (
            f"Found {directory.describe(manager_id)}. All {len(records)} similar HR records "
            f"({place}) agree. Stop."
        )}
        result.append(conclude(
            case, LEVEL_3, manager_id, LOW, f"{sentence}.", LEVEL_NAMES[LEVEL_3], trace,
            directory,
        ))
    return result


def explain_top(decisions: list[Decision], directory: Directory) -> list[Decision]:
    """If there is only one CEO and their manager is blank, say what we assume."""
    top = [d for d in decisions if directory.people[d.employee_id]["title"] == TOP_TITLE]
    if len(top) != 1 or top[0].manager_id or top[0].trace.get("loop"):
        return decisions
    changed = replace(
        top[0], basis="CEO", reasoning="As the CEO, this person is assumed to be at the top, with no manager."
    )
    return [changed if decision is top[0] else decision for decision in decisions]


# --------------------------------------------------------------------------
# Load the input, build the result, and check it
# --------------------------------------------------------------------------

@dataclass(frozen=True)
class Result:
    people: People
    directory: Directory
    cases: list[Case]
    decisions: list[Decision]
    loops: list[list[str]]

    @property
    def rows(self) -> list[dict[str, str]]:
        return [decision.row() for decision in self.decisions]

    @property
    def trace_rows(self) -> list[dict[str, str]]:
        return [
            {
                **dict.fromkeys(TRACE_COLUMNS, ""),
                "employee_id": decision.employee_id,
                "employee_name": full_name(case.employee),
                "hr_text": " ".join(case.employee["manager_name_raw"].split()),
                **decision.trace,
                "final_manager_id": decision.manager_id,
                "final_confidence": decision.confidence,
                "reasoning_summary": decision.reasoning,
            }
            for case, decision in zip(self.cases, self.decisions)
        ]


def build_result(
    people: People, matches: list[dict[str, str]], llm_rows: list[dict[str, str]]
) -> Result:
    directory = Directory(people)
    cases = build_cases(people, matches, llm_rows, directory)
    searches = [search_sources(case, directory) for case in cases]
    decisions = [
        decide(case, search, directory) for case, search in zip(cases, searches)
    ]
    decisions, loops = remove_loops(decisions, directory)
    decisions = add_team_guesses(cases, decisions, directory)
    decisions = explain_top(decisions, directory)
    return Result(people, directory, cases, decisions, loops)


def load_result() -> Result:
    people = load_input()
    matches_path = DEFAULT_OUTPUT_DIR / MATCHES_FILE
    if not matches_path.exists():
        raise DataError(f"Missing: {matches_path}. Run Step 3 first")
    matches = read_csv(matches_path)
    if matches != match_managers(people):
        raise DataError(f"{matches_path} is out of date or was changed. Run Step 3 again")
    return build_result(people, matches, load_evidence())


def check_rows(rows: list[dict[str, str]], people: People) -> dict[str, bool]:
    """Check only the rows and the people, without using how the managers were chosen."""
    employee_ids = [person["employee_id"] for person in people.active]
    active_ids = set(employee_ids)
    managers = {r.get("employee_id"): r.get("inferred_manager_employee_id") for r in rows}
    return {
        "The columns are the ones CASE.md requires, in the same order":
            bool(rows) and all(tuple(row) == COLUMNS for row in rows),
        "Every active employee has exactly one row, and no one else has a row":
            [row.get("employee_id") for row in rows] == employee_ids,
        "Every manager is active":
            all(manager in active_ids for manager in managers.values() if manager),
        "No one is their own manager":
            all(employee != manager for employee, manager in managers.items()),
        "There are no loops": not find_loops(managers),
        "Every confidence is valid, and it is unknown only if the manager is blank":
            all(row.get("confidence") in LEVELS
                and (row["confidence"] == UNKNOWN)
                == (not row.get("inferred_manager_employee_id")) for row in rows),
        "Every row has one or two sentences of reasoning":
            all(1 <= count_sentences(row.get("reasoning_summary") or "") <= 2
                for row in rows),
    }


# --------------------------------------------------------------------------
# Reporting helpers
# --------------------------------------------------------------------------

def heading(number: int, title: str, purpose: str, assumption: str) -> None:
    print(f"\n{'=' * 78}\nSTEP 5.{number}  {title}\n{'=' * 78}")
    print(f"Purpose:    {purpose}")
    print(f"Assumption: {assumption}\n\nResult:")


# --------------------------------------------------------------------------
# The two parts of this step
# --------------------------------------------------------------------------

def step_build(result: Result) -> bool:
    heading(
        1, "Choose each manager and write the files",
        "Look for an active manager one level at a time, and show how sure we are.",
        "HR comes first, and similar employees often have the same manager.",
    )
    failed = [name for name, passed in check_rows(result.rows, result.people).items()
              if not passed]
    if failed:
        raise DataError(f"Nothing was written, because these checks failed: {failed}")
    path = DEFAULT_SUBMISSION
    trace_path = DEFAULT_OUTPUT_DIR / TRACE_FILE
    write_csv(trace_path, TRACE_COLUMNS, result.trace_rows)
    write_csv(path, COLUMNS, result.rows)

    decisions = result.decisions
    total = len(decisions)
    print("A. How sure are we?")
    levels = Counter(decision.confidence for decision in decisions)
    table(("Confidence", "Employees"), [
        (level, percent(levels[level], total)) for level in LEVELS
    ])

    print("\nB. What decided each result?")
    print("   This shows the level that found the manager, or why the manager is blank.")
    bases = Counter((bool(d.manager_id), d.basis) for d in decisions)
    table(("Filled", "Basis", "Employees"), [
        ("yes" if filled else "no", basis, count)
        for (filled, basis), count in
        sorted(bases.items(), key=lambda item: (not item[0][0], -item[1], item[0][1]))
    ])

    print("\nC. Which managers did Step 2 add back?")
    print("   Confirming these people would check many reporting lines at once.")
    chosen = Counter(d.manager_id for d in decisions if d.manager_id)
    restored = sorted(result.directory.restored_ids, key=lambda i: (-chosen[i], i))
    table(("Manager", "ID", "Last activity", "Employees"), [
        (full_name(result.directory.people[i]), i,
         result.directory.people[i]["last_active_date"], chosen[i]) for i in restored
    ])

    print("\nD. Who is named as a manager but cannot be chosen?")
    print("   This counts employees with clear evidence, even if another manager was chosen.")
    others = defaultdict(set)
    for case in result.cases:
        for item in case.evidence:
            if item.is_clear and item.manager_id not in result.directory.active_ids:
                name = describe_manager(item, result.directory)
                others[name].add(case.employee["employee_id"])
    table(("Person", "Employees"), sorted(
        ((name, len(ids)) for name, ids in others.items()), key=lambda row: (-row[1], row[0])
    ))

    print("\nE. Were there any loops before they were removed?")
    for loop in result.loops:
        names = [full_name(result.directory.people[i]) for i in (*loop, loop[0])]
        print(f"  {' -> '.join(names)}")
    if not result.loops:
        print("  No")

    print(f"\nWrote {path}")
    print(f"Wrote {trace_path}")
    filled = total - levels[UNKNOWN]
    finding(
        f"{filled} of {total} employees have a manager, and every manager is active. The "
        f"other {levels[UNKNOWN]} are blank, with a reason. The levels show how "
        "strong the evidence is, not how accurate it is."
    )
    return True


def step_validate(result: Result) -> bool:
    heading(
        2, "Check the files that were written",
        "Check that submission.csv is valid, and that both files match a fresh run.",
        "Steps 1 to 4 and the rules are right. Only the last two checks use them again.",
    )
    path, trace_path = DEFAULT_SUBMISSION, DEFAULT_OUTPUT_DIR / TRACE_FILE
    for file in (path, trace_path):
        if not file.exists():
            print(f"  Missing: {file}. Run `build` first.")
            return False

    rows = read_csv(path)
    checks = {
        **check_rows(rows, result.people),
        "submission.csv matches a fresh run": rows == result.rows,
        "trace.csv matches a fresh run": read_csv(trace_path) == result.trace_rows,
    }
    table(("Check", "Result"), [(n, "PASS" if ok else "FAIL") for n, ok in checks.items()])

    passed = all(checks.values())
    finding(
        "All checks passed."
        if passed else "At least one check failed. Do not use these files. Run `build` again."
    )
    return passed


STEPS = {
    "build": step_build,
    "validate": step_validate,
}


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Step 5: choose each active employee's current manager.",
        epilog="Run 'all' for the whole step, or run one part at a time.",
    )
    parser.add_argument("step", choices=[*STEPS, "all"], help="which part to run")
    args = parser.parse_args(argv)

    try:
        result = load_result()
        for name in STEPS if args.step == "all" else [args.step]:
            if not STEPS[name](result):
                return 1
    except (DataError, OSError) as error:
        print(f"ERROR: {error}", file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    sys.exit(main())
