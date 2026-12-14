from datetime import datetime, timedelta, timezone
from pathlib import Path
import smtplib
from email.mime.multipart import MIMEMultipart
from email.mime.text import MIMEText
import os

from mako.lookup import TemplateLookup
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.database import SessionLocal
from app.models.incident import PollutionIncident
from app.models.notification_queue import NotificationQueueItem
from app.models.subscription import UserStationSubscription
from app.models.user import User

TEMPLATES_DIR = Path(__file__).resolve().parent.parent / "templates"
lookup = TemplateLookup(directories=[str(TEMPLATES_DIR)], input_encoding="utf-8")

DEFAULT_MAX_ITER = int(os.getenv("EMAIL_MAX_ITER", "5"))
RETRY_DELAY_MINUTES = int(os.getenv("EMAIL_RETRY_MINUTES", "10"))


def is_dangerous_incident(incident: PollutionIncident) -> bool:
    return incident.pollutant == "smog" or incident.measured_value >= incident.threshold_value


def enqueue_incident_notifications(
    session: Session,
    incident: PollutionIncident,
    max_iter: int = DEFAULT_MAX_ITER,
) -> int:
    if not is_dangerous_incident(incident):
        return 0

    subscribers = session.execute(
        select(User)
        .join(UserStationSubscription, UserStationSubscription.user_id == User.id)
        .where(
            UserStationSubscription.station_id == incident.station_id,
            UserStationSubscription.email_enabled.is_(True),
        )
    ).scalars().all()

    template = lookup.get_template("incident_alert.html.mako")
    now = datetime.now(timezone.utc)
    enqueued = 0

    for user in subscribers:
        already_queued = session.scalar(
            select(NotificationQueueItem.id).where(
                NotificationQueueItem.incident_id == incident.id,
                NotificationQueueItem.recipient_email == user.email,
            )
        )
        if already_queued is not None:
            continue

        html_body = template.render(user=user, incident=incident)
        item = NotificationQueueItem(
            incident_id=incident.id,
            recipient_email=user.email,
            subject=f"[AirQualityMonitor] Небезпечний інцидент: {incident.pollutant} (станція #{incident.station_id})",
            body=html_body,
            attempts=0,
            max_iter=max_iter,
            next_attempt_at=now,
            status="pending",
        )
        session.add(item)
        enqueued += 1

    return enqueued


def send_via_smtp(item: NotificationQueueItem) -> None:
    smtp_host = os.environ["SMTP_HOST"]          # например, smtp.gmail.com
    smtp_port = int(os.getenv("SMTP_PORT", "587"))
    smtp_user = os.environ["SMTP_USER"]          # ваш email
    smtp_password = os.environ["SMTP_PASSWORD"]  # App Password для Gmail
    mail_from = os.getenv("MAIL_FROM", smtp_user)

    msg = MIMEMultipart("alternative")
    msg["Subject"] = item.subject
    msg["From"] = mail_from
    msg["To"] = item.recipient_email
    msg.attach(MIMEText(item.body, "html", "utf-8"))

    with smtplib.SMTP(smtp_host, smtp_port, timeout=15) as server:
        server.ehlo()
        server.starttls()
        server.ehlo()
        server.login(smtp_user, smtp_password)
        server.sendmail(mail_from, [item.recipient_email], msg.as_string())


def process_next_queued_email(session: Session) -> bool:
    now = datetime.now(timezone.utc)

    item = session.scalar(
        select(NotificationQueueItem)
        .where(
            NotificationQueueItem.status == "pending",
            NotificationQueueItem.attempts < NotificationQueueItem.max_iter,
            NotificationQueueItem.next_attempt_at <= now,
        )
        .order_by(NotificationQueueItem.next_attempt_at, NotificationQueueItem.id)
        .with_for_update(skip_locked=True)
        .limit(1)
    )

    if item is None:
        return False

    try:
        send_via_smtp(item)
        item.status = "sent"
        item.sent_at = datetime.now(timezone.utc)
        item.last_error = None
    except Exception as exc:
        item.attempts += 1
        item.last_error = str(exc)[:2000]
        if item.attempts >= item.max_iter:
            item.status = "failed"
        else:
            item.next_attempt_at = datetime.now(timezone.utc) + timedelta(minutes=RETRY_DELAY_MINUTES)

    return True


def run_queue_tick(batch_size: int = 10) -> int:
    sent_or_processed = 0
    with SessionLocal() as session:
        for _ in range(batch_size):
            handled = process_next_queued_email(session)
            if not handled:
                break
            sent_or_processed += 1
        session.commit()
    return sent_or_processed