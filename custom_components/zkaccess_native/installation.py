"""The installation: the reference (Home Assistant = source of truth) and its readers.

One per Home Assistant instance, whatever the number of configured readers. It owns the
reference file (``.storage/zkaccess_native.reference``, written private: readable by Home
Assistant only, it holds the fingerprint templates) and writes it to every reader with the
engine (see ``engine.py``):

- a change of the reference is written to every aligned reader (a reader offline gets it
  when it is back: what it lacks is computed from the reference, not queued);
- a credential added on a reader is put "to assign" and removed from the reader;
- a reader changed behind Home Assistant, or new, is isolated until the user aligns it.

Each reader's sync state (``state``, ``applied``, ``applying``, ``divergence``) lives in its
own store (``sync_state``), so it goes away with the reader.
"""
from __future__ import annotations

import asyncio
import contextlib
import logging
import time
from typing import TYPE_CHECKING, Any, Callable, Optional

from homeassistant.components import persistent_notification
from homeassistant.config_entries import SOURCE_IGNORE
from homeassistant.core import HomeAssistant, callback
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers import device_registry as dr
from homeassistant.helpers.dispatcher import async_dispatcher_send
from homeassistant.helpers.event import async_call_later
from homeassistant.helpers.storage import Store

from . import engine
from .const import CONF_PROTOCOL, DOMAIN, IDENTIFY_PINS, PROTOCOL_PUSH
from .migrate import build_reference
from .reference import Reference, reader_source

if TYPE_CHECKING:
    from .coordinator import ZKCoordinator

_LOGGER = logging.getLogger(__name__)

STORAGE_VERSION = 1
STORAGE_KEY = f"{DOMAIN}.reference"
SIGNAL_INSTALLATION = f"{DOMAIN}_installation_changed"
#: quick changes in a row give one pass per reader
PASS_DELAY = 1.0
#: a pass that could not run (reader busy, offline) is tried again after this delay
RETRY_DELAY = 15.0
#: Enrollment: how long to retry a reader that refuses (menu open), and how often.
ENROLL_RETRY_SECONDS = 120.0
ENROLL_RETRY_STEP = 2.0
#: aligned readers are also checked from time to time (credentials added on the keypad)
CHECK_INTERVAL = 300.0


def algorithm(coord: "ZKCoordinator") -> Optional[int]:
    """Template algorithm of a reader (``~ZKFPVersion``); PullSDK readers use ZKFinger 10."""
    if getattr(coord, "push", False):
        try:
            return int(coord.client.channel.registry.get("~ZKFPVersion") or 10)
        except (TypeError, ValueError):
            return 10
    return 10


def installation(hass: HomeAssistant) -> "Installation":
    data = hass.data.setdefault(DOMAIN, {})
    inst = data.get("installation")
    if inst is None:
        inst = data["installation"] = Installation(hass)
    return inst


def has_roles(coord: "ZKCoordinator") -> bool:
    """PUSH terminals have administrators among their users (they open its menu). A PullSDK
    device does not: the menu of an MA500 is protected by an admin code."""
    return coord.push


class Installation:
    def __init__(self, hass: HomeAssistant) -> None:
        self.hass = hass
        self._store: Store[dict[str, Any]] = Store(hass, STORAGE_VERSION, STORAGE_KEY, private=True,
                                                   atomic_writes=True)
        #: None until loaded, and until migrated from a reader on the first start of 0.7
        self.ref: Optional[Reference] = None
        self._loaded = False
        self._load_lock = asyncio.Lock()
        self.readers: dict[str, "ZKCoordinator"] = {}
        self._timers: dict[str, Callable[[], None]] = {}
        #: one pass at a time per reader (a pass waiting for the lock re-checks the reader)
        self._locks: dict[str, asyncio.Lock] = {}
        #: what runs on each reader now ("sync": writing a change, "check": periodic
        #: comparison), and what is planned within seconds: shown at the top of the panel
        self._activity: dict[str, str] = {}
        self._planned: dict[str, str] = {}
        #: entry id -> what the last pass found (for the panel)
        self.last: dict[str, dict[str, Any]] = {}
        self._isolation_notified: set[str] = set()
        #: entry id -> stops watching that reader going offline / coming back
        self._unsub_online: dict[str, Callable[[], None]] = {}

    # ---------------------------------------------------------------- storage
    async def async_load(self) -> None:
        async with self._load_lock:
            if self._loaded:
                return
            data = await self._store.async_load()
            if data:
                self.ref = Reference(data)
                if self.ref.record_usb_sources():
                    self.save()
            self._loaded = True

    @callback
    def save(self) -> None:
        if self.ref is not None:
            self._store.async_delay_save(lambda: self.ref.data, 1.0)

    async def async_save_now(self) -> None:
        if self.ref is not None:
            await self._store.async_save(self.ref.data)

    # ---------------------------------------------------------------- readers
    async def async_register(self, coord: "ZKCoordinator") -> None:
        """A reader is set up (its first refresh done)."""
        await self.async_load()
        entry_id = coord.config_entry.entry_id
        self.readers[entry_id] = coord
        self._watch_online(coord)
        self.mirror_store(coord)
        if self.ref is None:
            if not self._migration_source(coord):
                _LOGGER.info("%s waits for the reference to be built from another reader", coord.reader_name())
                return
            await self._async_migrate(coord)
            for other in self.readers.values():
                self.mirror_store(other)
            # The source reader is the reference: aligned at once (fingers renumbered by
            # physical finger; what belongs to nobody was put to assign by the migration).
            try:
                await self.async_pass(entry_id, align=True, import_unknown=False)
            except Exception as ex:  # noqa: BLE001 - stays isolated: the user aligns it from the panel
                _LOGGER.warning("Aligning %s on the new reference failed: %s", coord.reader_name(), ex)
            for other in self.readers:
                if other != entry_id:
                    self.schedule(other, 0)
            return
        self.schedule(entry_id, 0)

    @callback
    def _watch_online(self, coord: "ZKCoordinator") -> None:
        """Tell the panel as soon as a reader goes offline or comes back."""
        entry_id = coord.config_entry.entry_id
        online = coord.last_update_success

        @callback
        def updated() -> None:
            nonlocal online
            if coord.last_update_success != online:
                online = coord.last_update_success
                async_dispatcher_send(self.hass, SIGNAL_INSTALLATION)

        if unsub := self._unsub_online.pop(entry_id, None):
            unsub()
        self._unsub_online[entry_id] = coord.async_add_listener(updated)

    def _migration_source(self, coord: "ZKCoordinator") -> bool:
        """The reference is built from a PullSDK reader when there is one (its rights can be
        read back, and up to 0.6 it held the fingers' records); otherwise from the first."""
        if not coord.push:
            return True
        return not any(e.data.get(CONF_PROTOCOL) != PROTOCOL_PUSH and not e.disabled_by
                       for e in self.hass.config_entries.async_entries(DOMAIN))

    async def async_unregister(self, coord: "ZKCoordinator") -> None:
        """The reader is unloaded. A pass running on it is let finish (its writes run in the
        executor and cannot be cut half-way)."""
        entry_id = coord.config_entry.entry_id
        self.readers.pop(entry_id, None)
        if unsub_online := self._unsub_online.pop(entry_id, None):
            unsub_online()
        unsub = self._timers.pop(entry_id, None)
        self._planned.pop(entry_id, None)
        if unsub:
            unsub()
        lock = self._locks.get(entry_id)
        if lock is not None:
            async with lock:        # the pass running on it ends; those waiting see it is gone
                pass
        self.last.pop(entry_id, None)

    async def _async_migrate(self, coord: "ZKCoordinator") -> None:
        """First start of 0.7: the reference is built from this reader and its stored data."""
        algo = algorithm(coord)

        def read() -> tuple[list[dict[str, Any]], list[tuple[int, int, bytes]]]:
            users = coord.client.read_table("user", fields=engine.USER_FIELDS)
            templates = [(t.user_id, t.finger_id, bytes(t.template)) for t in coord.client.get_templates()
                         if t.user_id not in IDENTIFY_PINS]
            return users, templates

        users, templates = await coord.async_run(read, refresh=False, background=True)
        ref, leftovers = build_reference(users, templates, coord.store.data, algo)
        for item in leftovers:
            ref.quarantine_add({**item, "device": coord.config_entry.entry_id, "device_name": coord.reader_name()})
        self.ref = ref
        await self.async_save_now()
        _LOGGER.warning("Reference created from %s: %s person(s), %s credential(s) to assign",
                        coord.reader_name(), len(ref.persons), len(leftovers))

    # ---------------------------------------------------------------- changes
    @callback
    def changed(self) -> None:
        """The reference changed: save it and write it to every reader."""
        self.save()
        for entry_id, coord in self.readers.items():
            self.mirror_store(coord)
            self.schedule(entry_id, PASS_DELAY, "sync")
        async_dispatcher_send(self.hass, SIGNAL_INSTALLATION)

    async def async_change(self, func: Callable[[Reference], Any]) -> Any:
        """Apply a change to the reference and wait until every reader that can take it
        (aligned, online) is written. For the per-reader commands kept from 0.6: they
        answer once the device holds the change, as they did."""
        from homeassistant.exceptions import HomeAssistantError
        from pyzkaccess_native import SafetyError
        try:
            result = func(self.ref)
        except SafetyError as ex:
            raise HomeAssistantError(str(ex)) from ex
        self.changed()
        for entry_id in list(self.readers):
            unsub = self._timers.pop(entry_id, None)
            if unsub:
                unsub()
            await self.async_pass(entry_id)
        return result

    def finger_on_reader(self, coord: "ZKCoordinator", user_id: int, finger_id: int) -> tuple[int, str]:
        """(person, finger entry id) of the template at (UserID, slot) on a reader."""
        from pyzkaccess_native import SafetyError
        placement = self.ref.desired(algorithm(coord), coord.manager.door_mask)["placement"]
        for fid, at in placement.items():
            if at == (user_id, finger_id):
                for num, p in self.ref.persons.items():
                    if any(f["id"] == fid for f in p["fingers"]):
                        return int(num), fid
        raise SafetyError(f"no fingerprint {user_id}:{finger_id} in Home Assistant")

    @callback
    def mirror_store(self, coord: "ZKCoordinator") -> None:
        """Copy what the reader's own code reads from its store (events: who, which
        category; view: which physical finger) from the reference."""
        ref = self.ref
        if ref is None:
            return
        data = coord.store.data
        for key in ("numbering", "second_window", "categories", "notify_keypad", "panel_title"):
            data[key] = ref.settings.get(key)
        data["persons"] = {n: {"ha_person": p.get("ha_person")} for n, p in ref.persons.items()}
        data["disabled"] = {n: [] for n, p in ref.persons.items() if not p.get("enabled", True)}
        data["categories_off"] = {n: list(p.get("categories_off", [])) for n, p in ref.persons.items()
                                  if p.get("categories_off")}
        numbering = ref.numbering
        fingers: dict[str, int] = {}
        for n, p in ref.persons.items():
            for f in p["fingers"]:
                if f.get("finger") is not None:
                    fingers[f"{numbering.user_id(int(n), f['digit'])}:{f['finger']}"] = f["finger"]
        data["fingers"] = fingers
        coord.store.save()
        coord.async_rebuild()

    @callback
    def schedule(self, entry_id: str, delay: float, reason: str = "check") -> None:
        unsub = self._timers.pop(entry_id, None)
        if unsub:
            unsub()
        if self._planned.get(entry_id) == "sync":
            reason = "sync"                    # a change still to write stays one
        if delay <= RETRY_DELAY:
            self._planned[entry_id] = reason
        else:
            self._planned.pop(entry_id, None)

        @callback
        def fire(_now: Any) -> None:
            self._timers.pop(entry_id, None)
            why = self._planned.pop(entry_id, reason)
            if entry_id in self.readers:
                self.hass.async_create_background_task(self.async_pass(entry_id, reason=why),
                                                       f"{DOMAIN} sync {entry_id}")

        self._timers[entry_id] = async_call_later(self.hass, delay, fire)

    def busy(self, coord: "ZKCoordinator") -> Optional[str]:
        """Why the reader cannot be compared now (its content is transient), or None."""
        if coord.enrollment is not None or getattr(coord, "enrollment_collecting", False):
            return "enrollment"
        if coord._identify_busy():
            return "identification"
        if coord.manager.journal.exists():
            return "fingerprint operation not settled"
        if not coord.last_update_success:
            return "offline"
        return None

    async def async_pass(self, entry_id: str, align: bool = False,
                         import_unknown: bool = True, reason: str = "sync") -> Optional[engine.Result]:
        """Compare one reader with the reference and write it (see ``engine.run``)."""
        async with self._locks.setdefault(entry_id, asyncio.Lock()):
            coord = self.readers.get(entry_id)
            if coord is None or self.ref is None:
                return None
            why = self.busy(coord)
            if why is not None:
                if align:
                    raise engine_busy(why)
                self.schedule(entry_id, RETRY_DELAY, reason)
                return None
            self._activity[entry_id] = reason
            async_dispatcher_send(self.hass, SIGNAL_INSTALLATION)
            try:
                return await self._async_pass(coord, align, import_unknown)
            finally:
                self._activity.pop(entry_id, None)
                async_dispatcher_send(self.hass, SIGNAL_INSTALLATION)

    def menu_access(self, coord: "ZKCoordinator", finger_id: str) -> Optional[list[dict[str, Any]]]:
        """What still opens the menu of a terminal once ``finger_id`` is taken off it: the other
        credentials of its administrators. ``None`` when it does not matter: the reader has no
        roles, or this fingerprint is not an administrator's."""
        desired = self.ref.desired(algorithm(coord), coord.manager.door_mask, has_roles(coord))
        admins = {uid for uid, u in desired["users"].items() if u.get("Privilege")}
        uid, _fid = desired["placement"].get(finger_id, (None, None))
        if uid not in admins:
            return None
        found: list[dict[str, Any]] = []
        for num, p in self.ref.persons.items():
            who = {"person": int(num), "name": p["name"]}
            for f in p["fingers"]:
                if f["id"] != finger_id and desired["placement"].get(f["id"], (None,))[0] in admins:
                    found.append({**who, "kind": "finger", "finger": f.get("finger")})
            users = [desired["users"][u] for u in admins if self.ref.owner(u)[0] == int(num)]
            found += [{**who, "kind": kind} for kind, field in (("card", "CardNo"), ("code", "Password"))
                      if any(u[field] for u in users)]
        return found

    async def async_hold_finger(self, coord: "ZKCoordinator", finger_id: str) -> None:
        """Take one fingerprint off a reader while it is enrolled again there: the readers
        refuse a finger they already know. Nothing to undo: the template stays in the
        reference (saved to disk first), so any later pass puts it back (enrollment
        cancelled, timed out or failed, Home Assistant restarted) or writes the new one."""
        entry_id = coord.config_entry.entry_id
        await self.async_save_now()
        async with self._locks.setdefault(entry_id, asyncio.Lock()):
            if coord.manager.journal.exists():
                raise engine_busy("fingerprint operation not settled")
            result = await self._async_pass(coord, False, hold=finger_id)
        # Tried again as long as the enrollment runs: the first pass after it, however it ends.
        self.schedule(entry_id, RETRY_DELAY)
        if result is None or result.state != engine.ALIGNED:
            error = (self.last.get(entry_id) or {}).get("error") or "reader isolated"
            raise engine_busy(f"the current fingerprint could not be removed from the reader: {error}")

    @callback
    def release_finger(self, coord: "ZKCoordinator", enr: Optional[dict[str, Any]]) -> None:
        """An enrollment ended without a new fingerprint: put back the one taken off, now."""
        if enr and enr.get("held") and coord.config_entry.entry_id in self.readers:
            self.schedule(coord.config_entry.entry_id, 0, "sync")

    async def _async_pass(self, coord: "ZKCoordinator", align: bool, import_unknown: bool = True,
                          hold: Optional[str] = None) -> Optional[engine.Result]:
        """``hold``: a fingerprint this pass leaves off the reader (see ``async_hold_finger``)."""
        entry_id = coord.config_entry.entry_id
        store = coord.store
        state = store.data.setdefault("sync_state", {})
        desired = self.ref.desired(algorithm(coord), coord.manager.door_mask, has_roles(coord))
        if hold in desired["placement"]:
            del desired["templates"][desired["placement"].pop(hold)]
        hass = self.hass

        def persist() -> None:
            # Called from the executor: the "applying" marker must be on disk before writing.
            asyncio.run_coroutine_threadsafe(store.async_save_now(), hass.loop).result(30)

        # Temporary UserIDs left by a PUSH enrolment: deleted first, never taken for users
        # created on the reader.
        pending = list(store.data.get("pending_delete") or [])

        def job() -> engine.Result:
            with getattr(coord.client, "batch", contextlib.nullcontext)():
                for pin in pending:
                    coord.client.delete_user(pin)
            return engine.run(coord.client, desired, state, algorithm=algorithm(coord),
                              ignore=[*IDENTIFY_PINS, *pending],
                              persist=persist, align=align, import_unknown=import_unknown)

        try:
            result = await coord.async_run(job, refresh=False, background=True)
        except Exception as ex:  # noqa: BLE001 - offline or failed: retried later, the state says where it stopped
            _LOGGER.warning("Sync of %s failed: %s", coord.reader_name(), ex)
            self.last[entry_id] = {"state": state.get("state") or engine.NEW, "error": str(ex), "at": time.time()}
            self.schedule(entry_id, RETRY_DELAY, self._activity.get(entry_id, "check"))
            async_dispatcher_send(self.hass, SIGNAL_INSTALLATION)
            if align:
                raise
            return None
        if pending:
            left = [p for p in store.data.get("pending_delete") or [] if p not in pending]
            if left:
                store.data["pending_delete"] = left
            else:
                store.data.pop("pending_delete", None)
            await store.async_save_now()
        added = 0
        for item in result.quarantine:
            q = self.ref.quarantine_add({**item, "device": entry_id, "device_name": coord.reader_name()})
            added += q is not None
        if added:
            _LOGGER.warning("%s: %s credential(s) added on the reader without a request, put to assign",
                            coord.reader_name(), added)
            self.save()
            if self.ref.settings.get("notify_keypad", True):
                persistent_notification.async_create(
                    self.hass,
                    f"{added} item(s) were added on {coord.reader_name()} without a request from Home Assistant "
                    "(enrolled or typed on the reader's own menu). They were removed from the reader and are "
                    "waiting in the access control panel, tab “To assign”.",
                    title="Access control: to assign", notification_id=f"{DOMAIN}_to_assign")
        if result.state == engine.ISOLATED and entry_id not in self._isolation_notified:
            self._isolation_notified.add(entry_id)
            persistent_notification.async_create(
                self.hass,
                f"{coord.reader_name()} differs from Home Assistant and is isolated: nothing is written to it "
                f"until it is aligned (access control panel, tab “Devices”). Reason: {'; '.join(result.divergence)}",
                title="Access control: reader isolated", notification_id=f"{DOMAIN}_isolated_{entry_id}")
        elif result.state == engine.ALIGNED and entry_id in self._isolation_notified:
            self._isolation_notified.discard(entry_id)
            persistent_notification.async_dismiss(self.hass, f"{DOMAIN}_isolated_{entry_id}")
        _LOGGER.debug("Sync of %s: %s, %s write(s), %s to assign%s", coord.reader_name(), result.state,
                      result.writes, len(result.quarantine),
                      f" ({'; '.join(result.divergence)})" if result.divergence else "")
        self.last[entry_id] = {"state": result.state, "divergence": result.divergence, "gaps": result.gaps,
                               "writes": result.writes, "at": time.time()}
        if result.writes:
            await coord.async_refresh_snapshot(silent=True)
        if result.state == engine.ALIGNED:
            self.schedule(entry_id, CHECK_INTERVAL)
        if result.admins:
            owners = {o[0] for o in map(self.ref.owner, result.admins) if o}
            for num in owners:
                self.ref.person_admin(num, True)
            _LOGGER.warning("%s: administrator(s) already set on the reader, kept: person %s",
                            coord.reader_name(), ", ".join(map(str, sorted(owners))))
            self.changed()
        async_dispatcher_send(self.hass, SIGNAL_INSTALLATION)
        return result

    async def async_enrolled(self, coord: "ZKCoordinator", enr: dict[str, Any]) -> None:
        """A fingerprint requested from Home Assistant was enrolled on ``coord``: its template
        enters the reference, then goes to every reader of the same algorithm."""
        if self.ref is None:
            return
        user_id, finger_id = enr["user_id"], enr["finger_id"]
        split = coord.manager.numbering.split(user_id)
        algo = algorithm(coord)
        state = coord.store.data.setdefault("sync_state", {})
        coord.enrollment_collecting = True
        if enr.get("uploaded") is not None:
            await self._async_enrolled_uploaded(coord, enr, split, algo)
            return
        try:
            def job() -> bytes:
                tpl = next((t for t in coord.client.get_templates(user_id) if t.finger_id == finger_id), None)
                engine.adopt(coord.client, state, [user_id] + ([enr["temp"]] if enr.get("temp") is not None else []),
                             roles=has_roles(coord))
                if tpl is None:
                    raise ValueError(f"template {user_id}:{finger_id} not found after enrollment")
                return bytes(tpl.template)

            data = await self._async_retry(coord, job)
            if split is None or algo is None:
                raise ValueError(f"UserID {user_id} does not belong to a person")
            physical = enr.get("physical")
            self.ref.finger_add(split[0], split[1], physical, algo, data,
                                fid=None if physical is not None else finger_id, source=self._source(coord))
            await coord.store.async_save_now()
            await self.async_save_now()
        except Exception:  # noqa: BLE001 - the finger stays on the reader: put to assign at the next pass
            _LOGGER.exception("Enrollment on %s: the fingerprint could not be added to the reference",
                              coord.reader_name())
        finally:
            coord.enrollment_collecting = False
        self.changed()

    @staticmethod
    def _source(coord: "ZKCoordinator") -> dict[str, Any]:
        return reader_source(coord.config_entry.entry_id, coord.reader_name())

    def _sources_view(self, f: dict[str, Any]) -> list[dict[str, Any]]:
        """What a finger was enrolled on, per format; a reader still set up has its current name."""
        out = []
        for algo, src in sorted(self.ref.finger_sources(f).items(), key=lambda kv: int(kv[0])):
            src = src or {}
            coord = self.readers.get(src.get("device"))
            out.append({"format": int(algo), "kind": src.get("kind"),
                        "name": coord.reader_name() if coord else src.get("name")})
        return out

    async def _async_retry(self, coord: "ZKCoordinator", job: Callable[[], Any]) -> Any:
        """Run ``job`` on the reader, again while the reader refuses (a terminal refuses
        queries while its menu is open, and a little after)."""
        deadline = time.monotonic() + ENROLL_RETRY_SECONDS
        while True:
            try:
                return await coord.async_run(job, refresh=False, background=True)
            except HomeAssistantError:
                if time.monotonic() > deadline:
                    raise
                await asyncio.sleep(ENROLL_RETRY_STEP)

    async def _async_enrolled_uploaded(self, coord: "ZKCoordinator", enr: dict[str, Any],
                                       split: Optional[tuple[int, int]], algo: Optional[int]) -> None:
        """PUSH enrolment: the terminal uploaded the template of the temporary UserID. It enters
        the reference at once (the other readers get it now). The temporary UserID is deleted
        by the terminal's next pass (retried while the terminal refuses: menu still open)."""
        tpl, temp = enr["uploaded"], enr["temp"]
        try:
            if split is None or algo is None:
                raise ValueError(f"UserID {enr['user_id']} does not belong to a person")
            physical = enr.get("physical")
            self.ref.finger_add(split[0], split[1], physical, algo, bytes(tpl.template),
                                fid=None if physical is not None else tpl.finger_id,
                                source=self._source(coord))
            pending = coord.store.data.setdefault("pending_delete", [])
            if temp not in pending:
                pending.append(temp)
            await coord.store.async_save_now()
            await self.async_save_now()
        except Exception:  # noqa: BLE001 - what stays on the reader is put to assign by the next pass
            _LOGGER.exception("Enrollment on %s: the fingerprint could not be added to the reference",
                              coord.reader_name())
        finally:
            coord.enrollment_collecting = False
        self.changed()

    async def async_wait_idle(self, entry_id: str) -> None:
        """Wait for the pass running on a reader, if any."""
        lock = self._locks.get(entry_id)
        if lock is not None:
            async with lock:
                pass

    @callback
    def reader_changed(self, coord: "ZKCoordinator") -> None:
        """The reader's content changed (seen by the poll): compare it soon."""
        if coord.config_entry.entry_id in self.readers and not self.busy(coord):
            self.schedule(coord.config_entry.entry_id, PASS_DELAY)

    def written_fingers(self, coord: "ZKCoordinator", user_id: int) -> Optional[list[int]]:
        """The finger slots of ``user_id`` on an aligned reader, from what was last written
        there (no request to the reader); None when the UserID is not known to be on it."""
        st = coord.store.data.get("sync_state") or {}
        applied = st.get("applied") or {}
        if st.get("state") != engine.ALIGNED or st.get("applying") or str(user_id) not in applied.get("users", {}):
            return None
        prefix = f"{user_id}:"
        return sorted(int(k[len(prefix):]) for k in applied.get("templates", {}) if k.startswith(prefix))

    # ---------------------------------------------------------------- status
    def reader_state(self, coord: "ZKCoordinator") -> dict[str, Any]:
        entry_id = coord.config_entry.entry_id
        state = coord.store.data.get("sync_state") or {}
        last = self.last.get(entry_id, {})
        return {"entry_id": entry_id, "name": coord.reader_name(), "algorithm": algorithm(coord),
                "roles": has_roles(coord),
                "state": state.get("state") or engine.NEW, "divergence": state.get("divergence") or [],
                "gaps": last.get("gaps") or {}, "error": last.get("error"), "checked": last.get("at"),
                "online": bool(coord.last_update_success), "busy": self.busy(coord),
                "activity": self._activity.get(entry_id) or self._planned.get(entry_id)}

    def not_loaded(self) -> list[dict[str, Any]]:
        """Readers configured but not set up (they did not answer when Home Assistant
        started): offline for the panel, although they are not in ``readers``."""
        out = []
        for entry in self.hass.config_entries.async_entries(DOMAIN):
            # an ignored discovery is an entry too, but not a reader
            if entry.disabled_by or entry.source == SOURCE_IGNORE or entry.entry_id in self.readers:
                continue
            devices = dr.async_entries_for_config_entry(dr.async_get(self.hass), entry.entry_id)
            name = (devices[0].name_by_user or devices[0].name) if devices else None
            out.append({"entry_id": entry.entry_id, "name": (name or entry.title or str(entry.unique_id)).strip(),
                        "roles": entry.data.get(CONF_PROTOCOL) == PROTOCOL_PUSH})
        return out

    def _reader_view(self, coord: "ZKCoordinator") -> dict[str, Any]:
        """What differs, on one reader, between the reference and what was written there."""
        st = coord.store.data.get("sync_state") or {}
        algo = algorithm(coord)
        desired = self.ref.desired(algo, coord.manager.door_mask, has_roles(coord))
        want = engine.signatures(desired)
        applied = st.get("applied") or {}
        have_u = applied.get("users", {})
        have_t = applied.get("templates", {})
        have_a = applied.get("auths", {})
        return {"state": st.get("state") or engine.NEW, "algorithm": algo, "want": want, "placement": desired["placement"],
                "have_u": have_u, "have_t": have_t, "have_a": have_a}

    @staticmethod
    def _status(view: dict[str, Any], same: bool) -> str:
        if view["state"] != engine.ALIGNED:
            return view["state"]           # isolated / new: nothing is written there
        return "ok" if same else "pending"

    def view(self) -> dict[str, Any]:
        """The reference for the panel, with the state of every item on every reader:
        ok, pending (to be written), isolated / new (reader not aligned), missing_format
        (fingerprint not enrolled in the reader's algorithm), none (reader without
        fingerprints)."""
        ref = self.ref
        if ref is None:
            return {"ready": False, "readers": [self.reader_state(c) for c in self.readers.values()],
                    "not_loaded": self.not_loaded()}
        numbering = ref.numbering
        views = {eid: self._reader_view(c) for eid, c in self.readers.items()}

        def user_part(uid: int, index: Optional[int]) -> dict[str, str]:
            out = {}
            for eid, v in views.items():
                w, h = v["want"]["users"].get(str(uid)), v["have_u"].get(str(uid))
                same = w == h if index is None else (w is not None and h is not None and w[index] == h[index])
                rights = v["want"]["auths"].get(str(uid)) == v["have_a"].get(str(uid))
                out[eid] = self._status(v, same and (index is not None or rights))
            return out

        persons = []
        for key, p in sorted(ref.persons.items(), key=lambda kv: int(kv[0])):
            num = int(key)
            cats = []
            digits = sorted({0} | {f["digit"] for f in p["fingers"]} | {int(d) for d in p["cards"]}
                            | {int(d) for d in p["codes"]})
            for digit in digits:
                cat = ref.category(digit)
                if cat is None:
                    continue
                uid = numbering.user_id(num, digit)
                cards = []
                for slot, card in enumerate(p["cards"].get(str(digit), [])):
                    if card:
                        cuid = numbering.card_user_id(num, digit, slot)
                        cards.append({"slot": slot, "card": card, "user_id": cuid, "status": user_part(cuid, 1)})
                cats.append({"digit": digit, "name": cat["name"], "user_id": uid,
                             "rights": ref.has_rights(num, digit), "off": digit in p.get("categories_off", []),
                             "cards": cards, "has_code": bool(p["codes"].get(str(digit))),
                             "code_status": user_part(uid, 2) if p["codes"].get(str(digit)) else {},
                             "status": user_part(uid, None)})
            fingers = []
            for f in p["fingers"]:
                status = {}
                at = {eid: list(v["placement"][f["id"]]) for eid, v in views.items() if f["id"] in v["placement"]}
                for eid, v in views.items():
                    if v["algorithm"] is None:
                        status[eid] = "none"
                    elif str(v["algorithm"]) not in f["templates"]:
                        status[eid] = "missing_format"
                    else:
                        pin, fid = v["placement"][f["id"]]
                        k = engine.tkey(pin, fid)
                        status[eid] = self._status(v, v["want"]["templates"].get(k) == v["have_t"].get(k))
                fingers.append({"id": f["id"], "digit": f["digit"], "finger": f.get("finger"), "fid": f.get("fid"),
                                "rev": f.get("rev", 0), "formats": sorted(int(a) for a in f["templates"]),
                                "sources": self._sources_view(f), "status": status, "at": at})
            persons.append({"num": num, "name": p["name"], "ha_person": p.get("ha_person"),
                            "enabled": p.get("enabled", True), "admin": bool(p.get("admin")),
                            "categories_off": p.get("categories_off", []),
                            "categories": cats, "fingers": fingers})
        quarantine = [{k: v for k, v in q.items() if k not in ("template", "code")} | {"has_code": bool(q.get("code"))}
                      for q in ref.data["quarantine"]]
        return {"ready": True, "persons": persons, "quarantine": quarantine, "alerts": self.alerts(),
                "readers": [self.reader_state(c) for c in self.readers.values()],
                "not_loaded": self.not_loaded(),
                "settings": ref.settings, "max_person": numbering.max_person, "max_cards": numbering.max_cards}

    def alerts(self) -> dict[str, Any]:
        """What the panel shows at the top: fingers not on every algorithm, readers isolated."""
        algos = {algorithm(c) for c in self.readers.values()} - {None}
        return {"fingers_missing": self.ref.fingers_missing(algos) if self.ref else [],
                "isolated": [self.reader_state(c) for c in self.readers.values()
                             if (c.store.data.get("sync_state") or {}).get("state") != engine.ALIGNED],
                "to_assign": len(self.ref.data["quarantine"]) if self.ref else 0}


def engine_busy(why: str) -> Exception:
    from homeassistant.exceptions import HomeAssistantError
    return HomeAssistantError(f"the reader is busy ({why}): try again in a moment")
