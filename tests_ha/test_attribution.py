"""Refusals attributed to the person let in just after, and the fingerprint failure rate."""
from datetime import datetime, timedelta

import pytest
from homeassistant.const import CONF_HOST, CONF_PASSWORD, CONF_PORT
from homeassistant.core import HomeAssistant
from homeassistant.util import dt as dt_util
from pytest_homeassistant_custom_component.common import MockConfigEntry, async_capture_events
from pyzkaccess_native import User, ZKAccess

from custom_components.zkaccess_native.attribution import finger_stats, with_probable
from custom_components.zkaccess_native.const import DOMAIN, EVENT_ACCESS, HISTORY_SIZE

T0 = datetime(2026, 12, 20, 12, 0, 0)


def ev(seconds, person=None, *, result=None, method="fingerprint", event=None, door=1, name=None):
    return {"time": (T0 + timedelta(seconds=seconds)).isoformat(), "person": person,
            "person_name": name or (f"P{person}" if person else None), "user_id": person * 10 if person else 0,
            "result": result or ("granted" if person else "denied"), "method": method, "door": door,
            "event": event if event is not None else (14 if person else 34)}


def names(history):
    return [e.get("probable_name") for e in with_probable(history)]


def test_refusals_go_to_the_next_person_let_in():
    history = [ev(0), ev(5), ev(9, 1), ev(12), ev(14, 2)]
    before = [dict(e) for e in history]
    assert names(history) == ["P1", "P1", None, "P2", None]
    assert history == before                                        # the stored events are untouched


@pytest.mark.parametrize("delay, name", [(0, "P1"), (15, "P1"), (16, None)])
def test_window(delay, name):
    assert names([ev(0), ev(delay, 1)])[0] == name


def test_not_attributed():
    assert names([ev(0), ev(3, 1, door=2)])[0] is None              # another door
    assert names([ev(0), ev(3, 1, result="denied", event=23)])[0] is None  # refused too
    assert names([ev(0, 1), ev(3)])[1] is None                      # let in before, not after
    assert names([ev(0, 2, result="denied", event=23), ev(3, 1)])[0] is None  # known: not a guess
    assert names([{**ev(0), "time": None}, ev(3, 1)])[0] is None


def test_phone_times_have_a_zone():
    phone = ev(4, 1, method="phone")
    phone["time"] = (T0 + timedelta(seconds=4)).replace(tzinfo=dt_util.get_default_time_zone()).isoformat()
    assert names([ev(0), phone])[0] == "P1"


def test_finger_stats():
    now = (T0 + timedelta(days=7)).replace(tzinfo=dt_util.get_default_time_zone())
    history = [ev(-60), ev(-50, 1),                                 # older than 7 days
               ev(10), ev(12), ev(15, 1),                           # two failures, then in
               ev(100, 1), ev(200, 2),
               ev(300),                                             # nobody after
               ev(400, 2, result="denied", event=23),               # recognised, no rights
               ev(500, 2, method="card", event=0), ev(600, method="card", event=27),
               ev(700, method="fingerprint", event=103)]            # not a reading
    stats = finger_stats(history, now)
    assert (stats["total"], stats["failed"], stats["unattributed"], stats["since"]) == (7, 3, 1, None)
    assert {p["name"]: (p["failed"], p["total"]) for p in stats["persons"]} == {"P1": (2, 4), "P2": (0, 2)}
    assert finger_stats([], now)["total"] == 0


def test_finger_stats_history_shorter_than_the_period():
    now = (T0 + timedelta(hours=1)).replace(tzinfo=dt_util.get_default_time_zone())
    history = [ev(i, 1) for i in range(HISTORY_SIZE)]
    assert finger_stats(history, now)["since"].startswith("2026-12-20T12:00:00")
    assert finger_stats(history[1:], now)["since"] is None


async def test_commands(hass: HomeAssistant, emulator, hass_ws_client, hass_read_only_access_token):
    entry = MockConfigEntry(domain=DOMAIN, unique_id="EMU0000000001", title="Front door",
                            data={CONF_HOST: "127.0.0.1", CONF_PORT: emulator.port, CONF_PASSWORD: ""})
    entry.add_to_hass(hass)
    with ZKAccess("127.0.0.1", emulator.port) as dev:
        dev.save_user(User(user_id=120, name="Bob"))
        dev.grant(120, 1, 1)
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    events = async_capture_events(hass, EVENT_ACCESS)
    emulator.state.push_event(34)
    emulator.state.push_event(14, user_id=120)
    await entry.runtime_data.async_refresh()
    await hass.async_block_till_done()
    # A guess for display: not on the bus, not stored.
    assert events and all("probable_person" not in e.data for e in events)
    assert all("probable_person" not in e for e in entry.runtime_data.store.data["history"])

    admin, user = await hass_ws_client(hass), await hass_ws_client(hass, hass_read_only_access_token)
    for ws in (admin, user):
        await ws.send_json({"id": 1, "type": f"{DOMAIN}/history", "entry_id": "all"})
        refusal = next(e for e in (await ws.receive_json())["result"] if e["event"] == 34)
        assert refusal["probable_name"] == "Bob" and refusal["person"] is None
    await admin.send_json({"id": 2, "type": f"{DOMAIN}/finger_stats", "entry_id": "all"})
    (stats,) = (await admin.receive_json())["result"]
    assert stats["entry_id"] == entry.entry_id and (stats["total"], stats["failed"]) == (2, 1)
    assert [(p["name"], p["failed"], p["total"]) for p in stats["persons"]] == [("Bob", 1, 2)]
    await user.send_json({"id": 2, "type": f"{DOMAIN}/finger_stats", "entry_id": "all"})
    assert (await user.receive_json())["error"]["code"] == "unauthorized"
    await hass.config_entries.async_unload(entry.entry_id)
