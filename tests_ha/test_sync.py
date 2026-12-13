"""Automatic synchronisation between readers (the "sync" setting).

Two readers that both have sync on and share the same numbering form a sync group: every
change to a person on one is replayed on the others (users, cards, codes, rights,
enable/disable, deletions). Fingerprint templates travel only between readers that use the
same algorithm. A reader offline during a change catches up (merge) when it comes back.
"""
import asyncio
import socket
import time

import pytest
from homeassistant.const import CONF_HOST, CONF_PASSWORD, CONF_PORT
from homeassistant.core import HomeAssistant
from pytest_homeassistant_custom_component.common import MockConfigEntry
from pyzkaccess_native.emulator import DeviceState, Emulator
from pyzkaccess_native.push_emulator import PushTerminal

from custom_components.zkaccess_native.const import (CONF_PROTOCOL, CONF_PUSH_PORT, CONF_SERIAL,
                                                     DOMAIN, NUMBERING_PLAIN, PROTOCOL_PUSH)


def _free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


@pytest.fixture
def emulator2(socket_enabled):
    with Emulator(state=DeviceState()) as emu:
        yield emu


async def _until(hass, pred, timeout=8.0):
    end = time.monotonic() + timeout
    while time.monotonic() < end:
        if pred():
            return True
        await asyncio.sleep(0.05)
        await hass.async_block_till_done()
    return False


async def _add_pull(hass, emu, serial, title):
    entry = MockConfigEntry(domain=DOMAIN, unique_id=serial, title=title,
                            data={CONF_HOST: "127.0.0.1", CONF_PORT: emu.port, CONF_PASSWORD: ""})
    entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    return entry


def _caller(ws):
    n = {"id": 0}

    async def call(entry, type_, **kw):
        n["id"] += 1
        await ws.send_json({"id": n["id"], "type": f"{DOMAIN}/{type_}", "entry_id": entry.entry_id, **kw})
        msg = await ws.receive_json()
        assert msg["success"], msg
        return msg["result"]
    return call


def _pins(emu):
    return sorted(r["Pin"] for r in emu.state.data["user"])


def _names(emu):
    return {r["Pin"]: r["Name"] for r in emu.state.data["user"]}


@pytest.fixture
async def pair(hass, emulator, emulator2, hass_ws_client):
    """Two PullSDK readers (same V10 algorithm), both with sync on."""
    a = await _add_pull(hass, emulator, "EMU0000000001", "Front door")
    b = await _add_pull(hass, emulator2, "EMU0000000002", "Garage")
    a.runtime_data.store.data["sync"] = True
    b.runtime_data.store.data["sync"] = True
    ws = await hass_ws_client(hass)
    yield a, b, _caller(ws)
    await hass.config_entries.async_unload(a.entry_id)
    await hass.config_entries.async_unload(b.entry_id)
    await hass.async_block_till_done()


async def test_sync_users_cards_codes(hass: HomeAssistant, emulator, emulator2, pair):
    a, b, call = pair
    person = await call(a, "person/save", name="Alice")
    await call(a, "credential/set", person=person, digit=0, card=555, code="1234")

    def alice():
        return next((r for r in emulator2.state.data["user"] if r["Name"] == "Alice"), None)
    # the user record, its card and its code all reach the peer
    assert await _until(hass, lambda: alice() and alice()["Password"] == "1234")
    assert _pins(emulator) == _pins(emulator2)
    assert alice()["CardNo"] == 555


async def test_sync_rights_and_enable(hass: HomeAssistant, emulator, emulator2, pair):
    a, b, call = pair
    person = await call(a, "person/save", name="Bob")
    await call(a, "credential/set", person=person, digit=0, card=777)
    # wait for the credential sync (rights come with the card), not merely for the name
    assert await _until(hass, lambda: bool(emulator2.state.data["userauthorize"]))
    assert "Bob" in _names(emulator2).values()

    await call(a, "person/enable", person=person, enabled=False)
    assert await _until(hass, lambda: not emulator2.state.data["userauthorize"]
                        and str(person) in b.runtime_data.store.data["disabled"])

    await call(a, "person/enable", person=person, enabled=True)
    assert await _until(hass, lambda: bool(emulator2.state.data["userauthorize"])
                        and str(person) not in b.runtime_data.store.data["disabled"])


async def test_sync_deletions(hass: HomeAssistant, emulator, emulator2, pair):
    a, b, call = pair
    cats = {"0": {"type": "open", "name": "Open", "relay": True, "second": None},
            "3": {"type": "open", "name": "Side", "relay": True, "second": None}}
    await call(a, "categories/save", categories=cats)
    person = await call(a, "person/save", name="Carol")
    await call(a, "credential/set", person=person, digit=0, card=999)
    await call(a, "credential/set", person=person, digit=3, card=888)
    uid3 = a.runtime_data.manager.numbering.user_id(person, 3)
    assert await _until(hass, lambda: any(r["Pin"] == uid3 and r["CardNo"] == 888
                                          for r in emulator2.state.data["user"]))

    # clearing a card on A propagates to B (the edit travels through the scoped replace)
    await call(a, "credential/set", person=person, digit=3, card=None)
    assert await _until(hass, lambda: any(r["Pin"] == uid3 and r["CardNo"] == 0
                                          for r in emulator2.state.data["user"]))

    # deleting the person removes every trace on B
    await call(a, "person/delete", person=person)
    assert await _until(hass, lambda: not emulator2.state.data["user"])


async def test_sync_fingerprint_same_algorithm(hass: HomeAssistant, emulator, emulator2, pair):
    a, b, call = pair
    person = await call(a, "person/save", name="Dan")
    uid = a.runtime_data.manager.numbering.user_id(person, 0)
    # a template enrolled on reader A (both readers use ZKFinger 10)
    emulator.state.data["templatev10"].append(
        {"Size": 10, "UID": 1, "Pin": uid, "FingerID": 6, "Valid": 1,
         "Template": b"fp-template", "Resverd": 0, "EndTag": 0})
    await call(a, "person/save", person=person, name="Dan")            # any change triggers a mirror
    assert await _until(hass, lambda: bool(emulator2.state.data["templatev10"]))
    copied = emulator2.state.data["templatev10"][0]
    assert copied["Pin"] == uid and copied["Template"] == b"fp-template"


async def test_sync_different_numbering_skips(hass: HomeAssistant, emulator, emulator2, pair, monkeypatch):
    import custom_components.zkaccess_native.sync as sync
    seen = []
    monkeypatch.setattr(sync.persistent_notification, "async_create",
                        lambda hass_, message, **kw: seen.append(message))
    a, b, call = pair
    b.runtime_data.store.data["numbering"] = NUMBERING_PLAIN          # no longer compatible
    await call(a, "person/save", name="Eve")
    await hass.async_block_till_done()
    await asyncio.sleep(0.3)
    await hass.async_block_till_done()
    assert "Eve" not in _names(emulator2).values()                   # not synced
    assert any("numérotation" in m for m in seen)


async def test_sync_anti_loop(hass: HomeAssistant, emulator, emulator2, pair):
    """Applying a mirror on the peer must not trigger a mirror back (one pass only)."""
    import custom_components.zkaccess_native.sync as sync
    calls = []
    original = sync.sync_person

    async def counting(hass_, coord, person):
        calls.append(coord.config_entry.title)
        await original(hass_, coord, person)
    sync.sync_person = counting
    try:
        a, b, call = pair
        person = await call(a, "person/save", name="Fay")
        assert await _until(hass, lambda: "Fay" in _names(emulator2).values())
        await asyncio.sleep(0.3)
        await hass.async_block_till_done()
    finally:
        sync.sync_person = original
    # only the source reader ran a sync pass; the peer did not bounce it back
    assert calls == ["Front door"]


async def test_sync_reconcile_on_reconnect(hass: HomeAssistant, emulator, emulator2, pair):
    a, b, call = pair
    # While B is out of the sync group, a change on A is not mirrored to it.
    b.runtime_data.store.data["sync"] = False
    person = await call(a, "person/save", name="Gus")
    await call(a, "credential/set", person=person, digit=0, card=321)
    await hass.async_block_till_done()
    await asyncio.sleep(0.3)
    await hass.async_block_till_done()
    assert "Gus" not in _names(emulator2).values()                   # missed while offline

    # B comes back online: the reconnect hook pulls the missed change from the live peer A.
    b.runtime_data.store.data["sync"] = True
    b.runtime_data._on_reachable_again()

    def gus():
        return next((r for r in emulator2.state.data["user"] if r["Name"] == "Gus"), None)
    assert await _until(hass, lambda: gus() and gus()["CardNo"] == 321)


async def test_sync_enable_reconciles_existing(hass: HomeAssistant, emulator, emulator2, hass_ws_client):
    """Turning sync on from the panel merges the existing people at once."""
    a = await _add_pull(hass, emulator, "EMU0000000001", "Front door")
    b = await _add_pull(hass, emulator2, "EMU0000000002", "Garage")
    b.runtime_data.store.data["sync"] = True                         # peer already participating
    ws = await hass_ws_client(hass)
    call = _caller(ws)
    person = await call(a, "person/save", name="Hugo")               # created before sync is on
    assert "Hugo" not in _names(emulator2).values()
    await call(a, "settings/save", sync=True)                        # enabling triggers the initial merge
    assert await _until(hass, lambda: "Hugo" in _names(emulator2).values())
    await hass.config_entries.async_unload(a.entry_id)
    await hass.config_entries.async_unload(b.entry_id)
    await hass.async_block_till_done()


@pytest.fixture
async def cross(hass, emulator, hass_ws_client):
    """A PullSDK reader (ZKFinger 10) and a PUSH terminal (ZKFinger 13), both sync on."""
    push_port = _free_port()
    term = PushTerminal("SIM0000000001", f"http://127.0.0.1:{push_port}")
    term.start()
    a = await _add_pull(hass, emulator, "EMU0000000001", "Front door")
    f34 = MockConfigEntry(domain=DOMAIN, unique_id="SIM0000000001", title="Garage",
                          data={CONF_PROTOCOL: PROTOCOL_PUSH, CONF_SERIAL: "SIM0000000001",
                                CONF_HOST: "127.0.0.1", CONF_PUSH_PORT: push_port})
    f34.add_to_hass(hass)
    assert await hass.config_entries.async_setup(f34.entry_id)
    await hass.async_block_till_done()
    a.runtime_data.store.data["sync"] = True
    f34.runtime_data.store.data["sync"] = True
    ws = await hass_ws_client(hass)
    yield a, f34, term, _caller(ws)
    await hass.config_entries.async_unload(a.entry_id)
    await hass.config_entries.async_unload(f34.entry_id)
    await hass.async_block_till_done()
    term.stop()


async def test_sync_no_fingerprint_cross_algorithm(hass: HomeAssistant, emulator, cross):
    a, f34, term, call = cross
    person = await call(a, "person/save", name="Ivy")
    uid = a.runtime_data.manager.numbering.user_id(person, 0)
    emulator.state.data["templatev10"].append(
        {"Size": 10, "UID": 1, "Pin": uid, "FingerID": 6, "Valid": 1,
         "Template": b"fp-template", "Resverd": 0, "EndTag": 0})
    await call(a, "credential/set", person=person, digit=0, card=4242)
    # the user and card reach the F34, but not the fingerprint (V10 -> V13 incompatible)
    assert await _until(hass, lambda: any(r["name"] == "Ivy" for r in term.tables["user"]))
    assert not term.tables.get("biodata")


# ---------------------------------------------------------------- MA500 + F34 Lite in V10
# Regression tests for the evening of 2026-12-12: a full sync between an MA500 (templates
# numbered by slot) and an F34 Lite in ZKFinger 10 (templates numbered by finger) left 14
# duplicate templates on the MA500, shown as phantom fingers on the F34; a change made on
# the F34 erased the person's rights on the MA500 (the F34 announces its userauthorize
# records but never posts them); a sync from the MA500 failed on its legacy "template" table.

@pytest.fixture
async def ma500_f34(hass, emulator, hass_ws_client, monkeypatch):
    import pyzkaccess_native.push as push
    monkeypatch.setattr(push, "LATE_ROWS_SECONDS", 0.3)
    push_port = _free_port()
    term = PushTerminal("SIM0000000010", f"http://127.0.0.1:{push_port}", fp_version=10)
    term.silent_tables.add("userauthorize")          # as the real F34 Lite (firmware 2.1.15)
    term.start()
    a = await _add_pull(hass, emulator, "EMU0000000001", "MA500")
    f34 = MockConfigEntry(domain=DOMAIN, unique_id="SIM0000000010", title="F34",
                          data={CONF_PROTOCOL: PROTOCOL_PUSH, CONF_SERIAL: "SIM0000000010",
                                CONF_HOST: "127.0.0.1", CONF_PUSH_PORT: push_port})
    f34.add_to_hass(hass)
    assert await hass.config_entries.async_setup(f34.entry_id)
    await hass.async_block_till_done()
    ws = await hass_ws_client(hass)
    yield a, f34, term, _caller(ws)
    await hass.config_entries.async_unload(a.entry_id)
    await hass.config_entries.async_unload(f34.entry_id)
    await hass.async_block_till_done()
    term.stop()


def _tpl(pin, fid, data, uid=1):
    return {"Size": len(data), "UID": uid, "Pin": pin, "FingerID": fid, "Valid": 1,
            "Template": data, "Resverd": 0, "EndTag": 0}


async def _person_on_ma500(a, emulator, call):
    """A person with two fingers enrolled on the MA500, numbered by slot (0, 1) and placed
    on the right index (6) and right middle finger (7), plus a card (and so door rights)."""
    person = await call(a, "person/save", name="Cedric")
    await call(a, "credential/set", person=person, digit=0, card=4242)
    uid = a.runtime_data.manager.numbering.user_id(person, 0)
    slot = next(r["UID"] for r in emulator.state.data["user"] if r["Pin"] == uid)
    emulator.state.data["templatev10"] += [_tpl(uid, 0, b"index", slot), _tpl(uid, 1, b"middle", slot)]
    store = a.runtime_data.store
    store.set_physical_finger(uid, 0, 6)
    store.set_physical_finger(uid, 1, 7)
    store.save()
    await a.runtime_data.async_refresh_snapshot(silent=True)
    return person, uid


def _ma500_templates(emulator, uid):
    return sorted((r["FingerID"], bytes(r["Template"])) for r in emulator.state.data["templatev10"]
                  if r["Pin"] == uid)


def _f34_templates(term, uid):
    import base64
    return sorted((int(r["fingerid"]), base64.b64decode(r["template"]))
                  for r in term.tables.get("templatev10", []) if r["pin"] == str(uid))


async def test_full_sync_both_ways_leaves_no_duplicate(hass: HomeAssistant, emulator, ma500_f34):
    """Sync switched on on both readers (merge both ways): each finger ends up once on each
    reader, numbered by finger, and the MA500 still knows which finger each one is."""
    a, f34, term, call = ma500_f34
    person, uid = await _person_on_ma500(a, emulator, call)
    f34.runtime_data.store.data["sync"] = True
    await call(a, "settings/save", sync=True)        # merge MA500 -> F34
    assert await _until(hass, lambda: len(_f34_templates(term, uid)) == 2)
    await asyncio.sleep(0.5)
    await hass.async_block_till_done()
    import custom_components.zkaccess_native.sync as sync
    await sync.reconcile(hass, a.runtime_data)       # and once more each way
    await sync.reconcile(hass, f34.runtime_data)
    await hass.async_block_till_done()

    assert _f34_templates(term, uid) == [(6, b"index"), (7, b"middle")]
    ma500 = _ma500_templates(emulator, uid)
    assert sorted(t for _f, t in ma500) == [b"index", b"middle"], ma500      # no duplicate
    store = a.runtime_data.store
    assert {store.physical_finger(uid, f) for f, _t in ma500} == {6, 7}


async def test_change_on_f34_keeps_rights_on_ma500(hass: HomeAssistant, emulator, ma500_f34):
    """The F34 cannot read its rights back: a change made there must not erase the
    person's rights on the MA500."""
    a, f34, term, call = ma500_f34
    person, uid = await _person_on_ma500(a, emulator, call)
    f34.runtime_data.store.data["sync"] = True
    await call(a, "settings/save", sync=True)
    assert await _until(hass, lambda: any(r["name"] == "Cedric" for r in term.tables["user"]))
    assert any(r["Pin"] == uid for r in emulator.state.data["userauthorize"])

    await call(f34, "person/save", person=person, name="Cedric V")      # mirrored F34 -> MA500
    assert await _until(hass, lambda: any(r["Name"] == "Cedric V" for r in emulator.state.data["user"]))
    await asyncio.sleep(0.3)
    await hass.async_block_till_done()
    assert any(r["Pin"] == uid for r in emulator.state.data["userauthorize"])   # rights kept


async def test_finger_deleted_on_ma500_is_deleted_on_f34(hass: HomeAssistant, emulator, ma500_f34):
    """A live change (scoped replace) leaves the F34 with exactly the MA500's fingers."""
    a, f34, term, call = ma500_f34
    person, uid = await _person_on_ma500(a, emulator, call)
    f34.runtime_data.store.data["sync"] = True
    await call(a, "settings/save", sync=True)
    assert await _until(hass, lambda: len(_f34_templates(term, uid)) == 2)
    await call(a, "finger/delete", user_id=uid, finger_id=0)             # the index (slot 0)
    assert await _until(hass, lambda: _f34_templates(term, uid) == [(7, b"middle")])


async def test_sync_reads_only_templatev10(hass: HomeAssistant, emulator, emulator2, pair, monkeypatch):
    """The MA500's legacy "template" table (a firmware cache it cannot always encode) is
    never read by the sync."""
    import custom_components.zkaccess_native.sync as sync
    read = []
    original = sync.zk_backup.backup

    def spy(dev, tables=None, **kw):
        read.append(list(tables or []))
        return original(dev, tables=tables, **kw)
    monkeypatch.setattr(sync.zk_backup, "backup", spy)
    a, b, call = pair
    assert "template" in a.runtime_data.client.tables()           # the table exists...
    await call(a, "person/save", name="Hal")
    assert await _until(hass, lambda: "Hal" in _names(emulator2).values())
    assert read and all("template" not in t for t in read), read  # ...but is never read
    assert all("templatev10" in t for t in read)                  # same algorithm: templates
