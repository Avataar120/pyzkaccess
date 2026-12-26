"""Writing the reference to one reader, and telling what changed on it behind Home Assistant.

For each reader Home Assistant keeps what it last wrote there (``applied``: one signature per
user, template and right). Comparing the reader with it tells apart:

- a pending write (the reference changed): written now;
- a credential added on the reader itself (a finger, a card, a keypad code, a new user):
  read, handed back to be put "to assign" (quarantine), and removed from the reader;
- anything else changed or removed on the reader: the reader is **isolated** (nothing is
  written to it) until the user asks to align it on the reference.

A reader seen for the first time (or after a reset) is aligned at once only if it already
holds exactly the reference; otherwise it is isolated too.

Runs in the executor, under the client's lock, one reader at a time. No Home Assistant
import: tested on the device emulators.
"""
from __future__ import annotations

import contextlib
import logging
from dataclasses import dataclass, field
from typing import Any, Callable, Iterable, Optional

from pyzkaccess_native import Template, User, ZKAccess

from .reference import PRIVILEGE_ADMIN, digest

_LOGGER = logging.getLogger(__name__)

ALIGNED = "aligned"
ISOLATED = "isolated"
NEW = "new"

USER_FIELDS = ["Pin", "Name", "CardNo", "Password"]
TEMPLATE_LIGHT = ["Pin", "FingerID", "Size"]


# ---------------------------------------------------------------- signatures
def user_sig(row: dict[str, Any]) -> list[Any]:
    """Name, card, code, and the role on the readers that have one (``Privilege`` read or wanted)."""
    sig = [str(row.get("Name") or ""), int(row.get("CardNo") or 0), str(row.get("Password") or "")]
    if "Privilege" in row:
        sig.append(int(row["Privilege"] or 0))
    return sig


def tkey(pin: int, fid: int) -> str:
    return f"{pin}:{fid}"


def split_tkey(key: str) -> tuple[int, int]:
    pin, fid = key.split(":")
    return int(pin), int(fid)


def signatures(desired: dict[str, Any]) -> dict[str, Any]:
    """JSON signature of a desired content (see ``Reference.desired``)."""
    return {
        "users": {str(pin): user_sig(row) for pin, row in desired["users"].items()},
        "templates": {tkey(pin, fid): [len(data), digest(data)] for (pin, fid), data in desired["templates"].items()},
        "auths": {str(pin): mask for pin, mask in desired["auths"].items()},
    }


@dataclass
class Actual:
    """What a reader holds (templates without their data)."""
    users: dict[int, list[Any]]
    templates: dict[str, int]            # "pin:fid" -> size
    auths: Optional[dict[int, int]]      # None: the reader cannot read its rights back

    @classmethod
    def read(cls, client: ZKAccess, ignore: Iterable[int] = (), roles: bool = False) -> "Actual":
        skip = set(ignore)
        fields = USER_FIELDS + (["Privilege"] if roles else [])

        def keep(rows: list[dict[str, Any]]) -> list[dict[str, Any]]:
            return [r for r in rows if isinstance(r.get("Pin"), int) and r["Pin"] not in skip]
        users = {r["Pin"]: user_sig({"Privilege": 0, **r} if roles else r)
                 for r in keep(client.read_table("user", fields=fields))}
        templates = {tkey(r["Pin"], r["FingerID"]): int(r.get("Size") or 0)
                     for r in keep(client.read_table("templatev10", fields=TEMPLATE_LIGHT))}
        auths: Optional[dict[int, int]] = None
        # A terminal known not to send its rights back (F34 Lite) is not asked again: each
        # try costs several seconds of waiting for rows that never come.
        if "userauthorize" not in getattr(client, "incomplete_tables", ()):
            rows = keep(client.read_table("userauthorize"))
        if "userauthorize" not in getattr(client, "incomplete_tables", ()):
            auths = {}
            for r in rows:
                auths[r["Pin"]] = auths.get(r["Pin"], 0) | int(r.get("AuthorizeDoorId") or 0)
        return cls(users, templates, auths)


@dataclass
class Result:
    state: str
    applied: Optional[dict[str, Any]] = None
    #: credentials found on the reader without a request (to put "to assign")
    quarantine: list[dict[str, Any]] = field(default_factory=list)
    #: why the reader is isolated (human readable, English: logged and shown as details)
    divergence: list[str] = field(default_factory=list)
    #: isolated reader: how far it is from the reference
    gaps: dict[str, int] = field(default_factory=dict)
    writes: int = 0
    #: administrators found on the reader the first time its roles are managed (UserIDs)
    admins: list[int] = field(default_factory=list)


# ---------------------------------------------------------------- comparison
def _allowed(applied: dict[str, Any], applying: Optional[dict[str, Any]], kind: str, key: str) -> list[Any]:
    """Values a reader may hold for ``key``: what was applied, or what was being applied when
    Home Assistant stopped (``None`` = absent)."""
    out = [applied.get(kind, {}).get(key)]
    if applying is not None:
        out.append(applying.get(kind, {}).get(key))
        if kind in ("templates", "auths"):
            # A UserID's templates and rights are rewritten as delete-then-write: an
            # interrupted pass can leave them absent. The next pass rewrites them.
            out.append(None)
    return out


def drift(actual: Actual, applied: dict[str, Any], applying: Optional[dict[str, Any]] = None
          ) -> tuple[list[dict[str, Any]], list[str]]:
    """Changes made on the reader behind Home Assistant: (new credentials, divergences)."""
    new: list[dict[str, Any]] = []
    diverge: list[str] = []
    known_users = set(applied.get("users", {})) | set((applying or {}).get("users", {}))
    for pin, sig in actual.users.items():
        allowed = _allowed(applied, applying, "users", str(pin))
        if sig in allowed:
            continue
        if str(pin) not in known_users:
            new.append({"kind": "user", "user_id": pin, "name": sig[0], "card": sig[1], "code": sig[2]})
            continue
        ref = next(a for a in allowed if a is not None)
        if sig[1] and sig[1] != ref[1]:
            new.append({"kind": "card", "user_id": pin, "card": sig[1]})
        elif sig[1] != ref[1]:
            diverge.append(f"card of UserID {pin} removed on the reader")
        if sig[2] and sig[2] != ref[2]:
            new.append({"kind": "code", "user_id": pin, "code": sig[2]})
        elif sig[2] != ref[2]:
            diverge.append(f"keypad code of UserID {pin} removed on the reader")
        if sig[0] != ref[0]:
            diverge.append(f"UserID {pin} renamed on the reader")
        if sig[3:] != ref[3:]:
            diverge.append(f"role of UserID {pin} changed on the reader")
    for pin in known_users:
        if int(pin) not in actual.users and None not in _allowed(applied, applying, "users", pin):
            diverge.append(f"UserID {pin} deleted on the reader")
    for key, size in actual.templates.items():
        allowed = [a[0] if a else None for a in _allowed(applied, applying, "templates", key)]
        if size in allowed:
            continue
        if all(a is None for a in allowed):
            pin, fid = split_tkey(key)
            if not any(n["kind"] == "user" and n["user_id"] == pin for n in new):
                new.append({"kind": "finger", "user_id": pin, "finger_id": fid})
        else:
            diverge.append(f"fingerprint {key} changed on the reader")
    for key in set(applied.get("templates", {})) | set((applying or {}).get("templates", {})):
        if key not in actual.templates and None not in _allowed(applied, applying, "templates", key):
            diverge.append(f"fingerprint {key} deleted on the reader")
    if actual.auths is not None:
        for pin in set(map(str, actual.auths)) | set(applied.get("auths", {})):
            if pin not in known_users:
                continue                  # a user added on the reader: handled as a whole
            have = actual.auths.get(int(pin))
            if have not in _allowed(applied, applying, "auths", pin):
                diverge.append(f"rights of UserID {pin} changed on the reader")
    return new, sorted(set(diverge))


def gaps(actual: Actual, desired: dict[str, Any]) -> dict[str, int]:
    """How far a reader is from the reference (isolated reader summary)."""
    sig = signatures(desired)
    want_users = {int(k): v for k, v in sig["users"].items()}
    want_t = {k: v[0] for k, v in sig["templates"].items()}
    out = {
        "users_missing": len(set(want_users) - set(actual.users)),
        "users_extra": len(set(actual.users) - set(want_users)),
        "users_different": sum(1 for p in set(want_users) & set(actual.users) if want_users[p] != actual.users[p]),
        "fingers_missing": len(set(want_t) - set(actual.templates)),
        "fingers_extra": len(set(actual.templates) - set(want_t)),
        "fingers_different": sum(1 for k in set(want_t) & set(actual.templates) if want_t[k] != actual.templates[k]),
    }
    if actual.auths is not None:
        want_a = {int(k): v for k, v in sig["auths"].items()}
        out["rights_different"] = sum(1 for p in set(want_a) | set(actual.auths) if want_a.get(p) != actual.auths.get(p))
    out["total"] = sum(out.values())
    return out


def matches(actual: Actual, desired: dict[str, Any]) -> bool:
    return gaps(actual, desired)["total"] == 0


# ------------------------------------------------------------------- actions
def collect(client: ZKAccess, items: list[dict[str, Any]], algorithm: Optional[int]) -> list[dict[str, Any]]:
    """Read what the quarantine needs (template data) for the new credentials found.
    A new user is split into its credentials (each finger, its card, its code)."""
    out: list[dict[str, Any]] = []
    for item in items:
        pin = item["user_id"]
        if item["kind"] == "user":
            for t in client.get_templates(pin):
                out.append({"kind": "finger", "user_id": pin, "finger_id": t.finger_id,
                            "template": bytes(t.template), "algorithm": algorithm, "name": item.get("name")})
            if item.get("card"):
                out.append({"kind": "card", "user_id": pin, "card": item["card"], "name": item.get("name")})
            if item.get("code"):
                out.append({"kind": "code", "user_id": pin, "code": item["code"], "name": item.get("name")})
        elif item["kind"] == "finger":
            t = next((t for t in client.get_templates(pin) if t.finger_id == item["finger_id"]), None)
            if t is not None:
                out.append({**item, "template": bytes(t.template), "algorithm": algorithm})
        else:
            out.append(item)
    return out


def apply(client: ZKAccess, desired: dict[str, Any], actual: Actual,
          applied: Optional[dict[str, Any]] = None) -> int:
    """Make the reader hold exactly ``desired``. ``applied`` (what was written before) tells
    which rights to rewrite on a reader that cannot read its rights back, and which templates
    changed although their size did not. Returns the number of writes."""
    with getattr(client, "batch", contextlib.nullcontext)():   # PUSH: all writes in one poll
        return _apply(client, desired, actual, applied or {})


def _apply(client: ZKAccess, desired: dict[str, Any], actual: Actual, applied: dict[str, Any]) -> int:
    sig = signatures(desired)
    writes = 0
    want_users: dict[int, dict[str, Any]] = desired["users"]
    # 1. users that must go (with their templates and rights)
    for pin in sorted(set(actual.users) - set(want_users)):
        client.delete_user(pin)
        writes += 1
    # 2. users created or changed (the internal slot is kept: see ZKAccess.save_user)
    for pin, row in sorted(want_users.items()):
        have = actual.users.get(pin)
        if have == sig["users"][str(pin)]:
            continue
        client.save_user(User(user_id=pin, name=row["Name"], card_no=row["CardNo"], password=row["Password"],
                              privilege=row.get("Privilege")),
                         merge=have is not None)
        writes += 1
    # 3. templates, rewritten per UserID (some firmware cannot delete one finger alone)
    by_pin: dict[int, dict[int, bytes]] = {}
    for (pin, fid), data in desired["templates"].items():
        by_pin.setdefault(pin, {})[fid] = data
    have_by_pin: dict[int, dict[int, int]] = {}
    for key, size in actual.templates.items():
        pin, fid = split_tkey(key)
        if pin in want_users:
            have_by_pin.setdefault(pin, {})[fid] = size
    for pin in sorted(set(by_pin) | set(have_by_pin)):
        want = by_pin.get(pin, {})
        have = have_by_pin.get(pin, {})
        if _same_templates(client, pin, want, have, applied):
            continue
        client.delete_templates(pin)
        writes += 1
        for fid, data in sorted(want.items()):
            client.save_template(Template(user_id=pin, finger_id=fid, template=data))
            writes += 1
    # 4. rights
    readable = actual.auths is not None
    for pin in sorted(want_users):
        want_mask = desired["auths"].get(pin)
        if pin not in actual.users:
            have_mask = None                       # new user: no rights yet
        elif readable:
            have_mask = actual.auths.get(pin)
        else:
            have_mask = applied.get("auths", {}).get(str(pin))
        if want_mask == have_mask:
            continue
        client.delete_records("userauthorize", {"Pin": pin})   # revoke, without reading first
        writes += 1
        if want_mask:
            client.grant(pin, 1, want_mask)
            writes += 1
    return writes


def _same_templates(client: ZKAccess, pin: int, want: dict[int, bytes], have: dict[int, int],
                    applied: dict[str, Any]) -> bool:
    """The reader already holds exactly ``want`` for ``pin``. Sizes are known from the
    listing; bytes are trusted from what was written (``applied``), otherwise read back and
    compared, so that a first alignment does not rewrite identical templates."""
    if set(want) != set(have) or any(have[fid] != len(data) for fid, data in want.items()):
        return False
    unknown = False
    for fid, data in want.items():
        known = applied.get("templates", {}).get(tkey(pin, fid), [None, None])[1]
        if known is None:
            unknown = True
        elif known != digest(data):
            return False                       # changed in the reference
    if not unknown:
        return True
    on_reader = {t.finger_id: digest(bytes(t.template)) for t in client.get_templates(pin)}
    return all(on_reader.get(fid) == digest(data) for fid, data in want.items())


def adopt(client: ZKAccess, state: dict[str, Any], pins: Iterable[int], roles: bool = False) -> None:
    """A change Home Assistant made itself on the reader (enrollment): take the reader's
    current content of ``pins`` as written, so the next pass does not put it to assign.
    Rights that cannot be read back keep their recorded value."""
    applied = state.get("applied")
    if applied is None:
        return
    pins = {int(p) for p in pins}
    actual = Actual.read(client, roles=roles)
    users = applied.setdefault("users", {})
    templates = applied.setdefault("templates", {})
    auths = applied.setdefault("auths", {})
    for pin in pins:
        users.pop(str(pin), None)
        if pin in actual.users:
            users[str(pin)] = actual.users[pin]
        for key in [k for k in templates if split_tkey(k)[0] == pin]:
            del templates[key]
        for t in client.get_templates(pin):
            templates[tkey(pin, t.finger_id)] = [len(bytes(t.template)), digest(bytes(t.template))]
        if actual.auths is not None:
            auths.pop(str(pin), None)
            if actual.auths.get(pin):
                auths[str(pin)] = actual.auths[pin]


def _take_roles(actual: Actual, state: dict[str, Any]) -> list[int]:
    """What an older version wrote says nothing of the roles: record those the reader has.
    Returns the administrators among them (empty once done)."""
    admins: set[int] = set()
    for written in (state.get("applied"), state.get("applying")):
        for pin, sig in ((written or {}).get("users") or {}).items():
            if len(sig) == 3:
                role = (actual.users.get(int(pin)) or [None, None, None, 0])[3]
                sig.append(role)
                if role == PRIVILEGE_ADMIN:
                    admins.add(int(pin))
    return sorted(admins)


def run(client: ZKAccess, desired: dict[str, Any], state: dict[str, Any], *,
        algorithm: Optional[int], ignore: Iterable[int] = (), persist: Callable[[], None] = lambda: None,
        align: bool = False, import_unknown: bool = True) -> Result:
    """One pass on one reader. ``state`` (the reader's stored sync state: ``state``,
    ``applied``, ``applying``) is updated in place and ``persist`` called before and after
    the writes, so an interrupted pass is recognised (its writes are not taken for changes
    made on the reader).

    ``align``: the user asked to align an isolated (or new) reader on the reference: its
    unknown credentials are read for the quarantine (``import_unknown``), then everything
    is rewritten."""
    roles = bool(desired.get("roles"))
    actual = Actual.read(client, ignore, roles)
    current = state.get("state") or NEW
    applied = state.get("applied")
    if align:
        quarantine: list[dict[str, Any]] = []
        if import_unknown:
            sig = signatures(desired)
            extra_users = [{"kind": "user", "user_id": p, "name": s[0], "card": s[1], "code": s[2]}
                           for p, s in actual.users.items() if str(p) not in sig["users"]]
            extra_t = [{"kind": "finger", "user_id": split_tkey(k)[0], "finger_id": split_tkey(k)[1]}
                       for k in actual.templates if k not in sig["templates"]
                       and split_tkey(k)[0] in desired["users"]]
            extra_c = [{"kind": kind, "user_id": p, kind: value}
                       for p, s in actual.users.items() if str(p) in sig["users"]
                       for kind, value, ref in (("card", s[1], sig["users"][str(p)][1]),
                                                ("code", s[2], sig["users"][str(p)][2]))
                       if value and value != ref]
            quarantine = collect(client, extra_users + extra_t + extra_c, algorithm)
        return _write(client, desired, actual, state, persist, applied=None, quarantine=quarantine)
    if current == NEW or applied is None:
        if matches(actual, desired):
            state.update(state=ALIGNED, applied=signatures(desired), applying=None)
            persist()
            return Result(ALIGNED, applied=state["applied"])
        state.update(state=ISOLATED)
        persist()
        return Result(ISOLATED, divergence=["reader content differs from the reference"], gaps=gaps(actual, desired))
    if current == ISOLATED:
        return Result(ISOLATED, divergence=list(state.get("divergence") or []), gaps=gaps(actual, desired))
    if roles and (admins := _take_roles(actual, state)):
        # Nothing written now: they enter the reference first, or they would lose their role.
        persist()
        return Result(ALIGNED, applied=applied, admins=admins)
    new, diverge = drift(actual, applied, state.get("applying"))
    if diverge:
        state.update(state=ISOLATED, divergence=diverge)
        persist()
        _LOGGER.warning("Reader isolated: %s", "; ".join(diverge))
        return Result(ISOLATED, divergence=diverge, gaps=gaps(actual, desired))
    quarantine = collect(client, new, algorithm) if new else []
    return _write(client, desired, actual, state, persist, applied=applied, quarantine=quarantine)


def _write(client: ZKAccess, desired: dict[str, Any], actual: Actual, state: dict[str, Any],
           persist: Callable[[], None], applied: Optional[dict[str, Any]],
           quarantine: list[dict[str, Any]]) -> Result:
    target = signatures(desired)
    writes = 0
    if quarantine or target != applied or not matches(actual, desired):
        state["applying"] = target
        persist()
        writes = apply(client, desired, actual, applied)
    state.update(state=ALIGNED, applied=target, applying=None, divergence=[])
    persist()
    return Result(ALIGNED, applied=target, quarantine=quarantine, writes=writes)
