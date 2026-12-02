#!/usr/bin/env python3
"""Step 1: Combine the rows that describe the same person.

PURPOSE
    Turn the raw export into one row per person. This step does not decide who is active
    or who anyone reports to.

INPUT
    data/employees.csv                  The raw export. A person can have several rows.
    config/source_systems.csv           The type of each source system. A person edits
                                        this file. Only merge and validate use it.

OUTPUT
    output/deduplicated_employees.csv   One row per person, including inactive people.
                                        It has the same columns as the raw export.

FLOW
    # 1. Load and check the export. Never change it.
    records = LOAD employees.csv
    IF a column is missing, a row has the wrong length, a required value is blank, or a
            date is not valid:
        STOP
    IF an employee_id is on more than one row:
        STOP                            # profile still runs, to show these rows

    # 2. Group the rows into people.
    # Rows are ONE person only if all are true:
    #   - last name, start_date, title, and office_location all have a value, and the
    #     values are the same                   # Ignore case, accents, punctuation, spacing
    #   - the first names are the same, or one is a short form of the other, such as
    #     Jen and Jennifer                      # At least 3 letters, at the start
    #   - there are not two different generational suffixes, such as Jr. and Sr.
    # Otherwise, each row is a different person. A blank says nothing, so it never matches.
    FOR each set of rows with the same last name, start_date, title, office_location,
            and first name or short form:
        IF they follow the rule above:
            all the rows are one person
        ELSE:
            each row is a different person
    # Email, manager text, and last_active_date are never used to group rows.

    # 3. Keep one row for each person.
    IF a source system has no type, or source_systems.csv has another problem:
        STOP
    FOR each person:
        row = their main row            # primary_hris, then acquired_hris, then
                                        # supplementary. If tied, the lowest employee_id.
        row.start_date       = the earliest start_date on any of their rows
        row.last_active_date = the latest last_active_date on any of their rows
    WRITE deduplicated_employees.csv

    # 4. Check the file.
    CHECK the rows, columns, values, and dates, and compare the file with a fresh run
    PRINT PASS or FAIL for each check

RUN (from the project folder)
    python3 scripts/step1_deduplicate.py all

    all runs these parts in order. You can also run one part at a time:
        profile      Show what is in the export.                        Writes nothing.
        test-keys    Test which fields separate people with one name.   Writes nothing.
        group        Do part 2, and show how the result could change.   Writes nothing.
        merge        Do parts 2 and 3.                                  Writes the file.
        validate     Do part 4.                                         Writes nothing.
"""

from __future__ import annotations

import argparse
import csv
import os
import re
import sys
import tempfile
import unicodedata
from collections import Counter, defaultdict
from datetime import date
from functools import lru_cache
from itertools import combinations
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[1]
DEFAULT_INPUT = PROJECT_ROOT / "data" / "employees.csv"
DEFAULT_SOURCES = PROJECT_ROOT / "config" / "source_systems.csv"
DEFAULT_OUTPUT_DIR = PROJECT_ROOT / "output"
PEOPLE_FILE = "deduplicated_employees.csv"

# --------------------------------------------------------------------------
# Rules. Each value below is a judgment call that can change the result.
# --------------------------------------------------------------------------

# Rows are the same person only if the name and all of these fields match. See
# `test-keys` for the supporting checks and `group` for the effect of using fewer.
MATCH_FIELDS = ("start_date", "title", "office_location")

# "Jen" can be short for "Jennifer", so rows with a short first name can be combined, if
# every other field matches. One or two letters are too ambiguous.
MIN_SHORT_NAME_LENGTH = 3

PRIMARY_TYPE = "primary_hris"
SOURCE_TYPES = (PRIMARY_TYPE, "acquired_hris", "supplementary")
SOURCE_COLUMNS = ("source_system", "source_type", "reason")

# These suffixes can separate relatives. Credentials such as MD or PhD cannot.
GENERATIONAL_SUFFIXES = {"jr", "sr", "ii", "iii", "iv"}

# These columns must exist in the file. Values in some of them can still be blank.
REQUIRED_COLUMNS = (
    "employee_id", "name_prefix", "first_name", "last_name", "name_suffix",
    "email", "title", "department", "manager_name_raw", "office_location",
    "start_date", "last_active_date", "source_system",
)

# CASE.md mentions blanks for these four columns only. It does not say the others
# must be filled. That is our assumption, so a blank there stops the run for review.
MAY_BE_BLANK = {"name_prefix", "name_suffix", "department", "manager_name_raw"}

Record = dict  # One row of employees.csv, exactly as exported.


class DataError(ValueError):
    """The data breaks an expectation that this step relies on."""


# --------------------------------------------------------------------------
# Load the data
# --------------------------------------------------------------------------

def is_iso_date(value: str) -> bool:
    if not re.fullmatch(r"\d{4}-\d{2}-\d{2}", value):
        return False
    try:
        date.fromisoformat(value)
    except ValueError:
        return False
    return True


def read_table(
    path: Path, required: tuple[str, ...]
) -> tuple[list[tuple[int, Record]], list[str]]:
    """Return each row with its line number, plus any rows of the wrong length."""
    rows, problems = [], []
    with open(path, newline="", encoding="utf-8-sig") as handle:
        reader = csv.reader(handle)
        header = next(reader, [])
        missing = [column for column in required if column not in header]
        if missing:
            raise DataError(f"Cannot use {path}: missing columns: {', '.join(missing)}")

        for row in reader:
            if not row:  # An empty line, such as one at the end of the file.
                continue

            # Check the length before naming the values. If a value is missing or
            # extra, the values after it could be given the wrong column names.
            if len(row) != len(header):
                problems.append(
                    f"Line {reader.line_num}: expected {len(header)} columns, found {len(row)}"
                )
                continue
            rows.append((reader.line_num, dict(zip(header, row))))
    return rows, problems


def stop_if_problems(path: Path, problems: list[str]) -> None:
    if problems:
        shown = "\n  - ".join(problems[:10])
        more = f"\n  ... and {len(problems) - 10} more" if len(problems) > 10 else ""
        raise DataError(f"Cannot use {path}:\n  - {shown}{more}")


def load_records(path: Path) -> list[Record]:
    """Read the export without changing any value. Stop if it is not usable.

    New source names and repeated IDs are allowed here so that `profile` can show
    them. `require_unique_ids` stops every other part if an ID is repeated.
    """
    rows, problems = read_table(path, REQUIRED_COLUMNS)
    for line, record in rows:
        label = f"Line {line} ({record['employee_id'] or 'no ID'})"
        blank = [
            column for column in REQUIRED_COLUMNS
            if column not in MAY_BE_BLANK and not record[column].strip()
        ]
        problems += [f"{label}: blank {column}" for column in blank]
        for column in ("start_date", "last_active_date"):
            if column not in blank and not is_iso_date(record[column]):
                problems.append(f"{label}: {column} is not a valid YYYY-MM-DD date")

    records = [record for _, record in rows]
    if not records and not problems:
        problems.append("The file has no rows")
    stop_if_problems(path, problems)
    return sorted(records, key=lambda record: record["employee_id"])


def find_repeated_ids(records: list[Record]) -> dict[str, int]:
    """Return each employee_id that is on more than one record, with the count.

    This is not the same as one person having several IDs. Deduplication handles that.
    """
    counts = Counter(record["employee_id"] for record in records)
    return {employee_id: count for employee_id, count in counts.items() if count > 1}


def require_unique_ids(records: list[Record]) -> None:
    """Stop if an ID is on more than one record.

    The rest of this script uses the ID to look up a record, so a repeated ID would
    hide one of them.
    """
    repeated = find_repeated_ids(records)
    if repeated:
        shown = ", ".join(f"{i} ({n} records)" for i, n in list(repeated.items())[:10])
        more = f", and {len(repeated) - 10} more" if len(repeated) > 10 else ""
        raise DataError(
            f"Repeated employee_id values: {shown}{more}. Run `profile` to see the rows, "
            "then check them with the data owner"
        )


def load_source_types(path: Path, records: list[Record]) -> dict[str, str]:
    """Read the type chosen for each source. Stop if a source in the data has none.

    We do not guess the type from the name. A wrong guess would quietly change which
    IDs are used.
    """
    rows, problems = read_table(path, SOURCE_COLUMNS)
    types = {}
    for line, row in rows:
        name, source_type, reason = (row[column].strip() for column in SOURCE_COLUMNS)
        if not name or not reason:
            problems.append(f"Line {line}: source_system and reason must be filled")
        if source_type not in SOURCE_TYPES:
            problems.append(
                f"Line {line}: source_type must be one of {', '.join(SOURCE_TYPES)}; "
                f"found {source_type!r}"
            )
        if name in types:
            problems.append(f"Line {line}: {name} is listed more than once")
        types[name] = source_type

    primary_count = list(types.values()).count(PRIMARY_TYPE)
    if primary_count != 1:
        problems.append(f"Exactly one source must be {PRIMARY_TYPE}; found {primary_count}")
    for name, count in sorted(Counter(r["source_system"] for r in records).items()):
        if name not in types:
            problems.append(
                f"{name} ({count} records) is not listed. Review it, then add its type and reason"
            )
    stop_if_problems(path, problems)
    return types


# --------------------------------------------------------------------------
# Compare records
# --------------------------------------------------------------------------

@lru_cache(maxsize=None)
def normalize(value: str) -> str:
    """Ignore case, accents, punctuation, and spacing. For comparison only."""
    text = unicodedata.normalize("NFKD", value)
    text = "".join(char for char in text if not unicodedata.combining(char))
    text = re.sub(r"['’]", "", text.casefold())
    return " ".join(re.sub(r"[^\w]+", " ", text).split())


def name_key(record: Record) -> tuple[str, str]:
    return normalize(record["first_name"]), normalize(record["last_name"])


def email_key(record: Record) -> str:
    return record["email"].strip().lower()


def evidence_key(record: Record) -> tuple[str, ...]:
    return tuple(normalize(record[field]) for field in MATCH_FIELDS)


def full_name(record: Record) -> str:
    return f"{record['first_name']} {record['last_name']}".strip()


def name_relation(a: Record, b: Record) -> str:
    """Return 'same', 'similar' (Jen/Jennifer, Torres/Torres-Wilson), or 'different'."""
    (first_a, last_a), (first_b, last_b) = name_key(a), name_key(b)
    if not all((first_a, last_a, first_b, last_b)):
        return "different"
    if (first_a, last_a) == (first_b, last_b):
        return "same"
    shorter, longer = sorted((first_a, first_b), key=len)
    first_matches = shorter == longer or (
        len(shorter) >= MIN_SHORT_NAME_LENGTH and longer.startswith(shorter)
    )
    parts_a, parts_b = set(last_a.split()), set(last_b.split())
    last_matches = parts_a <= parts_b or parts_b <= parts_a
    return "similar" if first_matches and last_matches else "different"


def agreeing_fields(a: Record, b: Record) -> tuple[str, ...]:
    """Two blanks are not evidence that two records describe the same person."""
    return tuple(
        field for field in MATCH_FIELDS
        if normalize(a[field]) and normalize(a[field]) == normalize(b[field])
    )


def group_by(records: list[Record], key) -> dict:
    groups = defaultdict(list)
    for record in records:
        value = key(record)
        if value:
            groups[value].append(record)
    return groups


def pairs_within(groups) -> list[tuple[Record, Record]]:
    return [pair for members in groups for pair in combinations(members, 2)]


# --------------------------------------------------------------------------
# Group rows into people with the rule
# --------------------------------------------------------------------------

def can_combine(rows: list[Record]) -> bool:
    """Rows with the same name and MATCH_FIELDS are one person only if both are true:

    - Every value has text. A blank says nothing, so two blanks are not a match. Loading
      already stops on blanks, so this only catches a value with only punctuation, like ".".
    - There are not two different generational suffixes, such as Jr. and Sr., which can
      mean relatives.

    Wrongly merging two people removes one of them, and later steps cannot see it. Wrongly
    keeping two rows shows the same name twice, which is easy to find. So if unsure, do
    not merge.
    """
    has_blank = not all((*name_key(rows[0]), *evidence_key(rows[0])))
    suffixes = {normalize(row["name_suffix"]) for row in rows} & GENERATIONAL_SUFFIXES
    return not has_blank and len(suffixes) < 2


def same_first_name(a: str, b: str) -> bool:
    """The same first name, or a short form of it, such as "jen" and "jennifer"."""
    shorter, longer = sorted((a, b), key=len)
    return shorter == longer or (
        len(shorter) >= MIN_SHORT_NAME_LENGTH and longer.startswith(shorter)
    )


def group_rows(records: list[Record]) -> list[list[Record]]:
    """Group rows that describe the same person.

    1. Put rows with the same last name and MATCH_FIELDS together.
    2. Split them by first name. A short form, such as Jen for Jennifer, stays together.

    Each group left after step 2 is one person, with one row or several.
    """
    require_unique_ids(records)
    ordered = sorted(records, key=lambda r: r["employee_id"])
    people = []
    for rows in group_by(ordered, lambda r: (name_key(r)[1], *evidence_key(r))).values():
        names: list[list[Record]] = []
        for row in rows:
            first = name_key(row)[0]
            match = next((group for group in names if all(
                same_first_name(first, name_key(other)[0]) for other in group
            )), None)
            if match:
                match.append(row)
            else:
                names.append([row])
        for group in names:
            if can_combine(group):
                people.append(group)
            else:
                people += [[row] for row in group]
    return people


def canonical_record(group: list[Record], source_types: dict[str, str]) -> Record:
    return min(group, key=lambda r: (
        SOURCE_TYPES.index(source_types[r["source_system"]]), r["employee_id"]
    ))


# --------------------------------------------------------------------------
# Keep one row per person
# --------------------------------------------------------------------------

def merge_rows(main: Record, rows: list[Record]) -> Record:
    """Keep the main row, but use the earliest start_date and latest last_active_date.

    CASE.md defines these as the first recorded date and the last recorded activity.
    The dates are YYYY-MM-DD, so comparing them as text also puts them in date order.
    """
    return {
        **main,
        "start_date": min(row["start_date"] for row in rows),
        "last_active_date": max(row["last_active_date"] for row in rows),
    }


def build_people(
    groups: list[list[Record]], source_types: dict[str, str]
) -> list[Record]:
    """Turn each group into one row, so the result has one row per person."""
    return sorted(
        (merge_rows(canonical_record(group, source_types), group) for group in groups),
        key=lambda r: r["employee_id"],
    )


# --------------------------------------------------------------------------
# Read and write output files
# --------------------------------------------------------------------------

def write_csv(path: Path, columns: tuple[str, ...], rows: list[dict[str, str]]) -> None:
    """Replace the file only after the new one is complete."""
    path.parent.mkdir(parents=True, exist_ok=True)
    descriptor, temporary = tempfile.mkstemp(dir=path.parent, suffix=".tmp")
    try:
        with os.fdopen(descriptor, "w", newline="", encoding="utf-8") as handle:
            writer = csv.DictWriter(handle, fieldnames=columns, lineterminator="\n")
            writer.writeheader()
            writer.writerows(rows)
        os.chmod(temporary, 0o644)
        os.replace(temporary, path)
    except BaseException:
        if os.path.exists(temporary):
            os.unlink(temporary)
        raise


def read_csv(path: Path) -> list[dict[str, str]]:
    with open(path, newline="", encoding="utf-8") as handle:
        return list(csv.DictReader(handle))


# --------------------------------------------------------------------------
# Reporting helpers
# --------------------------------------------------------------------------

def heading(number: int, title: str, purpose: str, assumption: str) -> None:
    print(f"\n{'=' * 78}\nSTEP 1.{number}  {title}\n{'=' * 78}")
    print(f"Purpose:    {purpose}")
    print(f"Assumption: {assumption}\n\nResult:")


def table(headers: tuple[str, ...], rows: list[tuple]) -> None:
    cells = [tuple(str(cell) for cell in row) for row in [headers, *rows]]
    widths = [max(len(row[i]) for row in cells) for i in range(len(headers))]
    for index, row in enumerate(cells):
        print("  " + "  ".join(cell.ljust(width) for cell, width in zip(row, widths)).rstrip())
        if index == 0:
            print("  " + "  ".join("-" * width for width in widths))


def finding(text: str) -> None:
    print(f"\n=> {text}")


def percent(part: int, whole: int) -> str:
    return f"{part}/{whole} ({part / whole:.1%})" if whole else "0/0"


def count_repeats(groups: dict) -> tuple[int, int, int]:
    """Count the values shared by more than one row, their rows, and the extra rows.

    Extra rows are what is left after counting one row for each shared value.
    """
    sizes = [len(members) for members in groups.values() if len(members) > 1]
    return len(sizes), sum(sizes), sum(sizes) - len(sizes)


def count_by_matching_fields(groups: dict) -> dict[str, list[int]]:
    """For names or emails on several rows, count them and their rows by matching fields.

    Use the best match between rows that differ. If A and B match on all fields but C
    matches neither on any, the name or email counts as "none".
    """
    counts = {"all": [0, 0], "some": [0, 0], "none": [0, 0], "total": [0, 0]}
    for rows in groups.values():
        if len(rows) == 1:
            continue
        different = [same[0] for same in group_by(rows, evidence_key).values()]
        if len(different) == 1:
            kind = "all"
        elif any(agreeing_fields(a, b) for a, b in combinations(different, 2)):
            kind = "some"
        else:
            kind = "none"
        for key in (kind, "total"):
            counts[key][0] += 1
            counts[key][1] += len(rows)
    return counts


def least_similar_names(rows: list[Record]) -> str:
    found = {name_relation(a, b) for a, b in combinations(rows, 2)}
    return next(r for r in ("different", "similar", "same") if r in found)


def describe(record: Record) -> str:
    return " | ".join(record[field] for field in (
        "employee_id", "email", "title", "office_location", "start_date"
    ))


def print_repeated_ids(path: Path, repeated: dict[str, int]) -> None:
    """Show where each repeated ID is and whether its rows are identical."""
    rows, _ = read_table(path, REQUIRED_COLUMNS)  # Read again to get the line numbers.
    print("\nRepeated employee_id values:")
    for employee_id in list(repeated)[:10]:
        matches = [(line, r) for line, r in rows if r["employee_id"] == employee_id]
        different = [
            column for column in matches[0][1] if len({r[column] for _, r in matches}) > 1
        ]
        print(f"  {employee_id}: " + (
            f"the rows differ in {', '.join(different)}. They may be different people or "
            "versions of one person's record. Do not delete a row before checking."
            if different else
            "the rows are identical. The same row may have been exported more than once."
        ))
        for line, record in matches:
            print(f"    Line {line}: {full_name(record)} | {describe(record)}")
    if len(repeated) > 10:
        print(f"  ... and {len(repeated) - 10} more")


def expected_email_name(record: Record) -> str:
    return ".".join(
        re.sub(r"[^a-z-]", "", record[field].strip().casefold())
        for field in ("first_name", "last_name")
    )


# --------------------------------------------------------------------------
# The five parts of this step
# --------------------------------------------------------------------------

def step_profile(records: list[Record]) -> bool:
    heading(
        1, "What is in the export?",
        "Check whether one record always means one person.",
        "It may not: COMPANY.md says migrated records can coexist with the originals.",
    )
    repeated_ids = find_repeated_ids(records)
    names = group_by(records, name_key)
    emails = group_by(records, email_key)
    shared_names, name_rows, extra_name_rows = count_repeats(names)
    shared_emails, email_rows, extra_email_rows = count_repeats(emails)
    table(("Check", "Count"), [
        ("Rows in the export", len(records)),
        ("Distinct employee_id values", len({r["employee_id"] for r in records})),
        ("employee_id values shared by more than one row", len(repeated_ids)),
        ("Distinct first and last names", len(names)),
        ("Names shared by more than one row", shared_names),
        ("  Rows with those names", name_rows),
        ("  Extra rows after counting one per name", extra_name_rows),
        ("Distinct email addresses", len(emails)),
        ("Email addresses shared by more than one row", shared_emails),
        ("  Rows with those email addresses", email_rows),
        ("  Extra rows after counting one per email address", extra_email_rows),
        ("Rows whose start_date is after last_active_date",
         sum(r["start_date"] > r["last_active_date"] for r in records)),
    ])
    print()
    domains = defaultdict(set)
    for r in records:
        domains[r["source_system"]].add(email_key(r).rpartition("@")[2])
    table(("Source system found in the data", "Records", "Email domains"), [
        (source, count, ", ".join(sorted(domains[source])))
        for source, count in Counter(r["source_system"] for r in records).most_common()
    ])
    print()
    table(("Column", "Can be blank", "Blank values"), [
        (column, "yes" if column in MAY_BE_BLANK else "no",
         sum(not r[column].strip() for r in records))
        for column in REQUIRED_COLUMNS
    ])
    if repeated_ids:
        print_repeated_ids(DEFAULT_INPUT, repeated_ids)
        finding(
            f"{len(repeated_ids)} employee_id value(s) are on more than one record, so an ID "
            "does not identify one record. Every other part stops until this is fixed."
        )
    elif shared_names:
        finding(
            f"Every employee_id is unique, but {shared_names} names are shared by "
            f"{name_rows} rows. The ID identifies a record. Rows with the same name may be "
            "duplicates or different people, so the number of extra rows "
            f"({extra_name_rows}) is not the number of duplicates."
        )
        
    return True


def step_test_keys(records: list[Record]) -> bool:
    heading(
        2, "Which fields separate people with the same name?",
        "Test each field before using it in the rule.",
        "The name must match, but it may not be enough. start_date means 'first recorded'.",
    )
    total = len(records)

    print("A. Does email add anything beyond the name and source system?")
    derived = sum(email_key(r).split("@")[0] == expected_email_name(r) for r in records)
    domains = defaultdict(set)
    for r in records:
        domains[r["source_system"]].add(email_key(r).rpartition("@")[2])
    table(("Check", "Result"), [
        ("Email name is exactly first.last", percent(derived, total)),
        *((f"Domains used by {s}", ", ".join(sorted(d))) for s, d in sorted(domains.items())),
    ])
    fully_derived = derived == total and all(len(d) == 1 for d in domains.values())
    finding(
        "Email can be worked out from the name and source system. It adds no independent evidence."
        if fully_derived else
        "Some emails cannot be worked out from the name. Reconsider whether email adds evidence."
    )

    print("\nB. Is the same name or email enough?")
    print(f"   For each one on several rows, compare {', '.join(MATCH_FIELDS)}.")
    names = count_by_matching_fields(group_by(records, name_key))
    emails = count_by_matching_fields(group_by(records, email_key))
    all_match = f"All {len(MATCH_FIELDS)} fields match"
    table(("Its rows", "Names", "Name rows", "Emails", "Email rows"), [
        (label, *names[kind], *emails[kind]) for label, kind in (
            (all_match, "all"),
            ("Differ, but match on some fields", "some"),
            ("Differ, and match on no fields", "none"),
            ("Total", "total"),
        )
    ])
    if names["some"][0]:
        finding(
            f"Names whose rows differ but match on some fields: {names['some'][0]}. The rule "
            "keeps rows that differ separate, and `group` lists them."
        )
    elif names["none"][0]:
        finding(
            "When rows with the same name differ, they match on no fields. They are probably "
            "different people, so the name is not enough. Adding the fields gives a clear "
            "split."
        )
    else:
        finding("Rows with the same name never differ, so this export cannot show if the "
                "name is enough.")

    print("\nC. Does start_date stay the same when a person has several rows?")
    print("   Rows are grouped by name, title, and office. start_date is not used.")
    same_job = [
        rows for rows in group_by(
            records, lambda r: (name_key(r), r["title"], r["office_location"])).values()
        if len(rows) > 1
    ]
    across_systems = [rows for rows in same_job if len({r["source_system"] for r in rows}) > 1]
    by_systems = defaultdict(list)
    for rows in across_systems:
        for systems in combinations(sorted({r["source_system"] for r in rows}), 2):
            by_systems[systems].append([r for r in rows if r["source_system"] in systems])

    def same_start(groups: list[list[Record]]) -> str:
        return percent(sum(len({r["start_date"] for r in g}) == 1 for g in groups), len(groups))

    table(("Groups with the same name, title, and office", "Same start_date"), [
        ("All", same_start(same_job)),
        ("With rows from different source systems", same_start(across_systems)),
        *((f"  {one} + {two}", same_start(groups))
          for (one, two), groups in sorted(by_systems.items())),
    ])
    finding(
        "Use start_date as supporting evidence, never alone. Check the count for each two "
        "systems: a small number is limited evidence, even if every group agrees."
    )

    print("\nD. Could unrelated people match on every field by chance?")
    print(f"   Rows are grouped by {', '.join(MATCH_FIELDS)}. The name is not used.")
    same_fields = [rows for rows in group_by(records, evidence_key).values() if len(rows) > 1]
    relations = Counter(least_similar_names(rows) for rows in same_fields)
    unrelated = relations["different"]
    table(("Groups with several rows", "Groups"), [
        ("Same name", relations["same"]),
        ("Similar names", relations["similar"]),
        ("Unrelated names", unrelated),
        ("Total", sum(relations.values())),
    ])
    for rows in same_fields:
        if least_similar_names(rows) != "same":
            people = ", ".join(f"{full_name(r)} ({r['employee_id']})" for r in rows)
            print(f"  Different names: {people} | "
                  f"{' | '.join(rows[0][field] for field in MATCH_FIELDS)}")
    finding(
        f"No group has unrelated names, so together these {len(MATCH_FIELDS)} fields are "
        "distinctive. The rule combines a short first name, such as Jen for Jennifer, only "
        "when every field matches."
        if not unrelated else
        f"Groups with unrelated names: {unrelated}. These fields may not be distinctive, so "
        "check the groups above."
    )
    return True


def step_group(records: list[Record]) -> bool:
    heading(
        3, "Which rows are the same person?",
        "Group rows with one simple rule, then test how much the result depends on it.",
        f"Same name (or a short first name) + same {', '.join(MATCH_FIELDS)} = "
        "same person.",
    )
    groups = group_rows(records)
    people_by_name = defaultdict(list)
    for group in groups:
        people_by_name[name_key(group[0])].append(group)

    print("A. From rows to people")
    print("   First use the name as the key. Then split each name by "
          f"{', '.join(MATCH_FIELDS)}.")
    totals = {
        "One row": [0, 0, 0],
        "Several rows, one person": [0, 0, 0],
        "Several rows, more than one person": [0, 0, 0],
    }
    several_people = []
    for same_name in people_by_name.values():
        rows = sum(len(group) for group in same_name)
        if rows == 1:
            # [
            #   [Ada Lovelace],
            # ]
            kind = "One row"
        elif len(same_name) == 1:
             # [
            #   [Ada Lovelace (1st row), Ada Lovelace (2nd row)],
            # ]
            kind = "Several rows, one person"
        else:
            # [
            #   [Ada Lovelace (1st row), Ada Lovelace (2nd row)],
            #   [Ada Lovelace (3rd row)], (not the same person)
            # ]
            kind = "Several rows, more than one person"
            several_people.append(same_name)
        for column, value in enumerate((1, rows, len(same_name))):
            totals[kind][column] += value
    table(("Each name has", "Names", "Rows", "People"), [
        (kind, *counts) for kind, counts in totals.items()
    ] + [("Total", *(sum(column) for column in zip(*totals.values())))])

    print("\nB. Same name, but more than one person")
    for same_name in several_people:
        print(f"  {full_name(same_name[0][0])}")
        for group in same_name:
            more = f" ({len(group)} rows)" if len(group) > 1 else ""
            print(f"      {describe(group[0])}{more}")
    if not several_people:
        print("  None")

    print("\nC. Would a different set of fields change the result?")
 
    person_of = {row["employee_id"]: n for n, group in enumerate(groups) for row in group}
    methods = [("Email", email_key)]
    for size in range(len(MATCH_FIELDS)):
        for fields in combinations(MATCH_FIELDS, size):
            methods.append((
                " + ".join(("Name", *fields)),
                lambda r, fields=fields: (name_key(r), *(normalize(r[f]) for f in fields)),
            ))
    rows = []
    for label, key in methods:
        # For each group this method makes, find which of our people are in it.
        found = [{person_of[r["employee_id"]] for r in group}
                 for group in group_by(records, key).values()]
        combined = {person for people in found if len(people) > 1 for person in people}
        times_found = Counter(person for people in found for person in people)
        split = sum(times > 1 for times in times_found.values())
        rows.append((label, len(found), len(combined), split))
    rows.append((" + ".join(("Name", *MATCH_FIELDS)) + "  <- chosen", len(groups), 0, 0))
    table(("Method", "Total people", "Our people it combines", "Our people it splits"), rows)

    print("\nD. Do fields that were not used for grouping also agree?")
    print("   Comparison group: different people with the same title and office.")
    merged = pairs_within(groups)
    comparison = [
        (a, b) for a, b in pairs_within(
            group_by(records, lambda r: (r["title"], r["office_location"])).values()
        ) if person_of[a["employee_id"]] != person_of[b["employee_id"]]
    ]

    def rate(pairs, field: str, use) -> str:
        usable = [(a, b) for a, b in pairs if use(a[field], b[field])]
        return percent(sum(a[field] == b[field] for a, b in usable), len(usable))

    table(("Exact agreement on unused field", "Merged pairs", "Comparison group"), [
        (label, rate(merged, field, use), rate(comparison, field, use))
        for label, field, use in (
            ("manager_name_raw, when both are filled", "manager_name_raw",
             lambda x, y: x and y),
            ("department, when either is blank", "department", lambda x, y: not (x and y)),
            ("name_suffix, when either is filled", "name_suffix", lambda x, y: x or y),
        )
    ])

    print("\nE. Do rows for the same person have the same manager text?")
    print("   This only shows differences. It does not change the groups or choose a manager.")
    counts = Counter()
    different = []
    for group in groups:
        if len(group) == 1:
            continue
        manager_texts = {row["manager_name_raw"].strip() for row in group}
        if len(manager_texts) > 1:
            counts["different"] += 1
            different.append(group)
        else:
            counts["same" if manager_texts != {""} else "blank"] += 1
    table(("For people with several rows, manager text is", "People"), [
        ("The same on every row", counts["same"]),
        ("Blank on every row", counts["blank"]),
        ("Different", counts["different"]),
        ("Total", sum(counts.values())),
    ])
    for group in different:
        print(f"\n  {full_name(group[0])}")
        for row in group:
            manager = row["manager_name_raw"].strip() or "(blank)"
            print(f"      {row['employee_id']} | {row['source_system']} | {manager}")

    finding(
        f"The rule turns {len(records)} rows into {len(groups)} people. In C, equal totals "
        "can hide different merges, so also compare the last two columns. D can support the "
        "rule, but cannot prove it. In E, different text can still mean the same manager. "
        "Step 3 uses only the main row, so it does not compare these rows."
    )
    return True


def step_merge(records: list[Record]) -> bool:
    heading(
        4, "Write one row per person",
        "Keep each person's main row, with their earliest start and latest activity dates.",
        f"{' > '.join(SOURCE_TYPES)}; then the lowest employee_id.",
    )
    source_types = load_source_types(DEFAULT_SOURCES, records)
    groups = group_rows(records)                 # One group is one person.
    people = build_people(groups, source_types)  # Turn each group into one row.
    people_path = DEFAULT_OUTPUT_DIR / PEOPLE_FILE
    write_csv(people_path, tuple(records[0]), people)  # Same columns as the export.

  
    print(f"\nWrote {people_path}")
    by_id = {record["employee_id"]: record for record in records}
    changed = sum(person != by_id[person["employee_id"]] for person in people)
    finding(
        f"The file has {len(people)} people and the same columns as the export. Only "
        f"start_date and last_active_date can come from another row. {changed} people have "
        "a date from another row. The manager comes from the main row and may not be "
        "correct. Step 3 uses only this row, so it can miss a different manager on another."
    )
    return True


def step_validate(records: list[Record]) -> bool:
    heading(
        5, "Check the file that was written",
        "Check that the file is complete, has the right values, and follows the rule.",
        "The rule is right. This uses the same rule as `merge`, so it checks only the file.",
    )
    source_types = load_source_types(DEFAULT_SOURCES, records)
    groups = group_rows(records)
    people_path = DEFAULT_OUTPUT_DIR / PEOPLE_FILE
    if not people_path.exists():
        print(f"  Missing: {people_path}. Run the `merge` step first.")
        return False

    people = read_csv(people_path)
    by_id = {record["employee_id"]: record for record in records}
    group_of = {row["employee_id"]: group for group in groups for row in group}
    kept = Counter(person.get("employee_id") for person in people)
    date_columns = ("start_date", "last_active_date")

    def without_dates(row: Record) -> Record:
        return {column: value for column, value in row.items() if column not in date_columns}

    def has_right_dates(person: Record) -> bool:
        rows = group_of.get(person.get("employee_id"))
        return bool(rows) and [person.get(column) for column in date_columns] == [
            min(row["start_date"] for row in rows),
            max(row["last_active_date"] for row in rows),
        ]

    checks = {
        "Every row in the export belongs to exactly one person":
            sorted(r["employee_id"] for group in groups for r in group) == sorted(by_id),
        "The file has the same columns as the export, in the same order":
            bool(people) and list(people[0]) == list(records[0]),
        "Everything except the two dates is unchanged from the export":
            all(without_dates(person)
                == without_dates(by_id.get(person.get("employee_id"), {})) for person in people),
        "The dates are the person's earliest start and latest activity":
            all(has_right_dates(person) for person in people),
        "Every person has exactly one row in the file":
            len(people) == len(groups)
            and all(sum(kept[r["employee_id"]] for r in group) == 1 for group in groups),
        "The file matches a fresh run": people == build_people(groups, source_types),
    }
    table(("Check", "Result"), [(n, "PASS" if ok else "FAIL") for n, ok in checks.items()])

    passed = all(checks.values())
    finding(
        "All checks passed."
        if passed else "At least one check failed. Do not use this file."
    )
    return passed


STEPS = {
    "profile": step_profile,
    "test-keys": step_test_keys,
    "group": step_group,
    "merge": step_merge,
    "validate": step_validate,
}


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Step 1: resolve employee records to unique people.",
        epilog="Run 'all' for the whole step, or run one part at a time.",
    )
    parser.add_argument("step", choices=[*STEPS, "all"], help="which part to run")
    args = parser.parse_args(argv)

    try:
        records = load_records(DEFAULT_INPUT)
        for name in STEPS if args.step == "all" else [args.step]:
            if name != "profile":
                require_unique_ids(records)
            if not STEPS[name](records):
                return 1
    except (DataError, OSError) as error:
        print(f"ERROR: {error}", file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    sys.exit(main())
