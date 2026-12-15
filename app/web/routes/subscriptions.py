"""Subscription cabinet.

The project has no authentication module yet, so a user is identified by
e-mail: the form finds or creates the row in `users` and upserts the
subscription. When login appears, replace the e-mail field with the
current user.
"""

import re
from urllib.parse import urlencode

from fastapi import APIRouter, Depends, Form, HTTPException, Request
from fastapi.responses import RedirectResponse
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models.station import MonitoringStation
from app.models.subscription import UserStationSubscription
from app.models.user import User
from app.web.deps import all_stations, flash, get_db, templates

router = APIRouter(prefix="/subscriptions")

EMAIL_RE = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")


def _redirect(email: str, msg: str) -> RedirectResponse:
    query = urlencode({"email": email, "msg": msg})
    return RedirectResponse(f"/subscriptions?{query}", status_code=303)


def _page(request, db, email, values, errors, msg=None, status_code=200):
    user = None
    subscriptions = []
    if email and EMAIL_RE.match(email):
        user = db.scalar(select(User).where(User.email == email))
    if user is not None:
        subscriptions = list(
            db.execute(
                select(UserStationSubscription, MonitoringStation.name)
                .join(MonitoringStation,
                      MonitoringStation.id == UserStationSubscription.station_id)
                .where(UserStationSubscription.user_id == user.id)
                .order_by(MonitoringStation.name)
            )
        )
    return templates.TemplateResponse(
        request,
        "subscriptions.html",
        {
            "active_page": "subscriptions",
            "stations": all_stations(db, only_active=True),
            "email": email or "",
            "user": user,
            "subscriptions": subscriptions,
            "values": values,
            "errors": errors,
            "flash": flash(msg),
        },
        status_code=status_code,
    )


@router.get("", name="subscriptions")
def index(
    request: Request,
    email: str | None = None,
    msg: str | None = None,
    db: Session = Depends(get_db),
):
    email = (email or "").strip().lower()
    values = {"email": email, "name": "", "station_id": None, "email_enabled": True}
    return _page(request, db, email, values, {}, msg)


@router.post("")
def subscribe(
    request: Request,
    email: str = Form(""),
    name: str = Form(""),
    station_id: int | None = Form(None),
    email_enabled: bool = Form(False),
    db: Session = Depends(get_db),
):
    email = email.strip().lower()
    name = name.strip()
    errors = {}
    if not EMAIL_RE.match(email) or len(email) > 255:
        errors["email"] = "Вкажіть коректну e-mail адресу."
    if len(name) > 255:
        errors["name"] = "Ім'я довше за 255 символів."
    station = db.get(MonitoringStation, station_id) if station_id else None
    if station is None or not station.is_active:
        errors["station_id"] = "Оберіть місто зі списку."

    if errors:
        values = {"email": email, "name": name, "station_id": station_id,
                  "email_enabled": email_enabled}
        return _page(request, db, email, values, errors, status_code=422)

    user = db.scalar(select(User).where(User.email == email))
    if user is None:
        user = User(email=email, name=name or email.split("@")[0])
        db.add(user)
        db.flush()
    elif name:
        user.name = name

    subscription = db.scalar(
        select(UserStationSubscription).where(
            UserStationSubscription.user_id == user.id,
            UserStationSubscription.station_id == station.id,
        )
    )
    if subscription is None:
        db.add(UserStationSubscription(
            user_id=user.id, station_id=station.id, email_enabled=email_enabled,
        ))
    else:
        subscription.email_enabled = email_enabled
    db.commit()
    return _redirect(email, "subscribed")


@router.post("/{subscription_id}/delete", name="subscriptions_delete")
def unsubscribe(
    subscription_id: int,
    email: str = Form(""),
    db: Session = Depends(get_db),
):
    email = email.strip().lower()
    subscription = db.get(UserStationSubscription, subscription_id)
    user = db.scalar(select(User).where(User.email == email)) if email else None
    # Only the owner (by e-mail) can remove a subscription.
    if subscription is None or user is None or subscription.user_id != user.id:
        raise HTTPException(status_code=404, detail="Підписку не знайдено")
    db.delete(subscription)
    db.commit()
    return _redirect(email, "unsubscribed")
