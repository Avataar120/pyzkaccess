"""Copy the people of a reader to a new one (chosen at the end of a PUSH terminal set-up).

The copy is a merge restore of a backup of the source reader: users, rights and time
zones, plus the integration's people model (names, categories, numbering). Fingerprint
templates only travel between readers using the same algorithm (ZKFinger 10 on PullSDK
devices; 10 or 13 on PUSH terminals): otherwise people enrol again on the new reader.
"""
from __future__ import annotations

import json
import logging
from typing import Any

from homeassistant.components import persistent_notification
from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant
from pyzkaccess_native import backup as zk_backup

from .const import CONF_COPY_FROM, DOMAIN

_LOGGER = logging.getLogger(__name__)

#: integration state copied with the people (phones and NFC tags stay with their reader)
COPIED_STATE = ("numbering", "second_window", "categories", "persons", "disabled", "fingers")
TEMPLATE_TABLES = ("templatev10", "template")


def algorithm(coord: Any) -> int:
    """Fingerprint algorithm of a reader (PullSDK devices store ZKFinger 10 templates)."""
    if getattr(coord, "push", False):
        try:
            return int(coord.client.channel.registry.get("~ZKFPVersion") or 10)
        except ValueError:
            return 10
    return 10


def renumber_to_physical(snap: dict[str, Any]) -> None:
    """Number the copied templates by physical finger, as PUSH terminals do (their keypad
    shows 0 = left little finger ... 4 = left thumb, 5 = right thumb ... 9 = right little
    finger). PullSDK devices number templates by slot: the physical finger is the
    integration's record ("fingers": "<UserID>:<FingerID>" -> finger). Templates without a
    record keep their number when it is free, else take the first free one."""
    fingers: dict[str, int] = (snap.get("integration") or {}).get("fingers") or {}
    by_pin: dict[int, list[dict[str, Any]]] = {}
    for row in snap["tables"]["templatev10"]:
        by_pin.setdefault(row["Pin"], []).append(row)
    new_fingers: dict[str, int] = {}
    for pin, rows in by_pin.items():
        physical = {id(r): fingers.get(f"{pin}:{r['FingerID']}") for r in rows}
        taken: set[int] = set()
        for row in rows:                                   # known fingers first
            p = physical[id(row)]
            if p is not None and p not in taken:
                row["FingerID"] = p
                taken.add(p)
                new_fingers[f"{pin}:{p}"] = p
            else:
                physical[id(row)] = None
        reserved = taken | {p for p in physical.values() if p is not None}
        for row in rows:
            if physical[id(row)] is not None:
                continue
            fid = row["FingerID"] if row["FingerID"] not in reserved else next(
                (n for n in range(10) if n not in reserved), row["FingerID"])
            row["FingerID"] = fid
            reserved.add(fid)
    if "integration" in snap:
        snap["integration"]["fingers"] = new_fingers


async def async_copy_people(hass: HomeAssistant, entry: ConfigEntry) -> None:
    """Run once after the new entry is loaded, then forget the request."""
    source_id = entry.data.get(CONF_COPY_FROM)
    target = entry.runtime_data
    data = {k: v for k, v in entry.data.items() if k != CONF_COPY_FROM}
    target.entry_data = data            # forgetting the request does not reload the entry
    hass.config_entries.async_update_entry(entry, data=data)
    source_entry = hass.config_entries.async_get_entry(source_id) if source_id else None
    source = getattr(source_entry, "runtime_data", None) if source_entry else None
    title = f"{DOMAIN}_copy_{entry.entry_id}"
    if source is None:
        persistent_notification.async_create(
            hass, "The reader to copy people from is not loaded: nothing was copied. "
                  "Use a backup of that reader (Access control panel, Maintenance) instead.",
            title=f"{entry.title}: people not copied", notification_id=title)
        return
    same_algorithm = algorithm(source) == algorithm(target)

    def read() -> dict[str, Any]:
        snap = zk_backup.backup(source.client)
        snap["integration"] = {k: v for k, v in source.manager._integration_state().items() if k in COPIED_STATE}
        snap["reason"] = f"copy from {source_entry.title}"
        return snap

    try:
        snap = await source.async_run(read, refresh=False)
        tables_wanted = set(await target.async_run(target.client.tables, refresh=False))
        if getattr(target, "push", False):
            # PUSH terminals keep their own time zones (the F34 Lite refuses the table)
            tables_wanted.discard("timezone")
        snap["tables"] = {name: rows for name, rows in snap["tables"].items()
                          if name in tables_wanted and (same_algorithm or name not in TEMPLATE_TABLES)}
        if not same_algorithm:
            snap["integration"].pop("fingers", None)
        elif getattr(target, "push", False) and "templatev10" in snap["tables"]:
            renumber_to_physical(snap)

            def clear_templates() -> None:
                # templates copied before under other numbers would stay as duplicates
                pins = sorted({r["Pin"] for r in snap["tables"]["templatev10"]})
                for pin in pins:
                    target.client.delete_records("templatev10", {"Pin": pin})
                stale = [k for k in target.store.data["fingers"] if int(k.split(":")[0]) in pins]
                for key in stale:
                    del target.store.data["fingers"][key]
            await target.async_run(clear_templates, refresh=False)
        result = await target.async_run(target.manager.backup_restore, json.dumps(snap), "merge")
    except Exception as ex:  # noqa: BLE001 - reported to the user, the entry keeps working
        _LOGGER.exception("Copy of the people of %s to %s failed", source_entry.title, entry.title)
        persistent_notification.async_create(
            hass, f"Copy of the people of {source_entry.title} failed: {ex}",
            title=f"{entry.title}: people not copied", notification_id=title)
        return
    users = result.get("user", 0)
    templates = sum(result.get(t, 0) for t in TEMPLATE_TABLES)
    if same_algorithm:
        detail = f"{templates} fingerprint(s) copied."
    else:
        detail = (f"Fingerprints not copied: {source_entry.title} uses ZKFinger {algorithm(source)}, "
                  f"{entry.title} uses ZKFinger {algorithm(target)}. Enrol the fingers again on "
                  f"{entry.title} (cards and codes were copied).")
    persistent_notification.async_create(
        hass, f"{users} user record(s) copied from {source_entry.title}. {detail}",
        title=f"{entry.title}: people copied", notification_id=title)
