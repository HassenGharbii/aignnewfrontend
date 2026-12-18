# Source audit: compare our numbers with the source and find duplicates

## Why
The dashboard should count only reports approved by SOC_Manager
(`SELECT * FROM flashs_fires WHERE actor='SOC_Manager'`), each accident once.
We need a way to check that against the source and, when a number is wrong,
see which references cause it so we can fix them.

## Goals
- Rebuild the expected numbers from the source alone and compare them with what
  we store, process and show, per day.
- Detect duplicates independently of `app/grouping.py` and compare with our groups.
- List the references behind every gap, so each one can be fixed.

## Non-goals / anti-goals
- Changes nothing: no writes to our database, no worker or grouping changes.
  Fixes stay separate, decided after reading the report.
- Must not reuse `app/grouping.py` to judge duplicates (it would grade itself).
- No access to the source database: the API returns the same rows.

## Approaches
- **A. `python -m app.audit` inside the backend (chosen by the user):** reads the
  source API and our Postgres, so it can say why a number is off.
- B. HTTP-only script: runs anywhere, but blind to failed/skipped and
  unapproved rows and raw texts. Can find gaps but not explain them.
- C. SQL on `flashs_fires`: no credentials, same data as the API.

## Design
Command: `python -m app.audit [--start ISO] [--end ISO] [--out DIR]`.
Default period: `START_DATE` to now. `--start`/`--end` select reports by event
time (passed to the source as `start`/`end`) to audit one day quickly instead of
~50k rows. For duplicate matching only, the audit also fetches the 48h before
`--start` (builder's call), so a copy re-sent across the boundary is still
paired; those margin reports are never counted in the totals. Output: a summary on the console and CSV
files in `--out` (default `audit_<timestamp>/`), one per check.

1. **Source side:** fetch `/approved_events?soc_manager=true` (paged, same as
   the worker). Keep every row as returned: no deduplication yet.
2. **Funnel per day:** approved rows at the source → distinct approved
   references → stored in `raw_events` → `approved=true` here → processed
   `done` / `failed` / `skipped` / not processed → traffic → `is_main`
   (counted on the dashboard).
3. **Gaps (CSV each):**
   - approved at the source but missing here, or here with `approved=false`;
   - `approved=true` here but not approved at the source;
   - our stored text differs from the newest approved source text;
   - stored text not yet re-extracted (`summary_hash != source_hash`);
   - failed / skipped / never processed approved references.
4. **Duplicates, found independently:**
   - the same reference several times in the approved feed (how many, whether texts differ);
   - identical normalized text under different references;
   - the same CIN (8 digits, read from the raw text with its own regex) in
     reports within 48h;
   - a report citing another's six-digit number (own regex).
   Each pair is compared with our `group_ref`: **missed** (duplicate pair in
   different groups, so double-counted), **agreed**, and **merged without any
   signal** (same group but no signal above, to review by hand).
5. **Dashboard totals:** traffic events counted (`is_main`) per day and per
   region, and the total of dead/injured from the main reports. Recomputed
   from the database the same way `/api/stats/summary` does, and
   reported next to the count of distinct accidents implied by step 4.

## Left to the builder
CSV columns, console layout, the exact text normalization (whitespace and
diacritics), and the tests: a small fixture of source rows and DB rows covering
each gap and each duplicate signal.
