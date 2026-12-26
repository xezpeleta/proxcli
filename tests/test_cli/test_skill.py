"""The agent skill and its installation."""

from __future__ import annotations

import json
import re
import shlex
from pathlib import Path

import pytest

from proxmox.cli.main import _hoist_global_flags, build_root_parser, main
from proxmox.cli.skill import SKILL_FILE

TEXT = SKILL_FILE.read_text(encoding="utf-8")


@pytest.fixture(autouse=True)
def home(tmp_path, monkeypatch):
    monkeypatch.setattr(Path, "home", lambda: tmp_path / "home")
    monkeypatch.delenv("CLAUDE_CONFIG_DIR", raising=False)
    (tmp_path / "work").mkdir()
    monkeypatch.chdir(tmp_path / "work")
    return tmp_path


def install(capsys, *flags: str) -> tuple[int, dict]:
    code = 0
    try:
        main(["skill", "install", *flags])
    except SystemExit as exc:
        code = exc.code
    return code, json.loads(capsys.readouterr().out)


@pytest.mark.parametrize(
    ("flags", "paths"),
    [
        ([], ["home/.claude"]),
        (["--agent", "codex"], ["home/.agents"]),
        (["--agent", "all"], ["home/.claude", "home/.agents"]),
        (["--agent", "all", "--project"], ["work/.claude", "work/.agents"]),
    ],
)
def test_install(home, capsys, flags, paths):
    code, _ = install(capsys, *flags)
    assert code == 0
    files = {home / p / "skills/proxcli/SKILL.md" for p in paths}
    assert set(home.rglob("SKILL.md")) == files
    assert all(f.read_text(encoding="utf-8") == TEXT for f in files)


def test_claude_config_dir(home, capsys, monkeypatch):
    monkeypatch.setenv("CLAUDE_CONFIG_DIR", str(home / "cfg"))
    install(capsys)
    assert (home / "cfg/skills/proxcli/SKILL.md").exists()


def test_edited_skill_is_replaced_only_with_force(home, capsys):
    install(capsys)
    assert install(capsys)[1]["skills"][0]["status"] == "up to date"
    target = home / "home/.claude/skills/proxcli/SKILL.md"
    target.write_text("mine")
    code, result = install(capsys)
    assert code == 1
    assert "--force" in result["error"]
    assert target.read_text() == "mine"
    assert install(capsys, "--force")[0] == 0
    assert target.read_text(encoding="utf-8") == TEXT


def test_dry_run_writes_nothing(home, capsys):
    assert install(capsys, "--dry-run")[1]["skills"][0]["status"] == "would install"
    assert not list(home.rglob("SKILL.md"))


def test_show(capsys):
    main(["skill", "show"])
    assert capsys.readouterr().out == TEXT


def test_frontmatter():
    head = TEXT.split("---")[1]
    assert re.search(r"^name: proxcli$", head, re.M)
    assert 0 < len(re.search(r"^description: (.*)$", head, re.M)[1]) <= 1024


BLOCKS = re.findall(r"```bash\n(.*?)```", TEXT, re.S)
COMMANDS = [line for block in BLOCKS for line in block.splitlines() if line.startswith("proxmox ")]


@pytest.mark.parametrize("command", COMMANDS)
def test_commands_in_the_skill_exist(command):
    parser = build_root_parser()
    parser.parse_args(_hoist_global_flags(shlex.split(command)[1:], parser))
