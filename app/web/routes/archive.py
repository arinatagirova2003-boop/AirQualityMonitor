"""History of daily summaries (data produced by the rollup job)."""

from datetime import timedelta

from fastapi import APIRouter, Depends, Request
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models.daily_summary import DailyPollutionSummary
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

MAX_RANGE_DAYS = 366


@router.get("/archive", name="archive")
def archive(
    request: Request,
    station_id: int | None = Depends(optional_station_id),
    date_from: str | None = None,
    date_to: str | None = None,
    db: Session = Depends(get_db),
):
    errors = []
    end = aqi.parse_date(date_to) or aqi.today_local()
    start = aqi.parse_date(date_from) or end - timedelta(days=29)
    if start > end:
        errors.append("Дата «з» пізніша за дату «по» — їх поміняно місцями.")
        start, end = end, start
    if (end - start).days >= MAX_RANGE_DAYS:
        errors.append(f"Діапазон обмежено {MAX_RANGE_DAYS} днями.")
        start = end - timedelta(days=MAX_RANGE_DAYS - 1)

    query = (
        select(DailyPollutionSummary, MonitoringStation.name)
        .join(MonitoringStation, MonitoringStation.id == DailyPollutionSummary.station_id)
        .where(
            DailyPollutionSummary.summary_date >= start,
            DailyPollutionSummary.summary_date <= end,
        )
        .order_by(DailyPollutionSummary.summary_date.desc(), MonitoringStation.name)
    )
    if station_id:
        query = query.where(DailyPollutionSummary.station_id == station_id)

    thresholds = thresholds_by_pollutant(db)
    rows = []
    stats = {"days": 0, "warning": 0, "critical": 0}
    for summary, station_name in db.execute(query):
        flags = {
            "avg_pm2_5": aqi.exceedance(summary.avg_pm2_5, thresholds.get("pm2_5")),
            "max_pm2_5": aqi.exceedance(summary.max_pm2_5, thresholds.get("pm2_5")),
            "avg_pm10": aqi.exceedance(summary.avg_pm10, thresholds.get("pm10")),
            "max_pm10": aqi.exceedance(summary.max_pm10, thresholds.get("pm10")),
        }
        # A day "exceeds the norm" when the daily average crosses a threshold;
        # short peaks are visible in the max columns.
        worst = max(
            (flags["avg_pm2_5"], flags["avg_pm10"]),
            key=lambda f: {"": 0, "warning": 1, "critical": 2}[f],
        )
        stats["days"] += 1
        if worst:
            stats[worst] += 1
        rows.append({"s": summary, "station": station_name, "flags": flags, "worst": worst})

    # Trend chart: daily average PM2.5, one line per city, oldest day first.
    days = []
    day = start
    while day <= end:
        days.append(day)
        day += timedelta(days=1)
    per_station: dict[str, dict] = {}
    for row in rows:
        s = row["s"]
        per_station.setdefault(row["station"], {})[s.summary_date] = (
            float(s.avg_pm2_5) if s.avg_pm2_5 is not None else None
        )
    pm25 = thresholds.get("pm2_5")
    chart = {
        "labels": [d.strftime("%d.%m") for d in days],
        "series": [
            {"name": name, "values": [values.get(d) for d in days]}
            for name, values in sorted(per_station.items())
        ],
        "warning": float(pm25.warning_threshold) if pm25 else None,
        "critical": float(pm25.critical_threshold) if pm25 else None,
    }

    return templates.TemplateResponse(
        request,
        "archive.html",
        {
            "active_page": "archive",
            "stations": all_stations(db),
            "station_id": station_id,
            "date_from": start.isoformat(),
            "date_to": end.isoformat(),
            "rows": rows,
            "stats": stats,
            "thresholds": thresholds,
            "errors": errors,
            "chart": chart,
        },
    )
