"""ZKTeco A&C PUSH ("Security PUSH", ADMS) terminals: server and client.

In PUSH mode the terminal is the HTTP client: it polls a server every second or so,
uploads events and table changes, and fetches commands queued for it. See
``docs/PROTOCOL_PUSH.md``.

:class:`PushServer` is that server (plain HTTP and TLS on the same port, one thread per
connection). :class:`ZKPush` is a client object with the same interface as
:class:`~pyzkaccess_native.client.ZKAccess`: code written for PullSDK devices (users,
templates, authorizations, backups) works unchanged with a PUSH terminal. Its calls block
until the terminal has fetched the command and posted the answer (about one polling
interval).

Example::

    server = PushServer(port=8088, certfile="cert.pem", keyfile="key.pem")
    server.start()
    dev = ZKPush("SERIAL", server)
    dev.connect(timeout=30)          # waits for the terminal's first poll
    print(dev.info().device_name, [u.name for u in dev.get_users()])
"""
from __future__ import annotations

import base64
import contextlib
import binascii
import hashlib
import logging
import re
import socket
import ssl
import threading
import time
from collections import deque
from dataclasses import dataclass, field
from datetime import datetime, timezone
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any, Callable, Deque, Dict, Iterable, Iterator, List, Mapping, Optional, Sequence, Tuple
from urllib.parse import parse_qs, urlsplit

from . import codec, redact
from .client import INFO_PARAMS, ControlOperation, DeviceInfo, DoorSettings, ZKAccess, _int_or_none
from .codec import Field, Row, Table
from .errors import DeviceError, ProtocolError, SafetyError, ZKConnectionError
from .models import Template, User
from .events import AccessEvent, DoorStatus, RTLogRecord, _enum, EventType, VerifyMode, InOutState, DoorSensor

_LOG = logging.getLogger(__name__)

DEFAULT_PUSH_PORT = 8088
#: Seconds between two polls asked from the terminal (``RequestDelay``).
DEFAULT_REQUEST_DELAY = 1
#: A terminal that has not polled for this long is considered offline.
OFFLINE_AFTER = 30.0
#: Default time to wait for the answer to one command.
DEFAULT_COMMAND_TIMEOUT = 30.0
#: Commands delivered in one answer to ``getrequest``.
MAX_COMMANDS_PER_POLL = 40
#: Real-time records kept while nobody calls :meth:`ZKPush.poll`.
MAX_BUFFERED_RECORDS = 1000
#: Fingerprint lines uploaded by the terminal kept until taken.
MAX_UPLOADED_LINES = 50

# ---------------------------------------------------------------------- tables
#: Tables as seen by callers (PullSDK names and field names), and the name the
#: terminal uses for each field (``None``: not sent to the terminal).
_TABLES: Dict[str, List[Tuple[str, str, Optional[str]]]] = {
    "user": [("UID", "i", None), ("CardNo", "i", "CardNo"), ("Pin", "i", "Pin"),
             ("Password", "s", "Password"), ("Group", "i", "Group"), ("StartTime", "i", "StartTime"),
             ("EndTime", "i", "EndTime"), ("Name", "s", "Name"), ("Privilege", "i", "Privilege"),
             ("Disable", "i", "Disable"), ("Verify", "i", "Verify")],
    "userauthorize": [("Pin", "i", "Pin"), ("AuthorizeTimezoneId", "i", "AuthorizeTimezoneId"),
                      ("AuthorizeDoorId", "i", "AuthorizeDoorId"), ("DevID", "i", "DevID")],
    # Templates of every algorithm are shown as "templatev10" rows. They have no
    # internal slot (UID) on PUSH terminals: templates are bound to the UserID.
    "templatev10": [("Size", "i", None), ("Pin", "i", "Pin"), ("FingerID", "i", "FingerID"),
                    ("Valid", "i", "Valid"), ("Template", "B", "Template")],
    "timezone": [("TimezoneId", "i", "TimezoneId")] + [
        (f"{day}Time{n}", "i", f"{day}Time{n}")
        for day in ("Sun", "Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Hol1", "Hol2", "Hol3") for n in (1, 2, 3)],
    "transaction": [("Cardno", "i", "Cardno"), ("Pin", "i", "Pin"), ("Verified", "i", "Verified"),
                    ("DoorID", "i", "DoorID"), ("EventType", "i", "EventType"),
                    ("InOutState", "i", "InOutState"), ("Time_second", "i", "Time_second")],
}
#: how long rows announced by a DATA QUERY answer may arrive after it
LATE_ROWS_SECONDS = 5.0

#: Tables some terminals refuse: dropped from :meth:`ZKPush.tables` when refused.
OPTIONAL_TABLES = ("timezone",)

#: Fields of the ``biodata`` table (unified templates, algorithms above 10).
_BIODATA_KEYS = ("Pin", "No", "Index", "Valid", "Duress", "Type", "MajorVer", "MinorVer", "Format", "Tmp")
BIODATA_FINGERPRINT = 1

#: Events of a terminal that merges event codes (``SimpleEventType=1``): the code a
#: PullSDK device would give, chosen from the verification mode.
_GRANTED_MERGED = {0, 3, 14, 15, 17, 203}
_UNKNOWN_MERGED = {27, 30, 34}


def _clean(value: Any) -> str:
    """A value as sent in a command: tabs and line breaks would split the record."""
    return str(value).replace("\t", " ").replace("\r", " ").replace("\n", " ")


def normalize_event(code: int, verify: int, simple: bool) -> int:
    """PullSDK event code for an event of a terminal that merges codes (``simple``):
    a granted access becomes 14 (fingerprint) or 0, an unknown credential 34
    (fingerprint), 30 (password) or 27 (card)."""
    if not simple:
        return code
    if code in _GRANTED_MERGED:
        return 14 if verify == VerifyMode.FINGERPRINT else 0
    if code in _UNKNOWN_MERGED:
        return {VerifyMode.FINGERPRINT: 34, VerifyMode.PASSWORD: 30}.get(verify, 27)
    return code


def parse_kv_line(line: str, sep: str = "\t") -> Dict[str, str]:
    out: Dict[str, str] = {}
    for part in line.split(sep):
        if "=" in part:
            k, v = part.split("=", 1)
            out[k.strip()] = v
    return out


def _push_time(text: str) -> Optional[datetime]:
    try:
        return datetime.strptime(text.strip(), "%Y-%m-%d %H:%M:%S")
    except (ValueError, AttributeError):
        return None


# --------------------------------------------------------------------- commands
_SECRET_FIELDS = re.compile(r"(?i)\b(cardno|card|password|pwd|passwd|tmp|template|comkey)=([^\t\r\n&,]*)")


def _mask_upload(text: str) -> str:
    """Card numbers, codes and templates hidden (debug log of uploads)."""
    return _SECRET_FIELDS.sub(lambda m: f"{m[1]}=<{len(m[2])} chars>" if m[2] else m[0], text)


@dataclass
class _Command:
    id: int
    text: str
    done: threading.Event = field(default_factory=threading.Event)
    sent: bool = False
    result: Optional[int] = None
    #: the terminal was detached before answering
    aborted: bool = False
    #: rows posted to /iclock/querydata for this command (raw lines)
    lines: List[str] = field(default_factory=list)


class PushChannel:
    """State shared by the server and one :class:`ZKPush`: what the terminal sent, and
    the commands waiting for it. All methods are thread-safe."""

    def __init__(self, serial: str):
        self.serial = serial
        self.ip: Optional[str] = None
        self.last_seen: Optional[float] = None
        self.registry: Dict[str, str] = {}
        self.options: Dict[str, str] = {}
        self.push_version: Optional[str] = None
        self._lock = threading.Lock()
        self._queue: Deque[_Command] = deque()
        self._waiting: Dict[int, _Command] = {}
        #: commands answered recently: rows the terminal posts after its answer still count
        self._recent: Deque[_Command] = deque(maxlen=16)
        self._records: Deque[RTLogRecord] = deque(maxlen=MAX_BUFFERED_RECORDS)
        self.status_line: Optional[str] = None
        #: set when the terminal uploads table changes (enrolment at the keypad...)
        self.changed = threading.Event()
        #: polls seen (monotonic times), to measure the polling interval
        self._polls: Deque[float] = deque(maxlen=8)
        self.on_activity: Optional[Callable[[str], None]] = None
        #: set by :meth:`abort` (terminal detached)
        self.closed = False
        #: lines of fingerprint tables uploaded by the terminal (enrolment at the keypad),
        #: read with :meth:`ZKPush.take_uploaded_templates`
        self._uploads: Deque[str] = deque(maxlen=MAX_UPLOADED_LINES)

    # -- terminal side (called by the server)
    def seen(self, ip: str) -> None:
        self.ip = ip
        self.last_seen = time.monotonic()

    def next_commands(self) -> List[_Command]:
        with self._lock:
            self._polls.append(time.monotonic())
            out = []
            while self._queue and len(out) < MAX_COMMANDS_PER_POLL:
                cmd = self._queue.popleft()
                cmd.sent = True
                self._waiting[cmd.id] = cmd
                out.append(cmd)
            return out

    def query_data(self, cmd_id: int, lines: List[str]) -> None:
        with self._lock:
            cmd = self._waiting.get(cmd_id) or next((c for c in self._recent if c.id == cmd_id), None)
            if cmd is not None:
                cmd.lines.extend(lines)

    def command_result(self, cmd_id: int, value: int) -> None:
        with self._lock:
            cmd = self._waiting.pop(cmd_id, None)
            if cmd is not None:
                self._recent.append(cmd)
        if cmd is not None:
            cmd.result = value
            cmd.done.set()

    def add_record(self, rec: RTLogRecord) -> None:
        with self._lock:
            self._records.append(rec)
        if self.on_activity:
            self.on_activity("event")

    def uploaded(self, lines: Iterable[str]) -> None:
        with self._lock:
            self._uploads.extend(l for l in lines if l.strip())

    def take_uploads(self, keep: Callable[[str], bool]) -> List[str]:
        """Remove and return the uploaded lines for which ``keep`` is true."""
        with self._lock:
            out = [l for l in self._uploads if keep(l)]
            rest = [l for l in self._uploads if not keep(l)]
            self._uploads.clear()
            self._uploads.extend(rest)
            return out

    def table_changed(self, table: str) -> None:
        self.changed.set()
        if self.on_activity:
            self.on_activity(table)

    # -- client side
    def submit(self, cmd: _Command) -> None:
        with self._lock:
            if self.closed:
                cmd.aborted = True
                cmd.done.set()
                return
            self._queue.append(cmd)

    def abort(self) -> None:
        """The terminal is no longer served: whoever waits for an answer stops at once."""
        with self._lock:
            self.closed = True
            pending = list(self._queue) + list(self._waiting.values())
            self._queue.clear()
            self._waiting.clear()
        for cmd in pending:
            cmd.aborted = True
            cmd.done.set()

    def cancel(self, cmd: _Command) -> None:
        with self._lock:
            try:
                self._queue.remove(cmd)
            except ValueError:
                pass
            self._waiting.pop(cmd.id, None)

    def take_records(self) -> List[RTLogRecord]:
        with self._lock:
            out = list(self._records)
            self._records.clear()
            return out

    def poll_interval(self) -> Optional[float]:
        with self._lock:
            polls = list(self._polls)
        if len(polls) < 2:
            return None
        gaps = sorted(b - a for a, b in zip(polls, polls[1:]))
        return gaps[len(gaps) // 2]


# ----------------------------------------------------------------------- server
@dataclass
class SeenTerminal:
    """A terminal that contacted the server (configured or not)."""

    serial: str
    ip: str
    device_type: Optional[str]
    device_name: Optional[str]
    firmware: Optional[str]
    last_seen: float


class PushServer:
    """HTTP server for PUSH terminals. Plain HTTP and TLS are told apart by the first
    byte of each connection, so one port serves both (the F34 Lite uses TLS by default).

    Only terminals registered with :meth:`attach` (by serial number) get commands and
    have their data kept; the others are listed in :attr:`seen` (discovery) and get
    a bare ``OK``.
    """

    def __init__(self, port: int = DEFAULT_PUSH_PORT, host: str = "0.0.0.0",
                 certfile: Optional[str] = None, keyfile: Optional[str] = None,
                 request_delay: int = DEFAULT_REQUEST_DELAY, server_name: str = "pyzkaccess-native"):
        self.port = port
        self.host = host
        self.request_delay = request_delay
        self.server_name = server_name
        self._ssl: Optional[ssl.SSLContext] = None
        if certfile:
            ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
            ctx.load_cert_chain(certfile, keyfile)
            self._ssl = ctx
        self._channels: Dict[str, PushChannel] = {}
        self.seen: Dict[str, SeenTerminal] = {}
        self._lock = threading.Lock()
        self._httpd: Optional[_DualServer] = None
        self._thread: Optional[threading.Thread] = None
        self._next_id = int(time.time()) % 100000 * 10
        #: called with a :class:`SeenTerminal` when an unknown terminal shows up
        self.on_new_terminal: Optional[Callable[[SeenTerminal], None]] = None

    # -- lifecycle
    def start(self) -> None:
        if self._httpd is not None:
            return
        self._httpd = _DualServer((self.host, self.port), _Handler, self)
        self.port = self._httpd.server_address[1]
        self._thread = threading.Thread(target=self._httpd.serve_forever, name=f"zkpush:{self.port}", daemon=True)
        self._thread.start()
        _LOG.info("PUSH server listening on port %s (%s)", self.port, "HTTP + TLS" if self._ssl else "HTTP")

    def stop(self) -> None:
        if self._httpd is None:
            return
        self._httpd.shutdown()
        self._httpd.server_close()
        self._httpd = None
        self._thread = None

    @property
    def running(self) -> bool:
        return self._httpd is not None

    # -- terminals
    def attach(self, serial: str) -> PushChannel:
        with self._lock:
            ch = self._channels.get(serial)
            if ch is None:
                ch = self._channels[serial] = PushChannel(serial)
            return ch

    def detach(self, serial: str) -> None:
        with self._lock:
            ch = self._channels.pop(serial, None)
        if ch is not None:
            ch.abort()

    def channel(self, serial: str) -> Optional[PushChannel]:
        with self._lock:
            return self._channels.get(serial)

    def new_command_id(self) -> int:
        with self._lock:
            self._next_id += 1
            return self._next_id

    def _registry_code(self, serial: str) -> str:
        return hashlib.sha256(f"{self.server_name}:{serial}".encode()).hexdigest()[:16]

    def config_block(self, serial: str, registered: bool = True) -> str:
        lines = []
        if registered:
            lines += ["registry=ok", f"RegistryCode={self._registry_code(serial)}"]
        lines += [
            "ServerVersion=3.1.2", f"ServerName={self.server_name}",
            # 3.0.1: no proprietary encryption of the exchanges (TLS still applies)
            "PushProtVer=3.0.1", "ErrorDelay=10", f"RequestDelay={self.request_delay}",
            "TransTimes=00:00;14:05", "TransInterval=1", "TransTables=User Transaction",
            "Realtime=1", f"SessionID={self._registry_code(serial + ':s')}", "TimeoutSec=10",
        ]
        return "\n".join(lines) + "\n"

    def note_seen(self, serial: str, ip: str, info: Mapping[str, str]) -> None:
        with self._lock:
            known = self.seen.get(serial)
            new = known is None
            self.seen[serial] = SeenTerminal(
                serial, ip, info.get("DeviceType") or (known.device_type if known else None),
                info.get("~DeviceName") or (known.device_name if known else None),
                info.get("FirmVer") or (known.firmware if known else None), time.monotonic())
            entry = self.seen[serial]
        if new and serial not in self._channels and self.on_new_terminal:
            try:
                self.on_new_terminal(entry)
            except Exception:  # noqa: BLE001 - a callback must not break the server
                _LOG.exception("on_new_terminal callback failed")


class _DualServer(ThreadingHTTPServer):
    daemon_threads = True
    allow_reuse_address = True

    def __init__(self, addr, handler, push: PushServer):
        self.push = push
        super().__init__(addr, handler)

    def get_request(self):
        sock, addr = super().get_request()
        ctx = self.push._ssl
        if ctx is None:
            return sock, addr
        sock.settimeout(10)
        try:
            first = sock.recv(1, socket.MSG_PEEK)
        except OSError:
            first = b""
        if first == b"\x16":
            try:
                sock = ctx.wrap_socket(sock, server_side=True)
            except (ssl.SSLError, OSError) as ex:
                _LOG.debug("%s: TLS handshake failed: %s", addr[0], ex)
                sock.close()
                raise OSError("TLS handshake failed") from ex
        return sock, addr

    def handle_error(self, request, client_address):
        _LOG.debug("PUSH server: error with %s", client_address[0], exc_info=True)


class _Handler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"
    server: _DualServer

    def version_string(self) -> str:
        return self.server.push.server_name

    def log_message(self, fmt, *args) -> None:  # noqa: D401 - silence the default stderr log
        return

    def _reply(self, text: str, status: int = 200) -> None:
        data = text.encode("utf-8")
        self.send_response(status)            # also sends Date (GMT): the terminal sets its clock from it
        self.send_header("Content-Type", "text/plain;charset=UTF-8")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def _handle(self) -> None:
        length = int(self.headers.get("Content-Length") or 0)
        body = self.rfile.read(length).decode("utf-8", "replace") if length > 0 else ""
        url = urlsplit(self.path)
        q = {k: v[0] for k, v in parse_qs(url.query, keep_blank_values=True).items()}
        serial = q.get("SN", "")
        push = self.server.push
        ip = self.client_address[0]
        ch = push.channel(serial) if serial else None
        if _LOG.isEnabledFor(logging.DEBUG) and url.path not in ("/iclock/getrequest", "/iclock/devicecmd"):
            # everything else the terminal sends (events, states, uploads), for protocol work
            _LOG.debug("%s: %s %s?%s %s", serial or ip, self.command, url.path, _mask_upload(url.query),
                       _mask_upload(body)[:400])
        try:
            reply = self._route(push, ch, serial, ip, url.path, q, body)
        except Exception:  # noqa: BLE001 - never leave the terminal without an answer
            _LOG.exception("%s: cannot handle %s %s", serial or ip, self.command, url.path)
            reply = "OK"
        self._reply(reply)

    def _route(self, push: PushServer, ch: Optional[PushChannel], serial: str, ip: str, path: str,
               q: Dict[str, str], body: str) -> str:
        if path == "/iclock/registry":
            info = parse_kv_line(body.strip(), ",")
            push.note_seen(serial, ip, info)
            if ch is not None:
                ch.seen(ip)
                ch.registry.update(info)
            return f"RegistryCode={push._registry_code(serial)}\n"
        if path == "/iclock/cdata" and self.command == "GET":
            push.note_seen(serial, ip, q)
            if ch is None:
                return "OK"
            ch.seen(ip)
            ch.push_version = q.get("pushver") or ch.push_version
            return push.config_block(serial)
        if path == "/iclock/push":
            return push.config_block(serial, registered=False) if ch is not None else "OK"
        if ch is None:
            if serial:
                push.note_seen(serial, ip, {})
            return "OK"
        ch.seen(ip)
        if path == "/iclock/getrequest":
            cmds = ch.next_commands()
            if not cmds:
                return "OK"
            for c in cmds:
                _LOG.debug("%s: >> C:%s:%s", serial, c.id, redact.push_command(c.text))
            return "".join(f"C:{c.id}:{c.text}\n" for c in cmds)
        if path == "/iclock/devicecmd":
            for line in body.splitlines():
                kv = dict(p.split("=", 1) for p in line.strip().split("&") if "=" in p)
                if "ID" in kv:
                    try:
                        value = int(kv.get("Return", kv.get("return", "0")))
                        cid = int(kv["ID"])
                    except ValueError:
                        continue
                    _LOG.debug("%s: << ID=%s Return=%s %s", serial, cid, value, kv.get("CMD", ""))
                    ch.command_result(cid, value)
            return "OK"
        if path == "/iclock/querydata":
            lines = [l for l in body.splitlines() if l.strip()]
            try:
                ch.query_data(int(q.get("cmdid", "-1")), lines)
            except ValueError:
                pass
            return f"{q.get('tablename', '')}={q.get('count', len(lines))}"
        if path == "/iclock/cdata" and self.command == "POST":
            table = q.get("table", "")
            if table == "rtlog":
                for line in body.splitlines():
                    if line.strip():
                        rec = _parse_rtlog_line(ch, line)
                        if rec is not None:
                            ch.add_record(rec)
            elif table == "rtstate":
                for line in body.splitlines():
                    if line.strip():
                        ch.status_line = line
                        rec = _parse_rtstate_line(ch, line)
                        if rec is not None:
                            ch.add_record(rec)
            elif table == "options":
                ch.options.update(parse_kv_line(body.strip(), ","))
            elif table == "tabledata":
                name = q.get("tablename", "")
                if name in ("templatev10", "biodata"):
                    ch.uploaded(body.splitlines())
                ch.table_changed(name)
                return f"{name}={q.get('count', '0')}"
            return "OK"
        if path == "/iclock/rtdata" and q.get("type") == "time":
            now = datetime.now(timezone.utc).replace(tzinfo=None)
            offset = datetime.now().astimezone().utcoffset()
            minutes = int(offset.total_seconds() // 60) if offset else 0
            sign = "+" if minutes >= 0 else "-"
            return (f"DateTime={codec.encode_datetime(now)},"
                    f"ServerTZ={sign}{abs(minutes) // 60:02d}{abs(minutes) % 60:02d}")
        return "OK"

    do_GET = _handle
    do_POST = _handle


def _simple_events(ch: PushChannel) -> bool:
    return ch.registry.get("SimpleEventType", "0") == "1"


def _parse_rtlog_line(ch: PushChannel, line: str) -> Optional[AccessEvent]:
    kv = parse_kv_line(line)
    try:
        raw_code = int(kv.get("event", ""))
    except ValueError:
        return None
    verify = _int_or_none(kv.get("verifytype")) or 0
    pin = kv.get("pin", "0")
    code = normalize_event(raw_code, verify, _simple_events(ch))
    return AccessEvent(
        event=_enum(EventType, code),
        user_id=int(pin) if pin.isdigit() else 0,
        card=_int_or_none(kv.get("cardno")) or 0,
        door=_int_or_none(kv.get("eventaddr")) or 1,
        verify_mode=_enum(VerifyMode, verify),
        # PUSH terminals report the verification result here (0 granted, 1 refused): not a direction
        in_out=InOutState.ENTRY,
        time=_push_time(kv.get("time", "")),
        raw=line.encode("utf-8"),
    )


def _parse_rtstate_line(ch: PushChannel, line: str) -> Optional[DoorStatus]:
    kv = parse_kv_line(line)
    doors = _int_or_none(ch.registry.get("LockCount")) or 1
    try:
        sensors = bytes.fromhex(kv.get("sensor", "") or "00")
        alarms = bytes.fromhex(kv.get("alarm", "") or "00")
    except ValueError:
        return None
    sensors = (sensors + bytes(doors))[:doors]
    alarms = (alarms + bytes(doors))[:doors]
    return DoorStatus(alarms=alarms, sensors=[_enum(DoorSensor, s) for s in sensors],
                      time=_push_time(kv.get("time", "")), raw=line.encode("utf-8"))


# ----------------------------------------------------------------------- client
class ZKPush(ZKAccess):
    """A PUSH terminal, with the interface of :class:`ZKAccess`.

    The terminal must point at ``server`` (its *Cloud Server* setting). "Connected"
    means it polled the server recently; :meth:`connect` waits for that.
    Templates are read and written as ``templatev10`` rows whatever the terminal's
    algorithm: terminals above ZKFinger 10 store them as unified ``biodata`` templates,
    translated here. Such templates only work on a terminal of the same algorithm.
    """

    def __init__(self, serial: str, server: PushServer, timeout: float = DEFAULT_COMMAND_TIMEOUT):
        super().__init__(serial, 0, "", timeout=timeout)
        self.serial = serial
        self.server = server
        self.channel = server.attach(serial)
        self.command_timeout = timeout
        #: writes queued by :meth:`batch`, answered together
        self._batch: Optional[List[_Command]] = None
        self.connect_timeout = 15.0
        self._tables = {name: Table(name, i + 1, [Field(f, t, j + 1) for j, (f, t, _w) in enumerate(cols)])
                        for i, (name, cols) in enumerate(_TABLES.items())}

    # ------------------------------------------------------------------ session
    @property
    def host(self) -> str:  # type: ignore[override]
        ch = getattr(self, "channel", None)
        return (ch.ip if ch is not None and ch.ip else None) or getattr(self, "_serial_label", "")

    @host.setter
    def host(self, value: str) -> None:
        self._serial_label = value

    @property
    def connected(self) -> bool:
        seen = self.channel.last_seen
        return seen is not None and time.monotonic() - seen < OFFLINE_AFTER

    def connect(self, timeout: Optional[float] = None) -> None:
        """Wait until the terminal polls the server: ``timeout`` seconds, by default
        :attr:`connect_timeout` (a terminal that lost the server retries every
        ``ErrorDelay`` = 10 s)."""
        deadline = time.monotonic() + (self.connect_timeout if timeout is None else timeout)
        while not self.connected:
            if time.monotonic() >= deadline:
                raise ZKConnectionError(f"PUSH terminal {self.serial} has not contacted the server "
                                        f"(port {self.server.port}) recently")
            time.sleep(0.2)

    def disconnect(self) -> None:
        """Nothing to close: the terminal keeps polling the server."""

    def close(self) -> None:
        """Nothing to close; queued commands stay queued."""

    def detach(self) -> None:
        """Stop serving this terminal (it then gets a bare ``OK``)."""
        self.server.detach(self.serial)

    # ----------------------------------------------------------------- commands
    @contextlib.contextmanager
    def batch(self) -> Iterator[None]:
        """Queue the writes made inside the block (``DATA UPDATE`` / ``DATA DELETE``) without
        waiting for each answer: the terminal fetches up to 40 commands per poll, so a
        dozen writes take one poll instead of one each. They run in order; the answers are
        checked when the block ends (the first refusal is raised then). A read inside the
        block first waits for the writes queued before it."""
        with self._lock:
            if self._batch is not None:          # nested: part of the outer batch
                yield
                return
            self._batch = []
            try:
                yield
            except BaseException:
                self._flush(raise_errors=False)
                raise
            self._flush()

    def _flush(self, raise_errors: bool = True) -> None:
        pending, self._batch = self._batch or [], None
        if not pending:
            return
        deadline = time.monotonic() + self.command_timeout + len(pending) * 0.05
        for c in pending:
            if not c.done.wait(max(0.0, deadline - time.monotonic())) or c.aborted:
                for other in pending:
                    self.channel.cancel(other)
                if raise_errors:
                    raise ZKConnectionError(f"PUSH terminal {self.serial}: no answer to command {c.id}")
                return
        self.last_reply = pending[-1].result
        if raise_errors:
            for c in pending:
                self._check(c)

    def _queued(self, text: str) -> Optional[_Command]:
        """Inside :meth:`batch`: queue a write and return a placeholder answered "OK"; a
        read first waits for the queued writes. Outside: None."""
        if self._batch is None:
            return None
        if not text.startswith(("DATA UPDATE ", "DATA DELETE ")):
            pending = self._batch
            self._flush()
            self._batch = []
            del pending
            return None
        cmd = _Command(self.server.new_command_id(), text)
        self.channel.submit(cmd)
        self._batch.append(cmd)
        placeholder = _Command(cmd.id, text, result=0)
        placeholder.done.set()
        return placeholder

    def _run(self, text: str, timeout: Optional[float] = None) -> _Command:
        queued = self._queued(text)
        if queued is not None:
            return queued
        cmd = _Command(self.server.new_command_id(), text)
        self.channel.submit(cmd)
        if not cmd.done.wait(timeout or self.command_timeout) or cmd.aborted:
            self.channel.cancel(cmd)
            if cmd.aborted:
                raise ZKConnectionError(f"PUSH terminal {self.serial} is no longer served")
            if not self.connected:
                raise ZKConnectionError(f"PUSH terminal {self.serial} is offline")
            raise ZKConnectionError(f"PUSH terminal {self.serial}: no answer to command {cmd.id} "
                                    f"({'fetched' if cmd.sent else 'not fetched'})")
        self.last_reply = cmd.result
        return cmd

    def _check(self, cmd: _Command) -> int:
        if cmd.result is not None and cmd.result < 0:
            raise DeviceError(cmd.result, f"{cmd.text.split(' ', 2)[:2]} refused (code {cmd.result})")
        return cmd.result or 0

    def run_many(self, texts: Sequence[str], timeout: Optional[float] = None) -> List[int]:
        """Queue several commands at once (the terminal fetches them in one poll) and
        wait for all. Returns the codes; raises on the first error."""
        if self._batch is not None and all(t.startswith(("DATA UPDATE ", "DATA DELETE ")) for t in texts):
            return [self._run(t).result or 0 for t in texts]
        cmds = [_Command(self.server.new_command_id(), t) for t in texts]
        for c in cmds:
            self.channel.submit(c)
        deadline = time.monotonic() + (timeout or self.command_timeout) + len(cmds) * 0.05
        for c in cmds:
            if not c.done.wait(max(0.0, deadline - time.monotonic())) or c.aborted:
                for other in cmds:
                    self.channel.cancel(other)
                raise ZKConnectionError(f"PUSH terminal {self.serial}: no answer to command {c.id}")
        for c in cmds:
            self._check(c)
        self.last_reply = cmds[-1].result if cmds else None
        return [c.result or 0 for c in cmds]

    # ----------------------------------------------------------- capabilities
    @property
    def uses_biodata(self) -> bool:
        """Templates stored as unified ``biodata`` (ZKFinger above 10)."""
        version = _int_or_none(self.channel.registry.get("~ZKFPVersion") or self.channel.options.get("FPVersion"))
        return bool(version and version > 10)

    def _bio_version(self) -> Tuple[str, str]:
        parts = (self.channel.registry.get("MultiBioVersion") or "").split(":")
        text = parts[BIODATA_FINGERPRINT] if len(parts) > BIODATA_FINGERPRINT else ""
        if not text or text == "0":
            text = self.channel.registry.get("~ZKFPVersion") or "13"
        major, _, minor = text.partition(".")
        return major or "13", minor or "0"

    # --------------------------------------------------------------- parameters
    def get_params(self, names: Iterable[str]) -> Dict[str, str]:
        names = [n for n in names]
        known = {**self.channel.registry, **self.channel.options}
        out = {n: known[n] for n in names if n in known}
        missing = [n for n in names if n not in out]
        if missing and self.connected:
            cmd = self._run("GET OPTIONS " + ",".join(missing))
            if (cmd.result or 0) >= 0:
                for line in cmd.lines:
                    for k, v in parse_kv_line(line, ",").items():
                        if k in missing:
                            out[k] = v
        return out

    def set_params(self, params: Mapping[str, Any]) -> None:
        if params:
            self._check(self._run("SET OPTIONS " + ",".join(f"{k}={_clean(v)}" for k, v in params.items())))

    def info(self) -> DeviceInfo:
        p = {**self.channel.registry, **self.channel.options}
        p = {k: p[k] for k in (*INFO_PARAMS, "FWVersion", "FPVersion", "DeviceType", "PushVersion",
                               "~Platform", "~OEMVendor", "MAC") if k in p}
        return DeviceInfo(
            serial_number=self.serial,
            firmware=p.get("FirmVer") or p.get("FWVersion"),
            device_name=p.get("~DeviceName") or None,
            machine_type=_int_or_none(p.get("MachineType")),
            lock_count=_int_or_none(p.get("LockCount")),
            reader_count=_int_or_none(p.get("ReaderCount")),
            aux_in_count=_int_or_none(p.get("AuxInCount")),
            aux_out_count=_int_or_none(p.get("AuxOutCount")),
            ip_address=self.channel.ip or p.get("IPAddress"),
            fingerprint_version=_int_or_none(p.get("~ZKFPVersion") or p.get("FPVersion")),
            raw=p,
        )

    def get_time(self) -> Optional[datetime]:
        """PUSH terminals set their clock from the server's answers: Home Assistant's time."""
        return datetime.now()

    def set_time(self, when: Optional[datetime] = None) -> None:
        """Nothing to send: the terminal sets its clock from the ``Date`` header of every
        answer of the server (and asks ``/iclock/rtdata?type=time`` when it wants)."""
        if when is not None:
            raise NotImplementedError("a PUSH terminal takes the server's clock")

    def response_time(self) -> Optional[float]:
        """Seconds between two polls of the terminal (``None`` before two polls)."""
        return self.channel.poll_interval()

    # -------------------------------------------------------------------- tables
    def tables(self, refresh: bool = False) -> Dict[str, Table]:
        return self._tables

    def _wire_table(self, name: str) -> str:
        if name == "templatev10" and self.uses_biodata:
            return "biodata"
        return name

    def _filter(self, name: str, where: Optional[Mapping[str, Any]]) -> str:
        parts = []
        if self._wire_table(name) == "biodata":
            parts.append(f"Type={BIODATA_FINGERPRINT}")
        for k, v in (where or {}).items():
            k = {"FingerID": "No"}.get(k, k) if self._wire_table(name) == "biodata" else k
            parts.append(f"{k}={_clean(v)}")
        return "\t".join(parts)

    def read_table(self, name: str, fields: Optional[Iterable[str]] = None,
                   where: Optional[Mapping[str, Any]] = None) -> List[Row]:
        table = self.table(name)
        wire = self._wire_table(name)
        flt = self._filter(name, where) or "*"
        with self._lock:
            cmd = self._run(f"DATA QUERY tablename={wire},fielddesc=*,filter={flt}")
        if (cmd.result or 0) < 0:
            if name in OPTIONAL_TABLES:
                # The F34 Lite refuses "timezone" (-11): the table is left out from now on
                # (backups, restores), its default time zone 1 applies.
                self._tables.pop(name, None)
                _LOG.info("%s: table %s not supported (code %s): left out", self.serial, name, cmd.result)
                return []
            raise DeviceError(cmd.result, f"DATA QUERY {wire} refused (code {cmd.result})")
        # The F34 Lite posts some tables (userauthorize) just after its answer, which
        # gives the number of records: wait a little for them.
        deadline = time.monotonic() + LATE_ROWS_SECONDS
        while (cmd.result or 0) > len(cmd.lines) and time.monotonic() < deadline:
            time.sleep(0.05)
        received = len(cmd.lines)
        rows = [self._decode(name, wire, line) for line in list(cmd.lines)]
        rows = [r for r in rows if r is not None]
        if not where:
            if (cmd.result or 0) > received:
                # The F34 Lite announces its userauthorize records (Return=<count>) but never
                # posts them: the table cannot be read back. Say so instead of passing an
                # empty table off as "no rights" (a sync or restore would then erase them).
                if name not in self.incomplete_tables:
                    _LOG.warning("%s: table %s announced %s record(s), %s received: content unknown",
                                 self.serial, name, cmd.result, received)
                self.incomplete_tables.add(name)
            else:
                self.incomplete_tables.discard(name)
        if where:  # the terminal filters, this guards firmware that ignore a condition
            rows = [r for r in rows if all(r.get(k) == v for k, v in where.items() if k in r)]
        wanted = [f for f in (fields or table.field_names) if f in table.field_names]
        rows = [{k: r.get(k) for k in wanted if k in r} for r in rows]
        if _LOG.isEnabledFor(logging.DEBUG):
            _LOG.debug("%s: read %s (%s), %d rows", self.serial, name, wire, len(rows))
            if cmd.lines and not rows:
                _LOG.debug("%s:   %d line(s) not understood, first: %s", self.serial, len(cmd.lines),
                           _mask_upload(cmd.lines[0])[:200])
            for row in rows:
                _LOG.debug("%s:   %s %s", self.serial, name, {k: redact.log_value(k, v) for k, v in row.items()})
        return rows

    def take_uploaded_templates(self, user_id: int) -> List[Template]:
        """Fingerprints of ``user_id`` the terminal uploaded by itself (enrolment at the
        keypad: about 1 s after it, even while its menu is open and it refuses queries).
        Each upload is returned once."""
        wire = self._wire_table("templatev10")

        def mine(line: str) -> bool:
            row = self._decode("templatev10", wire, line)
            return row is not None and str(row.get("Pin")) == str(user_id)
        out = []
        for line in self.channel.take_uploads(mine):
            row = self._decode("templatev10", wire, line)
            if row and row.get("Template"):
                out.append(Template(user_id=int(row["Pin"]), finger_id=int(row.get("FingerID") or 0),
                                    template=bytes(row["Template"])))
        return out

    def _decode(self, name: str, wire: str, line: str) -> Optional[Row]:
        head, _, rest = line.partition(" ")
        if head != wire or not rest:
            return None
        kv = {k.lower(): v for k, v in parse_kv_line(rest).items()}
        table = self.table(name)
        if wire == "biodata":
            if str(kv.get("type", BIODATA_FINGERPRINT)) != str(BIODATA_FINGERPRINT):
                return None
            data = _b64(kv.get("tmp", ""))
            valid = _int_or_none(kv.get("valid"))
            return {"Pin": codec.text_value("Pin", kv.get("pin", "")), "FingerID": _int_or_none(kv.get("no")) or 0,
                    "Valid": 3 if kv.get("duress") == "1" else (valid if valid is not None else 1),
                    "Template": data, "Size": len(data)}
        row: Row = {}
        for f in table.fields:
            raw = kv.get(f.name.lower())
            if raw is None:
                continue
            if f.type == "B":
                row[f.name] = _b64(raw)
            elif f.type == "i":
                if f.name == "Pin":
                    row[f.name] = codec.text_value("Pin", raw)
                else:
                    row[f.name] = _int_or_none(raw) if raw != "" else 0
            else:
                row[f.name] = raw
        if name == "templatev10" and "Template" in row:
            row["Size"] = len(row["Template"])
        return row

    def _encode(self, name: str, row: Mapping[str, Any]) -> str:
        wire = self._wire_table(name)
        if wire == "biodata":
            data = row.get("Template") or b""
            if isinstance(data, str):
                data = _b64(data)
            if not data:
                raise SafetyError("refusing to write an empty fingerprint template")
            major, minor = self._bio_version()
            valid = int(row.get("Valid", 1) or 1)
            values = {"Pin": row["Pin"], "No": row.get("FingerID", 0), "Index": 0,
                      "Valid": 1, "Duress": 1 if valid == 3 else 0, "Type": BIODATA_FINGERPRINT,
                      "MajorVer": major, "MinorVer": minor, "Format": 0,
                      "Tmp": base64.b64encode(bytes(data)).decode("ascii")}
            # lower-case keys, as in the vendor's own example of this command
            return "\t".join(f"{k.lower()}={_clean(values[k])}" for k in _BIODATA_KEYS)
        cols = {f: w for f, _t, w in _TABLES.get(name, [])}
        if name == "user" and not row.get("Group"):
            # PullSDK devices store Group 0; the F34 Lite then refuses the user's finger
            # with "invalid combination" (event 48): access group 1 is the default.
            row = {**row, "Group": 1}
        parts = []
        for k, v in row.items():
            w = cols.get(k, k if name not in _TABLES else None)
            if w is None or v is None:
                continue
            if isinstance(v, (bytes, bytearray)):
                v = base64.b64encode(bytes(v)).decode("ascii")
            parts.append(f"{w}={_clean(v)}")
        if name == "userauthorize" and "DevID" not in row:
            parts.append("DevID=1")
        return "\t".join(parts)

    def write_records(self, name: str, rows: Sequence[Mapping[str, Any]],
                      skip: Iterable[str] = ()) -> None:
        if not rows:
            return
        skip = set(skip)
        wire = self._wire_table(name)
        texts = [f"DATA UPDATE {wire} " + self._encode(name, {k: v for k, v in r.items() if k not in skip})
                 for r in rows]
        with self._lock:
            self.run_many(texts)

    def delete_records(self, name: str, where: Optional[Mapping[str, Any]],
                       allow_wipe: bool = False) -> None:
        if not where and not allow_wipe:
            raise SafetyError(f"refusing to erase the whole {name!r} table "
                              "(pass a condition, or allow_wipe=True)")
        wire = self._wire_table(name)
        flt = self._filter(name, where) if where else ("" if wire != "biodata" else self._filter(name, None))
        with self._lock:
            self._check(self._run(f"DATA DELETE {wire} {flt or '*'}"))

    def count(self, name: str) -> int:
        wire = self._wire_table(name)
        with self._lock:
            cmd = self._run(f"DATA COUNT {wire}")
        self._check(cmd)
        for line in cmd.lines:
            kv = parse_kv_line(line, ",")
            if wire in kv:
                return _int_or_none(kv[wire]) or 0
        return 0

    # -- users and templates: bound to the UserID, no internal slot to keep in step
    def save_user(self, user: User, merge: bool = True) -> User:
        """A new record (``merge=False``) is written as it is: nothing to read first (each
        read costs a round trip to the terminal)."""
        if merge:
            return super().save_user(user, merge)
        with self._lock:
            self.write_records("user", [self._known("user", user.to_row())])
        return user

    def save_template(self, template: Template, check_slot: bool = True) -> None:
        """Written as it is: templates are bound to the UserID (no slot to check)."""
        row = template.to_row()
        row.pop("UID", None)
        with self._lock:
            self.write_records("templatev10", [self._known("templatev10", row)])

    def rebind_templates(self, user_id: int, slot: int) -> int:
        return 0

    def check_template_slots(self) -> List[Tuple[int, int, Optional[int]]]:
        return []

    def delete_templates(self, user_id: int, finger_id: Optional[int] = None) -> None:
        """Delete the templates of a user (all, or one finger: PUSH deletes it directly)."""
        where: Dict[str, Any] = {"Pin": user_id}
        if finger_id is not None:
            where["FingerID"] = finger_id
        self.delete_records("templatev10", where)

    # ----------------------------------------------------------------- real-time
    def poll(self) -> List[RTLogRecord]:
        """Events and door states posted by the terminal since the last call."""
        if not self.connected:
            raise ZKConnectionError(f"PUSH terminal {self.serial} has not polled the server "
                                    f"for {OFFLINE_AFTER:.0f} s")
        return self.channel.take_records()

    def door_status(self) -> Optional[DoorStatus]:
        line = self.channel.status_line
        return _parse_rtstate_line(self.channel, line) if line else None

    # ------------------------------------------------------------------- control
    def control(self, operation: int, p1: int = 0, p2: int = 0, p3: int = 0, p4: int = 0) -> None:
        """``CONTROL DEVICE AABBCCDDEE``: same operation codes as PullSDK."""
        code = "".join(f"{v:02X}" for v in (operation, p1, p2, p3)) + (f"{p4:02X}" if p4 else "")
        self._check(self._run(f"CONTROL DEVICE {code}"))

    def restart(self) -> None:
        self.control(ControlOperation.RESTART)

    # ------------------------------------------------------------- door settings
    def get_door_settings(self, door: int = 1) -> DoorSettings:
        names = {attr: f"Door{door}{param}" for attr, param in DoorSettings.PARAMS.items()}
        values = self.get_params(names.values())
        return DoorSettings(door=door, **{a: _int_or_none(values.get(n)) for a, n in names.items()})


def _b64(text: str) -> bytes:
    try:
        return base64.b64decode(text + "=" * (-len(text) % 4))
    except (binascii.Error, ValueError) as ex:
        raise ProtocolError(f"invalid base64 template ({len(text)} chars)") from ex
