"""Daily readiness CRUD operations."""

from datetime import datetime, timezone
from typing import Any

from sqlmodel import Session, select

from .models import DailyReadiness


def get(session: Session, day: str) -> DailyReadiness | None:
    """Return the readiness check-in for ISO date ``day``, or None."""
    return session.get(DailyReadiness, day)


def list_range(
    session: Session,
    start_date: str | None = None,
    end_date: str | None = None,
) -> list[DailyReadiness]:
    """Return readiness entries in ``[start_date, end_date]`` (inclusive), oldest first."""
    stmt = select(DailyReadiness).order_by(DailyReadiness.date.asc())
    if start_date is not None:
        stmt = stmt.where(DailyReadiness.date >= start_date)
    if end_date is not None:
        stmt = stmt.where(DailyReadiness.date <= end_date)
    return list(session.exec(stmt).all())


def upsert(session: Session, day: str, fields: dict[str, Any]) -> DailyReadiness:
    """Insert or update the readiness check-in for ``day``."""
    row = session.get(DailyReadiness, day)
    now = datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M:%S")
    if row is None:
        row = DailyReadiness(date=day, **fields, updated_at=now)
    else:
        for key, value in fields.items():
            setattr(row, key, value)
        row.updated_at = now
    session.add(row)
    session.commit()
    session.refresh(row)
    return row


def delete(session: Session, day: str) -> bool:
    """Delete the check-in for ``day``. Returns True if a row existed."""
    row = session.get(DailyReadiness, day)
    if row is None:
        return False
    session.delete(row)
    session.commit()
    return True
