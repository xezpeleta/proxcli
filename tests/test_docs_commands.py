"""Every proxmox command shown in the docs and on the website must be valid."""

from __future__ import annotations

import re
import shlex
from pathlib import Path

import pytest

from proxmox.cli.main import _hoist_global_flags, build_root_parser

PARSER = build_root_parser()
ROOT = Path(__file__).parent.parent
PAGES = [
    ROOT / "README.md", *sorted((ROOT / "docs").glob("*.md")),
    *sorted((ROOT / "docs/website/src/pages").glob("*.jsx")),
]


def _commands(page: Path) -> list[str]:
    text = page.read_text(encoding="utf-8")
    if page.suffix == ".jsx":
        # '...' strings, plus the plain lines of the `...` blocks
        found = [m.replace("\\'", "'").replace("\\\\\\n", " ").replace("\\n", "\n")
                 for m in re.findall(r"'(proxmox (?:[^'\\]|\\.)*)'", text)]
        found += re.findall(r"(?m)^(proxmox [^`\n]*)", text)
    else:
        blocks = re.findall(r"(?ms)^\s*```(?:bash|sh|shell)?\n(.*?)```", text)
        found = re.findall(r"(?m)^\s*(?:\$ )?(proxmox .*)$", re.sub(r"\\\n\s*", " ", "\n".join(blocks)))
    # Placeholders and synopses are not commands that can run
    return [c for c in found if not re.search(r"<[a-z]|\.\.\.|…|\[-|\$\{?\w|\{r\.", c)]


CASES = [(p.name, c) for p in PAGES for c in _commands(p)]


@pytest.mark.parametrize(("page", "command"), CASES)
def test_documented_command_is_valid(page, command):
    try:
        lexer = shlex.shlex(command, posix=True, punctuation_chars=True)
        lexer.whitespace_split = True
        tokens = list(lexer)
    except ValueError:
        pytest.skip("continues on the next line")
    end = next((i for i, t in enumerate(tokens) if t in {"|", ">", "&&", ";", "&", ")", "||"}), None)
    try:
        PARSER.parse_args(_hoist_global_flags(tokens[1:end], PARSER))
    except SystemExit as exc:  # --help and --version end with 0
        assert not exc.code


def test_commands_are_found():
    assert len(CASES) > 150
