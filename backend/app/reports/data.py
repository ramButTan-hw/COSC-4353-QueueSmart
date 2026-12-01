"""Database reads for the reporting module. Every function returns plain dicts for app.reports.builders.

Visit history comes from participation_history, which keeps a row for every visit even after its service is
deleted. Dates filter on the time the person joined, the same rule the user-facing history uses.
"""
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.tables.activity import HistoryRecord
from app.tables.credentials import UserCredentials
from app.tables.profile import UserProfile
from app.tables.queue import QueueEntryTable, QueueTable
from app.tables.service import ServiceTable


def load_visits(session: Session, start: int | None = None, end: int | None = None,
                service_id: int | None = None, outcome: str | None = None) -> list[dict]:
    """Visits joined in [start, end) (milliseconds), newest first."""
    query = select(HistoryRecord).order_by(HistoryRecord.joined_at.desc(), HistoryRecord.sequence.desc())
    if start is not None:
        query = query.where(HistoryRecord.joined_at >= start)
    if end is not None:
        query = query.where(HistoryRecord.joined_at < end)
    if service_id is not None:
        query = query.where(HistoryRecord.service_id == service_id)
    if outcome is not None:
        query = query.where(HistoryRecord.outcome == outcome)
    return [{"id": row.id, "user_id": row.user_id, "service_id": row.service_id,
             "service_name": row.service_name, "joined_at": row.joined_at,
             "completed_at": row.completed_at, "outcome": row.outcome}
            for row in session.scalars(query)]


def load_users(session: Session) -> list[dict]:
    query = select(UserCredentials.id, UserCredentials.email, UserCredentials.role, UserProfile.full_name).join(
        UserProfile, UserProfile.user_id == UserCredentials.id)
    return [{"id": row.id, "name": row.full_name, "email": row.email, "role": row.role}
            for row in session.execute(query)]


def load_services(session: Session, service_id: int | None = None) -> list[dict]:
    query = select(ServiceTable).order_by(ServiceTable.id)
    if service_id is not None:
        query = query.where(ServiceTable.id == service_id)
    return [{"id": row.id, "name": row.name, "description": row.description, "duration": row.duration,
             "priority": row.priority, "open": row.is_open}
            for row in session.scalars(query)]


def load_waiting_now(session: Session) -> dict[int, int]:
    """People in each service's live queue right now (not limited by the report's dates)."""
    query = (select(QueueTable.service_id, func.count(QueueEntryTable.id))
             .select_from(QueueTable)
             .join(QueueEntryTable, QueueEntryTable.queue_id == QueueTable.id)
             .where(QueueEntryTable.status == "waiting")
             .group_by(QueueTable.service_id))
    return {service_id: count for service_id, count in session.execute(query)}


def service_name(session: Session, service_id: int) -> str | None:
    """The service's name, from the catalogue or (if it was deleted) from its history. None if unknown."""
    row = session.get(ServiceTable, service_id)
    if row is not None:
        return row.name
    return session.scalars(select(HistoryRecord.service_name).where(HistoryRecord.service_id == service_id)
                           .order_by(HistoryRecord.sequence.desc()).limit(1)).first()
