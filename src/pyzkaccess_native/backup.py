"""Full backup and restore of a device's configuration tables, as JSON.

Fingerprint templates are restored byte for byte. Internal slots (field `UID`)
cannot be chosen by the client, so templates are re-bound to the slot the device
gives each user on restore.
"""
from __future__ import annotations

import base64
import json
from datetime import datetime
from pathlib import Path
from typing import Any, Dict, Iterable, List, Optional, Union

from .client import ZKAccess
from .codec import Row
from .errors import SafetyError

FORMAT = "pyzkaccess-native/1"

#: Configuration tables, in restore order (time zones before users, users
#: before templates and authorizations). Log tables are not restored.
CONFIG_TABLES = ("timezone", "holiday", "user", "templatev10", "template", "userauthorize",
                 "firstcard", "multimcard", "inoutfun")
LOG_TABLES = ("transaction", "oplog")
# Legacy tables left out when their replacement exists. The MA500 (firmware 6.64) fills the
# old ``template`` table by itself with pre-v10 templates keyed by internal slot, not by
# UserID: it is a firmware cache, not data to back up or write back.
LEGACY_TABLES = {"template": "templatev10"}


def _skip_legacy(names: List[str], present: Iterable[str]) -> List[str]:
    present = set(present)
    return [n for n in names if LEGACY_TABLES.get(n) not in present]


def _to_json(row: Row) -> Dict[str, Any]:
    return {k: (base64.b64encode(v).decode() if isinstance(v, bytes) else v) for k, v in row.items()}


def backup(dev: ZKAccess, tables: Optional[Iterable[str]] = None,
           include_logs: bool = False) -> Dict[str, Any]:
    """Read the device and return a JSON-serializable snapshot."""
    available = dev.tables()
    names = list(tables) if tables else _skip_legacy(
        [t for t in CONFIG_TABLES + (LOG_TABLES if include_logs else ()) if t in available], available)
    info = dev.info()
    data = {n: [_to_json(r) for r in dev.read_table(n)] for n in names}
    # a table the device refused while being read (PUSH terminals) is left out
    names = [n for n in names if n in dev.tables()]
    # a table read back incomplete (PUSH terminals): its rows are not the device's content
    incomplete = sorted(n for n in names if n in getattr(dev, "incomplete_tables", ()))
    snapshot = {
        "format": FORMAT,
        "created": datetime.now().isoformat(timespec="seconds"),
        "device": {"serial_number": info.serial_number, "firmware": info.firmware,
                   "machine_type": info.machine_type},
        "schema": {n: [[f.name, f.type, f.index] for f in available[n].fields] for n in names},
        "tables": {n: data[n] for n in names},
    }
    if incomplete:
        snapshot["incomplete"] = incomplete
    return snapshot


def save(snapshot: Dict[str, Any], path: Union[str, Path]) -> None:
    # ensure_ascii keeps undecodable bytes of string fields (surrogate escapes) intact.
    Path(path).write_text(json.dumps(snapshot, indent=1), encoding="utf-8")


def load(path: Union[str, Path]) -> Dict[str, Any]:
    data = json.loads(Path(path).read_text(encoding="utf-8"))
    if data.get("format") != FORMAT:
        raise ValueError(f"not a {FORMAT} backup")
    return data


def _from_json(dev: ZKAccess, table: str, rows: List[Dict[str, Any]]) -> List[Row]:
    binary = {f.name for f in dev.table(table).fields if f.type == "B"}
    known = set(dev.table(table).field_names)
    return [{k: (base64.b64decode(v) if k in binary else v) for k, v in r.items() if k in known}
            for r in rows]


def restore(dev: ZKAccess, snapshot: Dict[str, Any], tables: Optional[Iterable[str]] = None,
            wipe: bool = False) -> Dict[str, int]:
    """Write a snapshot back to the device. Returns the number of records per table.

    With ``wipe=True`` each restored table is erased first, so the device ends
    up with exactly the snapshot content. Without it, records are merged
    (existing UserIDs are overwritten, others are kept). Tables the snapshot marks
    ``incomplete`` (read back partially) are left untouched on the device.
    """
    data = snapshot["tables"]
    names = [t for t in CONFIG_TABLES if t in data and (tables is None or t in tables)]
    names += [t for t in data if t not in names and t not in LOG_TABLES and (tables is None or t in tables)]
    if tables is None:
        names = _skip_legacy(names, data)
    # tables read back incomplete are neither wiped nor written: the snapshot does not hold
    # their content (an empty list there means "unknown", not "no records")
    names = [n for n in names if n not in snapshot.get("incomplete", ())]
    unknown = [t for t in names if t not in dev.tables()]
    if unknown:
        raise SafetyError(f"the device has no table {unknown}")
    done: Dict[str, int] = {}
    with dev._lock:
        if wipe:
            for name in reversed(names):
                dev.delete_records(name, None, allow_wipe=True)
        slots: Dict[int, int] = {}  # UserID -> internal slot given by the device
        for name in names:
            rows = _from_json(dev, name, data[name])
            if name == "user":
                for row in rows:
                    row.pop("UID", None)
                    dev.write_records(name, [row])
                stored = dev.read_table("user", fields=["UID", "Pin"])
                slots = {u["Pin"]: u["UID"] for u in stored}
                if len(set(slots.values())) != len(slots):
                    raise SafetyError("the device assigned duplicate internal slots; templates not restored")
            elif name in ("templatev10", "template"):
                for row in rows:
                    if "UID" in row and row.get("Pin") in slots:
                        row["UID"] = slots[row["Pin"]]
                    dev.write_records(name, [row])
            else:
                for row in rows:
                    dev.write_records(name, [row])
            done[name] = len(rows)
    return done
