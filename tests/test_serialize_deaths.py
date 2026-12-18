"""Road-event reports (closures, protests, works...) mention another report's death
without being the accident: the dashboard shows 0 deaths for them. Stored data is
not changed. Pure: runs without a database. Made-up data only."""

import copy
from types import SimpleNamespace

from app.serialize import counted_deaths, to_dashboard_event, to_version

INJURY = "حوادث المرور الناتجة عنها أضرار بدنية جرائم الجولان"
EVENTS = "أحداث تؤثر على سلامة حركة المرور والجولان ( أشغال، فيضان، مواد لزجة أو صلبة )"


def _data(sub, dead=1):
    return {"التصنيف": {"الصنف_الرئيسي": "أحداث مرورية", "الصنف_الفرعي": sub},
            "تفاصيل_الحادث": {"عدد_الوفيات": dead, "عدد_الإصابات": 0}}


def _pair(data):
    processed = SimpleNamespace(id=1, reference="R", data=data, status="done",
                                created_at=None, updated_at=None)
    raw = SimpleNamespace(reference="R", event_summary="نص", event_time="2026-11-13T20:30:00",
                          source="s", target="t", subject="sub", event_place=None)
    return processed, raw


def test_counted_deaths():
    assert counted_deaths(_data(INJURY, 2)) == 2
    assert counted_deaths(_data(EVENTS, 1)) == 0
    assert counted_deaths(None) == 0
    assert counted_deaths({"تفاصيل_الحادث": {"عدد_الوفيات": None}}) == 0


def test_dashboard_event_of_a_road_event_shows_no_death_and_keeps_stored_data():
    data = _data(EVENTS, 1)
    stored = copy.deepcopy(data)
    event = to_dashboard_event(*_pair(data))
    assert event["details"]["تفاصيل_الحادث"]["عدد_الوفيات"] == 0
    assert event["severity"] != "حرج"
    assert data == stored


def test_dashboard_event_of_an_accident_keeps_its_deaths():
    event = to_dashboard_event(*_pair(_data(INJURY, 1)))
    assert event["details"]["تفاصيل_الحادث"]["عدد_الوفيات"] == 1
    assert event["severity"] == "حرج"


def test_version_of_a_road_event_shows_no_death():
    assert to_version(*_pair(_data(EVENTS, 1)))["deaths"] == 0
