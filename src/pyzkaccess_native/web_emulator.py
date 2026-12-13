"""A simulated terminal web page (F34 Lite, firmware ZMM501), for tests without hardware.

It serves the pages and forms :mod:`pyzkaccess_native.web` uses, over plain HTTP, with the
traps of the real page: two failed logins lock it for a while, the device type and the
fingerprint algorithm wipe the terminal and restart it (the page stops answering for
``restart_seconds``), the password rules are checked. Linked to a
:class:`~pyzkaccess_native.push_emulator.PushTerminal` it drives it: the PUSH terminal only
calls its server once the page is in A&C PUSH mode with a server address, a wipe empties
its tables, a new static address becomes the address its requests leave from.

    sim = WebSimulator(serial="SIM0000000001", push=terminal)
    sim.start()
    web.WEB_SCHEME, web.WEB_PORT = "http", sim.port
"""
from __future__ import annotations

import html
import secrets
import socket
import socketserver
import threading
import time
import urllib.parse
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any, Dict, List, Optional

from . import web as zkweb


class _Server(ThreadingHTTPServer):
    """Listens at once (no name lookup) and ends its connections when it stops, like a
    terminal that reboots."""
    allow_reuse_address = True
    daemon_threads = True

    def __init__(self, *args: Any, **kwargs: Any) -> None:
        self.connections: set = set()
        super().__init__(*args, **kwargs)

    def server_bind(self) -> None:
        # HTTPServer.server_bind() looks its own name up (getfqdn), which can take seconds
        # on some machines (macOS runners): a terminal is back as soon as it listens.
        socketserver.TCPServer.server_bind(self)
        self.server_name, self.server_port = "localhost", self.server_address[1]

    def process_request(self, request: Any, client_address: Any) -> None:
        self.connections.add(request)
        super().process_request(request, client_address)

    def shutdown_request(self, request: Any) -> None:
        self.connections.discard(request)
        super().shutdown_request(request)

    def drop_connections(self) -> None:
        """End the kept-alive connections: reading stops, so a response being sent still
        goes out whole, then each handler closes its connection by itself."""
        for conn in list(self.connections):
            try:
                conn.shutdown(socket.SHUT_RD)
            except OSError:
                pass


def _select(name: str, choices: Dict[str, str], current: str) -> str:
    opts = "".join(f"<option value={v} {'selected' if v == current else ''}>{html.escape(label)}"
                   for v, label in choices.items())
    return f'<select name="{name}" id="{name}">{opts}</select>'


def _input(name: str, value: str, kind: str = "text") -> str:
    return f'<input type="{kind}" name="{name}" value="{html.escape(value, quote=True)}">'


class WebSimulator:
    def __init__(self, serial: str = "SIM0000000001", password: str = zkweb.FACTORY_PASSWORD,
                 protocol: int = zkweb.PROTOCOL_BEST, push: Any = None, port: int = 0,
                 restart_seconds: float = 1.0, lock_seconds: float = 120.0,
                 change_required: bool = False):
        self.serial = serial
        self.user = zkweb.DEFAULT_USER
        self.password = password
        #: like a terminal fresh from factory: logs in once, then blocks every page but the
        #: password-change one until a new password is set
        self.change_required = change_required
        self.protocol = protocol
        self.device = zkweb.DEVICE_AC_PUSH
        self.server = ""
        self.server_port = 0
        self.network = zkweb.WebNetwork(False, "127.0.0.1", "255.0.0.0", "0.0.0.0", "0.0.0.0")
        self.finger = zkweb.FingerSettings(15, 35, 0, 3, 13, 3)
        self.door: Dict[str, str] = {"DRIVERTIME": "5", "DECTORTIME": "10", "TYPE": "2", "Door1VerifyType": "0",
                                     "Door1ValidTZ": "1", "AuxInOption": "1", "host": "1", "slave": "0"}
        self.push = push
        self.restart_seconds = restart_seconds
        self.lock_seconds = lock_seconds
        #: actions received, in order ("login", "device_type", "server", "network"...)
        self.calls: List[tuple] = []
        self.failures = 0
        self.locked_until = 0.0
        self.sessions: Dict[str, str] = {}      # cookie -> hash
        self.port = port or self._free_port()
        self._httpd: Optional[ThreadingHTTPServer] = None
        self._lock = threading.Lock()

    @staticmethod
    def _free_port() -> int:
        with socket.socket() as s:
            s.bind(("127.0.0.1", 0))
            return s.getsockname()[1]

    # ------------------------------------------------------------- lifecycle
    def start(self) -> None:
        sim = self

        class Handler(_Handler):
            simulator = sim
        self._httpd = _Server(("", self.port), Handler)
        threading.Thread(target=self._httpd.serve_forever, name="websim", daemon=True).start()
        self._sync_push()

    def stop(self) -> None:
        if self._httpd:
            self._httpd.shutdown()
            self._httpd.server_close()
            self._httpd.drop_connections()
            self._httpd = None

    def restart(self) -> None:
        """The terminal restarts: sessions end, the page is gone for ``restart_seconds``."""
        self.sessions.clear()

        def later() -> None:
            if self.push is not None:
                self.push.stop()
            self.stop()
            time.sleep(self.restart_seconds)
            for _ in range(50):      # the port can stay busy a moment after close (macOS)
                try:
                    self.start()
                    return
                except OSError:
                    time.sleep(0.2)
        threading.Thread(target=later, daemon=True).start()

    def _sync_push(self) -> None:
        """The PUSH terminal calls its server only in A&C PUSH mode with an address."""
        term = self.push
        if term is None:
            return
        term.registry["~ZKFPVersion"] = str(self.finger.algorithm)
        term.options["Door1SensorType"] = self.door["TYPE"]
        if self.network.ip.startswith("127.") and self.network.ip != "127.0.0.1":
            term.source_ip = self.network.ip
        wanted = self.protocol == zkweb.PROTOCOL_PUSH and self.device == zkweb.DEVICE_AC_PUSH and self.server
        if wanted:
            term.base = f"http://{self.server}:{self.server_port}"
            if term._thread is None or not term._thread.is_alive():
                term.start()
        elif term._thread is not None and term._thread.is_alive():
            term.stop()

    def _wipe(self) -> None:
        if self.push is not None:
            for rows in self.push.tables.values():
                rows.clear()

    # ----------------------------------------------------------------- pages
    def page(self, name: str, session_hash: str) -> Optional[str]:
        h = _input("hash", session_hash, "hidden")
        if name == "deviceinfo.html":
            algo = f"ZKFinger VX{self.finger.algorithm}.0"
            return (f"<html><body><table><tr><td>Device Name</td><td>F34 Lite</td></tr>"
                    f"<tr><td>Serial Number</td><td>{self.serial}</td></tr>"
                    f"<tr><td>MAC Address</td><td>00:17:61:00:00:01</td></tr>"
                    f"<tr><td>Fingerprint Algorithm</td><td>{algo}</td></tr>"
                    f"<tr><td>Platform</td><td>ZMM501_TFT</td></tr></table></body></html>")
        if name == "pc_devicetype.html":
            return (f"<form action='/action/PCSysset?act=7' method=post>"
                    f"{_select('protocol', {'1': 'PUSH', '2': 'BEST'}, str(self.protocol))}"
                    f"{_select('device', {'0': 'T&A PUSH', '1': 'A&C PUSH'}, str(self.device))}{h}</form>")
        if name == "cloud.html":
            if self.protocol != zkweb.PROTOCOL_PUSH:
                return None
            return (f"<form action='/action/deviceset?act=3' method=post>{_input('cloudserver', self.server)}"
                    f"{_input('cloudport', str(self.server_port))}{_input('proxyserverip', '0.0.0.0')}"
                    f"{_input('proxyserverport', '0')}{h}</form>")
        if name == "common.html":
            n = self.network
            return (f'<script>var netdhcp = "{1 if n.dhcp else 0}";</script>'
                    f"<form id=myform action='/action/deviceset?act=1' method=post>"
                    f'<input type="checkbox" name="netdhcp" value=0 >'
                    f"<input type=hidden value=0 name=dhcphidden checked>"
                    f"{_input('ipaddress', n.ip)}{_input('subnet', n.netmask)}{_input('geteway', n.gateway)}"
                    f"{_input('DNS', n.dns)}{h}</form>")
        if name == "pc_fingerset.html":
            f = self.finger
            return (f"<form action='/action/PCSysset?act=2' method=post>"
                    f"{_input('VThreshold', str(f.threshold_1to1))}{_input('MThreshold', str(f.threshold_1ton))}"
                    f"{_select('FingerSensitivity', {'0': 'low', '1': 'medium', '2': 'high'}, str(f.sensitivity))}"
                    f"{_input('FPRetry', str(f.retries))}"
                    f"{_select('ZKFPVersion', {'10': '10', '13': '13'}, str(f.algorithm))}"
                    f"{_select('FpSelect', {'0': 'e', '1': 'm', '2': 'a', '3': 'n'}, str(f.image))}{h}</form>")
        if name == "pc_doormngset.html":
            fields = "".join(_input(k, v) for k, v in self.door.items() if k != "TYPE")
            return (f"<form action='/action/PCSysset?act=4' method=post>{fields}"
                    f"{_select('TYPE', {'0': 'none', '1': 'NO', '2': 'NC'}, self.door['TYPE'])}{h}</form>")
        if name == "chgpwd.html":
            return (f"<form action='/action/changepwd' method=post>{_input('oldpassword', '', 'password')}"
                    f"{_input('adminpwd', '', 'password')}{_input('readminpwd', '', 'password')}{h}</form>")
        return None

    def action(self, path: str, form: Dict[str, str]) -> str:
        ok, failed = "<script>alert('Cambio correcto!')</script>", "<script>alert('Cambio fallido!')</script>"
        if path == "/action/PCSysset" and form.get("_act") == "7":
            self.calls.append(("device_type", form.get("protocol"), form.get("device")))
            self.protocol = int(form["protocol"])
            if "device" in form:
                self.device = int(form["device"])
            self._wipe()
            self.server = "" if self.protocol != zkweb.PROTOCOL_PUSH else self.server
            self.restart()
            return ok
        if path == "/action/deviceset" and form.get("_act") == "3":
            self.calls.append(("server", form["cloudserver"], int(form["cloudport"])))
            self.server, self.server_port = form["cloudserver"], int(form["cloudport"])
            self._sync_push()
            return ok
        if path == "/action/deviceset" and form.get("_act") == "1":
            dhcp = "netdhcp" in form
            self.calls.append(("network", dhcp, form["ipaddress"]))
            self.network = zkweb.WebNetwork(dhcp, form["ipaddress"], form["subnet"], form["geteway"], form["DNS"])
            self.sessions.clear()
            self._sync_push()
            return ok
        if path == "/action/PCSysset" and form.get("_act") == "2":
            new = zkweb.FingerSettings(int(form["VThreshold"]), int(form["MThreshold"]),
                                       int(form["FingerSensitivity"]), int(form["FPRetry"]),
                                       int(form["ZKFPVersion"]), int(form["FpSelect"]))
            self.calls.append(("finger", new))
            wipes = new.algorithm != self.finger.algorithm
            self.finger = new
            if wipes:
                self._wipe()
                self._sync_push()
                self.restart()
            return ok
        if path == "/action/PCSysset" and form.get("_act") == "4":
            missing = [k for k in self.door if k not in form]
            if missing:
                return failed               # the real page needs the whole form back
            self.calls.append(("door", form["TYPE"]))
            self.door = {k: form[k] for k in self.door}
            self._sync_push()
            return ok
        if path == "/action/changepwd":
            new = form.get("adminpwd", "")
            if (form.get("oldpassword") != self.password or new != form.get("readminpwd")
                    or not self._password_ok(new)):
                self.calls.append(("password", False))
                return failed
            self.calls.append(("password", True))
            self.password = new
            self.change_required = False     # the terminal is usable again
            return ok
        return failed


    @staticmethod
    def _password_ok(new: str) -> bool:
        """What the real terminal was seen to do: 15 characters or more and ``-`` refused,
        upper case, lower case, digit and special character required."""
        return (8 <= len(new) <= 14 and "-" not in new and any(c.isupper() for c in new)
                and any(c.islower() for c in new) and any(c.isdigit() for c in new)
                and any(not c.isalnum() for c in new))


class _Handler(BaseHTTPRequestHandler):
    simulator: WebSimulator
    protocol_version = "HTTP/1.0"

    def log_message(self, *args) -> None:  # quiet
        pass

    def _send(self, code: int, body: str = "", headers: Optional[Dict[str, str]] = None) -> None:
        data = body.encode()
        self.send_response(code)
        for k, v in (headers or {}).items():
            self.send_header(k, v)
        self.send_header("Content-Type", "text/html")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def _session(self) -> Optional[str]:
        cookie = self.headers.get("Cookie", "")
        for part in cookie.split(";"):
            k, _, v = part.strip().partition("=")
            if k == "-webcomm-session-" and v in self.simulator.sessions:
                return v
        return None

    def do_GET(self) -> None:
        sim = self.simulator
        path = urllib.parse.urlsplit(self.path).path
        if path in ("/", "/login.html"):
            return self._send(200, f"<html><head><title>{zkweb.WEB_TITLE}</title></head><body>"
                                   f"<form action='/action/login' method=post></form></body></html>")
        sid = self._session()
        if path == "/action/logout":
            sim.sessions.pop(sid or "", None)
            return self._send(302, "", {"Location": "/login.html"})
        if sid is None:
            return self._send(302, "", {"Location": "/login.html"})
        if sim.change_required and path.lstrip("/") not in ("start.html", "chgpwd.html"):
            # a terminal that insists on a new password bounces every other page to login
            return self._send(302, "", {"Location": "/login.html"})
        page = sim.page(path.lstrip("/"), sim.sessions[sid])
        if page is None:
            return self._send(404, "not found")
        return self._send(200, page)

    def do_POST(self) -> None:
        sim = self.simulator
        parts = urllib.parse.urlsplit(self.path)
        length = int(self.headers.get("Content-Length") or 0)
        form = dict(urllib.parse.parse_qsl(self.rfile.read(length).decode(), keep_blank_values=True))
        if parts.path == "/action/login":
            with sim._lock:
                if time.monotonic() < sim.locked_until:
                    return self._send(200, "<html><body>Acceso bloqueado, espere</body></html>")
                if form.get("username") == sim.user and form.get("password") == sim.password:
                    sim.failures = 0
                    sid = secrets.token_hex(8)
                    sim.sessions[sid] = secrets.token_hex(32)
                    sim.calls.append(("login",))
                    return self._send(302, "", {"Location": "/start.html",
                                                "Set-Cookie": f"-webcomm-session-={sid}; path=/"})
                sim.failures += 1
                if sim.failures >= 2:
                    sim.locked_until = time.monotonic() + sim.lock_seconds
                    sim.failures = 0
                return self._send(302, "", {"Location": "/login.html"})
        sid = self._session()
        if sid is None:
            return self._send(302, "", {"Location": "/login.html"})
        if form.get("hash") != sim.sessions[sid]:
            return self._send(200, "<script>alert('Error')</script>")
        query = dict(urllib.parse.parse_qsl(parts.query))
        form["_act"] = query.get("act", "")
        return self._send(200, sim.action(parts.path, form))
