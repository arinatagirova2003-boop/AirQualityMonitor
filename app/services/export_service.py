import csv
from datetime import date, datetime, time, timezone
from pathlib import Path

from mako.lookup import TemplateLookup
from sqlalchemy import select
from sqlalchemy.orm import Session
from xhtml2pdf import pisa  # или weasyprint, если установлен в системе

from app.database import SessionLocal
from app.models.daily_summary import DailyPollutionSummary
from app.models.export_job import ExportJob
from app.models.incident import PollutionIncident
from app.models.station import MonitoringStation

BASE_DIR = Path(__file__).resolve().parent.parent.parent
TEMPLATES_DIR = BASE_DIR / "app" / "templates"
FONTS_DIR = TEMPLATES_DIR / "fonts"
DEJAVU_FONT_PATH = FONTS_DIR / "DejaVuSans.ttf"
EXPORTS_DIR = BASE_DIR / "exports"
EXPORTS_DIR.mkdir(parents=True, exist_ok=True)

lookup = TemplateLookup(directories=[str(TEMPLATES_DIR)], input_encoding="utf-8")
font_file = Path(__file__).resolve().parent.parent / "templates" / "fonts" / "DejaVuSans.ttf"
font_uri = font_file.as_uri()

def enqueue_export(
    session: Session,
    station_id: int,
    date_from: date,
    date_to: date,
    report_format: str = "csv",
    user_id: int | None = None,
) -> ExportJob:
    fmt = report_format.lower().strip()
    if fmt not in {"csv", "pdf"}:
        raise ValueError("Unsupported report format. Expected 'csv' or 'pdf'.")
    if date_from > date_to:
        raise ValueError("date_from must be <= date_to")

    job = ExportJob(
        user_id=user_id,
        station_id=station_id,
        report_format=fmt,
        date_from=date_from,
        date_to=date_to,
        status="pending",
    )
    session.add(job)
    session.flush()
    return job


def _collect_report_data(session: Session, station_id: int, date_from: date, date_to: date) -> dict:
    station = session.get(MonitoringStation, station_id)
    if station is None:
        raise ValueError(f"Station {station_id} not found")

    summaries = session.scalars(
        select(DailyPollutionSummary)
        .where(
            DailyPollutionSummary.station_id == station_id,
            DailyPollutionSummary.summary_date >= date_from,
            DailyPollutionSummary.summary_date <= date_to,
        )
        .order_by(DailyPollutionSummary.summary_date)
    ).all()

    start_dt = datetime.combine(date_from, time.min, tzinfo=timezone.utc)
    end_dt = datetime.combine(date_to, time.max, tzinfo=timezone.utc)

    incidents = session.scalars(
        select(PollutionIncident)
        .where(
            PollutionIncident.station_id == station_id,
            PollutionIncident.detected_at >= start_dt,
            PollutionIncident.detected_at <= end_dt,
        )
        .order_by(PollutionIncident.detected_at)
    ).all()

    return {
        "station": station,
        "date_from": date_from,
        "date_to": date_to,
        "summaries": summaries,
        "incidents": incidents,
        "generated_at": datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M UTC"),
    }


def _build_csv(data: dict, target_path: Path) -> None:
    with target_path.open("w", encoding="utf-8-sig", newline="") as f:
        writer = csv.writer(f, delimiter=";")
        writer.writerow(["Station", data["station"].name, "Period", f"{data['date_from']}..{data['date_to']}"])
        writer.writerow([])
        writer.writerow([
            "summary_date", "avg_pm2_5", "max_pm2_5",
            "avg_pm10", "max_pm10", "worst_aqi", "hazard_level"
        ])
        for row in data["summaries"]:
            writer.writerow([
                row.summary_date,
                row.avg_pm2_5,
                row.max_pm2_5,
                row.avg_pm10,
                row.max_pm10,
                row.worst_aqi,
                row.hazard_level,
            ])

        writer.writerow([])
        writer.writerow(["Incidents"])
        writer.writerow(["pollutant", "measured_value", "threshold_value", "detected_at", "resolved_at"])
        for inc in data["incidents"]:
            writer.writerow([
                inc.pollutant,
                inc.measured_value,
                inc.threshold_value,
                inc.detected_at.isoformat(),
                inc.resolved_at.isoformat() if inc.resolved_at else "active",
            ])

                                                                               
def _build_pdf(data: dict, target_path: Path) -> None:
    template = lookup.get_template("city_report.html.mako")
    font_uri = DEJAVU_FONT_PATH.resolve().as_uri()
    html = template.render(**data, font_path=font_uri)
    with target_path.open("wb") as pdf_file:
        result = pisa.CreatePDF(html, dest=pdf_file, encoding="utf-8")
        if result.err:
            raise RuntimeError(f"PDF generation failed with code {result.err}")

def process_next_export_job(session: Session) -> bool:
    job = session.scalar(
        select(ExportJob)
        .where(
            ExportJob.status == "pending",
            ExportJob.attempts < ExportJob.max_iter,
        )
        .order_by(ExportJob.created_at, ExportJob.id)
        .with_for_update(skip_locked=True)
        .limit(1)
    )
    if job is None:
        return False

    job.status = "processing"
    session.flush()

    try:
        data = _collect_report_data(session, job.station_id, job.date_from, job.date_to)
        filename = f"report_job{job.id}_station{job.station_id}_{job.date_from}_{job.date_to}.{job.report_format}"
        target_path = EXPORTS_DIR / filename

        if job.report_format == "csv":
            _build_csv(data, target_path)
        else:
            _build_pdf(data, target_path)

        job.status = "completed"
        job.file_path = str(target_path.relative_to(BASE_DIR))
        job.completed_at = datetime.now(timezone.utc)
        job.error_message = None
    except Exception as exc:
        job.attempts += 1
        job.error_message = str(exc)[:2000]
        job.status = "failed" if job.attempts >= job.max_iter else "pending"

    return True


def run_export_tick() -> bool:
    with SessionLocal() as session:
        processed = process_next_export_job(session)
        session.commit()
        return processed