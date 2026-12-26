"""Credentials from PROXMOX_* environment variables and from flags."""

from __future__ import annotations

import io
import json

import pytest

from proxmox.cli.main import main

FILE = {
    "url": "https://file:8006", "username": "file@pve", "auth_method": "api_token",
    "api_token_id": "t", "api_token_secret": "file-secret",
}


@pytest.fixture(autouse=True)
def config_dir(tmp_path, monkeypatch):
    monkeypatch.setattr("proxmox.config.config.USER_CONFIG_DIR", tmp_path)
    monkeypatch.setattr("proxmox.config.config.SYSTEM_CONFIG_DIR", tmp_path / "none")
    monkeypatch.delenv("PROXMOX_PASSWORD", raising=False)
    monkeypatch.setattr("sys.stdin", io.StringIO())  # `api` reads a body from it
    return tmp_path


def set_env(monkeypatch, **values: str) -> None:
    for name, value in values.items():
        monkeypatch.setenv(f"PROXMOX_{name}", value)


@pytest.mark.parametrize("with_file", [False, True])
def test_token(httpx_mock, monkeypatch, config_dir, with_file):
    if with_file:
        (config_dir / "credentials.json").write_text(json.dumps(FILE))
    set_env(monkeypatch, URL="https://env:8006", TOKEN_ID="me@pve!ci", TOKEN_SECRET="s")
    httpx_mock.add_response(url="https://env:8006/api2/json/version", json={"data": {}})
    main(["api", "GET", "/version"])
    assert httpx_mock.get_requests()[0].headers["Authorization"] == "PVEAPIToken=me@pve!ci=s"


def test_auth_status(monkeypatch, capsys):
    set_env(monkeypatch, URL="https://env:8006", TOKEN_ID="ci", TOKEN_SECRET="s", VERIFY_TLS="false")
    main(["auth", "status"])
    status = json.loads(capsys.readouterr().out)
    assert status["status"] == "authenticated"
    assert status["username"] == "root@pam"
    assert status["verify_tls"] is False


def test_half_a_token(monkeypatch, capsys):
    set_env(monkeypatch, URL="https://env:8006", TOKEN_ID="ci")
    with pytest.raises(SystemExit) as exc:
        main(["node", "list"])
    assert exc.value.code == 1
    assert "PROXMOX_TOKEN_SECRET" in capsys.readouterr().err


def test_password_flag_does_not_send_the_saved_token(httpx_mock, config_dir):
    (config_dir / "credentials.json").write_text(json.dumps(FILE))
    httpx_mock.add_response(
        method="POST", url="https://other:8006/api2/json/access/ticket",
        json={"data": {"ticket": "T", "CSRFPreventionToken": "C"}},
    )
    httpx_mock.add_response(url="https://other:8006/api2/json/version", json={"data": {}})
    main(["--url", "https://other:8006", "--username", "a@pam", "--password", "p", "api", "GET", "/version"])
    assert all("file-secret" not in str(r.headers) for r in httpx_mock.get_requests())
