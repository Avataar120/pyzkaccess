"""Fixtures for the Home Assistant integration tests (run against the bundled emulator)."""
import pytest
from pyzkaccess_native.emulator import DeviceState, Emulator


@pytest.fixture(autouse=True)
def auto_enable_custom_integrations(enable_custom_integrations):
    yield


@pytest.fixture
def emulator(socket_enabled):
    with Emulator(state=DeviceState()) as emu:
        yield emu


async def remigrate(hass, entry):
    """0.7: rebuild the installation's reference from a reader seeded directly on the
    emulator (as the first start of 0.7 does from a 0.6 reader), then align the reader."""
    from custom_components.zkaccess_native.installation import installation
    inst = installation(hass)
    coord = entry.runtime_data
    inst.ref = None
    coord.store.data.pop("sync_state", None)
    await inst._async_migrate(coord)
    inst.mirror_store(coord)
    await inst.async_pass(entry.entry_id, align=True, import_unknown=False)
    await coord.async_refresh_snapshot(silent=True)
    await hass.async_block_till_done()
