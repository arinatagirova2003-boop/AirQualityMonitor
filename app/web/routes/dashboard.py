from datetime import timedelta

from fastapi import APIRouter, Depends, Request
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models.air_quality import AirQualityRecord
from app.models.incident import PollutionIncident
from app.models.station import MonitoringStation
from app.web import aqi
from app.web.deps import (
    all_stations,
    get_db,
    optional_station_id,
    templates,
    thresholds_by_pollutant,
)

router = APIRouter()


def _num(value):
    return float(value) if value is not None else None


def latest_per_station(db: Session) -> dict[int, AirQualityRecord]:
    """Newest record of every active station (PostgreSQL DISTINCT ON)."""
    query = (
        select(AirQualityRecord)
        .join(MonitoringStation, MonitoringStation.id == AirQualityRecord.station_id)
        .where(MonitoringStation.is_active.is_(True))
        .distinct(AirQualityRecord.station_id)
        .order_by(AirQualityRecord.station_id, AirQualityRecord.recorded_at.desc())
    )
    return {r.station_id: r for r in db.scalars(query)}


@router.get("/", name="dashboard")
def dashboard(
    request: Request,
    station_id: int | None = Depends(optional_station_id),
    db: Session = Depends(get_db),
):
    stations = all_stations(db, only_active=True)
    station = next((s for s in stations if s.id == station_id), None)
    if station is None and stations:
        station = stations[0]

    thresholds = thresholds_by_pollutant(db)
    latest_all = latest_per_station(db)
    latest = latest_all.get(station.id) if station else None
    records = []
    incidents = []

    if station is not None:
        if latest is not None:
            # 24 hours ending at the newest measurement, so the table is
            # not empty when the collector is a few hours behind.
            since = latest.recorded_at - timedelta(hours=23)
            records = list(
                db.scalars(
                    select(AirQualityRecord)
                    .where(
                        AirQualityRecord.station_id == station.id,
                        AirQualityRecord.recorded_at >= since,
                        AirQualityRecord.recorded_at <= latest.recorded_at,
                    )
                    .order_by(AirQualityRecord.recorded_at.desc())
                )
            )
        incidents = list(
            db.scalars(
                select(PollutionIncident)
                .where(
                    PollutionIncident.station_id == station.id,
                    PollutionIncident.resolved_at.is_(None),
                )
                .order_by(PollutionIncident.detected_at.desc())
            )
        )

    pm25 = thresholds.get("pm2_5")
    chart = {
        "labels": [aqi.fmt_dt(r.recorded_at, "%H:%M") for r in reversed(records)],
        "pm2_5": [_num(r.pm2_5) for r in reversed(records)],
        "aqi": [r.aqi for r in reversed(records)],
        "warning": _num(pm25.warning_threshold) if pm25 else None,
        "critical": _num(pm25.critical_threshold) if pm25 else None,
    }

    map_points = []
    for s in stations:
        rec = latest_all.get(s.id)
        map_points.append({
            "id": s.id,
            "name": s.name,
            "lat": float(s.latitude),
            "lon": float(s.longitude),
            "aqi": rec.aqi if rec else None,
            "level": aqi.aqi_level(rec.aqi if rec else None).key,
            "label": aqi.aqi_level(rec.aqi if rec else None).label,
            "pm2_5": _num(rec.pm2_5) if rec else None,
            "time": aqi.fmt_dt(rec.recorded_at) if rec else None,
            "current": station is not None and s.id == station.id,
        })

    return templates.TemplateResponse(
        request,
        "dashboard.html",
        {
            "active_page": "dashboard",
            "stations": stations,
            "station": station,
            "latest": latest,
            "records": records,
            "thresholds": thresholds,
            "incidents": incidents,
            "chart": chart,
            "map_points": map_points,
        },
    )
