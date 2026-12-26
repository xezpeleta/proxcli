"""Skill commands: teach AI agents to use proxcli."""

from __future__ import annotations

import argparse
import os
from pathlib import Path

SKILL_FILE = Path(__file__).parent.parent / "skills" / "proxcli" / "SKILL.md"


def register_skill_parser(subparsers: argparse._SubParsersAction) -> None:
    skill_parser = subparsers.add_parser("skill", help="Teach AI agents to use proxcli")
    skill_sub = skill_parser.add_subparsers(dest="action", title="actions", required=True)

    install = skill_sub.add_parser("install", help="Install the proxcli skill for an AI agent")
    install.add_argument(
        "--agent", choices=["claude", "codex", "all"], default="claude",
        help="claude: .claude/skills (default). codex: .agents/skills, which "
             "other agents read too. all: both",
    )
    install.add_argument(
        "--project", action="store_true",
        help="Install in the current directory, not for all your projects",
    )
    install.add_argument(
        "--force", action="store_true",
        help="Replace an installed skill that is different (an older version, or edited)",
    )
    install.set_defaults(func=_skill_install)

    show = skill_sub.add_parser("show", help="Print the skill")
    show.set_defaults(func=_skill_show)


def _skills_dir(agent: str, project: bool) -> Path:
    if agent == "codex":
        return (Path.cwd() if project else Path.home()) / ".agents" / "skills"
    if project:
        return Path.cwd() / ".claude" / "skills"
    config = os.environ.get("CLAUDE_CONFIG_DIR")
    return (Path(config) if config else Path.home() / ".claude") / "skills"


def _install_one(target: Path, *, force: bool, dry_run: bool) -> dict:
    text = SKILL_FILE.read_text(encoding="utf-8")
    result = {"path": str(target)}
    exists = target.exists()
    if exists and target.read_bytes() == text.encode("utf-8"):
        return {**result, "status": "up to date"}
    if exists and not force:
        return {
            **result, "status": "different",
            "error": f"{target} is a different version. Use --force to replace it.",
        }
    if dry_run:
        return {**result, "status": "would replace" if exists else "would install"}
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_bytes(text.encode("utf-8"))
    return {**result, "status": "replaced" if exists else "installed"}


def _skill_install(args: argparse.Namespace, client: object | None = None) -> dict:
    agents = ["claude", "codex"] if args.agent == "all" else [args.agent]
    skills = []
    for agent in agents:
        target = _skills_dir(agent, args.project) / "proxcli" / "SKILL.md"
        try:
            done = _install_one(target, force=args.force, dry_run=args.dry_run)
        except OSError as exc:
            done = {"path": str(target), "status": "failed", "error": str(exc)}
        skills.append({"agent": agent, **done})
    result: dict = {"skills": skills}
    errors = [s["error"] for s in skills if "error" in s]
    if errors:
        result["error"] = " ".join(errors)
    return result


def _skill_show(args: argparse.Namespace, client: object | None = None) -> None:
    print(SKILL_FILE.read_text(encoding="utf-8"), end="")
