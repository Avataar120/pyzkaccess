"""Masking of sensitive data in the logs.

DEBUG logs are meant to be pasted in public issues, so they never show:

* card numbers: only their last 4 digits (``****3260``), enough to tell two
  cards apart without being able to clone one;
* passwords (user passwords, the device communication password): ``***``;
* fingerprint templates: only their size and a short hash;
* the raw content of frames carrying records (table reads and writes, the
  real-time log, buffered answers): only their length. The decoded rows and
  the real-time log are logged separately, masked.
"""
from __future__ import annotations

import hashlib
from typing import Any

from .events import STATUS_EVENT
from .protocol import Command, Reply

#: Card number fields, in any case (``CardNo`` in ``user``, ``Cardno`` in ``transaction``).
_CARD_FIELDS = frozenset({"cardno", "card"})


def is_secret_field(name: str) -> bool:
    """Fields never logged, whatever their value (passwords, communication keys)."""
    low = name.lower().lstrip("~")
    return "password" in low or "pwd" in low or low in ("comkey", "commkey")


def mask_card(value: Any) -> str:
    """``8083260`` -> ``****3260``. Empty values (0, ``""``) are kept as they are."""
    text = str(value).strip()
    if text in ("", "0"):
        return text
    return "****" + text[-4:]


def log_value(name: str, value: Any) -> Any:
    """Loggable form of a table field."""
    if isinstance(value, (bytes, bytearray)):
        return f"<{len(value)} bytes sha256:{hashlib.sha256(value).hexdigest()[:16]}>" if value else "<empty>"
    if value in (None, "", 0):
        return value
    if is_secret_field(name):
        return "***"
    if name.lower() in _CARD_FIELDS:
        return mask_card(value)
    return value


def params_text(text: str) -> str:
    """``ComPwd=1234,LockCount=1`` -> ``ComPwd=***,LockCount=1``."""
    out = []
    for item in text.split(","):
        key, sep, value = item.partition("=")
        out.append(f"{key}=***" if sep and value and is_secret_field(key.strip()) else item)
    return ",".join(out)


def push_command(text: str) -> str:
    """A PUSH command or record line, masked: ``DATA UPDATE user CardNo=8083260\tPin=1``
    -> ``DATA UPDATE user CardNo=****3260\tPin=1``; templates become their size and hash,
    ``SET OPTIONS ComPwd=1,...`` hides the password."""
    import base64
    import binascii
    out = []
    for word in text.split(" "):
        items = []
        for item in word.split("\t"):
            key, sep, value = item.partition("=")
            k = key.strip().lower()
            if not sep or not value:
                items.append(item)
            elif "," in value:
                items.append(params_text(item))
            elif k in ("template", "tmp"):
                try:
                    raw = base64.b64decode(value + "=" * (-len(value) % 4))
                except (binascii.Error, ValueError):
                    raw = value.encode()
                items.append(f"{key}={log_value('template', raw)}")
            else:
                items.append(f"{key}={log_value(key.strip(), value)}")
        out.append("\t".join(items))
    return " ".join(out)


def rtlog_hex(data: bytes, size: int) -> str:
    """Real-time log as hex, one group per record, card numbers masked.

    Bytes 0-3 of an access event hold the card number (0 when none was used);
    in a door status record they are the alarm states and stay readable.
    """
    groups = []
    for i in range(0, len(data), size):
        rec = data[i:i + size]
        card = int.from_bytes(rec[0:4], "little") if len(rec) >= 4 else 0
        if len(rec) == size and rec[size - 6] != STATUS_EVENT and card:
            groups.append(f"[card {mask_card(card)}]" + rec[4:].hex())
        elif len(rec) < size and card:
            groups.append("[4 bytes hidden]" + rec[4:].hex())
        else:
            groups.append(rec.hex())
    return " ".join(groups)


#: Requests whose data is hidden: passwords (connect requests), records, record conditions.
_HIDDEN_REQUESTS = frozenset({Command.CONNECT, Command.CONNECT_SESSIONLESS, Command.CONNECT_AREA,
                              Command.SET_DATA, Command.GET_DATA, Command.DELETE_DATA})
#: Answers whose data is hidden: records (directly, buffered, or in the real-time log).
_HIDDEN_ANSWERS = frozenset({Command.GET_DATA, Command.BUFFER_READ, Command.RTLOG_BINARY,
                             Command.RTLOG_KEYVALUE})
_PARAM_COMMANDS = frozenset({Command.GET_PARAM, Command.SET_PARAM})


def frame_hex(raw: bytes, command: int, session: bool, request: bool) -> str:
    """Hex of a frame for the logs, with its data hidden when it may be sensitive.

    ``command`` is the command of the exchange (for an answer, the command it
    answers). The frame header, the session bytes and the CRC stay readable.
    """
    if not request and len(raw) > 1 and raw[1] == Reply.ERROR:
        return raw.hex()
    head = 5 + (4 if session and len(raw) >= 12 else 0)
    body, tail = raw[head:-3], raw[-3:]
    if len(raw) < head + 3 or not body:
        return raw.hex()
    if command in (_HIDDEN_REQUESTS if request else _HIDDEN_ANSWERS):
        return f"{raw[:head].hex()} <{len(body)} bytes hidden> {tail.hex()}"
    if command in _PARAM_COMMANDS:
        try:
            text = body.decode("ascii")
        except UnicodeDecodeError:
            return f"{raw[:head].hex()} <{len(body)} bytes hidden> {tail.hex()}"
        return f"{raw[:head].hex()} {params_text(text)!r} {tail.hex()}"
    shown = raw.hex()
    return shown if len(raw) < 256 else raw[:256].hex() + "..."
