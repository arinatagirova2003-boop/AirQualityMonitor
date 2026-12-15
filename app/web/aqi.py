"""Helpers for the web UI: AQI colour levels, threshold checks, time zones."""

from dataclasses import dataclass
from datetime import date, datetime, time, timedelta, timezone
from decimal import Decimal
from zoneinfo import ZoneInfo

# All measurements are stored in UTC; the UI shows Kyiv local time.
LOCAL_TZ = ZoneInfo("Europe/Kyiv")

# Pollutants that have rows in threshold_standards, with UI labels.
POLLUTANT_LABELS = {
    "pm2_5": "PM2.5",
    "pm10": "PM10",
    "no2": "NO₂",
    "o3": "O₃",
    "co": "CO",
}


@dataclass(frozen=True)
class AqiLevel:
    key: str    # css modifier: good / moderate / bad / unknown
    label: str  # text shown next to the colour badge


AQI_UNKNOWN = AqiLevel("unknown", "немає даних")
AQI_GOOD = AqiLevel("good", "добре")
AQI_MODERATE = AqiLevel("moderate", "помірно")
AQI_BAD = AqiLevel("bad", "небезпечно")


def aqi_level(aqi: int | None) -> AqiLevel:
    """Map European AQI to the three colours required by the task.

    EAQI bands: 0-20 good, 20-40 fair, 40-60 moderate, 60-80 poor,
    80-100 very poor, >100 extremely poor.
    Green = good + fair, yellow = moderate, red = poor and worse.
    """
    if aqi is None:
        return AQI_UNKNOWN
    if aqi <= 40:
        return AQI_GOOD
    if aqi <= 60:
        return AQI_MODERATE
    return AQI_BAD


LEVEL_NOTES = {
    "good": "Повітря чисте, можна гуляти й провітрювати.",
    "moderate": "Людям з астмою та дітям краще скоротити час надворі.",
    "bad": "Краще залишитися в приміщенні й зачинити вікна.",
    "unknown": "Даних поки немає.",
}


def level_note(aqi_value: int | None) -> str:
    return LEVEL_NOTES[aqi_level(aqi_value).key]


HAZARD_LEVELS = {
    "good": AqiLevel("good", "добре"),
    "moderate": AqiLevel("moderate", "помірно"),
    "unhealthy": AqiLevel("bad", "шкідливо"),
    "hazardous": AqiLevel("hazardous", "небезпечно"),
}


def hazard_level(value: str | None) -> AqiLevel:
    return HAZARD_LEVELS.get(value or "", AQI_UNKNOWN)


def exceedance(value: Decimal | None, threshold) -> str:
    """Return 'critical', 'warning' or '' for a value and a ThresholdStandard."""
    if value is None or threshold is None:
        return ""
    if value >= threshold.critical_threshold:
        return "critical"
    if value >= threshold.warning_threshold:
        return "warning"
    return ""


def to_local(value: datetime | None) -> datetime | None:
    if value is None:
        return None
    if value.tzinfo is None:
        value = value.replace(tzinfo=timezone.utc)
    return value.astimezone(LOCAL_TZ)


def fmt_dt(value: datetime | None, pattern: str = "%d.%m.%Y %H:%M") -> str:
    local = to_local(value)
    return local.strftime(pattern) if local else "—"


def fmt_num(value) -> str:
    if value is None:
        return "—"
    return f"{value:.2f}" if isinstance(value, (Decimal, float)) else str(value)


def local_day_bounds_utc(start: date, end: date) -> tuple[datetime, datetime]:
    """[start 00:00, end+1 00:00) in Kyiv time, converted to UTC."""
    begin = datetime.combine(start, time.min, tzinfo=LOCAL_TZ)
    finish = datetime.combine(end + timedelta(days=1), time.min, tzinfo=LOCAL_TZ)
    return begin.astimezone(timezone.utc), finish.astimezone(timezone.utc)


def parse_date(value: str | None) -> date | None:
    if not value:
        return None
    try:
        return date.fromisoformat(value)
    except ValueError:
        return None


def today_local() -> date:
    return datetime.now(LOCAL_TZ).date()
