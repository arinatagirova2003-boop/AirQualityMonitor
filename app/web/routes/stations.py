"""CRUD for monitoring stations."""

from decimal import Decimal, InvalidOperation

from fastapi import APIRouter, Depends, Form, HTTPException, Request
from fastapi.responses import RedirectResponse
from sqlalchemy import exists, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.models.air_quality import AirQualityRecord
from app.models.station import MonitoringStation
from app.web.deps import all_stations, flash, get_db, templates

router = APIRouter(prefix="/stations")


def _redirect(msg: str) -> RedirectResponse:
    return RedirectResponse(f"/stations?msg={msg}", status_code=303)


def _get_station(db: Session, station_id: int) -> MonitoringStation:
    station = db.get(MonitoringStation, station_id)
    if station is None:
        raise HTTPException(status_code=404, detail="Станцію не знайдено")
    return station


def _validate(name: str, latitude: str, longitude: str):
    """Return (clean_values, errors)."""
    errors: dict[str, str] = {}
    name = name.strip()
    if not name:
        errors["name"] = "Вкажіть назву."
    elif len(name) > 255:
        errors["name"] = "Назва довша за 255 символів."

    coords: dict[str, Decimal] = {}
    for field, raw, limit in (
        ("latitude", latitude, 90),
        ("longitude", longitude, 180),
    ):
        try:
            value = Decimal(raw.strip().replace(",", "."))
        except InvalidOperation:
            errors[field] = "Введіть число."
            continue
        if not value.is_finite() or not -limit <= value <= limit:
            errors[field] = f"Значення має бути від -{limit} до {limit}."
            continue
        coords[field] = value.quantize(Decimal("0.00001"))

    return {"name": name, **coords}, errors


def _form(request: Request, station, values, errors, status_code=200):
    return templates.TemplateResponse(
        request,
        "stations/form.html",
        {
            "active_page": "stations",
            "station": station,
            "values": values,
            "errors": errors,
        },
        status_code=status_code,
    )


@router.get("", name="stations_index")
def index(request: Request, msg: str | None = None, db: Session = Depends(get_db)):
    stations = all_stations(db)
    with_data = set(
        db.scalars(
            select(MonitoringStation.id).where(
                exists().where(AirQualityRecord.station_id == MonitoringStation.id)
            )
        )
    )
    return templates.TemplateResponse(
        request,
        "stations/index.html",
        {
            "active_page": "stations",
            "stations": stations,
            "with_data": with_data,
            "flash": flash(msg),
        },
    )


@router.get("/create", name="stations_create")
def create_form(request: Request):
    return _form(request, None, {"is_active": True}, {})


@router.post("/create")
def create(
    request: Request,
    name: str = Form(""),
    latitude: str = Form(""),
    longitude: str = Form(""),
    is_active: bool = Form(False),
    db: Session = Depends(get_db),
):
    values, errors = _validate(name, latitude, longitude)
    if errors:
        raw = {"name": name, "latitude": latitude, "longitude": longitude,
               "is_active": is_active}
        return _form(request, None, raw, errors, status_code=422)

    db.add(MonitoringStation(**values, is_active=is_active))
    db.commit()
    return _redirect("station_created")


@router.get("/{station_id}/edit", name="stations_edit")
def edit_form(request: Request, station_id: int, db: Session = Depends(get_db)):
    station = _get_station(db, station_id)
    values = {
        "name": station.name,
        "latitude": station.latitude,
        "longitude": station.longitude,
        "is_active": station.is_active,
    }
    return _form(request, station, values, {})


@router.post("/{station_id}/edit")
def update(
    request: Request,
    station_id: int,
    name: str = Form(""),
    latitude: str = Form(""),
    longitude: str = Form(""),
    is_active: bool = Form(False),
    db: Session = Depends(get_db),
):
    station = _get_station(db, station_id)
    values, errors = _validate(name, latitude, longitude)
    if errors:
        raw = {"name": name, "latitude": latitude, "longitude": longitude,
               "is_active": is_active}
        return _form(request, station, raw, errors, status_code=422)

    for key, value in values.items():
        setattr(station, key, value)
    station.is_active = is_active
    db.commit()
    return _redirect("station_updated")


@router.post("/{station_id}/toggle", name="stations_toggle")
def toggle(station_id: int, db: Session = Depends(get_db)):
    station = _get_station(db, station_id)
    station.is_active = not station.is_active
    db.commit()
    return _redirect("station_toggled")


@router.post("/{station_id}/delete", name="stations_delete")
def delete(station_id: int, db: Session = Depends(get_db)):
    station = _get_station(db, station_id)
    db.delete(station)
    try:
        db.commit()
    except IntegrityError:
        # Foreign keys from records / summaries / incidents / subscriptions.
        db.rollback()
        return _redirect("station_in_use")
    return _redirect("station_deleted")
