"""Config file loader — read-only access to credentials.json.

proxcli never creates, modifies, or deletes this file.
Users must create it manually (e.g. via a text editor).
"""

from __future__ import annotations

import json
import os
from pathlib import Path
from typing import Any

from proxmox.client.exceptions import ConfigError
from proxmox.config.models import (
    CREDENTIALS_FILE,
    SYSTEM_CONFIG_DIR,
    USER_CONFIG_DIR,
    AuthMethod,
    Credentials,
)


def env_credentials() -> dict[str, Any]:
    """Return the credentials set in PROXMOX_* environment variables.

    PROXMOX_PASSWORD is not here: it only applies when there is no token.
    """
    env = os.environ
    result: dict[str, Any] = {}
    if env.get("PROXMOX_URL"):
        result["url"] = env["PROXMOX_URL"]
    if env.get("PROXMOX_USERNAME"):
        result["username"] = env["PROXMOX_USERNAME"]
    if env.get("PROXMOX_VERIFY_TLS"):
        result["verify_tls"] = env["PROXMOX_VERIFY_TLS"].lower() not in ("0", "false", "no", "off")

    token_id, secret = env.get("PROXMOX_TOKEN_ID"), env.get("PROXMOX_TOKEN_SECRET")
    if bool(token_id) != bool(secret):
        raise ConfigError("Set both PROXMOX_TOKEN_ID and PROXMOX_TOKEN_SECRET.")
    if token_id and secret:
        user, sep, name = token_id.rpartition("!")
        if sep:
            result["username"] = user
        result["api_token_id"] = name
        result["api_token_secret"] = secret
        result["auth_method"] = AuthMethod.API_TOKEN
    return result


class ConfigLoader:
    """Read-only loader for credentials from a JSON config file.

    Priority:
    1. ~/.config/proxmox-cli/credentials.json  (user)
    2. /etc/proxmox-cli/credentials.json        (system)

    PROXMOX_* environment variables replace the values of the file.
    """

    def __init__(self, user_dir: Path | None = None, system_dir: Path | None = None):
        self._user_dir = user_dir or USER_CONFIG_DIR
        self._system_dir = system_dir or SYSTEM_CONFIG_DIR

    # ------------------------------------------------------------------
    # Public API
    # ------------------------------------------------------------------

    def load(self) -> Credentials:
        """Load credentials from disk. Raises ConfigError if not found."""
        path = self.find_file()
        env = env_credentials()
        if path is None and "url" in env and "api_token_id" in env:
            return self._validate({"username": "root@pam", **env}, "the environment")
        if path is None:
            user_path = self._user_dir / CREDENTIALS_FILE
            sys_path = self._system_dir / CREDENTIALS_FILE
            raise ConfigError(
                f"No credentials found. Create {user_path} or {sys_path} "
                "with your Proxmox credentials."
            )
        creds = self._read(path)
        if env:
            return self._validate({**creds.model_dump(), **env}, "the environment")
        return creds

    def load_or_none(self) -> Credentials | None:
        """Load credentials, returning None if not found."""
        try:
            return self.load()
        except ConfigError:
            return None

    def find_file(self) -> Path | None:
        """Return the path to the credentials file, or None."""
        for base in (self._user_dir, self._system_dir):
            p = base / CREDENTIALS_FILE
            if p.exists():
                return p
        return None

    def exists(self) -> bool:
        """Return True if a credentials file can be found."""
        return self.find_file() is not None

    # ------------------------------------------------------------------
    # Internals
    # ------------------------------------------------------------------

    def _read(self, path: Path) -> Credentials:
        try:
            raw = json.loads(path.read_text())
        except json.JSONDecodeError as exc:
            raise ConfigError(f"Invalid JSON in {path}: {exc}") from exc

        return self._validate(raw, str(path))

    @staticmethod
    def _validate(raw: dict[str, Any], source: str) -> Credentials:
        try:
            return Credentials(**raw)
        except Exception as exc:
            raise ConfigError(f"Invalid credentials in {source}: {exc}") from exc
