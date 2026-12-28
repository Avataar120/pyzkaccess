"""WebSocket API of the installation (0.7): one management for every reader (admins only).

People, cards, keypad codes and fingerprints are changed in the reference; the
installation then writes every reader (see installation.py). Commands that act on one
reader (enrollment, door control, device settings...) stay in websocket.py.
"""
from __future__ import annotations

import base64
import binascii
from typing import Any, Awaitable, Callable

import voluptuous as vol
from homeassistant.components import websocket_api
from homeassistant.core import HomeAssistant, callback
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers.dispatcher import async_dispatcher_connect
from pyzkaccess_native import SafetyError

from .const import DOMAIN
from .coordinator import signal_changed
from .installation import SIGNAL_INSTALLATION, Installation, installation
from .panel import async_rename_panel
from .reference import SOURCE_USB

P = f"{DOMAIN}/ref"
FINGER = vol.All(int, vol.Range(0, 9))
DIGIT = vol.All(int, vol.Range(0, 9))


def _ready(hass: HomeAssistant) -> Installation:
    inst = installation(hass)
    if inst.ref is None:
        raise HomeAssistantError("the reference is not built yet: wait for the readers to start")
    return inst


def _change(hass: HomeAssistant, connection, msg: dict, func: Callable[[Installation], Any]) -> None:
    """Apply a change to the reference, then write it to every reader."""
    try:
        inst = _ready(hass)
        result = func(inst)
    except (SafetyError, HomeAssistantError) as ex:
        connection.send_error(msg["id"], "failed", str(ex))
        return
    inst.changed()
    connection.send_result(msg["id"], result)


async def _guard(connection, msg: dict, coro: Awaitable[Any]) -> None:
    try:
        result = await coro
    except (SafetyError, HomeAssistantError) as ex:
        connection.send_error(msg["id"], "failed", str(ex))
        return
    connection.send_result(msg["id"], result)


# --------------------------------------------------------------------- reading
@websocket_api.websocket_command({vol.Required("type"): f"{P}/state"})
@websocket_api.require_admin
@callback
def ws_state(hass: HomeAssistant, connection, msg) -> None:
    connection.send_result(msg["id"], installation(hass).view())


@websocket_api.websocket_command({vol.Required("type"): f"{P}/subscribe"})
@websocket_api.require_admin
@callback
def ws_subscribe(hass: HomeAssistant, connection, msg) -> None:
    """A "changed" notice whenever the reference or a reader's sync state changes, and the
    enrollment progress of every reader."""
    def send(payload: dict) -> None:
        connection.send_message(websocket_api.event_message(msg["id"], payload))

    unsubs = [async_dispatcher_connect(hass, SIGNAL_INSTALLATION, callback(lambda: send({"kind": "changed"})))]
    for entry in hass.config_entries.async_loaded_entries(DOMAIN):
        def on_reader(extra: dict | None = None, entry_id: str = entry.entry_id) -> None:
            send({"kind": "reader", "entry_id": entry_id, **(extra or {})})
        unsubs.append(async_dispatcher_connect(hass, signal_changed(entry.entry_id), callback(on_reader)))

    @callback
    def unsubscribe() -> None:
        for unsub in unsubs:
            unsub()

    connection.subscriptions[msg["id"]] = unsubscribe
    connection.send_result(msg["id"])


# --------------------------------------------------------------------- persons
@websocket_api.websocket_command({vol.Required("type"): f"{P}/person/save", vol.Optional("person"): vol.Any(None, int),
                                  vol.Required("name"): str, vol.Optional("ha_person"): vol.Any(None, str)})
@websocket_api.require_admin
@callback
def ws_person_save(hass, connection, msg) -> None:
    _change(hass, connection, msg, lambda inst: {"person": inst.ref.person_save(
        msg.get("person"), msg["name"], msg.get("ha_person"))})


@websocket_api.websocket_command({vol.Required("type"): f"{P}/person/delete", vol.Required("person"): int})
@websocket_api.require_admin
@callback
def ws_person_delete(hass, connection, msg) -> None:
    _change(hass, connection, msg, lambda inst: inst.ref.person_delete(msg["person"]))


@websocket_api.websocket_command({vol.Required("type"): f"{P}/person/enable", vol.Required("person"): int,
                                  vol.Required("enabled"): bool})
@websocket_api.require_admin
@callback
def ws_person_enable(hass, connection, msg) -> None:
    _change(hass, connection, msg, lambda inst: inst.ref.person_enable(msg["person"], msg["enabled"]))


@websocket_api.websocket_command({vol.Required("type"): f"{P}/person/admin", vol.Required("person"): int,
                                  vol.Required("admin"): bool})
@websocket_api.require_admin
@callback
def ws_person_admin(hass, connection, msg) -> None:
    _change(hass, connection, msg, lambda inst: inst.ref.person_admin(msg["person"], msg["admin"]))


@websocket_api.websocket_command({vol.Required("type"): f"{P}/person/category_enable", vol.Required("person"): int,
                                  vol.Required("digit"): DIGIT, vol.Required("enabled"): bool})
@websocket_api.require_admin
@callback
def ws_category_enable(hass, connection, msg) -> None:
    _change(hass, connection, msg,
            lambda inst: inst.ref.category_enable(msg["person"], msg["digit"], msg["enabled"]))


@websocket_api.websocket_command({vol.Required("type"): f"{P}/credential/set", vol.Required("person"): int,
                                  vol.Required("digit"): DIGIT,
                                  vol.Optional("card"): vol.Any(None, vol.All(int, vol.Range(min=1))),
                                  vol.Optional("slot", default=0): vol.Any(None, vol.All(int, vol.Range(0, 9))),
                                  vol.Optional("code"): vol.Any(None, str)})
@websocket_api.require_admin
@callback
def ws_credential_set(hass, connection, msg) -> None:
    def run(inst: Installation) -> dict[str, Any]:
        out: dict[str, Any] = {}
        if "card" in msg:
            out["slot"] = inst.ref.card_set(msg["person"], msg["digit"], msg["card"], msg["slot"])
        if "code" in msg:
            inst.ref.code_set(msg["person"], msg["digit"], msg["code"], msg["slot"])
        return out
    _change(hass, connection, msg, run)


# --------------------------------------------------------------------- fingers
@websocket_api.websocket_command({vol.Required("type"): f"{P}/finger/update", vol.Required("person"): int,
                                  vol.Required("finger_id"): str, vol.Optional("digit"): DIGIT,
                                  vol.Optional("finger"): FINGER})
@websocket_api.require_admin
@callback
def ws_finger_update(hass, connection, msg) -> None:
    _change(hass, connection, msg, lambda inst: inst.ref.finger_update(
        msg["person"], msg["finger_id"], msg.get("digit"), msg.get("finger")))


@websocket_api.websocket_command({vol.Required("type"): f"{P}/finger/delete", vol.Required("person"): int,
                                  vol.Required("finger_id"): str,
                                  vol.Optional("algorithm"): vol.Any(None, vol.In((10, 13)))})
@websocket_api.require_admin
@callback
def ws_finger_delete(hass, connection, msg) -> None:
    _change(hass, connection, msg, lambda inst: inst.ref.finger_delete(
        msg["person"], msg["finger_id"], msg.get("algorithm")))


#: ZKFinger 10 templates: 2 bytes, then this tag. SR22 comes from the ZKFinger SDK of the USB
#: readers (SLK20R...), SS21 from the readers themselves; both are identified by the MA500 and
#: the F34 Lite (V10).
V10_TAGS = (b"SR22", b"SS21")
TEMPLATE_SIZE = (200, 4096)


def _v10_template(text: str) -> bytes:
    try:
        data = base64.b64decode(text, validate=True)
    except (binascii.Error, ValueError) as ex:
        raise HomeAssistantError("the fingerprint is not valid base64") from ex
    if not TEMPLATE_SIZE[0] <= len(data) <= TEMPLATE_SIZE[1] or data[2:6] not in V10_TAGS:
        raise HomeAssistantError("not a ZKFinger 10 fingerprint template")
    return data


@websocket_api.websocket_command({vol.Required("type"): f"{P}/finger/import", vol.Required("person"): int,
                                  vol.Required("digit"): DIGIT, vol.Required("finger"): FINGER,
                                  vol.Required("template"): vol.All(str, vol.Length(max=8192)),
                                  vol.Optional("replace"): str})
@websocket_api.require_admin
@callback
def ws_finger_import(hass, connection, msg) -> None:
    """A finger enrolled outside the readers (USB reader of the PC, via zkenroll-agent): its
    ZKFinger 10 template is recorded, then written to every V10 reader. ``replace``: id of
    the fingerprint of this finger it takes the place of (otherwise the finger must be free)."""
    def run(inst: Installation) -> dict[str, Any]:
        data = _v10_template(msg["template"])
        if "replace" in msg:
            inst.ref.finger_to_replace(msg["person"], msg["finger"], msg["replace"])
        elif inst.ref.finger_at(msg["person"], msg["finger"]) is not None:
            raise HomeAssistantError("this finger is already enrolled: replace it or delete it first")
        return {"finger_id": inst.ref.finger_add(msg["person"], msg["digit"], msg["finger"], 10, data,
                                                source={"kind": SOURCE_USB})}
    _change(hass, connection, msg, run)


# ------------------------------------------------------------------ to assign
@websocket_api.websocket_command({vol.Required("type"): f"{P}/quarantine/assign", vol.Required("item"): str,
                                  vol.Required("person"): int, vol.Required("digit"): DIGIT,
                                  vol.Optional("finger"): vol.Any(None, FINGER),
                                  vol.Optional("slot"): vol.Any(None, vol.All(int, vol.Range(0, 9)))})
@websocket_api.require_admin
@callback
def ws_quarantine_assign(hass, connection, msg) -> None:
    _change(hass, connection, msg, lambda inst: inst.ref.quarantine_assign(
        msg["item"], msg["person"], msg["digit"], msg.get("finger"), msg.get("slot")))


@websocket_api.websocket_command({vol.Required("type"): f"{P}/quarantine/delete", vol.Required("item"): str})
@websocket_api.require_admin
@callback
def ws_quarantine_delete(hass, connection, msg) -> None:
    _change(hass, connection, msg, lambda inst: inst.ref.quarantine_delete(msg["item"]))


# --------------------------------------------------------------------- readers
@websocket_api.websocket_command({vol.Required("type"): f"{P}/reader/align", vol.Required("entry_id"): str})
@websocket_api.require_admin
@websocket_api.async_response
async def ws_reader_align(hass, connection, msg) -> None:
    """Align an isolated (or new) reader on the reference: what it holds that the reference
    does not know is put to assign, then it is rewritten."""
    async def run() -> dict[str, Any]:
        inst = _ready(hass)
        if msg["entry_id"] not in inst.readers:
            raise HomeAssistantError("unknown or not loaded reader")
        result = await inst.async_pass(msg["entry_id"], align=True)
        if result is None:
            raise HomeAssistantError("the reader could not be aligned now: try again in a moment")
        return {"state": result.state, "to_assign": len(result.quarantine), "writes": result.writes}
    await _guard(connection, msg, run())


# -------------------------------------------------------------------- settings
@websocket_api.websocket_command({vol.Required("type"): f"{P}/categories/save", vol.Required("categories"): dict,
                                  vol.Optional("second_window"): vol.Any(None, vol.Coerce(float)),
                                  vol.Optional("numbering"): str})
@websocket_api.require_admin
@callback
def ws_categories_save(hass, connection, msg) -> None:
    _change(hass, connection, msg, lambda inst: inst.ref.categories_save(
        msg["categories"], msg.get("second_window"), msg.get("numbering")))


@websocket_api.websocket_command({vol.Required("type"): f"{P}/settings/save",
                                  vol.Optional("notify_keypad"): bool,
                                  vol.Optional("panel_title"): vol.Any(None, str),
                                  vol.Optional("backup"): {vol.Optional("on_change"): bool,
                                                           vol.Optional("nightly"): bool,
                                                           vol.Optional("keep"): vol.All(int, vol.Range(1, 365))}})
@websocket_api.require_admin
@websocket_api.async_response
async def ws_settings_save(hass, connection, msg) -> None:
    async def run() -> None:
        inst = _ready(hass)
        settings = inst.ref.settings
        if "notify_keypad" in msg:
            settings["notify_keypad"] = msg["notify_keypad"]
        if "backup" in msg:
            settings["backup"] = {**settings.get("backup", {}), **msg["backup"]}
        if "panel_title" in msg:
            settings["panel_title"] = (msg["panel_title"] or "").strip() or None
            await async_rename_panel(hass, settings["panel_title"])
        inst.ref.touch()
        inst.changed()
    await _guard(connection, msg, run())


HANDLERS = (ws_state, ws_subscribe, ws_person_save, ws_person_delete, ws_person_enable, ws_person_admin, ws_category_enable,
            ws_credential_set, ws_finger_update, ws_finger_delete, ws_finger_import, ws_quarantine_assign, ws_quarantine_delete,
            ws_reader_align, ws_categories_save, ws_settings_save)


@callback
def async_register(hass: HomeAssistant) -> None:
    for handler in HANDLERS:
        websocket_api.async_register_command(hass, handler)
