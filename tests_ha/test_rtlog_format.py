"""36-byte real-time log (C3 panels, issue #1): detected, remembered, can be forced."""
from homeassistant.const import CONF_HOST, CONF_PASSWORD, CONF_PORT
from homeassistant.core import HomeAssistant
from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.zkaccess_native.const import CONF_RTLOG_FORMAT, DOMAIN


async def _setup(hass, emulator, options=None, ok=True):
    e = MockConfigEntry(domain=DOMAIN, unique_id="EMU0000000001", title="Panel",
                        data={CONF_HOST: "127.0.0.1", CONF_PORT: emulator.port, CONF_PASSWORD: ""},
                        options=options or {})
    e.add_to_hass(hass)
    assert await hass.config_entries.async_setup(e.entry_id) is ok
    await hass.async_block_till_done()
    return e


async def test_36_byte_panel_detected_and_remembered(hass: HomeAssistant, emulator):
    from custom_components.zkaccess_native.diagnostics import async_get_config_entry_diagnostics
    emulator.state.rtlog_format = 36
    entry = await _setup(hass, emulator)
    coord = entry.runtime_data
    assert coord.last_update_success
    assert coord.client.detected_rtlog_format == 36 and coord.store.data["rtlog_format"] == 36
    diag = await async_get_config_entry_diagnostics(hass, entry)
    assert diag["device"]["rtlog_format"] == {"forced": None, "detected": 36}

    await coord.store.async_save_now()
    flow = await hass.config_entries.options.async_init(entry.entry_id)
    assert flow["description_placeholders"]["detected"] == "36"
    result = await hass.config_entries.options.async_configure(flow["flow_id"], {
        "poll_interval": 1.0, "open_seconds": 5, "sync_clock": True, CONF_RTLOG_FORMAT: "36"})
    assert result["type"] == "create_entry"
    await hass.async_block_till_done()
    assert entry.runtime_data.client.rtlog_format == 36
    # Remembered across the reload: no detection needed.
    assert entry.runtime_data.client.detected_rtlog_format == 36


async def test_wrong_forced_format_fails_poll(hass: HomeAssistant, emulator):
    emulator.state.rtlog_format = 36
    from homeassistant.config_entries import ConfigEntryState
    entry = await _setup(hass, emulator, {CONF_RTLOG_FORMAT: "16"}, ok=False)
    assert entry.state is ConfigEntryState.SETUP_RETRY


async def test_c3_panel_text_user_ids(hass: HomeAssistant, socket_enabled, caplog):
    """Issue #1, second report: the C3-400 declares Pin as a string (user, userauthorize...)."""
    from pytest_homeassistant_custom_component.common import async_capture_events
    from pyzkaccess_native.emulator import C3_TABLE_CONFIG, DeviceState, Emulator
    from custom_components.zkaccess_native.const import EVENT_ACCESS
    state = DeviceState(C3_TABLE_CONFIG, rtlog_format=36)
    for n, card in ((2, 8000001), (3, 8000002)):
        state.data["user"].append({"UID": n, "CardNo": card, "Pin": n, "Password": "", "Group": 0,
                                   "StartTime": 0, "EndTime": 0, "Name": "", "SuperAuthorize": 0,
                                   "Disable": 0})
        state.data["userauthorize"].append({"Pin": n, "AuthorizeTimezoneId": 1, "AuthorizeDoorId": 15})
    state.data["user"].append({"UID": 9, "CardNo": 0, "Pin": "A12", "Password": "", "Group": 0,
                               "StartTime": 0, "EndTime": 0, "Name": "", "SuperAuthorize": 0, "Disable": 0})
    with Emulator(state=state) as emu:
        entry = await _setup(hass, emu)
        coord = entry.runtime_data
        assert coord.last_update_success
        assert coord.client.detected_rtlog_format == 36
        from custom_components.zkaccess_native.installation import installation
        quarantine = installation(hass).ref.data["quarantine"]      # outside the numbering: to assign
        assert {(q["user_id"], q.get("card")) for q in quarantine} == {(2, 8000001), (3, 8000002)}
        assert "not plain numbers are ignored: A12" in caplog.text

        events = async_capture_events(hass, EVENT_ACCESS)
        emu.state.push_event(0, user_id=2, card=8000001, verify=4)
        await coord.async_refresh()
        await hass.async_block_till_done()
        assert coord.last_update_success
        assert events[-1].data["user_id"] == 2 and events[-1].data["granted"]

        # Writes still work with the text Pin (sent as "20").
        from homeassistant.helpers import device_registry as dr
        device = dr.async_get(hass).async_get_device({(DOMAIN, "EMU0000000001")})
        await hass.services.async_call(DOMAIN, "set_user", {"device_id": device.id, "user_id": 20,
                                                            "name": "Bob"}, blocking=True)
        await hass.services.async_call(DOMAIN, "grant", {"device_id": device.id, "user_id": 20}, blocking=True)
        assert any(u["Pin"] == 20 and u["Name"] == "Bob" and u["Disable"] == 0 for u in emu.state.data["user"])
        assert any(a["Pin"] == 20 for a in emu.state.data["userauthorize"])
        await hass.config_entries.async_unload(entry.entry_id)


async def test_area_connect_panel(hass: HomeAssistant, socket_enabled):
    """Issue #4: a C3-400 that only accepts the 0x7B connect gets set up and reports its events."""
    from pytest_homeassistant_custom_component.common import async_capture_events
    from pyzkaccess_native.emulator import C3_TABLE_CONFIG, DeviceState, Emulator
    from custom_components.zkaccess_native.const import EVENT_ACCESS
    with Emulator(state=DeviceState(C3_TABLE_CONFIG, rtlog_format=36, area_connect=True)) as emu:
        entry = await _setup(hass, emu)
        coord = entry.runtime_data
        assert coord.last_update_success
        events = async_capture_events(hass, EVENT_ACCESS)
        emu.state.push_event(27, card=8000001, verify=4)
        await coord.async_refresh()
        await hass.async_block_till_done()
        assert coord.last_update_success and len(events) == 1
