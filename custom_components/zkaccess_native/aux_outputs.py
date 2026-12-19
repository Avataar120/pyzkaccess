"""Auxiliary outputs (C3 panels: AUX OUT 1-4; MA500: one).

The device does not report the state of its auxiliary outputs in its status record (code
255): the state shown is the last command sent from Home Assistant, ended by a timer after
a pulse, and corrected by the device's own events 12 (aux output opened) / 13 (closed)
when it sends them (linkage, or echo of a command). In those events the door field holds
the output number.
"""
from __future__ import annotations

from typing import TYPE_CHECKING, Any, Callable

from homeassistant.core import callback
from homeassistant.exceptions import ServiceValidationError
from homeassistant.helpers.dispatcher import async_dispatcher_send
from homeassistant.helpers.event import async_call_later
from pyzkaccess_native.events import EventType

from .const import DOMAIN
from .helpers import signal_aux

if TYPE_CHECKING:
    from .coordinator import ZKCoordinator

#: seconds value meaning "on until switched off" (0 = off, 1-254 = pulse)
AUX_HOLD = 255


class AuxMixin:
    """Auxiliary outputs of a :class:`ZKCoordinator`."""

    aux_state: dict[int, bool]
    _aux_off: dict[int, Callable[[], None]]

    @property
    def aux_count(self: "ZKCoordinator") -> int:
        """Number of auxiliary outputs the device reports (``AuxOutCount``), 0 if unknown."""
        return (self.info.aux_out_count if self.info else None) or 0

    def check_aux(self: "ZKCoordinator", output: int) -> int:
        if not 1 <= output <= self.aux_count:
            raise ServiceValidationError(translation_domain=DOMAIN, translation_key="unknown_aux",
                                         translation_placeholders={"output": str(output),
                                                                   "outputs": str(self.aux_count)})
        return output

    async def async_set_aux(self: "ZKCoordinator", output: int, seconds: int) -> None:
        """Drive an auxiliary output: 0 off, 1-254 pulse of that many seconds, 255 on."""
        self.check_aux(output)
        if not 0 <= seconds <= AUX_HOLD:
            raise ServiceValidationError(translation_domain=DOMAIN, translation_key="aux_seconds")
        await self.async_run(self.client.set_aux_output, output, seconds, refresh=False)
        self._aux_set(output, seconds > 0, seconds if 0 < seconds < AUX_HOLD else None)

    @callback
    def _aux_set(self: "ZKCoordinator", output: int, on: bool, pulse: int | None = None) -> None:
        """Record the state of ``output``; a pulse turns it back off after ``pulse`` seconds."""
        cancel = self._aux_off.pop(output, None)
        if cancel:
            cancel()
        if pulse:
            @callback
            def _end(_now: Any) -> None:
                self._aux_off.pop(output, None)
                self._aux_set(output, False)
            self._aux_off[output] = async_call_later(self.hass, pulse, _end)
        self.aux_state[output] = on
        async_dispatcher_send(self.hass, signal_aux(self.config_entry.entry_id), output)

    @callback
    def _aux_from_event(self: "ZKCoordinator", ev: dict[str, Any]) -> None:
        """Follow the device's events 12 / 13 (aux output opened / closed)."""
        code, output = ev.get("event"), ev.get("door")
        if not output or code not in (EventType.OPEN_AUX_OUTPUT, EventType.CLOSE_AUX_OUTPUT):
            return
        if code == EventType.CLOSE_AUX_OUTPUT:
            self._aux_set(output, False)
        elif output not in self._aux_off:   # the echo of a pulse keeps the pulse's timer
            self._aux_set(output, True)

    def _aux_cancel_timers(self: "ZKCoordinator") -> None:
        for cancel in self._aux_off.values():
            cancel()
        self._aux_off.clear()
