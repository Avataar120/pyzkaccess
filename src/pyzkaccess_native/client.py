"""High-level client for ZKTeco PullSDK / ZKAccess devices (C3, inBio, MA500...)."""
from __future__ import annotations

import logging
import socket
import threading
import time
from dataclasses import dataclass
from datetime import datetime
from typing import Any, Dict, Iterable, Iterator, List, Mapping, Optional, Sequence, Tuple

from . import codec, protocol, redact
from .codec import Row, Table
from .errors import DeviceError, ProtocolError, SafetyError, ZKConnectionError
from .events import (EXTENDED_RECORD_SIZE, RECORD_SIZE, AccessEvent, DoorStatus, RTLogRecord, parse_rtlog,
                     rtlog_record_size)
from .models import Authorization, Template, User
from .protocol import Command, Reply

_LOG = logging.getLogger(__name__)

#: Parameters read by :meth:`ZKAccess.info`.
INFO_PARAMS = ("~SerialNumber", "FirmVer", "~DeviceName", "DeviceName", "MachineType",
               "LockCount", "ReaderCount", "AuxInCount", "AuxOutCount", "IPAddress",
               "~ZKFPVersion", "~MaxUserCount", "~MaxUserFingerCount")


class ControlOperation:
    """Operation codes of the control command (``0x05``)."""

    OUTPUT = 1
    CANCEL_ALARM = 2
    RESTART = 3
    NORMAL_OPEN_STATE = 4


class OutputType:
    DOOR = 1
    AUX = 2


@dataclass
class DoorSettings:
    """Settings of one door, stored in the device as ``Door<N><Param>`` parameters.

    ``None`` means "unknown" (when read) or "unchanged" (when written).
    """

    #: attribute -> parameter suffix
    PARAMS = {
        "relay_seconds": "Drivertime",       # lock relay activation time (s)
        "sensor_type": "SensorType",         # 0 none, 1 normally open, 2 normally closed
        "alarm_delay": "Detectortime",       # alarm when the door stays open (s)
        "verify_mode": "VerifyType",         # verification mode (device specific values)
        "free_passage_timezone": "KeepOpenTimeZone",  # time zone with the door unlocked, 0 = none
        "close_and_lock": "CloseAndLock",    # 1 = relock as soon as the door closes
    }

    door: int = 1
    relay_seconds: Optional[int] = None
    sensor_type: Optional[int] = None
    alarm_delay: Optional[int] = None
    verify_mode: Optional[int] = None
    free_passage_timezone: Optional[int] = None
    close_and_lock: Optional[int] = None


@dataclass
class DeviceInfo:
    """Identity and capabilities of a device. Unsupported values are ``None``."""

    serial_number: Optional[str]
    firmware: Optional[str]
    device_name: Optional[str]
    machine_type: Optional[int]
    lock_count: Optional[int]
    reader_count: Optional[int]
    aux_in_count: Optional[int]
    aux_out_count: Optional[int]
    ip_address: Optional[str]
    fingerprint_version: Optional[int]
    raw: Dict[str, str]


def _int_or_none(value: Optional[str]) -> Optional[int]:
    try:
        return int(value) if value not in (None, "") else None
    except ValueError:
        return None


def _log_rows(host: str, table: Table, data: bytes, rows: List[Row]) -> None:
    """DEBUG trace of a table read: answer header (table, field list) and decoded rows.

    Sensitive values are masked (see :mod:`.redact`): card numbers keep their
    last 4 digits, passwords are hidden, templates are logged as size + hash.
    """
    head = bytes(data[:2 + (data[1] if len(data) > 1 else 0)])
    _LOG.debug("%s: read %s, %d bytes, %d rows, header %s", host, table.name, len(data), len(rows), head.hex())
    for row in rows:
        _LOG.debug("%s:   %s %s", host, table.name, {k: redact.log_value(k, v) for k, v in row.items()})


class ZKAccess:
    """Synchronous client. One instance holds one TCP session.

    Some devices accept a second session, but real-time events are delivered to
    every session and concurrent writes are not coordinated: share one instance
    per device inside a program, and do not manage a device from ZKAccess at the
    same time.

    All public methods are thread-safe: requests are serialized by an internal lock.

    Example::

        with ZKAccess("192.168.1.201") as dev:
            print(dev.info().serial_number)
            for user in dev.get_users():
                print(user.user_id, user.name)
    """

    def __init__(self, host: str, port: int = protocol.DEFAULT_PORT, password: str = "",
                 timeout: float = 5.0, rtlog_format: Optional[int] = None):
        if rtlog_format not in (None, RECORD_SIZE, EXTENDED_RECORD_SIZE):
            raise ValueError(f"rtlog_format must be None, {RECORD_SIZE} or {EXTENDED_RECORD_SIZE}")
        self.host = host
        self.port = port
        self.password = password or ""
        self.timeout = timeout
        self._sock: Optional[socket.socket] = None
        self._session: Optional[int] = None
        self._request_nr = protocol.INITIAL_SESSION
        self._tables: Optional[Dict[str, Table]] = None
        self._lock = threading.RLock()
        #: Tables whose last full read came back incomplete (fewer records than the device
        #: announced). Their content is unknown: backups mark them, restores leave them alone.
        self.incomplete_tables: set = set()
        #: Command code of the last reply (``Reply.OK``, ``Reply.BUFFERED``...).
        self.last_reply: Optional[int] = None
        #: RTLog record size forced by the caller (16 or 36), ``None`` to detect it.
        self.rtlog_format = rtlog_format
        #: RTLog record size seen on this device (``None`` until an unambiguous answer).
        #: Set it to a previously detected value to skip the detection.
        self.detected_rtlog_format: Optional[int] = None
        self._last_rtlog: Optional[bytes] = None

    # ------------------------------------------------------------------ session
    def __enter__(self) -> "ZKAccess":
        self.connect()
        return self

    def __exit__(self, *exc) -> None:
        self.disconnect()

    @property
    def lock(self) -> "threading.RLock":
        """The client lock (re-entrant). Hold it to run several calls as one
        uninterrupted sequence, e.g. so a polling thread cannot slip in between."""
        return self._lock

    @property
    def connected(self) -> bool:
        return self._sock is not None

    def connect(self) -> None:
        """Open the TCP connection and a session.

        Falls back to the session-less handshake (``0x01``) used by some older
        firmware when the session handshake (``0x76``) is rejected, then to the
        ``0x7B`` one when ``0x01`` is answered with error -98, as the PullSDK does.
        The connection is closed when the device refuses them.
        """
        with self._lock:
            self.close()
            try:
                self._sock = socket.create_connection((self.host, self.port), self.timeout)
            except OSError as ex:
                self._sock = None
                raise ZKConnectionError(f"cannot connect to {self.host}:{self.port}: {ex}") from ex
            self._sock.settimeout(self.timeout)
            self._tables = None
            try:
                self._handshake(self.password.encode("ascii"))
            except BaseException:
                self.close()
                raise

    def _handshake(self, password: bytes) -> None:
        try:
            self._session = protocol.INITIAL_SESSION
            self._request_nr = protocol.INITIAL_SESSION
            data = self._exchange(Command.CONNECT, password, strip_session=False)
            if len(data) < 2:
                raise ProtocolError("connect answer carries no session id")
            self._session = int.from_bytes(data[0:2], "little")
            _LOG.debug("connected to %s, session %04x", self.host, self._session)
            return
        except DeviceError as ex:
            if ex.code == -14:
                raise
            _LOG.debug("session handshake refused (%s), trying session-less", ex)
        self._session = None
        try:
            self._exchange(Command.CONNECT_SESSIONLESS, password)
            return
        except DeviceError as ex:
            if ex.code != protocol.ERROR_AREA_REQUIRED:
                raise
            _LOG.debug("session-less handshake refused (%s), trying 0x7B", ex)
        self._exchange(Command.CONNECT_AREA, b"commKey=" + password + b",area=" + protocol.DEFAULT_AREA)

    def disconnect(self) -> None:
        """Close the session politely, then the socket. Never raises."""
        with self._lock:
            if self._sock is not None:
                try:
                    self._exchange(Command.DISCONNECT)
                except Exception:  # noqa: BLE001 - best effort
                    pass
            self.close()

    def close(self) -> None:
        """Close the socket without the disconnect handshake."""
        with self._lock:
            if self._sock is not None:
                try:
                    self._sock.close()
                except OSError:
                    pass
            self._sock = None

    # ---------------------------------------------------------------- transport
    def _recv_exact(self, size: int) -> bytes:
        assert self._sock is not None
        buf = bytearray()
        while len(buf) < size:
            chunk = self._sock.recv(size - len(buf))
            if not chunk:
                raise ZKConnectionError("connection closed by the device")
            buf += chunk
        return bytes(buf)

    def _next_request_nr(self) -> int:
        nr = self._request_nr
        # 16-bit counter; 0 is skipped (some implementations treat it as "no session").
        self._request_nr = (self._request_nr + 1) & 0xFFFF or 1
        return nr

    def _exchange(self, command: int, data: bytes = b"", strip_session: bool = True) -> bytes:
        """Send one request and return the reply data (session bytes removed)."""
        with self._lock:
            if self._sock is None:
                raise ZKConnectionError("not connected")
            frame = protocol.build_frame(
                command, data, self._session,
                self._next_request_nr() if self._session is not None else None)
            if _LOG.isEnabledFor(logging.DEBUG):
                _LOG.debug(">> %s", redact.frame_hex(frame, command, self._session is not None, True))
            try:
                self._sock.sendall(frame)
                header = self._recv_exact(5)
                reply, _, length = protocol.parse_header(header)
                raw = header + self._recv_exact(length + 3)
            except (OSError, ZKConnectionError) as ex:
                self.close()
                raise ZKConnectionError(f"communication with {self.host} failed: {ex}") from ex
            if _LOG.isEnabledFor(logging.DEBUG):
                _LOG.debug("<< %s", redact.frame_hex(raw, command, self._session is not None, False))
            payload = protocol.parse_frame(raw).data
            self.last_reply = reply
            if strip_session and self._session is not None and len(payload) >= 4:
                payload = payload[4:]
            if reply == Reply.ERROR:
                code = payload[-1] - 256 if payload and payload[-1] > 127 else (payload[-1] if payload else 0)
                raise DeviceError(code, protocol.DEVICE_ERRORS.get(code, "unknown error"))
            return payload

    def _read_buffer(self, header: bytes) -> bytes:
        """Fetch a large answer that the device placed in its buffer (reply ``0x0D``).

        ``header`` is ``00 | total(4) | total(4) | checksum(4) | chunk_size(4)``.
        """
        total = int.from_bytes(header[1:5], "little")
        buf = bytearray()
        try:
            while len(buf) < total:
                part = self._exchange(Command.BUFFER_READ, len(buf).to_bytes(4, "little"))
                if len(part) <= 4:
                    raise ProtocolError("empty buffer chunk")
                buf += part[4:]  # the reply repeats the offset first
        finally:
            if self._sock is not None:
                self._exchange(Command.BUFFER_FREE)
        return bytes(buf[:total])

    # --------------------------------------------------------------- parameters
    def get_params(self, names: Iterable[str]) -> Dict[str, str]:
        """Read device parameters. Names unknown to the firmware are absent from the result."""
        names = list(names)
        out: Dict[str, str] = {}
        # Keep each request short: some firmware truncate long parameter lists.
        for i in range(0, len(names), 10):
            out.update(codec.parse_params(
                self._exchange(Command.GET_PARAM, ",".join(names[i:i + 10]).encode())))
        return out

    def set_params(self, params: Mapping[str, Any]) -> None:
        """Write device parameters (``Name=value``)."""
        self._exchange(Command.SET_PARAM, codec.encode_params(params))

    def info(self) -> DeviceInfo:
        """Identity and capabilities of the device."""
        p = self.get_params(INFO_PARAMS)
        return DeviceInfo(
            serial_number=p.get("~SerialNumber"),
            firmware=p.get("FirmVer"),
            device_name=p.get("~DeviceName") or p.get("DeviceName") or None,
            machine_type=_int_or_none(p.get("MachineType")),
            lock_count=_int_or_none(p.get("LockCount")),
            reader_count=_int_or_none(p.get("ReaderCount")),
            aux_in_count=_int_or_none(p.get("AuxInCount")),
            aux_out_count=_int_or_none(p.get("AuxOutCount")),
            ip_address=p.get("IPAddress"),
            fingerprint_version=_int_or_none(p.get("~ZKFPVersion")),
            raw=p,
        )

    def get_time(self) -> Optional[datetime]:
        """Device clock (naive datetime, device local time)."""
        value = self.get_params(["DateTime"]).get("DateTime")
        return codec.decode_datetime(int(value)) if value else None

    def set_time(self, when: Optional[datetime] = None) -> None:
        """Set the device clock (defaults to the local time of this computer)."""
        self.set_params({"DateTime": codec.encode_datetime(when or datetime.now())})

    # -------------------------------------------------------------------- tables
    def tables(self, refresh: bool = False) -> Dict[str, Table]:
        """Table layout reported by the device (cached for the session)."""
        with self._lock:
            if self._tables is None or refresh:
                text = self._exchange(Command.TABLE_CONFIG).decode("ascii", "replace")
                _LOG.debug("%s: table layout: %s", self.host, text.replace("\r\n", " | ").replace("\n", " | "))
                self._tables = codec.parse_table_config(text)
            return self._tables

    def table(self, name: str) -> Table:
        try:
            return self.tables()[name]
        except KeyError:
            raise KeyError(f"unknown table {name!r} (device has: {', '.join(self.tables())})") from None

    def read_table(self, name: str, fields: Optional[Iterable[str]] = None,
                   where: Optional[Mapping[str, Any]] = None) -> List[Row]:
        """Read records. ``where`` is an equality filter, e.g. ``{"Pin": 100}``.

        Large answers (fingerprint templates...) are fetched through the device
        buffer transparently.
        """
        with self._lock:
            table = self.table(name)
            data = self._exchange(Command.GET_DATA, codec.encode_query(table, fields, where))
            if self.last_reply == Reply.BUFFERED:
                data = self._read_buffer(data)
            try:
                rows = codec.decode_records(table, data)
            except ProtocolError:
                # Only the header (table, field list): the records may hold card numbers.
                _LOG.error("%s: cannot decode table %s (%d bytes), answer header: %s",
                           self.host, name, len(data), bytes(data[:2 + (data[1] if len(data) > 1 else 0)]).hex())
                raise
            if _LOG.isEnabledFor(logging.DEBUG):
                _log_rows(self.host, table, data, rows)
            return rows

    def write_records(self, name: str, rows: Sequence[Mapping[str, Any]],
                      skip: Iterable[str] = ()) -> None:
        """Create or update records (``SET_DATA``).

        Warning: on the ``user`` table a write replaces the *whole* record: any
        field that is not sent is reset to empty/0. Use :meth:`save_user`, which
        merges with the stored record first.
        """
        if not rows:
            return
        with self._lock:
            table = self.table(name)
            self._exchange(Command.SET_DATA, codec.encode_records(table, rows, skip))

    def delete_records(self, name: str, where: Optional[Mapping[str, Any]],
                       allow_wipe: bool = False) -> None:
        """Delete the records matching ``where``.

        Without a condition the device erases the **whole table**; this needs
        ``allow_wipe=True``. Prefer a single condition: some firmware (MA500)
        ignore a delete with several conditions.
        """
        if not where and not allow_wipe:
            raise SafetyError(f"refusing to erase the whole {name!r} table "
                              "(pass a condition, or allow_wipe=True)")
        with self._lock:
            table = self.table(name)
            self._exchange(Command.DELETE_DATA,
                           bytes([table.index]) + codec.encode_conditions(table, where))

    def count(self, name: str) -> int:
        """Number of records in a table."""
        with self._lock:
            data = self._exchange(Command.COUNT_DATA, bytes([self.table(name).index, 0]))
            return int.from_bytes(data[:4], "little")

    # ----------------------------------------------------------------- real-time
    def poll(self) -> List[RTLogRecord]:
        """Fetch the real-time log once: new access events plus a door status record.

        The record format (16 or 36 bytes) is :attr:`rtlog_format` when set,
        otherwise the one detected on this device (see :attr:`detected_rtlog_format`).
        Raw answers are logged at DEBUG level each time they change.
        """
        data = bytes(self._exchange(Command.RTLOG_BINARY))
        size = self.rtlog_format or self.detected_rtlog_format
        if size is None or (not self.rtlog_format and len(data) % size):
            size = rtlog_record_size(data)  # raises, with the payload, when neither fits
            # Lengths multiple of 144 fit both formats: only remember an unambiguous answer.
            if data and len(data) % (RECORD_SIZE * EXTENDED_RECORD_SIZE // 4):
                if self.detected_rtlog_format != size:
                    _LOG.info("%s: real-time log uses %d-byte records", self.host, size)
                self.detected_rtlog_format = size
        if data != self._last_rtlog and _LOG.isEnabledFor(logging.DEBUG):
            _LOG.debug("%s: RTLog %d bytes, %d-byte records: %s", self.host, len(data), size,
                       redact.rtlog_hex(data, size))
        self._last_rtlog = data
        try:
            return parse_rtlog(data, size)
        except ValueError:
            _LOG.error("%s: cannot decode the real-time log (%d bytes, %s-byte records "
                       "expected): %s", self.host, len(data), size, redact.rtlog_hex(data, size))
            raise

    def events(self, interval: float = 0.5, include_status: bool = False,
               reconnect: bool = True) -> Iterator[RTLogRecord]:
        """Poll the real-time log forever and yield records as they arrive.

        With ``reconnect=True`` a lost connection is reopened (with a back-off)
        instead of raising.
        """
        delay = 1.0
        while True:
            try:
                if not self.connected:
                    self.connect()
                for rec in self.poll():
                    if include_status or isinstance(rec, AccessEvent):
                        yield rec
                delay = 1.0
                time.sleep(interval)
            except ZKConnectionError:
                if not reconnect:
                    raise
                _LOG.warning("connection to %s lost, retrying in %.0f s", self.host, delay)
                time.sleep(delay)
                delay = min(delay * 2, 60)

    def door_status(self) -> Optional[DoorStatus]:
        """Latest door/alarm status. Note: this consumes pending events."""
        status = None
        for rec in self.poll():
            if isinstance(rec, DoorStatus):
                status = rec
        return status

    # ------------------------------------------------------------------- control
    def control(self, operation: int, p1: int = 0, p2: int = 0, p3: int = 0, p4: int = 0) -> None:
        """Raw control command (``0x05``)."""
        self._exchange(Command.CONTROL, bytes([operation, p1, p2, p3, p4]))

    def open_door(self, door: int = 1, seconds: int = 5) -> None:
        """Energize the lock relay of ``door`` for ``seconds`` (1-254)."""
        if not 1 <= seconds <= 254:
            raise ValueError("seconds must be between 1 and 254")
        self.control(ControlOperation.OUTPUT, door, OutputType.DOOR, seconds)

    def close_door(self, door: int = 1) -> None:
        """Release the lock relay of ``door`` immediately."""
        self.control(ControlOperation.OUTPUT, door, OutputType.DOOR, 0)

    def hold_door_open(self, door: int = 1) -> None:
        """Keep the lock relay of ``door`` energized until :meth:`close_door`."""
        self.control(ControlOperation.OUTPUT, door, OutputType.DOOR, 255)

    def set_aux_output(self, output: int = 1, seconds: int = 5) -> None:
        """Drive an auxiliary output: 0 = off, 1-254 = pulse length, 255 = on."""
        if not 0 <= seconds <= 255:
            raise ValueError("seconds must be between 0 and 255")
        self.control(ControlOperation.OUTPUT, output, OutputType.AUX, seconds)

    def cancel_alarm(self) -> None:
        self.control(ControlOperation.CANCEL_ALARM)

    def set_normal_open(self, door: int = 1, enabled: bool = True) -> None:
        """Enable or disable the "normal open" time zone of ``door`` for today."""
        self.control(ControlOperation.NORMAL_OPEN_STATE, door, int(enabled))

    def restart(self) -> None:
        """Reboot the device. The connection is closed."""
        try:
            self.control(ControlOperation.RESTART)
        finally:
            self.close()

    # ------------------------------------------------------------- door settings
    def get_door_settings(self, door: int = 1) -> DoorSettings:
        """Read the settings of ``door`` (values the firmware does not know are ``None``)."""
        names = {attr: f"Door{door}{param}" for attr, param in DoorSettings.PARAMS.items()}
        values = self.get_params(names.values())
        return DoorSettings(door=door, **{a: _int_or_none(values.get(n)) for a, n in names.items()})

    def set_door_settings(self, settings: DoorSettings) -> None:
        """Write the settings of a door. Attributes left to ``None`` are not changed."""
        params = {f"Door{settings.door}{param}": getattr(settings, attr)
                  for attr, param in DoorSettings.PARAMS.items() if getattr(settings, attr) is not None}
        if params:
            self.set_params(params)

    # --------------------------------------------------------------------- users
    def _known(self, table: str, row: Row) -> Row:
        names = set(self.table(table).field_names)
        return {k: v for k, v in row.items() if k in names}

    def get_users(self, user_id: Optional[int] = None) -> List[User]:
        """All users, or the one with ``user_id`` (a list of 0 or 1 item)."""
        where = {"Pin": user_id} if user_id is not None else None
        return [User.from_row(r) for r in self.read_table("user", where=where)]

    def get_user(self, user_id: int) -> Optional[User]:
        users = self.get_users(user_id)
        return users[0] if users else None

    def save_user(self, user: User, merge: bool = True) -> User:
        """Create or update a user (the key is the UserID) and return the stored record.

        Writing a user replaces the whole record on the device. With
        ``merge=True`` (default) the attributes left to ``None`` are taken from
        the stored record, so ``save_user(User(user_id=5, name="Bob"))`` only renames.

        A new user gets its internal ``slot`` from the device. An existing user is
        rewritten **with its own slot**: the MA500 moves a record rewritten without
        it to the lowest free slot, while its fingerprint templates stay bound to
        the old one (they then fail, or match the next user given that slot). If
        the slot changes anyway, the user's templates are rebound to the new one.
        """
        with self._lock:
            row = user.to_row()
            current = self.read_table("user", where={"Pin": user.user_id})
            if merge and current:
                row = {**current[0], **row}
            row = self._known("user", row)
            row.pop("UID", None)
            old_slot = current[0].get("UID") if current else None
            if old_slot is not None:
                row["UID"] = old_slot
            self.write_records("user", [row])
            stored = self.get_user(user.user_id)
            if stored is None:
                raise ProtocolError(f"user {user.user_id} was not stored")
            if old_slot is not None and stored.slot is not None and stored.slot != old_slot:
                _LOG.warning("user %s moved from slot %s to %s: rebinding its templates",
                             user.user_id, old_slot, stored.slot)
                self.rebind_templates(user.user_id, stored.slot)
            return stored

    def rebind_templates(self, user_id: int, slot: int) -> int:
        """Bind all the templates of ``user_id`` to ``slot`` (the user's own slot).
        Returns the number of templates rewritten. Templates are deleted by ``Pin``
        and written back (a single-condition delete: see :meth:`delete_templates`)."""
        with self._lock:
            templates = self.get_templates(user_id)
            if all(t.slot == slot for t in templates):
                return 0
            self.delete_records("templatev10", {"Pin": user_id})
            for t in templates:
                row = Template(user_id=user_id, finger_id=t.finger_id, template=t.template,
                               valid=t.valid).to_row()
                row["UID"] = slot
                row.setdefault("EndTag", 13)
                self.write_records("templatev10", [self._known("templatev10", row)])
            return len(templates)

    def check_template_slots(self) -> List[Tuple[int, int, Optional[int]]]:
        """Templates bound to another slot than their own user's: ``(UserID, template
        slot, user slot)``. Such a template fails, or matches whoever owns that slot."""
        with self._lock:
            slots = {u["Pin"]: u.get("UID") for u in self.read_table("user", fields=["UID", "Pin"])}
            rows = self.read_table("templatev10", fields=["UID", "Pin", "FingerID"])
        seen = {}
        for r in rows:
            if slots.get(r["Pin"]) != r.get("UID"):
                seen[r["Pin"]] = (r["Pin"], r.get("UID"), slots.get(r["Pin"]))
        return list(seen.values())

    def repair_template_slots(self) -> List[int]:
        """Rebind every template to its own user's slot. Returns the UserIDs fixed
        (templates of a UserID that no longer exists are left alone)."""
        fixed = []
        with self._lock:
            for user_id, _template_slot, user_slot in self.check_template_slots():
                if user_slot is not None and self.rebind_templates(user_id, user_slot):
                    fixed.append(user_id)
        return fixed

    def delete_user(self, user_id: int, cascade: bool = True) -> None:
        """Delete a user. With ``cascade`` its templates and authorizations go too
        (the device does not remove them by itself)."""
        with self._lock:
            if cascade:
                self.delete_records("templatev10", {"Pin": user_id})
                self.delete_records("userauthorize", {"Pin": user_id})
            self.delete_records("user", {"Pin": user_id})

    # ----------------------------------------------------------------- templates
    def get_templates(self, user_id: Optional[int] = None, with_data: bool = True) -> List[Template]:
        """Fingerprint templates, of one user or of all users.

        ``with_data=False`` skips the template bytes: much faster, enough to
        know who has which finger slots.
        """
        where = {"Pin": user_id} if user_id is not None else None
        fields = None if with_data else [f for f in self.table("templatev10").field_names if f != "Template"]
        return [Template.from_row(r) for r in self.read_table("templatev10", fields=fields, where=where)]

    def save_template(self, template: Template, check_slot: bool = True) -> None:
        """Store a fingerprint template for an existing user.

        The template is bound to the user's internal slot. With ``check_slot``
        (default) the write is refused if another user has the same slot: some
        firmware hand out slots that are already in use, and a template written
        then could identify the wrong person.
        """
        with self._lock:
            users = self.read_table("user", fields=["UID", "Pin"])
            owner = next((u for u in users if u["Pin"] == template.user_id), None)
            if owner is None:
                raise SafetyError(f"user {template.user_id} does not exist; create it first")
            slot = owner.get("UID")
            if check_slot and slot is not None:
                clash = [u["Pin"] for u in users if u.get("UID") == slot and u["Pin"] != template.user_id]
                if clash:
                    raise SafetyError(f"internal slot {slot} of user {template.user_id} is also used by "
                                      f"{clash}; refusing to write a template")
            row = template.to_row()
            if slot is not None:
                row["UID"] = slot
            row.setdefault("EndTag", 13)
            self.write_records("templatev10", [self._known("templatev10", row)])

    def delete_templates(self, user_id: int, finger_id: Optional[int] = None) -> None:
        """Delete the templates of a user: all of them, or the one in ``finger_id``.

        Some firmware (MA500, 6.64) acknowledge a delete with two conditions
        (``Pin`` + ``FingerID``) but remove nothing, so a single finger is removed
        by deleting all the user's templates (condition ``Pin`` only) and writing
        the others back.
        """
        with self._lock:
            if finger_id is None:
                self.delete_records("templatev10", {"Pin": user_id})
                return
            templates = self.get_templates(user_id)
            index = next((i for i, t in enumerate(templates) if t.finger_id == finger_id), None)
            if index is None:
                return
            self._rewrite_templates(user_id, templates[:index] + templates[index + 1:])

    def _rewrite_templates(self, user_id: int, keep: Sequence[Template]) -> None:
        """Replace all the templates of ``user_id`` by ``keep`` (single-condition delete)."""
        self.delete_records("templatev10", {"Pin": user_id})
        for t in keep:
            self.save_template(Template(user_id=user_id, finger_id=t.finger_id,
                                        template=t.template, valid=t.valid))

    def move_template(self, user_id: int, finger_id: int, to_user_id: int,
                      to_finger_id: Optional[int] = None) -> int:
        """Move one fingerprint template to another (existing) user.

        Returns the finger slot used at the destination: ``to_finger_id``, or
        the first free one (0-9). The template bytes are copied unchanged; the
        copy is written before the source is removed.
        """
        with self._lock:
            templates = self.get_templates(user_id)
            index = next((i for i, t in enumerate(templates) if t.finger_id == finger_id), None)
            if index is None:
                raise SafetyError(f"user {user_id} has no template in finger slot {finger_id}")
            if to_finger_id is None:
                to_finger_id = self._free_finger_slots(to_user_id, 1)[0]
            moved = templates[index]
            self.save_template(Template(user_id=to_user_id, finger_id=to_finger_id,
                                        template=moved.template, valid=moved.valid))
            self._rewrite_templates(user_id, templates[:index] + templates[index + 1:])
            return to_finger_id

    def renumber_template(self, user_id: int, finger_id: int, to_finger_id: int) -> None:
        """Move one of a user's templates to a specific finger slot (0-9).

        Used to make the stored ``FingerID`` match the physical finger. If the
        user already has a template in ``to_finger_id`` the two are swapped. All
        the user's templates are rewritten in one pass from data held in memory,
        so none is lost. Does nothing when ``finger_id == to_finger_id``.
        """
        if not 0 <= to_finger_id <= 9:
            raise SafetyError(f"finger slot {to_finger_id} out of range 0-9")
        if finger_id == to_finger_id:
            return
        with self._lock:
            templates = self.get_templates(user_id)
            if not any(t.finger_id == finger_id for t in templates):
                raise SafetyError(f"user {user_id} has no template in finger slot {finger_id}")
            renumbered: List[Template] = []
            for t in templates:
                if t.finger_id == finger_id:
                    fid = to_finger_id
                elif t.finger_id == to_finger_id:
                    fid = finger_id  # swap the occupant down into the source slot
                else:
                    fid = t.finger_id
                renumbered.append(Template(user_id=user_id, finger_id=fid,
                                           template=t.template, valid=t.valid))
            self._rewrite_templates(user_id, renumbered)

    def move_templates(self, user_id: int, to_user_id: int) -> Dict[int, int]:
        """Move all the templates of ``user_id`` to free slots of ``to_user_id``.

        All copies are written first, then the source templates are removed with
        one delete. Returns ``{source finger slot: destination finger slot}``.
        """
        with self._lock:
            templates = self.get_templates(user_id)
            if not templates:
                return {}
            slots = self._free_finger_slots(to_user_id, len(templates))
            moved: Dict[int, int] = {}
            for t, slot in zip(templates, slots):
                self.save_template(Template(user_id=to_user_id, finger_id=slot,
                                            template=t.template, valid=t.valid))
                moved[t.finger_id] = slot
            self.delete_records("templatev10", {"Pin": user_id})
            return moved

    def _free_finger_slots(self, user_id: int, count: int) -> List[int]:
        used = {t.finger_id for t in self.get_templates(user_id, with_data=False)}
        free = [i for i in range(10) if i not in used]
        if len(free) < count:
            raise SafetyError(f"user {user_id} has {len(free)} free finger slot(s), {count} needed")
        return free[:count]

    # ------------------------------------------------------------ authorizations
    def get_authorizations(self, user_id: Optional[int] = None) -> List[Authorization]:
        where = {"Pin": user_id} if user_id is not None else None
        return [Authorization.from_row(r) for r in self.read_table("userauthorize", where=where)]

    def grant(self, user_id: int, timezone_id: int = 1, door_mask: int = 1) -> None:
        """Allow ``user_id`` to open the doors of ``door_mask`` during ``timezone_id``.

        Time zone 1 must exist in the ``timezone`` table (it is "always" on
        factory devices).
        """
        self.write_records("userauthorize", [Authorization(user_id, timezone_id, door_mask).to_row()])

    def revoke(self, user_id: int) -> List[Authorization]:
        """Remove every authorization of ``user_id`` and return the removed ones
        (so they can be restored later with :meth:`restore_authorizations`)."""
        with self._lock:
            removed = self.get_authorizations(user_id)
            self.delete_records("userauthorize", {"Pin": user_id})
            return removed

    def restore_authorizations(self, authorizations: Iterable[Authorization]) -> None:
        for auth in authorizations:
            self.write_records("userauthorize", [auth.to_row()])
