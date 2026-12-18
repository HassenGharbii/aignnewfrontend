"""Source audit, database side: read-only queries over our tables."""

from sqlalchemy import or_
from sqlalchemy.orm import Session

from . import config, crud, models
from .crud import CATEGORY_EXPR
from .serialize import counts_as_accident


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


def main_rows_from_dashboard(rows: list[dict], start: str, end: str | None) -> list[dict]:
    """The dashboard rows (already grouped, dated and filtered as shown) with
    event time in [start, end), as {event_time, region, data}, oldest first."""
    kept = [
        {"event_time": row["event_time"], "region": row.get("region"), "data": row.get("details")}
        for row in rows
        if _in_period(row.get("event_time"), start, end) and counts_as_accident(row)
    ]
    kept.sort(key=lambda r: r["event_time"])
    return kept


def load_main_rows(db: Session, start: str, end: str | None) -> list[dict]:
    """The traffic events the dashboard counts, built the same way as the
    dashboard (reports that are not accidents left out, events dated by their
    group's first report), with event time in [start, end)."""
    from .api import _dashboard_rows

    return main_rows_from_dashboard(_dashboard_rows(db, config.CATEGORY), start, end)
