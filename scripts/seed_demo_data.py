"""DEMO data for the web interface.

Fills the database with synthetic measurements so the UI can be shown
before the API client, rollup job and incident engine are ready.
NOT real data: do not run on a production database.

    python -m scripts.seed_demo_data
"""

import math
import random
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal

from sqlalchemy import func, select
from sqlalchemy.dialects.postgresql import insert

from app.database import SessionLocal
from app.models.daily_summary import DailyPollutionSummary
from app.models.incident import PollutionIncident
from app.models.station import MonitoringStation
from app.services.record_writer import save_records

HOURS = 72
SUMMARY_DAYS = 45


def d(value: float) -> Decimal:
    return Decimal(f"{max(value, 0):.2f}")


def eaqi_from_pm(pm2_5: float, pm10: float) -> int:
    # Rough approximation of EAQI from particles, good enough for a demo.
    return int(max(pm2_5 * 1.6, pm10 * 0.9))


def hazard(aqi: int) -> str:
    if aqi <= 40:
        return "good"
    if aqi <= 60:
        return "moderate"
    if aqi <= 100:
        return "unhealthy"
    return "hazardous"


def main():
    rng = random.Random(7)
    now = datetime.now(timezone.utc).replace(minute=0, second=0, microsecond=0)

    with SessionLocal() as session:
        stations = list(session.scalars(
            select(MonitoringStation).where(MonitoringStation.is_active.is_(True))
        ))
        if not stations:
            print("No active stations. Run scripts.seed_stations first.")
            return

        records = []
        for index, station in enumerate(stations):
            base = 8 + index * 4          # every city has its own background
            spike_at = rng.randint(6, 40)  # one smog episode in the last days
            for h in range(HOURS):
                t = now - timedelta(hours=h)
                daily = 6 * math.sin((t.hour - 8) / 24 * 2 * math.pi)
                spike = 55 * math.exp(-((h - spike_at) ** 2) / 8) if index % 2 == 0 else 0
                pm2_5 = base + daily + spike + rng.uniform(-2, 2)
                pm10 = pm2_5 * 1.7 + rng.uniform(0, 5)
                records.append({
                    "station_id": station.id,
                    "recorded_at": t,
                    "pm2_5": d(pm2_5),
                    "pm10": d(pm10),
                    "no2": d(15 + daily * 2 + rng.uniform(0, 10)),
                    "o3": d(55 - daily * 3 + rng.uniform(-5, 5)),
                    "co": d(180 + rng.uniform(-30, 60)),
                    "aqi": eaqi_from_pm(pm2_5, pm10),
                })
        save_records(records)

        summaries = []
        today = date.today()
        for index, station in enumerate(stations):
            for day in range(1, SUMMARY_DAYS + 1):
                avg25 = 8 + index * 4 + rng.uniform(-3, 8) + (30 if rng.random() < 0.08 else 0)
                max25 = avg25 * rng.uniform(1.3, 2.2)
                avg10 = avg25 * 1.7
                max10 = max25 * 1.8
                worst = eaqi_from_pm(max25, max10)
                summaries.append({
                    "station_id": station.id,
                    "summary_date": today - timedelta(days=day),
                    "avg_pm2_5": d(avg25), "max_pm2_5": d(max25),
                    "avg_pm10": d(avg10), "max_pm10": d(max10),
                    "worst_aqi": worst, "hazard_level": hazard(worst),
                })
        stmt = insert(DailyPollutionSummary).values(summaries)
        stmt = stmt.on_conflict_do_update(
            index_elements=["station_id", "summary_date"],
            set_={c: stmt.excluded[c] for c in (
                "avg_pm2_5", "max_pm2_5", "avg_pm10", "max_pm10",
                "worst_aqi", "hazard_level")} | {"updated_at": func.now()},
        )
        session.execute(stmt)

        if not session.scalar(select(func.count()).select_from(PollutionIncident)):
            for index, station in enumerate(stations[:3]):
                start = now - timedelta(hours=rng.randint(3, 60))
                session.add(PollutionIncident(
                    station_id=station.id, pollutant="pm2_5",
                    measured_value=d(rng.uniform(55, 80)), threshold_value=Decimal("50.00"),
                    detected_at=start,
                    resolved_at=None if index == 0 else start + timedelta(hours=rng.randint(2, 6)),
                ))
                session.add(PollutionIncident(
                    station_id=station.id, pollutant="pm10",
                    measured_value=d(rng.uniform(105, 140)), threshold_value=Decimal("100.00"),
                    detected_at=start - timedelta(days=rng.randint(5, 20)),
                    resolved_at=start - timedelta(days=4),
                ))
        session.commit()

    print(f"DEMO: {len(records)} hourly records, {len(summaries)} daily summaries.")


if __name__ == "__main__":
    main()
