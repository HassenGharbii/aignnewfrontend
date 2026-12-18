"""Source audit, source side: what the source approved against what we stored and
processed. Read-only. Used by app.audit (python -m app.audit)."""

from collections import Counter, defaultdict

import requests

from . import config
from .serialize import event_summary_hash

APPROVED_PATH = "/approved_events"
FETCH_PAGE_SIZE = 1000
MAX_PAGES = 10000  # safety cap, not an expected ceiling

GAP_KINDS = (
    "missing_here",
    "not_approved_here",
    "approved_here_not_at_source",
    "text_differs",
    "not_reextracted",
    "failed_or_unprocessed",
)


def fetch_approved(start: str, end: str | None, page_size: int = FETCH_PAGE_SIZE) -> list[dict]:
    """Every approved row (actor SOC_Manager) with event time in [start, end), as
    returned: one reference may appear several times. Request errors propagate."""
    url = f"{config.API_BASE_URL}{APPROVED_PATH}"
    rows: list[dict] = []
    for page in range(1, MAX_PAGES + 1):
        params = {"start": start}
        if end:
            params["end"] = end
        params.update({"soc_manager": "true", "page": page, "page_size": page_size})
        resp = requests.get(url, params=params, timeout=config.REQUEST_TIMEOUT)
        resp.raise_for_status()
        batch = resp.json()
        rows.extend(batch)
        if len(batch) < page_size:
            break
    return rows


def day_of(event_time: str | None) -> str:
    return event_time[:10] if event_time else "unknown"


def latest_by_reference(rows: list[dict]) -> dict[str, dict]:
    """reference -> its newest row by time (the version the worker keeps)."""
    latest: dict[str, dict] = {}
    for row in rows:
        ref = row.get("reference")
        if not ref:
            continue
        current = latest.get(ref)
        if current is None or (row.get("time") or "") >= (current.get("time") or ""):
            latest[ref] = row
    return latest


def repeated_references(rows: list[dict]) -> list[dict]:
    counts: Counter = Counter()
    texts: dict[str, set] = defaultdict(set)
    for row in rows:
        ref = row.get("reference")
        if ref:
            counts[ref] += 1
            texts[ref].add(row.get("event_summary") or "")
    return [
        {"reference": ref, "count": n, "distinct_texts": len(texts[ref])}
        for ref, n in sorted(counts.items())
        if n > 1
    ]




def funnel(rows: list[dict], ours: dict[str, dict]) -> dict[str, dict[str, int]]:
    """day -> how the source's approved reports went through our pipeline.
    A reference is placed on the day of its newest approved version."""
    keys = ("source_rows", "source_refs", "stored", "approved_here", "done", "failed",
            "skipped", "not_processed", "traffic", "counted")
    days: dict[str, dict[str, int]] = defaultdict(lambda: dict.fromkeys(keys, 0))
    for row in rows:
        days[day_of(row.get("time"))]["source_rows"] += 1
    for ref, row in latest_by_reference(rows).items():
        d = days[day_of(row.get("time"))]
        d["source_refs"] += 1
        item = ours.get(ref)
        if item is None:
            continue
        d["stored"] += 1
        if not item["approved"]:
            continue
        d["approved_here"] += 1
        status = item["status"]
        if status in ("done", "failed", "skipped"):
            d[status] += 1
        else:
            d["not_processed"] += 1
        if status == "done" and item["category"] == config.CATEGORY:
            d["traffic"] += 1
            if item["is_main"]:
                d["counted"] += 1
    return dict(sorted(days.items()))


def gaps(rows: list[dict], ours: dict[str, dict]) -> dict[str, list[dict]]:
    """kind -> the references behind it, each {reference, day, ...}, by reference."""
    out: dict[str, list[dict]] = {kind: [] for kind in GAP_KINDS}
    latest = latest_by_reference(rows)
    for ref, row in sorted(latest.items()):
        day = day_of(row.get("time"))
        item = ours.get(ref)
        if item is None:
            out["missing_here"].append({"reference": ref, "day": day})
            continue
        if not item["approved"]:
            out["not_approved_here"].append({"reference": ref, "day": day})
        if event_summary_hash(row.get("event_summary")) != item["summary_hash"]:
            out["text_differs"].append({"reference": ref, "day": day})
        if item["status"] == "done" and item["source_hash"] != item["summary_hash"]:
            out["not_reextracted"].append({"reference": ref, "day": day})
        if item["approved"] and item["status"] != "done":
            out["failed_or_unprocessed"].append(
                {"reference": ref, "day": day, "status": item["status"] or "not processed"}
            )
    for ref, item in sorted(ours.items()):
        if item["approved"] and ref not in latest:
            out["approved_here_not_at_source"].append(
                {"reference": ref, "day": day_of(item["event_time"])}
            )
    return out

