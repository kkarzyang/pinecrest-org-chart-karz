# Assumptions

These are the judgment calls that decide who reports to whom. For each one, *If wrong*
says how the result would change.

The pipeline answers five questions in order: who are the people, who is active, who does
the record point to, is that person the current manager, and how sure are we.

## Who is an employee, and who is active

1. **Same person.** Rows are one person only if the last name, start date, title, and
   office all have a value and all match, and the first names are the same or one is a
   short form of the other, such as Jen and Jennifer. Two different suffixes, such as Jr.
   and Sr., mean two people. Case, accents, punctuation, and spacing are ignored.

   *If wrong:* one person could appear twice, or two people could be merged into one.
   Either way, their reports would hang under the wrong record. The merges that depend on
   a short first name (Jen and Jennifer Larsen, Matt and Matthew Howard) are the ones to
   check.

2. **Main row.** When a person has several rows, we read the manager text from the row in
   the primary HRIS, then an acquired HRIS, then the supplementary system, then the
   lowest ID.

   *If wrong:* when a person's rows name different managers, we may read the out-of-date
   one.

3. **Active.** A person is active if their latest activity is within the 180 days before
   May 21, 2026, the case date. No recent activity does not prove that someone left. The
   data has a gap of about a year with no activity at all, so any cutoff inside that gap
   gives the same result.

   *If wrong:* people on long leave, or whose activity was not recorded, are left out, and
   anyone who reports to them loses their manager.

4. **Managers added back.** An inactive person is added back if someone who started after
   their last activity still names them as manager. This repeats: if someone added back
   names an inactive person who was active later than them, that person is added back
   too. It always stops, because each person added must be active later than whoever
   names them. Everyone added back is treated as fully active.

   *If wrong:* some managers who were added back, such as Sherri Edwards, Mark Diaz, and
   Bobby Hall, may really have left, and their teams would have no manager. Noah Rhodes,
   VP Manufacturing, is added back in the second round, because Sherri Edwards names him.
   He connects the three plant managers and all their teams to the CEO. This takes two
   steps of inference, so he is the most important person to confirm. If he has left,
   the plants lose their link to the CEO, but no one's direct manager changes.

5. **Only active people can be managers.** If the recorded manager is inactive or not in
   the employee list, the manager is left blank. We do not move up to their manager,
   because we do not know who took over.

   *If wrong:* people whose recorded manager has left or is missing from the list, most
   often Jennifer Robinson or Tyler Rogers, show no manager, although someone has
   probably taken over.

## Reading the manager text

6. **Rules match only one person.** Code matches a full name, a name with a title, a
   title, or a title with an office, only if exactly one person fits. One typing mistake
   is allowed, such as "Mrak Diaz". If several people fit, code does not guess.

   *If wrong:* a typo match could point to a similar name when the real manager is not in
   the list.

7. **A first name alone is not enough.** "Pat" or "Sam" could be anyone. This holds even
   if the LLM narrows it down by office, so the result does not change when the LLM runs
   again.

   *If wrong:* people whose HR record gives only a first name have no manager, although
   some of them could be identified.

8. **The LLM only finds evidence.** It reads the HR text that rules cannot match, and all
   the documents. Code checks every answer and makes every decision. The manager the LLM
   names must fit the quoted text: their name, or their title with the right office.
   This stopped "Robert's supply chain team" being matched to Lori Ingram, and "Plant
   Manager - Birmingham" being matched to the Findlay plant manager.

   *If wrong:* a misread text changes that one person's manager. The LLM can answer
   differently if it runs again, so its answers are saved and the rest of the pipeline
   reads the saved file.

9. **In HR, a check-in counts as reporting.** The HR field is meant for the manager, so
   "weekly check-ins with Ethan Adams" or "under Mark Diaz's leadership" counts as a
   reporting line. In a document, the same words are only a clue.

   *If wrong:* these people should be `low` instead of `medium`.

## Choosing the manager

10. **HR first, then documents.** HR is used before documents. A document can choose the
    manager only if HR has nothing usable and the document clearly says so. A hint in a
    document can only show a conflict.

    A sentence about a whole department, such as "HR reports into the CFO" in COMPANY.md,
    is a hint about the department head only. In this run the LLM did not report that
    sentence, so Sandra Montgomery, Director of HR, keeps the CEO from her HR record.

    *If wrong:* where HR and a document disagree, such as for James Webster, the document
    may be the more current source, and the person would have a different manager.

11. **Guess from coworkers, as a last resort.** If no record names a manager, we use the
    manager of coworkers in the same department and office, but only if at least 5 of
    them name the same active person in HR. We do not guess if the person's own records
    name someone specific, or if the person has reports. A blank department is taken from
    the title.

    *If wrong:* HR may give the department head instead of the direct manager, and a
    guess repeats that. Every guess is `low`.

12. **Loops.** If reporting lines form a loop, everyone in it has a blank manager, because
    we cannot tell which record is wrong. Their records are not used for guesses either.

    *If wrong:* Michael Snyder, Melanie Wilson, and Catherine Frazier lose a manager that
    at least one of them really has.

13. **The CEO is at the top.** Alexander Hill has no manager. The confidence is `unknown`,
    as CASE.md requires for a blank manager.

## Confidence

14. **Starting confidence.** `high` if HR gives the manager's full name. `medium` for a
    title, a typo, HR text that the LLM read, or a document. `low` for a clue or a guess.

15. **Risks only lower it.** Evidence for someone else lowers it to `low`. Manufacturing
    Operations and Manufacturing Engineering are at most `medium`, because COMPANY.md
    says these records can be outdated or inconsistent.

    *If wrong:* plant staff may be more reliable than we assume, and many of them would
    move up to `high`.

Confidence shows how strong the evidence is. It is not a measured accuracy.

## When an employee has several possible managers

We never vote. We pick in a fixed order, and when sources disagree, we lower the
confidence or leave the manager blank. There are two cases.

**One text could mean several people, so we do not guess.** Victoria Garcia's HR record
says only "Regional Sales Manager", and several people have that title. The rules find
more than one match, so they pick no one and send the text to the LLM, which cannot tell
either. The last step then guesses from coworkers: her sales coworkers in Louisville name
Debra Davidson, so the guess is Debra Davidson, with `low` confidence.

**Two sources point to different people, so we pick by order and lower the confidence.**
James Webster's HR record says "Sherri Edwards", but `meeting_transcript/013.md` suggests
his manager is Eric Rush. HR comes before documents, so Sherri Edwards is chosen, and the
conflict drops his confidence from `high` to `low`. The reasoning names both sources, and
the viewer marks his card "Evidence conflicts" so someone can confirm it.

In a rarer case, HR has nothing usable and two documents clearly name different managers.
Then the code picks no one: the manager is left blank, and the reasoning lists what each
document says.

## Known limits

- **Jennifer Robinson.** Many people name her, but she is not in the employee list. She
  may be the Birmingham plant manager. A person must confirm this.
- **Middle managers.** The HR field may give the department head instead of the direct
  manager. For example, `all_hands/007.md` says Kristy Robinson has a team, but does not
  say who is on it.
