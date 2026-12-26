"""Node auto-detection: storages, and guests in a dry-run."""

from __future__ import annotations

import json

import pytest

from proxmox.cli.main import main

BASE = "https://pve:8006/api2/json"


@pytest.fixture(autouse=True)
def _isolated(monkeypatch):
    monkeypatch.setattr("proxmox.cli.main.ConfigLoader.load_or_none", lambda self: None)
    monkeypatch.delenv("PROXMOX_PASSWORD", raising=False)


def run(*args: str) -> int:
    try:
        main(["--url", "https://pve:8006", "--api-token", "root@pam!t=s", *args])
    except SystemExit as exc:
        return exc.code or 0
    return 0


def _storages(httpx_mock, *entries):
    httpx_mock.add_response(
        url=f"{BASE}/cluster/resources?type=storage",
        json={"data": [
            {"storage": s, "node": n, "shared": shared, "status": status}
            for s, n, shared, status in entries
        ]},
    )


def test_shared_storage_prefers_an_online_node(httpx_mock):
    _storages(httpx_mock, ("nfs", "pve01", 1, "unknown"), ("nfs", "pve02", 1, "available"))
    httpx_mock.add_response(url=f"{BASE}/nodes/pve02/storage/nfs/status", json={"data": {}})
    assert run("storage", "status", "nfs") == 0


def test_local_storage_on_one_node(httpx_mock):
    _storages(httpx_mock, ("local", "pve01", 0, "available"))
    httpx_mock.add_response(url=f"{BASE}/nodes/pve01/storage/local/content", json={"data": []})
    assert run("storage", "content", "local") == 0


def test_local_storage_on_several_nodes_asks_for_node(httpx_mock, capsys):
    _storages(httpx_mock, ("local", "pve02", 0, "available"), ("local", "pve01", 0, "available"))
    assert run("storage", "content", "local") == 1
    assert "pve01, pve02" in capsys.readouterr().err


def test_unknown_storage(httpx_mock, capsys):
    _storages(httpx_mock)
    assert run("storage", "status", "nope") == 1
    assert "not found" in capsys.readouterr().err


def test_storage_lookup_error_is_shown(httpx_mock, capsys):
    httpx_mock.add_response(status_code=403, json={"message": "permission denied"})
    assert run("storage", "status", "local") == 1
    assert "permission denied" in json.loads(capsys.readouterr().out)["error"]


def test_storage_show(httpx_mock):
    httpx_mock.add_response(url=f"{BASE}/storage/local", json={"data": {"type": "dir"}})
    assert run("storage", "show", "local") == 0


@pytest.mark.parametrize(
    ("command", "request_line"),
    [
        (["vm", "start", "100"], "POST {}/nodes/<node>/qemu/100/status/start"),
        (["container", "stop", "201"], "POST {}/nodes/<node>/lxc/201/status/stop"),
        (["vm", "agent", "exec", "100", "--", "ls"], "POST {}/nodes/<node>/qemu/100/agent/exec"),
        (["storage", "status", "local"], "GET {}/nodes/<node>/storage/local/status"),
    ],
)
def test_dry_run_shows_the_real_request(capsys, command, request_line):
    assert run("--dry-run", *command) == 0
    out = capsys.readouterr().out
    assert request_line.format(BASE) in out
    assert "error" not in out


def test_dry_run_does_not_download_the_image(monkeypatch, capsys):
    def fail(*args, **kwargs):
        raise AssertionError("downloaded")

    monkeypatch.setattr("urllib.request.urlretrieve", fail)
    assert run("--dry-run", "vm", "disk", "import", "100", "--url", "https://x/y.qcow2") == 0
    out = capsys.readouterr().out
    assert "/upload" in out
    assert "/nodes/<node>/qemu/100/config" in out
