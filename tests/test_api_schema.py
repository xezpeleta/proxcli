"""Check every request that the CLI can make against the Proxmox VE API schema.

Each command runs with its required arguments, and then once more for each
optional flag and choice. No request leaves the process: a fake client checks
the path, method, parameter names, enum values and required parameters.

The schema is tests/schema/pve_api.json; tests/schema/update.py refreshes it.
"""

from __future__ import annotations

import argparse
import json
import re
from pathlib import Path
from urllib.parse import parse_qsl

import pytest

from proxmox.cli.main import build_root_parser
from proxmox.client.auth import AuthManager
from proxmox.client.client import ProxmoxClient

SCHEMA = json.loads((Path(__file__).parent / "schema" / "pve_api.json").read_text())["paths"]

# These do not call the API through the client, or take any path from the user
SKIPPED = {"api", "auth", "completion", "skill", "update"}

UPID = "UPID:pve01:00000001:00000001:00000001:x:100:root@pam:"
VALUES = {
    "node": "pve01", "node_name": "pve01", "upid": UPID,
    "volid": "local:backup/vzdump-qemu-100.vma.zst", "option": "cores=2",
    "storage_name": "local", "subnet": "zone-10.0.0.0-24",
    "disk": "scsi0",
}
# Enough data for the handlers to get to their real request
RESPONSES = {
    "/nodes": [{"node": "pve01"}],
    "/cluster/nextid": "100",
    "/cluster/sdn/vnets": [{"vnet": "vnet0"}],
    "/cluster/sdn/vnets/vnet0/subnets": [{"subnet": "zone-10.0.0.0-24"}],
    "/cluster/resources": [
        {"type": "qemu", "vmid": 100, "node": "pve01"},
        {"type": "storage", "storage": "local", "node": "pve01"},
    ],
    "/nodes/pve01/query-oci-repo-tags": ["latest"],
    "/nodes/pve01/qemu/100/agent/exec": {"pid": 1},
    "/nodes/pve01/qemu/100/agent/exec-status": {"exited": 1},
    "/nodes/pve01/qemu/100/config": {"citype": "nocloud", "scsi0": "local:1"},
}


def _find(path: str) -> dict | None:
    parts = path.strip("/").split("/")
    best = None
    for template, methods in SCHEMA.items():
        wanted = template.strip("/").split("/")
        if len(wanted) == len(parts) and all(
            w.startswith("{") or w == p for w, p in zip(wanted, parts)
        ):
            if "{" not in template:
                return methods
            names = re.findall(r"{(\w+)}", template)
            if best is None or len(names) < len(best[1]):
                best = (methods, names)
    if best is None:
        return None
    return {m: {**i, "in_path": best[1]} for m, i in best[0].items()}


class SchemaClient(ProxmoxClient):
    """Checks the requests against the schema and answers with canned data."""

    def __init__(self) -> None:
        super().__init__("https://pve:8006", AuthManager())
        self.problems: list[str] = []
        self.count = 0

    def request(self, method, path, *, params=None, data=None, content=None):
        self.count += 1
        path, _, query = path.partition("?")
        sent = {**dict(parse_qsl(query)), **(params or {}), **(data or {})}
        sent.update(parse_qsl(content or ""))
        sent = {k: v for k, v in sent.items() if v is not None}
        self._check(method, path, sent)
        if method == "GET":
            return RESPONSES.get(path, {})
        return RESPONSES.get(path, UPID)

    def _check(self, method: str, path: str, sent: dict) -> None:
        where = f"{method} {path}"
        methods = _find(path)
        if methods is None or method not in methods:
            self.problems.append(f"{where}: no such endpoint")
            return
        info = methods[method]
        for key, value in sent.items():
            name = key if key in info["params"] else re.sub(r"\d+$", "[n]", key)
            if name not in info["params"]:
                self.problems.append(f"{where}: unknown parameter {key!r}")
            elif (enum := info["params"][name]) and str(value) not in map(str, enum):
                self.problems.append(f"{where}: {key}={value!r} is not one of {enum}")
        for key in info["required"]:
            if key not in sent and key not in info.get("in_path", []):
                self.problems.append(f"{where}: required parameter {key!r} is missing")

    def upload(self, node, storage, file_path, *, content_type="iso"):
        self.count += 1
        self._check("POST", f"/nodes/{node}/storage/{storage}/upload",
                    {"content": content_type, "filename": file_path})
        return {}

    def wait_for_task(self, upid, **kwargs):
        self.get(f"/nodes/pve01/tasks/{upid}/status")
        return {"result": "ok"}

    def stream_task_log(self, upid, *, follow=False):
        self.get(f"/nodes/pve01/tasks/{upid}/log", params={"start": 0, "limit": 500})

    def stream_log(self, path, *, follow=False, params=None):
        self.get(path, params=params)


def _leaves(parser: argparse.ArgumentParser, path: tuple[str, ...] = ()):
    subs = [a for a in parser._actions if isinstance(a, argparse._SubParsersAction)]
    for sub in subs:
        for name, child in sub.choices.items():
            if path or name not in SKIPPED:
                yield from _leaves(child, (*path, name))
    if path and (not subs or parser.get_default("func")):
        yield path, parser


def _values(action: argparse.Action) -> list[str]:
    if action.choices:
        return [str(c) for c in action.choices]
    if action.dest in VALUES:
        return [VALUES[action.dest]]
    return ["x"] if action.type is None else ["100"]


def _variants(parser: argparse.ArgumentParser):
    """Yield argument lists: only the required ones, then one per optional flag."""
    base: list[str] = []
    optional = []
    for action in parser._actions:
        if isinstance(action, (argparse._HelpAction, argparse._SubParsersAction)):
            continue
        if not action.option_strings:
            base.append(_values(action)[0])
        elif action.required:
            base += [action.option_strings[-1], _values(action)[0]]
            optional.append(action)
        else:
            optional.append(action)
    yield base
    for action in optional:
        flag = action.option_strings[-1]
        for value in [None] if action.nargs == 0 else _values(action):
            yield base + ([flag] if value is None else [flag, value])


COMMANDS = dict((" ".join(p), parser) for p, parser in _leaves(build_root_parser()))

# Commands that need a flag which argparse does not mark as required
EXTRA = {
    "vm create": ["--memory", "512"],
    "backup create": ["--vmid", "100"],
}


@pytest.mark.parametrize("command", COMMANDS)
def test_requests_match_the_api(command, monkeypatch, tmp_path):
    root = build_root_parser()
    problems: set[str] = set()
    requests = 0
    # Commands with a choice of flags, where the required ones alone do nothing
    if command == "vm disk import":
        monkeypatch.setattr("urllib.request.urlretrieve", lambda url, path: None)
    for extra in _variants(COMMANDS[command]):
        argv = [*command.split(), *EXTRA.get(command, []), *extra]
        args = root.parse_args(argv)
        client = SchemaClient()
        args.func(args, client)
        requests += client.count
        problems.update(client.problems)
    assert not problems, "\n".join(sorted(problems))
    assert requests, "the command made no request, so this test checked nothing"
