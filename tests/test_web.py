"""Tests for the web interface.

Pure helpers run anywhere; route tests need the PostgreSQL from
docker-compose with migrations applied (they are skipped otherwise).
"""

import uuid
from datetime import date, datetime, timezone
from decimal import Decimal
from types import SimpleNamespace

import pytest

from app.web import aqi


# ---------- helpers ----------

@pytest.mark.parametrize("value, key", [
    (None, "unknown"), (0, "good"), (40, "good"), (41, "moderate"),
    (60, "moderate"), (61, "bad"), (250, "bad"),
])
def test_aqi_level(value, key):
    assert aqi.aqi_level(value).key == key


def test_exceedance():
    t = SimpleNamespace(warning_threshold=Decimal("25"), critical_threshold=Decimal("50"))
    assert aqi.exceedance(Decimal("10"), t) == ""
    assert aqi.exceedance(Decimal("25"), t) == "warning"
    assert aqi.exceedance(Decimal("50"), t) == "critical"
    assert aqi.exceedance(None, t) == ""
    assert aqi.exceedance(Decimal("99"), None) == ""


def test_local_time_conversion():
    # 22:00 UTC in winter is midnight in Kyiv (UTC+2)
    assert aqi.fmt_dt(datetime(2026, 12, 1, 22, 0, tzinfo=timezone.utc)) == "02.12.2026 00:00"
    begin, end = aqi.local_day_bounds_utc(date(2026, 12, 2), date(2026, 12, 2))
    assert begin == datetime(2026, 12, 1, 22, 0, tzinfo=timezone.utc)
    assert (end - begin).total_seconds() == 24 * 3600


def test_city_slug():
    from app.web.deps import city_slug
    assert city_slug("Kyiv") == "kyiv"
    assert city_slug("Kryvyi Rih") == "kryvyi-rih"


def test_parse_date():
    assert aqi.parse_date("2026-12-01") == date(2026, 12, 1)
    assert aqi.parse_date("bad") is None
    assert aqi.parse_date("") is None


# ---------- routes ----------

@pytest.fixture(scope="module")
def client():
    try:
        from sqlalchemy import text
        from app.database import engine
        with engine.connect() as conn:
            conn.execute(text("SELECT 1 FROM monitoring_stations LIMIT 1"))
    except Exception as exc:  # no DB / no migrations
        pytest.skip(f"database is not available: {exc}")

    from fastapi.testclient import TestClient
    from app.web.main import app
    return TestClient(app)


@pytest.mark.parametrize("url", [
    "/", "/archive", "/incidents", "/stations", "/stations/create", "/subscriptions",
    "/archive?date_from=2026-12-10&date_to=2026-11-01",
    "/archive?station_id=",
    "/incidents?station_id=&status=all",
    "/incidents?status=active&date_from=2026-01-01&page=999",
])
def test_pages_render(client, url):
    response = client.get(url)
    assert response.status_code == 200
    assert "<html" in response.text


def test_unknown_station_is_404(client):
    assert client.get("/stations/987654321/edit").status_code == 404


def test_station_crud(client):
    from sqlalchemy import select
    from app.database import SessionLocal
    from app.models.station import MonitoringStation

    name = f"Тест-{uuid.uuid4().hex[:6]} Кам'янське"

    bad = client.post("/stations/create", data={"name": "", "latitude": "95", "longitude": "abc"})
    assert bad.status_code == 422
    assert "Вкажіть назву" in bad.text

    ok = client.post(
        "/stations/create",
        data={"name": name, "latitude": "48,5", "longitude": "34.6", "is_active": "true"},
        follow_redirects=False,
    )
    assert ok.status_code == 303

    with SessionLocal() as db:
        station = db.scalar(select(MonitoringStation).where(MonitoringStation.name == name))
        assert station is not None
        assert station.latitude == Decimal("48.50000")
        station_id = station.id

    client.post(f"/stations/{station_id}/edit",
                data={"name": name + " 2", "latitude": "48.5", "longitude": "34.6"})
    client.post(f"/stations/{station_id}/toggle")
    with SessionLocal() as db:
        station = db.get(MonitoringStation, station_id)
        assert station.name == name + " 2"
        assert station.is_active is True  # edit switched it off, toggle back on

    page = client.get("/stations")
    assert "Кам&#39;янське" in page.text

    client.post(f"/stations/{station_id}/delete")
    with SessionLocal() as db:
        assert db.get(MonitoringStation, station_id) is None


def test_subscription_flow(client):
    from sqlalchemy import delete, select
    from app.database import SessionLocal
    from app.models.station import MonitoringStation
    from app.models.subscription import UserStationSubscription
    from app.models.user import User

    with SessionLocal() as db:
        station_id = db.scalar(
            select(MonitoringStation.id).where(MonitoringStation.is_active.is_(True)).limit(1)
        )
    if station_id is None:
        pytest.skip("no active stations")

    email = f"test-{uuid.uuid4().hex[:8]}@example.com"

    bad = client.post("/subscriptions", data={"email": "nope", "station_id": ""})
    assert bad.status_code == 422

    client.post("/subscriptions",
                data={"email": email.upper(), "station_id": station_id, "email_enabled": "true"})
    client.post("/subscriptions", data={"email": email, "station_id": station_id})

    with SessionLocal() as db:
        user = db.scalar(select(User).where(User.email == email))
        subs = list(db.scalars(select(UserStationSubscription)
                               .where(UserStationSubscription.user_id == user.id)))
        assert len(subs) == 1                # upsert, not a duplicate
        assert subs[0].email_enabled is False  # second save unticked the box
        sub_id, user_id = subs[0].id, user.id

    # someone else's e-mail cannot delete it
    assert client.post(f"/subscriptions/{sub_id}/delete",
                       data={"email": "other@example.com"}).status_code == 404
    client.post(f"/subscriptions/{sub_id}/delete", data={"email": email})

    with SessionLocal() as db:
        assert db.get(UserStationSubscription, sub_id) is None
        db.execute(delete(User).where(User.id == user_id))
        db.commit()


def test_export_enqueue_and_status(client):
    from sqlalchemy import select
    from app.database import SessionLocal
    from app.models.export_job import ExportJob
    from app.models.station import MonitoringStation
    from app.services.export_service import process_next_export_job

    with SessionLocal() as db:
        station_id = db.scalar(
            select(MonitoringStation.id).where(MonitoringStation.is_active.is_(True)).limit(1)
        )
    if station_id is None:
        pytest.skip("no active stations")

    created = client.post(
        "/exports",
        data={
            "station_id": station_id,
            "date_from": "2026-12-01",
            "date_to": "2026-12-12",
            "report_format": "csv",
        },
        follow_redirects=False,
    )
    assert created.status_code == 303
    assert created.headers["location"].startswith("/exports/")
    job_id = int(created.headers["location"].rsplit("/", 1)[-1])

    status_page = client.get(f"/exports/{job_id}")
    assert status_page.status_code == 200
    assert f"Звіт #{job_id}" in status_page.text

    pending = client.get(f"/exports/{job_id}/status.json")
    assert pending.status_code == 200
    assert pending.json()["status"] == "pending"
    assert client.get(f"/exports/{job_id}/download").status_code == 409

    # The queue may already hold older pending jobs (earlier runs, demo data):
    # process them in order until ours is done.
    for _ in range(50):
        with SessionLocal() as db:
            assert process_next_export_job(db) is True
            db.commit()
            if db.get(ExportJob, job_id).status != "pending":
                break

    done = client.get(f"/exports/{job_id}/status.json")
    assert done.status_code == 200
    body = done.json()
    assert body["status"] == "completed"
    assert body["download_url"]

    download = client.get(f"/exports/{job_id}/download")
    assert download.status_code == 200
    assert "text/csv" in download.headers.get("content-type", "")

    with SessionLocal() as db:
        job = db.get(ExportJob, job_id)
        assert job is not None
        assert job.status == "completed"
