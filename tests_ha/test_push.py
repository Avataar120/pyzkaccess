"""PUSH terminals (F34 Lite in A&C PUSH) in Home Assistant, against the simulated terminal."""
import asyncio
import socket
import time

import pytest
from homeassistant import config_entries
from homeassistant.const import CONF_HOST
from homeassistant.core import HomeAssistant
from homeassistant.data_entry_flow import FlowResultType
from pytest_homeassistant_custom_component.common import MockConfigEntry, async_capture_events
from pyzkaccess_native import DiscoveredDevice
from pyzkaccess_native import web as zkweb
from pyzkaccess_native.push_emulator import PushTerminal
from pyzkaccess_native.web_emulator import WebSimulator

from custom_components.zkaccess_native.const import (CONF_PROTOCOL, CONF_PUSH_PORT, CONF_SERIAL, DOMAIN,
                                                     EVENT_ACCESS, PROTOCOL_PUSH)

SERIAL = "SIM0000000001"


def _free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


@pytest.fixture
def push_port(socket_enabled):
    return _free_port()


@pytest.fixture
def terminal(push_port):
    term = PushTerminal(SERIAL, f"http://127.0.0.1:{push_port}")
    # two people already on the terminal (categories numbering: person 1 = UserIDs 10-19)
    term._update("user", {"pin": "10", "name": "Alice"})
    term._update("userauthorize", {"pin": "10", "authorizetimezoneid": "1", "authorizedoorid": "1", "devid": "1"})
    term._update("biodata", {"pin": "10", "no": "0", "index": "0", "valid": "1", "duress": "0", "type": "1",
                             "majorver": "13", "minorver": "0", "format": "0", "tmp": "dGVtcGxhdGU="})
    term.start()                       # retries until the server listens
    yield term
    term.stop()


async def _setup(hass, push_port):
    entry = MockConfigEntry(domain=DOMAIN, unique_id=SERIAL, title="Garage",
                            data={CONF_PROTOCOL: PROTOCOL_PUSH, CONF_SERIAL: SERIAL, CONF_HOST: "127.0.0.1",
                                  CONF_PUSH_PORT: push_port})
    entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    return entry


async def _until(hass, pred, timeout=8.0):
    end = time.monotonic() + timeout
    while time.monotonic() < end:
        if pred():
            return True
        await asyncio.sleep(0.1)
        await hass.async_block_till_done()
    return False


async def test_push_entry_people_events_and_door(hass: HomeAssistant, terminal, push_port):
    entry = await _setup(hass, push_port)
    coord = entry.runtime_data
    assert entry.state is config_entries.ConfigEntryState.LOADED
    assert coord.push and coord.client.uses_biodata
    assert hass.states.get("binary_sensor.garage_connected").state == "on"
    persons = coord.snapshot["persons"]
    assert [p["name"] for p in persons] == ["Alice"]
    assert persons[0]["categories"][0]["fingers"]                       # her V13 template is seen
    assert coord.store.data["push_registry"]["~ZKFPVersion"] == "13"   # kept for the next start

    events = async_capture_events(hass, EVENT_ACCESS)
    terminal.event(3, pin=10, verify=1)           # the F34 reports a granted finger as event 3
    terminal.event(27, pin=0, verify=1)           # unknown finger
    assert await _until(hass, lambda: len(events) >= 2)
    granted, unknown = events[0].data, events[1].data
    assert granted["granted"] and granted["person_name"] == "Alice" and granted["method"] == "fingerprint"
    assert granted["event"] == 14
    assert unknown["denied"] and unknown["event"] == 34 and unknown["method"] == "fingerprint"

    await hass.services.async_call("button", "press", {"entity_id": "button.garage_open_door_1"}, blocking=True)
    assert terminal.commands[-1].startswith("CONTROL DEVICE 010101")

    # no door contact at start (sensor "none"): the door entity is disabled by default, as on PullSDK
    assert hass.states.get("binary_sensor.garage_door_1") is None
    terminal.state(sensor=2, alarm=1)
    assert await _until(hass, lambda: coord.data.status is not None and coord.data.status.door_open(1) is True)
    assert coord.data.status.alarm(1)
    await hass.config_entries.async_unload(entry.entry_id)
    await hass.async_block_till_done()


async def test_push_entry_follows_the_terminal_address(hass: HomeAssistant, terminal, push_port):
    """DHCP gave the terminal a new address: the entry follows it, without a reload."""
    entry = MockConfigEntry(domain=DOMAIN, unique_id=SERIAL, title="Garage",
                            data={CONF_PROTOCOL: PROTOCOL_PUSH, CONF_SERIAL: SERIAL, CONF_HOST: "10.0.0.5",
                                  CONF_PUSH_PORT: push_port})
    entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    coord = entry.runtime_data
    await coord.async_refresh()
    await hass.async_block_till_done()
    assert entry.data[CONF_HOST] == "127.0.0.1"
    assert entry.runtime_data is coord                                   # not reloaded
    assert entry.state is config_entries.ConfigEntryState.LOADED


async def test_push_dhcp_knows_a_moved_terminal_by_its_serial(hass: HomeAssistant, terminal, push_port,
                                                               monkeypatch):
    from homeassistant.helpers.service_info.dhcp import DhcpServiceInfo
    from custom_components.zkaccess_native import config_flow

    def no_pullsdk(*_):
        raise OSError("refused")
    monkeypatch.setattr(config_flow, "_probe", no_pullsdk)
    monkeypatch.setattr(zkweb, "probe_web", lambda host: pytest.fail("known terminal probed"))
    entry = await _setup(hass, push_port)
    coord = entry.runtime_data
    # the address stored is stale (the coordinator has not polled since)
    entry.runtime_data.entry_data[CONF_HOST] = "10.0.0.5"
    hass.config_entries.async_update_entry(entry, data={**entry.data, CONF_HOST: "10.0.0.5"})
    await hass.async_block_till_done()
    result = await hass.config_entries.flow.async_init(
        DOMAIN, context={"source": config_entries.SOURCE_DHCP},
        data=DhcpServiceInfo(ip="127.0.0.1", hostname="f34", macaddress="001761aabbcc"))
    assert result["type"] is FlowResultType.ABORT and result["reason"] == "already_configured"
    assert entry.data[CONF_HOST] == "127.0.0.1"
    await hass.async_block_till_done()
    assert entry.runtime_data is coord and entry.state is config_entries.ConfigEntryState.LOADED


async def test_push_dhcp_new_terminal_known_by_its_mac(hass: HomeAssistant, monkeypatch):
    """An ignored or offered terminal stays the same when DHCP changes its address."""
    from homeassistant.helpers.service_info.dhcp import DhcpServiceInfo
    from custom_components.zkaccess_native import config_flow

    def no_pullsdk(*_):
        raise OSError("refused")
    monkeypatch.setattr(config_flow, "_probe", no_pullsdk)
    monkeypatch.setattr(zkweb, "probe_web", lambda host: zkweb.WebTerminal(host, "F34"))
    first = await hass.config_entries.flow.async_init(
        DOMAIN, context={"source": config_entries.SOURCE_DHCP},
        data=DhcpServiceInfo(ip="10.0.0.5", hostname="f34", macaddress="001761aabbcc"))
    assert first["type"] is FlowResultType.FORM and first["step_id"] == "dhcp_confirm"
    again = await hass.config_entries.flow.async_init(
        DOMAIN, context={"source": config_entries.SOURCE_DHCP},
        data=DhcpServiceInfo(ip="10.0.0.6", hostname="f34", macaddress="001761aabbcc"))
    assert again["type"] is FlowResultType.ABORT and again["reason"] == "already_in_progress"
    hass.config_entries.flow.async_abort(first["flow_id"])
    MockConfigEntry(domain=DOMAIN, source=config_entries.SOURCE_IGNORE,
                    unique_id="push-web-00:17:61:aa:bb:cc").add_to_hass(hass)
    ignored = await hass.config_entries.flow.async_init(
        DOMAIN, context={"source": config_entries.SOURCE_DHCP},
        data=DhcpServiceInfo(ip="10.0.0.7", hostname="f34", macaddress="001761aabbcc"))
    assert ignored["type"] is FlowResultType.ABORT and ignored["reason"] == "already_configured"


async def test_push_keypad_enrolment_refreshes_at_once(hass: HomeAssistant, terminal, push_port):
    entry = await _setup(hass, push_port)
    coord = entry.runtime_data
    reads = sum(1 for c in terminal.commands if c.startswith("DATA QUERY tablename=user"))
    terminal.enroll(10, 3)                       # a second finger enrolled at the keypad
    assert await _until(hass, lambda: len(coord.snapshot["persons"][0]["categories"][0]["fingers"]) == 2)
    assert sum(1 for c in terminal.commands if c.startswith("DATA QUERY tablename=user")) > reads
    await hass.config_entries.async_unload(entry.entry_id)
    await hass.async_block_till_done()


async def test_push_person_management(hass: HomeAssistant, terminal, push_port):
    entry = await _setup(hass, push_port)
    coord = entry.runtime_data
    await coord.async_run(coord.manager.person_save, 1, "Alice B", None)
    assert next(r for r in terminal.tables["user"] if r["pin"] == "10")["name"] == "Alice B"
    await coord.async_run(coord.manager.person_enable, 1, False)        # rights removed on the terminal
    assert not [r for r in terminal.tables["userauthorize"] if r["pin"] == "10"]
    await coord.async_run(coord.manager.person_enable, 1, True)
    assert [r for r in terminal.tables["userauthorize"] if r["pin"] == "10"]
    name = await coord.async_run(coord.manager.backup_create, "test", refresh=False)
    assert name
    await hass.config_entries.async_unload(entry.entry_id)
    await hass.async_block_till_done()


async def test_push_response_time_never_reboots(hass: HomeAssistant, terminal, push_port):
    entry = await _setup(hass, push_port)
    coord = entry.runtime_data
    coord.client.channel._polls.extend([0.0, 2.0, 4.0])                  # 2 s between polls
    value = await coord.async_check_response_time()
    assert value is not None and terminal.restarts == 0
    await hass.config_entries.async_unload(entry.entry_id)
    await hass.async_block_till_done()


async def test_push_entry_waits_for_the_terminal(hass: HomeAssistant, push_port):
    """Nobody polls: the entry retries later instead of failing for good."""
    entry = MockConfigEntry(domain=DOMAIN, unique_id=SERIAL, title="Garage",
                            data={CONF_PROTOCOL: PROTOCOL_PUSH, CONF_SERIAL: SERIAL, CONF_HOST: "127.0.0.1",
                                  CONF_PUSH_PORT: push_port})
    entry.add_to_hass(hass)
    import custom_components.zkaccess_native.coordinator as coordinator
    orig = coordinator.ZKPush.connect
    coordinator.ZKPush.connect = lambda self, timeout=None: orig(self, 0.3)
    try:
        await hass.config_entries.async_setup(entry.entry_id)
        await hass.async_block_till_done()
        assert entry.state is config_entries.ConfigEntryState.SETUP_RETRY
    finally:
        coordinator.ZKPush.connect = orig
    await hass.config_entries.async_unload(entry.entry_id)
    await hass.async_block_till_done()


FACTORY = zkweb.FACTORY_PASSWORD
NEW_PW = "Garage@2026x"


@pytest.fixture
def web(monkeypatch, push_port):
    """A terminal with its web page, simulated end to end: in BEST mode with the factory
    password, it calls Home Assistant only once switched to A&C PUSH and pointed at it."""
    term = PushTerminal(SERIAL, "http://127.0.0.1:1")
    term._update("user", {"pin": "100", "name": "Erased at switch", "cardno": "4242"})
    sim = WebSimulator(serial=SERIAL, push=term, restart_seconds=0.3)
    sim.start()
    monkeypatch.setattr(zkweb, "WEB_SCHEME", "http")
    monkeypatch.setattr(zkweb, "WEB_PORT", sim.port)

    async def source_ip(hass, target_ip=None):
        return "127.0.0.1"

    async def own(hass):
        return ["127.0.0.0/24"]

    def search(networks, port):
        return [DiscoveredDevice("127.0.0.1", None, None, None, None, {"kind": "push_web"})]

    base = "custom_components.zkaccess_native.config_flow"
    monkeypatch.setattr(f"{base}.FLOW_SERVER_GRACE_SECONDS", 0.1)   # the flow's hold on the server
    monkeypatch.setattr(f"{base}.network.async_get_source_ip", source_ip)
    monkeypatch.setattr("custom_components.zkaccess_native.repairs.network.async_get_source_ip", source_ip)
    monkeypatch.setattr(f"{base}._own_networks", own)
    monkeypatch.setattr(f"{base}._search", search)
    yield sim
    term.stop()
    sim.stop()


async def _progress(hass, result):
    while result["type"] is FlowResultType.SHOW_PROGRESS:
        await asyncio.sleep(0.2)
        await hass.async_block_till_done()
        result = await hass.config_entries.flow.async_configure(result["flow_id"])
    return result


async def _flow_to_login(hass):
    result = await hass.config_entries.flow.async_init(DOMAIN, context={"source": config_entries.SOURCE_USER})
    result = await hass.config_entries.flow.async_configure(result["flow_id"], {"networks": ""})
    assert result["step_id"] == "select"
    labels = [o["label"] for o in result["data_schema"].schema["device"].config["options"]]
    assert "PUSH set-up" in labels[0]
    result = await hass.config_entries.flow.async_configure(result["flow_id"], {"device": "push:127.0.0.1"})
    assert result["step_id"] == "push_login"
    return result


def _settings(push_port, **changes):
    return {"algorithm": "13", "threshold": 35, "door_sensor": "2", "server_address": "127.0.0.1",
            CONF_PUSH_PORT: push_port, "confirm_erase": False, **changes}


async def _unload(hass, entry):
    await hass.config_entries.async_unload(entry.entry_id)
    await asyncio.sleep(0.3)
    await hass.async_block_till_done()


async def test_push_config_flow_first_connection(hass: HomeAssistant, push_port, web):
    """BEST terminal with the factory password: new password, switch (erase), settings,
    server, new fixed address, then the entry, which keeps the web login."""
    result = await _flow_to_login(hass)
    form = {CONF_HOST: "127.0.0.1", "web_user": "admin", "web_password": "bad", CONF_PUSH_PORT: push_port}
    result = await hass.config_entries.flow.async_configure(result["flow_id"], form)
    assert result["errors"] == {"base": "web_invalid_auth"}
    result = await hass.config_entries.flow.async_configure(result["flow_id"], {**form, "web_password": FACTORY})
    assert result["step_id"] == "push_password"                       # factory password: change offered
    for bad, field, error in (("Short1@", "new_password", "password_length"),
                              ("Garage-2026x", "new_password", "password_characters"),
                              (NEW_PW, "confirm_password", "password_mismatch")):
        result = await hass.config_entries.flow.async_configure(
            result["flow_id"], {"new_password": bad, "confirm_password": "other"})
        assert result["errors"] == {field: error}, bad
    assert web.password == FACTORY
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], {"new_password": NEW_PW, "confirm_password": NEW_PW})
    assert web.password == NEW_PW
    assert result["step_id"] == "push_switch"                         # BEST mode: erasing it needs a yes
    assert not [c for c in web.calls if c[0] == "device_type"]
    result = await hass.config_entries.flow.async_configure(result["flow_id"], {})
    result = await _progress(hass, result)
    assert result["step_id"] == "push_settings"
    assert not web.push.tables["user"]                                # erased by the switch
    # just erased: a new algorithm needs no confirmation
    result = await hass.config_entries.flow.async_configure(result["flow_id"], _settings(
        push_port, algorithm="10", threshold=45, door_sensor="1", server_address="999.1.1.1"))
    assert result["errors"] == {"server_address": "invalid_address"}
    result = await hass.config_entries.flow.async_configure(result["flow_id"], _settings(
        push_port, algorithm="10", threshold=45, door_sensor="1"))
    result = await _progress(hass, result)
    assert result["step_id"] == "push_network", result
    assert web.finger.algorithm == 10 and web.finger.threshold_1ton == 45 and web.door["TYPE"] == "1"
    assert ("server", "127.0.0.1", push_port) in web.calls
    result = await hass.config_entries.flow.async_configure(result["flow_id"], {
        "network_mode": "static", "ip": "127.0.0.3", "netmask": "0.0.0.0", "gateway": "", "dns": ""})
    assert result["errors"] == {"netmask": "invalid_address"}
    result = await hass.config_entries.flow.async_configure(result["flow_id"], {
        "network_mode": "static", "ip": "127.0.0.3", "netmask": "255.0.0.0", "gateway": "", "dns": ""})
    result = await _progress(hass, result)
    assert result["type"] is FlowResultType.CREATE_ENTRY, result         # no other reader: no copy step
    assert result["data"] == {CONF_PROTOCOL: PROTOCOL_PUSH, CONF_SERIAL: SERIAL, CONF_HOST: "127.0.0.3",
                              CONF_PUSH_PORT: push_port, "web_user": "admin", "web_password": NEW_PW}
    await hass.async_block_till_done()
    entry = result["result"]
    assert entry.state is config_entries.ConfigEntryState.LOADED
    assert entry.runtime_data.client.host == "127.0.0.3"
    await _unload(hass, entry)
    from custom_components.zkaccess_native.push_server import push_servers
    assert push_servers(hass).get(push_port) is None                   # flow and entry both let go


async def test_push_config_flow_forced_password_change(hass: HomeAssistant, push_port, web):
    """A terminal fresh from factory blocks every page until a new password is set: the
    flow must change it first (mandatory, no skip), then read and set up the terminal."""
    web.change_required = True
    result = await _flow_to_login(hass)
    form = {CONF_HOST: "127.0.0.1", "web_user": "admin", "web_password": FACTORY, CONF_PUSH_PORT: push_port}
    result = await hass.config_entries.flow.async_configure(result["flow_id"], form)
    assert result["step_id"] == "push_password"                        # forced before anything else
    result = await hass.config_entries.flow.async_configure(           # a blank password is refused
        result["flow_id"], {"new_password": "", "confirm_password": ""})
    assert result["errors"] == {"new_password": "password_length"}
    assert web.change_required is True and web.password == FACTORY
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], {"new_password": NEW_PW, "confirm_password": NEW_PW})
    assert web.password == NEW_PW and web.change_required is False      # unblocked
    assert result["step_id"] == "push_switch"                          # now readable: BEST mode, needs erase
    assert ("password", True) in web.calls


async def test_push_config_flow_already_in_push(hass: HomeAssistant, push_port, web):
    web.protocol, web.password = zkweb.PROTOCOL_PUSH, NEW_PW
    result = await _flow_to_login(hass)
    result = await hass.config_entries.flow.async_configure(result["flow_id"], {
        CONF_HOST: "127.0.0.1", "web_user": "admin", "web_password": NEW_PW, CONF_PUSH_PORT: push_port})
    assert result["step_id"] == "push_settings"                       # no password, no erase step
    result = await hass.config_entries.flow.async_configure(result["flow_id"], _settings(push_port, algorithm="10"))
    assert result["errors"] == {"confirm_erase": "erase_not_confirmed"}   # data on it: erasing needs a yes
    result = await hass.config_entries.flow.async_configure(result["flow_id"], _settings(push_port))
    result = await _progress(hass, result)
    result = await hass.config_entries.flow.async_configure(result["flow_id"], {"network_mode": "keep"})
    assert result["type"] is FlowResultType.CREATE_ENTRY
    assert not [c for c in web.calls if c[0] in ("device_type", "network", "password")]
    # set-up: matching made the most tolerant, the algorithm kept (nothing erased)
    assert (web.finger.algorithm, web.finger.threshold_1to1, web.finger.sensitivity) == (13, 35, 2)
    assert web.push.tables["user"]                                     # nothing erased
    await hass.async_block_till_done()
    await _unload(hass, result["result"])


async def test_push_reconfigure_menu(hass: HomeAssistant, push_port, web):
    web.protocol, web.password, web.server, web.server_port = zkweb.PROTOCOL_PUSH, NEW_PW, "127.0.0.1", push_port
    web._sync_push()
    entry = MockConfigEntry(domain=DOMAIN, unique_id=SERIAL, title="Garage", data={
        CONF_PROTOCOL: PROTOCOL_PUSH, CONF_SERIAL: SERIAL, CONF_HOST: "127.0.0.1", CONF_PUSH_PORT: push_port,
        "web_user": "admin", "web_password": NEW_PW})
    entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()

    result = await entry.start_reconfigure_flow(hass)
    assert result["type"] is FlowResultType.MENU
    assert result["menu_options"] == ["push_settings", "push_network", "push_password", "push_login"]
    result = await hass.config_entries.flow.async_configure(result["flow_id"], {"next_step_id": "push_settings"})
    assert result["step_id"] == "push_settings"
    result = await hass.config_entries.flow.async_configure(result["flow_id"], _settings(push_port, threshold=30,
                                                                                        door_sensor="0"))
    result = await _progress(hass, result)
    assert result["type"] is FlowResultType.ABORT and result["reason"] == "reconfigure_successful", result
    assert web.finger.threshold_1ton == 30 and web.door["TYPE"] == "0"
    assert web.push.tables["user"]                                     # same algorithm: nothing erased

    result = await entry.start_reconfigure_flow(hass)
    result = await hass.config_entries.flow.async_configure(result["flow_id"], {"next_step_id": "push_password"})
    result = await hass.config_entries.flow.async_configure(result["flow_id"], {
        "new_password": "Other@Pass99", "confirm_password": "Other@Pass99"})
    assert result["reason"] == "reconfigure_successful"
    assert web.password == "Other@Pass99" and entry.data["web_password"] == "Other@Pass99"
    await hass.async_block_till_done()

    result = await entry.start_reconfigure_flow(hass)
    result = await hass.config_entries.flow.async_configure(result["flow_id"], {"next_step_id": "push_network"})
    result = await hass.config_entries.flow.async_configure(result["flow_id"], {
        "network_mode": "dhcp", "ip": "127.0.0.1", "netmask": "255.0.0.0", "gateway": "", "dns": ""})
    result = await _progress(hass, result)
    assert result["reason"] == "reconfigure_successful", result
    assert web.network.dhcp and entry.data[CONF_HOST] == "127.0.0.1"
    await hass.async_block_till_done()
    await _unload(hass, entry)


async def test_push_repair_points_terminal_again(hass: HomeAssistant, push_port, web, monkeypatch):
    """Home Assistant moved (here: another port): the terminal calls the old one. The repair
    writes the current address with the kept web login, and the entry starts."""
    from homeassistant.helpers import issue_registry as ir
    from custom_components.zkaccess_native import repairs
    import custom_components.zkaccess_native.coordinator as coordinator
    real_connect = coordinator.ZKPush.connect
    monkeypatch.setattr(coordinator.ZKPush, "connect", lambda self, timeout=None: real_connect(self, timeout=1))
    monkeypatch.setattr(repairs, "PUSH_ISSUE_SECONDS", 0)
    web.protocol, web.password, web.server, web.server_port = zkweb.PROTOCOL_PUSH, NEW_PW, "127.0.0.1", 1
    web._sync_push()
    entry = MockConfigEntry(domain=DOMAIN, unique_id=SERIAL, title="Garage", data={
        CONF_PROTOCOL: PROTOCOL_PUSH, CONF_SERIAL: SERIAL, CONF_HOST: "127.0.0.1", CONF_PUSH_PORT: push_port,
        "web_user": "admin", "web_password": NEW_PW})
    entry.add_to_hass(hass)
    await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    assert entry.state is config_entries.ConfigEntryState.SETUP_RETRY
    await hass.config_entries.async_unload(entry.entry_id)              # stop the retries of the test
    await hass.async_block_till_done()
    issue = ir.async_get(hass).async_get_issue(DOMAIN, f"unreachable_{entry.entry_id}")
    assert issue is not None and issue.is_fixable and issue.translation_key == "push_not_calling"

    flow = await repairs.async_create_fix_flow(hass, issue.issue_id, issue.data)
    flow.hass = hass
    result = await flow.async_step_init()
    assert result["step_id"] == "confirm"
    result = await flow.async_step_confirm({})
    assert result["type"] is FlowResultType.CREATE_ENTRY

    # without the web login kept: same message, but explained only (Reconfigure), not fixable
    other = MockConfigEntry(domain=DOMAIN, unique_id="NOWEB0000001", title="Cellar", data={
        CONF_PROTOCOL: PROTOCOL_PUSH, CONF_SERIAL: "NOWEB0000001", CONF_HOST: "127.0.0.9"})
    other.add_to_hass(hass)
    repairs.create_push_issue(hass, other, 10)
    issue = ir.async_get(hass).async_get_issue(DOMAIN, f"unreachable_{other.entry_id}")
    assert not issue.is_fixable and issue.translation_key == "push_not_calling_manual"
    assert web.server_port == push_port
    # the fix starts the entry again (it was not loaded)
    assert await _until(hass, lambda: entry.state is config_entries.ConfigEntryState.LOADED, 20)
    assert ir.async_get(hass).async_get_issue(DOMAIN, f"unreachable_{entry.entry_id}") is None
    await _unload(hass, entry)


async def test_two_readers_history_and_reader_name(hass: HomeAssistant, terminal, push_port, emulator,
                                                   hass_ws_client):
    """A PullSDK reader and a PUSH terminal side by side: each event names its reader, and the
    history can be read for one reader or for all."""
    from homeassistant.const import CONF_PASSWORD, CONF_PORT
    ma500 = MockConfigEntry(domain=DOMAIN, unique_id="EMU0000000001", title="Front door",
                            data={CONF_HOST: "127.0.0.1", CONF_PORT: emulator.port, CONF_PASSWORD: ""})
    ma500.add_to_hass(hass)
    assert await hass.config_entries.async_setup(ma500.entry_id)
    f34 = await _setup(hass, push_port)
    events = async_capture_events(hass, EVENT_ACCESS)
    emulator.state.push_event(27, card=8083260)
    await ma500.runtime_data.async_refresh()
    terminal.event(3, pin=10, verify=1)
    assert await _until(hass, lambda: len(events) >= 2)
    assert {e.data["reader"] for e in events} == {"Front door", "Garage"}
    assert all("card" not in e.data for e in events)                  # bus: never the card number

    ws = await hass_ws_client(hass)
    await ws.send_json({"id": 1, "type": f"{DOMAIN}/history", "entry_id": "all"})
    both = (await ws.receive_json())["result"]
    assert {h["reader"] for h in both} == {"Front door", "Garage"}
    assert {h["entry_id"] for h in both} == {ma500.entry_id, f34.entry_id}
    await ws.send_json({"id": 2, "type": f"{DOMAIN}/history", "entry_id": f34.entry_id})
    one = (await ws.receive_json())["result"]
    assert one and {h["reader"] for h in one} == {"Garage"}

    from homeassistant.core import Event
    from custom_components.zkaccess_native import logbook
    seen = {}
    logbook.async_describe_events(hass, lambda domain, event_type, fn: seen.__setitem__("fn", fn))
    granted = next(e for e in events if e.data["reader"] == "Garage")
    assert seen["fn"](Event(EVENT_ACCESS, granted.data))["name"] == "Garage · Alice"

    await hass.config_entries.async_unload(ma500.entry_id)
    await hass.config_entries.async_unload(f34.entry_id)
    await hass.async_block_till_done()


async def test_push_enrollment_through_temporary_user(hass: HomeAssistant, terminal, push_port, hass_ws_client,
                                                      monkeypatch):
    """F34 Lite: the finger is enrolled on the terminal's menu under UserID 1, then moved to the
    person's finger chosen in the panel, and UserID 1 is deleted."""
    from custom_components.zkaccess_native import coordinator as coord_mod
    monkeypatch.setattr(coord_mod, "PUSH_ENROLL_SETTLE_SECONDS", 0.3)
    notes = []
    monkeypatch.setattr(coord_mod.persistent_notification, "async_create",
                        lambda _h, message, title=None, notification_id=None: notes.append(title))
    entry = await _setup(hass, push_port)
    coord = entry.runtime_data
    ws = await hass_ws_client(hass)
    await ws.send_json({"id": 1, "type": f"{DOMAIN}/enroll/start", "entry_id": entry.entry_id,
                        "person": 1, "digit": 0, "physical": 6})
    msg = await ws.receive_json()
    assert msg["success"], msg
    assert msg["result"] == {"user_id": 10, "state": "waiting", "temp": 1}

    terminal.enroll(1, 2, template="bmV3IGZpbmdlcg==")   # Menu > Users > New > 1 > Fingerprint (any finger)

    async def step():
        await coord.async_refresh()
        await hass.async_block_till_done()
        return coord.enrollment is None
    for _ in range(40):
        if await step():
            break
        await asyncio.sleep(0.1)
    assert coord.enrollment is None
    from custom_components.zkaccess_native.installation import installation
    inst = installation(hass)
    for _ in range(40):                                  # the finger enters the reference
        if inst.ref.finger_at(1, 6) is not None and not coord.enrollment_collecting:
            break
        await asyncio.sleep(0.05)
    await inst.async_pass(entry.entry_id)                # UserID 1 deleted, the finger written
    assert not [r for r in terminal.tables["user"] if r["pin"] == "1"]          # UserID 1 deleted
    assert not [r for r in terminal.tables["biodata"] if r["pin"] == "1"]
    moved = [r for r in terminal.tables["biodata"] if r["pin"] == "10" and r["no"] == "6"]
    assert moved and moved[0]["tmp"] == "bmV3IGZpbmdlcg=="                     # on the finger chosen
    await coord.async_refresh_snapshot(silent=True)
    await hass.async_block_till_done()
    fingers = coord.snapshot["persons"][0]["categories"][0]["fingers"]
    assert sorted(f["physical"] for f in fingers) == [0, 6]
    assert notes == []                                  # no "new user" / "disappeared" notification
    assert inst.ref.data["quarantine"] == []

    # Plain numbering: UserID 1 is person 1's own: refused, nothing deleted.
    inst.ref.data["settings"]["numbering"] = "plain"
    await ws.send_json({"id": 3, "type": f"{DOMAIN}/enroll/start", "entry_id": entry.entry_id,
                        "person": 1, "digit": 0, "physical": 7})
    msg = await ws.receive_json()
    assert not msg["success"] and "UserID 1 belongs to a person" in msg["error"]["message"]
    await hass.config_entries.async_unload(entry.entry_id)
    await hass.async_block_till_done()


async def test_diagnostics_hide_the_terminal_web_login(hass: HomeAssistant, terminal, push_port):
    """The terminal's web login is kept in the entry (reconfigure menu): never in diagnostics."""
    from custom_components.zkaccess_native.const import CONF_WEB_PASSWORD, CONF_WEB_USER
    from custom_components.zkaccess_native.diagnostics import async_get_config_entry_diagnostics
    entry = MockConfigEntry(domain=DOMAIN, unique_id=SERIAL, title="Garage",
                            data={CONF_PROTOCOL: PROTOCOL_PUSH, CONF_SERIAL: SERIAL, CONF_HOST: "127.0.0.1",
                                  CONF_PUSH_PORT: push_port, CONF_WEB_USER: "admin",
                                  CONF_WEB_PASSWORD: "S3cret-web-pw"})
    entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    text = str(await async_get_config_entry_diagnostics(hass, entry))
    assert "S3cret-web-pw" not in text and "'admin'" not in text
    await hass.config_entries.async_unload(entry.entry_id)
    await hass.async_block_till_done()
