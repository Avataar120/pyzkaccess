"""Set-up of a PUSH terminal through its web page, against the simulated page."""
import sys
import time

import pytest

from pyzkaccess_native import web
from pyzkaccess_native.push import PushServer, ZKPush
from pyzkaccess_native.push_emulator import PushTerminal
from pyzkaccess_native.web_emulator import WebSimulator

GOOD = "Good@Pass12"
#: only Linux answers on the whole 127.0.0.0/8 range; macOS has 127.0.0.1 alone
needs_loopback_range = pytest.mark.skipif(sys.platform != "linux", reason="needs 127.0.0.2 and 127.0.0.3")


@pytest.fixture
def sim(monkeypatch):
    s = WebSimulator(password=GOOD, restart_seconds=0.5, lock_seconds=1.0)
    s.start()
    monkeypatch.setattr(web, "WEB_SCHEME", "http")
    monkeypatch.setattr(web, "WEB_PORT", s.port)
    yield s
    s.stop()


@pytest.mark.parametrize("password,problem", [
    ("admin@123", "factory"), ("Ab1@", "length"), ("Abcdefgh1@12345", "length"),
    ("Abcd-efg12@", "characters"), ("Abcd éfg12@", "characters"), ("abcdefg12@", "classes"),
    ("Abcdefgh12", "classes"), (GOOD, None), ("Ogle@Pope3Cyto"[:14], None)])
def test_password_rules(password, problem):
    assert web.password_problem(password) == problem


def test_login_lock_and_identity(sim):
    assert web.probe_web("127.0.0.1") is not None
    with pytest.raises(web.WebAuthError):
        web.TerminalWeb("127.0.0.1", password="wrong").login()
    with pytest.raises(web.WebAuthError):
        web.TerminalWeb("127.0.0.1", password="wrong").login()
    with pytest.raises(web.WebAuthError, match="locked"):      # the 3rd try is refused even if right
        web.TerminalWeb("127.0.0.1", password=GOOD).login()
    time.sleep(1.1)
    with web.TerminalWeb("127.0.0.1", password=GOOD) as session:
        info = session.device_info()
    assert info.serial_number == "SIM0000000001" and info.protocol == web.PROTOCOL_BEST
    assert not info.is_ac_push and info.fingerprint_algorithm == "ZKFinger VX13.0"


def test_forced_password_change_detected_and_cleared(sim):
    sim.change_required = True                           # like a terminal fresh from factory
    with web.TerminalWeb("127.0.0.1", password=GOOD) as session:
        assert session.logged_in and session.change_required    # login works, but pages are blocked
        with pytest.raises(web.WebError):               # every ordinary page bounces to login
            session.device_info()
        session.change_password("New@Pass345")          # the only thing allowed
        assert not session.change_required               # unblocked after the change
        assert session.device_info().serial_number == "SIM0000000001"
    assert sim.password == "New@Pass345" and sim.change_required is False


def test_change_password(sim):
    with web.TerminalWeb("127.0.0.1", password=GOOD) as session:
        with pytest.raises(web.WebError):              # checked before sending
            session.change_password("short")
        assert ("password", False) not in sim.calls
        session.change_password("New@Pass345")
        assert session.logged_in                        # logged in again with the new one
    assert sim.password == "New@Pass345"


def test_change_password_refused_by_terminal(sim, monkeypatch):
    monkeypatch.setattr(web, "password_problem", lambda p: None)   # our check passes, the terminal says no
    with web.TerminalWeb("127.0.0.1", password=GOOD) as session:
        with pytest.raises(web.WebError, match="refused"):
            session.change_password("Bad-Pass12345")
    assert sim.password == GOOD


@needs_loopback_range
def test_network_static_and_dhcp(sim):
    with web.TerminalWeb("127.0.0.1", password=GOOD) as session:
        net = session.network()
        assert not net.dhcp and net.ip == "127.0.0.1"
        with pytest.raises(ValueError):
            session.set_network(web.WebNetwork(False, "192.168.1.300", "255.255.255.0"))
        session.set_network(web.WebNetwork(False, "127.0.0.2", "255.0.0.0", "127.0.0.254", "1.1.1.1"))
        assert not session.logged_in
    assert sim.network == web.WebNetwork(False, "127.0.0.2", "255.0.0.0", "127.0.0.254", "1.1.1.1")
    with web.TerminalWeb("127.0.0.2", password=GOOD) as session:     # the page answers on the new address
        session.set_network(web.WebNetwork(True, "127.0.0.2", "255.0.0.0"))
    assert sim.network.dhcp
    with web.TerminalWeb("127.0.0.1", password=GOOD) as session:
        assert session.network().dhcp


def test_finger_settings_and_door(sim):
    with web.TerminalWeb("127.0.0.1", password=GOOD) as session:
        assert session.finger_settings().threshold_1ton == 35
        with pytest.raises(ValueError):
            session.set_finger_settings(threshold_1ton=60)
        with pytest.raises(ValueError):
            session.set_finger_settings(algorithm=12)
        assert session.set_finger_settings(threshold_1ton=45) is False
        assert sim.finger.threshold_1ton == 45 and sim.finger.algorithm == 13
        assert session.door_sensor() == web.SENSOR_NC
        session.set_door_sensor(web.SENSOR_NONE)
        assert sim.door["TYPE"] == "0" and sim.door["DRIVERTIME"] == "5"   # rest of the form kept
        assert session.set_finger_settings(algorithm=10) is True          # wipes and restarts
    assert sim.finger.algorithm == 10
    web.wait_web("127.0.0.1", timeout=10)
    with web.TerminalWeb("127.0.0.1", password=GOOD) as session:
        assert session.device_info().fingerprint_algorithm == "ZKFinger VX10.0"


@needs_loopback_range
def test_switch_point_and_follow_new_address():
    """BEST terminal: switched to A&C PUSH (wiped), pointed at the server, then given a
    new static address: the server sees it calling from there."""
    server = PushServer(port=0, host="")
    server.start()
    term = PushTerminal("SIM0000000001", "http://127.0.0.1:1")
    term._update("user", {"pin": "10", "name": "Old"})
    sim = WebSimulator(password=GOOD, push=term, restart_seconds=0.5)
    sim.start()
    old = (web.WEB_SCHEME, web.WEB_PORT)
    web.WEB_SCHEME, web.WEB_PORT = "http", sim.port
    try:
        with web.TerminalWeb("127.0.0.1", password=GOOD) as session:
            session.set_device_type()
        web.wait_web("127.0.0.1", timeout=10)
        assert not term.tables["user"]                   # wiped
        assert term._thread is None or not term._thread.is_alive()   # no server yet: no call
        with web.TerminalWeb("127.0.0.1", password=GOOD) as session:
            assert session.device_info().is_ac_push
            session.set_server("127.0.0.1", server.port)
        dev = ZKPush("SIM0000000001", server, timeout=5)
        dev.connect(timeout=5)
        assert dev.host == "127.0.0.1"
        with web.TerminalWeb("127.0.0.1", password=GOOD) as session:
            session.set_network(web.WebNetwork(False, "127.0.0.3", "255.0.0.0"))
        end = time.monotonic() + 5
        while dev.host != "127.0.0.3" and time.monotonic() < end:
            time.sleep(0.1)
        assert dev.host == "127.0.0.3"
        dev.disconnect()
    finally:
        web.WEB_SCHEME, web.WEB_PORT = old
        term.stop()
        sim.stop()
        server.stop()
