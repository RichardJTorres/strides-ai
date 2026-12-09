"""CRUD operations for locally cached compressed Strava activity streams."""

import json
import logging
from datetime import datetime, timezone

from sqlalchemy.dialects.sqlite import insert as sqlite_insert
from sqlmodel import Session, select

from ..streams import (
    compress_streams,
    compute_best_efforts,
    decompress_streams,
    stream_sample_count,
)
from .models import ActivityStream

log = logging.getLogger(__name__)


def upsert(session: Session, activity_id: int, streams: dict[str, list]) -> None:
    """Persist compressed streams and derived best efforts for an activity.

    Empty dicts are ignored (manual activities have no stream row).
    """
    if not streams or stream_sample_count(streams) == 0:
        return

    blob = compress_streams(streams)
    keys = ",".join(sorted(k for k, v in streams.items() if isinstance(v, list) and v))
    samples = stream_sample_count(streams)
    efforts = compute_best_efforts(streams)
    efforts_json = json.dumps(efforts, separators=(",", ":")) if efforts else None
    fetched_at = datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M:%S")

    values = {
        "activity_id": activity_id,
        "streams_zlib": blob,
        "stream_keys": keys,
        "sample_count": samples,
        "best_efforts_json": efforts_json,
        "fetched_at": fetched_at,
    }
    stmt = sqlite_insert(ActivityStream).values(**values)
    stmt = stmt.on_conflict_do_update(
        index_elements=["activity_id"],
        set_={k: v for k, v in values.items() if k != "activity_id"},
    )
    session.execute(stmt)
    session.commit()


def get(session: Session, activity_id: int) -> dict[str, list] | None:
    """Return decompressed streams for an activity, or None if not cached."""
    row = session.get(ActivityStream, activity_id)
    if row is None:
        return None
    try:
        return decompress_streams(row.streams_zlib)
    except Exception:
        log.warning("corrupted stream blob for activity %s; treating as cache miss", activity_id)
        return None


def has_streams(session: Session, activity_id: int) -> bool:
    """Cheap existence check without loading or decompressing the blob."""
    stmt = select(ActivityStream.activity_id).where(ActivityStream.activity_id == activity_id)
    return session.execute(stmt).scalar() is not None


def get_cached_ids(session: Session) -> set[int]:
    """Return the set of activity IDs that have cached streams."""
    return set(session.execute(select(ActivityStream.activity_id)).scalars().all())


def get_all_best_efforts(session: Session) -> dict[int, dict[str, float]]:
    """Return `{activity_id: {distance_key: seconds}}` without decompressing stream blobs."""
    stmt = select(ActivityStream.activity_id, ActivityStream.best_efforts_json).where(
        ActivityStream.best_efforts_json.is_not(None)
    )
    out: dict[int, dict[str, float]] = {}
    for activity_id, raw in session.execute(stmt).all():
        try:
            parsed = json.loads(raw)
        except (TypeError, ValueError):
            continue
        if isinstance(parsed, dict) and parsed:
            out[activity_id] = {
                str(k): float(v) for k, v in parsed.items() if isinstance(v, (int, float))
            }
    return out


def delete(session: Session, activity_id: int) -> None:
    """Remove cached streams for an activity, if present."""
    row = session.get(ActivityStream, activity_id)
    if row is not None:
        session.delete(row)
        session.commit()
