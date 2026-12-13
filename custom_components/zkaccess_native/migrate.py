"""First start of 0.7: the reference is built from one reader and the integration's old data.

Up to 0.6 each reader was its own source of truth, with Home Assistant keeping beside it
what the device cannot hold (categories, which physical finger a template is, the rights
of a disabled person...). The reference is built once from the content of one reader
(the one the user chose, or the reader with the most fingerprints) and that reader's
stored data. Every reader is then compared with it like a new reader.

Pure function, no device input/output and no Home Assistant import.
"""
from __future__ import annotations

from typing import Any, Iterable, Optional

from .const import IDENTIFY_PINS
from .reference import NAME_MAX, Reference

#: settings moved from a reader's store to the installation
MOVED_SETTINGS = ("numbering", "second_window", "categories", "notify_keypad", "panel_title", "backup")


def _name(name: str) -> str:
    data = name.strip().encode()[:NAME_MAX]
    return data.decode(errors="ignore")


def build_reference(users: Iterable[dict[str, Any]], templates: Iterable[tuple[int, int, bytes]],
                    meta: dict[str, Any], algorithm: Optional[int]) -> tuple[Reference, list[dict[str, Any]]]:
    """``users``: rows of the ``user`` table (Pin, Name, CardNo, Password); ``templates``:
    (UserID, FingerID, data) of the reader's ``algorithm``; ``meta``: the reader's stored
    data of 0.6. Returns the reference and the credentials that belong to nobody (UserIDs
    outside the numbering), to put "to assign"."""
    ref = Reference({"settings": {k: meta[k] for k in MOVED_SETTINGS if meta.get(k) is not None},
                     "tags": dict(meta.get("tags") or {}), "phones": dict(meta.get("phones") or {})})
    numbering = ref.numbering
    leftovers: list[dict[str, Any]] = []
    rows = sorted((u for u in users if isinstance(u.get("Pin"), int) and u["Pin"] not in IDENTIFY_PINS),
                  key=lambda u: (numbering.card_slot(u["Pin"]), u["Pin"]))
    owner: dict[int, tuple[int, int]] = {}
    for row in rows:
        pin = row["Pin"]
        split = numbering.split(pin)
        if split is None or ref.category(split[1]) is None:
            name = row.get("Name") or ""
            if row.get("CardNo"):
                leftovers.append({"kind": "card", "user_id": pin, "card": int(row["CardNo"]), "name": name})
            if row.get("Password"):
                leftovers.append({"kind": "code", "user_id": pin, "code": str(row["Password"]), "name": name})
            owner[pin] = (0, -1)
            continue
        num, digit = split
        owner[pin] = (num, digit)
        if str(num) not in ref.persons:
            meta_p = (meta.get("persons") or {}).get(str(num)) or {}
            ref.person_save(num, _name(row.get("Name") or f"Person {num}"), meta_p.get("ha_person"))
            p = ref.person(num)
            p["enabled"] = str(num) not in (meta.get("disabled") or {})
            p["categories_off"] = sorted(int(d) for d in (meta.get("categories_off") or {}).get(str(num), []))
        elif digit == 0 and not numbering.card_slot(pin) and row.get("Name"):
            ref.persons[str(num)]["name"] = _name(row["Name"])     # the person's own UserID names it
        slot = numbering.card_slot(pin)
        if row.get("CardNo"):
            try:
                ref.card_set(num, digit, int(row["CardNo"]), slot)
            except Exception:                                      # same card twice on the reader
                leftovers.append({"kind": "card", "user_id": pin, "card": int(row["CardNo"]), "name": row.get("Name")})
        if row.get("Password") and not slot:
            ref.code_set(num, digit, str(row["Password"]))
    fingers = meta.get("fingers") or {}
    for pin, fid, data in sorted(templates, key=lambda t: (t[0], t[1])):
        num, digit = owner.get(pin, (0, -1))
        if not num:
            leftovers.append({"kind": "finger", "user_id": pin, "finger_id": fid, "template": bytes(data),
                              "algorithm": algorithm})
            continue
        if algorithm is None:
            continue
        physical = fingers.get(f"{pin}:{fid}")
        if physical is not None and ref.finger_at(num, physical) is not None:
            physical = None                                        # recorded twice: keep both, finger unknown
        ref.finger_add(num, digit, physical, algorithm, bytes(data), fid=fid)
    ref.revision = 0
    return ref, leftovers
