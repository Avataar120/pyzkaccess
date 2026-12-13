"""Mirror people between the synced readers.

When the "sync" setting is on, every change to a person on one reader is replayed on the
other synced readers: user record, cards, keypad code, opening rights and the
enable/disable state always; fingerprint templates only towards readers that use the same
algorithm (ZKFinger 10 vs 13). Deletions propagate. A reader that was offline during a
change is reconciled (merge) when it comes back.

The whole model is person-centric: a change rebuilds that person's device rows on the peer
(scoped replace), so adds, edits and sub-deletions (a removed finger or card) all travel
through one path.

Fingerprints are numbered by physical finger on every peer (ZKTeco numbering: 0 = left
little finger ... 4 = left thumb, 5 = right thumb ... 9 = right little finger), so the same
finger has the same number everywhere. A merge (reconcile) never writes a template the peer
already holds for that UserID, under any number: two readers that number the same finger
differently must not end up with it twice. Only ``templatev10`` is read (the MA500's legacy
``template`` table is a firmware cache that cannot always be decoded). A table the source
cannot read back in full (the F34 Lite's ``userauthorize``) is left alone on the peer. Everything that touches a device runs in the executor (coordinator
``async_run``); nothing blocks the event loop.
"""
from __future__ import annotations

import base64
import copy
import logging
from typing import TYPE_CHECKING, Any, Optional

from homeassistant.components import persistent_notification
from homeassistant.core import HomeAssistant
from pyzkaccess_native import backup as zk_backup

from .const import DOMAIN
from .copy_people import algorithm, renumber_to_physical

if TYPE_CHECKING:
    from .coordinator import ZKCoordinator

_LOGGER = logging.getLogger(__name__)

#: device tables mirrored for a person (templates handled apart, by algorithm)
PERSON_TABLES = ("user", "userauthorize")
TEMPLATE_TABLES = ("templatev10",)


def _loaded_coordinators(hass: HomeAssistant) -> list["ZKCoordinator"]:
    return [e.runtime_data for e in hass.config_entries.async_entries(DOMAIN)
            if getattr(e, "runtime_data", None) is not None]


def sync_peers(hass: HomeAssistant, coord: "ZKCoordinator") -> list["ZKCoordinator"]:
    """Other loaded readers that sync and share the same numbering scheme as ``coord``."""
    mine = coord.store.data.get("numbering")
    peers = []
    for other in _loaded_coordinators(hass):
        if other is coord or not other.store.data.get("sync"):
            continue
        if other.store.data.get("numbering") != mine:
            persistent_notification.async_create(
                hass, f"« {other.config_entry.title} » et « {coord.config_entry.title} » n'ont pas "
                      "le même schéma de numérotation : synchronisation impossible entre eux.",
                title="Synchronisation des lecteurs", notification_id=f"{DOMAIN}_sync_numbering")
            continue
        peers.append(other)
    return peers


def _person_pins(coord: "ZKCoordinator", users: list[dict[str, Any]], person: int) -> set[int]:
    split = coord.manager.numbering.split
    return {u["Pin"] for u in users if (split(u["Pin"]) or (None,))[0] == person}


def _physical_fingers(coord: "ZKCoordinator", rows: list[dict[str, Any]]) -> dict[str, int]:
    fingers = {}
    for row in rows:
        physical = coord.manager._physical(row["Pin"], row["FingerID"])
        if physical is not None:
            fingers[f"{row['Pin']}:{row['FingerID']}"] = physical
    return fingers


def person_snapshot(coord: "ZKCoordinator", person: int, templates: bool = True) -> dict[str, Any]:
    """A :mod:`pyzkaccess_native.backup`-format snapshot of one person (executor side).

    ``templates=False`` skips the fingerprint tables (no peer shares the algorithm)."""
    wanted = [t for t in PERSON_TABLES + (TEMPLATE_TABLES if templates else ())
              if t in coord.client.tables()]
    snap = zk_backup.backup(coord.client, tables=wanted)
    pins = _person_pins(coord, snap["tables"].get("user", []), person)
    snap["tables"] = {name: [r for r in rows if r.get("Pin") in pins]
                      for name, rows in snap["tables"].items()}
    snap.setdefault("incomplete", [])
    data = coord.store.data
    snap["integration"] = {
        "persons": {str(person): data["persons"].get(str(person))} if str(person) in data["persons"] else {},
        # list of rights [user_id, tz, mask] stripped when disabled (restored on re-enable), or None
        "disabled": data["disabled"].get(str(person)),
        "categories_off": data.get("categories_off", {}).get(str(person), []),
        # physical finger of each template as this reader knows it (on a PUSH terminal the
        # template number itself, see AccessManager._physical)
        "fingers": _physical_fingers(coord, snap["tables"].get("templatev10", [])),
        "pins": sorted(pins),
    }
    return snap


def _apply_person(peer: "ZKCoordinator", person: int, snap: dict[str, Any],
                  same_algorithm: bool, replace: bool) -> None:
    """Write a person snapshot onto ``peer`` (executor side).

    ``replace`` (a live mirror) also removes what disappeared on the source; without it
    (a reconcile) only adds and updates are applied. Templates are written only when
    ``same_algorithm``; otherwise the peer keeps its own fingerprints.
    """
    client = peer.client
    source_pins = set(snap["integration"]["pins"])
    # a table the source could not read back in full holds no truth: leave it alone here
    unknown = set(snap.get("incomplete") or ())
    tables = [t for t in PERSON_TABLES if t in snap["tables"] and t not in unknown]
    templates = same_algorithm and "templatev10" in snap["tables"] and "templatev10" not in unknown
    if templates:
        tables.append("templatev10")
        renumber_to_physical(snap)            # same finger, same number, on every reader

    with client.lock:
        if replace:
            peer_users = client.read_table("user", fields=["Pin"])
            for uid in _person_pins(peer, peer_users, person) - source_pins:
                client.delete_user(uid)                       # gone on the source
            for uid in source_pins:
                if "userauthorize" in tables:
                    client.delete_records("userauthorize", {"Pin": uid})   # so revokes propagate
                if templates:
                    client.delete_records("templatev10", {"Pin": uid})  # exactly the source's
        elif templates:
            _drop_templates_held(client, snap, source_pins)
        zk_backup.restore(client, snap, tables=tables, wipe=False)

    # Integration (Home Assistant side) state for this person.
    data = peer.store.data
    state = snap["integration"]
    if state["persons"]:
        data["persons"][str(person)] = state["persons"][str(person)]
    if state["disabled"] is not None:
        data["disabled"][str(person)] = state["disabled"]
    elif replace:
        data["disabled"].pop(str(person), None)
    if replace or state["categories_off"]:
        off = data.setdefault("categories_off", {})
        if state["categories_off"]:
            off[str(person)] = state["categories_off"]
        else:
            off.pop(str(person), None)
    if templates:
        if replace:
            for key in [k for k in data["fingers"] if int(k.split(":")[0]) in source_pins]:
                del data["fingers"][key]
        data["fingers"].update(state["fingers"])
    peer.store.save()


def _template_bytes(value: Any) -> bytes:
    if isinstance(value, str):
        return base64.b64decode(value)
    return bytes(value or b"")


def _drop_templates_held(client: Any, snap: dict[str, Any], pins: set[int]) -> None:
    """Merge: leave out the source templates the peer already holds for the same UserID,
    under any number (and their physical-finger records, the peer keeps its own)."""
    held: set[tuple[int, bytes]] = set()
    for pin in pins:
        for row in client.read_table("templatev10", fields=["Pin", "Template"], where={"Pin": pin}):
            held.add((row["Pin"], _template_bytes(row.get("Template"))))
    keep, dropped = [], []
    for row in snap["tables"]["templatev10"]:
        (dropped if (row["Pin"], _template_bytes(row.get("Template"))) in held else keep).append(row)
    snap["tables"]["templatev10"] = keep
    fingers = snap["integration"]["fingers"]
    for row in dropped:
        fingers.pop(f"{row['Pin']}:{row['FingerID']}", None)


async def _push_to_peer(hass: HomeAssistant, source: "ZKCoordinator", peer: "ZKCoordinator",
                        person: int, snap: dict[str, Any], replace: bool) -> None:
    same = algorithm(peer) == algorithm(source)
    peer.syncing = True
    try:
        await peer.async_run(_apply_person, peer, person, copy.deepcopy(snap), same, replace,
                             background=True)
    except Exception as ex:  # noqa: BLE001 - reported, never breaks the primary operation
        _LOGGER.exception("Sync of person %s to %s failed", person, peer.config_entry.title)
        persistent_notification.async_create(
            hass, f"Synchronisation de la personne {person} vers « {peer.config_entry.title} » "
                  f"échouée : {ex}. Elle sera retentée à la prochaine modification ou reconnexion.",
            title="Synchronisation des lecteurs", notification_id=f"{DOMAIN}_sync_{peer.config_entry.entry_id}")
    finally:
        peer.syncing = False


async def sync_person(hass: HomeAssistant, coord: "ZKCoordinator", person: int) -> None:
    """Mirror one person's full state from ``coord`` to every synced peer (scoped replace).

    Serialised per source (``_sync_lock``): the snapshot is read inside the lock so two
    changes made in quick succession apply in order and the latest one wins."""
    async with coord._sync_lock:
        peers = sync_peers(hass, coord)
        if not peers:
            return
        templates = any(algorithm(p) == algorithm(coord) for p in peers)
        try:
            snap = await coord.async_run(person_snapshot, coord, person, templates,
                                         refresh=False, background=True)
        except Exception:  # noqa: BLE001
            _LOGGER.exception("Reading person %s for sync failed", person)
            return
        for peer in peers:
            await _push_to_peer(hass, coord, peer, person, snap, replace=True)


async def sync_delete_person(hass: HomeAssistant, coord: "ZKCoordinator", person: int) -> None:
    """Propagate a person's deletion to every synced peer."""
    async with coord._sync_lock:
        await _delete_person(hass, coord, person)


async def _delete_person(hass: HomeAssistant, coord: "ZKCoordinator", person: int) -> None:
    for peer in sync_peers(hass, coord):
        peer.syncing = True
        try:
            await peer.async_run(peer.manager.person_delete, person, background=True)
        except Exception as ex:  # noqa: BLE001
            _LOGGER.exception("Deleting person %s on %s failed", person, peer.config_entry.title)
            persistent_notification.async_create(
                hass, f"Suppression de la personne {person} sur « {peer.config_entry.title} » "
                      f"échouée : {ex}.", title="Synchronisation des lecteurs",
                notification_id=f"{DOMAIN}_sync_{peer.config_entry.entry_id}")
        finally:
            peer.syncing = False


def _person_numbers(coord: "ZKCoordinator") -> list[int]:
    return [p["num"] for p in (coord.snapshot or {}).get("persons", [])]


async def reconcile(hass: HomeAssistant, source: "ZKCoordinator",
                    targets: Optional[list["ZKCoordinator"]] = None) -> None:
    """Merge every person of ``source`` into ``targets`` (default: its synced peers).

    Non-destructive: used when sync is switched on and when a reader reconnects, to catch
    up the changes it may have missed.
    """
    async with source._sync_lock:
        peers = targets if targets is not None else sync_peers(hass, source)
        if not peers:
            return
        templates = any(algorithm(p) == algorithm(source) for p in peers)
        for person in _person_numbers(source):
            try:
                snap = await source.async_run(person_snapshot, source, person, templates,
                                              refresh=False, background=True)
            except Exception:  # noqa: BLE001
                _LOGGER.exception("Reading person %s for reconcile failed", person)
                continue
            for peer in peers:
                await _push_to_peer(hass, source, peer, person, snap, replace=False)


async def reconcile_on_reconnect(hass: HomeAssistant, coord: "ZKCoordinator") -> None:
    """A reader is back online: pull the people changes it missed from a synced peer."""
    peers = sync_peers(hass, coord)
    source = next((p for p in peers if p.last_update_success), None)
    if source is not None:
        await reconcile(hass, source, targets=[coord])
