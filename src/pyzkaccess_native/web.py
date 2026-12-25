"""The built-in web page of ZKTeco terminals (F34 Lite, firmware ZMM501): first set-up
of a PUSH terminal without touching its keypad.

The page is undocumented (``docs/PROTOCOL_PUSH.md``, "Web page"): plain HTML forms over
HTTPS with a self-signed certificate, a session cookie and a per-page ``hash`` field. It
lets a program read the terminal's identity, switch its device type to A&C PUSH and set
the server address. Calls are synchronous.

Traps: two failed logins lock the page for 2 minutes; switching the device type wipes
the terminal and restarts it.
"""
from __future__ import annotations

import html
import http.client
import http.cookiejar
import ipaddress
import re
import socket
import ssl
import time
import urllib.error
import urllib.parse
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field
from typing import Dict, Iterable, List, Optional

from .errors import ZKConnectionError, ZKError

DEFAULT_USER = "admin"
#: factory web password (also what the "forgotten password" form resets it to)
FACTORY_PASSWORD = "admin@123"
#: title of the login page
WEB_TITLE = "Smart Webserver"
#: how the web page is reached (the simulated terminal of the tests uses http and another port)
WEB_SCHEME = "https"
WEB_PORT = 443

PROTOCOL_PUSH = 1
PROTOCOL_BEST = 2
DEVICE_TA_PUSH = 0
DEVICE_AC_PUSH = 1

#: door contact types (``TYPE`` of the door page)
SENSOR_NONE = 0
SENSOR_NO = 1
SENSOR_NC = 2

#: web password rules: the change form holds 15 characters but longer than 14 was refused,
#: so was ``-``; the page asks for upper case, lower case, digits and special characters.
PASSWORD_MIN = 8
PASSWORD_MAX = 14
PASSWORD_SPECIALS = "@#!$%&*+=?_.,:;"


class WebError(ZKError):
    """The web page refused an action."""


class WebAuthError(WebError):
    """Wrong user name or password, or login locked for a while."""


class WebPasswordChangeRequired(WebError):
    """The terminal insists on a new web password before anything else works. ZKTeco
    terminals fresh from factory (or just reset) accept the factory password once, then
    block every page except the password-change one until a new password is set."""


@dataclass
class WebDeviceInfo:
    """What ``deviceinfo.html`` and the device type page show."""

    host: str
    device_name: Optional[str] = None
    serial_number: Optional[str] = None
    mac: Optional[str] = None
    fingerprint_algorithm: Optional[str] = None
    platform: Optional[str] = None
    protocol: Optional[int] = None        # PROTOCOL_PUSH / PROTOCOL_BEST
    device_type: Optional[int] = None     # DEVICE_AC_PUSH / DEVICE_TA_PUSH (PUSH only)
    server: Optional[str] = None
    server_port: Optional[int] = None
    raw: Dict[str, str] = field(default_factory=dict)

    @property
    def is_ac_push(self) -> bool:
        return self.protocol == PROTOCOL_PUSH and self.device_type == DEVICE_AC_PUSH


@dataclass
class WebNetwork:
    """IPv4 settings of the terminal (``common.html``)."""

    dhcp: bool
    ip: str
    netmask: str
    gateway: str = "0.0.0.0"
    dns: str = "0.0.0.0"


@dataclass
class FingerSettings:
    """Fingerprint settings (``pc_fingerset.html``)."""

    threshold_1to1: int      # VThreshold, 10-35: minimum match score, higher = stricter
    threshold_1ton: int      # MThreshold, 25-50: minimum match score, higher = stricter
    sensitivity: int         # FingerSensitivity, 0 low / 1 medium / 2 high
    retries: int             # FPRetry, 1-9
    algorithm: int           # ZKFPVersion, 10 / 13 (changing it wipes the terminal)
    image: int               # FpSelect, 0 enrolling / 1 matching / 2 always / 3 never


_FINGER_FIELDS = {"threshold_1to1": ("VThreshold", 10, 35), "threshold_1ton": ("MThreshold", 25, 50),
                  "sensitivity": ("FingerSensitivity", 0, 2), "retries": ("FPRetry", 1, 9),
                  "algorithm": ("ZKFPVersion", 10, 13), "image": ("FpSelect", 0, 3)}


def password_problem(password: str) -> Optional[str]:
    """Why the terminal would refuse ``password`` as its new web password, or ``None``:
    ``length`` (8-14 characters), ``characters`` (only letters, digits and
    ``@#!$%&*+=?_.,:;``), ``classes`` (upper case, lower case, digit and special character
    needed) or ``factory`` (the factory password)."""
    if password == FACTORY_PASSWORD:
        return "factory"
    if not PASSWORD_MIN <= len(password) <= PASSWORD_MAX:
        return "length"
    if any(not (c.isascii() and (c.isalnum() or c in PASSWORD_SPECIALS)) for c in password):
        return "characters"
    if not (any(c.isupper() for c in password) and any(c.islower() for c in password)
            and any(c.isdigit() for c in password) and any(c in PASSWORD_SPECIALS for c in password)):
        return "classes"
    return None


def _ip(value: str, what: str) -> str:
    try:
        return str(ipaddress.IPv4Address(value.strip()))
    except ValueError as ex:
        raise ValueError(f"invalid {what}: {value!r}") from ex


def _ssl_context() -> ssl.SSLContext:
    # The terminal's certificate is self-signed and issued for no name: it cannot be checked.
    ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
    ctx.check_hostname = False
    ctx.verify_mode = ssl.CERT_NONE
    return ctx


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):  # noqa: D401
        return None


def _text(page: str) -> str:
    page = re.sub(r"(?is)<script.*?</script>|<style.*?</style>", " ", page)
    return re.sub(r"\s+", " ", html.unescape(re.sub(r"<[^>]+>", " ", page))).strip()


def _form_fields(page: str) -> Dict[str, str]:
    """Current values of the inputs and selects of a page (checkboxes only when checked)."""
    out: Dict[str, str] = {}
    for tag in re.findall(r"(?is)<input[^>]*>", page):
        name = re.search(r"""(?i)\sname\s*=\s*["']?([^"' >]+)""", tag)
        if not name:
            continue
        kind = (re.search(r"""(?i)\stype\s*=\s*["']?([^"' >]+)""", tag) or [None, "text"])[1].lower()
        if kind in ("submit", "button"):
            continue
        if kind == "checkbox" and not re.search(r"(?i)\bchecked\b", tag):
            continue
        # attribute only: "this.value=..." inside an event handler must not match
        value = re.search(r"""(?is)\svalue\s*=\s*(?:"([^"]*)"|'([^']*)'|([^\s>]*))""", tag)
        out[name[1]] = html.unescape(next((g for g in value.groups() if g is not None), "")) if value else ""
    for m in re.finditer(r"(?is)<select[^>]*\bname\s*=\s*[\"']?([^\"' >]+)[^>]*>(.*?)</select>", page):
        sel = re.search(r"(?is)<option[^>]*\bvalue\s*=\s*[\"']?([^\"' >]+)[^>]*\bselected\b", m[2])
        if sel:
            out[m[1]] = sel[1]
    return out


def _alert(page: str) -> Optional[str]:
    m = re.search(r"alert\('([^']*)'\)", page)
    return m[1] if m else None


class TerminalWeb:
    """A session on the terminal's web page.

    Example::

        with TerminalWeb("192.168.1.201", password="...") as web:
            info = web.device_info()
            if not info.is_ac_push:
                web.set_device_type()        # wipes and restarts the terminal
    """

    def __init__(self, host: str, user: str = DEFAULT_USER, password: str = FACTORY_PASSWORD,
                 timeout: float = 10.0, scheme: Optional[str] = None, port: Optional[int] = None):
        self.host = host
        self.scheme = scheme or WEB_SCHEME
        self.port = port or WEB_PORT
        self.user = user
        self.password = password
        self.timeout = timeout
        self._jar = http.cookiejar.CookieJar()
        ctx = _ssl_context()
        self._open = urllib.request.build_opener(urllib.request.HTTPSHandler(context=ctx),
                                                 urllib.request.HTTPCookieProcessor(self._jar), _NoRedirect)
        self.logged_in = False
        #: set by :meth:`login`: the terminal demands a new web password before anything works
        self.change_required = False

    def __enter__(self) -> "TerminalWeb":
        self.login()
        return self

    def __exit__(self, *exc) -> None:
        self.logout()

    # ------------------------------------------------------------------ HTTP
    def _request(self, path: str, data: Optional[Dict[str, str]] = None) -> tuple:
        url = f"{self.scheme}://{self.host}:{self.port}/{path.lstrip('/')}"
        body = urllib.parse.urlencode(data).encode() if data is not None else None
        req = urllib.request.Request(url, data=body, method="POST" if data is not None else "GET")
        try:
            with self._open.open(req, timeout=self.timeout) as resp:
                return resp.status, resp.headers.get("Location", ""), resp.read().decode("utf-8", "replace")
        except urllib.error.HTTPError as ex:  # redirects are not followed: 302 arrives here
            return ex.code, ex.headers.get("Location", "") if ex.headers else "", ex.read().decode("utf-8", "replace")
        except http.client.HTTPException as ex:
            # a locked terminal answers protected pages with a raw JS redirect to login.html
            # (no HTTP status line): urllib cannot parse it. Treat it as a redirect to login.
            if "login" in str(ex).lower():
                return 302, "login.html", ""
            raise ZKConnectionError(f"{self.host}: web page unreachable: {ex}") from ex
        except (urllib.error.URLError, OSError) as ex:
            raise ZKConnectionError(f"{self.host}: web page unreachable: {getattr(ex, 'reason', ex)}") from ex

    def _page(self, name: str) -> str:
        status, location, page = self._request(name)
        if status in (301, 302) and "login" in location:
            self.logged_in = False
            raise WebAuthError(f"{self.host}: the web session expired")
        if status != 200:
            raise WebError(f"{self.host}: {name} answered HTTP {status}")
        return page

    def _submit(self, action: str, fields: Dict[str, str]) -> str:
        status, location, page = self._request(action, fields)
        if status in (301, 302) and "login" in location:
            raise WebAuthError(f"{self.host}: the web session expired")
        if status not in (200, 302):
            raise WebError(f"{self.host}: {action} answered HTTP {status}")
        return page

    # --------------------------------------------------------------- session
    def login(self) -> None:
        self._request("login.html")
        status, location, page = self._request("action/login", {
            "username": self.user, "password": self.password, "flags": "ture"})
        if status in (301, 302) and "start" in location:
            self.logged_in = True
            self.change_required = self._password_change_required()
            return
        text = _text(page) or location
        if "bloque" in text.lower() or "lock" in text.lower():
            raise WebAuthError(f"{self.host}: web login locked for a while (too many attempts)")
        raise WebAuthError(f"{self.host}: web login refused (user name or password)")

    def _password_change_required(self) -> bool:
        """A freshly reset terminal logs in once, then blocks every page but the
        password-change one (it bounces them back to ``login.html``) until a new password
        is set. Detect it by asking for one ordinary protected page."""
        status, location, _ = self._request("pc_devicetype.html")
        return status in (301, 302) and "login" in location.lower()

    def logout(self) -> None:
        if self.logged_in:
            try:
                self._request("action/logout")
            except ZKError:
                pass
        self.logged_in = False

    # ------------------------------------------------------------------ read
    def device_info(self) -> WebDeviceInfo:
        """Identity (``deviceinfo.html``), device type and server address."""
        text = _text(self._page("deviceinfo.html"))
        info = WebDeviceInfo(self.host, raw={"deviceinfo": text})
        mac = re.search(r"([0-9A-Fa-f]{2}(?::[0-9A-Fa-f]{2}){5})", text)
        info.mac = mac[1].lower() if mac else None
        # labels are in the terminal's language: the values are recognised by their shape
        serial = re.search(r"\b([A-Z]{3}\d{10})\b", text)
        info.serial_number = serial[1] if serial else None
        algo = re.search(r"(ZKFinger\s*VX?\s*[\d.]+)", text, re.I)
        info.fingerprint_algorithm = algo[1] if algo else None
        plat = re.search(r"\b(ZMM\d+\w*)\b", text)
        info.platform = plat[1] if plat else None
        name = re.search(r"(?i)(?:Nombre Equipo|Device Name|Nom de l'appareil|Gerätename)\s+(.+?)\s+"
                         r"(?:Numero Serie|Serial Number|Num[ée]ro de s[ée]rie|Seriennummer)", text)
        info.device_name = name[1].strip() if name else None
        fields = _form_fields(self._page("pc_devicetype.html"))
        info.protocol = int(fields["protocol"]) if fields.get("protocol", "").isdigit() else None
        info.device_type = int(fields["device"]) if fields.get("device", "").isdigit() else None
        if info.protocol == PROTOCOL_PUSH:
            try:
                cloud = _form_fields(self._page("cloud.html"))
            except WebError:
                cloud = {}
            info.server = cloud.get("cloudserver") or None
            info.server_port = int(cloud["cloudport"]) if cloud.get("cloudport", "").isdigit() else None
        return info

    # ----------------------------------------------------------------- write
    def set_device_type(self, protocol: int = PROTOCOL_PUSH, device: int = DEVICE_AC_PUSH) -> None:
        """Switch the device type. **Erases all data on the terminal** (users, fingerprints,
        logs) and restarts it; network settings are kept. Wait for it with :func:`wait_web`."""
        page = self._page("pc_devicetype.html")
        fields = _form_fields(page)
        if "hash" not in fields:
            raise WebError(f"{self.host}: device type page not recognised")
        data = {"protocol": str(protocol), "hash": fields["hash"]}
        if protocol == PROTOCOL_PUSH:
            data["device"] = str(device)
        self._submit("action/PCSysset?act=7", data)
        self.logged_in = False   # the terminal restarts

    def set_server(self, address: str, port: int) -> None:
        """Server address of PUSH mode (*Cloud Server Settings*): an IP address and port."""
        ipaddress.ip_address(address)  # a host name needs the "domain" mode: not supported here
        fields = _form_fields(self._page("cloud.html"))
        if "hash" not in fields:
            raise WebError(f"{self.host}: server page not found (is the terminal in PUSH mode?)")
        data = {"cloudserver": address, "cloudport": str(int(port)),
                "proxyserverip": fields.get("proxyserverip", "0.0.0.0"),
                "proxyserverport": fields.get("proxyserverport", "0"), "hash": fields["hash"]}
        page = self._submit("action/deviceset?act=3", data)
        check = _form_fields(self._page("cloud.html"))
        if check.get("cloudserver") != address or check.get("cloudport") != str(int(port)):
            raise WebError(f"{self.host}: server address not saved ({_alert(page) or 'no message'})")

    # -------------------------------------------------------------- password
    def change_password(self, new: str) -> None:
        """Change the web password, then log in again with it (the check). Check it with
        :func:`password_problem` first: the terminal refuses without a reason."""
        problem = password_problem(new)
        if problem:
            raise WebError(f"{self.host}: password refused before sending ({problem})")
        fields = _form_fields(self._page("chgpwd.html"))
        if "hash" not in fields:
            fields["hash"] = _form_fields(self._page("cloud.html")).get("hash", "")
        page = self._submit("action/changepwd", {"oldpassword": self.password, "adminpwd": new,
                                                  "readminpwd": new, "hash": fields["hash"]})
        message = (_alert(page) or "").lower()
        if any(w in message for w in ("fallido", "fail", "échec", "echec", "error")):
            raise WebError(f"{self.host}: the terminal refused the new password ({_alert(page)})")
        self.logout()
        self.password = new
        self.login()          # refused here = not saved: the old password still applies

    # --------------------------------------------------------------- network
    def network(self) -> WebNetwork:
        page = self._page("common.html")
        fields = _form_fields(page)
        dhcp = re.search(r"""var\s+netdhcp\s*=\s*["']?(\d)""", page)
        return WebNetwork(dhcp=bool(dhcp and dhcp[1] == "1") or "netdhcp" in fields,
                          ip=fields.get("ipaddress", ""), netmask=fields.get("subnet", ""),
                          gateway=fields.get("geteway", "0.0.0.0"), dns=fields.get("DNS", "0.0.0.0"))

    def set_network(self, net: WebNetwork) -> None:
        """Change the terminal's IPv4 settings. It takes its new address at once: this
        session ends, the answer may never come. With DHCP the new address is not known
        here: a PUSH terminal tells it by calling its server."""
        data = {"ipaddress": _ip(net.ip, "address"), "subnet": _ip(net.netmask, "netmask"),
                "geteway": _ip(net.gateway or "0.0.0.0", "gateway"), "DNS": _ip(net.dns or "0.0.0.0", "DNS")}
        if not net.dhcp:
            ipaddress.IPv4Network(f"{data['ipaddress']}/{data['subnet']}", strict=False)
        fields = _form_fields(self._page("common.html"))
        if "hash" not in fields:
            raise WebError(f"{self.host}: network page not recognised")
        data["dhcphidden"] = fields.get("dhcphidden", "0")
        data["hash"] = fields["hash"]
        if net.dhcp:
            data["netdhcp"] = "0"        # a ticked checkbox; the page's own value is 0
        try:
            self._submit("action/deviceset?act=1", data)
        except ZKConnectionError:
            pass                         # the terminal already moved
        self.logged_in = False

    # ------------------------------------------------------------- fingerprint
    def finger_settings(self) -> FingerSettings:
        fields = _form_fields(self._page("pc_fingerset.html"))
        try:
            return FingerSettings(**{k: int(fields[f]) for k, (f, _lo, _hi) in _FINGER_FIELDS.items()})
        except (KeyError, ValueError) as ex:
            raise WebError(f"{self.host}: fingerprint page not recognised") from ex

    def set_finger_settings(self, **changes: int) -> bool:
        """Change some fingerprint settings (names of :class:`FingerSettings`). Returns
        ``True`` when the algorithm changed: **the terminal then erases its users,
        fingerprints and logs and restarts** (wait with :func:`wait_web`)."""
        for key, value in changes.items():
            if key not in _FINGER_FIELDS:
                raise ValueError(f"unknown fingerprint setting {key}")
            _f, lo, hi = _FINGER_FIELDS[key]
            if not lo <= int(value) <= hi or (key == "algorithm" and int(value) not in (10, 13)):
                raise ValueError(f"{key} out of range: {value}")
        fields = _form_fields(self._page("pc_fingerset.html"))
        if "hash" not in fields:
            raise WebError(f"{self.host}: fingerprint page not recognised")
        before = fields.get("ZKFPVersion")
        for key, value in changes.items():
            fields[_FINGER_FIELDS[key][0]] = str(int(value))
        wipes = fields.get("ZKFPVersion") != before
        try:
            self._submit("action/PCSysset?act=2", fields)
        except ZKConnectionError:
            if not wipes:
                raise
        if wipes:
            self.logged_in = False
            return True
        now = self.finger_settings()
        bad = [k for k, v in changes.items() if getattr(now, k) != int(v)]
        if bad:
            raise WebError(f"{self.host}: fingerprint settings not saved: {', '.join(bad)}")
        return False

    # ------------------------------------------------------------------- door
    def door_sensor(self) -> Optional[int]:
        """Door contact type: :data:`SENSOR_NONE`, :data:`SENSOR_NO` or :data:`SENSOR_NC`."""
        value = _form_fields(self._page("pc_doormngset.html")).get("TYPE", "")
        return int(value) if value.isdigit() else None

    def set_door_sensor(self, kind: int) -> None:
        if kind not in (SENSOR_NONE, SENSOR_NO, SENSOR_NC):
            raise ValueError(f"unknown door sensor type {kind}")
        fields = _form_fields(self._page("pc_doormngset.html"))
        if "hash" not in fields or "TYPE" not in fields:
            raise WebError(f"{self.host}: door page not recognised")
        fields["TYPE"] = str(kind)      # the whole form goes back, only the contact type changes
        self._submit("action/PCSysset?act=4", fields)
        if self.door_sensor() != kind:
            raise WebError(f"{self.host}: door sensor type not saved")


def wait_web(host: str, timeout: float = 120.0, gone_first: bool = True, port: Optional[int] = None) -> None:
    """Wait for the web page of a restarting terminal: first until it stops answering
    (when ``gone_first``), then until it answers again."""
    deadline = time.monotonic() + timeout
    port = port or WEB_PORT

    def up() -> bool:
        try:
            with socket.create_connection((host, port), 2):
                return True
        except OSError:
            return False

    if gone_first:
        while up() and time.monotonic() < deadline:
            time.sleep(1)
    while not up():
        if time.monotonic() >= deadline:
            raise ZKConnectionError(f"{host}: the terminal did not come back after {timeout:.0f} s")
        time.sleep(2)
    time.sleep(3)  # the web server answers a little before it serves pages


@dataclass
class WebTerminal:
    """A ZKTeco terminal found by its web page (identity needs a login)."""

    ip: str
    title: str


def probe_web(host: str, timeout: float = 2.0) -> Optional[WebTerminal]:
    """``host`` if it serves the ZKTeco terminal login page, else ``None`` (no login)."""
    web = TerminalWeb(host, timeout=timeout)
    try:
        status, _loc, page = web._request("login.html")
    except ZKError:
        return None
    m = re.search(r"(?is)<title>\s*([^<]*)", page)
    title = m[1].strip() if m else ""
    if status == 200 and title == WEB_TITLE and "action/login" in page:
        return WebTerminal(host, title)
    return None


def scan_web(networks: Iterable[str], timeout: float = 0.6, workers: int = 64) -> List[WebTerminal]:
    """Find terminal web pages on ``networks`` (``["192.168.1.0/24"]``): TCP 443 first,
    then the login page of the addresses that answer."""
    from .discovery import _hosts, _port_open

    hosts = _hosts(networks)
    with ThreadPoolExecutor(max_workers=max(1, workers)) as pool:
        open_hosts = [h for h, ok in zip(hosts, pool.map(lambda h: _port_open(h, WEB_PORT, timeout), hosts)) if ok]
    with ThreadPoolExecutor(max_workers=8) as pool:
        return [t for t in pool.map(lambda h: probe_web(h, 4.0), open_hosts) if t is not None]
