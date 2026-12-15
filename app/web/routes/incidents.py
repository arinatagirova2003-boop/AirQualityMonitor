"""Log of threshold exceedances (written by the incident engine)."""

import math
from datetime import datetime, timezone

from fastapi import APIRouter, Depends, Request
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.models.incident import PollutionIncident
from app.models.station import MonitoringStation
from app.web import aqi
from app.web.deps import all_stations, get_db, optional_station_id, templates

router = APIRouter()

PER_PAGE = 50


def _duration(start: datetime, end: datetime | None) -> str:
    end = end or datetime.now(timezone.utc)
    minutes = max(int((end - start).total_seconds() // 60), 0)
    hours, minutes = divmod(minutes, 60)
    days, hours = divmod(hours, 24)
    if days:
        return f"{days} д {hours} год"
    if hours:
        return f"{hours} год {minutes} хв"
    return f"{minutes} хв"


@router.get("/incidents", name="incidents")
def incidents(
    request: Request,
    station_id: int | None = Depends(optional_station_id),
    status: str = "all",
    date_from: str | None = None,
    date_to: str | None = None,
    page: int = 1,
    db: Session = Depends(get_db),
):
    conditions = []
    if station_id:
        conditions.append(PollutionIncident.station_id == station_id)
    if status == "active":
        conditions.append(PollutionIncident.resolved_at.is_(None))
    elif status == "resolved":
        conditions.append(PollutionIncident.resolved_at.is_not(None))
    else:
        status = "all"

    start = aqi.parse_date(date_from)
    end = aqi.parse_date(date_to)
    if start or end:
        begin_utc, end_utc = aqi.local_day_bounds_utc(start or end, end or start)
        if start:
            conditions.append(PollutionIncident.detected_at >= begin_utc)
        if end:
            conditions.append(PollutionIncident.detected_at < end_utc)

    total = db.scalar(
        select(func.count()).select_from(PollutionIncident).where(*conditions)
    )
    pages = max(math.ceil(total / PER_PAGE), 1)
    page = min(max(page, 1), pages)

    result = db.execute(
        select(PollutionIncident, MonitoringStation.name)
        .join(MonitoringStation, MonitoringStation.id == PollutionIncident.station_id)
        .where(*conditions)
        .order_by(PollutionIncident.detected_at.desc())
        .offset((page - 1) * PER_PAGE)
        .limit(PER_PAGE)
    )
    rows = [
        {
            "i": incident,
            "station": name,
            "duration": _duration(incident.detected_at, incident.resolved_at),
        }
        for incident, name in result
    ]

    filters = {
        "station_id": station_id or "",
        "status": status,
        "date_from": date_from or "",
        "date_to": date_to or "",
    }
    return templates.TemplateResponse(
        request,
        "incidents.html",
        {
            "active_page": "incidents",
            "stations": all_stations(db),
            "rows": rows,
            "total": total,
            "page": page,
            "pages": pages,
            "filters": filters,
        },
    )
