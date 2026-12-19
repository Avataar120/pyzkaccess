"""Auxiliary outputs (issue #2): pulse buttons, on/off switches, set_aux_output action."""
from datetime import timedelta

import pytest
from homeassistant.const import CONF_HOST, CONF_PASSWORD, CONF_PORT
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import ServiceValidationError
from homeassistant.helpers import device_registry as dr
from homeassistant.util import dt as dt_util
from pytest_homeassistant_custom_component.common import MockConfigEntry, async_fire_time_changed

from custom_components.zkaccess_native.const import CONF_AUX_SECONDS, DOMAIN

PULSE = "button.c3_pulse_aux_output_{}"
SWITCH = "switch.c3_aux_output_{}"


async def _setup(hass, emulator, aux="4", options=None):
    emulator.state.params.update({"LockCount": "4", "AuxOutCount": aux})
    entry = MockConfigEntry(domain=DOMAIN, unique_id="EMU0000000001", title="C3",
                            data={CONF_HOST: "127.0.0.1", CONF_PORT: emulator.port, CONF_PASSWORD: ""},
                            options=options or {})
    entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    return entry


async def _poll(hass, entry):
    await entry.runtime_data.async_refresh()
    await hass.async_block_till_done()


async def test_one_button_and_switch_per_output(hass: HomeAssistant, emulator):
    entry = await _setup(hass, emulator)
    for n in range(1, 5):
        assert hass.states.get(PULSE.format(n)) is not None
        assert hass.states.get(SWITCH.format(n)).state == "off"
    assert hass.states.get(PULSE.format(5)) is None
    await hass.config_entries.async_unload(entry.entry_id)


async def test_no_entities_without_aux_outputs(hass: HomeAssistant, emulator):
    entry = await _setup(hass, emulator, aux="0")
    assert not [s for s in hass.states.async_entity_ids() if "aux_output" in s]
    await hass.config_entries.async_unload(entry.entry_id)


async def test_pulse_button(hass: HomeAssistant, emulator):
    entry = await _setup(hass, emulator, options={CONF_AUX_SECONDS: 3})
    await hass.services.async_call("button", "press", {"entity_id": PULSE.format(2)}, blocking=True)
    assert emulator.state.controls[-1] == (1, 2, 2, 3, 0)
    await hass.async_block_till_done()
    assert hass.states.get(SWITCH.format(2)).state == "on"
    # The device's echo (event 12) must not cancel the end of the pulse.
    await _poll(hass, entry)
    assert hass.states.get(SWITCH.format(2)).state == "on"
    async_fire_time_changed(hass, dt_util.utcnow() + timedelta(seconds=4))
    await hass.async_block_till_done()
    assert hass.states.get(SWITCH.format(2)).state == "off"
    await hass.config_entries.async_unload(entry.entry_id)


async def test_switch_on_off(hass: HomeAssistant, emulator):
    entry = await _setup(hass, emulator)
    await hass.services.async_call("switch", "turn_on", {"entity_id": SWITCH.format(4)}, blocking=True)
    assert emulator.state.controls[-1] == (1, 4, 2, 255, 0)
    async_fire_time_changed(hass, dt_util.utcnow() + timedelta(seconds=300))
    await hass.async_block_till_done()
    assert hass.states.get(SWITCH.format(4)).state == "on"          # held: no timer
    await hass.services.async_call("switch", "turn_off", {"entity_id": SWITCH.format(4)}, blocking=True)
    assert emulator.state.controls[-1] == (1, 4, 2, 0, 0)
    assert hass.states.get(SWITCH.format(4)).state == "off"
    await hass.config_entries.async_unload(entry.entry_id)


async def test_action_and_validation(hass: HomeAssistant, emulator):
    entry = await _setup(hass, emulator)
    device = dr.async_get(hass).async_get_device({(DOMAIN, "EMU0000000001")})
    await hass.services.async_call(DOMAIN, "set_aux_output", {"device_id": device.id, "output": 3, "seconds": 7},
                                   blocking=True)
    assert emulator.state.controls[-1] == (1, 3, 2, 7, 0)
    assert hass.states.get(SWITCH.format(3)).state == "on"
    count = len(emulator.state.controls)
    with pytest.raises(ServiceValidationError):
        await hass.services.async_call(DOMAIN, "set_aux_output", {"device_id": device.id, "output": 5},
                                       blocking=True)
    assert len(emulator.state.controls) == count                     # nothing sent
    await hass.config_entries.async_unload(entry.entry_id)


async def test_device_events_update_state(hass: HomeAssistant, emulator):
    """A linkage or the panel itself drives the output: events 12 / 13 (door field = output)."""
    entry = await _setup(hass, emulator)
    emulator.state.push_event(12, door=3, verify=200)
    await _poll(hass, entry)
    assert hass.states.get(SWITCH.format(3)).state == "on"
    assert hass.states.get(SWITCH.format(1)).state == "off"
    emulator.state.push_event(13, door=3, verify=200)
    await _poll(hass, entry)
    assert hass.states.get(SWITCH.format(3)).state == "off"
    await hass.config_entries.async_unload(entry.entry_id)


async def test_unload_cancels_pulse_timer(hass: HomeAssistant, emulator):
    entry = await _setup(hass, emulator, options={CONF_AUX_SECONDS: 30})
    await hass.services.async_call("button", "press", {"entity_id": PULSE.format(1)}, blocking=True)
    coord = entry.runtime_data
    assert coord._aux_off
    await hass.config_entries.async_unload(entry.entry_id)
    assert not coord._aux_off
