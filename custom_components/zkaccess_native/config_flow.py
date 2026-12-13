"""Config and options flows."""
from __future__ import annotations

import asyncio
import ipaddress
import time
from collections.abc import Mapping
from typing import Any

import voluptuous as vol
from homeassistant.components import network
from homeassistant.config_entries import SOURCE_RECONFIGURE, ConfigEntry, ConfigFlow, ConfigFlowResult, OptionsFlow
from homeassistant.const import CONF_HOST, CONF_PASSWORD, CONF_PORT
from homeassistant.core import callback
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers.service_info.dhcp import DhcpServiceInfo
from homeassistant.helpers.selector import (SelectOptionDict, SelectSelector, SelectSelectorConfig,
                                            SelectSelectorMode, TextSelector, TextSelectorConfig,
                                            TextSelectorType)
from homeassistant.helpers.event import async_call_later
from pyzkaccess_native import DeviceError, DiscoveredDevice, ZKAccess, ZKError, discover, scan
from pyzkaccess_native import web as zkweb

from .const import (CONF_COPY_FROM, CONF_OPEN_SECONDS, CONF_POLL_INTERVAL, CONF_PROTOCOL, CONF_PUSH_PORT,
                    CONF_RTLOG_FORMAT, CONF_SERIAL, CONF_SYNC_CLOCK, CONF_WEB_PASSWORD, CONF_WEB_USER,
                    DEFAULT_OPEN_SECONDS, DEFAULT_POLL_INTERVAL, DEFAULT_PORT, DEFAULT_PUSH_PORT,
                    DEFAULT_RTLOG_FORMAT, DEFAULT_SYNC_CLOCK, DOMAIN, POLL_INTERVAL_MAX, POLL_INTERVAL_MIN,
                    PROTOCOL_PUSH, PUSH_CONTACT_TIMEOUT_SECONDS, PUSH_RESTART_TIMEOUT_SECONDS, RTLOG_FORMATS)
from .push_server import push_servers


CONF_NETWORKS = "networks"
CONF_DEVICE = "device"
CONF_NEW_PASSWORD = "new_password"
CONF_CONFIRM_PASSWORD = "confirm_password"
CONF_ALGORITHM = "algorithm"
CONF_THRESHOLD = "threshold"
CONF_DOOR_SENSOR = "door_sensor"
CONF_SERVER_ADDRESS = "server_address"
CONF_CONFIRM_ERASE = "confirm_erase"
CONF_NETWORK_MODE = "network_mode"
CONF_IP = "ip"
CONF_NETMASK = "netmask"
CONF_GATEWAY = "gateway"
CONF_DNS = "dns"
NETWORK_KEEP = "keep"
NETWORK_STATIC = "static"
NETWORK_DHCP = "dhcp"
COPY_NONE = "none"
MANUAL = "manual"
#: choices of the device list that are PUSH terminals: "push:<ip>" (found by its web page)
PUSH_WEB = "push:"
#: the flow's hold on the PUSH server is released this long after it ends (the entry takes over)
FLOW_SERVER_GRACE_SECONDS = 120
#: Own networks wider than this are scanned as the /24 around Home Assistant's address.
OWN_NETWORK_MIN_PREFIX = 22


def _probe(host: str, port: int, password: str):
    with ZKAccess(host, port, password, timeout=5) as dev:
        return dev.info()


def _search(networks: list[str], port: int) -> list[DiscoveredDevice]:
    found: dict[str, DiscoveredDevice] = {}
    try:
        for dev in discover(timeout=2.0):              # same subnet, UDP broadcast
            if dev.ip:
                found[dev.ip] = dev
    except OSError:
        pass
    if networks:                                       # any subnet, TCP on the device port
        for dev in scan(networks, port=port):
            found.setdefault(dev.ip, dev)
        # PUSH terminals (F34 Lite...) close TCP 4370 and do not answer the UDP search:
        # they are recognised by their web page.
        for term in zkweb.scan_web(networks):
            found.setdefault(term.ip, DiscoveredDevice(term.ip, None, None, None, None, {"kind": "push_web"}))
    return sorted(found.values(), key=lambda d: tuple(int(x) for x in (d.ip or "0.0.0.0").split(".")))


def _web_info(host: str, user: str, password: str) -> zkweb.WebDeviceInfo:
    with zkweb.TerminalWeb(host, user, password) as session:
        if session.change_required:
            raise zkweb.WebPasswordChangeRequired(host)
        return session.device_info()


def _web_switch(host: str, user: str, password: str) -> None:
    with zkweb.TerminalWeb(host, user, password) as session:
        session.set_device_type(zkweb.PROTOCOL_PUSH, zkweb.DEVICE_AC_PUSH)
    zkweb.wait_web(host, timeout=PUSH_RESTART_TIMEOUT_SECONDS)


def _web_point(host: str, user: str, password: str, address: str, port: int) -> None:
    with zkweb.TerminalWeb(host, user, password) as session:
        info = session.device_info()
        if not info.is_ac_push:
            raise zkweb.WebError(f"{host} is not in A&C PUSH mode")
        if info.server != address or info.server_port != port:
            session.set_server(address, port)


def _web_password(host: str, user: str, password: str, new: str) -> None:
    with zkweb.TerminalWeb(host, user, password) as session:
        session.change_password(new)


def _web_settings(host: str, user: str, password: str) -> dict[str, Any]:
    with zkweb.TerminalWeb(host, user, password) as session:
        info = session.device_info()
        return {"finger": session.finger_settings(), "sensor": session.door_sensor(),
                "network": session.network(), "server": info.server, "server_port": info.server_port}


def _web_apply(host: str, user: str, password: str, finger: dict[str, int], sensor: int | None) -> bool:
    """Write the settings; True when the algorithm changed (terminal wiped and restarted)."""
    with zkweb.TerminalWeb(host, user, password) as session:
        if sensor is not None and session.door_sensor() != sensor:
            session.set_door_sensor(sensor)
        current = session.finger_settings()
        changes = {k: v for k, v in finger.items() if getattr(current, k) != v}
        wiped = session.set_finger_settings(**changes) if changes else False
    if wiped:
        zkweb.wait_web(host, timeout=PUSH_RESTART_TIMEOUT_SECONDS)
    return wiped


def _web_network(host: str, user: str, password: str, net: zkweb.WebNetwork) -> None:
    with zkweb.TerminalWeb(host, user, password) as session:
        session.set_network(net)


async def _own_networks(hass) -> list[str]:
    """Home Assistant's IPv4 networks (a /24 around its address when wider than /22)."""
    out: list[str] = []
    try:
        adapters = await network.async_get_adapters(hass)
    except Exception:  # noqa: BLE001 - search still works with typed networks
        return out
    for adapter in adapters:
        if not adapter.get("enabled"):
            continue
        for ip in adapter.get("ipv4", []):
            prefix = int(ip["network_prefix"])
            if prefix < OWN_NETWORK_MIN_PREFIX:
                prefix = 24
            net = str(ipaddress.ip_network(f"{ip['address']}/{prefix}", strict=False))
            if not net.startswith("127.") and net not in out:
                out.append(net)
    return out


def _label(dev: DiscoveredDevice) -> str:
    name = (dev.device_name or "").strip()
    if dev.raw.get("kind") == "push_web":
        return f"{dev.ip} - ZKTeco terminal, PUSH set-up (web page)"
    if dev.raw.get("auth") == "required":
        return f"{dev.ip} - password required"
    parts = [p for p in (name, dev.serial_number, dev.firmware) if p]
    return f"{dev.ip} - {' · '.join(parts)}" if parts else str(dev.ip)


class ZKAccessConfigFlow(ConfigFlow, domain=DOMAIN):
    VERSION = 1

    def __init__(self) -> None:
        self._found: list[DiscoveredDevice] = []
        self._host: str | None = None
        self._empty_search: list[str] | None = None
        #: PUSH set-up: web login, terminal identity, server port
        self._push: dict[str, Any] = {}
        self._push_info: zkweb.WebDeviceInfo | None = None
        self._task: asyncio.Task | None = None
        self._push_error: str | None = None
        #: port of the PUSH server this flow keeps running (released after the flow)
        self._held_port: int | None = None
        #: what the terminal's web page shows (fingerprint, door, network, server)
        self._settings: dict[str, Any] | None = None

    def _known_networks(self) -> list[str]:
        """The /24 of every device already configured (found again without typing it)."""
        out: list[str] = []
        for entry in self._async_current_entries():
            try:
                net = str(ipaddress.ip_network(f"{entry.data[CONF_HOST]}/24", strict=False))
            except (KeyError, ValueError):
                continue
            if net not in out:
                out.append(net)
        return out

    async def async_step_user(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        """Search: UDP broadcast on Home Assistant's subnet, and a TCP scan of its
        networks, of the networks of the devices already set up, and of the ones typed
        (devices on another subnet / VLAN). When nothing is found the form comes back;
        submitting it again unchanged goes to the manual entry."""
        errors: dict[str, str] = {}
        own = await _own_networks(self.hass)
        default = own + [n for n in self._known_networks() if n not in own]
        searched = default
        if user_input is not None:
            typed = [n.strip() for n in user_input.get(CONF_NETWORKS, "").replace(";", ",").split(",") if n.strip()]
            networks = default + [n for n in typed if n not in default]
            try:
                for net in typed:
                    ipaddress.ip_network(net, strict=False)
                if self._empty_search == networks:      # same search, nothing again: by hand
                    self._host = None
                    return await self.async_step_connect()
                self._found = await self.hass.async_add_executor_job(_search, networks, DEFAULT_PORT)
            except ValueError:
                errors[CONF_NETWORKS] = "invalid_network"
            else:
                if self._found:
                    return await self.async_step_select()
                self._empty_search = networks
                searched = networks
                errors["base"] = "no_devices"
        schema = vol.Schema({vol.Optional(CONF_NETWORKS, default=""): str})
        return self.async_show_form(step_id="user", data_schema=self.add_suggested_values_to_schema(
            schema, user_input or {}), errors=errors,
            description_placeholders={"own": ", ".join(searched) or "-"})

    async def async_step_select(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        configured = {e.unique_id for e in self._async_current_entries()}
        if user_input is not None:
            choice = user_input[CONF_DEVICE]
            if choice.startswith(PUSH_WEB):
                self._host = choice[len(PUSH_WEB):]
                return await self.async_step_push_login()
            dev = next((d for d in self._found if d.ip == choice), None)
            if dev and dev.serial_number in configured:
                return self.async_abort(reason="already_configured")
            self._host = None if choice == MANUAL else choice
            return await self.async_step_connect()
        # Devices already set up stay listed (marked): the search visibly found them.
        configured_hosts = {e.data.get(CONF_HOST) for e in self._async_current_entries()}
        options = [SelectOptionDict(value=(PUSH_WEB if d.raw.get("kind") == "push_web" else "") + d.ip,
                                    label=_label(d) + (" (already configured)" if d.serial_number in configured
                                                       or (d.raw.get("kind") == "push_web"
                                                           and d.ip in configured_hosts) else ""))
                   for d in self._found if d.ip]
        options.append(SelectOptionDict(value=MANUAL, label=MANUAL))
        return self.async_show_form(step_id="select", data_schema=vol.Schema({
            vol.Required(CONF_DEVICE, default=options[0]["value"]): SelectSelector(SelectSelectorConfig(
                options=options, mode=SelectSelectorMode.LIST, translation_key=CONF_DEVICE))}),
            description_placeholders={"count": str(len(self._found))})

    async def async_step_connect(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        errors: dict[str, str] = {}
        if user_input is not None:
            try:
                info = await self.hass.async_add_executor_job(
                    _probe, user_input[CONF_HOST], user_input[CONF_PORT],
                    user_input.get(CONF_PASSWORD, ""))
            except DeviceError as ex:
                errors["base"] = "invalid_auth" if ex.code == -14 else "cannot_connect"
            except (ZKError, OSError):
                errors["base"] = "cannot_connect"
            else:
                serial = info.serial_number or f"{user_input[CONF_HOST]}:{user_input[CONF_PORT]}"
                await self.async_set_unique_id(serial)
                self._abort_if_unique_id_configured(updates=user_input)
                title = (info.device_name or "").strip() or f"ZKTeco {serial}"
                return self.async_create_entry(title=title, data=user_input)
        schema = vol.Schema({
            vol.Required(CONF_HOST): str,
            vol.Required(CONF_PORT, default=DEFAULT_PORT): int,
            vol.Optional(CONF_PASSWORD, default=""): str,
        })
        suggested = user_input or ({CONF_HOST: self._host} if self._host else {})
        return self.async_show_form(step_id="connect", data_schema=self.add_suggested_values_to_schema(
            schema, suggested), errors=errors)

    # ------------------------------------------------------------ DHCP discovery
    async def async_step_dhcp(self, discovery_info: DhcpServiceInfo) -> ConfigFlowResult:
        """A ZKTeco device seen on the network (MAC prefix 00:17:61). A device already set
        up gets its new address; a new one is offered for setup."""
        host = discovery_info.ip
        try:
            info = await self.hass.async_add_executor_job(_probe, host, DEFAULT_PORT, "")
        except DeviceError as ex:
            if ex.code != -14:
                return self.async_abort(reason="cannot_connect")
            info = None                                  # password protected: identified later
        except (ZKError, OSError):
            return await self._async_dhcp_push(host)
        if info and info.serial_number:
            await self.async_set_unique_id(info.serial_number)
            self._abort_if_unique_id_configured(updates={CONF_HOST: host})
        self._host = host
        name = ((info.device_name or "").strip() if info else "") or (info.serial_number if info else None) or host
        self.context["title_placeholders"] = {"name": name}
        return await self.async_step_dhcp_confirm()

    async def _async_dhcp_push(self, host: str) -> ConfigFlowResult:
        """No PullSDK answer: maybe a PUSH terminal (web page). One already set up keeps
        working by itself (it calls Home Assistant): only its address is noted."""
        for entry in self._async_current_entries():
            if entry.data.get(CONF_PROTOCOL) == PROTOCOL_PUSH and entry.data.get(CONF_HOST) == host:
                return self.async_abort(reason="already_configured")
        term = await self.hass.async_add_executor_job(zkweb.probe_web, host)
        if term is None:
            return self.async_abort(reason="cannot_connect")
        await self.async_set_unique_id(f"push-web-{host}")
        self._abort_if_unique_id_configured()
        self._host = host
        self.context["title_placeholders"] = {"name": f"ZKTeco terminal {host}"}
        self._push["dhcp"] = True
        return await self.async_step_dhcp_confirm()

    async def async_step_dhcp_confirm(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        if user_input is not None:
            if self._push.get("dhcp"):
                return await self.async_step_push_login()
            return await self.async_step_connect()
        self._set_confirm_only()
        return self.async_show_form(step_id="dhcp_confirm",
                                    description_placeholders={"host": self._host or ""})

    # ---------------------------------------------------------- PUSH terminals
    # Set-up of a PUSH terminal, all from its web page:
    #   push_login -> [push_password] -> [push_switch -> push_switch_run] -> push_settings
    #   -> push_point -> push_network [-> push_network_run] -> [push_copy] -> push_done
    # Reconfiguration offers a menu that runs one of these parts with the stored login.

    def _web(self) -> tuple[str, str, str]:
        p = self._push
        return p[CONF_HOST], p[CONF_WEB_USER], p[CONF_WEB_PASSWORD]

    def _reconfiguring(self) -> bool:
        return self.source == SOURCE_RECONFIGURE

    async def async_step_push_login(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        """Log in to the terminal's web page and read what the terminal is. The login is
        kept with the entry: settings can be changed and the terminal repaired later."""
        errors: dict[str, str] = {}
        if user_input is not None:
            host = user_input[CONF_HOST].strip()
            self._push.update({CONF_HOST: host, CONF_WEB_USER: user_input[CONF_WEB_USER],
                               CONF_WEB_PASSWORD: user_input[CONF_WEB_PASSWORD],
                               CONF_PUSH_PORT: user_input[CONF_PUSH_PORT]})
            try:
                info = await self.hass.async_add_executor_job(
                    _web_info, host, user_input[CONF_WEB_USER], user_input[CONF_WEB_PASSWORD])
            except zkweb.WebPasswordChangeRequired:
                # a reset terminal blocks everything until a new web password is set: do it
                # first, then read the terminal (its serial, mode...) with the new password.
                self._push_force_change = True
                return await self.async_step_push_password()
            except zkweb.WebAuthError as ex:
                errors["base"] = "web_locked" if "locked" in str(ex) else "web_invalid_auth"
            except (ZKError, OSError):
                errors["base"] = "cannot_connect"
            else:
                if not info.serial_number:
                    errors["base"] = "not_a_terminal"
                else:
                    await self._async_identify(info, host)
                    if user_input[CONF_WEB_PASSWORD] == zkweb.FACTORY_PASSWORD:
                        return await self.async_step_push_password()
                    return await self._async_after_password()
        schema = vol.Schema({
            vol.Required(CONF_HOST): str,
            vol.Required(CONF_WEB_USER, default=zkweb.DEFAULT_USER): str,
            vol.Required(CONF_WEB_PASSWORD): str,
            vol.Required(CONF_PUSH_PORT, default=DEFAULT_PUSH_PORT): vol.All(int, vol.Range(min=1024, max=65535)),
        })
        suggested = {k: v for k, v in (user_input or {}).items() if k != CONF_WEB_PASSWORD} or {
            k: v for k, v in ({CONF_HOST: self._host, CONF_WEB_USER: self._push.get(CONF_WEB_USER),
                               CONF_PUSH_PORT: self._push.get(CONF_PUSH_PORT)}).items() if v}
        if CONF_WEB_PASSWORD not in suggested and not self._reconfiguring():
            suggested[CONF_WEB_PASSWORD] = zkweb.FACTORY_PASSWORD   # most terminals ship with it
        return self.async_show_form(step_id="push_login", data_schema=self.add_suggested_values_to_schema(
            schema, suggested), errors=errors,
            description_placeholders={"host": self._push.get(CONF_HOST) or self._host or ""})

    async def _async_identify(self, info: zkweb.WebDeviceInfo, host: str) -> None:
        """Record what the terminal is and guard against adding it twice / reconfiguring
        onto the wrong one."""
        self._push_info = info
        await self.async_set_unique_id(info.serial_number, raise_on_progress=False)
        if self._reconfiguring():
            self._abort_if_unique_id_mismatch(reason="wrong_device")
        else:
            self._abort_if_unique_id_configured(updates={CONF_HOST: host})
        self.context["title_placeholders"] = {"name": info.device_name or info.serial_number}

    async def _async_after_password(self) -> ConfigFlowResult:
        info = self._push_info
        assert info is not None
        if not info.is_ac_push:
            return await self.async_step_push_switch()
        return await self.async_step_push_settings()

    async def async_step_push_password(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        """New web password. Offered when the factory one is in use or from the menu, and
        **required** when the terminal demands one (fresh from factory / just reset)."""
        errors: dict[str, str] = {}
        factory = self._push.get(CONF_WEB_PASSWORD) == zkweb.FACTORY_PASSWORD
        forced = getattr(self, "_push_force_change", False)
        if user_input is not None:
            new = user_input.get(CONF_NEW_PASSWORD, "")
            if not new and factory and not forced and not self._reconfiguring():
                return await self._async_after_password()            # kept, on purpose
            problem = zkweb.password_problem(new) if new else "length"
            if problem:
                errors[CONF_NEW_PASSWORD] = f"password_{problem}"
            elif new != user_input.get(CONF_CONFIRM_PASSWORD):
                errors[CONF_CONFIRM_PASSWORD] = "password_mismatch"
            else:
                try:
                    await self.hass.async_add_executor_job(_web_password, *self._web(), new)
                except zkweb.WebAuthError:
                    errors["base"] = "web_password_unconfirmed"
                except zkweb.WebError:
                    errors["base"] = "web_password_refused"
                except (ZKError, OSError):
                    errors["base"] = "cannot_connect"
                else:
                    self._push[CONF_WEB_PASSWORD] = new
                    if forced:
                        # the terminal was unreadable until now: read it with the new password
                        self._push_force_change = False
                        try:
                            info = await self.hass.async_add_executor_job(_web_info, *self._web())
                        except (ZKError, OSError):
                            return self.async_abort(reason="cannot_connect")
                        if not info.serial_number:
                            return self.async_abort(reason="not_a_terminal")
                        await self._async_identify(info, self._push[CONF_HOST])
                        return await self._async_after_password()
                    if self._reconfiguring():
                        return self._async_update_entry()
                    return await self._async_after_password()
        schema = vol.Schema({vol.Optional(CONF_NEW_PASSWORD): TextSelector(
                                 TextSelectorConfig(type=TextSelectorType.PASSWORD)),
                             vol.Optional(CONF_CONFIRM_PASSWORD): TextSelector(
                                 TextSelectorConfig(type=TextSelectorType.PASSWORD))})
        return self.async_show_form(step_id="push_password", data_schema=schema, errors=errors,
                                    description_placeholders={"host": self._push[CONF_HOST],
                                                              "specials": zkweb.PASSWORD_SPECIALS})

    async def async_step_push_switch(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        """The terminal is not in A&C PUSH mode: switching erases it. Confirmation first."""
        info = self._push_info
        assert info is not None
        if user_input is not None:
            return await self.async_step_push_switch_run()
        mode = {zkweb.PROTOCOL_BEST: "BEST (cloud)"}.get(info.protocol or 0) or (
            "T&A PUSH" if info.device_type == zkweb.DEVICE_TA_PUSH else "?")
        return self.async_show_form(step_id="push_switch", data_schema=vol.Schema({}),
                                    description_placeholders={"name": info.device_name or "", "mode": mode,
                                                              "host": self._push[CONF_HOST]})

    async def async_step_push_switch_run(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        if self._task is None:
            async def switch() -> None:
                await self.hass.async_add_executor_job(_web_switch, *self._web())
            self._task = self.hass.async_create_task(switch())
        if not self._task.done():
            return self.async_show_progress(step_id="push_switch_run", progress_action="push_switch",
                                            progress_task=self._task,
                                            description_placeholders={"host": self._push[CONF_HOST]})
        task, self._task = self._task, None
        try:
            task.result()
        except (ZKError, OSError) as ex:
            self._push_error = str(ex)
            return self.async_show_progress_done(next_step_id="push_failed")
        self._push["wiped"] = True
        return self.async_show_progress_done(next_step_id="push_settings")

    async def async_step_push_settings(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        """Fingerprint algorithm, 1:N threshold, door contact, and the address and port the
        terminal calls (Home Assistant's address seen from the terminal, editable)."""
        errors: dict[str, str] = {}
        if self._settings is None:
            try:
                self._settings = await self.hass.async_add_executor_job(_web_settings, *self._web())
            except zkweb.WebAuthError as ex:
                return self.async_abort(reason="web_locked" if "locked" in str(ex) else "web_invalid_auth")
            except (ZKError, OSError) as ex:
                self._push_error = str(ex)
                return await self.async_step_push_failed()
        current = self._settings
        finger: zkweb.FingerSettings = current["finger"]
        if not self._push.get("address"):
            self._push["address"] = await network.async_get_source_ip(self.hass, target_ip=self._push[CONF_HOST])
        if user_input is not None:
            algorithm = int(user_input[CONF_ALGORITHM])
            try:
                ipaddress.IPv4Address(user_input[CONF_SERVER_ADDRESS].strip())
            except ValueError:
                errors[CONF_SERVER_ADDRESS] = "invalid_address"
            if (algorithm != finger.algorithm and not self._push.get("wiped")
                    and not user_input.get(CONF_CONFIRM_ERASE)):
                errors[CONF_CONFIRM_ERASE] = "erase_not_confirmed"
            if not errors:
                self._push.update({"address": user_input[CONF_SERVER_ADDRESS].strip(),
                                   CONF_PUSH_PORT: user_input[CONF_PUSH_PORT],
                                   "finger": {"algorithm": algorithm,
                                              "threshold_1ton": int(user_input[CONF_THRESHOLD]),
                                              # set-up: 1:1 threshold and sensor sensitivity at their
                                              # most tolerant too (kept as they are on reconfiguration)
                                              **({"threshold_1to1": 35, "sensitivity": 2}
                                                 if not self._reconfiguring() else {})},
                                   "sensor": int(user_input[CONF_DOOR_SENSOR])})
                return await self.async_step_push_point()
        # New terminal: ZKFinger 10 (templates shared with PullSDK readers such as the MA500)
        # and the most tolerant matching (on the F34 Lite a higher threshold accepts more).
        setup = not self._reconfiguring()
        algorithm_default = "10" if setup else str(finger.algorithm)
        threshold_default = 50 if setup else finger.threshold_1ton
        schema = vol.Schema({
            vol.Required(CONF_ALGORITHM, default=algorithm_default): SelectSelector(SelectSelectorConfig(
                options=["10", "13"], mode=SelectSelectorMode.LIST, translation_key=CONF_ALGORITHM)),
            vol.Required(CONF_THRESHOLD, default=threshold_default): vol.All(
                vol.Coerce(int), vol.Range(min=25, max=50)),
            vol.Required(CONF_DOOR_SENSOR, default=str(current["sensor"] if current["sensor"] is not None
                                                       else zkweb.SENSOR_NONE)): SelectSelector(
                SelectSelectorConfig(options=["0", "1", "2"], mode=SelectSelectorMode.LIST,
                                     translation_key=CONF_DOOR_SENSOR)),
            vol.Required(CONF_SERVER_ADDRESS, default=self._push["address"]): str,
            vol.Required(CONF_PUSH_PORT, default=self._push[CONF_PUSH_PORT]): vol.All(
                int, vol.Range(min=1024, max=65535)),
            vol.Optional(CONF_CONFIRM_ERASE, default=False): bool,
        })
        return self.async_show_form(step_id="push_settings", data_schema=self.add_suggested_values_to_schema(
            schema, user_input or {}), errors=errors,
            description_placeholders={"host": self._push[CONF_HOST], "algorithm": str(finger.algorithm),
                                      "server": f"{current['server'] or '-'}:{current['server_port'] or '-'}"})

    async def async_step_push_point(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        """Apply the settings, write the server address into the terminal and wait for its
        first contact."""
        if self._task is None:
            self._task = self.hass.async_create_task(self._async_point_and_wait())
        if not self._task.done():
            return self.async_show_progress(step_id="push_point", progress_action="push_point",
                                            progress_task=self._task,
                                            description_placeholders={"host": self._push["address"],
                                                                      "port": str(self._push[CONF_PUSH_PORT])})
        task, self._task = self._task, None
        try:
            task.result()
        except (HomeAssistantError, ZKError, OSError, TimeoutError) as ex:
            self._push_error = str(ex) or "timeout"
            return self.async_show_progress_done(next_step_id="push_failed")
        if self._reconfiguring():
            return self.async_show_progress_done(next_step_id="push_saved")
        return self.async_show_progress_done(next_step_id="push_network")

    async def _async_channel(self, port: int):
        """The PUSH server on ``port`` (kept running while the flow lasts) and the channel
        of this terminal on it."""
        info = self._push_info
        assert info is not None and info.serial_number
        servers = push_servers(self.hass)
        owner = f"flow-{self.flow_id}"
        if self._held_port != port:
            server = await servers.async_acquire(port, owner)
            if self._held_port is not None:
                await servers.async_release(self._held_port, owner)
            self._held_port = port
        else:
            server = servers.get(port)
        return server.attach(info.serial_number)

    async def _async_wait_contact(self, channel, since: float, ip: str | None = None,
                                  timeout: float = PUSH_CONTACT_TIMEOUT_SECONDS) -> None:
        """Wait for a request of the terminal made after ``since`` (from ``ip`` if given)."""
        deadline = time.monotonic() + timeout
        while (channel.last_seen is None or channel.last_seen <= since
               or (ip is not None and channel.ip != ip)):
            if time.monotonic() > deadline:
                where = f" from {ip}" if ip else ""
                raise TimeoutError(f"the terminal did not call {self._push['address']}:"
                                   f"{self._push[CONF_PUSH_PORT]}{where} within {timeout:.0f} s")
            await asyncio.sleep(1)

    async def _async_point_and_wait(self) -> None:
        p = self._push
        channel = await self._async_channel(p[CONF_PUSH_PORT])
        wiped = await self.hass.async_add_executor_job(
            _web_apply, *self._web(), p.get("finger") or {}, p.get("sensor"))
        if wiped:
            p["wiped"] = True
        await self.hass.async_add_executor_job(_web_point, *self._web(), p["address"], p[CONF_PUSH_PORT])
        since = time.monotonic()
        await self._async_wait_contact(channel, since)

    async def async_step_push_network(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        """Keep the terminal's address, or give it a fixed one, or let a DHCP server give it."""
        errors: dict[str, str] = {}
        if self._settings is None or self._settings.get("network") is None:
            try:
                self._settings = await self.hass.async_add_executor_job(_web_settings, *self._web())
            except (ZKError, OSError) as ex:
                self._push_error = str(ex)
                return await self.async_step_push_failed()
        net: zkweb.WebNetwork = self._settings["network"]
        if user_input is not None:
            mode = user_input[CONF_NETWORK_MODE]
            if mode == NETWORK_KEEP:
                return await self._async_after_network()
            wanted = zkweb.WebNetwork(mode == NETWORK_DHCP, user_input.get(CONF_IP, net.ip),
                                      user_input.get(CONF_NETMASK, net.netmask),
                                      user_input.get(CONF_GATEWAY) or "0.0.0.0", user_input.get(CONF_DNS) or "0.0.0.0")
            for key, value in ((CONF_IP, wanted.ip), (CONF_NETMASK, wanted.netmask),
                               (CONF_GATEWAY, wanted.gateway), (CONF_DNS, wanted.dns)):
                try:
                    ipaddress.IPv4Address(str(value).strip())
                except ValueError:
                    errors[key] = "invalid_address"
            if not errors and mode == NETWORK_STATIC:
                try:
                    if wanted.netmask.strip() == "0.0.0.0":
                        raise ValueError
                    ipaddress.IPv4Network(f"{wanted.ip.strip()}/{wanted.netmask.strip()}", strict=False)
                except ValueError:
                    errors[CONF_NETMASK] = "invalid_address"
            if not errors:
                self._push["network"] = wanted
                return await self.async_step_push_network_run()
        schema = vol.Schema({
            vol.Required(CONF_NETWORK_MODE, default=NETWORK_KEEP): SelectSelector(SelectSelectorConfig(
                options=[NETWORK_KEEP, NETWORK_STATIC, NETWORK_DHCP], mode=SelectSelectorMode.LIST,
                translation_key=CONF_NETWORK_MODE)),
            vol.Optional(CONF_IP, default=net.ip): str,
            vol.Optional(CONF_NETMASK, default=net.netmask): str,
            vol.Optional(CONF_GATEWAY, default=net.gateway): str,
            vol.Optional(CONF_DNS, default=net.dns): str,
        })
        return self.async_show_form(step_id="push_network", data_schema=self.add_suggested_values_to_schema(
            schema, user_input or {}), errors=errors,
            description_placeholders={"host": self._push[CONF_HOST],
                                      "mode": "DHCP" if net.dhcp else "static"})

    async def async_step_push_network_run(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        if self._task is None:
            self._task = self.hass.async_create_task(self._async_network_and_follow())
        if not self._task.done():
            net = self._push["network"]
            return self.async_show_progress(step_id="push_network_run", progress_action="push_network",
                                            progress_task=self._task,
                                            description_placeholders={"host": "DHCP" if net.dhcp else net.ip})
        task, self._task = self._task, None
        try:
            task.result()
        except (HomeAssistantError, ZKError, OSError, TimeoutError) as ex:
            self._push_error = str(ex) or "timeout"
            return self.async_show_progress_done(next_step_id="push_failed")
        if self._reconfiguring():
            return self.async_show_progress_done(next_step_id="push_saved")
        return self.async_show_progress_done(next_step_id="push_copy")

    async def _async_network_and_follow(self) -> None:
        """Change the address; the terminal is followed through its calls to the server
        (with DHCP its new address is only known that way)."""
        p = self._push
        net: zkweb.WebNetwork = p["network"]
        channel = await self._async_channel(p[CONF_PUSH_PORT])
        await self.hass.async_add_executor_job(_web_network, *self._web(), net)
        since = time.monotonic()
        await self._async_wait_contact(channel, since, None if net.dhcp else net.ip,
                                       timeout=PUSH_RESTART_TIMEOUT_SECONDS)
        if net.dhcp:
            # the first calls may still come from the old address: wait for a stable one
            await asyncio.sleep(3)
            await self._async_wait_contact(channel, time.monotonic(), None, timeout=PUSH_RESTART_TIMEOUT_SECONDS)
        p[CONF_HOST] = channel.ip
        self._settings = None

    async def _async_after_network(self) -> ConfigFlowResult:
        if self._reconfiguring():
            return self._async_update_entry()
        return await self.async_step_push_copy()

    async def async_step_push_copy(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        """Copy the people of a reader already set up (fingerprints only between readers
        using the same algorithm)."""
        sources = [e for e in self.hass.config_entries.async_loaded_entries(DOMAIN)
                   if getattr(e, "runtime_data", None) is not None and e.unique_id != self.unique_id]
        if not sources:
            return await self.async_step_push_done()
        if user_input is not None:
            choice = user_input[CONF_COPY_FROM]
            self._push[CONF_COPY_FROM] = None if choice == COPY_NONE else choice
            if self._reconfiguring():
                # the copy runs when the entry starts again (same code as after a set-up)
                entry = self._get_reconfigure_entry()
                data = dict(entry.data)
                if self._push[CONF_COPY_FROM]:
                    data[CONF_COPY_FROM] = self._push[CONF_COPY_FROM]
                return self.async_update_and_abort(entry, data=data)
            return await self.async_step_push_done()
        options = [SelectOptionDict(value=COPY_NONE, label=COPY_NONE)] + [
            SelectOptionDict(value=e.entry_id, label=e.title) for e in sources]
        algo = (self._push.get("finger") or {}).get("algorithm")
        if algo is None and self._reconfiguring():
            from .copy_people import algorithm
            algo = algorithm(getattr(self._get_reconfigure_entry(), "runtime_data", None))
        return self.async_show_form(step_id="push_copy", data_schema=vol.Schema({
            vol.Required(CONF_COPY_FROM, default=COPY_NONE): SelectSelector(SelectSelectorConfig(
                options=options, mode=SelectSelectorMode.LIST, translation_key=CONF_COPY_FROM))}),
            description_placeholders={"algorithm": str(algo or "?")})

    def _entry_data(self) -> dict[str, Any]:
        info = self._push_info
        assert info is not None and info.serial_number
        p = self._push
        return {CONF_PROTOCOL: PROTOCOL_PUSH, CONF_SERIAL: info.serial_number, CONF_HOST: p[CONF_HOST],
                CONF_PUSH_PORT: p[CONF_PUSH_PORT], CONF_WEB_USER: p[CONF_WEB_USER],
                CONF_WEB_PASSWORD: p[CONF_WEB_PASSWORD]}

    async def async_step_push_done(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        info = self._push_info
        assert info is not None and info.serial_number
        data = self._entry_data()
        if self._reconfiguring():
            return self._async_update_entry()
        if self._push.get(CONF_COPY_FROM):
            data[CONF_COPY_FROM] = self._push[CONF_COPY_FROM]
        await self.async_set_unique_id(info.serial_number, raise_on_progress=False)
        self._abort_if_unique_id_configured(updates=data)
        return self.async_create_entry(title=(info.device_name or "").strip() or f"ZKTeco {info.serial_number}",
                                       data=data)

    async def async_step_push_saved(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        return self._async_update_entry()

    def _async_update_entry(self) -> ConfigFlowResult:
        entry = self._get_reconfigure_entry()
        data = {**entry.data, CONF_HOST: self._push[CONF_HOST], CONF_PUSH_PORT: self._push[CONF_PUSH_PORT],
                CONF_WEB_USER: self._push[CONF_WEB_USER], CONF_WEB_PASSWORD: self._push[CONF_WEB_PASSWORD]}
        return self.async_update_and_abort(entry, data=data)

    @callback
    def async_remove(self) -> None:
        """The flow ended (entry created, failure, dialog closed): let the PUSH server go a
        little later, so a new entry takes it over without the terminal losing it."""
        if self._task is not None and not self._task.done():
            self._task.cancel()
        port, self._held_port = self._held_port, None
        if port is None:
            return
        servers, owner = push_servers(self.hass), f"flow-{self.flow_id}"

        async def release(_now) -> None:
            await servers.async_release(port, owner)
        async_call_later(self.hass, FLOW_SERVER_GRACE_SECONDS, release)

    async def async_step_push_failed(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        return self.async_abort(reason="push_failed", description_placeholders={"error": self._push_error or "?"})

    # ------------------------------------------------- reconfiguration of a PUSH terminal
    async def _async_reconfigure_push(self, entry: ConfigEntry) -> ConfigFlowResult:
        self._host = entry.data.get(CONF_HOST)
        self._push = {CONF_HOST: entry.data.get(CONF_HOST), CONF_PUSH_PORT: entry.data.get(
            CONF_PUSH_PORT, DEFAULT_PUSH_PORT), CONF_WEB_USER: entry.data.get(CONF_WEB_USER, zkweb.DEFAULT_USER),
            CONF_WEB_PASSWORD: entry.data.get(CONF_WEB_PASSWORD)}
        if not entry.data.get(CONF_WEB_PASSWORD):
            # set up before the login was kept: log in once (nothing is erased)
            return await self.async_step_push_login()
        await self.async_set_unique_id(entry.unique_id, raise_on_progress=False)
        return await self.async_step_push_menu()

    async def async_step_push_menu(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        entry = self._get_reconfigure_entry()
        self._push_info = zkweb.WebDeviceInfo(entry.data[CONF_HOST], serial_number=entry.data[CONF_SERIAL],
                                              protocol=zkweb.PROTOCOL_PUSH, device_type=zkweb.DEVICE_AC_PUSH)
        return self.async_show_menu(step_id="push_menu",
                                    menu_options=["push_settings", "push_network", "push_password", "push_copy",
                                                  "push_login"],
                                    description_placeholders={"host": self._push[CONF_HOST]})

    # ------------------------------------------------- new address, new password
    async def async_step_reconfigure(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        """Change the address, port or password of a device already set up (everything else,
        people, phones, history, is kept)."""
        entry = self._get_reconfigure_entry()
        if entry.data.get(CONF_PROTOCOL) == PROTOCOL_PUSH:
            # The terminal calls Home Assistant: its settings are changed from its web page.
            return await self._async_reconfigure_push(entry)
        errors: dict[str, str] = {}
        if user_input is not None:
            data = {**entry.data, **user_input}
            errors, info = await self._check(data)
            if not errors:
                if info.serial_number and entry.unique_id and info.serial_number != entry.unique_id:
                    return self.async_abort(reason="wrong_device")
                return self.async_update_and_abort(entry, data=data)
        schema = vol.Schema({
            vol.Required(CONF_HOST): str,
            vol.Required(CONF_PORT): int,
            vol.Optional(CONF_PASSWORD, default=""): str,
        })
        return self.async_show_form(step_id="reconfigure", data_schema=self.add_suggested_values_to_schema(
            schema, user_input or dict(entry.data)), errors=errors)

    async def async_step_reauth(self, entry_data: Mapping[str, Any]) -> ConfigFlowResult:
        return await self.async_step_reauth_confirm()

    async def async_step_reauth_confirm(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        """The device refuses the communication password: ask for the new one."""
        entry = self._get_reauth_entry()
        errors: dict[str, str] = {}
        if user_input is not None:
            data = {**entry.data, CONF_PASSWORD: user_input.get(CONF_PASSWORD, "")}
            errors, _info = await self._check(data)
            if not errors:
                return self.async_update_and_abort(entry, data=data)
        return self.async_show_form(step_id="reauth_confirm", data_schema=vol.Schema({
            vol.Optional(CONF_PASSWORD, default=""): str}), errors=errors,
            description_placeholders={"host": entry.data.get(CONF_HOST, "")})

    async def _check(self, data: Mapping[str, Any]):
        try:
            info = await self.hass.async_add_executor_job(
                _probe, data[CONF_HOST], data[CONF_PORT], data.get(CONF_PASSWORD, ""))
        except DeviceError as ex:
            return {"base": "invalid_auth" if ex.code == -14 else "cannot_connect"}, None
        except (ZKError, OSError):
            return {"base": "cannot_connect"}, None
        return {}, info

    @staticmethod
    @callback
    def async_get_options_flow(config_entry: ConfigEntry) -> OptionsFlow:
        return ZKAccessOptionsFlow()


class ZKAccessOptionsFlow(OptionsFlow):
    async def async_step_init(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        if user_input is not None:
            return self.async_create_entry(data=user_input)
        opts = self.config_entry.options
        return self.async_show_form(step_id="init", data_schema=vol.Schema({
            vol.Required(CONF_POLL_INTERVAL, default=opts.get(CONF_POLL_INTERVAL, DEFAULT_POLL_INTERVAL)):
                vol.All(vol.Coerce(float), vol.Range(min=POLL_INTERVAL_MIN, max=POLL_INTERVAL_MAX)),
            vol.Required(CONF_OPEN_SECONDS, default=opts.get(CONF_OPEN_SECONDS, DEFAULT_OPEN_SECONDS)):
                vol.All(int, vol.Range(min=1, max=254)),
            vol.Required(CONF_SYNC_CLOCK, default=opts.get(CONF_SYNC_CLOCK, DEFAULT_SYNC_CLOCK)): bool,
            vol.Required(CONF_RTLOG_FORMAT, default=opts.get(CONF_RTLOG_FORMAT, DEFAULT_RTLOG_FORMAT)):
                SelectSelector(SelectSelectorConfig(options=list(RTLOG_FORMATS), mode=SelectSelectorMode.DROPDOWN,
                                                    translation_key=CONF_RTLOG_FORMAT)),
        }), description_placeholders={"detected": self._detected()})

    def _detected(self) -> str:
        coord = getattr(self.config_entry, "runtime_data", None)
        size = getattr(getattr(coord, "client", None), "detected_rtlog_format", None)
        return str(size) if size else "—"
