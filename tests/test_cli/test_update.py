"""`proxmox update` — nothing here contacts PyPI or runs uv."""

from __future__ import annotations

import subprocess

import pytest

from proxmox.cli import update
from proxmox.cli.main import main


@pytest.fixture(autouse=True)
def _new_version(monkeypatch):
    monkeypatch.setattr(update, "_get_latest_version", lambda include_pre=False: "999.0.0")


def test_upgrade_runs_uv(monkeypatch, capsys):
    calls = []

    def fake_run(cmd, **kwargs):
        calls.append(cmd)
        return subprocess.CompletedProcess(cmd, 0, "", "")

    monkeypatch.setattr(update.subprocess, "run", fake_run)
    main(["update", "--json"])
    assert calls == [["uv", "tool", "install", "proxcli", "--reinstall"]]
    captured = capsys.readouterr()
    assert '"status": "upgraded"' in captured.out
    assert "Upgrading proxcli" in captured.err


@pytest.mark.parametrize("failure", ["exit", "missing", "timeout"])
def test_failed_upgrade_ends_with_1(monkeypatch, failure):
    def fake_run(cmd, **kwargs):
        if failure == "missing":
            raise FileNotFoundError
        if failure == "timeout":
            raise subprocess.TimeoutExpired(cmd, 120)
        return subprocess.CompletedProcess(cmd, 2, "", "boom")

    monkeypatch.setattr(update.subprocess, "run", fake_run)
    with pytest.raises(SystemExit) as exc:
        main(["update"])
    assert exc.value.code == 1
