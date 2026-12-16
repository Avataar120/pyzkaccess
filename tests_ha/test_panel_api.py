"""Panel WebSocket API: people, categories, credentials, enrollment, events, backups."""
import pytest
from homeassistant.const import CONF_HOST, CONF_PASSWORD, CONF_PORT
from homeassistant.core import HomeAssistant
from pytest_homeassistant_custom_component.common import MockConfigEntry, async_capture_events
from pyzkaccess_native import Template, ZKAccess

from custom_components.zkaccess_native.const import DOMAIN, EVENT_ACCESS
from custom_components.zkaccess_native.installation import installation
from conftest import remigrate


@pytest.fixture
async def setup(hass: HomeAssistant, emulator, hass_ws_client):
    entry = MockConfigEntry(domain=DOMAIN, unique_id="EMU0000000001", title="Front door",
                            data={CONF_HOST: "127.0.0.1", CONF_PORT: emulator.port, CONF_PASSWORD: ""})
    entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    ws = await hass_ws_client(hass)
    n = {"id": 0}

    async def call(type_, **kw):
        n["id"] += 1
        await ws.send_json({"id": n["id"], "type": f"{DOMAIN}/{type_}", "entry_id": entry.entry_id, **kw})
        msg = await ws.receive_json()
        assert msg["success"], msg
        return msg["result"]

    yield entry, call
    await hass.config_entries.async_unload(entry.entry_id)


async def poll(hass, entry):
    await entry.runtime_data.async_refresh()
    await hass.async_block_till_done()


async def test_people_categories_and_events(hass: HomeAssistant, emulator, setup):
    entry, call = setup
    await call("categories/save", categories={
        "0": {"type": "open", "name": "Open", "relay": True, "second": 9},
        "3": {"type": "arm", "name": "Arm", "relay": False},
        "9": {"type": "custom", "name": "Close + arm", "relay": False}})
    person = await call("person/save", name="Alice")
    assert person == 1
    await call("credential/set", person=1, digit=0, card=555, code="1234")
    await call("credential/set", person=1, digit=3, code="1234")
    state = await call("state", refresh=True)
    alice = state["snapshot"]["persons"][0]
    assert alice["name"] == "Alice"
    cats = {c["digit"]: c for c in alice["categories"]}
    assert cats[0]["user_id"] == 10 and cats[0]["card"] == 555 and cats[0]["authorized"]
    assert cats[3]["user_id"] == 13 and cats[3]["has_code"] and not cats[3]["authorized"]
    assert emulator.state.data["user"][1]["Name"] == "Alice"     # name copied to the new category

    events = async_capture_events(hass, EVENT_ACCESS)
    emulator.state.push_event(0, user_id=10, card=555)        # card opens (relay category)
    emulator.state.push_event(23, user_id=13)                 # refused by the device: no rights
    await poll(hass, entry)
    first, second = events[-2].data, events[-1].data
    assert first["result"] == "granted" and first["person_name"] == "Alice" and first["method"] == "card"
    assert second["result"] == "action" and second["category"] == "Arm"

    emulator.state.push_event(0, user_id=10, card=555)        # double badge -> second category
    await poll(hass, entry)
    assert events[-1].data["category"] == "Close + arm" and events[-1].data["gesture"] == "double"

    await call("person/enable", person=1, enabled=False)
    assert not any(a["Pin"] == 10 for a in emulator.state.data["userauthorize"])
    emulator.state.push_event(23, user_id=13)
    await poll(hass, entry)
    assert events[-1].data["result"] == "denied"
    await call("person/enable", person=1, enabled=True)
    assert any(a["Pin"] == 10 for a in emulator.state.data["userauthorize"])

    history = await call("history")
    assert history[0]["result"] == "denied"


async def test_enrollment_unassigned_and_fingers(hass: HomeAssistant, emulator, setup):
    entry, call = setup
    inst = installation(hass)
    await call("categories/save", categories={"0": {"type": "open", "name": "Open", "relay": True},
                                              "8": {"type": "custom", "name": "Garage", "relay": False}})
    await call("person/save", person=12, name="Bob")
    started = await call("enroll/start", person=12, digit=8, physical=6)
    assert started["user_id"] == 128
    # UserID 128 is new: created in the background, typed on the keypad once ready
    assert started["state"] == "preparing"
    await hass.async_block_till_done()
    # The keypad enrollment, simulated directly on the device.
    with ZKAccess("127.0.0.1", emulator.port) as dev:
        dev.save_template(Template(user_id=128, finger_id=0, template=b"F" * 32))
    await poll(hass, entry)
    await inst.async_pass(entry.entry_id)                 # written back at its physical number
    bob = (await call("state", refresh=True))["snapshot"]["persons"][0]
    garage = next(c for c in bob["categories"] if c["digit"] == 8)
    assert garage["fingers"] == [{"finger_id": 6, "size": 32, "physical": 6}]
    assert inst.ref.data["quarantine"] == []

    placed = await call("finger/update", user_id=128, finger_id=6, physical=7)  # rewrites FingerID on the device
    assert placed == [128, 7]
    bob = (await call("state"))["snapshot"]["persons"][0]
    assert next(c for c in bob["categories"] if c["digit"] == 8)["fingers"][0] == {
        "finger_id": 7, "size": 32, "physical": 7}
    with ZKAccess("127.0.0.1", emulator.port) as dev:   # the device really moved the template to slot 7
        assert [t.finger_id for t in dev.get_templates(128)] == [7]

    moved = await call("finger/update", user_id=128, finger_id=7, digit=0)
    assert moved == [120, 7]
    bob = (await call("state"))["snapshot"]["persons"][0]
    assert next(c for c in bob["categories"] if c["digit"] == 0)["fingers"][0]["physical"] == 7

    with ZKAccess("127.0.0.1", emulator.port) as dev:      # a user created on the keypad
        from pyzkaccess_native import User
        dev.save_user(User(user_id=6, name="", card_no=777))
    await call("state", refresh=True)
    await inst.async_pass(entry.entry_id)
    q = inst.ref.data["quarantine"]
    assert [(x["kind"], x["card"]) for x in q] == [("card", 777)]     # to assign, off the reader
    assert 6 not in [u["Pin"] for u in emulator.state.data["user"]]
    inst.ref.quarantine_assign(q[0]["id"], 12, 8)
    await inst.async_change(lambda ref: None)
    garage = next(c for c in (await call("state", refresh=True))["snapshot"]["persons"][0]["categories"]
                  if c["digit"] == 8)
    assert garage["card"] == 777

    await call("person/delete", person=12)
    assert (await call("state", refresh=True))["snapshot"]["persons"] == []


async def test_finger_place_renumbers_and_swaps(hass: HomeAssistant, emulator, setup):
    entry, call = setup
    await call("categories/save", categories={"0": {"type": "open", "name": "Open", "relay": True}})
    await call("person/save", person=12, name="Bob")
    with ZKAccess("127.0.0.1", emulator.port) as dev:   # two fingers at keypad slots 0 and 1
        dev.save_template(Template(user_id=120, finger_id=0, template=b"A" * 32))
        dev.save_template(Template(user_id=120, finger_id=1, template=b"B" * 32))
    await remigrate(hass, entry)

    def dev_slots():
        with ZKAccess("127.0.0.1", emulator.port) as dev:
            return {t.finger_id: t.template[:1] for t in dev.get_templates(120)}

    # Assign slot 0 -> physical 6 (free): the device rewrites the FingerID to 6.
    assert await call("finger/update", user_id=120, finger_id=0, physical=6) == [120, 6]
    assert dev_slots() == {6: b"A", 1: b"B"}
    # Assign slot 1 -> physical 6 (held by A, already aligned): swap. B takes slot 6, A yields its label.
    assert await call("finger/update", user_id=120, finger_id=1, physical=6) == [120, 6]
    assert dev_slots() == {6: b"B", 1: b"A"}
    fingers = {f["finger_id"]: f["physical"]
               for c in (await call("state", refresh=True))["snapshot"]["persons"][0]["categories"]
               for f in c["fingers"]}
    assert fingers == {6: 6, 1: None}   # B (slot 6) = physical 6 ; A displaced to slot 1, unlabelled


async def test_door_and_backups(hass: HomeAssistant, emulator, setup):
    entry, call = setup
    door = await call("door/get")
    assert door["settings"]["relay_seconds"] == 5
    await call("door/set", settings={"relay_seconds": 3})
    assert emulator.state.params["Door1Drivertime"] == "3"
    await call("door/control", action="open", seconds=2)
    assert emulator.state.controls[-1] == (1, 1, 1, 2, 0)

    await call("person/save", name="Carol")
    name = await call("backup/create")
    backups = await call("backup/list")
    assert backups[0]["name"] == name and backups[0]["users"] == 1
    await call("person/delete", person=1)
    await call("backup/restore", name=name, mode="replace")
    assert (await call("state", refresh=True))["snapshot"]["persons"][0]["name"] == "Carol"


async def test_phones_toggle_and_connectivity(hass: HomeAssistant, emulator, setup):
    entry, call = setup
    await call("categories/save", categories={
        "0": {"type": "open", "name": "Open", "relay": True, "second": 9},
        "3": {"type": "arm", "name": "Arm", "relay": False},
        "4": {"type": "disarm", "name": "Disarm", "relay": False},
        "5": {"type": "toggle", "name": "Alarm toggle", "relay": False,
              "entity_id": "alarm_control_panel.home", "on": 4, "off": 3},
        "9": {"type": "custom", "name": "Close + arm", "relay": False}})
    await call("person/save", person=12, name="Alice")
    await call("tags/save", tags={"tag-entrance": {"door": 1}})
    await call("phone/pair_start", person=12, digit=0)

    events = async_capture_events(hass, EVENT_ACCESS)
    hass.bus.async_fire("tag_scanned", {"tag_id": "tag-entrance", "device_id": "phone-1"})
    await hass.async_block_till_done()
    alice = (await call("state"))["snapshot"]["persons"][0]
    assert alice["phones"][0]["device_id"] == "phone-1" and alice["phones"][0]["digit"] == 0
    assert events == []                                       # pairing scan is not an access

    hass.bus.async_fire("tag_scanned", {"tag_id": "tag-entrance", "device_id": "phone-1"})
    await hass.async_block_till_done()
    ev = events[-1].data
    assert ev["result"] == "granted" and ev["method"] == "phone" and ev["person_name"] == "Alice"
    assert emulator.state.controls[-1][:3] == (1, 1, 1)       # relay category: the door is released
    n = len(events)
    await poll(hass, entry)                                   # the device echoes it as a remote opening (8)
    assert len(events) == n                                   # ... which is not a second access
    history = await call("history", limit=5)
    assert [h["method"] for h in history[:1]] == ["phone"] and all(h.get("event") != 8 for h in history)

    hass.bus.async_fire("tag_scanned", {"tag_id": "tag-entrance", "device_id": "phone-1"})
    await hass.async_block_till_done()
    assert events[-1].data["category"] == "Close + arm" and events[-1].data["gesture"] == "double"

    await call("phone/update", device_id="phone-1", digit=5)  # toggle category
    hass.states.async_set("alarm_control_panel.home", "disarmed")
    hass.bus.async_fire("tag_scanned", {"tag_id": "tag-entrance", "device_id": "phone-1"})
    await hass.async_block_till_done()
    assert events[-1].data["category"] == "Arm" and events[-1].data["toggle"] is True
    hass.states.async_set("alarm_control_panel.home", "armed_away")
    entry.runtime_data._repeat._last.clear()
    hass.bus.async_fire("tag_scanned", {"tag_id": "tag-entrance", "device_id": "phone-1"})
    await hass.async_block_till_done()
    assert events[-1].data["category"] == "Disarm" and events[-1].data["result"] == "action"

    await call("person/enable", person=12, enabled=False)
    entry.runtime_data._repeat._last.clear()
    hass.bus.async_fire("tag_scanned", {"tag_id": "tag-entrance", "device_id": "phone-1"})
    hass.bus.async_fire("tag_scanned", {"tag_id": "tag-entrance", "device_id": "stranger"})
    await hass.async_block_till_done()
    assert [e.data["result"] for e in events[-2:]] == ["denied", "denied"]
    hass.bus.async_fire("tag_scanned", {"tag_id": "other-tag", "device_id": "phone-1"})
    await hass.async_block_till_done()
    assert len(events) == 6                                   # tags not declared are ignored

    await call("phone/remove", device_id="phone-1")
    assert (await call("state"))["snapshot"]["persons"][0]["phones"] == []

    assert hass.states.get("binary_sensor.front_door_connected").state == "on"
    from custom_components.zkaccess_native.diagnostics import async_get_config_entry_diagnostics
    diag = await async_get_config_entry_diagnostics(hass, entry)
    assert diag["settings"]["tags"] == 1 and diag["entry"]["data"]["host"] == "**REDACTED**"


async def test_toggle_needs_valid_targets(hass: HomeAssistant, emulator, setup, hass_ws_client):
    entry, call = setup
    ws = await hass_ws_client(hass)
    await ws.send_json({"id": 1, "type": f"{DOMAIN}/categories/save", "entry_id": entry.entry_id,
                        "categories": {"0": {"type": "open", "name": "Open", "relay": True},
                                       "5": {"type": "toggle", "name": "T", "entity_id": "x.y", "on": 6, "off": 0}}})
    msg = await ws.receive_json()
    assert not msg["success"]


async def test_identify_finger(hass: HomeAssistant, emulator, setup):
    entry, call = setup
    coord = entry.runtime_data
    await call("categories/save", categories={"0": {"type": "open", "name": "Open", "relay": True},
                                              "8": {"type": "custom", "name": "Garage", "relay": True}})
    await call("person/save", person=12, name="Bob")
    with ZKAccess("127.0.0.1", emulator.port) as dev:
        from pyzkaccess_native import User
        for uid in (120, 128):
            dev.save_user(User(user_id=uid, name="Bob"))
        dev.save_template(Template(user_id=120, finger_id=0, template=b"A" * 32))
        dev.save_template(Template(user_id=120, finger_id=1, template=b"B" * 32))
        dev.save_template(Template(user_id=128, finger_id=0, template=b"G" * 32))
    await remigrate(hass, entry)
    events = async_capture_events(hass, EVENT_ACCESS)
    notices = []
    from homeassistant.helpers.dispatcher import async_dispatcher_connect
    from custom_components.zkaccess_native.coordinator import signal_changed
    async_dispatcher_connect(hass, signal_changed(entry.entry_id),
                             lambda msg=None: msg and "identify" in msg and notices.append(msg["identify"]))

    def templates():
        with ZKAccess("127.0.0.1", emulator.port) as dev:
            return sorted((t.user_id, t.finger_id, t.template[:1]) for t in dev.get_templates())

    def fingers(state, uid):
        cat = next(c for c in state["snapshot"]["persons"][0]["categories"] if c["user_id"] == uid)
        return {f["finger_id"]: f["physical"] for f in cat["fingers"]}

    # A UserID with one fingerprint: identified at once, no write on the device.
    assert (await call("identify/start", person=12, physical=3))["state"] == "waiting"
    emulator.state.push_event(14, user_id=128)
    await poll(hass, entry)
    found = notices[-1]
    assert found["state"] == "found" and found["user_id"] == 128 and found["found_person"] == 12
    # Nothing is placed before confirmation; the current assignment and category are given.
    assert found["current_physical"] is None and found["digit"] == 8
    assert fingers(await call("state"), 128) == {0: None}
    await call("finger/update", user_id=128, finger_id=0, physical=3)   # the panel's "Confirm"
    assert fingers(await call("state"), 128) == {3: 3}      # FingerID rewritten to the physical finger
    with ZKAccess("127.0.0.1", emulator.port) as dev:
        assert [t.finger_id for t in dev.get_templates(128)] == [3]
    # Identified again: the current finger is reported (the panel's default choice).
    await call("identify/start", person=12)
    emulator.state.push_event(14, user_id=128)
    await poll(hass, entry)
    assert notices[-1]["state"] == "found" and notices[-1]["current_physical"] == 3

    # Several fingerprints: each is isolated on a temporary UserID, then put back.
    before = templates()
    await call("identify/start", person=12, physical=6)
    emulator.state.push_event(14, user_id=120)
    await poll(hass, entry)
    await hass.async_block_till_done()
    assert notices[-1]["state"] == "again"
    isolated = templates()
    assert [t for t in isolated if t[0] == 120] == []
    temp = next(t[0] for t in isolated if t[0] >= 9990 and t[2] == b"B")
    assert coord.store.data["identify_pending"]["user_id"] == 120
    state = await call("state", refresh=True)       # temporary UserIDs stay hidden
    assert all(c["user_id"] < 9990 for p in state["snapshot"]["persons"] for c in p["categories"])
    assert state["snapshot"]["unassigned"] == []
    # The view is frozen meanwhile: the isolated fingerprints are still shown on their UserID.
    assert fingers(state, 120) == {0: None, 1: None}
    await poll(hass, entry)
    assert fingers(await call("state"), 120) == {0: None, 1: None}
    # Readings that do not conclude (copy not matched yet, former owner, one other UserID)
    # ask again instead of reporting another finger; the same other UserID twice does.
    for uid, event in ((0, 34), (120, 14), (128, 14)):
        emulator.state.push_event(event, user_id=uid)
        await poll(hass, entry)
        assert notices[-1]["state"] == "notyet"
    emulator.state.push_event(14, user_id=128)
    await poll(hass, entry)
    assert notices[-1]["state"] == "other"
    emulator.state.push_event(23, user_id=temp)     # recognized, no rights
    await poll(hass, entry)
    await hass.async_block_till_done()
    assert notices[-1]["state"] == "found" and (notices[-1]["user_id"], notices[-1]["finger_id"]) == (120, 1)
    assert templates() == before
    assert "identify_pending" not in coord.store.data
    assert notices[-1]["current_physical"] is None
    assert fingers(await call("state", refresh=True), 120) == {0: None, 1: None}

    # Cancelled while isolated: everything is put back.
    await call("identify/start", person=12)
    emulator.state.push_event(14, user_id=120)
    await poll(hass, entry)
    await hass.async_block_till_done()
    assert templates() != before
    await call("identify/cancel")
    assert templates() == before and "identify_pending" not in coord.store.data

    # Another person's finger with several fingerprints: refused at the first reading,
    # nothing isolated on the device.
    await call("person/save", person=13, name="Carol")
    await call("identify/start", person=13)
    emulator.state.push_event(14, user_id=120)
    await poll(hass, entry)
    await hass.async_block_till_done()
    assert notices[-1]["state"] == "found" and notices[-1]["found_person"] == 12
    assert notices[-1]["finger_id"] is None and notices[-1]["user_id"] == 120
    assert templates() == before and "identify_pending" not in coord.store.data
    assert coord.identify is None

    # Identification never reaches the automations; normal events do again afterwards.
    assert events == []
    emulator.state.push_event(14, user_id=128)
    await poll(hass, entry)
    assert len(events) == 1 and events[0].data["user_id"] == 128


async def test_identify_restored_after_restart(hass: HomeAssistant, emulator, setup):
    entry, call = setup
    await call("person/save", person=12, name="Bob")
    with ZKAccess("127.0.0.1", emulator.port) as dev:
        from pyzkaccess_native import User
        dev.save_user(User(user_id=120, name="Bob"))
        dev.save_template(Template(user_id=120, finger_id=0, template=b"A" * 32))
        dev.save_template(Template(user_id=120, finger_id=2, template=b"C" * 32))
    await call("state", refresh=True)
    await call("identify/start", person=12)
    emulator.state.push_event(14, user_id=120)
    await poll(hass, entry)
    await hass.async_block_till_done()
    assert entry.runtime_data.store.data.get("identify_pending")
    # Home Assistant stops in the middle: unloading puts the fingerprints back.
    assert await hass.config_entries.async_reload(entry.entry_id)
    await hass.async_block_till_done()
    with ZKAccess("127.0.0.1", emulator.port) as dev:
        assert sorted((t.user_id, t.finger_id) for t in dev.get_templates()) == [(120, 0), (120, 2)]
        assert [u.user_id for u in dev.get_users() if u.user_id >= 9990] == []


async def test_response_chart_data(hass: HomeAssistant, emulator, setup):
    """The panel's response time chart: sensor entity (read from the recorder), threshold, reboots."""
    entry, call = setup
    state = await call("state")
    assert state["response_entity"].startswith("sensor.") and state["slow_threshold"] == 0.5
    assert state["restart_history"] == []
    await call("device/restart")
    entry.runtime_data._boot_until = None
    state = await call("state")
    assert [r["reason"] for r in state["restart_history"]] == ["panel"]


async def test_poll_interval_setting(hass: HomeAssistant, emulator, setup):
    entry, call = setup
    coord = entry.runtime_data
    assert (await call("state"))["settings"]["poll_interval"] == 1.0
    await call("settings/save", poll_interval=0.3)
    await hass.async_block_till_done()
    assert entry.runtime_data is coord                  # applied live, no reload
    assert coord.update_interval.total_seconds() == 0.3
    assert entry.options["poll_interval"] == 0.3
    assert (await call("state"))["settings"]["poll_interval"] == 0.3
    await call("settings/save", poll_interval=3)
    await hass.async_block_till_done()
    assert coord.update_interval.total_seconds() == 3
    for bad in (0.2, 3.5):                              # out of range: refused
        with pytest.raises(AssertionError):
            await call("settings/save", poll_interval=bad)
    assert coord.update_interval.total_seconds() == 3


async def test_category_switched_off_for_a_person(hass: HomeAssistant, emulator, setup):
    entry, call = setup
    await call("categories/save", categories={"0": {"type": "open", "name": "Open", "relay": True},
                                              "8": {"type": "custom", "name": "Garage", "relay": False}})
    await call("person/save", person=12, name="Bob")
    with ZKAccess("127.0.0.1", emulator.port) as dev:
        from pyzkaccess_native import User
        for uid in (120, 128):
            dev.save_user(User(user_id=uid, name="Bob", card_no=5000 + uid))
        dev.grant(120, 1, 1)
    await remigrate(hass, entry)
    events = async_capture_events(hass, EVENT_ACCESS)

    def rights(uid):
        with ZKAccess("127.0.0.1", emulator.port) as dev:
            return dev.get_authorizations(uid)

    # Relay-less category: the device refuses (23), the integration reports an action.
    emulator.state.push_event(23, user_id=128)
    await poll(hass, entry)
    assert events[-1].data["result"] == "action" and events[-1].data["category"] == "Garage"

    await call("person/category_enable", person=12, digit=8, enabled=False)
    await call("person/category_enable", person=12, digit=0, enabled=False)
    bob = (await call("state"))["snapshot"]["persons"][0]
    assert bob["categories_off"] == [0, 8]
    assert rights(120) == []                                  # the device refuses it now
    emulator.state.push_event(23, user_id=120)
    emulator.state.push_event(23, user_id=128)
    await poll(hass, entry)
    assert [e.data["result"] for e in events[-2:]] == ["denied", "denied"]

    # Disabling then enabling the whole person keeps the category off.
    await call("person/enable", person=12, enabled=False)
    await call("person/category_enable", person=12, digit=0, enabled=True)
    assert rights(120) == []                                  # person still disabled
    await call("person/enable", person=12, enabled=True)
    assert len(rights(120)) == 1                              # category 0 back on with the person
    await call("person/category_enable", person=12, digit=8, enabled=True)
    assert rights(128) == []                                  # relay-less: never a device right
    emulator.state.push_event(14, user_id=120)
    emulator.state.push_event(23, user_id=128)
    emulator.state.push_event(34, user_id=0)                  # unknown finger
    await poll(hass, entry)
    assert [e.data["result"] for e in events[-3:]] == ["granted", "action", "denied"]
    assert events[-1].data["person"] is None


async def test_panel_title_setting(hass: HomeAssistant, emulator, setup, monkeypatch):
    from custom_components.zkaccess_native import panel
    entry, call = setup
    titles, removed = [], []

    async def fake_register(hass_, **kw):
        titles.append(kw["sidebar_title"])
    monkeypatch.setattr(panel.panel_custom, "async_register_panel", fake_register)
    monkeypatch.setattr(panel.frontend, "async_remove_panel", lambda hass_, url: removed.append(url))
    hass.config.components.add("frontend")
    hass.data.pop("zkaccess_native_panel_registered", None)
    hass.data["zkaccess_native_static_registered"] = True       # no HTTP server in tests
    await panel.async_register_panel(hass, "1", entry.runtime_data.store.data.get("panel_title"))
    assert titles == ["Access control"]
    await call("settings/save", panel_title="Contrôle d'accès")
    await hass.async_block_till_done()
    assert titles[-1] == "Contrôle d'accès" and removed == ["zkaccess-native"]
    assert (await call("state"))["settings"]["panel_title"] == "Contrôle d'accès"
    await call("settings/save", panel_title="  ")                 # empty: back to the default
    await hass.async_block_till_done()
    assert titles[-1] == "Access control"


async def test_identify_exchanges_are_few(hass: HomeAssistant, emulator, setup):
    """Each exchange costs ~0.5 s on some readers: the isolation must stay short."""
    entry, call = setup
    coord = entry.runtime_data
    await call("person/save", person=12, name="Bob")
    with ZKAccess("127.0.0.1", emulator.port) as dev:
        from pyzkaccess_native import User
        dev.save_user(User(user_id=120, name="Bob"))
        for f in range(4):
            dev.save_template(Template(user_id=120, finger_id=f, template=bytes([65 + f]) * 32))
    counter = {"n": 0}
    original = coord.client._exchange

    def counting(*args, **kwargs):
        counter["n"] += 1
        return original(*args, **kwargs)
    coord.client._exchange = counting

    def run(func, *args):
        counter["n"] = 0
        with coord.client.lock:
            result = func(*args)
        return result, counter["n"]

    (mapping, templates, slot), copy_n = await hass.async_add_executor_job(run, coord.manager.identify_copy, 120)
    _, hide_n = await hass.async_add_executor_job(run, coord.manager.identify_hide, 120)
    _, restore_n = await hass.async_add_executor_job(run, coord.manager.identify_restore, 120, mapping, templates, slot)
    coord.client._exchange = original
    # + 3 exchanges for the journal on each side (users, templates with data, rights).
    assert (copy_n, hide_n, restore_n) == (3 + 3 + 2 * 4, 1, 2 + 3 * 4 + 3)
    with ZKAccess("127.0.0.1", emulator.port) as dev:
        assert sorted((t.finger_id, t.template[:1]) for t in dev.get_templates(120)) == [
            (0, b"A"), (1, b"B"), (2, b"C"), (3, b"D")]
        assert [u.user_id for u in dev.get_users() if u.user_id >= 9990] == []


async def test_four_door_panel(hass: HomeAssistant, emulator, hass_ws_client):
    """Issue #1: a C3-400 has 4 doors; the panel only reached door 1."""
    from homeassistant.exceptions import ServiceValidationError
    from homeassistant.helpers import device_registry as dr
    emulator.state.params.update({"LockCount": "4", "ReaderCount": "4", "Door4Drivertime": "7"})
    entry = MockConfigEntry(domain=DOMAIN, unique_id="EMU0000000001", title="C3",
                            data={CONF_HOST: "127.0.0.1", CONF_PORT: emulator.port, CONF_PASSWORD: ""})
    entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    ws = await hass_ws_client(hass)

    async def send(type_, **kw):
        send.n += 1
        await ws.send_json({"id": send.n, "type": f"{DOMAIN}/{type_}", "entry_id": entry.entry_id, **kw})
        return await ws.receive_json()
    send.n = 0

    state = (await send("state"))["result"]
    assert state["device"]["doors"] == 4 and [d["door"] for d in state["door_status"]] == [1, 2, 3, 4]
    assert (await send("door/get", door=4))["result"]["settings"]["relay_seconds"] == 7
    assert (await send("door/set", door=4, settings={"relay_seconds": 9}))["success"]
    assert emulator.state.params["Door4Drivertime"] == "9" and emulator.state.params["Door1Drivertime"] == "5"
    assert (await send("door/control", door=3, action="open", seconds=2))["success"]
    assert emulator.state.controls[-1][1] == 3
    for msg in (await send("door/get", door=5), await send("door/set", door=0, settings={}),
                await send("door/control", door=5, action="open")):
        assert not msg["success"] and "does not exist" in msg["error"]["message"]
    assert (await send("door/control", door=1, action="cancel_alarm"))["success"]
    device = dr.async_get(hass).async_get_device({(DOMAIN, "EMU0000000001")})
    with pytest.raises(ServiceValidationError):
        await hass.services.async_call(DOMAIN, "open_door", {"device_id": device.id, "door": 5}, blocking=True)
    assert len(hass.states.async_entity_ids("button")) >= 4

    # Linkage event (code 6) after an unknown card on door 4: card field = linkage ID 1.
    events = async_capture_events(hass, EVENT_ACCESS)
    emulator.state.push_event(27, card=13997583, door=4, verify=4)
    emulator.state.push_event(6, card=1, door=4, verify=27, in_out=2)
    await entry.runtime_data.async_refresh()
    await hass.async_block_till_done()
    assert [(e.data["event"], e.data["door"]) for e in events][-2:] == [(27, 4), (6, 4)]
    history = entry.runtime_data.store.data["history"]
    assert history[-2]["card"] == 13997583 and history[-1]["card"] is None
    await hass.config_entries.async_unload(entry.entry_id)
