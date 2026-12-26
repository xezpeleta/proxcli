"""--dry-run and --verbose must never print secrets (issue #1)."""

from __future__ import annotations

import pytest

from proxmox.client.auth import AuthManager, AuthMethod
from proxmox.client.client import ProxmoxClient
from proxmox.utils.redact import redact_body, redact_headers

SECRET = "REAL=SECRET"


def _token_auth() -> AuthManager:
    auth = AuthManager()
    auth.set_api_token("user@pve", "tok", SECRET)
    return auth


def _ticket_auth() -> AuthManager:
    auth = AuthManager()
    auth._method = AuthMethod.PASSWORD
    auth._ticket = f"PVE:{SECRET}"
    auth._csrf_token = f"csrf:{SECRET}"
    return auth


@pytest.mark.parametrize("auth", [_token_auth(), _ticket_auth()])
def test_dry_run_hides_credentials(auth, capsys):
    client = ProxmoxClient("https://pve:8006", auth, dry_run=True)
    client.post("/nodes/n/lxc", data={"password": SECRET, "vmid": 5})
    client.request("POST", "/nodes/n/qemu", content=f"name=x&cipassword={SECRET}&cores=1")
    client.upload("n", "local", "/x.iso")
    client.stream_task_log("UPID:n:1:")
    out = capsys.readouterr().out
    assert "SECRET" not in out
    assert "***" in out
    assert "'vmid': 5" in out
    assert "name=x&cipassword=***&cores=1" in out


def test_token_id_stays_visible():
    assert redact_headers(_token_auth().get_headers()) == {
        "Authorization": "PVEAPIToken=user@pve!tok=***"
    }


def test_unknown_authorization_format_is_hidden_completely():
    assert redact_headers({"Authorization": SECRET}) == {"Authorization": "***"}


def test_verbose_hides_body_secrets_but_sends_them(mock_httpx_client, capsys):
    mock_httpx_client.add_response(json={"data": None})
    mock_httpx_client.add_response(json={"data": None})
    client = ProxmoxClient("https://pve:8006", _token_auth(), verbose=True)
    client.post("/access/users", data={"userid": "a@pve", "password": "hunter2"})
    client.request("PUT", "/x", content="cipassword=hunter2")
    assert "hunter2" not in capsys.readouterr().err
    for request in mock_httpx_client.get_requests():
        assert b"hunter2" in request.content
        assert request.headers["Authorization"].endswith(SECRET)


@pytest.mark.parametrize("key", ["password", "cipassword", "new-password", "secret", "encryption-key", "key"])
def test_secret_keys(key):
    assert redact_body({key: "v"}) == {key: "***"}


@pytest.mark.parametrize("key", ["name", "sshkeys", "comment", "net0", "keyboard"])
def test_ordinary_keys_are_kept(key):
    assert redact_body({key: "v"}) == {key: "v"}
