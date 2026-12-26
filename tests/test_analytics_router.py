"""Router tests for GET /api/analytics/{history,race}."""

import pytest
from fastapi import HTTPException
from sqlmodel import Session

from strides_ai import db
from strides_ai.api.routers.analytics import analytics_history, analytics_race
from strides_ai.db.engine import get_engine
from strides_ai.units import UnitSystem


def test_analytics_endpoints_happy_path_and_validation(tmp_db):
    db.upsert_activity(
        {
            "id": 101,
            "name": "Morning Run",
            "start_date_local": "2026-11-10T08:00:00Z",
            "distance": 10_000.0,
            "moving_time": 3600,
            "elapsed_time": 3700,
            "total_elevation_gain": 120.0,
            "average_heartrate": 140.0,
            "sport_type": "Run",
        }
    )
    db.set_setting("last_sync_at", "2026-12-12T22:00:00+00:00")

    with Session(get_engine()) as session:
        race = analytics_race(mode="hybrid", session=session, units=UnitSystem.IMPERIAL)
        assert race["selected_race"] is None
        assert race["coverage"].covered_through == "2026-12-12"

        hist = analytics_history(
            mode="hybrid", weeks=26, session=session, units=UnitSystem.IMPERIAL
        )
        assert hist["has_data"] is True
        assert len(hist["weeks"]) == 26
        assert hist["coverage"].covered_through == "2026-12-12"

        with pytest.raises(HTTPException) as bad_mode:
            analytics_history(mode="lifting", weeks=26, session=session, units=UnitSystem.METRIC)
        assert bad_mode.value.status_code == 400

        with pytest.raises(HTTPException) as bad_weeks:
            analytics_history(mode="hybrid", weeks=12, session=session, units=UnitSystem.METRIC)
        assert bad_weeks.value.status_code == 400
