"""A simulated PUSH terminal (F34 Lite-like), for tests and demos.

It behaves as the real terminal observed in ``docs/PROTOCOL_PUSH.md``: registers,
polls ``getrequest``, runs ``DATA UPDATE/DELETE/QUERY/COUNT``, ``GET/SET OPTIONS`` and
``CONTROL DEVICE``, posts results to ``querydata`` / ``devicecmd``, and can post access
events and door states on demand.

    server = PushServer(port=0); server.start()
    term = PushTerminal("SIM0001", f"http://127.0.0.1:{server.port}")
    term.start()
"""
from __future__ import annotations

import http.client
import threading
import time
import urllib.parse
import urllib.request
from datetime import datetime
from typing import Any, Dict, List, Optional

REGISTRY = {
    "DeviceType": "acc", "~DeviceName": "F34 Lite", "FirmVer": "SIM-Ver2.1.15",
    "PushVersion": "Ver 3.1.2S-SIM", "LockCount": "1", "ReaderCount": "2", "AuxInCount": "1",
    "AuxOutCount": "0", "MachineType": "101", "~MaxUserCount": "30", "~MaxUserFingerCount": "10",
    "MThreshold": "35", "~ZKFPVersion": "13", "SimpleEventType": "1",
    "MultiBioDataSupport": "0:1:0:0:0:0:0:0:0:0", "MultiBioVersion": "0:13.0:0:0:0:0:0:0:0:0",
}

#: key fields of each table (a DATA UPDATE with the same keys replaces the record)
_KEYS = {"user": ("pin",), "userauthorize": ("pin", "authorizedoorid"), "biodata": ("pin", "type", "no"),
         "templatev10": ("pin", "fingerid"), "timezone": ("timezoneid",)}
#: field order of the uploaded records
_ORDER = {
    "user": ("uid", "cardno", "pin", "password", "group", "starttime", "endtime", "name", "privilege",
             "disable", "verify"),
    "userauthorize": ("pin", "authorizetimezoneid", "authorizedoorid", "devid"),
    "biodata": ("pin", "no", "index", "valid", "duress", "type", "majorver", "minorver", "format", "tmp"),
    "templatev10": ("size", "uid", "pin", "fingerid", "valid", "template"),
}


def _kv(text: str, sep: str = "\t") -> Dict[str, str]:
    out = {}
    for part in text.split(sep):
        if "=" in part:
            k, v = part.split("=", 1)
            out[k.strip()] = v
    return out


class PushTerminal:
    """Simulated terminal. ``fp_version`` 13 stores templates in ``biodata``, 10 in ``templatev10``."""

    def __init__(self, serial: str, base_url: str, fp_version: int = 13, poll_delay: float = 0.05):
        self.serial = serial
        self.base = base_url.rstrip("/")
        self.poll_delay = poll_delay
        self.registry = dict(REGISTRY, **{"~ZKFPVersion": str(fp_version)})
        if fp_version <= 10:
            self.registry["MultiBioVersion"] = "0:0:0:0:0:0:0:0:0:0"
        self.tables: Dict[str, List[Dict[str, str]]] = {k: [] for k in _KEYS}
        self.options: Dict[str, str] = {"Door1Drivertime": "5", "Door1SensorType": "0", "Door1Detectortime": "15",
                                        "DateTime": "0"}
        self.commands: List[str] = []
        self.sensor = 0
        self.alarm = 0
        self.relay_until = 0.0
        self.restarts = 0
        #: commands answered with this code instead of being run (fault injection)
        self.fail: Dict[str, int] = {}
        #: tables whose DATA QUERY is refused with -11 (the F34 Lite refuses "timezone")
        self.refuse_tables: set = set()
        #: tables whose query rows are posted after the answer (the F34 Lite: userauthorize)
        self.late_tables: set = set()
        #: tables whose query announces the record count but never posts the rows (the real
        #: F34 Lite, firmware 2.1.15, for userauthorize: Return=21 and nothing follows)
        self.silent_tables: set = set()
        self.frozen = False
        #: local address the requests leave from (a terminal given a new IP: 127.0.0.x)
        self.source_ip: Optional[str] = None
        self._stop = threading.Event()
        self._thread: Optional[threading.Thread] = None
        self._next_uid = 1
        self._outbox: List[tuple] = []
        self._lock = threading.Lock()

    # ------------------------------------------------------------------ HTTP
    def _req(self, method: str, path: str, body: str = "") -> str:
        url = f"{self.base}{path}{'&' if '?' in path else '?'}SN={self.serial}"
        data = body.encode() if method == "POST" else None
        if self.source_ip:
            parts = urllib.parse.urlsplit(url)
            conn = http.client.HTTPConnection(parts.hostname, parts.port, timeout=10,
                                              source_address=(self.source_ip, 0))
            try:
                conn.request(method, parts.path + "?" + parts.query, body=data,
                             headers={"User-Agent": "iClock Proxy/1.09", "Content-Type": "application/push"})
                return conn.getresponse().read().decode("utf-8", "replace")
            finally:
                conn.close()
        req = urllib.request.Request(url, data=data, method=method,
                                     headers={"User-Agent": "iClock Proxy/1.09", "Content-Type": "application/push"})
        with urllib.request.urlopen(req, timeout=10) as resp:
            return resp.read().decode("utf-8", "replace")

    # ------------------------------------------------------------- lifecycle
    def start(self) -> None:
        self._stop.clear()
        self._thread = threading.Thread(target=self._run, name=f"term:{self.serial}", daemon=True)
        self._thread.start()

    def stop(self) -> None:
        self._stop.set()
        if self._thread:
            self._thread.join(5)

    def _run(self) -> None:
        while not self._stop.is_set():
            try:
                self._session()
            except OSError:
                time.sleep(0.2)

    def _session(self) -> None:
        self._req("GET", "/iclock/cdata?options=all&pushver=3.1.2&DeviceType=acc&PushOptionsFlag=1")
        self._req("POST", "/iclock/registry", ",".join(f"{k}={v}" for k, v in self.registry.items()))
        self._req("POST", "/iclock/cdata?table=options",
                  f"~DeviceName={self.registry['~DeviceName']},FPVersion={self.registry['~ZKFPVersion']},"
                  f"UserCount={len(self.tables['user'])}")
        self._post_state()
        while not self._stop.is_set():
            if self.frozen:
                time.sleep(0.05)
                continue
            text = self._req("GET", "/iclock/getrequest")
            results = []
            for line in text.splitlines():
                if line.startswith("C:"):
                    _c, cid, cmd = line.split(":", 2)
                    self.commands.append(cmd)
                    results.append(self._execute(int(cid), cmd))
            if results:
                self._req("POST", "/iclock/devicecmd", "\n".join(results) + "\n")
            with self._lock:
                outbox, self._outbox = self._outbox, []
            for path, body in outbox:
                self._req("POST", path, body)
            time.sleep(self.poll_delay)

    # ------------------------------------------------------------ uploads
    def _now(self) -> str:
        return datetime.now().strftime("%Y-%m-%d %H:%M:%S")

    def _post_state(self) -> None:
        self._req("POST", "/iclock/cdata?table=rtstate",
                  f"time={self._now()}\tsensor={self.sensor:02x}\trelay=00\talarm={self.alarm:02x}00000000000000\tdoor=01\n")

    def event(self, event: int, pin: int = 0, verify: int = 1, card: int = 0, door: int = 1) -> None:
        """Queue an access event (posted at the next poll)."""
        line = (f"time={self._now()}\tpin={pin}\tcardno={card}\teventaddr={door}\tevent={event}\t"
                f"inoutstatus={0 if event in (0, 3) else 1}\tverifytype={verify}\tindex=1\tsitecode=0\tlinkid=0\n")
        with self._lock:
            self._outbox.append(("/iclock/cdata?table=rtlog", line))

    def state(self, sensor: int = 0, alarm: int = 0) -> None:
        self.sensor, self.alarm = sensor, alarm
        with self._lock:
            self._outbox.append(("/iclock/cdata?table=rtstate",
                                 f"time={self._now()}\tsensor={sensor:02x}\trelay=00\talarm={alarm:02x}00000000000000\tdoor=01\n"))

    def enroll(self, pin: int, finger: int, template: str = "c2ltdWxhdGVkIHRlbXBsYXRl") -> None:
        """A finger enrolled at the keypad: stored, then uploaded like the real terminal."""
        table = "biodata" if self._bio else "templatev10"
        if not any(r["pin"] == str(pin) for r in self.tables["user"]):
            self._update("user", {"pin": str(pin), "name": "", "privilege": "0"})
        rec = ({"pin": str(pin), "no": str(finger), "index": "0", "valid": "1", "duress": "0", "type": "1",
                "majorver": self.registry["~ZKFPVersion"], "minorver": "0", "format": "0", "tmp": template}
               if self._bio else {"pin": str(pin), "fingerid": str(finger), "valid": "1", "template": template,
                                  "size": str(len(template))})
        self._update(table, rec)
        with self._lock:
            self._outbox.append((f"/iclock/cdata?table=tabledata&tablename={table}&count=1", self._line(table, rec)))

    @property
    def _bio(self) -> bool:
        return int(self.registry["~ZKFPVersion"]) > 10

    def _line(self, table: str, rec: Dict[str, str]) -> str:
        order = _ORDER.get(table, tuple(rec))
        return f"{table} " + "\t".join(f"{k}={rec[k]}" for k in order if k in rec) + "\n"

    # ------------------------------------------------------------ commands
    def _execute(self, cid: int, cmd: str) -> str:
        verb = " ".join(cmd.split(" ")[:2])
        if verb in self.fail:
            return f"ID={cid}&Return={self.fail[verb]}&CMD={verb}"
        if verb == "DATA QUERY" and any(f"tablename={t}," in cmd for t in self.refuse_tables):
            return f"ID={cid}&Return=-11&CMD={verb}"
        try:
            code = self._dispatch(cid, cmd)
        except Exception:  # noqa: BLE001 - a malformed command is refused like the firmware does
            code = -1002
        return f"ID={cid}&Return={code}&CMD={verb}"

    def _dispatch(self, cid: int, cmd: str) -> int:
        if cmd.startswith("DATA UPDATE "):
            table, _, rest = cmd[len("DATA UPDATE "):].partition(" ")
            for line in rest.split("\n"):
                if line.strip():
                    self._update(table, {k.lower(): v for k, v in _kv(line).items()})
            return 0
        if cmd.startswith("DATA DELETE "):
            table, _, rest = cmd[len("DATA DELETE "):].partition(" ")
            cond = {} if rest.strip() == "*" else {k.lower(): v for k, v in _kv(rest).items()}
            self.tables[table] = [r for r in self.tables.get(table, []) if not self._match(r, cond)]
            return 0
        if cmd.startswith("DATA COUNT "):
            table = cmd[len("DATA COUNT "):].split(" ")[0]
            self._req("POST", f"/iclock/querydata?type=count&cmdid={cid}&tablename={table}&count=1&packcnt=1&packidx=1",
                      f"{table}={len(self.tables.get(table, []))}")
            return 0
        if cmd.startswith("DATA QUERY "):
            args = dict(p.split("=", 1) for p in cmd[len("DATA QUERY "):].split(",", 2))
            table = args["tablename"]
            flt = args.get("filter", "*")
            cond = {} if flt in ("*", "") else {k.lower(): v for k, v in _kv(flt).items()}
            rows = [r for r in self.tables.get(table, []) if self._match(r, cond)]
            if rows and table not in self.silent_tables:
                body = "".join(self._line(table, r) for r in rows)
                path = (f"/iclock/querydata?type=tabledata&cmdid={cid}&tablename={table}"
                        f"&count={len(rows)}&packcnt=1&packidx=1")
                if table in self.late_tables:
                    with self._lock:
                        self._outbox.append((path, body))     # sent after the devicecmd answer
                else:
                    self._req("POST", path, body)
            return len(rows)
        if cmd.startswith("GET OPTIONS "):
            names = cmd[len("GET OPTIONS "):].split(",")
            values = {**self.registry, **self.options}
            body = ",".join(f"{n}={values[n]}" for n in names if n in values)
            self._req("POST", f"/iclock/querydata?type=options&cmdid={cid}&tablename=options&count=1"
                              f"&packcnt=1&packidx=1", body)
            return 0
        if cmd.startswith("SET OPTIONS "):
            self.options.update(_kv(cmd[len("SET OPTIONS "):], ","))
            return 0
        if cmd.startswith("CONTROL DEVICE "):
            code = cmd[len("CONTROL DEVICE "):].strip()
            op = int(code[0:2], 16)
            if op == 1:
                self.relay_until = time.monotonic() + int(code[6:8], 16)
                self.event(8, 0, 0)
            elif op == 2:
                self.alarm = 0
                self.event(7, 0, 0)
                self.state(self.sensor, 0)
            elif op == 3:
                self.restarts += 1
                self.event(206, 0, 0)
            return 0
        return -1003

    @staticmethod
    def _match(rec: Dict[str, str], cond: Dict[str, str]) -> bool:
        return all(rec.get(k) == v for k, v in cond.items())

    def _update(self, table: str, rec: Dict[str, Any]) -> None:
        rows = self.tables.setdefault(table, [])
        keys = _KEYS.get(table, ())
        if table == "biodata":
            rec.setdefault("type", "1")
        current = next((r for r in rows if keys and all(r.get(k) == str(rec.get(k, "")) for k in keys)), None)
        if table == "user":
            if current is None:
                rec = {"uid": str(self._next_uid), "cardno": "0", "password": "", "group": "1", "starttime": "0",
                       "endtime": "0", "name": "", "privilege": "0", "disable": "0", "verify": "0", **rec}
                self._next_uid += 1
            else:
                rec = {**rec, "uid": current["uid"]}   # a PUSH update keeps the internal slot
        rec = {k: str(v) for k, v in rec.items()}
        if current is not None:
            rows[rows.index(current)] = rec if table != "user" else {**current, **rec}
        else:
            rows.append(rec)
