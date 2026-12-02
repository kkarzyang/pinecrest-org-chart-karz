#!/usr/bin/env python3
"""Step 3: Use rules to find who each manager text refers to.

PURPOSE
    Find the manager texts that a rule can match to exactly one person. The others need
    an LLM. This step does not call an LLM, decide whether someone is still the manager,
    or set the confidence. A match can be wrong, especially for a title or typo.

INPUT
    output/active_employees.csv         The employees from Step 2. Only each employee's
                                        main row is used.
    output/deduplicated_employees.csv   Everyone from Step 1, including inactive people.
                                        Managers are matched to this list.
    data/employees.csv                  Only used to check the two files above.

OUTPUT
    output/manager_matches.csv          One row for each active employee:
        employee_id           The employee.
        manager_name_raw      The original manager text.
        match_case            The rule that matched, blank, or needs_llm.
        manager_employee_id   The manager. Empty for blank and needs_llm.
        reason                Why the employee has this match_case.

FLOW
    # 1. Load and check the files.
    employees = LOAD active_employees.csv
    everyone  = LOAD deduplicated_employees.csv
    IF a file is missing or out of date:
        STOP

    # 2. Match each employee's whole manager text.
    FOR each employee:
        IF the text is blank:
            match_case = blank
            NEXT employee

        FOR each rule, in this order:   # Ignore case, accents, punctuation, and spacing
            name           a full name                      "Ann Lee"
            name_title     a full name, then their title    "Ann Lee, Quality Manager"
            title_office   a title, then their office       "Quality Manager - Findlay"
            title          a title                          "VP Supply Chain"
            typo           a full name with one mistake     "Ann Lew" for "Ann Lee"

            found = everyone who matches this rule
            IF found is empty:
                try the next rule
            ELSE IF found has one person, and they are not the employee:
                match_case = this rule
                manager    = this person    # They may be inactive. Step 5 checks this.
                NEXT employee
            ELSE:                       # Several people, or only the employee
                match_case = needs_llm  # Never guess
                NEXT employee

        IF no rule matches:
            match_case = needs_llm      # Step 4 reads this text

    # 3. Write and check the file.
    WRITE manager_matches.csv
    CHECK the rows and manager IDs, and compare the file with a fresh run
    PRINT PASS or FAIL for each check

RUN (from the project folder, after Steps 1 and 2)
    python3 scripts/step3_match_managers.py all

    all runs these parts in order. You can also run one part at a time:
        count        Show what each rule matches.                       Writes nothing.
        match        Do parts 1 and 2, and write the result.            Writes the file.
        validate     Check the file.                                    Writes nothing.
"""

from __future__ import annotations

import argparse
import sys
from collections import Counter, defaultdict
from dataclasses import dataclass
from itertools import combinations
from textwrap import shorten

from step1_deduplicate import (
    DEFAULT_OUTPUT_DIR, DataError, Record, finding, full_name, normalize,
    percent, read_csv, table, write_csv,
)
from step2_find_active import ACTIVE_FILE, find_final, load_people

MATCHES_FILE = "manager_matches.csv"
COLUMNS = (
    "employee_id", "manager_name_raw", "match_case", "manager_employee_id", "reason",
)

BLANK, NAME, NAME_TITLE = "blank", "name", "name_title"
TITLE_OFFICE, TITLE, TYPO = "title_office", "title", "typo"
NEEDS_LLM = "needs_llm"


def city(person: Record) -> str:
    return person["office_location"].split(",")[0]  # "Findlay, OH" becomes "Findlay".


# The exact texts that can mean each person. These rules are tried in this order.
EXACT_RULES = {
    NAME: lambda p: {full_name(p)},
    NAME_TITLE: lambda p: {f"{full_name(p)} {p['title']}"},
    TITLE_OFFICE: lambda p: {
        f"{p['title']} {p['office_location']}", f"{p['title']} {city(p)}"
    },
    TITLE: lambda p: {p["title"]},
}
RULES = (*EXACT_RULES, TYPO)  # The typo rule is last.
CASES = (BLANK, *RULES, NEEDS_LLM)

REASONS = {
    BLANK: "There is no manager text",
    NAME: "The whole text is one person's full name",
    NAME_TITLE: "The whole text is one person's full name and title",
    TITLE_OFFICE: "Only one person has this title and office",
    TITLE: "Only one person has this title",
    TYPO: "The whole text is one typing mistake away from one person's full name",
}
NO_MATCH = "The whole text does not match any rule"
SEVERAL_PEOPLE = "Several people match the text"
SAME_PERSON = "The text matches the employee"

# How many results of each rule, and how many needs_llm texts, `count` shows. The most
# common come first, so that one new rule can help as many people as possible. All of the
# typo results are shown, because that rule does not need an exact match.
RESULTS_TO_SHOW = 5
TEXTS_TO_SHOW = 20


@dataclass(frozen=True)
class People:
    active: list[Record]    # The employees whose manager we look for.
    everyone: list[Record]  # The people who could be the manager.


# --------------------------------------------------------------------------
# Load the people, then put each active employee into a case
# --------------------------------------------------------------------------

def load_input() -> People:
    """Use the people in the Step 1 and Step 2 files, after checking both files."""
    people = load_people()  # Checks the Step 1 file against the export.
    active_path = DEFAULT_OUTPUT_DIR / ACTIVE_FILE
    if not active_path.exists():
        raise DataError(f"Missing: {active_path}. Run Step 2 first")
    active = read_csv(active_path)
    if active != [person.row for person in find_final(people)]:
        raise DataError(f"{active_path} is out of date or was changed. Run Step 2 again")
    return People(active, [person.row for person in people])


def has_one_mistake(text: str, name: str) -> bool:
    """Check whether exactly one typing mistake turns the name into the text."""
    same = 0
    while same < min(len(text), len(name)) and text[same] == name[same]:
        same += 1
    text, name = text[same:], name[same:]  # Compare from the first difference.
    return text != name and (
        text[1:] == name         # One letter was added.
        or text == name[1:]      # One letter is missing.
        or text[1:] == name[1:]  # One letter is different.
        or (text[:2] == name[:2][::-1] and text[2:] == name[2:])  # Two were swapped.
    )


def find_typo(text: str, names: dict[str, set[str]]) -> set[str]:
    """Return the ID of everyone whose full name is one typing mistake away."""
    if " " not in text:  # One word cannot be a full name.
        return set()
    return {i for name, ids in names.items() if has_one_mistake(text, name) for i in ids}


def match_managers(people: People) -> list[dict[str, str]]:
    """Match the manager text of each active employee, trying the rules in order."""
    lookups = {case: defaultdict(set) for case in EXACT_RULES}
    for case, texts in EXACT_RULES.items():
        for person in people.everyone:
            for text in texts(person):
                lookups[case][normalize(text)].add(person["employee_id"])

    def find_manager(employee: Record) -> tuple[str, str, str]:
        """Return the case, the manager's ID (or blank), and the reason."""
        text = employee["manager_name_raw"]
        if not text.strip():
            return BLANK, "", REASONS[BLANK]
        key = normalize(text)
        for case in RULES:
            if case == TYPO:
                ids = find_typo(key, lookups[NAME])
            else:
                ids = lookups[case].get(key, set())
            if len(ids) > 1:
                return NEEDS_LLM, "", SEVERAL_PEOPLE
            if ids == {employee["employee_id"]}:
                return NEEDS_LLM, "", SAME_PERSON
            if ids:
                return case, min(ids), REASONS[case]  # There is only one ID.
        return NEEDS_LLM, "", NO_MATCH

    return [
        dict(zip(COLUMNS, (
            employee["employee_id"], employee["manager_name_raw"], *find_manager(employee)
        )))
        for employee in people.active
    ]


# --------------------------------------------------------------------------
# Reporting helpers
# --------------------------------------------------------------------------

def heading(number: int, title: str, purpose: str, assumption: str) -> None:
    print(f"\n{'=' * 78}\nSTEP 3.{number}  {title}\n{'=' * 78}")
    print(f"Purpose:    {purpose}")
    print(f"Assumption: {assumption}\n\nResult:")


def most_common(counts: Counter, number: int) -> list[tuple]:
    """Put the most common first. If there is a tie, use alphabetical order."""
    return sorted(counts.items(), key=lambda item: (-item[1], item[0]))[:number]


# --------------------------------------------------------------------------
# The three parts of this step
# --------------------------------------------------------------------------

def step_count(people: People) -> bool:
    heading(
        1, "How many active employees does each rule match?",
        "Find what code can match by itself, and what needs the LLM.",
        "If the whole text matches exactly one person, it refers to them.",
    )
    matches = match_managers(people)
    names = {person["employee_id"]: full_name(person) for person in people.everyone}
    active_ids = {person["employee_id"] for person in people.active}
    by_case = {case: [m for m in matches if m["match_case"] == case] for case in CASES}
    with_text = len(matches) - len(by_case[BLANK])

    print("A. How many people does each rule add?")
    print("   Each rule only gets the employees that the rules before it did not match.")
    print("   'Inactive manager' counts the new matches whose manager is not active.")
    rows, left = [], with_text
    for case in RULES:
        new = by_case[case]
        left -= len(new)
        rows.append((
            case, f"+{len(new)}", len({m["manager_employee_id"] for m in new}),
            sum(m["manager_employee_id"] not in active_ids for m in new), left,
        ))
    table(("Rule", "New matches", "Different managers", "Inactive manager", "Left"), rows)

    print("\nB. Who does each rule match?")
    print(f"   This shows all typo results, and the {RESULTS_TO_SHOW} most common results for")
    print("   each other rule.")
    for case in RULES:
        results = Counter(
            (m["manager_name_raw"], m["manager_employee_id"]) for m in by_case[case]
        )
        print(f"\n  {case}")
        table(("Text", "Manager", "ID", "Employees"), [
            (text, names[manager_id], manager_id, count)
            for (text, manager_id), count in
            most_common(results, len(results) if case == TYPO else RESULTS_TO_SHOW)
        ])

    print("\nC. How many are in each case?")
    table(("Case", "Employees"), [
        *((case, percent(len(by_case[case]), len(matches))) for case in CASES),
        ("Total", len(matches)),
    ])

    print("\nD. Why do employees need the LLM?")
    reasons = Counter(match["reason"] for match in by_case[NEEDS_LLM])
    table(("Reason", "Employees"), [
        (reason, reasons[reason]) for reason in (NO_MATCH, SEVERAL_PEOPLE, SAME_PERSON)
    ])

    print(f"\nE. What are the {TEXTS_TO_SHOW} most common texts that need the LLM?")
    texts = Counter(match["manager_name_raw"] for match in by_case[NEEDS_LLM])
    table(("Text", "Employees"), [
        (shorten(text, 70, placeholder="..."), count)
        for text, count in most_common(texts, TEXTS_TO_SHOW)
    ])

    print("\nF. Could the typo rule match the wrong person?")
    print("   If two names in the list are one mistake apart, a typo could mean either one.")
    print("   The rule does not use departments, so they are a separate check. Blank")
    print("   departments are not compared.")
    all_names = sorted({normalize(full_name(person)) for person in people.everyone})
    close = [pair for pair in combinations(all_names, 2) if has_one_mistake(*pair)]
    departments = {p["employee_id"]: p["department"] for p in people.everyone}
    compared = [
        (departments[m["employee_id"]], departments[m["manager_employee_id"]])
        for m in by_case[TYPO]
        if departments[m["employee_id"]] and departments[m["manager_employee_id"]]
    ]
    table(("Check", "Result"), [
        ("Pairs of different names in the list",
         f"{len(all_names) * (len(all_names) - 1) // 2:,}"),
        ("Pairs that are one mistake apart", len(close)),
        ("Typo matches where both departments are known", len(compared)),
        ("Typo matches with the same department", sum(a == b for a, b in compared)),
    ])

    finding(
        f"Code finds one person for {with_text - left} of the {with_text} employees with "
        f"manager text ({left} need the LLM), and {len(by_case[BLANK])} have no text. A match "
        "shows who the text refers to. It does not show that they are the current manager."
    )
    return True


def step_match(people: People) -> bool:
    heading(
        2, "Write the case and manager ID for each active employee",
        "Save the result for every active employee, with the original text.",
        "The same as 3.1.",
    )
    matches = match_managers(people)
    matches_path = DEFAULT_OUTPUT_DIR / MATCHES_FILE
    write_csv(matches_path, COLUMNS, matches)

    print(f"\nWrote {matches_path}")
    waiting = sum(match["match_case"] == NEEDS_LLM for match in matches)
    finding(
        f"The file has {len(matches)} rows, one for each active employee. {waiting} have no "
        "manager ID yet because they need the LLM. This does not mean that they have no "
        "manager."
    )
    return True


def step_validate(people: People) -> bool:
    heading(
        3, "Check the file that was written",
        "Check that the file is complete, unchanged, and follows the rules.",
        "The rules are right. This uses the same rules again, so it checks only the file.",
    )
    matches_path = DEFAULT_OUTPUT_DIR / MATCHES_FILE
    if not matches_path.exists():
        print(f"  Missing: {matches_path}. Run `match` first.")
        return False

    rows = read_csv(matches_path)
    everyone_ids = {person["employee_id"] for person in people.everyone}

    checks = {
        "Every active employee is in the file once, with their original manager text":
            [(r.get("employee_id"), r.get("manager_name_raw")) for r in rows]
            == [(r["employee_id"], r["manager_name_raw"]) for r in people.active],
        "Every match has a manager ID, and blank and needs_llm rows do not":
            all((r.get("match_case") in RULES) == bool(r.get("manager_employee_id"))
                for r in rows),
        "Every manager ID is a person from Step 1, and not the employee":
            all(r.get("manager_employee_id") in everyone_ids - {r.get("employee_id")}
                for r in rows if r.get("manager_employee_id")),
        "The file matches a fresh run": rows == match_managers(people),
    }
    table(("Check", "Result"), [(n, "PASS" if ok else "FAIL") for n, ok in checks.items()])

    passed = all(checks.values())
    finding(
        "All checks passed."
        if passed else "At least one check failed. Do not use this file. Run `match` again."
    )
    return passed


STEPS = {
    "count": step_count,
    "match": step_match,
    "validate": step_validate,
}


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Step 3: find who each active employee's manager text refers to.",
        epilog="Run 'all' for the whole step, or run one part at a time.",
    )
    parser.add_argument("step", choices=[*STEPS, "all"], help="which part to run")
    args = parser.parse_args(argv)

    try:
        people = load_input()
        for name in STEPS if args.step == "all" else [args.step]:
            if not STEPS[name](people):
                return 1
    except (DataError, OSError) as error:
        print(f"ERROR: {error}", file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    sys.exit(main())
