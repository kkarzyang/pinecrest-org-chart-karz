#!/usr/bin/env python3
"""Step 6: Show the result as a chart of leaders and their teams.

PURPOSE
    Show who reports to whom, how sure we are, and where the structure is broken. This
    step does not choose managers, change the confidence, or call an LLM.

INPUT
    submission.csv                      The result from Step 5.
    The results of Steps 1 to 4         Used to run Step 5 again in memory, and to show
                                        the evidence.
    scripts/viewer_template.html        The design of the page, without any data.

OUTPUT
    output/org_viewer.html              Open it in a browser. It needs no server or
                                        internet connection.

FLOW
    # 1. Load and check the result.
    result = RUN Step 5 again in memory
    IF submission.csv is missing, or is not the same as result:
        STOP                            # Do not write the page

    # 2. Prepare the data for the page.
    FOR each employee:
        ADD their details, manager, confidence, reason, and evidence
        MARK them if:
            - their manager is a guess from Level 3
            - any evidence points to someone other than their manager
            - they are in a loop
    # Step 2 added some managers back. The page does not mark them, because we treat
    # them as active. Their reports' reasons still explain the lower confidence.

        IF they have no manager:
            # Find recorded managers or roles that we could not use. The page can show
            # them, but they are NOT reporting lines, and are not in submission.csv.
            IF the HR text is exactly a title and an office that no one has:
                ADD that role
            FOR each person who is named by CLEAR evidence but is not active:
                IF it is the HR evidence, and the role above is already added:
                    SKIP
                IF the person has an ID:
                    ADD them: "Appears inactive"
                ELSE:
                    ADD their name: "No employee record"

    IF there is only one person with the title CEO and a blank manager:
        MARK them as the top            # submission.csv still says unknown
    IF two recorded managers or roles could be the same:
        SHOW them together, but do not combine them     # POSSIBLE_SAME_ROLE, our judgment

    # 3. Build the page.
    page = PUT the data in viewer_template.html   # It draws the leaders, teams, and list
    WRITE org_viewer.html
    PRINT a summary

RUN (from the project folder, after Step 5)
    python3 scripts/step6_build_viewer.py

    This always writes the page. It has no other commands or options.
"""

from __future__ import annotations

import json
import sys
from collections import defaultdict
from pathlib import Path

from step1_deduplicate import (
    DEFAULT_OUTPUT_DIR, DataError, full_name, normalize, read_csv,
)
from step4_read_with_llm import HR, load_evidence
from step5_build_submission import (
    DEFAULT_SUBMISSION, LEVEL_3, LEVEL_NAMES, Case, Decision, Directory, Result,
    load_result,
)

TEMPLATE = Path(__file__).with_name("viewer_template.html")
VIEWER_FILE = "org_viewer.html"
DATA_MARK = "__ORG_DATA__"

TOP_TITLE = "CEO"

# These may be the same role. Each has the person's name, the role, and the reason.
POSSIBLE_SAME_ROLE = ((
    "Jennifer Robinson", "Plant Manager - Birmingham",
    "HR text for some Birmingham employees calls Jennifer Robinson the plant manager. "
    "Other documents say Manager, Manufacturing Operations.",
),)

PAGE_START = """<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1, viewport-fit=cover">
</head>
<body>
"""
PAGE_END = "</body>\n</html>\n"


def recorded_name(text: str) -> str:
    """Return the name to show for a recorded manager who has no employee record."""
    name = " ".join(text.split(",")[0].split())
    if "@" in name:
        name = name.split("@")[0].replace(".", " ").title()
    return name


def find_unfilled_roles(directory: Directory) -> set[str]:
    """Return each title and office that nobody has, as normalized text."""
    everyone = directory.people.values()
    titles = {person["title"] for person in everyone}
    offices = {person["office_location"] for person in everyone}

    def texts(title: str, office: str) -> set[str]:
        return {normalize(f"{title} {office}"), normalize(f"{title} {city_name(office)}")}

    filled = set().union(
        *(texts(person["title"], person["office_location"]) for person in everyone)
    )
    possible = set().union(*(texts(title, office) for title in titles for office in offices))
    return possible - filled


def city_name(office: str) -> str:
    return office.split(",")[0]  # "Findlay, OH" becomes "Findlay".


def find_unusable(
    case: Case, decision: Decision, directory: Directory, unfilled_roles: set[str]
) -> dict[str, dict[str, str]]:
    """Find recorded managers who could not be used, if the manager is blank."""
    found = {}
    if decision.manager_id:
        return found
    hr_text = " ".join(case.employee["manager_name_raw"].split())
    is_role = normalize(hr_text) in unfilled_roles
    if is_role:
        found[f"role:{normalize(hr_text)}"] = {
            "name": hr_text, "title": "", "kind": "role",
            "why": "HR gives only this role, and no one matches it",
        }
    for item in case.evidence:
        if not item.is_clear or item.manager_id in directory.active_ids:
            continue
        if is_role and item.source == HR:
            continue  # The role above already shows the same HR text.
        if item.manager_id:
            person = directory.people[item.manager_id]
            found[item.manager_id] = {
                "name": full_name(person),
                "title": person["title"], "kind": "inactive",
                "why": f"Appears inactive. Last active {person['last_active_date']}",
            }
        else:
            name = recorded_name(item.text)
            found[f"name:{normalize(name)}"] = {
                "name": name, "title": "", "kind": "no_record",
                "why": "No employee record",
            }
    return found


def build_data(result: Result, llm_rows: list[dict[str, str]]) -> dict:
    sources = defaultdict(list)
    for row in llm_rows:
        if row["employee_id"]:
            sources[row["employee_id"]].append({
                "source": "HR record" if row["source"] == HR else row["source"],
                "relationship": row["relationship"],
                "quotes": json.loads(row["quotes"]),
                "explanation": row["explanation"],
            })

    unfilled_roles = find_unfilled_roles(result.directory)
    top = [case.employee["employee_id"]
           for case, decision in zip(result.cases, result.decisions)
           if case.employee["title"] == TOP_TITLE and not decision.manager_id]
    people, unusable = [], {}
    for case, decision in zip(result.cases, result.decisions):  # In the same order.
        employee = case.employee
        employee_id = employee["employee_id"]
        found = find_unusable(case, decision, result.directory, unfilled_roles)
        unusable.update(found)
        people.append({
            "id": employee_id,
            "name": full_name(employee),
            "title": employee["title"],
            "department": employee["department"],
            "location": employee["office_location"],
            "restored": employee_id in result.directory.restored_ids,
            "top": top == [employee_id],  # Only if there is exactly one.
            "hrText": employee["manager_name_raw"],
            "manager": decision.manager_id,
            "confidence": decision.confidence,
            "reasoning": decision.reasoning,
            "pattern": decision.trace.get("found_at") == LEVEL_NAMES[LEVEL_3],
            "conflict": bool(decision.manager_id) and any(
                item.manager_id != decision.manager_id for item in case.evidence
            ),
            "inLoop": bool(decision.trace.get("loop")),
            "unusable": list(found),
            "sources": sources[employee_id],
        })
    same_role = []
    for name, role, reason in POSSIBLE_SAME_ROLE:
        keys = [f"name:{normalize(name)}", f"role:{normalize(role)}"]
        if all(key in unusable for key in keys):
            same_role.append({"keys": keys, "reason": reason})
    return {"people": people, "unusable": unusable, "sameRole": same_role}


def build_fragment(data: dict) -> str:
    """Put the data in the page. Escape "<", so that no text can end the script early."""
    template = TEMPLATE.read_text(encoding="utf-8")
    if template.count(DATA_MARK) != 1:
        raise DataError(f"{TEMPLATE} must have {DATA_MARK} exactly once")
    text = json.dumps(data, ensure_ascii=False, separators=(",", ":"))
    return template.replace(DATA_MARK, text.replace("<", "\\u003c"))


def load_data() -> dict:
    result = load_result()
    if not DEFAULT_SUBMISSION.exists():
        raise DataError(f"Missing: {DEFAULT_SUBMISSION}. Run Step 5 first")
    if read_csv(DEFAULT_SUBMISSION) != result.rows:
        raise DataError(
            f"{DEFAULT_SUBMISSION} does not match a fresh run. Run Step 5 again"
        )
    return build_data(result, load_evidence())


def main() -> int:
    try:
        data = load_data()
        path = DEFAULT_OUTPUT_DIR / VIEWER_FILE
        path.write_text(PAGE_START + build_fragment(data) + PAGE_END, encoding="utf-8")
    except (DataError, OSError) as error:
        print(f"ERROR: {error}", file=sys.stderr)
        return 2

    people = data["people"]
    lines = sum(bool(person["manager"]) for person in people)
    print(f"{len(people)} people, {lines} reporting lines")
    restored = {person["id"]: person["name"] for person in people if person["restored"]}
    print("Added back in Step 2 (reporting lines to them):")
    for manager_id, name in restored.items():
        print(f"  {name}: {sum(p['manager'] == manager_id for p in people)}")
    print("Recorded managers or roles that could not be used (employees):")
    for key, manager in data["unusable"].items():
        count = sum(key in person["unusable"] for person in people)
        print(f"  {manager['name']}: {count} ({manager['why']})")
    print(f"\nWrote {path}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
