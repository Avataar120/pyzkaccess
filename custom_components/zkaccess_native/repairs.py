"""Repairs: a PUSH terminal that stopped calling Home Assistant.

The usual cause is a new address of Home Assistant (or a new port): the terminal keeps
calling the old one. With the web login kept in the entry, the fix writes Home Assistant's
current address into the terminal again.
"""
from __future__ import annotations

import time
from typing import Any

import voluptuous as vol
from homeassistant import data_entry_flow
from homeassistant.components import network
from homeassistant.components.repairs import RepairsFlow
from homeassistant.config_entries import ConfigEntryState
from homeassistant.core import HomeAssistant
from homeassistant.helpers import issue_registry as ir
from pyzkaccess_native import ZKError
from pyzkaccess_native import web as zkweb
from homeassistant.const import CONF_HOST

from .const import (CONF_PUSH_PORT, CONF_WEB_PASSWORD, CONF_WEB_USER, DEFAULT_PUSH_PORT, DOMAIN,
                    PUSH_ISSUE_SECONDS)

#: setup retries of PUSH entries whose terminal never called: entry_id -> since (monotonic)
_WAITING = f"{DOMAIN}_push_waiting"


def issue_id(entry_id: str) -> str:
    return f"unreachable_{entry_id}"


def create_push_issue(hass: HomeAssistant, entry: Any, minutes: int) -> None:
    """"Terminal not calling": fixable when the web login is kept, otherwise only explained."""
    fixable = bool(entry.data.get(CONF_WEB_PASSWORD))
    ir.async_create_issue(
        hass, DOMAIN, issue_id(entry.entry_id), is_fixable=fixable,
        severity=ir.IssueSeverity.WARNING,
        translation_key="push_not_calling" if fixable else "push_not_calling_manual",
        data={"entry_id": entry.entry_id},
        translation_placeholders={"name": entry.title.strip() or str(entry.unique_id),
                                  "host": entry.data.get(CONF_HOST, "?"), "minutes": str(minutes)})


def note_setup_waiting(hass: HomeAssistant, entry: Any) -> None:
    """A PUSH entry could not start (the terminal did not call): repair issue after a while."""
    since = hass.data.setdefault(_WAITING, {}).setdefault(entry.entry_id, time.monotonic())
    if time.monotonic() - since > PUSH_ISSUE_SECONDS:
        create_push_issue(hass, entry, PUSH_ISSUE_SECONDS // 60)


def note_setup_done(hass: HomeAssistant, entry: Any) -> None:
    if hass.data.get(_WAITING, {}).pop(entry.entry_id, None) is not None:
        ir.async_delete_issue(hass, DOMAIN, issue_id(entry.entry_id))


def _point(host: str, user: str, password: str, address: str, port: int) -> None:
    with zkweb.TerminalWeb(host, user, password) as session:
        session.set_server(address, port)


class PushNotCallingFlow(RepairsFlow):
    def __init__(self, entry_id: str) -> None:
        self.entry_id = entry_id

    async def async_step_init(self, user_input: dict[str, str] | None = None) -> data_entry_flow.FlowResult:
        return await self.async_step_confirm()

    async def async_step_confirm(self, user_input: dict[str, str] | None = None) -> data_entry_flow.FlowResult:
        entry = self.hass.config_entries.async_get_entry(self.entry_id)
        if entry is None:
            return self.async_abort(reason="entry_gone")
        host = entry.data.get(CONF_HOST, "")
        port = entry.data.get(CONF_PUSH_PORT, DEFAULT_PUSH_PORT)
        address = await network.async_get_source_ip(self.hass, target_ip=host)
        errors: dict[str, str] = {}
        if user_input is not None:
            try:
                await self.hass.async_add_executor_job(
                    _point, host, entry.data.get(CONF_WEB_USER, zkweb.DEFAULT_USER),
                    entry.data.get(CONF_WEB_PASSWORD, ""), address, port)
            except zkweb.WebAuthError:
                errors["base"] = "web_invalid_auth"
            except (ZKError, OSError, ValueError):
                errors["base"] = "cannot_connect"
            else:
                if entry.state is not ConfigEntryState.LOADED:
                    self.hass.config_entries.async_schedule_reload(entry.entry_id)
                return self.async_create_entry(data={})
        return self.async_show_form(step_id="confirm", data_schema=vol.Schema({}), errors=errors,
                                    description_placeholders={"name": entry.title, "host": host,
                                                              "minutes": str(PUSH_ISSUE_SECONDS // 60),
                                                              "address": f"{address}:{port}"})


async def async_create_fix_flow(hass: HomeAssistant, issue_id: str,
                                data: dict[str, Any] | None) -> RepairsFlow:
    return PushNotCallingFlow((data or {}).get("entry_id", ""))
