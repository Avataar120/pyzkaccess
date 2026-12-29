"""WebSocket API used by the management panel (admins only)."""
from __future__ import annotations

import logging
import time
from typing import Any

import voluptuous as vol
from homeassistant.components import websocket_api
from homeassistant.core import HomeAssistant, callback
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers import entity_registry as er
from homeassistant.helpers.dispatcher import async_dispatcher_connect, async_dispatcher_send
from homeassistant.util import dt as dt_util

from .attribution import finger_stats, with_probable
from .const import (CONF_POLL_INTERVAL, DEFAULT_SECOND_WINDOW, DOMAIN, NUMBERING_CATEGORY, NUMBERING_PLAIN,
                    POLL_INTERVAL_MAX, POLL_INTERVAL_MIN, PUSH_ENROLL_PIN, SLOW_THRESHOLD_SECONDS)
from .coordinator import ZKCoordinator, poll_interval, signal_changed, signal_event
from .helpers import public_event
from .panel import async_rename_panel

_LOGGER = logging.getLogger(__name__)

ENTRY = vol.Required("entry_id")


def _coordinator(hass: HomeAssistant, entry_id: str) -> ZKCoordinator:
    entry = hass.config_entries.async_get_entry(entry_id)
    if entry is None or entry.domain != DOMAIN or not hasattr(entry, "runtime_data"):
        raise HomeAssistantError(translation_domain=DOMAIN, translation_key="not_loaded",
                                 translation_placeholders={"device": entry_id})
    return entry.runtime_data


def _reference(hass: HomeAssistant):
    """The installation when its reference exists (0.7): people are changed there."""
    from .installation import installation
    inst = installation(hass)
    return inst if inst.ref is not None else None


def _state(coord: ZKCoordinator) -> dict[str, Any]:
    info = coord.info
    status = coord.data.status if coord.data else None
    doors = (info.lock_count if info else None) or 1
    return {
        "device": {
            "title": coord.config_entry.title,
            "serial": coord.config_entry.unique_id,
            "firmware": info.firmware if info else None,
            "machine_type": info.machine_type if info else None,
            "doors": doors,
            "connected": coord.last_update_success,
        },
        "door_status": [
            {"door": d, "open": status.door_open(d), "alarm": status.alarm(d) or status.open_timeout(d)}
            for d in range(1, doors + 1)
        ] if status else [],
        "snapshot": coord.snapshot,
        "categories": coord.store.categories,
        "second_window": coord.store.data.get("second_window", DEFAULT_SECOND_WINDOW),
        "numbering": coord.store.data["numbering"],
        "settings": {"backup": coord.store.data["backup"],
                     "notify_keypad": coord.store.data.get("notify_keypad", True),
                     "panel_title": coord.store.data.get("panel_title"),
                     "maintenance": coord.maintenance,
                     "poll_interval": poll_interval(coord.config_entry.options)},
        "enrollment": ({k: v for k, v in coord.enrollment.items() if k != "uploaded"}
                       if coord.enrollment else None),
        "push": coord.push,
        "tags": coord.store.data["tags"],
        "phone_pairing": coord.phone_pairing and {k: v for k, v in coord.phone_pairing.items() if k != "until"},
        "clock_offset": coord.clock_offset,
        "response_time": coord.response_time,
        "last_restart": coord.store.data.get("last_restart"),
        # Response time chart: the panel reads the recorder history of this sensor.
        "response_entity": er.async_get(coord.hass).async_get_entity_id(
            "sensor", DOMAIN, f"{coord.config_entry.unique_id}_response_time"),
        "slow_threshold": SLOW_THRESHOLD_SECONDS,
        "restart_history": coord.store.data.get("restart_history", []),
    }


def _reply(connection: websocket_api.ActiveConnection, msg: dict, result: Any = None) -> None:
    connection.send_result(msg["id"], result)


async def _guard(connection, msg, coro, after=None) -> None:
    try:
        result = await coro
    except HomeAssistantError as ex:
        connection.send_error(msg["id"], "failed", str(ex))
        return
    if after is not None:
        after(result)
    _reply(connection, msg, result)


def _person_of(coord: ZKCoordinator, user_id: int) -> int | None:
    """The person a UserID belongs to, or None (for mirroring to the synced readers)."""
    split = coord.manager.numbering.split(user_id)
    return split[0] if split else None


def _door_ok(connection, msg, coord) -> bool:
    """False (error sent) when the device has no door ``msg["door"]``."""
    try:
        coord.check_door(msg["door"])
    except HomeAssistantError as ex:
        connection.send_error(msg["id"], "failed", str(ex))
        return False
    return True


# --------------------------------------------------------------------- reading
@websocket_api.websocket_command({vol.Required("type"): f"{DOMAIN}/devices"})
@callback
def ws_devices(hass: HomeAssistant, connection, msg) -> None:
    out = []
    for entry in hass.config_entries.async_entries(DOMAIN):
        if hasattr(entry, "runtime_data"):
            out.append({"entry_id": entry.entry_id, "title": entry.title, "serial": entry.unique_id})
    _reply(connection, msg, out)


@websocket_api.websocket_command({vol.Required("type"): f"{DOMAIN}/state", ENTRY: str,
                                  vol.Optional("refresh", default=False): bool})
@websocket_api.require_admin
@websocket_api.async_response
async def ws_state(hass: HomeAssistant, connection, msg) -> None:
    async def run():
        coord = _coordinator(hass, msg["entry_id"])
        if msg["refresh"] or coord.snapshot is None:
            await coord.async_refresh_snapshot(silent=True)
        return _state(coord)
    await _guard(connection, msg, run())


#: ``entry_id`` of the history and subscribe commands that covers every reader
ALL_READERS = "all"


def _readers(hass: HomeAssistant, entry_id: str) -> list[ZKCoordinator]:
    """The reader ``entry_id``, or every loaded reader for :data:`ALL_READERS`."""
    if entry_id != ALL_READERS:
        return [_coordinator(hass, entry_id)]
    return [e.runtime_data for e in hass.config_entries.async_loaded_entries(DOMAIN) if hasattr(e, "runtime_data")]


def _tagged(coord: ZKCoordinator, ev: dict) -> dict:
    """An access event with its reader (events stored before the field existed get it too)."""
    return {**ev, "entry_id": coord.config_entry.entry_id, "reader": ev.get("reader") or coord.reader_name()}


@websocket_api.websocket_command({vol.Required("type"): f"{DOMAIN}/history", ENTRY: str,
                                  vol.Optional("limit", default=200): vol.All(int, vol.Range(1, 500))})
@callback
def ws_history(hass: HomeAssistant, connection, msg) -> None:
    """Latest access events of one reader, or of all readers (``entry_id: "all"``), newest first."""
    history: list[dict] = []
    for coord in _readers(hass, msg["entry_id"]):
        # The refusals carry the person they probably belong to (see attribution.py).
        events = with_probable(coord.store.data["history"][-msg["limit"]:])
        history += [_tagged(coord, ev) for ev in reversed(events)]
    # Newest first; the sort is stable, so events of the same second keep their order.
    history.sort(key=lambda ev: ev.get("time") or "", reverse=True)
    history = history[:msg["limit"]]
    # Card numbers only for administrators (the panel); the activity card works without them.
    if not connection.user.is_admin:
        history = [public_event(ev) for ev in history]
    _reply(connection, msg, history)


@websocket_api.websocket_command({vol.Required("type"): f"{DOMAIN}/finger_stats", ENTRY: str})
@websocket_api.require_admin
@callback
def ws_finger_stats(hass: HomeAssistant, connection, msg) -> None:
    """Fingerprint readings and failures of the last 7 days, one item per reader."""
    now = dt_util.now()
    _reply(connection, msg, [{"entry_id": coord.config_entry.entry_id, **finger_stats(coord.store.data["history"], now)}
                             for coord in _readers(hass, msg["entry_id"])])


@websocket_api.websocket_command({vol.Required("type"): f"{DOMAIN}/subscribe", ENTRY: str})
@callback
def ws_subscribe(hass: HomeAssistant, connection, msg) -> None:
    """Push access events and "changed" notices until the panel unsubscribes (one reader, or
    every reader with ``entry_id: "all"``)."""
    coords = _readers(hass, msg["entry_id"])
    unsubs = []
    for coord in coords:
        def on_event(ev: dict, coord: ZKCoordinator = coord) -> None:
            ev = _tagged(coord, ev)
            if not connection.user.is_admin:
                ev = public_event(ev)
            connection.send_message(websocket_api.event_message(msg["id"], {"kind": "event", "event": ev}))

        def on_changed(extra: dict | None = None, coord: ZKCoordinator = coord) -> None:
            connection.send_message(websocket_api.event_message(
                msg["id"], {"kind": "changed", "entry_id": coord.config_entry.entry_id, **(extra or {})}))

        entry_id = coord.config_entry.entry_id
        unsubs += [async_dispatcher_connect(hass, signal_event(entry_id), callback(on_event)),
                   async_dispatcher_connect(hass, signal_changed(entry_id), callback(on_changed))]

    @callback
    def unsubscribe() -> None:
        for unsub in unsubs:
            unsub()

    connection.subscriptions[msg["id"]] = unsubscribe
    _reply(connection, msg)


# --------------------------------------------------------------------- persons
@websocket_api.websocket_command({vol.Required("type"): f"{DOMAIN}/person/save", ENTRY: str,
                                  vol.Optional("person"): vol.Any(None, int), vol.Required("name"): str,
                                  vol.Optional("ha_person"): vol.Any(None, str)})
@websocket_api.require_admin
@websocket_api.async_response
async def ws_person_save(hass, connection, msg) -> None:
    coord = _coordinator(hass, msg["entry_id"])
    if (inst := _reference(hass)) is not None:
        await _guard(connection, msg, inst.async_change(
            lambda ref: ref.person_save(msg.get("person"), msg["name"], msg.get("ha_person"))))
        return
    await _guard(connection, msg, coord.async_run(coord.manager.person_save, msg.get("person"),
                                                 msg["name"], msg.get("ha_person")),
                 after=lambda person: coord.mirror(person))


@websocket_api.websocket_command({vol.Required("type"): f"{DOMAIN}/person/delete", ENTRY: str,
                                  vol.Required("person"): int})
@websocket_api.require_admin
@websocket_api.async_response
async def ws_person_delete(hass, connection, msg) -> None:
    coord = _coordinator(hass, msg["entry_id"])
    if (inst := _reference(hass)) is not None:
        await _guard(connection, msg, inst.async_change(lambda ref: ref.person_delete(msg["person"])))
        return

    async def run():
        await coord.async_backup(f"before deleting person {msg['person']}")
        await coord.async_run(coord.manager.person_delete, msg["person"])
    await _guard(connection, msg, run(), after=lambda _r: coord.mirror_delete(msg["person"]))


@websocket_api.websocket_command({vol.Required("type"): f"{DOMAIN}/person/enable", ENTRY: str,
                                  vol.Required("person"): int, vol.Required("enabled"): bool})
@websocket_api.require_admin
@websocket_api.async_response
async def ws_person_enable(hass, connection, msg) -> None:
    coord = _coordinator(hass, msg["entry_id"])
    if (inst := _reference(hass)) is not None:
        await _guard(connection, msg, inst.async_change(lambda ref: ref.person_enable(msg["person"], msg["enabled"])))
        return
    await _guard(connection, msg, coord.async_run(coord.manager.person_enable, msg["person"], msg["enabled"]),
                 after=lambda _r: coord.mirror(msg["person"]))


@websocket_api.websocket_command({vol.Required("type"): f"{DOMAIN}/person/category_enable", ENTRY: str,
                                  vol.Required("person"): int, vol.Required("digit"): vol.All(int, vol.Range(0, 9)),
                                  vol.Required("enabled"): bool})
@websocket_api.require_admin
@websocket_api.async_response
async def ws_person_category_enable(hass, connection, msg) -> None:
    """Switch one category on or off for one person."""
    coord = _coordinator(hass, msg["entry_id"])
    if (inst := _reference(hass)) is not None:
        await _guard(connection, msg, inst.async_change(
            lambda ref: ref.category_enable(msg["person"], msg["digit"], msg["enabled"])))
        return
    await _guard(connection, msg, coord.async_run(coord.manager.category_enable, msg["person"], msg["digit"],
                                                  msg["enabled"]),
                 after=lambda _r: coord.mirror(msg["person"]))


@websocket_api.websocket_command({vol.Required("type"): f"{DOMAIN}/credential/set", ENTRY: str,
                                  vol.Required("person"): int, vol.Required("digit"): vol.All(int, vol.Range(0, 9)),
                                  vol.Optional("card"): vol.Any(None, vol.All(int, vol.Range(1, 4294967295))),
                                  vol.Optional("code"): vol.Any(None, str),
                                  # card slot: 0 = card 1, 1 = card 2, None = first free one
                                  vol.Optional("slot", default=0): vol.Any(None, vol.All(int, vol.Range(0, 8)))})
@websocket_api.require_admin
@websocket_api.async_response
async def ws_credential_set(hass, connection, msg) -> None:
    coord = _coordinator(hass, msg["entry_id"])
    card = msg["card"] if "card" in msg else "keep"
    code = msg["code"] if "code" in msg else "keep"
    if (inst := _reference(hass)) is not None:
        def change(ref):
            slot = 0
            if card != "keep":
                slot = ref.card_set(msg["person"], msg["digit"], card, msg["slot"])
            if code != "keep":
                ref.code_set(msg["person"], msg["digit"], code, msg["slot"])
            return ref.numbering.card_user_id(msg["person"], msg["digit"], slot or 0)
        await _guard(connection, msg, inst.async_change(change))
        return
    await _guard(connection, msg, coord.async_run(coord.manager.credential_set, msg["person"],
                                                 msg["digit"], card, code, msg["slot"]),
                 after=lambda _r: coord.mirror(msg["person"]))


# --------------------------------------------------------------------- fingers
@websocket_api.websocket_command({vol.Required("type"): f"{DOMAIN}/finger/delete", ENTRY: str,
                                  vol.Required("user_id"): int, vol.Required("finger_id"): int})
@websocket_api.require_admin
@websocket_api.async_response
async def ws_finger_delete(hass, connection, msg) -> None:
    coord = _coordinator(hass, msg["entry_id"])
    if (inst := _reference(hass)) is not None:
        def change(ref):
            num, fid = inst.finger_on_reader(coord, msg["user_id"], msg["finger_id"])
            ref.finger_delete(num, fid)
        await _guard(connection, msg, inst.async_change(change))
        return
    await _guard(connection, msg, coord.async_run(coord.manager.finger_delete, msg["user_id"], msg["finger_id"]),
                 after=lambda _r: coord.mirror(_person_of(coord, msg["user_id"])))


@websocket_api.websocket_command({vol.Required("type"): f"{DOMAIN}/finger/update", ENTRY: str,
                                  vol.Required("user_id"): int, vol.Required("finger_id"): int,
                                  vol.Optional("digit"): vol.Any(None, vol.All(int, vol.Range(0, 9))),
                                  vol.Optional("physical"): vol.Any(None, vol.All(int, vol.Range(0, 9)))})
@websocket_api.require_admin
@websocket_api.async_response
async def ws_finger_update(hass, connection, msg) -> None:
    coord = _coordinator(hass, msg["entry_id"])
    if (inst := _reference(hass)) is not None:
        async def run():
            def change(ref):
                num, fid = inst.finger_on_reader(coord, msg["user_id"], msg["finger_id"])
                ref.finger_update(num, fid, msg.get("digit"), msg.get("physical"))
                return fid
            fid = await inst.async_change(change)
            from .installation import algorithm
            return list(inst.ref.desired(algorithm(coord), coord.manager.door_mask)["placement"].get(fid, ()))
        await _guard(connection, msg, run())
        return
    if msg.get("digit") is None:
        # Only the physical finger (or "not placed"): rewrites the template's FingerID on the device.
        split = coord.manager.numbering.split(msg["user_id"])
        person_ids = coord.person_user_ids(split[0]) if split else []
        await _guard(connection, msg, coord.async_run(
            coord.manager.finger_place, msg["user_id"], msg["finger_id"], msg.get("physical"), person_ids),
            after=lambda _r: coord.mirror(_person_of(coord, msg["user_id"])))
        return
    await _guard(connection, msg, coord.async_run(coord.manager.finger_update, msg["user_id"], msg["finger_id"],
                                                 msg.get("digit"), msg.get("physical")),
                 after=lambda _r: coord.mirror(_person_of(coord, msg["user_id"])))


@websocket_api.websocket_command({vol.Required("type"): f"{DOMAIN}/enroll/start", ENTRY: str,
                                  vol.Required("person"): int, vol.Required("digit"): vol.All(int, vol.Range(0, 9)),
                                  vol.Optional("physical"): vol.Any(None, vol.All(int, vol.Range(0, 9))),
                                  vol.Optional("replace"): str})
@websocket_api.require_admin
@websocket_api.async_response
async def ws_enroll_start(hass, connection, msg) -> None:
    """``replace``: id of the current fingerprint of this finger. It is taken off this reader
    first (a reader refuses a finger it knows), and put back if the enrollment does not end."""
    coord = _coordinator(hass, msg["entry_id"])

    async def run():
        if coord.identify is not None:
            raise HomeAssistantError(translation_domain=DOMAIN, translation_key="identify_running")
        if coord.push and coord.installation.ref is not None:
            return start_push_upload()
        if coord.installation.ref is not None:
            check_ref()
        # No sync pass may slip between the preparation (user created on the reader) and
        # the enrollment: it would take the new user for one created on the keypad.
        coord.enrollment_collecting = True
        try:
            await coord.installation.async_wait_idle(coord.config_entry.entry_id)
            return await start()
        finally:
            coord.enrollment_collecting = False

    def start_push_upload():
        # 0.7, PUSH terminal: nothing to prepare on the terminal (no request to it, the
        # instructions show at once). The finger enrolled under the temporary UserID is
        # uploaded by the terminal; the reference takes it and the passes write it.
        ref = coord.installation.ref
        if str(msg["person"]) not in ref.persons:
            raise HomeAssistantError(f"unknown person {msg['person']}")
        if ref.category(msg["digit"]) is None:
            raise HomeAssistantError(f"category {msg['digit']} is not configured")
        user_id = ref.numbering.user_id(msg["person"], msg["digit"])
        owner = ref.numbering.split(PUSH_ENROLL_PIN)
        if owner is not None and str(owner[0]) in ref.persons:
            # Plain numbering: UserID 1 is a person's; it is deleted after the enrolment.
            raise HomeAssistantError(f"UserID {PUSH_ENROLL_PIN} belongs to a person: it is used to enroll "
                                     "on the terminal, give that person another number first")
        held = to_hold()
        # The terminal's menu asks for an administrator, and refuses every command while it is
        # open: a fingerprint that opens it is only taken off if something else opens it.
        menu = coord.installation.menu_access(coord, held) if held else None
        if menu == []:
            raise HomeAssistantError(translation_domain=DOMAIN, translation_key="last_admin_credential")
        coord.client.take_uploaded_templates(PUSH_ENROLL_PIN)     # drop older uploads
        enr = coord.start_enrollment(user_id, [], msg.get("physical"), PUSH_ENROLL_PIN)
        if held:
            prepare_later(enr, held)
        return {"user_id": user_id, "state": enr["state"], "temp": enr["temp"],
                **({"menu": menu} if menu else {})}

    def to_hold() -> str | None:
        """The fingerprint to take off this reader before the enrollment, if any."""
        if "replace" not in msg:
            return None
        from pyzkaccess_native import SafetyError

        from .engine import ALIGNED
        from .installation import algorithm
        try:
            finger = coord.installation.ref.finger_to_replace(msg["person"], msg.get("physical"), msg["replace"])
        except SafetyError as ex:
            raise HomeAssistantError(str(ex)) from ex
        if str(algorithm(coord)) not in finger["templates"]:
            return None                     # not in this reader's format: not on it
        if coord.installation.reader_state(coord)["state"] != ALIGNED:
            raise HomeAssistantError("this reader is isolated: align it first (Devices tab)")
        return finger["id"]

    def prepare_later(enr: dict[str, Any], held: str | None = None) -> None:
        enr.update(state="preparing", held=held)
        coord.config_entry.async_create_task(hass, prepare(enr), "zkaccess_native enrollment preparation")

    def check_ref() -> None:
        ref = coord.installation.ref
        if str(msg["person"]) not in ref.persons:
            raise HomeAssistantError(f"unknown person {msg['person']}")
        if ref.category(msg["digit"]) is None:
            raise HomeAssistantError(f"category {msg['digit']} is not configured")

    def start_ref():
        # 0.7, PullSDK reader (MA500...): the instructions show at once. A UserID that Home
        # Assistant already wrote to this (aligned) reader needs nothing: its fingers are
        # known. Otherwise the UserID is created in the background (journaled: the MA500 may
        # hand out a slot another user has), while the keypad menu is being opened.
        user_id = coord.installation.ref.numbering.user_id(msg["person"], msg["digit"])
        if held := to_hold():
            prepare_later(coord.start_enrollment(user_id, [], msg.get("physical")), held)
            return {"user_id": user_id, "state": "preparing", "temp": None}
        known = coord.installation.written_fingers(coord, user_id)
        if known is not None:
            enr = coord.start_enrollment(user_id, known, msg.get("physical"))
            return {"user_id": user_id, "state": enr["state"], "temp": None}
        prepare_later(coord.start_enrollment(user_id, [], msg.get("physical")))
        return {"user_id": user_id, "state": "preparing", "temp": None}

    async def prepare(enr: dict[str, Any]) -> None:
        try:
            baseline: list[int] | None = [] if enr["temp"] is not None else None
            if enr.get("held"):
                await coord.installation.async_hold_finger(coord, enr["held"])
                if baseline is None:
                    baseline = coord.installation.written_fingers(coord, enr["user_id"])
            if baseline is None and coord.enrollment is enr:
                _uid, baseline = await coord.async_run(coord.manager.enroll_start, msg["person"], msg["digit"])
        except Exception as ex:  # noqa: BLE001 - reported to the panel
            _LOGGER.error("Enrollment: preparing UserID %s failed: %s", enr["user_id"], ex)
            if coord.enrollment is enr:
                enr.update(state="error", error=str(ex), stage="prepare")
                coord.enrollment = None
                coord.installation.release_finger(coord, enr)
                async_dispatcher_send(hass, signal_changed(coord.config_entry.entry_id), {"enroll": dict(enr)})
            return
        if coord.enrollment is not enr:     # cancelled meanwhile
            coord.installation.release_finger(coord, enr)
            return
        enr.update(baseline=baseline, state="waiting", started=time.monotonic())
        async_dispatcher_send(hass, signal_changed(coord.config_entry.entry_id), {"enroll": dict(enr)})

    async def start():
        if coord.installation.ref is not None and not coord.push:
            return start_ref()
        if coord.push:
            # PUSH terminal (F34 Lite...): enrolled on its menu under a temporary UserID,
            # then moved to the person's UserID.
            user_id, baseline = await coord.async_run(coord.manager.enroll_start_push, msg["person"],
                                                      msg["digit"], PUSH_ENROLL_PIN)
            enr = coord.start_enrollment(user_id, baseline, msg.get("physical"), PUSH_ENROLL_PIN)
        else:
            user_id, baseline = await coord.async_run(coord.manager.enroll_start, msg["person"], msg["digit"])
            enr = coord.start_enrollment(user_id, baseline, msg.get("physical"))
        return {"user_id": user_id, "state": enr["state"], "temp": enr["temp"]}
    await _guard(connection, msg, run())


@websocket_api.websocket_command({vol.Required("type"): f"{DOMAIN}/enroll/cancel", ENTRY: str})
@websocket_api.require_admin
@callback
def ws_enroll_cancel(hass, connection, msg) -> None:
    coord = _coordinator(hass, msg["entry_id"])
    enr, coord.enrollment = coord.enrollment, None
    coord.installation.release_finger(coord, enr)
    _reply(connection, msg)


# -------------------------------------------------------------- identification
@websocket_api.websocket_command({vol.Required("type"): f"{DOMAIN}/identify/start", ENTRY: str,
                                  vol.Optional("person"): vol.Any(None, int),
                                  vol.Optional("physical"): vol.Any(None, vol.All(int, vol.Range(0, 9)))})
@websocket_api.require_admin
@websocket_api.async_response
async def ws_identify_start(hass, connection, msg) -> None:
    """Identify the next finger placed on the reader. Its events are not published
    (no automation runs); with ``physical``, the finger found is placed on the hand."""
    coord = _coordinator(hass, msg["entry_id"])

    async def run():
        await coord.async_wait_restore()       # the previous identification is put back first
        return coord.start_identify(msg.get("person"), msg.get("physical"))
    await _guard(connection, msg, run())


@websocket_api.websocket_command({vol.Required("type"): f"{DOMAIN}/identify/cancel", ENTRY: str})
@websocket_api.require_admin
@websocket_api.async_response
async def ws_identify_cancel(hass, connection, msg) -> None:
    coord = _coordinator(hass, msg["entry_id"])
    await _guard(connection, msg, coord.async_identify_cancel())


# ---------------------------------------------------------------------- phones
@websocket_api.websocket_command({vol.Required("type"): f"{DOMAIN}/phone/pair_start", ENTRY: str,
                                  vol.Required("person"): int, vol.Required("digit"): vol.All(int, vol.Range(0, 9))})
@websocket_api.require_admin
@callback
def ws_phone_pair_start(hass, connection, msg) -> None:
    coord = _coordinator(hass, msg["entry_id"])
    if not coord.store.data["tags"]:
        connection.send_error(msg["id"], "no_tag", "declare at least one NFC tag in Settings first")
        return
    if coord.store.category(msg["digit"]) is None:
        connection.send_error(msg["id"], "failed", f"category {msg['digit']} is not configured")
        return
    pairing = coord.start_phone_pairing(msg["person"], msg["digit"])
    _reply(connection, msg, {"state": pairing["state"]})


@websocket_api.websocket_command({vol.Required("type"): f"{DOMAIN}/phone/pair_cancel", ENTRY: str})
@websocket_api.require_admin
@callback
def ws_phone_pair_cancel(hass, connection, msg) -> None:
    _coordinator(hass, msg["entry_id"]).phone_pairing = None
    _reply(connection, msg)


@websocket_api.websocket_command({vol.Required("type"): f"{DOMAIN}/phone/update", ENTRY: str,
                                  vol.Required("device_id"): str,
                                  vol.Optional("digit"): vol.All(int, vol.Range(0, 9)),
                                  vol.Optional("enabled"): bool, vol.Optional("name"): str})
@websocket_api.require_admin
@websocket_api.async_response
async def ws_phone_update(hass, connection, msg) -> None:
    coord = _coordinator(hass, msg["entry_id"])

    async def run():
        coord.manager.phone_update(msg["device_id"], msg.get("digit"), msg.get("enabled"), msg.get("name"))
        coord.async_rebuild()
    await _guard(connection, msg, run())


@websocket_api.websocket_command({vol.Required("type"): f"{DOMAIN}/phone/remove", ENTRY: str,
                                  vol.Required("device_id"): str})
@websocket_api.require_admin
@websocket_api.async_response
async def ws_phone_remove(hass, connection, msg) -> None:
    coord = _coordinator(hass, msg["entry_id"])

    async def run():
        coord.manager.phone_remove(msg["device_id"])
        coord.async_rebuild()
    await _guard(connection, msg, run())


@websocket_api.websocket_command({vol.Required("type"): f"{DOMAIN}/tags/save", ENTRY: str,
                                  vol.Required("tags"): dict})
@websocket_api.require_admin
@callback
def ws_tags_save(hass, connection, msg) -> None:
    coord = _coordinator(hass, msg["entry_id"])
    try:
        coord.manager.tags_save(msg["tags"])
    except (ValueError, TypeError) as ex:
        connection.send_error(msg["id"], "failed", str(ex))
        return
    _reply(connection, msg)


# ------------------------------------------------------------------ unassigned
@websocket_api.websocket_command({vol.Required("type"): f"{DOMAIN}/unassigned/assign", ENTRY: str,
                                  vol.Required("user_id"): int, vol.Required("person"): int,
                                  vol.Required("digit"): vol.All(int, vol.Range(0, 9))})
@websocket_api.require_admin
@websocket_api.async_response
async def ws_unassigned_assign(hass, connection, msg) -> None:
    coord = _coordinator(hass, msg["entry_id"])
    await _guard(connection, msg, coord.async_run(coord.manager.assign_unassigned, msg["user_id"],
                                                 msg["person"], msg["digit"]),
                 after=lambda _r: coord.mirror(msg["person"]))


@websocket_api.websocket_command({vol.Required("type"): f"{DOMAIN}/user/delete", ENTRY: str,
                                  vol.Required("user_id"): int})
@websocket_api.require_admin
@websocket_api.async_response
async def ws_user_delete(hass, connection, msg) -> None:
    coord = _coordinator(hass, msg["entry_id"])
    await _guard(connection, msg, coord.async_run(coord.manager.delete_user_id, msg["user_id"]))


# ------------------------------------------------------------------ categories
@websocket_api.websocket_command({vol.Required("type"): f"{DOMAIN}/categories/save", ENTRY: str,
                                  vol.Required("categories"): dict,
                                  vol.Optional("second_window"): vol.Any(None, vol.Coerce(float)),
                                  vol.Optional("numbering"): vol.In([NUMBERING_CATEGORY, NUMBERING_PLAIN])})
@websocket_api.require_admin
@websocket_api.async_response
async def ws_categories_save(hass, connection, msg) -> None:
    coord = _coordinator(hass, msg["entry_id"])
    if (inst := _reference(hass)) is not None:
        await _guard(connection, msg, inst.async_change(lambda ref: ref.categories_save(
            msg["categories"], msg.get("second_window"), msg.get("numbering"))))
        return
    if "numbering" in msg:
        coord.store.data["numbering"] = msg["numbering"]
    await _guard(connection, msg, coord.async_run(coord.manager.categories_save, msg["categories"],
                                                 msg.get("second_window")))


# ------------------------------------------------------------------------ door
@websocket_api.websocket_command({vol.Required("type"): f"{DOMAIN}/door/get", ENTRY: str,
                                  vol.Optional("door", default=1): int})
@websocket_api.require_admin
@websocket_api.async_response
async def ws_door_get(hass, connection, msg) -> None:
    coord = _coordinator(hass, msg["entry_id"])

    async def run():
        settings = await coord.async_run(coord.manager.door_get, coord.check_door(msg["door"]), refresh=False)
        now = await coord.async_run(coord.client.get_time, refresh=False)
        return {"settings": settings, "device_time": now.isoformat() if now else None}
    await _guard(connection, msg, run())


@websocket_api.websocket_command({vol.Required("type"): f"{DOMAIN}/door/set", ENTRY: str,
                                  vol.Optional("door", default=1): int, vol.Required("settings"): dict})
@websocket_api.require_admin
@websocket_api.async_response
async def ws_door_set(hass, connection, msg) -> None:
    coord = _coordinator(hass, msg["entry_id"])
    if not _door_ok(connection, msg, coord):
        return
    await _guard(connection, msg, coord.async_run(coord.manager.door_set, msg["door"], msg["settings"],
                                                 refresh=False))


@websocket_api.websocket_command({vol.Required("type"): f"{DOMAIN}/door/control", ENTRY: str,
                                  vol.Optional("door", default=1): int,
                                  vol.Required("action"): vol.In(["open", "hold", "close", "cancel_alarm"]),
                                  vol.Optional("seconds", default=5): vol.All(int, vol.Range(1, 254))})
@websocket_api.require_admin
@websocket_api.async_response
async def ws_door_control(hass, connection, msg) -> None:
    coord = _coordinator(hass, msg["entry_id"])
    if msg["action"] != "cancel_alarm" and not _door_ok(connection, msg, coord):
        return
    await _guard(connection, msg, coord.async_run(coord.manager.door_control, msg["door"], msg["action"],
                                                 msg["seconds"], refresh=False))


@websocket_api.websocket_command({vol.Required("type"): f"{DOMAIN}/clock/sync", ENTRY: str})
@websocket_api.require_admin
@websocket_api.async_response
async def ws_clock_sync(hass, connection, msg) -> None:
    coord = _coordinator(hass, msg["entry_id"])
    await _guard(connection, msg, coord.async_run(coord.client.set_time, refresh=False))


# --------------------------------------------------------------------- backups
@websocket_api.websocket_command({vol.Required("type"): f"{DOMAIN}/backup/list", ENTRY: str})
@websocket_api.require_admin
@websocket_api.async_response
async def ws_backup_list(hass, connection, msg) -> None:
    coord = _coordinator(hass, msg["entry_id"])
    await _guard(connection, msg, hass.async_add_executor_job(coord.manager.backup_list))


@websocket_api.websocket_command({vol.Required("type"): f"{DOMAIN}/backup/create", ENTRY: str})
@websocket_api.require_admin
@websocket_api.async_response
async def ws_backup_create(hass, connection, msg) -> None:
    coord = _coordinator(hass, msg["entry_id"])
    await _guard(connection, msg, coord.async_run(coord.manager.backup_create, "manual", refresh=False))


@websocket_api.websocket_command({vol.Required("type"): f"{DOMAIN}/backup/download", ENTRY: str,
                                  vol.Required("name"): str})
@websocket_api.require_admin
@websocket_api.async_response
async def ws_backup_download(hass, connection, msg) -> None:
    coord = _coordinator(hass, msg["entry_id"])
    await _guard(connection, msg, hass.async_add_executor_job(coord.manager.backup_read, msg["name"]))


@websocket_api.websocket_command({vol.Required("type"): f"{DOMAIN}/backup/restore", ENTRY: str,
                                  vol.Optional("name"): str, vol.Optional("content"): str,
                                  vol.Required("mode"): vol.In(["merge", "replace"])})
@websocket_api.require_admin
@websocket_api.async_response
async def ws_backup_restore(hass, connection, msg) -> None:
    coord = _coordinator(hass, msg["entry_id"])

    async def run():
        content = msg.get("content")
        if content is None:
            content = await hass.async_add_executor_job(coord.manager.backup_read, msg["name"])
        return await coord.async_run(coord.manager.backup_restore, content, msg["mode"])
    await _guard(connection, msg, run())


@websocket_api.websocket_command({vol.Required("type"): f"{DOMAIN}/backup/import", ENTRY: str,
                                  vol.Required("content"): str})
@websocket_api.require_admin
@websocket_api.async_response
async def ws_backup_import(hass, connection, msg) -> None:
    coord = _coordinator(hass, msg["entry_id"])
    await _guard(connection, msg, hass.async_add_executor_job(coord.manager.backup_import, msg["content"]))


@websocket_api.websocket_command({vol.Required("type"): f"{DOMAIN}/device/restart", ENTRY: str})
@websocket_api.require_admin
@websocket_api.async_response
async def ws_device_restart(hass, connection, msg) -> None:
    """Reboot the device (about 25 s)."""
    coord = _coordinator(hass, msg["entry_id"])
    await _guard(connection, msg, coord.async_restart_device("panel"))


@websocket_api.websocket_command({vol.Required("type"): f"{DOMAIN}/device/response_time", ENTRY: str})
@websocket_api.require_admin
@websocket_api.async_response
async def ws_device_response_time(hass, connection, msg) -> None:
    """Measure the response time now (no automatic reboot from here)."""
    coord = _coordinator(hass, msg["entry_id"])

    async def run():
        value = await coord.async_run(coord._measure_response, refresh=False)
        coord.response_time = round(value, 3)
        coord.async_update_listeners()
        return coord.response_time
    await _guard(connection, msg, run())


@websocket_api.websocket_command({vol.Required("type"): f"{DOMAIN}/settings/save", ENTRY: str,
                                  vol.Optional("backup"): {vol.Optional("on_change"): bool,
                                                           vol.Optional("nightly"): bool,
                                                           vol.Optional("keep"): vol.All(int, vol.Range(1, 500))},
                                  vol.Optional("notify_keypad"): bool,
                                  vol.Optional("panel_title"): vol.All(str, vol.Length(max=40)),
                                  vol.Optional("maintenance"): {vol.Optional("nightly_restart"): bool,
                                                                vol.Optional("slow_restart"): bool},
                                  vol.Optional("poll_interval"): vol.All(vol.Coerce(float),
                                                                         vol.Range(POLL_INTERVAL_MIN, POLL_INTERVAL_MAX))})
@websocket_api.require_admin
@callback
def ws_settings_save(hass, connection, msg) -> None:
    coord = _coordinator(hass, msg["entry_id"])
    if "poll_interval" in msg:
        entry = coord.config_entry
        hass.config_entries.async_update_entry(
            entry, options={**entry.options, CONF_POLL_INTERVAL: round(msg["poll_interval"], 2)})
    if "backup" in msg:
        coord.store.data["backup"].update(msg["backup"])
    if "notify_keypad" in msg:
        coord.store.data["notify_keypad"] = msg["notify_keypad"]
    if "maintenance" in msg:
        coord.maintenance.update(msg["maintenance"])
    if "panel_title" in msg:
        title = msg["panel_title"].strip() or None
        if title != coord.store.data.get("panel_title"):
            coord.store.data["panel_title"] = title
            hass.async_create_task(async_rename_panel(hass, title))
    coord.store.save()
    _reply(connection, msg)


COMMANDS = [ws_devices, ws_state, ws_history, ws_finger_stats, ws_subscribe, ws_person_save, ws_person_delete,
            ws_person_enable, ws_person_category_enable, ws_credential_set, ws_finger_delete, ws_finger_update, ws_enroll_start,
            ws_enroll_cancel, ws_identify_start, ws_identify_cancel, ws_phone_pair_start, ws_phone_pair_cancel, ws_phone_update, ws_phone_remove,
            ws_tags_save, ws_unassigned_assign, ws_user_delete, ws_categories_save, ws_door_get,
            ws_door_set, ws_door_control, ws_clock_sync, ws_backup_list, ws_backup_create,
            ws_backup_download, ws_backup_restore, ws_backup_import, ws_settings_save, ws_device_restart,
            ws_device_response_time]


@callback
def async_register(hass: HomeAssistant) -> None:
    for command in COMMANDS:
        websocket_api.async_register_command(hass, command)
