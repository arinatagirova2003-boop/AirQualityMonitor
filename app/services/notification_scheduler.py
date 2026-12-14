import time
from app.services.notification_service import run_queue_tick


def run_notification_loop(interval_seconds: int = 20) -> None:
    while True:
        try:
            run_queue_tick(batch_size=10)
        except Exception as exc:
            print(f"[NotificationScheduler] Error: {exc}")
        time.sleep(interval_seconds)


if __name__ == "__main__":
    run_notification_loop()