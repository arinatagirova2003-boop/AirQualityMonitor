from datetime import datetime, timezone
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.database import SessionLocal
from app.models.incident import PollutionIncident
from app.services.incident_service import detect_incidents
from app.services.notification_service import enqueue_incident_notifications, is_dangerous_incident


def enqueue_notifications_for_incidents_since(
    session: Session,
    since_dt: datetime,
    station_ids: list[int] | None = None,
) -> int:
    stmt = select(PollutionIncident).where(
        PollutionIncident.created_at >= since_dt,
        PollutionIncident.resolved_at.is_(None),
    )
    if station_ids:
        stmt = stmt.where(PollutionIncident.station_id.in_(station_ids))

    incidents = session.scalars(stmt.order_by(PollutionIncident.id)).all()
    total_enqueued = 0

    for inc in incidents:
        if is_dangerous_incident(inc):
            total_enqueued += enqueue_incident_notifications(session, inc)

    return total_enqueued


def run_detection_and_enqueue(station_ids: list[int] | None = None) -> dict:
    started_at = datetime.now(timezone.utc)
    stats = detect_incidents(station_ids=station_ids)

    enqueued_emails = 0
    with SessionLocal() as session:
        enqueued_emails = enqueue_notifications_for_incidents_since(
            session=session,
            since_dt=started_at,
            station_ids=station_ids,
        )
        session.commit()

    return {
        "incident_stats": stats,
        "enqueued_emails": enqueued_emails,
    }