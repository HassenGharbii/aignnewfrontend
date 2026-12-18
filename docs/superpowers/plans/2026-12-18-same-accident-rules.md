# Same-Accident Rules Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Join reports of the same accident by CIN + shared accident date and by 4-digit citations, and stop road-event reports from adding deaths.

**Architecture:** A pure module `app/same_accident.py` finds the new links from plain dicts; `app/grouping.py` feeds it the approved done reports and unions the links (listing them on dry run). The deaths filter is one helper in `app/serialize.py` used by the API, the audit and `audit_deaths`.

**Tech Stack:** Python, SQLAlchemy, pytest (pure tests run with `--noconftest`; DB tests need `TEST_DATABASE_URL`, run by the user on the server).

**Spec:** `docs/superpowers/specs/2026-12-18-same-accident-rules-design.md`

## Global Constraints

- `EVENTS_SUB_PREFIX = "أحداث تؤثر على سلامة حركة المرور"`; such reports take part in neither new rule and count 0 deaths.
- CIN rule: same main category, shared labelled CIN, report times ≤ 7 days apart, a shared accident date within [report time − 30 days, report time + 1 day] of each report.
- Citation rule: 4 digits, same unit code + counter, same main category, cited earlier and ≤ 60 days before.
- Existing rules unchanged; stored data never modified by the deaths filter.

## Review Focus

- Birth / ID dates must never count as accident dates (outside the 30-day window). Test in Task 1.
- Same person, two accidents on different dates within 7 days → not joined. Test in Task 1.
- A 4-digit number that is not a citation (e.g. «عدد 2026», plates «8066 تونس 184») → no link. Test in Task 1.
- Unparseable or missing report time → no CIN link, no crash. Test in Task 1.
- A group whose main report is an EVENTS_SUB report cannot occur through the new rules (they skip it). Test in Task 1.

---

### Task 1: Pure same-accident rules

**Files:** Create `app/same_accident.py`; Test `tests/test_same_accident.py`

**Interfaces — Produces:**
- `is_events_sub(sub_category: str | None) -> bool`
- `accident_dates(text: str | None, report_time: str | None) -> set[date]`
- `labelled_cins(text: str | None) -> set[str]`
- `cited_counters(text: str | None) -> set[str]` (4-digit strings)
- `new_links(reports: list[dict]) -> list[dict]`: input `{reference, event_time, text, category, sub_category}`; output `{a, b, rule: "cin"|"citation", detail: str}` sorted, a < b.

- [ ] Tests: dates in all formats; birth date excluded; two accidents same CIN different dates → none; CIN + shared date → link with detail `"<cin> <date>"`; > 7 days → none; different category → none; EVENTS_SUB skipped; 4-digit citation links same unit + counter, other unit → none, later-than-citer → none, > 60 days → none; «عدد 2026 سيارات» not a citation; missing time → none.
- [ ] Run `pytest --noconftest tests/test_same_accident.py` → FAIL (module missing); implement; → PASS. Commit.

### Task 2: Use the rules in grouping; list them on dry run

**Files:** Modify `app/grouping.py` (group_all), Test `tests/test_report_grouping.py` (DB)

- [ ] DB tests: CIN pair grouped; same CIN different dates stay separate; 4-digit follow-up grouped; dry run returns `new_links` in its result and logs them.
- [ ] group_all loads `event_summary` and sub-category for done approved rows, calls `new_links`, unions each, adds `"new_links": [...]` to the result and logs `[group] link <rule> a b <detail>` on dry run. Commit (DB tests run on the server).

### Task 3: Deaths filter

**Files:** Modify `app/serialize.py`, `app/audit.py`, `app/audit_deaths.py`, `app/audit_db.py`; Tests `tests/test_serialize_deaths.py` (pure), update `tests/test_audit.py`, `tests/test_audit_deaths.py`

- [ ] `counted_deaths(data: dict | None) -> int` in serialize: 0 for EVENTS_SUB, else `عدد_الوفيات or 0`. `to_dashboard_event` returns details with that value (copy, stored data untouched) and computes severity from it; `to_version` uses it.
- [ ] Audit `dashboard_totals` and `death_rows` use `counted_deaths` (main rows carry `data` already).
- [ ] Tests RED then GREEN; full no-DB suite green. Commit, push `approved`.
