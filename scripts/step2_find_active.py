#!/usr/bin/env python3
"""Step 2: Find who is currently active.

PURPOSE
    Find who is active on May 21, 2026, when the case starts. This step does not decide
    who anyone reports to.

INPUT
    output/deduplicated_employees.csv   The people from Step 1.
    data/employees.csv                  Every row for each person. Used to check the
                                        Step 1 file and read all of their manager text.

OUTPUT
    output/active_employees.csv         The active people. Each row is the same as in the
                                        Step 1 file. Later steps must use this file to
                                        check who is active, not the date.

FLOW
    # 1. Load and check the people.
    people = LOAD deduplicated_employees.csv
    IF the file is missing or out of date, an activity date is after May 21, 2026, or no
            one passes the date rule:
        STOP

    # 2. Date rule.
    cutoff = 180 days before May 21, 2026
    FOR each person:
        IF last_active_date is on or after the cutoff:
            they are active
        ELSE:
            they are inactive for now   # This does not prove that they left

    # 3. Restore rule. Their activity date may not have been updated.
    FOR each inactive person:
        reports = people who pass the date rule and have this person's exact full name
                  in the manager text on any of their rows
        IF anyone in reports has a start_date after this person's last_active_date:
            add this person back        # This is likely, but not proven

    # 4. More rounds, from the people added back. Repeat until no one new is added.
    REPEAT:
        FOR each inactive person who was not added back:
            IF someone added back has this person's exact full name in their manager
                    text, and this person was active later than them:
                add this person back    # If we trust the older date, trust the newer one
    UNTIL no one new is added           # Dates must get later each round, so it stops

    # 5. Write and check the file.
    WRITE everyone who passes the date rule or was added back to active_employees.csv
    CHECK the columns, rows, and people
    PRINT PASS or FAIL for each check

    # Inactive people stay in the Step 1 file. Later steps can then tell the difference
    # between an inactive manager and a manager who has no record.

RUN (from the project folder, after Step 1)
    python3 scripts/step2_find_active.py all

    all runs these parts in order. You can also run one part at a time:
        profile      Show the activity dates.                           Writes nothing.
        check        Show results that need to be confirmed.            Writes nothing.
        filter       Do part 2. The file is not complete yet.           Writes the file.
        restore      Do parts 2 and 3, and complete the file.           Writes the file.
        validate     Check the file.                                    Writes nothing.
"""

from __future__ import annotations

import argparse
import re
import sys
from collections import Counter
from dataclasses import dataclass
from datetime import date, timedelta

from step1_deduplicate import (
    DEFAULT_INPUT, DEFAULT_OUTPUT_DIR, PEOPLE_FILE, DataError, Record, finding, full_name,
    group_rows, load_records, merge_rows, normalize, percent, read_csv, table,
    write_csv,
)

ACTIVE_FILE = "active_employees.csv"

# --------------------------------------------------------------------------
# Rules. Each value below is a judgment call that can change the result.
# --------------------------------------------------------------------------

# The case starts on this date, so "currently" means on this date, not today.
# Activity after this date must be a mistake, so it stops the run.
CASE_DATE = "2026-05-21"

# A person passes the date rule if they have activity in this many days before CASE_DATE.
# `profile` shows whether the result depends on the exact cutoff.
ACTIVE_DAYS = 180
CUTOFF_DATE = (date.fromisoformat(CASE_DATE) - timedelta(days=ACTIVE_DAYS)).isoformat()


@dataclass(frozen=True)
class Person:
    row: Record         # The unchanged row from the Step 1 file.
    rows: list[Record]  # Every row for this person in the export.

    @property
    def latest_activity(self) -> str:
        return self.row["last_active_date"]  # Step 1 uses the latest date on any row.


# --------------------------------------------------------------------------
# Load the people, then find who is active
# --------------------------------------------------------------------------

def load_people() -> list[Person]:
    """Use the people in the Step 1 file, after checking them against the export."""
    people_path = DEFAULT_OUTPUT_DIR / PEOPLE_FILE
    if not people_path.exists():
        raise DataError(f"Missing: {people_path}. Run Step 1 first")
    step1_rows = read_csv(people_path)

    records = load_records(DEFAULT_INPUT)
    by_id = {record["employee_id"]: record for record in records}
    groups = group_rows(records)
    group_number = {row["employee_id"]: n for n, group in enumerate(groups) for row in group}

    # Each group must have one row in the Step 1 file, with the right values. Which row
    # was chosen is checked by Step 1's `validate`.
    numbers = [group_number.get(row.get("employee_id")) for row in step1_rows]
    if Counter(numbers) != Counter(range(len(groups))) or any(
        row != merge_rows(by_id[row["employee_id"]], groups[n])
        for row, n in zip(step1_rows, numbers)
    ):
        raise DataError(f"{people_path} is out of date or was changed. Run Step 1 again")
    people = [Person(row, groups[n]) for row, n in zip(step1_rows, numbers)]

    future = [r["employee_id"] for r in records if r["last_active_date"] > CASE_DATE]
    if future:
        raise DataError(
            f"last_active_date is after the case date ({CASE_DATE}): {', '.join(future[:10])}"
        )
    if not find_active(people):  # For example, the year in CASE_DATE could be wrong.
        raise DataError(
            f"No one was active in the {ACTIVE_DAYS} days before {CASE_DATE}. Check CASE_DATE "
            "and the export"
        )
    return people


def days_between(earlier: str, later: str) -> int:
    return (date.fromisoformat(later) - date.fromisoformat(earlier)).days


def find_active(people: list[Person]) -> list[Person]:
    """Date rule: find who was active on or after the cutoff date."""
    return [person for person in people if person.latest_activity >= CUTOFF_DATE]


def find_inactive(people: list[Person]) -> list[Person]:
    """Find who does not pass the date rule, including anyone who is restored later."""
    active_ids = {person.row["employee_id"] for person in find_active(people)}
    return [person for person in people if person.row["employee_id"] not in active_ids]


def as_words(text: str) -> str:
    """Split text at all punctuation, with a space on each side so only whole words match.

    normalize() already replaces other punctuation with spaces, but it deletes apostrophes,
    which joins "Diaz's" into one word. Here, apostrophes become spaces first.
    """
    text = re.sub(r"['’]", " ", text)
    return f" {normalize(text)} "


def names_person(manager_text: str, person: Person) -> bool:
    """Check for the exact full name. This misses typos, first names, and titles."""
    return as_words(full_name(person.row)) in as_words(manager_text)


def find_named_by(manager: Person, people: list[Person]) -> list[Person]:
    """Find the people who name this manager on any of their rows."""
    return [
        person for person in people
        if any(names_person(row["manager_name_raw"], manager) for row in person.rows)
    ]


@dataclass(frozen=True)
class NamedManager:
    manager: Person        # Does not pass the date rule.
    reports: list[Person]  # People who pass the date rule and name this manager.

    @property
    def started_later(self) -> list[Person]:
        """The reports who started after the manager's latest activity."""
        return [
            p for p in self.reports if p.row["start_date"] > self.manager.latest_activity
        ]


def find_named_managers(people: list[Person]) -> list[NamedManager]:
    """Find inactive people who are still named as a manager, most often named first."""
    active = find_active(people)
    named = []
    for manager in find_inactive(people):
        reports = find_named_by(manager, active)
        if reports:
            named.append(NamedManager(manager, reports))
    return sorted(named, key=lambda n: (-len(n.reports), n.manager.row["employee_id"]))


def find_restored(people: list[Person]) -> list[NamedManager]:
    """Restore rule: find inactive managers named by someone who started later."""
    return [named for named in find_named_managers(people) if named.started_later]


def find_later_rounds(people: list[Person]) -> list[tuple[Person, list[Person], int]]:
    """Add back an inactive manager named by someone added back, if they were active later.

    If we treat someone last seen earlier as active, someone they name who was seen later
    is at least as likely to be active. Repeat until no one new is added. Each person
    added must be active later than whoever names them, so this always stops.
    Returns each person added, who named them, and the round (2 is the first extra round).
    """
    restored = [named.manager for named in find_restored(people)]
    restored_ids = {person.row["employee_id"] for person in restored}
    found, round_number = [], 2
    while True:
        new = []
        for manager in find_inactive(people):
            if manager.row["employee_id"] in restored_ids:
                continue
            named_by = [
                person for person in find_named_by(manager, restored)
                if manager.latest_activity > person.latest_activity
            ]
            if named_by:
                new.append((manager, named_by, round_number))
        if not new:
            return found
        found += new
        restored += [manager for manager, _, _ in new]
        restored_ids |= {manager.row["employee_id"] for manager, _, _ in new}
        round_number += 1


def find_final(people: list[Person]) -> list[Person]:
    """Use all three rules. Keep the people in the same order as the Step 1 file."""
    restored_ids = {named.manager.row["employee_id"] for named in find_restored(people)}
    restored_ids |= {manager.row["employee_id"] for manager, _, _ in find_later_rounds(people)}
    active_ids = {person.row["employee_id"] for person in find_active(people)}
    return [p for p in people if p.row["employee_id"] in active_ids | restored_ids]


# --------------------------------------------------------------------------
# Reporting helpers
# --------------------------------------------------------------------------

def heading(number: int, title: str, purpose: str, assumption: str) -> None:
    print(f"\n{'=' * 78}\nSTEP 2.{number}  {title}\n{'=' * 78}")
    print(f"Purpose:    {purpose}")
    print(f"Assumption: {assumption}\n\nResult:")


def quarter(day: str) -> int:
    """Number the quarters in order, so a quarter with no one can still be shown."""
    return int(day[:4]) * 4 + (int(day[5:7]) - 1) // 3


# --------------------------------------------------------------------------
# The five parts of this step
# --------------------------------------------------------------------------

def step_profile(people: list[Person]) -> bool:
    heading(
        1, "What do the activity dates show?",
        "Look for a clear difference between recent and old activity.",
        "Someone with recent activity is probably still at Pinecrest.",
    )
    print("A. When was each person last active?")
    counts = Counter(quarter(person.latest_activity) for person in people)
    table(("Quarter", "People"), [
        (f"{q // 4} Q{q % 4 + 1}", counts[q]) for q in range(min(counts), max(counts) + 1)
    ])

    print("\nB. Where is the longest gap between two dates?")
    dates = sorted({person.latest_activity for person in people})
    if len(dates) == 1:
        finding(f"Everyone was last active on {dates[0]}, so there is no gap.")
        return True
    gap, before, after = max(
        (days_between(first, second), first, second) for first, second in zip(dates, dates[1:])
    )
    table(("Check", "Result"), [
        ("Date the case starts", CASE_DATE),
        (f"Cutoff ({ACTIVE_DAYS} days before the case starts)", CUTOFF_DATE),
        ("Latest activity date in the export", dates[-1]),
        ("Last date before the gap", before),
        ("First date after the gap", after),
        ("Length of the gap", f"{gap} days"),
        ("People last active before the gap", sum(p.latest_activity <= before for p in people)),
        ("People last active after the gap", sum(p.latest_activity >= after for p in people)),
    ])
    if before < CUTOFF_DATE <= after:
        finding(
            f"The cutoff ({CUTOFF_DATE}) is inside the gap. Any cutoff after {before} and up "
            f"to {after} gives the same {len(find_active(people))} people for the date rule. "
            "This does not show why the others have no recent activity."
        )
    else:
        finding(
            f"The cutoff ({CUTOFF_DATE}) is not inside the longest gap, so moving it could "
            "change who is active. Check it before using the result."
        )
    return True


def step_check(people: list[Person]) -> bool:
    heading(
        2, "Which results need confirmation?",
        "Find results that could be wrong. This uses only the date rule and changes nothing.",
        "Dates can be wrong, and a person with no recent activity could be on leave.",
    )
    active, inactive = find_active(people), find_inactive(people)

    def status(day: str) -> str:
        return "active" if day >= CUTOFF_DATE else "inactive"

    print("A. start_date is after the latest activity, so at least one date is wrong")
    conflicts = [p for p in people if p.row["start_date"] > p.latest_activity]
    print("   'Named by' counts the active people who use the exact full name as a manager.")
    print("   If several people have the same name, the count could be for any of them.")
    table(("Person", "ID", "Title", "start_date", "Latest activity", "Result",
           "Using start_date", "Named by"), [
        (full_name(p.row), p.row["employee_id"], p.row["title"], p.row["start_date"],
         p.latest_activity, status(p.latest_activity), status(p.row["start_date"]),
         len(find_named_by(p, active))) for p in conflicts
    ])

    print("\nB. Is one source system very different from the others?")
    sources = Counter(person.row["source_system"] for person in people)
    inactive_by_source = Counter(person.row["source_system"] for person in inactive)
    table(("Source of the main row", "Inactive people"), [
        (source, percent(inactive_by_source[source], count))
        for source, count in sources.most_common()
    ])

    print("\nC. Which inactive people do active people still name as a manager?")
    print("   This counts exact full names only, so the real numbers could be higher.")
    print("   'Latest start' is the latest start_date of the active people who name them.")
    print("   `restore` adds everyone whose 'Started after that' is more than 0.")
    table(("Inactive person", "Title", "Latest activity", "Named by", "Started after that",
           "Latest start"), [
        (full_name(n.manager.row), n.manager.row["title"], n.manager.latest_activity,
         len(n.reports), len(n.started_later), max(p.row["start_date"] for p in n.reports))
        for n in find_named_managers(people)
    ])
    return True


def step_filter(people: list[Person]) -> bool:
    heading(
        3, "Write who passes the date rule",
        "Keep the unchanged Step 1 row for each person with recent activity.",
        f"Activity in the {ACTIVE_DAYS} days before {CASE_DATE} means active.",
    )
    active = find_active(people)
    active_path = DEFAULT_OUTPUT_DIR / ACTIVE_FILE
    write_csv(active_path, tuple(people[0].row), [person.row for person in active])

    print(f"\nWrote {active_path}")
    finding(
        f"{len(active)} of {len(people)} people pass the date rule. They were last active on "
        f"or after {CUTOFF_DATE}. This file is not final until `restore` has run."
    )
    return True


def step_restore(people: list[Person]) -> bool:
    heading(
        4, "Add managers whose activity date looks outdated",
        "Add back inactive managers who are named by someone who started later.",
        "Their last_active_date was not updated. This is likely, but not proven.",
    )
    restored, final = find_restored(people), find_final(people)
    print("A. Who is added back?")
    table(("Person", "ID", "Title", "Latest activity", "Named by", "Started after that"), [
        (full_name(n.manager.row), n.manager.row["employee_id"], n.manager.row["title"],
         n.manager.latest_activity, len(n.reports), len(n.started_later)) for n in restored
    ])

    print("\nB. Who started after that manager's latest activity?")
    table(("Manager", "Person", "ID", "Title", "start_date", "Latest activity"), [
        (full_name(n.manager.row), full_name(p.row), p.row["employee_id"], p.row["title"],
         p.row["start_date"], p.latest_activity)
        for n in restored for p in sorted(n.started_later, key=lambda p: p.row["start_date"])
    ])

    second = find_later_rounds(people)
    print("\nC. Who is named by someone added back, and was active later than them?")
    print("   Each round uses everyone added back so far. It stops when no one new is added.")
    table(("Round", "Person", "ID", "Title", "Latest activity", "Named by", "Their activity"), [
        (n, full_name(m.row), m.row["employee_id"], m.row["title"], m.latest_activity,
         full_name(p.row), p.latest_activity) for m, named_by, n in second for p in named_by
    ])

    # Write the whole file, so running this part again never adds anyone twice.
    active_path = DEFAULT_OUTPUT_DIR / ACTIVE_FILE
    write_csv(active_path, tuple(people[0].row), [person.row for person in final])

    print(f"\nWrote {active_path}")
    finding(
        f"{len(final)} of {len(people)} people are active: "
        f"{len(final) - len(restored) - len(second)} from the date rule and "
        f"{len(restored) + len(second)} added back. The other {len(people) - len(final)} "
        f"people are still in {PEOPLE_FILE}, so later steps can find inactive managers. Ask "
        "Pinecrest to confirm the people added back."
    )
    return True


def step_validate(people: list[Person]) -> bool:
    heading(
        5, "Check the file that was written",
        "Check that the file is complete, unchanged, and follows both rules.",
        "The rules are right. This uses the same rules again, so it checks only the file.",
    )
    active_path = DEFAULT_OUTPUT_DIR / ACTIVE_FILE
    if not active_path.exists():
        print(f"  Missing: {active_path}. Run `filter` and `restore` first.")
        return False

    rows = read_csv(active_path)
    by_id = {person.row["employee_id"]: person.row for person in people}
    expected = [person.row for person in find_final(people)]
    expected_ids = {row["employee_id"] for row in expected}
    ids = [row.get("employee_id") for row in rows]

    checks = {
        "The file has the same columns as the Step 1 file, in the same order":
            bool(rows) and list(rows[0]) == list(people[0].row),
        "Every row is an unchanged row from the Step 1 file":
            all(row == by_id.get(row.get("employee_id")) for row in rows),
        "Every active person, including anyone added back, is in the file exactly once":
            all(ids.count(employee_id) == 1 for employee_id in expected_ids),
        "No one else is in the file": set(ids) <= expected_ids,
    }
    table(("Check", "Result"), [(n, "PASS" if ok else "FAIL") for n, ok in checks.items()])

    passed = all(checks.values())
    finding(
        "All checks passed."
        if passed else "At least one check failed. Do not use this file. If `filter` was the "
        "last part you ran, run `restore` and check again."
    )
    return passed


STEPS = {
    "profile": step_profile,
    "check": step_check,
    "filter": step_filter,
    "restore": step_restore,
    "validate": step_validate,
}


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Step 2: find the people who are currently active.",
        epilog="Run 'all' for the whole step, or run one part at a time.",
    )
    parser.add_argument("step", choices=[*STEPS, "all"], help="which part to run")
    args = parser.parse_args(argv)

    try:
        people = load_people()
        for name in STEPS if args.step == "all" else [args.step]:
            if not STEPS[name](people):
                return 1
    except (DataError, OSError) as error:
        print(f"ERROR: {error}", file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    sys.exit(main())
