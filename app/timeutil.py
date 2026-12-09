from datetime import datetime, timezone
from functools import lru_cache
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError


@lru_cache(maxsize=8)
def zone(name: str):
    try:
        return ZoneInfo(name)
    except (ZoneInfoNotFoundError, ValueError):
        return timezone.utc


def format_datetime(value: datetime | None, zone_name: str) -> str:
    """Os instantes são guardados em UTC (sem fuso); mostra-os no fuso configurado."""
    if value is None:
        return ""
    local = value.replace(tzinfo=timezone.utc).astimezone(zone(zone_name))
    return local.strftime("%Y-%m-%d %H:%M")
