"""`container snapshot` commands (issue #5)."""

from __future__ import annotations

import pytest

from proxmox.cli.main import build_root_parser
from proxmox.client.auth import AuthManager
from proxmox.client.client import ProxmoxClient

SNAP = "https://pve:8006/api2/json/nodes/pve01/lxc/201/snapshot"
UPID = "UPID:pve01:00000001:00000001:00000001:vzsnapshot:201:root@pam:"


def run(*args: str):
    ns = build_root_parser().parse_args(["container", "snapshot", *args, "--node", "pve01"])
    return ns.func(ns, ProxmoxClient("https://pve:8006", AuthManager(), timeout=5))


def test_list(httpx_mock):
    httpx_mock.add_response(url=SNAP, json={"data": [{"name": "a"}]})
    result = run("list", "201")
    assert result == [{"name": "a", "node": "pve01", "_node": "pve01", "_vmid": 201}]


def test_create_returns_upid(httpx_mock):
    httpx_mock.add_response(method="POST", url=SNAP, json={"data": UPID})
    result = run("create", "201", "x", "--description", "before")
    assert result["data"] == UPID
    assert result["async"] is True
    assert httpx_mock.get_requests()[0].content == b"snapname=x&description=before"


def test_create_wait(httpx_mock):
    httpx_mock.add_response(method="POST", url=SNAP, json={"data": UPID})
    httpx_mock.add_response(
        url=f"https://pve:8006/api2/json/nodes/pve01/tasks/{UPID}/status",
        json={"data": {"status": "stopped", "exitstatus": "OK"}},
    )
    result = run("create", "201", "x", "--wait")
    assert (result["result"], result["vmid"], result["snapname"]) == ("ok", 201, "x")


def test_create_if_not_exists(httpx_mock):
    httpx_mock.add_response(method="GET", url=SNAP, json={"data": [{"name": "x"}]})
    assert run("create", "201", "x", "--if-not-exists")["result"] == "already_exists"


def test_create_has_no_vmstate(capsys):
    with pytest.raises(SystemExit):
        run("create", "201", "x", "--vmstate", "1")


def test_show_reads_config(httpx_mock):
    httpx_mock.add_response(url=f"{SNAP}/x/config", json={"data": {"description": "d"}})
    assert run("show", "201", "x")["description"] == "d"


def test_rollback(httpx_mock):
    httpx_mock.add_response(method="POST", url=f"{SNAP}/x/rollback", json={"data": UPID})
    assert run("rollback", "201", "x", "--start", "1") == {"data": UPID}
    assert httpx_mock.get_requests()[0].content == b"start=1"


def test_delete(httpx_mock):
    httpx_mock.add_response(method="DELETE", url=f"{SNAP}/x?force=1", json={"data": UPID})
    assert run("delete", "201", "x", "--force", "1") == {"data": UPID}
