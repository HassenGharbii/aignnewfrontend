# Same-accident rules: CIN + date, 4-digit citations, and a deaths filter

## Why
`python -m app.audit_deaths` for November 2026 showed 80 deaths where ~40 were
expected. Reading the 74 rows: 11 deaths are the same death counted twice
(follow-ups citing a 4-digit unit number, or the same accident reported by two
units), 3 come from protest / road-closure reports that mention another
report's death. Approved by the user 2026-12-18.

## Goals
- Join reports of the same accident that the current rules miss.
- Never join two different accidents of the same person (e.g. two days apart).
- Stop non-accident traffic events from adding deaths.

## Non-goals / anti-goals
- No change to the three existing rules (same text, 6-digit citation, same opening within 24h).
- No deletion; grouping stays recomputed from scratch, so removing a rule undoes it.
- Stored extraction data is never changed by the deaths filter.

## Approaches
- **A. New automatic rules (chosen)**, measured with `--dry-run` and the audits.
- B. Manual merge in the dashboard: exact but daily work, new UI/API, no backfill.
- C. A then B for leftovers: B deferred.

## Design
`EVENTS_SUB` = sub-category starting with «أحداث تؤثر على سلامة حركة المرور».
Reports in it take part in neither new rule.

1. **CIN rule.** Two approved, done reports are joined when: same main category;
   a labelled CIN (ب.ت.و / بطاقة تعريف, 8 digits) in both; report times at most
   30 days apart (so a follow-up, e.g. an injured person who dies two weeks
   later, joins its accident); and both texts mention a common **accident
   date**: any date (`dd/mm/yyyy`, `yyyy/mm/dd`, separators `/ - .`) within the
   30 days up to one day after that report's time (birth and ID dates fall
   outside). A CIN whose links cover 3 or more different accident dates is
   ignored (an officer's or driver's, not a victim's). Changed 2026-12-18 after
   the first server dry run (was 7 days, no recurring-CIN limit).
2. **4-digit citation rule.** A citation word (إعلام / إشعار, any prefix or
   suffix), optionally «عدد», then exactly four digits N links the report to the
   one with the same unit code (1st part of the reference) and unit counter
   (2nd part) == N, same main category, sent before it and at most 60 days earlier.
   N from 1900 to 2099 counts only right after «عدد» (years such as «سنة 1957»
   or «2026» made false links in the first dry run).
3. **Deaths filter.** For an `EVENTS_SUB` report the API reports 0 deaths
   (`details.تفاصيل_الحادث.عدد_الوفيات`, severity and versions follow); the audit
   totals and `audit_deaths` apply the same rule.
4. **Dry run lists the new links**: `python -m app.group_reports --dry-run` prints
   one line per pair joined by rules 1–2, with rule, CIN or number, and shared date.
5. **Injured across a group.** The dashboard event keeps the main (latest)
   report's deaths; injured = the group's highest injured count minus the
   deaths added since the earlier reports, never below the main report's own
   count. Hand-edited reports keep their numbers. (User's choice, 2026-12-18.)

## Left to the builder
Module layout, exact regexes, test fixtures (made-up texts shaped like the
November cases).

## Added 2026-12-18 (after comparing with the official November figures)
- **Event date = group's first report.** The dashboard row's `event_time` and
  `details.الطوابع_الزمنية.وقت_الحدث` take the earliest report time in the
  group, so a follow-up next month does not move the accident; the counted
  report's own time is in `last_report_time`.
- **`python -m app.audit_casualties`** (read-only): CSV of counted bodily-injury
  and hit-and-run accidents with duplicate clues (same CIN, same plate, same
  delegation within 3 hours). Official November 2026: 490 accidents, 712
  injured, 58 dead, 784 vehicles; ours for those two sub-categories: 620 / 914
  / 58 / 1007.

## Added 2026-12-18 (after reading the November casualties export)
- **No casualties, not an accident.** A bodily-injury or hit-and-run report
  with 0 dead and 0 injured (checkpoint escapes, dangerous-goods inspections,
  wanted vehicles found) is left out of the dashboard rows. A report whose
  extraction has no accident facts is kept.
- **plate / person / road rules** (app/same_accident.py): the same plate
  (Tunisian, «ن ت», foreign/administrative «NNNNN - NN»), or the same name +
  birth date, with the CIN rule's checks; or the same road number + km sent at
  most 2 days apart, with a common accident date. Found missing on
  منزل تميم 4390/4408, الجم 2343/2357, حاسي الفريد 6549/6559.
