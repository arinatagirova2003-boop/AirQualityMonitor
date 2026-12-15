"""Async report export (Role 6 queue + Role 7 UI)."""

from datetime import timedelta

from fastapi import APIRouter, Depends, Form, HTTPException, Request
from fastapi.responses import FileResponse, JSONResponse, RedirectResponse
from sqlalchemy.orm import Session

from app.models.export_job import ExportJob
from app.models.station import MonitoringStation
from app.services.export_service import BASE_DIR, enqueue_export
from app.web import aqi
from app.web.deps import get_db, templates

router = APIRouter(prefix="/exports")

MAX_RANGE_DAYS = 366
STATUS_LABELS = {
    "pending": "У черзі",
    "processing": "Генерується",
    "completed": "Готово",
    "failed": "Помилка",
}


def _parse_period(date_from: str | None, date_to: str | None) -> tuple:
    errors: list[str] = []
    end = aqi.parse_date(date_to) or aqi.today_local()
    start = aqi.parse_date(date_from) or end - timedelta(days=29)
    if start > end:
        errors.append("Дата «з» пізніша за дату «по» — їх поміняно місцями.")
        start, end = end, start
    if (end - start).days >= MAX_RANGE_DAYS:
        errors.append(f"Діапазон обмежено {MAX_RANGE_DAYS} днями.")
        start = end - timedelta(days=MAX_RANGE_DAYS - 1)
    return start, end, errors


def _job_or_404(db: Session, job_id: int) -> ExportJob:
    job = db.get(ExportJob, job_id)
    if job is None:
        raise HTTPException(status_code=404, detail="Завдання експорту не знайдено")
    return job


@router.post("", name="exports_create")
def create_export(
    station_id: int = Form(...),
    date_from: str = Form(""),
    date_to: str = Form(""),
    report_format: str = Form("csv"),
    db: Session = Depends(get_db),
):
    start, end, _errors = _parse_period(date_from or None, date_to or None)
    station = db.get(MonitoringStation, station_id)
    if station is None:
        raise HTTPException(status_code=404, detail="Станцію не знайдено")

    fmt = (report_format or "csv").lower().strip()
    if fmt not in {"csv", "pdf"}:
        raise HTTPException(status_code=422, detail="Формат має бути csv або pdf")

    try:
        job = enqueue_export(
            session=db,
            station_id=station_id,
            date_from=start,
            date_to=end,
            report_format=fmt,
            user_id=None,
        )
        db.commit()
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc

    return RedirectResponse(f"/exports/{job.id}", status_code=303)


@router.get("/{job_id}", name="exports_status")
def export_status(request: Request, job_id: int, db: Session = Depends(get_db)):
    job = _job_or_404(db, job_id)
    station = db.get(MonitoringStation, job.station_id)
    return templates.TemplateResponse(
        request,
        "export_jobs/status.html",
        {
            "active_page": "archive",
            "job": job,
            "station": station,
            "status_label": STATUS_LABELS.get(job.status, job.status),
            "poll": job.status in {"pending", "processing"},
        },
    )


@router.get("/{job_id}/status.json", name="exports_status_json")
def export_status_json(request: Request, job_id: int, db: Session = Depends(get_db)):
    job = _job_or_404(db, job_id)
    payload = {
        "id": job.id,
        "status": job.status,
        "status_label": STATUS_LABELS.get(job.status, job.status),
        "error_message": job.error_message,
        "download_url": (
            str(request.url_for("exports_download", job_id=job.id))
            if job.status == "completed" and job.file_path
            else None
        ),
    }
    return JSONResponse(payload)


@router.get("/{job_id}/download", name="exports_download")
def export_download(job_id: int, db: Session = Depends(get_db)):
    job = _job_or_404(db, job_id)
    if job.status != "completed" or not job.file_path:
        raise HTTPException(status_code=409, detail="Звіт ще не готовий")

    path = (BASE_DIR / job.file_path).resolve()
    try:
        path.relative_to(BASE_DIR.resolve())
    except ValueError as exc:
        raise HTTPException(status_code=400, detail="Некоректний шлях файлу") from exc
    if not path.is_file():
        raise HTTPException(status_code=404, detail="Файл звіту не знайдено")

    media = "text/csv" if job.report_format == "csv" else "application/pdf"
    return FileResponse(
        path,
        media_type=media,
        filename=path.name,
    )
