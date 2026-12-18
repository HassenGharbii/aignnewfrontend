# Source Audit Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** A read-only `python -m app.audit` that rebuilds the expected numbers from the source's approved reports, compares them with our database and dashboard per day, and finds duplicates independently of `app/grouping.py`.

**Architecture:** Three focused modules. `app/audit_source.py` fetches approved rows and computes the funnel and gaps; `app/audit_dupes.py` finds duplicate pairs with its own rules and classifies them against our `group_ref`; `app/audit.py` computes dashboard totals, runs everything and writes the console summary plus CSVs. All logic is pure functions over lists of dicts plus read-only queries, so tests feed fixtures without HTTP.

**Tech Stack:** Python, SQLAlchemy (existing models), `requests`, stdlib `csv`, pytest with the existing Postgres fixtures (`TEST_DATABASE_URL`).

**Spec:** `docs/superpowers/specs/2026-12-18-source-audit-design.md`

## Global Constraints

- Read-only: no `db.add`, `commit`, `UPDATE` or `DELETE` anywhere in the audit modules.
- Must not import from `app.grouping` (nor `app.person_details` regexes): duplicate rules are its own.
- Source endpoint: `f"{config.API_BASE_URL}/approved_events"` with `soc_manager=true`, `start`, `end`, `page`, `page_size`.
- Default period: `config.DEFAULT_START_DATE` to now; `--start`/`--end` filter by event time.
- Duplicate margin: 48h before `--start`, used only for matching, never counted.
- CIN window 48h. CIN = exactly 8 digits not touching other digits. Citation = six digits after «عدد», `000000` ignored.
- Traffic category: `config.CATEGORY`. Deaths `عدد_الوفيات`, injured `عدد_الإصابات` in `data["تفاصيل_الحادث"]`.

## Review Focus

- A reference listed several times in the approved feed with different texts → the newest by `time` is the expected text (matches the worker); reported in the "repeated reference" CSV. Test in Task 1.
- Source rows with empty `event_summary` or missing `time` → counted in the funnel, never crash duplicate matching. Test in Task 2.
- A pair where one report is in the 48h margin → appears in duplicate CSVs, but the margin report adds nothing to the funnel or totals. Test in Task 3.
- `processed.data` is `None` or missing `تفاصيل_الحادث` / counts are `null` → totals treat as 0. Test in Task 3.
- Source request fails mid-paging → the audit stops with a clear error and writes no partial report (exit code 1). Test in Task 3.

---

### Task 1: Source fetch, funnel and gaps

**Files:**
- Create: `app/audit_source.py`
- Test: `tests/test_audit_source.py`

**Interfaces:**
- Produces:
  - `fetch_approved(start: str, end: str | None, page_size: int = 1000) -> list[dict]`: pages until a short page; `requests` errors propagate.
  - `day_of(event_time: str | None) -> str`: `"YYYY-MM-DD"`, `"unknown"` when missing.
  - `latest_by_reference(rows: list[dict]) -> dict[str, dict]`: newest row by `time` per reference.
  - `repeated_references(rows: list[dict]) -> list[dict]`: `{reference, count, distinct_texts}` for references with count > 1.
  - `funnel(rows: list[dict], db: Session) -> dict[str, dict[str, int]]`: day → counts with keys `source_rows, source_refs, stored, approved_here, done, failed, skipped, not_processed, traffic, counted`.
  - `gaps(rows: list[dict], db: Session) -> dict[str, list[dict]]`: keys `missing_here, not_approved_here, approved_here_not_at_source, text_differs, not_reextracted, failed_or_unprocessed`; each item has at least `reference, day`.

- [ ] **Step 1: Write the failing tests**

Fixtures: build source rows as dicts `{"reference", "event_summary", "time", "actor": "SOC_Manager"}`; DB rows via `crud.upsert_raw_event` + `models.ProcessedEvent` as in `tests/test_approval.py::_done`.

```python
def test_latest_by_reference_keeps_newest_text():
    rows = [_src("R1", "old", "2026-11-20T08:00:00"), _src("R1", "new", "2026-11-20T09:00:00")]
    assert latest_by_reference(rows)["R1"]["event_summary"] == "new"

def test_repeated_references_counts_texts():
    rows = [_src("R1", "a"), _src("R1", "b"), _src("R2", "c")]
    assert repeated_references(rows) == [{"reference": "R1", "count": 2, "distinct_texts": 2}]

def test_funnel_per_day(db_session):
    # R1 done traffic main, R2 failed, R3 not stored; all on 2026-11-20
    f = funnel(rows, db_session)["2026-11-20"]
    assert (f["source_rows"], f["source_refs"], f["stored"], f["done"], f["failed"], f["not_processed"], f["counted"]) == (3, 3, 2, 1, 1, 0, 1)

def test_gaps_each_kind(db_session):
    # one reference per gap kind
    g = gaps(rows, db_session)
    assert [i["reference"] for i in g["missing_here"]] == ["MISSING"]
    assert [i["reference"] for i in g["not_approved_here"]] == ["OPCOPY"]          # stored approved=False
    assert [i["reference"] for i in g["approved_here_not_at_source"]] == ["EXTRA"]  # approved here, event_time in period, absent from rows
    assert [i["reference"] for i in g["text_differs"]] == ["CHANGED"]
    assert [i["reference"] for i in g["not_reextracted"]] == ["STALE"]             # summary_hash != source_hash
    assert [i["reference"] for i in g["failed_or_unprocessed"]] == ["FAILED", "NOPROC"]

def test_fetch_approved_pages_until_short_page(monkeypatch):
    # fake requests.get returning 2 full pages then 1 short; assert params include soc_manager="true", start, end
```

- [ ] **Step 2: Run to verify they fail**

Run: `pytest tests/test_audit_source.py -v`
Expected: FAIL, `ModuleNotFoundError: app.audit_source`

- [ ] **Step 3: Implement `app/audit_source.py`**

Query `RawEvent` outer-joined to `ProcessedEvent` once for the references in `rows`, plus approved `RawEvent`s whose `event_time` falls in the period (for `approved_here_not_at_source`). `counted` = done, approved, category == `config.CATEGORY` (same `CATEGORY_EXPR` as `crud`), `is_main`. `text_differs` compares `event_summary_hash` of the newest source text with `raw.summary_hash`.

- [ ] **Step 4: Run to verify they pass**

Run: `pytest tests/test_audit_source.py -v`
Expected: all PASS

- [ ] **Step 5: Commit**

```bash
git add app/audit_source.py tests/test_audit_source.py
git commit -m "Add source audit: fetch approved reports, per-day funnel and gaps"
```

---

### Task 2: Independent duplicate detection

**Files:**
- Create: `app/audit_dupes.py`
- Test: `tests/test_audit_dupes.py`

**Interfaces:**
- Consumes: `latest_by_reference` from Task 1.
- Produces:
  - `normalize(text: str | None) -> str`: strip Arabic diacritics (U+064B–U+0652, tatweel U+0640), collapse whitespace.
  - `find_cins(text: str | None) -> set[str]`, `find_citations(text: str | None) -> set[str]`.
  - `duplicate_pairs(reports: dict[str, dict]) -> list[dict]`: `{a, b, signals: list[str]}` with `a < b`; signals from `same_text`, `same_cin`, `citation`.
  - `compare_with_groups(pairs: list[dict], groups: dict[str, str | None]) -> dict[str, list[dict]]`: keys `missed` (different or missing group_ref), `agreed`, `merged_without_signal` (`{group_ref, references}` for groups containing two refs with no pair between any of them... specifically: each ref in a multi-report group that has no signal to any other member).
  - `load_groups(db: Session, references: Iterable[str]) -> dict[str, str | None]`: reference → `group_ref`.

- [ ] **Step 1: Write the failing tests**

```python
def test_same_text_after_normalizing():
    reps = {"A": _r("حادثُ  مرور", "2026-11-20T10:00"), "B": _r("حادث مرور", "2026-11-21T10:00")}
    assert duplicate_pairs(reps) == [{"a": "A", "b": "B", "signals": ["same_text"]}]

def test_same_cin_only_within_48h():
    # CIN 01234567 in A (11-20 10:00), B (11-21 09:00), C (11-25)
    assert [(p["a"], p["b"]) for p in duplicate_pairs(reps)] == [("A", "B")]

def test_cin_needs_exactly_8_digits():
    assert find_cins("رقم 123456789 و 01234567") == {"01234567"}

def test_citation_links_to_central_number():
    # B text «تبعا للإعلام عدد 120001», A reference "110000-0001-120001"
    assert duplicate_pairs(reps)[0]["signals"] == ["citation"]

def test_citation_000000_ignored():
    assert find_citations("تبعا للإعلام عدد 000000") == set()

def test_empty_text_and_missing_time_do_not_crash():
    duplicate_pairs({"A": _r(None, None), "B": _r("", "2026-11-20T10:00")})

def test_compare_with_groups():
    pairs = [{"a": "A", "b": "B", "signals": ["same_text"]}, {"a": "C", "b": "D", "signals": ["same_cin"]}]
    groups = {"A": "A", "B": "A", "C": "C", "D": "D", "E": "A"}
    out = compare_with_groups(pairs, groups)
    assert [(p["a"], p["b"]) for p in out["agreed"]] == [("A", "B")]
    assert [(p["a"], p["b"]) for p in out["missed"]] == [("C", "D")]
    assert out["merged_without_signal"] == [{"group_ref": "A", "reference": "E"}]
```

- [ ] **Step 2: Run to verify they fail**

Run: `pytest tests/test_audit_dupes.py -v`
Expected: FAIL, `ModuleNotFoundError`

- [ ] **Step 3: Implement `app/audit_dupes.py`**

Index reports by normalized text, by CIN, and by central number (3rd part of reference, not `000000`) to avoid O(n²). CIN pairs need both times present and |Δ| ≤ 48h. Regexes are written here, not imported. `merged_without_signal` returns one item per reference (`{group_ref, reference}`) whose group has ≥2 members but which has no pair with any member.

- [ ] **Step 4: Run to verify they pass**

Run: `pytest tests/test_audit_dupes.py -v`
Expected: all PASS

- [ ] **Step 5: Commit**

```bash
git add app/audit_dupes.py tests/test_audit_dupes.py
git commit -m "Add independent duplicate detection for the source audit"
```

---

### Task 3: Totals, CLI and report files

**Files:**
- Create: `app/audit.py`
- Test: `tests/test_audit.py`

**Interfaces:**
- Consumes: everything from Tasks 1 and 2.
- Produces:
  - `dashboard_totals(db: Session, start: str, end: str | None) -> dict`: `{by_day: {day: {events, dead, injured}}, by_region: {region: events}, events, dead, injured}` over done, approved, traffic, `is_main` rows with event_time in period; region via `serialize.to_dashboard_event(...)["region"]`.
  - `distinct_accidents(references: list[str], pairs: list[dict]) -> int`: connected components of in-period references.
  - `run_audit(db: Session, start: str, end: str | None, out_dir: Path, fetch=fetch_approved) -> dict`: summary dict; writes CSVs.
  - `main(argv: list[str] | None = None) -> int`: `--start`, `--end`, `--out` (default `audit_<YYYYmmdd_HHMMSS>`); returns 0, or 1 on `requests.RequestException` (message printed, no files written).

- [ ] **Step 1: Write the failing tests**

```python
def test_totals_treat_missing_counts_as_zero(db_session):
    # main traffic rows: one with {"تفاصيل_الحادث": {"عدد_الوفيات": 2, "عدد_الإصابات": None}}, one with data=None
    t = dashboard_totals(db_session, "2026-11-20T00:00:00", "2026-11-21T00:00:00")
    assert (t["events"], t["dead"], t["injured"]) == (2, 2, 0)

def test_distinct_accidents_merges_chains():
    assert distinct_accidents(["A", "B", "C", "D"], [{"a": "A", "b": "B"}, {"a": "B", "b": "C"}]) == 2

def test_margin_reports_pair_but_do_not_count(db_session, tmp_path):
    # fake fetch returns M at 2026-11-19T23:00 (margin) and A at 2026-11-20T01:00, same text
    s = run_audit(db_session, "2026-11-20T00:00:00", "2026-11-21T00:00:00", tmp_path, fetch=fake)
    assert s["funnel"]["2026-11-20"]["source_rows"] == 1 and "2026-11-19" not in s["funnel"]
    assert (tmp_path / "duplicates_missed.csv").read_text(encoding="utf-8").count("M") >= 1

def test_writes_one_csv_per_check(db_session, tmp_path):
    run_audit(db_session, ..., tmp_path, fetch=fake)
    assert {p.name for p in tmp_path.iterdir()} == {
        "funnel_by_day.csv", "repeated_references.csv", "missing_here.csv", "not_approved_here.csv",
        "approved_here_not_at_source.csv", "text_differs.csv", "not_reextracted.csv",
        "failed_or_unprocessed.csv", "duplicates_missed.csv", "duplicates_agreed.csv",
        "merged_without_signal.csv", "totals_by_day.csv", "totals_by_region.csv"}

def test_source_failure_exits_1_and_writes_nothing(tmp_path, monkeypatch):
    # fetch raises requests.ConnectionError
    assert main(["--out", str(tmp_path / "o")]) == 1 and not (tmp_path / "o").exists()

def test_audit_writes_nothing_to_db(db_session, tmp_path):
    # row counts and processed group_ref/is_main identical before and after run_audit
```

- [ ] **Step 2: Run to verify they fail**

Run: `pytest tests/test_audit.py -v`
Expected: FAIL, `ModuleNotFoundError`

- [ ] **Step 3: Implement `app/audit.py`**

`run_audit` fetches from `start - 48h`, splits rows into in-period and margin; funnel, gaps, repeated references and totals use in-period rows only; duplicates use both, keeping pairs where at least one side is in period. Fetch completes before `out_dir` is created. CSVs in UTF-8 with BOM (`utf-8-sig`) so Excel shows Arabic. Console summary: period, funnel totals, each gap count, duplicates (missed/agreed/merged without signal), dashboard events vs `distinct_accidents`, dead/injured, and the output folder. Module docstring with run examples like `app/backfill_approval.py`; `if __name__ == "__main__": raise SystemExit(main())`.

- [ ] **Step 4: Run the whole suite**

Run: `pytest -v`
Expected: all PASS (existing tests unchanged)

- [ ] **Step 5: Commit**

```bash
git add app/audit.py tests/test_audit.py
git commit -m "Add python -m app.audit: compare our numbers with the source's approved reports"
```

- [ ] **Step 6: First real run (by the user, on the server; read-only)**

Run: `docker compose exec api python -m app.audit --start 2026-11-20T00:00:00 --end 2026-11-21T00:00:00`
Expected: source_rows ≈ 1002 and source_refs ≈ 888 for 2026-11-20 (figures measured 2026-11-24), then the CSV folder path.
