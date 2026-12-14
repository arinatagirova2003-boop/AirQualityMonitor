import argparse
from datetime import date, datetime, timedelta, timezone
from unittest.mock import patch

from sqlalchemy import select

from app.database import SessionLocal
from app.models.export_job import ExportJob
from app.models.incident import PollutionIncident
from app.models.notification_queue import NotificationQueueItem
from app.models.station import MonitoringStation
from app.models.subscription import UserStationSubscription
from app.models.user import User
from app.services.export_service import enqueue_export, run_export_tick
from app.services.incident_notification_hook import run_detection_and_enqueue
from app.services.notification_service import enqueue_incident_notifications, run_queue_tick


def ensure_test_data() -> tuple[int, int]:
    """Создаёт тестовую станцию, пользователя и подписку с включённым email, если их ещё нет."""
    with SessionLocal() as session:
        station = session.scalar(
            select(MonitoringStation).where(MonitoringStation.name == "Demo Kyiv Station")
        )
        if station is None:
            station = MonitoringStation(
                name="Demo Kyiv Station",
                latitude=50.45001,
                longitude=30.52333,
                is_active=True,
            )
            session.add(station)
            session.flush()

        user = session.scalar(
            select(User).where(User.email == "demo.subscriber@example.com")
        )
        if user is None:
            user = User(
                name="Тестовий Підписник",
                email="demo.subscriber@example.com",
            )
            session.add(user)
            session.flush()

        sub = session.scalar(
            select(UserStationSubscription).where(
                UserStationSubscription.user_id == user.id,
                UserStationSubscription.station_id == station.id,
            )
        )
        if sub is None:
            sub = UserStationSubscription(
                user_id=user.id,
                station_id=station.id,
                email_enabled=True,
            )
            session.add(sub)

        session.commit()
        return station.id, user.id


def demo_email_queue_and_retry(station_id: int, simulate_smtp_error: bool = True) -> None:
    """Демонстрирует постановку письма через Mako и работу ретрая (+10 минут, max_iter)."""
    print("\n--- 1. Демонстрация очереди уведомлений ---")
    with SessionLocal() as session:
        incident = PollutionIncident(
            station_id=station_id,
            pollutant="smog",
            measured_value="3.00",
            threshold_value="2.00",
            detected_at=datetime.now(timezone.utc),
            resolved_at=None,
        )
        session.add(incident)
        session.flush()

        enqueued = enqueue_incident_notifications(session, incident, max_iter=3)
        session.commit()
        print(f"Создан тестовый инцидент #{incident.id}, поставлено писем в очередь: {enqueued}")

    if simulate_smtp_error:
        with patch(
            "app.services.notification_service.send_via_smtp",
            side_effect=ConnectionError("Simulated SMTP timeout"),
        ):
            processed = run_queue_tick(batch_size=5)
            print(f"Тик с симуляцией ошибки SMTP: обработано записей = {processed}")
    else:
        processed = run_queue_tick(batch_size=5)
        print(f"Тик с реальной отправкой SMTP: обработано записей = {processed}")

    with SessionLocal() as session:
        items = session.scalars(
            select(NotificationQueueItem).order_by(NotificationQueueItem.id.desc()).limit(3)
        ).all()
        for item in items:
            print(
                f"Письмо id={item.id} -> {item.recipient_email}: "
                f"status={item.status}, attempts={item.attempts}/{item.max_iter}, "
                f"next_attempt_at={item.next_attempt_at.isoformat()}, last_error={item.last_error}"
            )


def demo_export_queue(station_id: int, user_id: int) -> None:
    """Демонстрирует постановку задач экспорта в CSV и PDF и их генерацию воркером."""
    print("\n--- 2. Демонстрация очереди экспорта (CSV + PDF) ---")
    today = date.today()
    date_from = today - timedelta(days=7)
    date_to = today

    with SessionLocal() as session:
        csv_job = enqueue_export(
            session=session,
            station_id=station_id,
            date_from=date_from,
            date_to=date_to,
            report_format="csv",
            user_id=user_id,
        )
        pdf_job = enqueue_export(
            session=session,
            station_id=station_id,
            date_from=date_from,
            date_to=date_to,
            report_format="pdf",
            user_id=user_id,
        )
        session.commit()
        job_ids = [csv_job.id, pdf_job.id]
        print(f"Поставлены задачи экспорта: CSV job_id={csv_job.id}, PDF job_id={pdf_job.id}")

    for _ in range(len(job_ids)):
        run_export_tick()

    with SessionLocal() as session:
        jobs = session.scalars(
            select(ExportJob).where(ExportJob.id.in_(job_ids)).order_by(ExportJob.id)
        ).all()
        for job in jobs:
            print(
                f"Задача id={job.id} ({job.report_format.upper()}): "
                f"status={job.status}, file_path={job.file_path}, error={job.error_message}"
            )


def demo_role5_hook(station_id: int) -> None:
    """Демонстрирует запуск детекции Роли 5 и постановку уведомлений по новым инцидентам."""
    print("\n--- 3. Демонстрация связки с Ролью 5 ---")
    result = run_detection_and_enqueue(station_ids=[station_id])
    print("Результат run_detection_and_enqueue:", result)


def main() -> None:
    parser = argparse.ArgumentParser(description="Демонстрация работы Роли 6 (уведомления и экспорт)")
    parser.add_argument(
        "--real-smtp",
        action="store_true",
        help="Использовать реальный SMTP вместо симуляции ошибки при проверке очереди писем",
    )
    args = parser.parse_args()

    station_id, user_id = ensure_test_data()
    demo_email_queue_and_retry(station_id=station_id, simulate_smtp_error=not args.real_smtp)
    demo_export_queue(station_id=station_id, user_id=user_id)
    demo_role5_hook(station_id=station_id)


if __name__ == "__main__":
    main()