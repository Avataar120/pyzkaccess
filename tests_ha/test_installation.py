"""The installation in Home Assistant: reference built from the MA500, written to every reader."""
import asyncio
import time

import pytest
from pytest_homeassistant_custom_component.common import MockConfigEntry
from pyzkaccess_native.push_emulator import PushTerminal

from custom_components.zkaccess_native import engine
from homeassistant.const import CONF_HOST, CONF_PASSWORD, CONF_PORT

from custom_components.zkaccess_native.const import CONF_PROTOCOL, CONF_PUSH_PORT, CONF_SERIAL, DOMAIN, PROTOCOL_PUSH
from custom_components.zkaccess_native.installation import installation



def _free_port():
    import socket
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def _tpl(pin, fid, data, uid=1):
    return {"Size": len(data), "UID": uid, "Pin": pin, "FingerID": fid, "Valid": 1,
            "Template": data, "Resverd": 0, "EndTag": 0}


async def _settle(hass, inst, entries, rounds=40):
    """Run the scheduled passes until every reader has been compared."""
    for _ in range(rounds):
        for e in entries:
            await inst.async_pass(e.entry_id)
        await hass.async_block_till_done()
        if all(e.entry_id in inst.last for e in entries):
            return
        await asyncio.sleep(0.1)


@pytest.fixture
async def two_readers(hass, emulator, monkeypatch, hass_storage):
    import pyzkaccess_native.push as push
    monkeypatch.setattr(push, "LATE_ROWS_SECONDS", 0.3)
    # a 0.6 MA500: Cedric with a card, two fingers recorded as right index (6) / middle (7)
    st = emulator.state
    st.data["user"] += [{"UID": 1, "CardNo": 4242, "Pin": 100, "Password": "", "Group": 0, "StartTime": 0,
                         "EndTime": 0, "Name": "Cedric", "Privilege": 0, "SuperAuthorize": 0}]
    st.data["templatev10"] += [_tpl(100, 0, b"index", 1), _tpl(100, 1, b"middle", 1)]
    st.data["userauthorize"] += [{"Pin": 100, "AuthorizeTimezoneId": 1, "AuthorizeDoorId": 1}]
    push_port = _free_port()
    term = PushTerminal("SIM0000000010", f"http://127.0.0.1:{push_port}", fp_version=10)
    term.silent_tables.add("userauthorize")
    term.start()
    f34 = MockConfigEntry(domain=DOMAIN, unique_id="SIM0000000010", title="F34",
                          data={CONF_PROTOCOL: PROTOCOL_PUSH, CONF_SERIAL: "SIM0000000010",
                                CONF_HOST: "127.0.0.1", CONF_PUSH_PORT: push_port})
    f34.add_to_hass(hass)
    a = MockConfigEntry(domain=DOMAIN, unique_id="EMU0000000001", title="MA500",
                        data={CONF_HOST: "127.0.0.1", CONF_PORT: emulator.port, CONF_PASSWORD: ""})
    a.add_to_hass(hass)
    hass_storage[f"{DOMAIN}.{a.entry_id}"] = {"version": 1, "minor_version": 1, "key": f"{DOMAIN}.{a.entry_id}",
                                              "data": {"fingers": {"100:0": 6, "100:1": 7}}}
    # both entries are set up with the domain; whichever comes first, the reference comes from the MA500
    assert await hass.config_entries.async_setup(f34.entry_id)
    await hass.async_block_till_done()
    yield a, f34, term, emulator
    await hass.config_entries.async_unload(a.entry_id)
    await hass.config_entries.async_unload(f34.entry_id)
    await hass.async_block_till_done()
    term.stop()


async def test_reference_from_ma500_and_written_to_f34(hass, two_readers):
    a, f34, term, emu = two_readers
    inst = installation(hass)
    assert inst.ref is not None and inst.ref.person(10)["cards"] == {"0": [4242]}
    await _settle(hass, inst, [a, f34])
    # the MA500 holds the reference: aligned at once, nothing rewritten
    assert a.runtime_data.store.data["sync_state"]["state"] == engine.ALIGNED
    # the F34 differs (empty): isolated until aligned
    assert f34.runtime_data.store.data["sync_state"]["state"] == engine.ISOLATED
    assert not term.tables["user"]
    await inst.async_pass(f34.entry_id, align=True)
    assert f34.runtime_data.store.data["sync_state"]["state"] == engine.ALIGNED
    assert {r["pin"] for r in term.tables["user"]} == {"100"}
    # fingers written in their physical number on the F34; the MA500 is renumbered too
    assert sorted(r["fingerid"] for r in term.tables["templatev10"]) == ["6", "7"]
    await inst.async_pass(a.entry_id)
    assert sorted(r["FingerID"] for r in emu.state.data["templatev10"] if r["Pin"] == 100) == [6, 7]


async def test_reference_change_reaches_every_reader(hass, two_readers):
    a, f34, term, emu = two_readers
    inst = installation(hass)
    await _settle(hass, inst, [a, f34])
    await inst.async_pass(f34.entry_id, align=True)
    inst.ref.code_set(10, 0, "2468")
    inst.changed()
    await inst.async_pass(a.entry_id)
    await inst.async_pass(f34.entry_id)
    assert next(r["Password"] for r in emu.state.data["user"] if r["Pin"] == 100) == "2468"
    assert next(r["password"] for r in term.tables["user"] if r["pin"] == "100") == "2468"


async def test_finger_enrolled_on_the_keypad_goes_to_assign(hass, two_readers):
    a, f34, term, emu = two_readers
    inst = installation(hass)
    await _settle(hass, inst, [a, f34])
    emu.state.data["templatev10"].append(_tpl(100, 5, b"rogue", 1))
    await inst.async_pass(a.entry_id)
    q = inst.ref.data["quarantine"]
    assert [(x["kind"], x["user_id"], x["device"]) for x in q] == [("finger", 100, a.entry_id)]
    assert not [r for r in emu.state.data["templatev10"] if r["Template"] == b"rogue"]
    # reference file private and restorable
    await inst.async_save_now()
    assert inst._store._private


async def test_enrollment_requested_from_ha_reaches_the_other_reader(hass, two_readers, hass_ws_client):
    a, f34, term, emu = two_readers
    inst = installation(hass)
    await _settle(hass, inst, [a, f34])
    await inst.async_pass(f34.entry_id, align=True)
    ws = await hass_ws_client(hass)
    await ws.send_json({"id": 1, "type": f"{DOMAIN}/enroll/start", "entry_id": a.entry_id,
                        "person": 10, "digit": 0, "physical": 2})
    msg = await ws.receive_json()
    assert msg["success"], msg
    # UserID 100 is already on the (aligned) MA500: nothing to prepare, its fingers are known
    assert msg["result"]["state"] == "waiting"
    assert a.runtime_data.enrollment["baseline"] == [6, 7]
    # the finger is placed on the MA500 keypad: a new template in a free slot
    emu.state.data["templatev10"].append(_tpl(100, 0, b"left-middle", 1))
    coord = a.runtime_data
    coord._snapshot_at = None
    await coord.async_refresh()
    await hass.async_block_till_done()
    assert coord.enrollment is None
    finger = inst.ref.finger_at(10, 2)
    assert finger is not None and "10" in finger["templates"]
    # what it was enrolled on is recorded; the fingers known before have no source
    assert finger["sources"]["10"]["device"] == a.entry_id
    fingers = {f["finger"]: f for f in inst.view()["persons"][0]["fingers"]}
    assert fingers[2]["sources"] == [{"format": 10, "kind": "reader", "name": coord.reader_name()}]
    assert fingers[6]["sources"] == [{"format": 10, "kind": None, "name": None}]
    assert inst.ref.data["quarantine"] == []                     # requested: not to assign
    await inst.async_pass(a.entry_id)
    await inst.async_pass(f34.entry_id)
    assert sorted(r["FingerID"] for r in emu.state.data["templatev10"] if r["Pin"] == 100) == [2, 6, 7]
    assert sorted(r["fingerid"] for r in term.tables["templatev10"]) == ["2", "6", "7"]
    assert inst.ref.data["quarantine"] == []


async def test_enrollment_of_a_new_userid_is_prepared_in_the_background(hass, two_readers, hass_ws_client):
    a, f34, term, emu = two_readers
    inst = installation(hass)
    await _settle(hass, inst, [a, f34])
    coord = a.runtime_data
    ws = await hass_ws_client(hass)
    await _ws_caller(ws)("categories/save", categories={"0": {"type": "open", "name": "Open", "relay": True},
                                                        "1": {"type": "custom", "name": "Garage", "relay": False}})
    await hass.async_block_till_done()
    await ws.send_json({"id": 201, "type": f"{DOMAIN}/subscribe", "entry_id": a.entry_id})
    assert (await ws.receive_json())["success"]
    await ws.send_json({"id": 202, "type": f"{DOMAIN}/enroll/start", "entry_id": a.entry_id,
                        "person": 10, "digit": 1, "physical": 3})
    msg = await ws.receive_json()
    while msg.get("id") != 202:
        msg = await ws.receive_json()
    # answered at once: UserID 101 is not on the reader yet, it is created meanwhile
    assert msg["success"], msg
    assert msg["result"] == {"user_id": 101, "state": "preparing", "temp": None}
    await hass.async_block_till_done()
    assert coord.enrollment["state"] == "waiting" and coord.enrollment["baseline"] == []
    assert any(u["Pin"] == 101 for u in emu.state.data["user"])
    ready = None
    for _ in range(20):
        ev = await ws.receive_json()
        if (ev.get("event") or {}).get("enroll"):
            ready = ev["event"]["enroll"]
            break
    assert ready["state"] == "waiting" and ready["user_id"] == 101
    emu.state.data["templatev10"].append(_tpl(101, 0, b"ring", 1))
    coord._snapshot_at = None
    await coord.async_refresh()
    await hass.async_block_till_done()
    assert coord.enrollment is None
    assert "10" in inst.ref.finger_at(10, 3)["templates"]


async def test_enrollment_preparation_failure_is_reported(hass, two_readers, hass_ws_client, monkeypatch):
    a, f34, term, emu = two_readers
    inst = installation(hass)
    await _settle(hass, inst, [a, f34])
    coord = a.runtime_data

    def broken(person, digit):
        raise RuntimeError("reader busy")
    monkeypatch.setattr(coord.manager, "enroll_start", broken)
    ws = await hass_ws_client(hass)
    await _ws_caller(ws)("categories/save", categories={"0": {"type": "open", "name": "Open", "relay": True},
                                                        "1": {"type": "custom", "name": "Garage", "relay": False}})
    await ws.send_json({"id": 201, "type": f"{DOMAIN}/enroll/start", "entry_id": a.entry_id,
                        "person": 10, "digit": 1, "physical": 3})
    assert (await ws.receive_json())["result"]["state"] == "preparing"
    await hass.async_block_till_done()
    assert coord.enrollment is None


def _ws_caller(ws):
    n = {"id": 100}

    async def call(type_, ok=True, **kw):
        n["id"] += 1
        await ws.send_json({"id": n["id"], "type": f"{DOMAIN}/ref/{type_}", **kw})
        msg = await ws.receive_json()
        assert msg["success"] is ok, msg
        return msg.get("result") if ok else msg["error"]
    return call


async def test_panel_api_and_item_states(hass, two_readers, hass_ws_client):
    a, f34, term, emu = two_readers
    inst = installation(hass)
    await _settle(hass, inst, [a, f34])
    call = _ws_caller(await hass_ws_client(hass))
    state = await call("state")
    cedric = state["persons"][0]
    assert cedric["name"] == "Cedric" and [f["finger"] for f in cedric["fingers"]] == [6, 7]
    # MA500 aligned (ok everywhere), F34 isolated
    assert {f["status"][a.entry_id] for f in cedric["fingers"]} == {"ok"}
    assert {f["status"][f34.entry_id] for f in cedric["fingers"]} == {"isolated"}
    assert [r["state"] for r in state["alerts"]["isolated"]] == ["isolated"]
    r = await call("reader/align", entry_id=f34.entry_id)
    assert r["state"] == engine.ALIGNED
    # a change: pending until written, then ok on both
    await call("credential/set", person=10, digit=0, code="1357")
    state = await call("state")
    cat0 = state["persons"][0]["categories"][0]
    assert cat0["has_code"] and set(cat0["code_status"].values()) == {"pending"}
    await inst.async_pass(a.entry_id)
    await inst.async_pass(f34.entry_id)
    cat0 = (await call("state"))["persons"][0]["categories"][0]
    assert set(cat0["code_status"].values()) == {"ok"} and set(cat0["status"].values()) == {"ok"}
    # a card used by someone else is refused
    pid = (await call("person/save", name="Cecile"))["person"]
    err = await call("credential/set", ok=False, person=pid, digit=0, card=4242)
    assert "already used" in err["message"]
    # a card added on the F34 goes to assign, then is assigned to Cecile
    next(r for r in term.tables["user"] if r["pin"] == "100")["cardno"] = "999"
    await inst.async_pass(f34.entry_id)
    q = (await call("state"))["quarantine"]
    assert [(x["kind"], x["card"]) for x in q] == [("card", 999)]
    await call("quarantine/assign", item=q[0]["id"], person=pid, digit=0)
    await inst.async_pass(a.entry_id)
    await inst.async_pass(f34.entry_id)
    assert next(r for r in emu.state.data["user"] if r["Pin"] == pid * 10)["CardNo"] == 999
    assert next(r for r in term.tables["user"] if r["pin"] == "100")["cardno"] in ("4242", 4242)
    # deleting a person deletes it on every reader
    await call("person/delete", person=pid)
    await inst.async_pass(a.entry_id)
    await inst.async_pass(f34.entry_id)
    assert pid * 10 not in [r["Pin"] for r in emu.state.data["user"]]
    assert str(pid * 10) not in [r["pin"] for r in term.tables["user"]]


async def test_access_switch_acts_on_every_reader(hass, two_readers):
    a, f34, term, emu = two_readers
    inst = installation(hass)
    await _settle(hass, inst, [a, f34])
    await inst.async_pass(f34.entry_id, align=True)
    await hass.async_block_till_done()
    assert hass.states.get("switch.ma500_access_cedric").state == "on"
    assert hass.states.get("switch.f34_access_cedric").state == "on"
    await hass.services.async_call("switch", "turn_off", {"entity_id": "switch.ma500_access_cedric"}, blocking=True)
    await hass.async_block_till_done()
    assert hass.states.get("switch.f34_access_cedric").state == "off"
    await inst.async_pass(a.entry_id)
    await inst.async_pass(f34.entry_id)
    assert not [r for r in emu.state.data["userauthorize"] if r["Pin"] == 100]
    assert not [r for r in term.tables["userauthorize"] if r["pin"] == "100"]
    await hass.services.async_call("switch", "turn_on", {"entity_id": "switch.f34_access_cedric"}, blocking=True)
    await inst.async_pass(a.entry_id)
    await inst.async_pass(f34.entry_id)
    assert [r["AuthorizeDoorId"] for r in emu.state.data["userauthorize"] if r["Pin"] == 100] == [1]
    assert [r["pin"] for r in term.tables["userauthorize"]] == ["100"]


async def test_enrollment_on_the_push_terminal_uses_its_upload(hass, two_readers, hass_ws_client, monkeypatch):
    """F34 enrolment (bug 13/12: far too slow, then lost): the terminal refuses queries
    while its menu is open; the template it uploads is used at once. The MA500 gets the
    finger without waiting for the terminal, which gets it once it answers again."""
    import base64
    import importlib
    inst_mod = importlib.import_module("custom_components.zkaccess_native.installation")
    monkeypatch.setattr(inst_mod, "ENROLL_RETRY_STEP", 0.05)
    a, f34, term, emu = two_readers
    inst = installation(hass)
    await _settle(hass, inst, [a, f34])
    await inst.async_pass(f34.entry_id, align=True)
    ws = await hass_ws_client(hass)
    await ws.send_json({"id": 1, "type": f"{DOMAIN}/enroll/start", "entry_id": f34.entry_id,
                        "person": 10, "digit": 0, "physical": 8})
    msg = await ws.receive_json()
    assert msg["success"], msg
    temp = msg["result"]["temp"]
    # In the terminal's menu: UserID temp created, finger placed; every request refused.
    term.enroll(temp, 0, template=base64.b64encode(b"right-ring-v10").decode())
    for verb in ("DATA QUERY", "DATA UPDATE", "DATA DELETE"):
        term.fail[verb] = -27
    coord = f34.runtime_data
    from homeassistant.helpers.dispatcher import async_dispatcher_connect
    from homeassistant.helpers.json import json_bytes
    from custom_components.zkaccess_native.helpers import signal_changed
    sent = []
    async_dispatcher_connect(hass, signal_changed(f34.entry_id), lambda extra=None: sent.append(extra))
    started = time.monotonic()
    for _ in range(50):
        await coord.async_refresh()
        await hass.async_block_till_done()
        if inst.ref.finger_at(10, 8):
            break
        await asyncio.sleep(0.05)
    finger = inst.ref.finger_at(10, 8)
    assert finger is not None and base64.b64decode(finger["templates"]["10"]) == b"right-ring-v10"
    assert coord.enrollment is None
    assert time.monotonic() - started < 5                # no waiting for the terminal's menu
    done = [m["enroll"] for m in sent if isinstance(m, dict) and "enroll" in m]
    assert done and done[-1]["state"] == "done"
    json_bytes(done[-1])                                  # the panel gets it (bug 13/12: not serializable)
    await inst.async_pass(a.entry_id)                    # the MA500 does not wait for the terminal
    assert any(r["Pin"] == 100 and r["FingerID"] == 8 for r in emu.state.data["templatev10"])
    assert not coord.enrollment_collecting
    assert await inst.async_pass(f34.entry_id) is None    # still in the menu: the pass fails, retried
    term.fail.clear()                                     # menu left: the terminal answers again
    await inst.async_pass(f34.entry_id)
    assert not any(r["pin"] == str(temp) for r in term.tables["user"])
    assert ("100", "8") in {(r["pin"], r["fingerid"]) for r in term.tables["templatev10"]}
    assert inst.ref.data["quarantine"] == []
    assert inst.reader_state(coord)["state"] == "aligned"


async def test_activity_on_the_readers_is_reported(hass, two_readers):
    """The panel shows at the top right what runs on the readers (request 13/12)."""
    from homeassistant.helpers.dispatcher import async_dispatcher_connect
    from custom_components.zkaccess_native.installation import SIGNAL_INSTALLATION
    a, f34, term, emu = two_readers
    inst = installation(hass)
    await _settle(hass, inst, [a, f34])
    seen = []
    async_dispatcher_connect(hass, SIGNAL_INSTALLATION,
                             lambda: seen.append({c.config_entry.entry_id: inst.reader_state(c)["activity"]
                                                  for c in inst.readers.values()}))
    inst.ref.person_save(10, "Cedric B", None)
    inst.changed()
    assert {inst.reader_state(c)["activity"] for c in inst.readers.values()} == {"sync"}   # planned
    for _ in range(100):
        await asyncio.sleep(0.1)
        await hass.async_block_till_done()
        if not any(inst.reader_state(c)["activity"] for c in inst.readers.values()):
            break
    assert not any(inst.reader_state(c)["activity"] for c in inst.readers.values())
    assert any(s.get(f34.entry_id) == "sync" for s in seen)                 # told while it ran
    assert {u["Name"] for u in emu.state.data["user"] if u["Pin"] == 100} == {"Cedric B"}


async def test_finger_enrolled_on_a_usb_reader_reaches_every_reader(hass, two_readers, hass_ws_client):
    """A ZKFinger 10 template from the USB reader of a PC (zkenroll-agent, ``SR22``) is
    recorded on the person and written to every V10 reader; anything else is refused."""
    import base64
    a, f34, term, emu = two_readers
    inst = installation(hass)
    await _settle(hass, inst, [a, f34])
    call = _ws_caller(await hass_ws_client(hass))
    await call("reader/align", entry_id=f34.entry_id)
    usb = b"J\xd9SR22" + bytes(range(256)) * 3
    b64 = base64.b64encode(usb).decode()
    # refused: not base64, not a V10 template, too short, finger already enrolled (right index = 6)
    for bad in ("not base64!", base64.b64encode(b"xx" + b"ABCD" + bytes(500)).decode(),
                base64.b64encode(b"J\xd9SR22").decode()):
        err = await call("finger/import", ok=False, person=10, digit=0, finger=2, template=bad)
        assert "template" in err["message"] or "base64" in err["message"]
    err = await call("finger/import", ok=False, person=10, digit=0, finger=6, template=b64)
    assert "already enrolled" in err["message"]
    # recorded (left middle = 2), then written to both readers
    r = await call("finger/import", person=10, digit=0, finger=2, template=b64)
    state = await call("state")
    f = next(f for f in state["persons"][0]["fingers"] if f["id"] == r["finger_id"])
    assert f["finger"] == 2
    assert [s["kind"] for s in f["sources"]] == ["usb"]
    await inst.async_pass(a.entry_id)
    await inst.async_pass(f34.entry_id)
    assert usb in [bytes(t["Template"]) for t in emu.state.data["templatev10"] if t["Pin"] == 100]
    assert b64 in [t.get("tmp") or t.get("template") for t in term.tables["templatev10"] if t["pin"] == "100"]
    f = next(f for f in (await call("state"))["persons"][0]["fingers"] if f["id"] == r["finger_id"])
    assert set(f["status"].values()) == {"ok"}


async def test_finger_replaced_from_a_usb_reader(hass, two_readers, hass_ws_client):
    """Replace: same finger, new template on every reader; the old one is gone. Only the
    fingerprint the user saw is replaced."""
    import base64
    a, f34, term, emu = two_readers
    inst = installation(hass)
    await _settle(hass, inst, [a, f34])
    call = _ws_caller(await hass_ws_client(hass))
    await call("reader/align", entry_id=f34.entry_id)
    usb = b"J\xd9SR22" + bytes(range(256)) * 3
    b64 = base64.b64encode(usb).decode()
    old = next(f for f in (await call("state"))["persons"][0]["fingers"] if f["finger"] == 6)
    for finger, replace in ((6, "unknown"), (2, old["id"]), (7, old["id"])):
        err = await call("finger/import", ok=False, person=10, digit=0, finger=finger, template=b64, replace=replace)
        assert "no longer" in err["message"]
    r = await call("finger/import", person=10, digit=0, finger=6, template=b64, replace=old["id"])
    assert r["finger_id"] == old["id"]
    new = next(f for f in (await call("state"))["persons"][0]["fingers"] if f["finger"] == 6)
    assert new["rev"] != old["rev"] and [s["kind"] for s in new["sources"]] == ["usb"]
    await inst.async_pass(a.entry_id)
    await inst.async_pass(f34.entry_id)
    assert {t["FingerID"]: bytes(t["Template"]) for t in emu.state.data["templatev10"] if t["Pin"] == 100} \
        == {6: usb, 7: b"middle"}
    on_f34 = {t["fingerid"]: t.get("tmp") or t.get("template") for t in term.tables["templatev10"] if t["pin"] == "100"}
    assert on_f34 == {"6": b64, "7": base64.b64encode(b"middle").decode()}


async def _start_replace(hass, inst, entry, ws, **kw):
    """Start a replacement of Cedric's right index and wait until the reader is ready."""
    data = {"person": 10, "digit": 0, "physical": 6, "replace": inst.ref.finger_at(10, 6)["id"], **kw}
    await ws.send_json({"id": 1, "type": f"{DOMAIN}/enroll/start", "entry_id": entry.entry_id, **data})
    msg = await ws.receive_json()
    if msg["success"]:
        assert msg["result"]["state"] == "preparing"
        await _until(hass, lambda: (entry.runtime_data.enrollment or {}).get("state") != "preparing")
    return msg


async def _until(hass, done, refresh=None):
    for _ in range(100):
        if refresh:
            await refresh.async_refresh()
        await hass.async_block_till_done()
        if done():
            return
        await asyncio.sleep(0.05)
    raise AssertionError("not reached")


def _on_ma500(emu):
    return {t["FingerID"]: bytes(t["Template"]) for t in emu.state.data["templatev10"] if t["Pin"] == 100}


def _on_f34(term):
    import base64
    return {t["fingerid"]: base64.b64decode(t.get("tmp") or t.get("template"))
            for t in term.tables["templatev10"] if t["pin"] == "100"}


async def test_finger_replaced_on_the_keypad(hass, two_readers, hass_ws_client):
    """A reader refuses a finger it knows: the old template is off the reader used before
    the instructions show, the other reader and the reference keep it until the new one."""
    a, f34, term, emu = two_readers
    inst = installation(hass)
    await _settle(hass, inst, [a, f34])
    await inst.async_pass(f34.entry_id, align=True)
    old = dict(inst.ref.finger_at(10, 6), templates=dict(inst.ref.finger_at(10, 6)["templates"]))
    assert (await _start_replace(hass, inst, a, await hass_ws_client(hass)))["success"]
    coord = a.runtime_data
    assert coord.enrollment["state"] == "waiting" and coord.enrollment["baseline"] == [7]
    assert _on_ma500(emu) == {7: b"middle"}
    assert inst.ref.finger_at(10, 6)["templates"] == old["templates"]
    assert _on_f34(term) == {"6": b"index", "7": b"middle"}
    assert await inst.async_pass(a.entry_id) is None          # not put back while it is enrolled
    assert _on_ma500(emu) == {7: b"middle"}
    emu.state.data["templatev10"].append(_tpl(100, 0, b"new-index", 1))
    await _until(hass, lambda: coord.enrollment is None and not coord.enrollment_collecting, coord)
    finger = inst.ref.finger_at(10, 6)
    assert finger["id"] == old["id"] and finger["rev"] != old.get("rev", 0)
    await inst.async_pass(a.entry_id)
    await inst.async_pass(f34.entry_id)
    assert _on_ma500(emu) == {6: b"new-index", 7: b"middle"}
    assert _on_f34(term) == {"6": b"new-index", "7": b"middle"}
    assert inst.ref.data["quarantine"] == [] and inst.reader_state(coord)["state"] == engine.ALIGNED


async def test_finger_replaced_on_the_push_terminal(hass, two_readers, hass_ws_client):
    import base64
    a, f34, term, emu = two_readers
    inst = installation(hass)
    await _settle(hass, inst, [a, f34])
    await inst.async_pass(f34.entry_id, align=True)
    assert (await _start_replace(hass, inst, f34, await hass_ws_client(hass)))["success"]
    coord = f34.runtime_data
    assert coord.enrollment["state"] == "waiting"
    assert _on_f34(term) == {"7": b"middle"} and _on_ma500(emu) == {6: b"index", 7: b"middle"}
    term.enroll(coord.enrollment["temp"], 0, template=base64.b64encode(b"new-index").decode())
    await _until(hass, lambda: coord.enrollment is None and not coord.enrollment_collecting, coord)
    await inst.async_pass(a.entry_id)
    await inst.async_pass(f34.entry_id)
    assert _on_f34(term) == {"6": b"new-index", "7": b"middle"}
    assert _on_ma500(emu) == {6: b"new-index", 7: b"middle"}
    assert inst.ref.data["quarantine"] == [] and inst.reader_state(coord)["state"] == engine.ALIGNED


@pytest.mark.parametrize("reader", ["ma500", "f34"])
@pytest.mark.parametrize("how", ["cancel", "timeout", "restart"])
async def test_interrupted_replacement_puts_the_finger_back(hass, two_readers, hass_ws_client, reader, how):
    a, f34, term, emu = two_readers
    inst = installation(hass)
    await _settle(hass, inst, [a, f34])
    await inst.async_pass(f34.entry_id, align=True)
    entry = a if reader == "ma500" else f34
    ws = await hass_ws_client(hass)
    held = lambda: (6 if reader == "ma500" else "6") not in (_on_ma500(emu) if reader == "ma500" else _on_f34(term))  # noqa: E731
    assert (await _start_replace(hass, inst, entry, ws))["success"]
    assert held()
    coord = entry.runtime_data
    if how == "cancel":
        await ws.send_json({"id": 2, "type": f"{DOMAIN}/enroll/cancel", "entry_id": entry.entry_id})
        assert (await ws.receive_json())["success"]
    elif how == "timeout":
        coord.enrollment["started"] -= 10000
        await coord.async_refresh()
    else:
        assert await hass.config_entries.async_reload(entry.entry_id)
    # put back by itself: no pass is asked for here
    await _until(hass, lambda: not held())
    await _until(hass, lambda: not inst._locks[entry.entry_id].locked())
    assert _on_ma500(emu) == {6: b"index", 7: b"middle"} and _on_f34(term) == {"6": b"index", "7": b"middle"}
    assert inst.reader_state(entry.runtime_data)["state"] == engine.ALIGNED
    assert inst.ref.data["quarantine"] == []


async def test_replacement_refused_or_failed_leaves_the_finger(hass, two_readers, hass_ws_client, monkeypatch):
    a, f34, term, emu = two_readers
    inst = installation(hass)
    await _settle(hass, inst, [a, f34])
    ws = await hass_ws_client(hass)
    err = await _start_replace(hass, inst, f34, ws)                       # not aligned yet
    assert not err["success"] and "isolated" in err["error"]["message"]
    await ws.send_json({"id": 2, "type": f"{DOMAIN}/enroll/start", "entry_id": a.entry_id, "person": 10,
                        "digit": 0, "physical": 7, "replace": inst.ref.finger_at(10, 6)["id"]})
    err = await ws.receive_json()
    assert not err["success"] and "no longer" in err["error"]["message"]
    # the reader fails while the finger is being removed: reported, then everything is put back
    coord = a.runtime_data
    real = coord.client.save_template
    monkeypatch.setattr(coord.client, "save_template", lambda *_a: (_ for _ in ()).throw(ConnectionError("frozen")))
    await ws.send_json({"id": 3, "type": f"{DOMAIN}/enroll/start", "entry_id": a.entry_id, "person": 10,
                        "digit": 0, "physical": 6, "replace": inst.ref.finger_at(10, 6)["id"]})
    assert (await ws.receive_json())["success"]
    await _until(hass, lambda: coord.enrollment is None)
    monkeypatch.setattr(coord.client, "save_template", real)
    await inst.async_pass(a.entry_id)
    assert _on_ma500(emu) == {6: b"index", 7: b"middle"}
    assert inst.reader_state(coord)["state"] == engine.ALIGNED and inst.ref.data["quarantine"] == []


async def test_replacing_an_administrators_finger_leaves_a_way_into_the_menu(hass, two_readers, hass_ws_client):
    """The terminal's menu asks for an administrator and commands are refused once it is open:
    the page is told what else opens it, and the last credential is never taken off."""
    a, f34, term, emu = two_readers
    inst = installation(hass)
    await _settle(hass, inst, [a, f34])
    await inst.async_pass(f34.entry_id, align=True)
    ws = await hass_ws_client(hass)
    coord = f34.runtime_data
    held = inst.ref.finger_at(10, 6)["id"]
    assert inst.menu_access(coord, held) is None            # not an administrator
    inst.ref.person_admin(10, True)
    await inst.async_pass(f34.entry_id)
    assert inst.menu_access(a.runtime_data, held) is None   # MA500: admin code, no roles
    person = inst.ref.person(10)
    person["cards"], person["codes"] = {}, {}
    msg = await _start_replace(hass, inst, f34, ws)
    name = person["name"]
    assert msg["result"]["menu"] == [{"person": 10, "name": name, "kind": "finger", "finger": 7}]
    assert _on_f34(term) == {"7": b"middle"}
    await ws.send_json({"id": 2, "type": f"{DOMAIN}/enroll/cancel", "entry_id": f34.entry_id})
    assert (await ws.receive_json())["success"]
    await _until(hass, lambda: "6" in _on_f34(term) and not inst._locks[f34.entry_id].locked())
    # nothing else opens the menu: refused, nothing removed
    person["fingers"] = [f for f in person["fingers"] if f["finger"] == 6]
    await inst.async_pass(f34.entry_id)
    await ws.send_json({"id": 3, "type": f"{DOMAIN}/enroll/start", "entry_id": f34.entry_id, "person": 10,
                        "digit": 0, "physical": 6, "replace": held})
    err = await ws.receive_json()
    assert not err["success"] and "only credential" in err["error"]["message"]
    assert coord.enrollment is None and _on_f34(term) == {"6": b"index"}
    # a code is another way in
    person["codes"] = {"0": "1234"}
    assert inst.menu_access(coord, held) == [{"person": 10, "name": name, "kind": "code"}]


async def test_finger_import_is_admin_only(hass, two_readers, hass_ws_client, hass_read_only_access_token):
    ws = await hass_ws_client(hass, hass_read_only_access_token)
    await ws.send_json({"id": 1, "type": f"{DOMAIN}/ref/finger/import", "person": 10, "digit": 0, "finger": 2,
                        "template": "SlnTUjIy"})
    msg = await ws.receive_json()
    assert not msg["success"] and msg["error"]["code"] == "unauthorized"


async def test_reader_offline_is_told_to_the_panel_at_once(hass, two_readers):
    """Top right of the panel: a reader lost, then back, is signalled without waiting a check."""
    from homeassistant.helpers.dispatcher import async_dispatcher_connect
    from custom_components.zkaccess_native.installation import SIGNAL_INSTALLATION
    a, f34, term, emu = two_readers
    inst = installation(hass)
    await _settle(hass, inst, [a, f34])
    coord = inst.readers[a.entry_id]
    seen = []
    async_dispatcher_connect(hass, SIGNAL_INSTALLATION, lambda: seen.append(inst.reader_state(coord)["online"]))
    coord.async_set_update_error(OSError("lost"))
    await hass.async_block_till_done()
    assert seen == [False]
    await coord.async_refresh()
    await hass.async_block_till_done()
    assert seen[:2] == [False, True]


async def test_reader_not_set_up_counts_as_offline(hass, two_readers, hass_ws_client):
    """A reader that does not answer at startup is not in ``readers``: the panel gets it apart."""
    a, f34, term, emu = two_readers
    inst = installation(hass)
    await _settle(hass, inst, [a, f34])
    # a discovery the user ignored is not a reader
    MockConfigEntry(domain=DOMAIN, unique_id="IGNORED", title="Ignored", source="ignore").add_to_hass(hass)
    call = _ws_caller(await hass_ws_client(hass))
    assert (await call("state"))["not_loaded"] == []
    await hass.config_entries.async_unload(a.entry_id)
    await hass.async_block_till_done()
    state = await call("state")
    assert [r["entry_id"] for r in state["readers"]] == [f34.entry_id]
    assert [r["entry_id"] for r in state["not_loaded"]] == [a.entry_id] and state["not_loaded"][0]["name"]
    assert await hass.config_entries.async_setup(a.entry_id)
    await hass.async_block_till_done()
    assert (await call("state"))["not_loaded"] == []


async def test_admin_from_the_panel(hass, two_readers, hass_ws_client):
    """The box ticked in the panel: written on the PUSH terminal only."""
    a, f34, term, emu = two_readers
    inst = installation(hass)
    await _settle(hass, inst, [a, f34])
    await inst.async_pass(f34.entry_id, align=True)
    call = _ws_caller(await hass_ws_client(hass))
    state = await call("state")
    assert {r["entry_id"]: r["roles"] for r in state["readers"]} == {a.entry_id: False, f34.entry_id: True}
    assert state["persons"][0]["admin"] is False
    await call("person/admin", person=10, admin=True)
    await _settle(hass, inst, [a, f34])
    await inst.async_pass(f34.entry_id)
    assert (await call("state"))["persons"][0]["admin"] is True
    assert {r["privilege"] for r in term.tables["user"]} == {"14"}
    assert {u["Privilege"] for u in emu.state.data["user"]} == {0}


async def test_admin_already_on_the_terminal_enters_the_reference(hass, two_readers):
    a, f34, term, emu = two_readers
    inst = installation(hass)
    await _settle(hass, inst, [a, f34])
    await inst.async_pass(f34.entry_id, align=True)
    applied = inst.readers[f34.entry_id].store.data["sync_state"]["applied"]
    applied["users"] = {k: v[:3] for k, v in applied["users"].items()}      # written by 0.7.3
    term.tables["user"][0]["privilege"] = "14"
    await inst.async_pass(f34.entry_id)
    assert inst.ref.person(10)["admin"] is True
    r = await inst.async_pass(f34.entry_id)
    assert r.state == engine.ALIGNED and term.tables["user"][0]["privilege"] == "14"


async def test_admin_box_is_admin_only(hass, two_readers, hass_ws_client, hass_read_only_access_token):
    a, f34, term, emu = two_readers
    inst = installation(hass)
    await _settle(hass, inst, [a, f34])
    call = _ws_caller(await hass_ws_client(hass, hass_read_only_access_token))
    assert (await call("person/admin", ok=False, person=10, admin=True))["code"] == "unauthorized"
    assert inst.ref.person(10)["admin"] is False
