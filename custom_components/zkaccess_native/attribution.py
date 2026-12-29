"""Who a refused credential probably belongs to, and the share of failed fingerprint readings.

A reader does not say whose finger it failed to recognise. People try again at once: a refusal
followed within a few seconds, on the same door of the same reader, by an accepted access is
attributed to the person let in. It is a guess, shown as such: it is only computed when the
history is read, never stored, put on the event bus or used to decide anything.
"""
from __future__ import annotations

from datetime import datetime, timedelta
from typing import Any, Iterable, Optional

from homeassistant.util import dt as dt_util

from .const import HISTORY_SIZE, RESULT_ACTION, RESULT_DENIED, RESULT_GRANTED

#: Longest time between a refusal and the accepted access it is attributed to.
PROBABLE_WINDOW = timedelta(seconds=15)
#: Period covered by the fingerprint failure rate.
STATS_PERIOD = timedelta(days=7)
#: Event code "unregistered fingerprint": a finger the reader did not recognise.
FINGER_NOT_RECOGNISED = 34


def _when(ev: dict[str, Any]) -> Optional[datetime]:
    """Time of an event. Devices give local times without a zone, phones a zone."""
    when = dt_util.parse_datetime(ev.get("time") or "")
    if when is None:
        return None
    return when if when.tzinfo else when.replace(tzinfo=dt_util.get_default_time_zone())


def with_probable(history: Iterable[dict[str, Any]]) -> list[dict[str, Any]]:
    """The events of one reader (oldest first); the refusals of nobody known get
    ``probable_person`` / ``probable_name`` when an accepted access follows closely."""
    out: list[dict[str, Any]] = []
    accepted: dict[Any, tuple[datetime, dict[str, Any]]] = {}      # door -> next accepted access
    for ev in reversed(list(history)):
        when = _when(ev)
        if when is not None and ev.get("person"):
            if ev.get("result") in (RESULT_GRANTED, RESULT_ACTION):
                accepted[ev.get("door")] = (when, ev)
        elif when is not None and ev.get("result") == RESULT_DENIED and ev.get("door") in accepted:
            then, by = accepted[ev.get("door")]
            if timedelta(0) <= then - when <= PROBABLE_WINDOW:
                ev = {**ev, "probable_person": by["person"], "probable_name": by.get("person_name")}
        out.append(ev)
    out.reverse()
    return out


def finger_stats(history: list[dict[str, Any]], now: datetime) -> dict[str, Any]:
    """Fingers presented to one reader over the last :data:`STATS_PERIOD`: how many, how many not
    recognised, in all and per person (failures through the attribution above)."""
    start = now - STATS_PERIOD
    total = failed = unattributed = 0
    persons: dict[int, dict[str, Any]] = {}
    for ev in with_probable(history):
        when = _when(ev)
        if when is None or when < start or ev.get("method") != "fingerprint":
            continue
        failure = ev.get("event") == FINGER_NOT_RECOGNISED
        num = ev.get("probable_person") if failure else ev.get("person")
        if not failure and not ev.get("user_id"):
            continue                                                # not a finger reading
        total += 1
        failed += failure
        if not num:
            unattributed += failure
            continue
        person = persons.setdefault(num, {"person": num, "name": None, "total": 0, "failed": 0})
        person["name"] = ev.get("probable_name" if failure else "person_name") or person["name"]
        person["total"] += 1
        person["failed"] += failure
    # The history keeps a fixed number of events: on a busy reader it may be shorter than the period.
    oldest = _when(history[0]) if len(history) >= HISTORY_SIZE else None
    return {"total": total, "failed": failed, "unattributed": unattributed, "persons": list(persons.values()),
            "since": oldest.isoformat() if oldest and oldest > start else None}
