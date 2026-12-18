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
   7 days apart; and both texts mention a common **accident date**: any date
   (`dd/mm/yyyy`, `yyyy/mm/dd`, separators `/ - .`) within the 30 days up to
   one day after that report's time (birth and ID dates fall outside).
2. **4-digit citation rule.** A citation word (إعلام / إشعار, any prefix or
   suffix), optionally «عدد», then exactly four digits N links the report to the
   one with the same unit code (1st part of the reference) and unit counter
   (2nd part) == N, same main category, sent before it and at most 60 days earlier.
3. **Deaths filter.** For an `EVENTS_SUB` report the API reports 0 deaths
   (`details.تفاصيل_الحادث.عدد_الوفيات`, severity and versions follow); the audit
   totals and `audit_deaths` apply the same rule.
4. **Dry run lists the new links**: `python -m app.group_reports --dry-run` prints
   one line per pair joined by rules 1–2, with rule, CIN or number, and shared date.

## Left to the builder
Module layout, exact regexes, test fixtures (made-up texts shaped like the
November cases).
