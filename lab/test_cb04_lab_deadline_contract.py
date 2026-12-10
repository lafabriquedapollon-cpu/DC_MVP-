"""Synthetic, pure deadline contract; no database, runtime, or real patient data."""
from datetime import datetime, timedelta, timezone
from zoneinfo import ZoneInfo

import pytest

from backend.services.bot.lab_deadline_contract_cb04 import (
    UTC_ORIGIN, classify_deadline, normalize_explicit_deadline,
)

ZONE = ZoneInfo("Africa/Casablanca")
NOW = datetime(2026, 12, 10, 11, 0, tzinfo=timezone.utc)
BASE = datetime(2026, 12, 10, 11, 0)


@pytest.mark.parametrize("value", [
    "2026-12-10T11:00:00Z", "2026-12-10T12:00:00+01:00",
    "2026-12-10T06:00:00-05:00", "2026-12-10T11:00:00.000000+00:00",
])
def test_equivalent_explicit_instants(value):
    assert normalize_explicit_deadline(value) == BASE


def test_same_wall_different_offset_not_same_instant():
    assert normalize_explicit_deadline("2026-12-10T11:00:00+01:00") == BASE - timedelta(hours=1)


@pytest.mark.parametrize("value", [
    None, 0, "", "2026-12-10", "2026-12-10T11:00:00",
    "2026-12-10T11:00:00-00:00", "2026-12-10T11:00:00+15:00",
    "2026-12-10T11:00:00+14:01", "2026-12-10T11:00:00+00:60",
    "2026-02-30T11:00:00Z", "2026-12-10T25:00:00Z",
    "2026-12-10T11:00:60Z", "2026-12-10T11:00:00Z ",
    "2026-12-10T11:00:00.1234567Z", "0001-01-01T00:00:00+01:00",
])
def test_reject_ambiguous_or_invalid_input(value):
    with pytest.raises(ValueError):
        normalize_explicit_deadline(value)


def classify(stored=BASE, origin=UTC_ORIGIN, status="SENT", now=NOW, zone=ZONE):
    return classify_deadline(stored=stored, origin=origin, status=status, now=now, cabinet_zone=zone)


@pytest.mark.parametrize("status", ["PRESCRIPTION", "SENT", "IN_PROGRESS", "TRY_IN"])
def test_active_statuses_and_exact_boundary(status):
    assert classify(BASE - timedelta(microseconds=1), status=status) == "overdue"
    assert classify(BASE, status=status) == "due_today"
    assert classify(BASE + timedelta(hours=1), status=status) == "due_today"
    assert classify(BASE + timedelta(days=1), status=status) == "upcoming"


@pytest.mark.parametrize("origin", [None, "", "legacy", "unknown", "UTC"])
def test_unverified_origin_never_creates_alert(origin):
    for stored in (BASE - timedelta(days=365), BASE, BASE + timedelta(days=365)):
        assert classify(stored, origin=origin) == "unverified"


@pytest.mark.parametrize("status", ["READY", "DELIVERED"])
def test_ready_delivered_never_overdue(status):
    assert classify(BASE - timedelta(days=365), status=status) == "not_applicable"
    assert classify(None, origin=None, status=status) == "not_applicable"


def test_bad_storage_fails_closed():
    assert classify(None) == "unverified"
    assert classify(BASE.replace(tzinfo=timezone.utc)) == "unverified"


def test_cabinet_day_boundary_not_utc_calendar_day():
    # Fixed IANA offset: the oracle must not assume a future political timezone rule.
    zone = ZoneInfo("Etc/GMT-1")
    now = datetime(2026, 12, 10, 22, 30, tzinfo=timezone.utc)
    assert zone.utcoffset(now) == timedelta(hours=1)
    assert classify(datetime(2026, 12, 10, 22, 59, 59, 999999), now=now, zone=zone) == "due_today"
    assert classify(datetime(2026, 12, 10, 23, 0), now=now, zone=zone) == "upcoming"


def test_casablanca_local_midnight_from_iana_rules():
    # The actual cabinet's civil midnight is defined in the configured IANA zone.
    midnight = datetime(2026, 12, 11, 0, 0, tzinfo=ZONE)
    boundary = midnight.astimezone(timezone.utc)
    now = boundary - timedelta(minutes=30)
    before = (boundary - timedelta(microseconds=1)).replace(tzinfo=None)
    after = boundary.replace(tzinfo=None)
    assert now.astimezone(ZONE).date().isoformat() == "2026-12-10"
    assert classify(before, now=now) == "due_today"
    assert classify(after, now=now) == "upcoming"


def test_clock_representation_does_not_change_result():
    assert classify(BASE, now=NOW.astimezone(ZONE)) == classify(BASE, now=NOW)


def test_timezone_transition_compares_instants_not_wall_clock():
    zone = ZoneInfo("Europe/Paris")
    # Repeated 02:30 local time: fold 0 = 00:30 UTC, fold 1 = 01:30 UTC.
    now = datetime(2026, 10, 25, 2, 30, tzinfo=zone, fold=1)
    assert classify(datetime(2026, 10, 25, 0, 30), now=now, zone=zone) == "overdue"
    assert classify(datetime(2026, 10, 25, 1, 30), now=now, zone=zone) == "due_today"


def test_unknown_status_and_naive_clock_and_missing_zone_fail():
    with pytest.raises(ValueError):
        classify(status="SYNTHETIC_INVALID")
    with pytest.raises(ValueError):
        classify(now=BASE)
    with pytest.raises(ValueError):
        classify(zone=None)
