"""Source audit, database side: read-only queries over our tables."""

from sqlalchemy import or_
from sqlalchemy.orm import Session

from . import config, crud, models
from .crud import CATEGORY_EXPR
from .serialize import to_dashboard_event


def _in_period(event_time: str | None, start: str, end: str | None) -> bool:
    return bool(event_time) and event_time >= start and (not end or event_time < end)


def load_ours(db: Session, references, start: str, end: str | None) -> dict[str, dict]:
    """reference -> what we hold for it, for the given references plus every
    approved report here whose event time is in [start, end)."""
    references = list(references)
    in_period = models.RawEvent.event_time >= start
    if end:
        in_period = in_period & (models.RawEvent.event_time < end)
    wanted = models.RawEvent.approved.is_(True) & in_period
    if references:
        wanted = or_(models.RawEvent.reference.in_(references), wanted)
    query = (
        db.query(models.RawEvent, models.ProcessedEvent, CATEGORY_EXPR)
        .outerjoin(models.ProcessedEvent, models.ProcessedEvent.reference == models.RawEvent.reference)
        .filter(wanted)
    )
    ours = {}
    for raw, processed, category in query.all():
        ours[raw.reference] = {
            "reference": raw.reference,
            "approved": bool(raw.approved),
            "event_time": raw.event_time,
            "summary_hash": raw.summary_hash,
            "status": processed.status if processed else None,
            "source_hash": processed.source_hash if processed else None,
            "category": category if processed else None,
            "is_main": processed.is_main if processed else None,
            "group_ref": processed.group_ref if processed else None,
        }
    return ours


def load_main_rows(db: Session, start: str, end: str | None) -> list[dict]:
    """The traffic events the dashboard counts (same query as the dashboard), with
    event time in [start, end), as {event_time, region, data}."""
    rows = []
    for processed, raw in crud.list_done_with_raw(db, config.CATEGORY):
        if not _in_period(raw.event_time, start, end):
            continue
        event = to_dashboard_event(processed, raw)
        rows.append({"event_time": raw.event_time, "region": event["region"], "data": processed.data})
    rows.sort(key=lambda r: r["event_time"])
    return rows
