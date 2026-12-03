# Pinecrest Org Structure — Presentation Script

**Audience:** Pinecrest's CFO and Head of Operations (business leaders, not data scientists)
**Length:** about 10–12 minutes, then discussion
**Deck:** `Pinecrest Org Structure.pptx` (4 slides)

Lines in *[brackets]* are stage directions — don't read them out.

---

## Opening (≈30 seconds)

Thank you both for the time today.

You've been asking for a reliable view of who reports to whom at Pinecrest. After four acquisitions, that information is spread across several systems, and none of them agree completely.

So my goal was not a perfect org chart — the data can't support that. My goal was a **defensible** one: every reporting line comes with how sure we are, and why. Where we don't know, the chart says so instead of guessing quietly.

I'll walk you through how we got there, what the org actually looks like, and what I'd recommend you do next.

---

## Slide 1 — We rebuilt the org chart from 915 messy employee records (≈2.5 minutes)

*[Point to the title, then walk left to right across the five steps.]*

We started with 915 employee records from four systems: the main HR system, two HR systems from acquired companies, and a directory sync.

We answered five questions, **in order** — because a mistake early on breaks everything after it. If we merge the wrong two people, their reporting lines are wrong too.

**One — who are the people?** 915 records became **799 people**. We only treat two records as the same person when last name, start date, title and office all match, and the first name is the same or a short form — "Jen" and "Jennifer," for example.

**Two — who is still here?** **719 are active.** The data made this easier than expected: people were either active in the last few months, or hadn't shown any activity since March 2025. There was a clean gap, so the cut-off is clear. That leaves 80 people out.

**Three — who does HR name as the manager?** Simple rules match **451** of those manager fields directly — a full name, a title, or a name with one typo.

**Four — is it really the current manager?** The rest is free text, like "weekly check-ins with Ethan Adams," plus 72 internal documents — Slack, emails, meeting notes. That's **257 pieces of text**, and this is the only place we use AI. The AI **reads**; it doesn't **decide**. It has to quote its source exactly, and our code checks every quote.

**Five — how sure are we?** Every reporting line gets one of four levels — **high, medium, low or unknown** — with a one- or two-sentence reason you can read.

*[Pause.]* The key point on this slide: **rules make every decision.** The AI is a reader, not a judge. That makes the result repeatable and auditable — run it again, you get exactly the same answer.

---

## Slide 2 — Six judgment calls shape who reports to whom (≈2.5 minutes)

*[Transition:]* Messy data means judgment calls. Here are the six that change the result the most. Each one is written down in our assumptions file, along with what happens if it turns out to be wrong.

**1. Same person.** The strict matching rule I just described. 915 records, 799 people. We'd rather leave two records separate than wrongly merge two different people.

**2. Still active.** Any activity in the 180 days before May 21, 2026. 715 people pass. One honest caveat: no recent activity doesn't *prove* someone left — which leads to the next rule.

**3. Managers still named are still here.** If people hired *after* a manager's last activity still name that manager, the activity date is probably just out of date. We kept **4** managers this way. The most important one is **Noah Rhodes, VP Manufacturing** — 234 people connect to the CEO through him. *[Slow down here.]* If he has in fact left, those 234 people lose their link to the CEO, but their direct managers don't change.

**4. Only active people can be managers.** If HR names someone inactive or not on file, we leave the manager blank. We **never skip a level** and assign the boss's boss, because we don't know who actually took over. That leaves 72 people blank — on purpose.

**5. HR first, then documents.** A document only sets the manager if it says so clearly *and* HR has nothing usable. A vague hint can only lower our confidence, never change the answer. Documents decided just 4 managers.

**6. Guess from coworkers — last resort.** If no record names a manager, but five or more coworkers in the same department and office all report to the same person, we use that person. These **108 guesses are always marked low.**

*[Summary line:]* Every one of these choices leans toward being cautious and transparent rather than filling in blanks.

---

## Slide 3 — How each manager is found (≈2 minutes)

*[Transition:]* This slide is the engine room. You don't need every detail — the point is that each step has a clear input and output, so anyone can trace any answer.

**Step 3 — rules match.** All 719 HR manager fields go in. A rule only counts if it fits **exactly one** person. Out come 451 matches, 185 free-text fields that go to the AI, and 83 blanks.

**Step 4 — the AI reads.** It gets the 185 free-text fields and all 72 documents. For each, it tells us who is named, whether it's a reporting relationship, and the exact quote. Then code double-checks: is the quote really in the source? Does the person fit it? A first name alone is never enough.

**Step 5 — rules decide.** For each person, we look one level at a time and stop at the first active manager we find:

- **Level 0** — HR field matched by rules: **434 people**
- **Level 1** — HR field read by the AI: **39**
- **Level 2** — documents: **4**
- **Level 3** — coworker guess: **108**, always low
- **No manager found: 134**

Confidence comes from the level. Conflicting evidence drops it to low. Plant departments are capped at medium, because their records are known to be stale. And if the data creates a loop — A reports to B, B reports to A — we leave it blank.

*[Key message:]* About **three out of four managers we found — 434 of 585 — come straight from HR data.** The AI and the guesses fill in the gaps, and they're clearly labeled.

---

## Slide 4 — 585 of 719 people have a manager, but only 400 reach the CEO (≈3 minutes)

*[Transition:]* So — what does Pinecrest actually look like? This is the whole structure on one page. The colored square shows how sure we are about each person's own manager; the number counts everyone underneath that person.

**Left side — connected to the CEO: 400 people.**
Under Alexander Hill, the largest branch by far is **Noah Rhodes, VP Manufacturing — 234 people**, with the three plant managers under him: Findlay, Chattanooga and Indianapolis. Then Supply Chain, Engineering, HR, Legal and IT.
Below that, **49 people have no manager in any record.** We grouped them by location so a site lead can fill them in quickly — Birmingham and Indianapolis have the most.

**Middle and right — not connected: 195 people in 9 teams whose leader has no known manager.**
*[Point to the dotted line.]* Three regional sales managers still name **Tyler Rogers, VP Sales — who has been inactive since 2023.** The dotted line shows that record, not a real reporting line. **Sales effectively has no head on file.**
Two more regional sales managers, the Directors of Quality, Customer Engineering and Manufacturing Engineering, and even the **CFO** have no manager recorded.

**Bottom right — 75 people name a manager we can't use.** Most of them — **57** — name **Jennifer Robinson, who is in no system at all.**

**Overall confidence:** 205 high, 265 medium, 115 low, 134 unknown.

*[If doing a live demo:]* The button opens the full interactive chart — you can click any person and see the reason behind their reporting line. Offline, it's a single file that needs no internet.

---

## Recommendations & next steps (≈1.5 minutes)

*[Say this while still on slide 4, or as a wrap-up.]*

The good news: most of the remaining gaps sit with a handful of people. A few short conversations close most of them:

1. **Confirm Noah Rhodes is still here.** One answer decides whether 234 people are connected to the CEO.
2. **Find out who Jennifer Robinson is.** One answer fixes 57 people.
3. **Name the current head of Sales** to replace Tyler Rogers in the records, and **confirm who the CFO and the Quality and Engineering directors report to.** That connects most of the 195.
4. **Have each site lead review their "unknown manager" list** — 49 people, already grouped by location.
5. **Spot-check the 115 low-confidence lines**, starting with the 108 coworker guesses.

Longer term, the root cause is that **no single system owns the reporting line.** I'd recommend making the main HR system the single source of truth for managers, finishing the migration from the acquired systems, and re-running this pipeline every quarter to catch drift. It's fully repeatable, so each run shows exactly what changed.

---

## Close (≈15 seconds)

To sum up: we have a reporting line for 585 of 719 active people, each with a confidence and a reason. Where we don't know, the chart says so — and it tells you exactly which questions to ask to close the gaps.

Happy to take questions, or open the interactive chart.

---

## Likely questions — quick answers

- **"Why not let the AI do the whole thing?"** — Because you'd need to trust it. Rules are repeatable and auditable; the AI only reads text the rules can't, must quote its source, and code checks every quote. Re-running gives the same result, byte for byte.
- **"What if Noah Rhodes has left?"** — 234 people fall back to "not connected," but their direct managers stay the same. It's one switch, documented in the assumptions file.
- **"Why leave managers blank instead of assigning the next level up?"** — Because we don't know who took over. A wrong answer looks the same as a right one on a chart; a blank tells you where to ask.
- **"How accurate are the coworker guesses?"** — They need 5+ coworkers in the same department and office to agree, and they're always marked low. Treat them as a starting point for confirmation.
- **"Why are plant departments capped at medium?"** — Plant records are known to be stale, so even a clean HR match there deserves a check.
