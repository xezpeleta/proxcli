"""`task log` (whole log, exit codes) and `--follow` streams."""

from __future__ import annotations

import pytest

from proxmox.cli.main import main

UPID = "UPID:pve01:00000001:00000001:00000001:vzdump:100:root@pam:"
TASK = f"https://pve:8006/api2/json/nodes/pve01/tasks/{UPID}"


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


def _log(httpx_mock, start, lines):
    httpx_mock.add_response(
        url=f"{TASK}/log?start={start}&limit=500",
        json={"data": [{"n": start + i + 1, "t": t} for i, t in enumerate(lines)]},
    )


def _status(httpx_mock, status, exitstatus=None):
    httpx_mock.add_response(
        url=f"{TASK}/status", json={"data": {"status": status, "exitstatus": exitstatus}}
    )


def test_reads_every_page(httpx_mock, capsys):
    _log(httpx_mock, 0, [f"l{i}" for i in range(500)])
    _log(httpx_mock, 500, ["the error"])
    assert run("task", "log", UPID) == 0
    out = capsys.readouterr().out.splitlines()
    assert len(out) == 501
    assert out[-1] == "the error"


@pytest.mark.parametrize("flags", [[], ["--follow"]])
def test_unreadable_log(httpx_mock, capsys, flags):
    httpx_mock.add_response(status_code=403, json={"message": "permission denied"})
    assert run("task", "log", UPID, *flags) == 1
    assert "permission denied" in capsys.readouterr().out


def test_bad_upid():
    assert run("task", "log", "nonsense") == 1


@pytest.mark.parametrize(
    ("exitstatus", "code"), [("OK", 0), ("WARNINGS: 2", 0), ("job errors", 1)]
)
def test_follow(httpx_mock, capsys, exitstatus, code):
    _status(httpx_mock, "running")
    _log(httpx_mock, 0, ["no content"])
    _status(httpx_mock, "running")
    _log(httpx_mock, 0, ["a", "b"])
    _status(httpx_mock, "stopped", exitstatus)
    _log(httpx_mock, 2, ["c"])
    assert run("task", "log", UPID, "--follow") == code
    captured = capsys.readouterr()
    assert captured.out.splitlines() == [
        "a", "b", "c", "", f"Task completed with exit code: {exitstatus}"
    ]
    assert ("Task failed" in captured.err) == bool(code)


def test_follow_survives_a_short_failure(httpx_mock):
    httpx_mock.add_response(status_code=500, json={"message": "x"})
    _status(httpx_mock, "stopped", "OK")
    _log(httpx_mock, 0, ["a"])
    assert run("task", "log", UPID, "--follow") == 0


def test_follow_gives_up(httpx_mock):
    httpx_mock.add_response(status_code=500, json={"message": "x"}, is_reusable=True)
    assert run("task", "log", UPID, "--follow") == 1


def test_cluster_log_follow_reports_403(httpx_mock, capsys):
    httpx_mock.add_response(status_code=403, json={"message": "permission denied"})
    assert run("cluster", "log", "--follow") == 1
    assert "permission denied" in "".join(capsys.readouterr())
