"""The reference (Home Assistant = source of truth) and its writing to the readers (engine).

Plain tests on the device emulators: an MA500 (PullSDK) and F34 Lite terminals (PUSH) in
ZKFinger 10 and 13. No Home Assistant instance is needed.
"""
import base64
import time

import pytest
from pyzkaccess_native import SafetyError, ZKAccess
from pyzkaccess_native.emulator import DeviceState, Emulator
from pyzkaccess_native.push import PushServer, ZKPush
from pyzkaccess_native.push_emulator import PushTerminal

from custom_components.zkaccess_native import engine
from custom_components.zkaccess_native.reference import Reference

CATS = {"0": {"type": "open", "name": "Open", "relay": True, "second": None},
        "8": {"type": "custom", "name": "Garage", "relay": True, "second": None},
        "9": {"type": "custom", "name": "Arm", "relay": False, "second": None}}


@pytest.fixture
def ma500(socket_enabled):
    with Emulator(state=DeviceState()) as emu:
        dev = ZKAccess("127.0.0.1", emu.port)
        dev.connect()
        yield dev, emu
        dev.disconnect()


@pytest.fixture
def push_server(socket_enabled, monkeypatch):
    import pyzkaccess_native.push as push
    monkeypatch.setattr(push, "LATE_ROWS_SECONDS", 0.3)
    srv = PushServer(port=0, host="127.0.0.1")
    srv.start()
    yield srv
    srv.stop()


def _terminal(server, serial, fp_version):
    dev = ZKPush(serial, server, timeout=5)
    term = PushTerminal(serial, f"http://127.0.0.1:{server.port}", fp_version=fp_version)
    term.start()
    dev.connect(timeout=5)
    return dev, term


@pytest.fixture
def f34(push_server):
    dev, term = _terminal(push_server, "SIM0000000010", 10)
    term.silent_tables.add("userauthorize")            # as the real F34 Lite
    yield dev, term
    term.stop()


@pytest.fixture
def f34_v13(push_server):
    dev, term = _terminal(push_server, "SIM0000000013", 13)
    yield dev, term
    term.stop()


def _ref() -> Reference:
    ref = Reference()
    ref.categories_save(CATS, None)
    num = ref.person_save(10, "Cedric", "person.cedric")
    ref.finger_add(num, 0, 6, 10, b"index-v10")
    ref.finger_add(num, 0, 7, 10, b"middle-v10")
    ref.finger_add(num, 8, 3, 10, b"left-index-v10")
    ref.card_set(num, 0, 4242)
    ref.code_set(num, 0, "1234")
    ref.person_save(20, "Cecile", None)
    ref.finger_add(20, 0, 5, 10, b"thumb-v10")
    ref.finger_add(20, 0, 5, 13, b"thumb-v13")
    return ref


def _desired(ref, algorithm=10, mask=1):
    return ref.desired(algorithm, mask)


def _pass(dev, ref, state, algorithm=10, **kw):
    return engine.run(dev, _desired(ref, algorithm), state, algorithm=algorithm, **kw)


def _content(dev):
    users = {r["Pin"]: engine.user_sig(r) for r in dev.read_table("user", fields=engine.USER_FIELDS)}
    templates = {(t.user_id, t.finger_id): bytes(t.template) for t in dev.get_templates()}
    return users, templates


# --------------------------------------------------------------- reference
def test_desired_content():
    ref = _ref()
    d = ref.desired(10, 1)
    assert sorted(d["users"]) == [100, 108, 200]                     # 109 has nothing: not created
    assert d["users"][100] == {"Name": "Cedric", "CardNo": 4242, "Password": "1234"}
    assert d["templates"] == {(100, 6): b"index-v10", (100, 7): b"middle-v10",
                              (108, 3): b"left-index-v10", (200, 5): b"thumb-v10"}
    assert d["auths"] == {100: 1, 108: 1, 200: 1}
    assert ref.desired(13, 1)["templates"] == {(200, 5): b"thumb-v13"}   # V13 reader: its templates only
    assert ref.desired(None, 1)["templates"] == {}                       # reader without fingerprints


def test_rights_follow_person_and_category_state():
    ref = _ref()
    ref.category_enable(10, 8, False)
    assert 108 not in ref.desired(10, 3)["auths"] and ref.desired(10, 3)["auths"][100] == 3
    ref.person_enable(10, False)
    assert not {100, 108} & set(ref.desired(10, 1)["auths"])
    ref.finger_add(10, 9, 4, 10, b"thumb")                               # category without relay
    assert 109 in ref.desired(10, 1)["users"] and 109 not in ref.desired(10, 1)["auths"]


def test_second_card_and_card_uniqueness():
    ref = _ref()
    assert ref.card_set(10, 0, 5555, slot=None) == 1
    assert ref.desired(10, 1)["users"][9100] == {"Name": "Cedric", "CardNo": 5555, "Password": ""}
    with pytest.raises(SafetyError):
        ref.card_set(20, 0, 5555)                                       # already Cedric's


def test_unknown_finger_keeps_its_slot_or_takes_a_free_one():
    ref = _ref()
    ref.finger_add(20, 0, None, 10, b"old-slot-0", fid=0)
    ref.finger_add(20, 0, None, 10, b"old-slot-5", fid=5)               # 5 is the thumb's: moved
    t = {k: v for k, v in ref.desired(10, 1)["templates"].items() if k[0] == 200}
    assert t[(200, 0)] == b"old-slot-0" and t[(200, 5)] == b"thumb-v10" and t[(200, 1)] == b"old-slot-5"


def test_same_finger_enrolled_on_v10_and_v13_is_one_entry():
    ref = _ref()
    assert len(ref.person(20)["fingers"]) == 1
    assert ref.fingers_missing([10, 13]) == [
        {"person": 10, "name": "Cedric", "finger_id": f["id"], "finger": f["finger"], "digit": f["digit"],
         "missing": [13]} for f in ref.person(10)["fingers"]]


# ------------------------------------------------------------------- engine
def test_new_reader_is_isolated_until_aligned(ma500):
    dev, emu = ma500
    ref, state = _ref(), {}
    r = _pass(dev, ref, state)
    assert r.state == engine.ISOLATED and state["state"] == engine.ISOLATED
    assert r.gaps["users_missing"] == 3 and r.gaps["fingers_missing"] == 4
    assert _pass(dev, ref, state).state == engine.ISOLATED                # nothing written meanwhile
    assert not emu.state.data["user"]
    r = _pass(dev, ref, state, align=True)
    assert r.state == engine.ALIGNED and r.writes > 0
    users, templates = _content(dev)
    assert users[100] == ["Cedric", 4242, "1234"] and templates[(100, 6)] == b"index-v10"
    assert engine.matches(engine.Actual.read(dev), _desired(ref))


def test_reader_already_holding_the_reference_is_aligned_at_once(ma500):
    dev, emu = ma500
    ref = _ref()
    _pass(dev, ref, {}, align=True)
    state = {}
    r = _pass(dev, ref, state)
    assert r.state == engine.ALIGNED and r.writes == 0


def test_reference_change_writes_only_the_difference(ma500, monkeypatch):
    dev, emu = ma500
    ref, state = _ref(), {}
    _pass(dev, ref, state, align=True)
    ref.code_set(10, 0, "9999")
    calls = []
    original = dev.save_user
    monkeypatch.setattr(dev, "save_user", lambda u, merge=True: calls.append(u.user_id) or original(u, merge))
    r = _pass(dev, ref, state)
    assert r.state == engine.ALIGNED and r.writes == 1 and calls == [100]
    assert _content(dev)[0][100][2] == "9999"
    assert _pass(dev, ref, state).writes == 0                            # nothing left to do


def test_finger_enrolled_on_the_reader_goes_to_quarantine(ma500):
    dev, emu = ma500
    ref, state = _ref(), {}
    _pass(dev, ref, state, align=True)
    slot = next(u["UID"] for u in emu.state.data["user"] if u["Pin"] == 100)
    emu.state.data["templatev10"].append({"Size": 7, "UID": slot, "Pin": 100, "FingerID": 8, "Valid": 1,
                                          "Template": b"rogue-1", "Resverd": 0, "EndTag": 0})
    r = _pass(dev, ref, state)
    assert r.state == engine.ALIGNED
    assert r.quarantine == [{"kind": "finger", "user_id": 100, "finger_id": 8, "template": b"rogue-1",
                             "algorithm": 10}]
    assert (100, 8) not in _content(dev)[1]                              # removed from the reader
    assert _content(dev)[1][(100, 6)] == b"index-v10"                    # the others kept


def test_card_and_code_added_on_the_reader_go_to_quarantine(ma500):
    dev, emu = ma500
    ref, state = _ref(), {}
    _pass(dev, ref, state, align=True)
    row = next(u for u in emu.state.data["user"] if u["Pin"] == 108)
    row["CardNo"], row["Password"] = 777, "42"
    r = _pass(dev, ref, state)
    assert r.state == engine.ALIGNED
    assert sorted((q["kind"], q.get("card") or q.get("code")) for q in r.quarantine) == [("card", 777), ("code", "42")]
    assert _content(dev)[0][108] == ["Cedric", 0, ""]


def test_user_created_on_the_reader_is_split_and_removed(ma500):
    dev, emu = ma500
    ref, state = _ref(), {}
    _pass(dev, ref, state, align=True)
    dev.write_records("user", [{"Pin": 555, "Name": "Guest", "CardNo": 31337}])
    dev.grant(555, 1, 1)
    dev.save_template(engine.Template(user_id=555, finger_id=0, template=b"guest-finger"))
    r = _pass(dev, ref, state)
    assert r.state == engine.ALIGNED
    assert sorted(q["kind"] for q in r.quarantine) == ["card", "finger"]
    assert 555 not in _content(dev)[0] and not any(k[0] == 555 for k in _content(dev)[1])
    assert not [a for a in emu.state.data["userauthorize"] if a["Pin"] == 555]


def test_deletion_on_the_reader_isolates_it(ma500):
    dev, emu = ma500
    ref, state = _ref(), {}
    _pass(dev, ref, state, align=True)
    dev.delete_user(200)
    r = _pass(dev, ref, state)
    assert r.state == engine.ISOLATED and "UserID 200 deleted on the reader" in r.divergence
    ref.code_set(10, 0, "5678")
    assert _pass(dev, ref, state).state == engine.ISOLATED              # isolated: nothing sent
    assert _content(dev)[0][100][2] == "1234"
    r = _pass(dev, ref, state, align=True)
    assert r.state == engine.ALIGNED and _content(dev)[0][100][2] == "5678" and 200 in _content(dev)[0]


def test_align_imports_unknown_credentials_first(ma500):
    dev, emu = ma500
    dev.write_records("user", [{"Pin": 777, "Name": "Old", "CardNo": 999}])
    dev.write_records("user", [{"Pin": 100, "Name": "Cedric", "CardNo": 4242, "Password": "1234"}])
    dev.save_template(engine.Template(user_id=100, finger_id=0, template=b"old-slot-0"))
    ref, state = _ref(), {}
    assert _pass(dev, ref, state).state == engine.ISOLATED
    r = _pass(dev, ref, state, align=True)
    kinds = sorted((q["kind"], q["user_id"]) for q in r.quarantine)
    assert kinds == [("card", 777), ("finger", 100)]
    assert engine.matches(engine.Actual.read(dev), _desired(ref))


def test_interrupted_pass_is_not_taken_for_changes_on_the_reader(ma500, monkeypatch):
    dev, emu = ma500
    ref, state = _ref(), {}
    _pass(dev, ref, state, align=True)
    ref.finger_add(10, 0, 8, 10, b"ring-v10")
    ref.card_set(20, 0, 2020)
    original = engine.apply

    def half(client, desired, actual, applied=None):
        client.save_user(engine.User(user_id=200, name="Cecile", card_no=2020, password=""))
        raise OSError("connection lost")                                # stops half-way
    monkeypatch.setattr(engine, "apply", half)
    with pytest.raises(OSError):
        _pass(dev, ref, state)
    assert state["applying"] is not None
    monkeypatch.setattr(engine, "apply", original)
    r = _pass(dev, ref, state)
    assert r.state == engine.ALIGNED and r.quarantine == []              # the card is ours, not a new one
    assert _content(dev)[1][(100, 8)] == b"ring-v10"


def test_push_terminal_rights_written_although_unreadable(f34):
    dev, term = f34
    ref, state = _ref(), {}
    _pass(dev, ref, state, align=True)
    assert sorted(r["pin"] for r in term.tables["userauthorize"]) == ["100", "108", "200"]
    ref.person_enable(20, False)
    r = _pass(dev, ref, state)
    assert r.state == engine.ALIGNED                                     # unreadable rights: no drift
    assert sorted(r["pin"] for r in term.tables["userauthorize"]) == ["100", "108"]
    assert _pass(dev, ref, state).writes == 0


def test_v13_terminal_receives_its_own_templates(f34_v13):
    dev, term = f34_v13
    ref, state = _ref(), {}
    _pass(dev, ref, state, algorithm=13, align=True)
    assert {(t.user_id, t.finger_id): bytes(t.template) for t in dev.get_templates()} == {(200, 5): b"thumb-v13"}
    assert _pass(dev, ref, state, algorithm=13).writes == 0


def test_same_finger_same_number_on_ma500_and_f34(ma500, f34):
    (pull, _emu), (push, _term) = ma500, f34
    ref = _ref()
    _pass(pull, ref, {}, align=True)
    _pass(push, ref, {}, align=True)
    assert _content(pull)[1] == _content(push)[1]


def test_template_replaced_by_one_of_the_same_size_is_rewritten(ma500):
    dev, emu = ma500
    ref, state = _ref(), {}
    _pass(dev, ref, state, align=True)
    ref.finger_add(10, 0, 6, 10, b"INDEX-v10")                           # re-enrolled: same size
    assert _pass(dev, ref, state).writes > 0
    assert _content(dev)[1][(100, 6)] == b"INDEX-v10"


def test_isolated_reader_stays_isolated_until_asked(ma500):
    dev, emu = ma500
    ref, state = _ref(), {}
    _pass(dev, ref, state, align=True)
    row = next(u for u in emu.state.data["user"] if u["Pin"] == 200)
    row["Name"] = "Renamed"
    assert _pass(dev, ref, state).state == engine.ISOLATED
    row["Name"] = "Cecile"                                               # undone on the reader
    ref.code_set(10, 0, "5678")
    assert _pass(dev, ref, state).state == engine.ISOLATED              # still waits for "align"
    assert _content(dev)[0][100][2] == "1234"


# ---------------------------------------------------------------- migration
def _migrate(dev, meta, algorithm=10):
    from custom_components.zkaccess_native.migrate import build_reference
    users = dev.read_table("user", fields=engine.USER_FIELDS)
    templates = [(t.user_id, t.finger_id, bytes(t.template)) for t in dev.get_templates()]
    return build_reference(users, templates, meta, algorithm)


def test_migration_from_a_0_6_reader_needs_no_write(ma500):
    dev, emu = ma500
    meta = {"categories": CATS, "persons": {"10": {"ha_person": "person.cedric"}},
            "disabled": {"20": [[200, 1, 1]]}, "categories_off": {"10": [8]},
            "fingers": {"100:0": 6, "108:0": 3}, "tags": {"t1": {"door": 1}}}
    for row in ({"Pin": 100, "Name": "Cedric", "CardNo": 4242, "Password": "1234"},
                {"Pin": 9100, "Name": "Cedric", "CardNo": 5555}, {"Pin": 108, "Name": "Cedric"},
                {"Pin": 200, "Name": "Cecile"}, {"Pin": 4321, "Name": "Stranger", "CardNo": 31337},
                {"Pin": 9995, "Name": "identify"}):
        dev.write_records("user", [row])
    for pin, fid, data in ((100, 0, b"index"), (100, 1, b"middle"), (108, 0, b"left-index"), (200, 0, b"thumb"),
                           (4321, 0, b"stranger")):
        dev.save_template(engine.Template(user_id=pin, finger_id=fid, template=data))
    dev.grant(100, 1, 1)
    dev.grant(9100, 1, 1)
    ref, leftovers = _migrate(dev, meta)
    p = ref.person(10)
    assert p["ha_person"] == "person.cedric" and p["cards"] == {"0": [4242, 5555]} and p["codes"] == {"0": "1234"}
    assert p["categories_off"] == [8] and ref.person(20)["enabled"] is False
    assert sorted(((f["digit"], f["finger"], f["fid"]) for f in p["fingers"]), key=str) == [(0, 6, 0), (0, None, 1), (8, 3, 0)]
    assert ref.data["tags"] == {"t1": {"door": 1}}
    assert sorted((q["kind"], q["user_id"]) for q in leftovers) == [("card", 4321), ("finger", 4321)]
    # the reader holds the reference except the stranger and the fingers moved to their physical number
    state = {}
    ignore = range(9990, 10000)
    r = engine.run(dev, ref.desired(10, 1), state, algorithm=10, ignore=ignore, align=True)
    assert r.state == engine.ALIGNED
    assert engine.matches(engine.Actual.read(dev, ignore), ref.desired(10, 1))
    assert _content(dev)[1] == {(100, 6): b"index", (100, 1): b"middle", (108, 3): b"left-index", (200, 0): b"thumb"}
    assert 9995 in _content(dev)[0]                                       # identify UserIDs left alone


def test_migration_of_an_aligned_reader_is_aligned_at_once(ma500):
    dev, emu = ma500
    ref, state = _ref(), {}
    _pass(dev, ref, state, align=True)
    meta = {"categories": CATS, "fingers": {"100:6": 6, "100:7": 7, "108:3": 3, "200:5": 5}}
    ref2, leftovers = _migrate(dev, meta)
    assert leftovers == []
    r = engine.run(dev, ref2.desired(10, 1), {}, algorithm=10)
    assert r.state == engine.ALIGNED and r.writes == 0


def test_align_of_a_reader_holding_the_reference_rewrites_nothing(ma500, monkeypatch):
    """Aligning without a record of what was written (first alignment, migration source):
    templates are compared byte for byte, not rewritten blindly (seen on the MA500, 13/12)."""
    dev, emu = ma500
    ref = _ref()
    _pass(dev, ref, {}, align=True)
    writes = []
    for name in ("save_user", "save_template", "delete_templates", "delete_user", "grant", "revoke"):
        original = getattr(dev, name)
        monkeypatch.setattr(dev, name, lambda *a, _o=original, _n=name, **k: writes.append(_n) or _o(*a, **k))
    r = _pass(dev, ref, {}, align=True)
    assert r.state == engine.ALIGNED and r.writes == 0 and writes == []
    # a template of the same size but other bytes is still rewritten
    dev.delete_templates(100)
    users, templates = _content(dev)
    for (pin, fid), data in _desired(ref)["templates"].items():
        if pin == 100:
            dev.save_template(engine.Template(user_id=pin, finger_id=fid, template=bytes(len(data))))
    r = _pass(dev, ref, {}, align=True)
    assert r.writes > 0 and _content(dev)[1][(100, 6)] == b"index-v10"


def test_align_of_a_push_terminal_holding_the_reference_rewrites_no_template(f34, monkeypatch):
    dev, term = f34
    ref = _ref()
    _pass(dev, ref, {}, align=True)
    writes = []
    for name in ("save_user", "save_template", "delete_templates", "delete_user"):
        original = getattr(dev, name)
        monkeypatch.setattr(dev, name, lambda *a, _o=original, _n=name, **k: writes.append(_n) or _o(*a, **k))
    r = _pass(dev, ref, {}, align=True)
    assert r.state == engine.ALIGNED and writes == []        # only the unreadable rights are rewritten


# ------------------------------------------------------------ administrators
def _roles(term):
    return {int(r["pin"]): int(r["privilege"]) for r in term.tables["user"]}


def _pass_roles(dev, ref, state, **kw):
    return engine.run(dev, ref.desired(10, 1, roles=True), state, algorithm=10, **kw)


def test_admin_is_written_on_a_push_terminal(f34):
    dev, term = f34
    ref, state = _ref(), {}
    _pass_roles(dev, ref, state, align=True)
    assert set(_roles(term).values()) == {0}
    ref.person_admin(10, True)
    assert _pass_roles(dev, ref, state).writes == 2           # his two UserIDs, nobody else's
    assert _roles(term) == {100: 14, 108: 14, 200: 0}
    assert _pass_roles(dev, ref, state).writes == 0
    user = next(r for r in term.tables["user"] if r["pin"] == "100")
    assert user["name"] == "Cedric" and user["password"] == "1234" and user["cardno"] == "4242"
    # what is switched off does not open the menu either
    ref.category_enable(10, 8, False)
    _pass_roles(dev, ref, state)
    assert _roles(term) == {100: 14, 108: 0, 200: 0}
    ref.person_enable(10, False)
    _pass_roles(dev, ref, state)
    assert set(_roles(term).values()) == {0}
    ref.person_enable(10, True)
    ref.person_admin(10, False)
    _pass_roles(dev, ref, state)
    assert set(_roles(term).values()) == {0}


def test_role_changed_at_the_keypad_isolates(f34):
    dev, term = f34
    ref, state = _ref(), {}
    _pass_roles(dev, ref, state, align=True)
    next(r for r in term.tables["user"] if r["pin"] == "200")["privilege"] = "14"
    r = _pass_roles(dev, ref, state)
    assert r.state == engine.ISOLATED and r.divergence == ["role of UserID 200 changed on the reader"]
    assert _pass_roles(dev, ref, state, align=True).state == engine.ALIGNED
    assert _roles(term)[200] == 0


def test_admin_set_before_roles_were_managed_is_kept(f34):
    """Upgrade: the reader was written by a version that knew nothing of the roles."""
    dev, term = f34
    ref, state = _ref(), {}
    _pass(dev, ref, state, align=True)
    assert {len(s) for s in state["applied"]["users"].values()} == {3}
    next(r for r in term.tables["user"] if r["pin"] == "200")["privilege"] = "14"
    r = _pass_roles(dev, ref, state)
    assert r.state == engine.ALIGNED and r.admins == [200] and r.writes == 0
    assert _roles(term)[200] == 14                            # not demoted meanwhile
    ref.person_admin(20, True)
    r = _pass_roles(dev, ref, state)
    assert r.state == engine.ALIGNED and not r.admins and r.writes == 0
    assert _roles(term) == {100: 0, 108: 0, 200: 14}


def test_admin_never_reaches_an_ma500(ma500):
    dev, emu = ma500
    ref, state = _ref(), {}
    _pass(dev, ref, state, align=True)
    ref.person_admin(10, True)
    r = _pass(dev, ref, state)
    assert r.state == engine.ALIGNED and r.writes == 0
    assert {u.get("Privilege") or 0 for u in emu.state.data["user"]} == {0}


def test_finger_source_per_format():
    from custom_components.zkaccess_native.reference import SOURCE_USB, Reference, reader_source
    ref = Reference()
    num = ref.person_save(None, "Cedric", None)
    fid = ref.finger_add(num, 0, 6, 10, b"v10-template", source=reader_source("e1", "MA500"))
    ref.finger_add(num, 0, 6, 13, b"v13-template", source=reader_source("e2", "F34"))
    f = ref.finger(num, fid)
    assert {a: s["name"] for a, s in ref.finger_sources(f).items()} == {"10": "MA500", "13": "F34"}
    # enrolled again without a known reader: the previous one is not kept
    ref.finger_add(num, 0, 6, 10, b"v10-again")
    assert ref.finger_sources(f)["10"] is None
    # a template of a USB reader is recognised; recorded before sources were kept: completed once
    ref.finger_add(num, 0, 6, 10, b"J\xd9SR22" + bytes(300))
    assert f["sources"]["10"] == {"kind": SOURCE_USB}
    f.pop("sources")
    assert ref.finger_sources(f) == {"10": None, "13": None}
    assert (ref.record_usb_sources(), ref.record_usb_sources()) == (1, 0)
    assert ref.finger_sources(f) == {"10": {"kind": SOURCE_USB}, "13": None}
    ref.finger_delete(num, fid, 13)
    assert list(ref.finger_sources(f)) == ["10"]
    # the source declared at the enrollment wins over the tag of the template
    ref.finger_add(num, 0, 7, 10, b"J\xd9SR22" + bytes(300), source=reader_source("e2", "F34"))
    assert ref.finger_sources(ref.finger_at(num, 7))["10"]["name"] == "F34"
    # a finger found on a reader, then assigned
    q = ref.quarantine_add({"kind": "finger", "device": "e2", "device_name": "F34", "user_id": 100,
                            "finger_id": 3, "template": b"rogue", "algorithm": 10})
    ref.quarantine_assign(q["id"], num, 0, 3)
    assert ref.finger_sources(ref.finger_at(num, 3))["10"]["name"] == "F34"
