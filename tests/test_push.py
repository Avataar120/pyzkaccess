"""PUSH client and server, against the simulated terminal."""
import logging
import time

import pytest

from pyzkaccess_native import AccessEvent, DeviceError, DoorStatus, Template, User, ZKConnectionError, redact
from pyzkaccess_native import backup as zk_backup
from pyzkaccess_native.push import PushServer, ZKPush, normalize_event
from pyzkaccess_native.push_emulator import PushTerminal


@pytest.fixture
def server():
    srv = PushServer(port=0, host="127.0.0.1")
    srv.start()
    yield srv
    srv.stop()


def _pair(server, serial="SIM0000000001", fp_version=13):
    dev = ZKPush(serial, server, timeout=5)
    term = PushTerminal(serial, f"http://127.0.0.1:{server.port}", fp_version=fp_version)
    term.start()
    dev.connect(timeout=5)
    return dev, term


@pytest.fixture
def pair(server):
    dev, term = _pair(server)
    yield dev, term
    term.stop()


def _wait(pred, timeout=3.0):
    end = time.monotonic() + timeout
    while time.monotonic() < end:
        if pred():
            return True
        time.sleep(0.02)
    return False


def test_registration_and_info(pair):
    dev, _term = pair
    info = dev.info()
    assert info.serial_number == "SIM0000000001"
    assert info.device_name == "F34 Lite" and info.lock_count == 1 and info.fingerprint_version == 13
    assert dev.connected and dev.uses_biodata


def test_users_rights_and_counts(pair):
    dev, term = pair
    stored = dev.save_user(User(user_id=12, name="Alice", card_no=1234567, password="4321"))
    assert stored.name == "Alice" and stored.card_no == 1234567 and stored.slot is not None
    dev.save_user(User(user_id=12, name="Alicia"))                        # merge keeps the card
    assert dev.get_user(12).card_no == 1234567 and dev.get_user(12).name == "Alicia"
    dev.grant(12, 1, 1)
    assert [a.door_mask for a in dev.get_authorizations(12)] == [1]
    assert "DevID=1" in next(c for c in term.commands if c.startswith("DATA UPDATE userauthorize"))
    assert dev.count("user") == 1
    assert dev.revoke(12)[0].timezone_id == 1 and dev.get_authorizations(12) == []
    dev.delete_user(12)
    assert dev.get_users() == []


def test_v13_templates_are_biodata(pair):
    dev, term = pair
    dev.save_user(User(user_id=5, name="Bob"))
    dev.save_template(Template(user_id=5, finger_id=2, template=b"\x01\x02\x03tpl"))
    dev.save_template(Template(user_id=5, finger_id=6, template=b"other"))
    sent = [c for c in term.commands if c.startswith("DATA UPDATE")]
    assert any(c.startswith("DATA UPDATE biodata pin=5\tno=2\t") and "\ttype=1\tmajorver=13\t" in c for c in sent)
    assert not any("templatev10" in c for c in sent)
    got = dev.get_templates(5)
    assert [(t.finger_id, t.template) for t in got] == [(2, b"\x01\x02\x03tpl"), (6, b"other")]
    assert all(t.slot is None for t in got)                       # bound to the UserID, no slot
    assert dev.check_template_slots() == []
    dev.delete_templates(5, 2)                                    # one finger, deleted directly
    assert "DATA DELETE biodata Type=1\tPin=5\tFingerID" not in " ".join(term.commands)
    assert any(c == "DATA DELETE biodata Type=1\tPin=5\tNo=2" for c in term.commands)
    assert [t.finger_id for t in dev.get_templates(5)] == [6]
    with pytest.raises(Exception):
        dev.save_template(Template(user_id=5, finger_id=1, template=b""))


def test_v10_templates(server):
    dev, term = _pair(server, "SIM10", fp_version=10)
    try:
        assert not dev.uses_biodata
        dev.save_user(User(user_id=7, name="Carl"))
        dev.save_template(Template(user_id=7, finger_id=0, template=b"v10data"))
        assert any(c.startswith("DATA UPDATE templatev10 ") for c in term.commands)
        assert dev.get_templates(7)[0].template == b"v10data"
    finally:
        term.stop()


def test_renumber_template_over_push(server):
    dev, term = _pair(server, "SIM11", fp_version=10)
    try:
        dev.save_user(User(user_id=8, name="Dora"))
        dev.save_template(Template(user_id=8, finger_id=2, template=b"A" * 8))
        dev.save_template(Template(user_id=8, finger_id=6, template=b"B" * 8))
        dev.renumber_template(8, 2, 6)  # swap over PUSH (inherited base method)
        assert {t.finger_id: t.template for t in dev.get_templates(8)} == {6: b"A" * 8, 2: b"B" * 8}
        dev.renumber_template(8, 6, 4)  # move to a free slot
        assert {t.finger_id: t.template for t in dev.get_templates(8)} == {4: b"A" * 8, 2: b"B" * 8}
    finally:
        term.stop()


def test_events_and_door_state(pair):
    dev, term = pair
    dev.poll()
    term.event(3, pin=12, verify=1)               # F34: granted = 3, merged event codes
    term.event(27, pin=0, verify=1)               # unknown finger
    term.event(27, pin=0, verify=4, card=8083260)  # unknown card
    term.state(sensor=2, alarm=1)
    recs = []
    assert _wait(lambda: recs.extend(dev.poll()) or len(recs) >= 4)
    events = [r for r in recs if isinstance(r, AccessEvent)]
    assert [(int(e.event), e.user_id) for e in events] == [(14, 12), (34, 0), (27, 0)]
    assert events[0].granted and events[1].denied and events[2].card == 8083260
    status = [r for r in recs if isinstance(r, DoorStatus)][-1]
    assert status.door_open(1) is True and status.alarm(1)


def test_normalize_event():
    assert normalize_event(3, 1, True) == 14 and normalize_event(0, 4, True) == 0
    assert normalize_event(27, 3, True) == 30 and normalize_event(3, 1, False) == 3


def test_control_and_options(pair):
    dev, term = pair
    dev.open_door(1, 5)
    dev.hold_door_open(1)
    dev.cancel_alarm()
    dev.restart()
    assert term.commands[-4:] == ["CONTROL DEVICE 01010105", "CONTROL DEVICE 010101FF",
                                  "CONTROL DEVICE 02000000", "CONTROL DEVICE 03000000"]
    settings = dev.get_door_settings(1)
    assert settings.relay_seconds == 5 and settings.sensor_type == 0
    dev.set_params({"Door1Drivertime": 7})
    assert term.options["Door1Drivertime"] == "7"


def test_backup_round_trip(pair):
    dev, _term = pair
    dev.save_user(User(user_id=3, name="Dan"))
    dev.grant(3)
    dev.save_template(Template(user_id=3, finger_id=1, template=b"abc"))
    snap = zk_backup.backup(dev, tables=["user", "templatev10", "userauthorize"])
    dev.delete_user(3)
    zk_backup.restore(dev, snap, tables=["user", "templatev10", "userauthorize"])
    assert dev.get_user(3).name == "Dan" and dev.get_templates(3)[0].template == b"abc"


def test_errors_and_offline(pair):
    dev, term = pair
    term.fail["DATA UPDATE"] = -1002
    with pytest.raises(DeviceError):
        dev.save_user(User(user_id=9, name="X"))
    term.fail.clear()
    term.frozen = True
    dev.command_timeout = 0.5
    with pytest.raises(ZKConnectionError):
        dev.get_users()
    term.frozen = False


def test_keypad_enrolment_is_reported(pair):
    dev, term = pair
    dev.channel.changed.clear()
    term.enroll(20, 4)
    assert _wait(dev.channel.changed.is_set)
    assert [t.finger_id for t in dev.get_templates(20, with_data=False)] == [4]


def test_unknown_terminal_is_listed_not_served(server):
    seen = []
    server.on_new_terminal = seen.append
    term = PushTerminal("STRANGER", f"http://127.0.0.1:{server.port}")
    term.start()
    try:
        # first contact (callback), then its registration fills in the details
        assert _wait(lambda: "STRANGER" in server.seen and server.seen["STRANGER"].device_name == "F34 Lite")
        assert len(seen) == 1 and seen[0].serial == "STRANGER"
        assert server.channel("STRANGER") is None                 # never gets commands
    finally:
        term.stop()


def test_logs_are_masked(pair, caplog):
    dev, _term = pair
    with caplog.at_level(logging.DEBUG, logger="pyzkaccess_native"):
        dev.save_user(User(user_id=4, name="Eve", card_no=8083260, password="9876"))
        dev.save_template(Template(user_id=4, finger_id=0, template=b"secret-template"))
        dev.get_users()
        dev.get_templates(4)
    text = caplog.text
    assert "8083260" not in text and "9876" not in text and "****3260" in text
    assert "c2VjcmV0LXRlbXBsYXRl" not in text                    # base64 of the template
    assert redact.push_command("SET OPTIONS ComPwd=12,X=1") == "SET OPTIONS ComPwd=***,X=1"


def test_refused_timezone_table_is_left_out(pair):
    """The F34 Lite answers -11 to DATA QUERY timezone: backups go on without the table."""
    dev, term = pair
    term.refuse_tables.add("timezone")
    term._update("user", {"pin": "10", "name": "Alice"})
    snap = zk_backup.backup(dev)
    assert "timezone" not in snap["tables"] and snap["tables"]["user"]
    assert "timezone" not in dev.tables()


def test_user_group_zero_becomes_one(pair):
    """Users copied from a PullSDK device have Group 0: the F34 Lite then answers "invalid
    combination" (event 48) to their finger. They are written in access group 1."""
    dev, term = pair
    dev.write_records("user", [{"Pin": 10, "Name": "Bob", "Group": 0}])
    assert next(r for r in term.tables["user"] if r["pin"] == "10")["group"] == "1"


def test_rows_posted_after_the_answer_are_read(pair):
    """Rows posted just after the answer (Return=<count>) are waited for."""
    dev, term = pair
    term.late_tables.add("userauthorize")
    term._update("userauthorize", {"pin": "10", "authorizetimezoneid": "1", "authorizedoorid": "1", "devid": "1"})
    rows = dev.read_table("userauthorize")
    assert [r["Pin"] for r in rows] == [10]


def test_rows_announced_but_never_posted_are_flagged(pair, monkeypatch):
    """The real F34 Lite announces its userauthorize records (Return=21) and never posts
    them. The read must not pass that off as "no rights": the table is flagged incomplete,
    a backup marks it, and a restore (even wiping) leaves the terminal's rights alone."""
    import pyzkaccess_native.push as push
    monkeypatch.setattr(push, "LATE_ROWS_SECONDS", 0.3)
    dev, term = pair
    dev.write_records("user", [{"Pin": 10, "Name": "Bob"}])
    dev.write_records("userauthorize", [{"Pin": 10, "AuthorizeTimezoneId": 1, "AuthorizeDoorId": 1}])
    term.silent_tables.add("userauthorize")
    assert dev.read_table("userauthorize") == []
    assert "userauthorize" in dev.incomplete_tables

    snap = zk_backup.backup(dev, tables=["user", "userauthorize"])
    assert snap["incomplete"] == ["userauthorize"]
    zk_backup.restore(dev, snap, wipe=True)
    assert [r["pin"] for r in term.tables["userauthorize"]] == ["10"]      # rights kept

    term.silent_tables.discard("userauthorize")                          # readable again
    assert [r["Pin"] for r in dev.read_table("userauthorize")] == [10]
    assert "userauthorize" not in dev.incomplete_tables
    assert "incomplete" not in zk_backup.backup(dev, tables=["userauthorize"])


@pytest.mark.parametrize("fp_version", [10, 13])
def test_keypad_enrolment_upload_carries_the_template(server, fp_version):
    """The uploaded template is kept: usable without querying the terminal (it refuses
    queries while its menu is open)."""
    import base64
    dev, term = _pair(server, f"SIMUP{fp_version}", fp_version=fp_version)
    try:
        dev.channel.changed.clear()
        term.enroll(30, 2, template=base64.b64encode(b"uploaded-finger").decode())
        term.enroll(1, 3, template=base64.b64encode(b"temp-finger").decode())
        assert _wait(lambda: dev.channel.changed.is_set() and len(dev.channel._uploads) >= 2)
        term.fail["DATA QUERY"] = -27                      # in the menu: queries refused
        got = dev.take_uploaded_templates(1)
        assert [(t.user_id, t.finger_id, bytes(t.template)) for t in got] == [(1, 3, b"temp-finger")]
        assert dev.take_uploaded_templates(1) == []        # taken once
        assert [bytes(t.template) for t in dev.take_uploaded_templates(30)] == [b"uploaded-finger"]
    finally:
        term.stop()


def test_batch_sends_the_writes_in_one_poll(server):
    """The F34 fetches its commands once a second: one round trip per write made a new
    fingerprint take ~10 s to reach it. In a batch, the writes go in one poll."""
    dev = ZKPush("SIMBATCH", server, timeout=5)
    term = PushTerminal("SIMBATCH", f"http://127.0.0.1:{server.port}", fp_version=10, poll_delay=1.0)
    term.start()
    try:
        dev.connect(timeout=5)
        start = time.monotonic()
        with dev.batch():
            for pin in range(40, 46):
                dev.save_user(User(user_id=pin, name=f"U{pin}"), merge=False)
                dev.save_template(Template(user_id=pin, finger_id=1, template=b"tpl%d" % pin))
                dev.delete_records("userauthorize", {"Pin": pin})
        assert time.monotonic() - start < 3.5                # 18 writes: about one poll, not 18
        assert {int(r["pin"]) for r in term.tables["user"]} >= set(range(40, 46))
        assert [t.finger_id for t in dev.get_templates(45)] == [1]
        # a refusal inside the batch is raised at its end; a read waits for the writes before it
        term.fail["DATA DELETE"] = -27
        with pytest.raises(DeviceError):
            with dev.batch():
                dev.save_user(User(user_id=47, name="U47"), merge=False)
                dev.delete_records("user", {"Pin": 40})
                assert dev.get_user(47) is not None          # written before the read
        term.fail.clear()
    finally:
        term.stop()


def test_detach_wakes_the_commands_waiting(server):
    """Unloading the integration detaches the terminal: a command waiting for its answer
    stops at once (it waited up to the command timeout, 30 s, before)."""
    import threading
    dev = ZKPush("SIMDETACH", server, timeout=20)
    errors = []

    def wait():
        try:
            dev.count("user")                              # no terminal polls: never fetched
        except ZKConnectionError as ex:
            errors.append(ex)
    t = threading.Thread(target=wait)
    start = time.monotonic()
    t.start()
    time.sleep(0.2)
    dev.detach()
    t.join(5)
    assert not t.is_alive() and errors and time.monotonic() - start < 3
    with pytest.raises(ZKConnectionError):                 # and later commands fail at once
        dev.count("user")
