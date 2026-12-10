"""CB04 deadline contract candidate; not connected to any writer or route.

An explicit offset on input proves an instant, not historical provenance.
The UTC-naive representation is portable across the two existing DB engines.
A verified origin must be established by a future authorized durable writer
or explicit historical confirmation. Never infer it from a naive DB value.
"""
from datetime import datetime, timezone
from typing import Literal
from zoneinfo import ZoneInfo
import re

DeadlineState = Literal["unverified", "not_applicable", "overdue", "due_today", "upcoming"]
UTC_ORIGIN = "explicit_utc_v1"
_ACTIVE = frozenset({"PRESCRIPTION", "SENT", "IN_PROGRESS", "TRY_IN"})
_TERMINAL = frozenset({"READY", "DELIVERED"})
_EXPLICIT = re.compile(
    r"[0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9]{2}:[0-9]{2}:[0-9]{2}"
    r"(?:\.[0-9]{1,6})?(?:Z|[+-][0-9]{2}:[0-9]{2})"
)


def normalize_explicit_deadline(value: str) -> datetime:
    """Return UTC-naive only for a valid explicit instant; never assume a zone."""
    if not isinstance(value, str) or not _EXPLICIT.fullmatch(value):
        raise ValueError("Explicit deadline offset required")
    if value.endswith("-00:00"):
        raise ValueError("Unknown offset")
    if not value.endswith("Z"):
        hours, minutes = int(value[-5:-3]), int(value[-2:])
        if hours > 14 or minutes > 59 or (hours == 14 and minutes):
            raise ValueError("Invalid civil offset")
    try:
        aware = datetime.fromisoformat(value.removesuffix("Z") + "+00:00" if value.endswith("Z") else value)
        return aware.astimezone(timezone.utc).replace(tzinfo=None)
    except (ValueError, OverflowError) as exc:
        raise ValueError("Invalid deadline instant") from exc


def classify_deadline(*, stored: datetime | None, origin: str | None,
                      status: str, now: datetime, cabinet_zone: ZoneInfo) -> DeadlineState:
    """Pure classification, no IO. The origin is trusted server metadata, never a client claim."""
    if not isinstance(now, datetime) or now.tzinfo is None or now.utcoffset() is None:
        raise ValueError("Aware clock required")
    if not isinstance(cabinet_zone, ZoneInfo):
        raise ValueError("Explicit cabinet timezone required")
    if status in _TERMINAL:
        return "not_applicable"
    if status not in _ACTIVE:
        raise ValueError("Unknown lab status")
    if origin != UTC_ORIGIN or not isinstance(stored, datetime) or stored.tzinfo is not None:
        return "unverified"
    instant = stored.replace(tzinfo=timezone.utc)
    if instant < now.astimezone(timezone.utc):
        return "overdue"
    if instant.astimezone(cabinet_zone).date() == now.astimezone(cabinet_zone).date():
        return "due_today"
    return "upcoming"
