import logging
import os
import signal
import time

from app.services.export_service import run_export_tick
from app.services.notification_service import run_queue_tick

logging.basicConfig(
    level=os.getenv("LOG_LEVEL", "INFO"),
    format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
)
logger = logging.getLogger("role6_scheduler")

DEFAULT_INTERVAL = int(os.getenv("ROLE6_SCHEDULER_INTERVAL", "15"))
DEFAULT_EMAIL_BATCH = int(os.getenv("ROLE6_EMAIL_BATCH_SIZE", "10"))

_running = True


def _handle_stop(signum, frame) -> None:
    global _running
    logger.info("Получен сигнал %s, завершаем цикл планировщика...", signum)
    _running = False


def run_scheduler(
    interval_seconds: int = DEFAULT_INTERVAL,
    email_batch_size: int = DEFAULT_EMAIL_BATCH,
) -> None:
    signal.signal(signal.SIGINT, _handle_stop)
    signal.signal(signal.SIGTERM, _handle_stop)

    logger.info(
        "Запущен единый планировщик Роли 6 (интервал=%s сек, размер пачки писем=%s)",
        interval_seconds,
        email_batch_size,
    )

    while _running:
        try:
            emails_processed = run_queue_tick(batch_size=email_batch_size)
            export_processed = run_export_tick()

            if emails_processed or export_processed:
                logger.info(
                    "Тик выполнен: обработано писем=%s, задач экспорта=%s",
                    emails_processed,
                    export_processed,
                )
        except Exception as exc:
            logger.exception("Ошибка на итерации планировщика Роли 6: %s", exc)

        # Спим дробно, чтобы быстрее реагировать на остановку
        slept = 0.0
        while _running and slept < interval_seconds:
            step = min(0.5, interval_seconds - slept)
            time.sleep(step)
            slept += step

    logger.info("Планировщик Роли 6 остановлен.")


if __name__ == "__main__":
    run_scheduler()