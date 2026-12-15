import re
from collections.abc import Iterator
from pathlib import Path

from fastapi import HTTPException, Query
from fastapi.templating import Jinja2Templates
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.database import SessionLocal
from app.models.station import MonitoringStation
from app.models.threshold import ThresholdStandard
from app.web import aqi

TEMPLATES_DIR = Path(__file__).resolve().parent / "templates"
CITY_IMG_DIR = Path(__file__).resolve().parent / "static" / "img" / "cities"



def city_slug(name: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", name.lower()).strip("-")


def city_image(name: str | None) -> str | None:
    """Static path of the city photo, e.g. img/cities/kyiv.jpg, if it exists."""
    if not name:
        return None
    slug = city_slug(name)
    for ext in ("webp", "jpg", "jpeg", "png"):
        if (CITY_IMG_DIR / f"{slug}.{ext}").is_file():
            return f"img/cities/{slug}.{ext}"
    return None


templates = Jinja2Templates(directory=TEMPLATES_DIR)
templates.env.globals.update(
    city_image=city_image,
    level_note=aqi.level_note,
    aqi_level=aqi.aqi_level,
    hazard_level=aqi.hazard_level,
    exceedance=aqi.exceedance,
    pollutant_labels=aqi.POLLUTANT_LABELS,
)
templates.env.filters.update(
    dt=aqi.fmt_dt,
    num=aqi.fmt_num,
)

# Short status messages passed as ?msg=<code> after redirects
# (only known codes are shown, so user input is never echoed back).
MESSAGES = {
    "station_created": ("ok", "Станцію додано."),
    "station_updated": ("ok", "Станцію оновлено."),
    "station_deleted": ("ok", "Станцію видалено."),
    "station_toggled": ("ok", "Статус станції змінено."),
    "station_in_use": (
        "error",
        "Станцію не можна видалити: для неї вже є виміри або інциденти. "
        "Вимкніть її замість видалення.",
    ),
    "subscribed": ("ok", "Підписку збережено."),
    "unsubscribed": ("ok", "Підписку видалено."),
}


def get_db() -> Iterator[Session]:
    with SessionLocal() as session:
        yield session


def optional_station_id(
    station_id: str | None = Query(None),
) -> int | None:
    """Accept missing/empty station_id from «Усі міста» selects as None."""
    if station_id is None or station_id.strip() == "":
        return None
    try:
        return int(station_id)
    except ValueError as exc:
        raise HTTPException(
            status_code=422,
            detail="station_id має бути цілим числом",
        ) from exc


def all_stations(db: Session, only_active: bool = False) -> list[MonitoringStation]:
    query = select(MonitoringStation).order_by(MonitoringStation.name)
    if only_active:
        query = query.where(MonitoringStation.is_active.is_(True))
    return list(db.scalars(query))


def thresholds_by_pollutant(db: Session) -> dict[str, ThresholdStandard]:
    return {t.pollutant: t for t in db.scalars(select(ThresholdStandard))}


def flash(msg: str | None):
    return MESSAGES.get(msg or "")
