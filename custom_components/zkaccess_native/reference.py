"""The installation's reference: what every reader must hold (Home Assistant is the source of truth).

One reference per installation, whatever the number of readers. It holds the people and
everything that gives them access: names, cards, keypad codes, enable state, categories
switched off, and the fingerprint templates, one per physical finger and per template
algorithm (ZKFinger 10 or 13). Readers are written from it (see ``engine.py``); nothing
enrolled or typed on a reader enters it without a request from Home Assistant (unrequested
credentials go to the quarantine list, "to assign").

Pure data and rules, no device input/output and no Home Assistant import: the module is
used from the event loop and from the executor, and tested on its own.

Numbering (unchanged): a person owns one UserID per category (``Numbering``); a category's
second card lives on an extra UserID.
"""
from __future__ import annotations

import base64
import copy
import hashlib
import itertools
import time
from typing import Any, Iterable, Optional

from pyzkaccess_native import SafetyError

from .const import (DEFAULT_CATEGORIES, DEFAULT_SECOND_WINDOW, EXTRA_CARD_BASE, NUMBERING_CATEGORY)

REFERENCE_VERSION = 1
#: Longest name the devices are known to keep (bytes, UTF-8).
NAME_MAX = 24
#: Template algorithms the reference knows (``~ZKFPVersion`` of the readers).
ALGORITHMS = (10, 13)
#: ``Privilege`` of a super administrator on a PUSH terminal (0 = user).
PRIVILEGE_ADMIN = 14
#: ``source`` of a finger enrolled on the USB reader of a PC (else ``kind`` is ``reader``).
SOURCE_USB = "usb"
SOURCE_READER = "reader"
#: Tag (after 2 bytes) of the ZKFinger 10 templates made by the SDK of the USB readers.
USB_V10_TAG = b"SR22"
FINGERS = range(10)  # ZKTeco numbering: 0 = left little ... 4 = left thumb, 5 = right thumb ... 9 = right little

DEFAULT_REFERENCE: dict[str, Any] = {
    "version": REFERENCE_VERSION,
    "settings": {
        "numbering": NUMBERING_CATEGORY,
        "second_window": DEFAULT_SECOND_WINDOW,
        "categories": DEFAULT_CATEGORIES,
        "notify_keypad": True,
        "panel_title": None,
        "backup": {"on_change": True, "nightly": True, "keep": 30},
    },
    # person number (str) -> person (see ``new_person``)
    "persons": {},
    # credentials found on a reader without a request from Home Assistant (see ``quarantine_add``)
    "quarantine": [],
    # NFC tag id -> {"door": n}
    "tags": {},
    # phone (Home Assistant device id) -> {"person": n, "digit": d, "name": str, "enabled": bool}
    "phones": {},
    "next_id": 1,
}


def b64(data: bytes) -> str:
    return base64.b64encode(bytes(data)).decode("ascii")


def unb64(text: str) -> bytes:
    return base64.b64decode(text)


def digest(data: bytes) -> str:
    return hashlib.sha256(bytes(data)).hexdigest()[:16]


def clean_name(name: Optional[str]) -> str:
    name = (name or "").strip()
    if len(name.encode()) > NAME_MAX:
        raise SafetyError(f"name too long (max {NAME_MAX} bytes)")
    return name


def check_code(code: str) -> str:
    code = str(code)
    if not code.isdigit() or not 1 <= len(code) <= 6:
        raise SafetyError("the keypad code must be 1 to 6 digits")
    return code


def is_usb_template(algorithm: int, template: bytes) -> bool:
    return algorithm == 10 and bytes(template[2:6]) == USB_V10_TAG


def reader_source(entry_id: str, name: str) -> dict[str, Any]:
    """``source`` of a finger enrolled on a reader. The name is kept for the day the reader
    is removed from Home Assistant."""
    return {"kind": SOURCE_READER, "device": entry_id, "name": name}


class Reference:
    """The reference data and its rules. ``data`` is the JSON document that is stored."""

    def __init__(self, data: Optional[dict[str, Any]] = None) -> None:
        self.data: dict[str, Any] = copy.deepcopy(DEFAULT_REFERENCE)
        if data:
            self.data.update(copy.deepcopy(data))
        self.data["settings"] = {**copy.deepcopy(DEFAULT_REFERENCE["settings"]), **self.data.get("settings", {})}
        self.data["settings"]["categories"].setdefault("0", copy.deepcopy(DEFAULT_CATEGORIES["0"]))
        #: bumped on every change: readers compare it to know they are behind
        self.revision = 0

    # ------------------------------------------------------------------ basics
    def touch(self) -> None:
        self.revision += 1

    def _new_id(self) -> str:
        n = int(self.data.get("next_id", 1))
        self.data["next_id"] = n + 1
        return str(n)

    @property
    def settings(self) -> dict[str, Any]:
        return self.data["settings"]

    @property
    def categories(self) -> dict[str, dict[str, Any]]:
        return self.settings["categories"]

    def category(self, digit: int) -> Optional[dict[str, Any]]:
        return self.categories.get(str(digit))

    @property
    def numbering(self):  # -> manager.Numbering (imported late: manager imports this module)
        from .manager import Numbering
        return Numbering(self.settings["numbering"])

    @property
    def persons(self) -> dict[str, dict[str, Any]]:
        return self.data["persons"]

    def person(self, num: int) -> dict[str, Any]:
        p = self.persons.get(str(num))
        if p is None:
            raise SafetyError(f"unknown person {num}")
        return p

    # ----------------------------------------------------------------- persons
    @staticmethod
    def new_person(name: str, ha_person: Optional[str] = None) -> dict[str, Any]:
        return {"name": name, "ha_person": ha_person, "enabled": True, "categories_off": [],
                # may open the menu of the readers that have user roles (PUSH terminals)
                "admin": False,
                # category digit (str) -> list of card numbers by slot (None = free slot)
                "cards": {},
                # category digit (str) -> keypad code
                "codes": {},
                # one entry per enrolled finger, see ``finger_add``
                "fingers": []}

    def next_person(self) -> int:
        used = {int(k) for k in self.persons}
        for num in range(1, self.numbering.max_person + 1):
            if num not in used:
                return num
        raise SafetyError("no free person number")

    def person_save(self, num: Optional[int], name: str, ha_person: Optional[str]) -> int:
        name = clean_name(name)
        if num is None:
            num = self.next_person()
        if not 1 <= num <= self.numbering.max_person:
            raise SafetyError(f"person number out of range (1-{self.numbering.max_person})")
        p = self.persons.get(str(num))
        if p is None:
            self.persons[str(num)] = self.new_person(name, ha_person)
        else:
            p["name"] = name
            p["ha_person"] = ha_person
        self.touch()
        return num

    def person_delete(self, num: int) -> None:
        self.person(num)
        del self.persons[str(num)]
        for device_id in [d for d, ph in self.data["phones"].items() if ph["person"] == num]:
            del self.data["phones"][device_id]
        self.touch()

    def person_enable(self, num: int, enabled: bool) -> None:
        self.person(num)["enabled"] = bool(enabled)
        self.touch()

    def person_admin(self, num: int, admin: bool) -> None:
        self.person(num)["admin"] = bool(admin)
        self.touch()

    def category_enable(self, num: int, digit: int, enabled: bool) -> None:
        if self.category(digit) is None:
            raise SafetyError(f"category {digit} is not configured")
        p = self.person(num)
        off = set(p.get("categories_off", []))
        off.discard(digit) if enabled else off.add(digit)
        p["categories_off"] = sorted(off)
        self.touch()

    # ------------------------------------------------------------- credentials
    def card_owner(self, card: int) -> Optional[tuple[int, int, int]]:
        for num, p in self.persons.items():
            for digit, cards in p["cards"].items():
                for slot, c in enumerate(cards):
                    if c == card:
                        return int(num), int(digit), slot
        return None

    def card_set(self, num: int, digit: int, card: Optional[int], slot: Optional[int] = 0) -> int:
        """Set (or clear, with ``None``) card ``slot`` of a category; ``slot=None``: first free.
        Returns the slot used."""
        p = self.person(num)
        if self.category(digit) is None:
            raise SafetyError(f"category {digit} is not configured")
        max_cards = self.numbering.max_cards
        cards = list(p["cards"].get(str(digit), []))
        cards += [None] * (max_cards - len(cards))
        if slot is None:
            if card is None:
                raise SafetyError("a card slot is needed to remove a card")
            slot = next((i for i, c in enumerate(cards) if c is None), None)
            if slot is None:
                raise SafetyError("all cards of this category are used: remove or replace one")
        if not 0 <= slot < max_cards or self.numbering.card_user_id(num, digit, slot) is None:
            raise SafetyError(f"card {slot + 1} is not available for person {num} "
                              "(UserIDs 9990-9999 are reserved)" if slot else
                              f"card {slot + 1} is not available for person {num}")
        if card is not None:
            card = int(card)
            if card <= 0:
                raise SafetyError("invalid card number")
            owner = self.card_owner(card)
            if owner and owner != (num, digit, slot):
                raise SafetyError(f"card already used by person {owner[0]}")
        cards[slot] = card
        while cards and cards[-1] is None:
            cards.pop()
        if cards:
            p["cards"][str(digit)] = cards
        else:
            p["cards"].pop(str(digit), None)
        self.touch()
        return slot

    def code_set(self, num: int, digit: int, code: Optional[str], slot: Optional[int] = 0) -> None:
        """A keypad code belongs to the category's own UserID (card 1)."""
        if slot != 0:
            raise SafetyError("a keypad code can only go with card 1")
        p = self.person(num)
        if self.category(digit) is None:
            raise SafetyError(f"category {digit} is not configured")
        if code:
            p["codes"][str(digit)] = check_code(code)
        else:
            p["codes"].pop(str(digit), None)
        self.touch()

    # ----------------------------------------------------------------- fingers
    def finger(self, num: int, finger_id: str) -> dict[str, Any]:
        f = next((f for f in self.person(num)["fingers"] if f["id"] == finger_id), None)
        if f is None:
            raise SafetyError(f"unknown fingerprint {finger_id} of person {num}")
        return f

    def finger_at(self, num: int, physical: int) -> Optional[dict[str, Any]]:
        return next((f for f in self.person(num)["fingers"] if f.get("finger") == physical), None)

    def finger_to_replace(self, num: int, physical: Optional[int], finger_id: str) -> dict[str, Any]:
        """The fingerprint the user asked to replace, if it is still the one of that finger."""
        f = self.finger_at(num, physical) if physical is not None else None
        if f is None or f["id"] != finger_id:
            raise SafetyError("the fingerprint to replace is no longer on this finger")
        return f

    def finger_add(self, num: int, digit: int, physical: Optional[int], algorithm: int, template: bytes,
                   fid: Optional[int] = None, source: Optional[dict[str, Any]] = None) -> str:
        """Record the template of a finger for one algorithm. The same physical finger keeps
        one entry with a template per algorithm (enrolled on a V10 and a V13 reader).
        ``physical`` None: finger not known (kept from the readers of an older version,
        written in slot ``fid``). ``source``: what the template was enrolled on (see
        ``reader_source``), None when not known. Returns the finger entry id."""
        if self.category(digit) is None:
            raise SafetyError(f"category {digit} is not configured")
        if algorithm not in ALGORITHMS:
            raise SafetyError(f"unknown fingerprint algorithm {algorithm}")
        if physical is not None and physical not in FINGERS:
            raise SafetyError(f"invalid finger {physical}")
        p = self.person(num)
        entry = self.finger_at(num, physical) if physical is not None else None
        if entry is None:
            entry = {"id": self._new_id(), "digit": int(digit), "finger": physical, "fid": fid, "templates": {}}
            p["fingers"].append(entry)
        else:
            entry["digit"] = int(digit)
        entry["templates"][str(algorithm)] = b64(template)
        # tells the panel that a replaced finger is the new one (same entry, same finger)
        entry["rev"] = entry.get("rev", 0) + 1
        sources = entry.setdefault("sources", {})
        sources.pop(str(algorithm), None)       # enrolled again: the previous source is gone
        if source is None and is_usb_template(algorithm, template):
            source = {"kind": SOURCE_USB}       # not told by the caller: the declared source always wins
        if source is not None:
            sources[str(algorithm)] = dict(source)
        self.touch()
        return entry["id"]

    def finger_update(self, num: int, finger_id: str, digit: Optional[int] = None,
                      physical: Optional[int] = None) -> None:
        f = self.finger(num, finger_id)
        if digit is not None:
            if self.category(digit) is None:
                raise SafetyError(f"category {digit} is not configured")
            f["digit"] = int(digit)
        if physical is not None:
            if physical not in FINGERS:
                raise SafetyError(f"invalid finger {physical}")
            other = self.finger_at(num, physical)
            if other is not None and other is not f:
                # The finger is already enrolled: the two entries swap their finger.
                other["finger"], other["fid"] = f.get("finger"), f.get("fid")
            f["finger"] = physical
        self.touch()

    def finger_delete(self, num: int, finger_id: str, algorithm: Optional[int] = None) -> None:
        """Delete a finger everywhere, or only its template of one algorithm."""
        p = self.person(num)
        f = self.finger(num, finger_id)
        if algorithm is not None:
            f["templates"].pop(str(algorithm), None)
            f.get("sources", {}).pop(str(algorithm), None)
        if algorithm is None or not f["templates"]:
            p["fingers"].remove(f)
        self.touch()

    @staticmethod
    def finger_sources(f: dict[str, Any]) -> dict[str, Optional[dict[str, Any]]]:
        """Algorithm -> what the template was enrolled on, None when not known (enrolled
        before it was recorded)."""
        sources = f.get("sources") or {}
        return {algo: sources.get(algo) for algo in f["templates"]}

    def record_usb_sources(self) -> int:
        """Record the source of the fingers enrolled on a USB reader before sources were kept
        (their templates carry a tag). Returns how many were recorded."""
        n = 0
        for p in self.persons.values():
            for f in p["fingers"]:
                if "10" not in (f.get("sources") or {}) and is_usb_template(10, unb64(f["templates"].get("10", ""))):
                    f.setdefault("sources", {})["10"] = {"kind": SOURCE_USB}
                    n += 1
        return n

    def fingers_missing(self, algorithms: Iterable[int]) -> list[dict[str, Any]]:
        """Fingers that have no template for one of ``algorithms`` (the algorithms of the
        aligned readers): they cannot be recognised by every reader."""
        algos = sorted(set(algorithms))
        out = []
        for num, p in self.persons.items():
            for f in p["fingers"]:
                missing = [a for a in algos if str(a) not in f["templates"]]
                if missing:
                    out.append({"person": int(num), "name": p["name"], "finger_id": f["id"],
                                "finger": f.get("finger"), "digit": f["digit"], "missing": missing})
        return out

    # -------------------------------------------------------------- quarantine
    def quarantine_add(self, item: dict[str, Any]) -> Optional[dict[str, Any]]:
        """A credential found on a reader without a request from Home Assistant. ``item``:
        ``kind`` (finger, card, code), ``device`` (entry id), ``device_name``, ``user_id``
        and per kind: ``finger_id`` + ``template`` (bytes) + ``algorithm``; ``card``; ``code``.
        The same credential found again (another reader, next poll) is not added twice."""
        item = dict(item)
        if "template" in item and isinstance(item["template"], (bytes, bytearray)):
            item["template"] = b64(item["template"])
        key = (item["kind"], item.get("template") or item.get("card") or item.get("code"), item.get("user_id"))
        for q in self.data["quarantine"]:
            if (q["kind"], q.get("template") or q.get("card") or q.get("code"), q.get("user_id")) == key:
                return None
        item.setdefault("id", self._new_id())
        item.setdefault("when", time.time())
        self.data["quarantine"].append(item)
        self.touch()
        return item

    def quarantine_get(self, item_id: str) -> dict[str, Any]:
        q = next((q for q in self.data["quarantine"] if q["id"] == item_id), None)
        if q is None:
            raise SafetyError("unknown item to assign")
        return q

    def quarantine_delete(self, item_id: str) -> None:
        self.data["quarantine"].remove(self.quarantine_get(item_id))
        self.touch()

    def quarantine_assign(self, item_id: str, num: int, digit: int, physical: Optional[int] = None,
                          slot: Optional[int] = None) -> None:
        q = self.quarantine_get(item_id)
        if q["kind"] == "finger":
            if physical is None:
                raise SafetyError("choose the finger")
            algorithm, template = int(q["algorithm"]), unb64(q["template"])
            # found on a reader: enrolled there, unless another software (ZKAccess) wrote it from a USB reader
            known = q.get("device") and not is_usb_template(algorithm, template)
            self.finger_add(num, digit, physical, algorithm, template,
                            source=reader_source(q["device"], q["device_name"]) if known else None)
        elif q["kind"] == "card":
            self.card_set(num, digit, int(q["card"]), slot)
        elif q["kind"] == "code":
            self.code_set(num, digit, q["code"])
        else:
            raise SafetyError(f"cannot assign a {q['kind']}")
        self.data["quarantine"].remove(q)
        self.touch()

    # -------------------------------------------------------------- categories
    def categories_save(self, categories: dict[str, dict[str, Any]], second_window: Optional[float],
                        numbering: Optional[str] = None) -> None:
        from .const import NUMBERING_PLAIN
        from .manager import clean_categories
        if numbering is not None and numbering != self.settings["numbering"]:
            if self.persons:
                raise SafetyError("the numbering can only be changed while there is nobody")
            if numbering not in (NUMBERING_CATEGORY, NUMBERING_PLAIN):
                raise SafetyError(f"unknown numbering {numbering}")
            self.settings["numbering"] = numbering
        self.settings["categories"] = clean_categories(categories)
        if second_window is not None:
            self.settings["second_window"] = max(1.0, min(10.0, float(second_window)))
        self.touch()

    # ---------------------------------------------------------- what to write
    def user_ids_of(self, num: int) -> list[int]:
        """UserIDs person ``num`` owns on the readers (see :meth:`desired`)."""
        return sorted(u for u, (n, _d) in self._owners().items() if n == num)

    def _owners(self) -> dict[int, tuple[int, int]]:
        """UserID -> (person, category) for every UserID the reference creates."""
        numbering = self.numbering
        owners: dict[int, tuple[int, int]] = {}
        for key, p in self.persons.items():
            num = int(key)
            digits = {0} | {f["digit"] for f in p["fingers"]} | {int(d) for d in p["cards"]} | {int(d) for d in p["codes"]}
            for digit in digits:
                if self.category(digit) is None:
                    continue
                owners[numbering.user_id(num, digit)] = (num, digit)
                for slot, card in enumerate(p["cards"].get(str(digit), [])):
                    if slot and card:
                        uid = numbering.card_user_id(num, digit, slot)
                        if uid is not None:
                            owners[uid] = (num, digit)
        return owners

    def owner(self, user_id: int) -> Optional[tuple[int, int]]:
        return self._owners().get(user_id)

    def has_rights(self, num: int, digit: int) -> bool:
        p = self.persons.get(str(num))
        cat = self.category(digit)
        return bool(p and cat and cat.get("relay") and p.get("enabled", True)
                    and digit not in p.get("categories_off", []))

    def _privilege(self, p: dict[str, Any], digit: int) -> int:
        """Role written with a UserID. All the UserIDs of an administrator get it (any of
        their fingers opens the menu), except those switched off."""
        on = p.get("enabled", True) and digit not in p.get("categories_off", [])
        return PRIVILEGE_ADMIN if p.get("admin") and on else 0

    def desired(self, algorithm: Optional[int], door_mask: int, roles: bool = False) -> dict[str, Any]:
        """Exactly what one reader must hold:

        - ``users``: UserID -> ``{"Name", "CardNo", "Password"}``, and ``"Privilege"`` for a
          reader with user roles (``roles``)
        - ``templates``: ``(UserID, FingerID)`` -> template bytes (only the templates of the
          reader's ``algorithm``; none for a reader without fingerprints, ``None``)
        - ``auths``: UserID -> door mask (time zone 1)

        Every reader receives the same users, cards, codes and rights. Fingers are written in
        their physical number (ZKTeco numbering), so the same finger has the same number on
        every reader."""
        numbering = self.numbering
        users: dict[int, dict[str, Any]] = {}
        templates: dict[tuple[int, int], bytes] = {}
        #: finger entry id -> (UserID, FingerID) it is written at on this reader
        placement: dict[str, tuple[int, int]] = {}
        auths: dict[int, int] = {}
        for uid, (num, digit) in sorted(self._owners().items()):
            p = self.persons[str(num)]
            slot = numbering.card_slot(uid)
            cards = p["cards"].get(str(digit), [])
            card = cards[slot] if slot < len(cards) else None
            users[uid] = {"Name": p["name"], "CardNo": int(card or 0),
                          "Password": "" if slot else p["codes"].get(str(digit), "")}
            if roles:
                users[uid]["Privilege"] = self._privilege(p, digit)
            if self.has_rights(num, digit):
                auths[uid] = door_mask
        if algorithm is not None:
            for key, p in self.persons.items():
                num = int(key)
                by_uid: dict[int, list[dict[str, Any]]] = {}
                for f in p["fingers"]:
                    if str(algorithm) in f["templates"] and self.category(f["digit"]) is not None:
                        by_uid.setdefault(numbering.user_id(num, f["digit"]), []).append(f)
                for uid, fingers in by_uid.items():
                    taken = {f["finger"] for f in fingers if f.get("finger") is not None}
                    for f in sorted(fingers, key=lambda f: (f.get("finger") is None, f.get("fid") or 0)):
                        fid = f.get("finger")
                        if fid is None:
                            # finger not known: its old slot if free, else the first free one
                            fid = f.get("fid")
                            if fid is None or fid in taken:
                                fid = next((i for i in itertools.count() if i not in taken), 0)
                            taken.add(fid)
                        templates[(uid, fid)] = unb64(f["templates"][str(algorithm)])
                        placement[f["id"]] = (uid, fid)
        return {"users": users, "templates": templates, "auths": auths, "placement": placement, "roles": roles}
