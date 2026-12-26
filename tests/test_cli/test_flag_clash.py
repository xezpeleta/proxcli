"""Subcommand flags that share a name with a global flag, and `user update`."""

from __future__ import annotations

from urllib.parse import parse_qs

import pytest

from proxmox.cli.main import _hoist_global_flags, build_root_parser, main

BASE = "https://pve:8006/api2/json"
TOKEN = ["--url", "https://pve:8006", "--api-token", "root@pam!t=s"]


@pytest.fixture(autouse=True)
def _isolated(monkeypatch):
    monkeypatch.setattr("proxmox.cli.main.ConfigLoader.load_or_none", lambda self: None)
    monkeypatch.delenv("PROXMOX_PASSWORD", raising=False)


def _body(request) -> dict:
    return {k: v[0] for k, v in parse_qs(request.content.decode()).items()}


@pytest.mark.parametrize("flag", [["--password", "newpass12"], ["--password=newpass12"]])
def test_user_create_sends_password(httpx_mock, flag):
    httpx_mock.add_response(method="POST", url=f"{BASE}/access/users", json={"data": None})
    main([*TOKEN, "user", "create", "a@pve", *flag])
    assert _body(httpx_mock.get_requests()[0])["password"] == "newpass12"


def test_container_create_sends_password(httpx_mock):
    httpx_mock.add_response(method="POST", url=f"{BASE}/nodes/n/lxc", json={"data": "UPID"})
    main([*TOKEN, "container", "create", "--node", "n", "--vmid", "5",
          "--ostemplate", "t", "--password", "newpass12"])
    assert _body(httpx_mock.get_requests()[0])["password"] == "newpass12"


@pytest.mark.parametrize("login", ["root@pam", "admin@pve"])
def test_user_update_password_with_password_login(httpx_mock, login):
    """Login and new password stay apart; only non-root must confirm its own."""
    httpx_mock.add_response(
        method="POST", url=f"{BASE}/access/ticket",
        json={"data": {"ticket": "T", "CSRFPreventionToken": "C"}},
    )
    httpx_mock.add_response(method="PUT", url=f"{BASE}/access/password", json={"data": None})
    main(["--url", "https://pve:8006", "--username", login, "--password", "loginpass",
          "user", "update", "a@pve", "--password", "newpass12"])
    ticket, change = httpx_mock.get_requests()
    assert _body(ticket) == {"username": login, "password": "loginpass"}
    expected = {"userid": "a@pve", "password": "newpass12"}
    if login != "root@pam":
        expected["confirmation-password"] = "loginpass"
    assert _body(change) == expected


@pytest.mark.parametrize(
    ("flags", "enable"), [([], None), (["--enable"], "1"), (["--disable"], "0")]
)
def test_user_update_enable(httpx_mock, flags, enable):
    httpx_mock.add_response(method="PUT", url=f"{BASE}/access/users/a@pve", json={"data": None})
    main([*TOKEN, "user", "update", "a@pve", "--email", "a@b.c", *flags])
    assert _body(httpx_mock.get_requests()[0]).get("enable") == enable


def test_disk_import_keeps_its_url():
    parser = build_root_parser()
    argv = ["vm", "disk", "import", "100", "--url", "https://x/y.qcow2", "--dry-run"]
    args = parser.parse_args(_hoist_global_flags(argv, parser))
    assert (args.image_url, args.url, args.dry_run) == ("https://x/y.qcow2", None, True)


def test_login_flags_are_still_hoisted_elsewhere():
    parser = build_root_parser()
    argv = ["user", "list", "--password", "p", "--url", "u"]
    assert _hoist_global_flags(argv, parser) == ["--password", "p", "--url", "u", "user", "list"]
