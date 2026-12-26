"""Hide secrets in anything proxcli prints (``--dry-run``, ``--verbose``)."""

from __future__ import annotations

import re
from typing import Any

MASK = "***"

# Body keys whose value is a secret: password, cipassword, new-password,
# vncpasswd, secret, token, keyring, encryption-key, private key, ...
_SECRET_KEY = re.compile(
    r"passw(or)?d|secret|token|ticket|keyring|private|(encryption|client)-key|^key$",
    re.IGNORECASE,
)


def _is_secret(key: Any) -> bool:
    return bool(_SECRET_KEY.search(str(key)))


def redact_headers(headers: dict[str, str]) -> dict[str, str]:
    """Return a copy of the auth headers that is safe to print.

    The user and token ID stay visible, because they help to debug permissions.
    """
    safe: dict[str, str] = {}
    for name, value in headers.items():
        lowered = name.lower()
        if lowered == "authorization":
            user, bang, rest = value.partition("!")
            token_id, equals, _ = rest.partition("=")
            safe[name] = f"{user}!{token_id}={MASK}" if bang and equals else MASK
        elif lowered == "cookie":
            safe[name] = f"{value.partition('=')[0]}={MASK}" if "=" in value else MASK
        elif lowered == "csrfpreventiontoken":
            safe[name] = MASK
        else:
            safe[name] = value
    return safe


def redact_body(body: Any) -> Any:
    """Return a copy of a request body (dict, list or form string) without secrets."""
    if isinstance(body, dict):
        return {
            k: MASK if v is not None and _is_secret(k) else redact_body(v)
            for k, v in body.items()
        }
    if isinstance(body, list):
        return [redact_body(item) for item in body]
    if isinstance(body, str):
        return "&".join(_redact_pair(pair) for pair in body.split("&"))
    return body


def _redact_pair(pair: str) -> str:
    key, equals, _ = pair.partition("=")
    return f"{key}={MASK}" if equals and _is_secret(key) else pair
