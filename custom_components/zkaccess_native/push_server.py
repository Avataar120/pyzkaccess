"""The PUSH server shared by every PUSH terminal of this integration (one port).

PUSH terminals (F34 Lite in A&C PUSH mode...) connect to Home Assistant instead of being
polled. The server runs in its own threads (``pyzkaccess_native.push.PushServer``), on a
dedicated port: not Home Assistant's own web server, which may be exposed to the Internet.
TLS uses a self-signed certificate generated once (the terminals do not check it).
"""
from __future__ import annotations

import datetime as _dt
import ipaddress
import logging
from pathlib import Path
from typing import Optional

from homeassistant.core import HomeAssistant
from homeassistant.exceptions import HomeAssistantError
from pyzkaccess_native.push import PushServer

from .const import DOMAIN

_LOGGER = logging.getLogger(__name__)
_KEY = f"{DOMAIN}_push"


def _ensure_certificate(folder: Path) -> tuple[str, str]:
    """Self-signed certificate for the TLS side (created once, kept in the config folder)."""
    cert, key = folder / "cert.pem", folder / "key.pem"
    if cert.exists() and key.exists():
        return str(cert), str(key)
    from cryptography import x509
    from cryptography.hazmat.primitives import hashes, serialization
    from cryptography.hazmat.primitives.asymmetric import ec
    from cryptography.x509.oid import NameOID

    folder.mkdir(parents=True, exist_ok=True)
    private = ec.generate_private_key(ec.SECP256R1())
    name = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, "zkaccess-native push server")])
    now = _dt.datetime.now(_dt.timezone.utc)
    certificate = (x509.CertificateBuilder().subject_name(name).issuer_name(name)
                   .public_key(private.public_key()).serial_number(x509.random_serial_number())
                   .not_valid_before(now - _dt.timedelta(days=1)).not_valid_after(now + _dt.timedelta(days=3650))
                   .add_extension(x509.SubjectAlternativeName([x509.IPAddress(ipaddress.ip_address("127.0.0.1"))]),
                                  critical=False)
                   .sign(private, hashes.SHA256()))
    key.write_bytes(private.private_bytes(serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8,
                                          serialization.NoEncryption()))
    key.chmod(0o600)
    cert.write_bytes(certificate.public_bytes(serialization.Encoding.PEM))
    return str(cert), str(key)


class PushServers:
    """One server per port, shared by the config entries (and the config flow)."""

    def __init__(self, hass: HomeAssistant) -> None:
        self.hass = hass
        self._servers: dict[int, PushServer] = {}
        self._users: dict[int, set[str]] = {}

    async def async_acquire(self, port: int, user: str) -> PushServer:
        server = self._servers.get(port)
        if server is None:
            folder = Path(self.hass.config.path(DOMAIN, "push_tls"))

            def start() -> PushServer:
                cert, key = _ensure_certificate(folder)
                srv = PushServer(port=port, certfile=cert, keyfile=key, server_name="zkaccess-native")
                srv.start()
                return srv

            try:
                server = await self.hass.async_add_executor_job(start)
            except OSError as ex:
                raise HomeAssistantError(translation_domain=DOMAIN, translation_key="push_port",
                                         translation_placeholders={"port": str(port), "error": str(ex)}) from ex
            self._servers[port] = server
        self._users.setdefault(port, set()).add(user)
        return server

    async def async_release(self, port: int, user: str) -> None:
        users = self._users.get(port, set())
        users.discard(user)
        if users or port not in self._servers:
            return
        server = self._servers.pop(port)
        self._users.pop(port, None)
        await self.hass.async_add_executor_job(server.stop)
        _LOGGER.debug("PUSH server on port %s stopped", port)

    def get(self, port: int) -> Optional[PushServer]:
        return self._servers.get(port)


def push_servers(hass: HomeAssistant) -> PushServers:
    servers = hass.data.get(_KEY)
    if servers is None:
        servers = hass.data[_KEY] = PushServers(hass)
    return servers
