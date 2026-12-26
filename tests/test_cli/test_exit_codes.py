"""Exit codes of main(): failures must not end with 0 (issues #2, #3, #4)."""

from __future__ import annotations

import json
import re

import pytest

from proxmox.cli.main import main

BASE = "https://pve:8006/api2/json"
UPID = "UPID:pve01:00000001:00000001:00000001:vzstart:201:root@pam:"


@pytest.fixture(autouse=True)
def _isolated(monkeypatch):
    monkeypatch.setattr("proxmox.cli.main.ConfigLoader.load_or_none", lambda self: None)
    monkeypatch.setattr("proxmox.client.client.time.sleep", lambda s: None)
    monkeypatch.delenv("PROXMOX_PASSWORD", raising=False)


def run(*args: str) -> int:
    try:
        main(["--url", "https://pve:8006", "--api-token", "root@pam!t=s", *args])
    except SystemExit as exc:
        return exc.code or 0
    return 0


def _task(httpx_mock, exitstatus):
    httpx_mock.add_response(
        url=f"{BASE}/nodes/pve01/tasks/{UPID}/status",
        json={"data": {"status": "stopped", "exitstatus": exitstatus}},
    )


@pytest.mark.parametrize(
    ("exitstatus", "code", "result"),
    [
        ("OK", 0, "ok"),
        ("WARNINGS: 1", 0, "ok"),
        ("VM 104 already running", 1, "error"),
        ("WARNINGS: disk is broken", 1, "error"),
        ("", 1, "error"),
    ],
)
def test_task_wait(httpx_mock, capsys, exitstatus, code, result):
    _task(httpx_mock, exitstatus)
    assert run("task", "wait", UPID) == code
    out = json.loads(capsys.readouterr().out)
    assert out["result"] == result
    assert out["data"]["node"] == "pve01"
    assert out.get("warnings") == (1 if exitstatus == "WARNINGS: 1" else None)


def test_task_wait_timeout(httpx_mock):
    httpx_mock.add_response(json={"data": {"status": "running"}})
    assert run("task", "wait", UPID, "--timeout", "0") == 1


def test_task_wait_bad_upid():
    assert run("task", "wait", "nonsense") == 1


def test_api_without_path():
    assert run("api", "GET") == 1


@pytest.mark.parametrize(
    "command",
    [
        ("vm", "show", "999"),
        ("vm", "snapshot", "create", "999", "x", "--wait"),
        ("vm", "cloudinit", "dump", "999"),
        ("container", "show", "999"),
        ("container", "snapshot", "create", "999", "x", "--wait"),
    ],
)
def test_guest_not_found(httpx_mock, capsys, command):
    httpx_mock.add_response(url=f"{BASE}/cluster/resources?type=vm", json={"data": []})
    assert run(*command) == 1
    assert "not found" in json.loads(capsys.readouterr().out)["error"]


@pytest.mark.parametrize("resource", ["vm", "container"])
def test_failed_lookup_is_not_reported_as_not_found(httpx_mock, capsys, resource):
    httpx_mock.add_response(status_code=403, json={"message": "permission denied"})
    assert run(resource, "show", "100") == 1
    out = json.loads(capsys.readouterr().out)
    assert out["status_code"] == 403
    assert "not found" not in out["error"]


@pytest.mark.parametrize("kind", ["qemu", "lxc"])
def test_snapshot_wait_with_failed_task(httpx_mock, kind):
    httpx_mock.add_response(
        method="POST", url=f"{BASE}/nodes/pve01/{kind}/201/snapshot", json={"data": UPID}
    )
    _task(httpx_mock, "snapshot feature is not available")
    resource = "vm" if kind == "qemu" else "container"
    assert run(resource, "snapshot", "create", "201", "x", "--node", "pve01", "--wait") == 1


@pytest.mark.parametrize("status", [403, 404, 500, 512])
def test_http_errors_end_with_1(httpx_mock, status):
    httpx_mock.add_response(status_code=status, json={}, is_reusable=True)
    assert run("node", "list") == 1


@pytest.mark.parametrize(("resource", "kind"), [("vm", "qemu"), ("container", "lxc")])
def test_list_reports_a_failed_node(httpx_mock, capsys, resource, kind):
    httpx_mock.add_response(
        url=f"{BASE}/nodes", json={"data": [{"node": "pve01"}, {"node": "pve02"}]}
    )
    httpx_mock.add_response(
        url=f"{BASE}/nodes/pve01/{kind}", json={"data": [{"vmid": 100, "name": "a"}]}
    )
    httpx_mock.add_response(
        url=f"{BASE}/nodes/pve02/{kind}", status_code=595, json={}, is_reusable=True
    )
    assert run(resource, "list") == 1
    captured = capsys.readouterr()
    assert [g["vmid"] for g in json.loads(captured.out)] == [100]
    assert "pve02" in captured.err


def test_dry_run_lookup_is_not_a_failure():
    """A dry-run gets no data back, so it cannot know that VM 100 is missing."""
    assert run("--dry-run", "vm", "start", "100") == 0


def test_dry_run_usage_error_is_a_failure():
    assert run("--dry-run", "api", "GET") == 1


def test_vm_snapshot_show_reads_config(httpx_mock, capsys):
    httpx_mock.add_response(
        url=f"{BASE}/nodes/pve01/qemu/100/snapshot/x/config", json={"data": {"description": "d"}}
    )
    assert run("vm", "snapshot", "show", "100", "x", "--node", "pve01") == 0
    assert json.loads(capsys.readouterr().out)["description"] == "d"


NO_CEPH = "binary not installed: /usr/bin/ceph-mon"


def _two_nodes(httpx_mock, path, good, message):
    httpx_mock.add_response(
        url=f"{BASE}/nodes", json={"data": [{"node": "pve01"}, {"node": "pve02"}]}
    )
    httpx_mock.add_response(
        url=re.compile(rf"{BASE}/nodes/pve01/{path}"), json={"data": good}
    )
    httpx_mock.add_response(
        url=re.compile(rf"{BASE}/nodes/pve02/{path}"),
        status_code=500,
        json={"message": message},
        is_reusable=True,
    )


@pytest.mark.parametrize(
    ("command", "path", "good"),
    [
        (("task", "list"), "tasks", [{"upid": UPID}]),
        (("ceph", "disks"), "disks/list", [{"devpath": "/dev/sda"}]),
        (("ceph", "log"), "ceph/log", [{"n": 1, "t": "line"}]),
    ],
)
def test_other_lists_report_a_failed_node(httpx_mock, capsys, command, path, good):
    _two_nodes(httpx_mock, path, good, "no route to host")
    assert run("--json", *command) == 1
    captured = capsys.readouterr()
    assert len(json.loads(captured.out)) == 1
    assert "pve02" in captured.err


def test_ceph_log_skips_nodes_without_ceph(httpx_mock, capsys):
    _two_nodes(httpx_mock, "ceph/log", [{"n": 1, "t": "line"}], NO_CEPH)
    assert run("--json", "ceph", "log") == 0
    assert capsys.readouterr().err == ""


def test_ceph_pool_reports_why_there_is_no_answer(httpx_mock, capsys):
    httpx_mock.add_response(url=f"{BASE}/nodes", json={"data": [{"node": "pve01"}]})
    httpx_mock.add_response(status_code=403, json={"message": "permission denied"})
    assert run("ceph", "pool") == 1
    assert "permission denied" in capsys.readouterr().err


def test_ceph_osd_warns_when_utilization_is_missing(httpx_mock, capsys):
    httpx_mock.add_response(
        url=f"{BASE}/nodes/pve01/ceph/osd", status_code=403, json={"message": "permission denied"}
    )
    httpx_mock.add_response(
        url=f"{BASE}/nodes/pve01/disks/list", json={"data": [{"osdid": 0}]}
    )
    assert run("--json", "ceph", "osd", "--node", "pve01") == 1
    captured = capsys.readouterr()
    assert json.loads(captured.out)[0]["osd"] == 0
    assert "permission denied" in captured.err


def test_error_message_falls_back_to_the_reason_phrase(httpx_mock, capsys):
    httpx_mock.add_response(status_code=403, json={"data": None})
    assert run("node", "list") == 1
    assert "Forbidden" in json.loads(capsys.readouterr().out)["error"]
