from pyzkaccess_native.events import (AccessEvent, DoorSensor, DoorStatus, EventType, VerifyMode,
                                     event_label, parse_rtlog)


def test_status_and_event():
    event = bytes.fromhex("00000000" "64000000" "01" "01" "0e" "00" "84d38333")
    status = bytes.fromhex("00000000" "01000000" "00" "00" "ff" "00" "84d38333")
    recs = parse_rtlog(event + status)
    assert isinstance(recs[0], AccessEvent)
    assert recs[0].user_id == 100 and recs[0].event == EventType.FINGERPRINT_OPEN
    assert recs[0].verify_mode == VerifyMode.FINGERPRINT and recs[0].granted
    assert isinstance(recs[1], DoorStatus)
    assert recs[1].sensors[0] == DoorSensor.CLOSED and recs[1].door_open(1) is False
    assert recs[1].time.year == 2026


def test_unknown_event_code_kept():
    rec = parse_rtlog(bytes.fromhex("00000000" "00000000" "00" "01" "cf" "00" "00000000"))[0]
    assert rec.event == 207 and event_label(207) == "Event 207" and rec.time is None


def test_denied():
    rec = parse_rtlog(bytes.fromhex("00000000" "00000000" "01" "01" "22" "00" "84d38333"))[0]
    assert rec.event == EventType.UNREGISTERED_FINGERPRINT and rec.denied


def test_repeat_detector_uses_event_time():
    from pyzkaccess_native import RepeatDetector
    clock = iter([1000.0, 1010.0, 1020.0])
    rep = RepeatDetector(3.0, clock=lambda: next(clock))
    # Received 10 s apart (slow polling), but presented 2 s apart on the device.
    assert rep.check(100, when=500.0) is False
    assert rep.check(100, when=502.0) is True
    assert rep.check(100, when=520.0) is False


# Issue #1: C3-400 answering 36-byte records (UserID as text).
C3_STATUS = bytes.fromhex("00000000" "3136383433303039" + "00" * 16 + "c8" "00" "ff" "00" "86b98933")


def _ext_event(user_id: str, card: int = 0, verify=1, door=1, event=0x0e) -> bytes:
    pin = user_id.encode().ljust(24, b"\x00")
    return card.to_bytes(4, "little") + pin + bytes([verify, door, event, 0]) + bytes.fromhex("84d38333")


def test_extended_status_from_issue_1():
    recs = parse_rtlog(C3_STATUS * 10)  # the 360-byte answer of the report
    assert len(recs) == 10 and all(isinstance(r, DoorStatus) for r in recs)
    assert recs[0].sensors == [DoorSensor.CLOSED] * 4 and recs[0].door_open(4) is False
    assert str(recs[0].time) == "2026-11-26 16:25:42"


def test_extended_event():
    rec = parse_rtlog(_ext_event("100", card=1234567))[0]
    assert isinstance(rec, AccessEvent) and rec.user_id == 100 and rec.card == 1234567
    assert rec.event == EventType.FINGERPRINT_OPEN and rec.door == 1 and rec.granted
    assert rec.time.year == 2026


def test_ambiguous_length_144():
    from pyzkaccess_native.events import rtlog_record_size
    ext = _ext_event("100") + C3_STATUS * 3  # 144 bytes, 36-byte records
    assert rtlog_record_size(ext) == 36 and len(parse_rtlog(ext)) == 4
    short = bytes.fromhex("00000000" "64000000" "01" "01" "0e" "00" "84d38333") * 9  # 144, 16-byte
    assert rtlog_record_size(short) == 16 and len(parse_rtlog(short)) == 9


def test_bad_length_reports_payload():
    import pytest
    with pytest.raises(ValueError, match="neither"):
        parse_rtlog(b"\x00" * 20)
