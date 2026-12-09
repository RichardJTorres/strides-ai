"""The activity list stays small enough for a slow link: no raw source payload, gzip on."""

from sqlmodel import Session

from strides_ai import db
from strides_ai.api.routers.activities import get_activities
from strides_ai.db.engine import get_engine
from strides_ai.units import UnitSystem


def test_activity_list_leaves_out_the_raw_payload(tmp_db, sample_activity):
    db.upsert_activity(sample_activity)
    with Session(get_engine()) as session:
        rows = get_activities(mode=None, session=session, units=UnitSystem.METRIC)
    assert rows and rows[0]["id"] == sample_activity["id"]
    assert "raw_json" not in rows[0]


def test_responses_are_gzipped():
    from fastapi.middleware.gzip import GZipMiddleware

    from strides_ai.api.app import app

    assert any(m.cls is GZipMiddleware for m in app.user_middleware)
