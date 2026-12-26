"""Refresh pve_api.json from the official Proxmox VE API viewer.

Run it after a new Proxmox VE release, and then run tests/test_api_schema.py:

    python tests/schema/update.py 9.3 [apidoc.js]

It keeps only what the test needs: paths, methods, parameter names, enums, and
which parameters are required.
"""

from __future__ import annotations

import json
import sys
import urllib.request
from pathlib import Path

URL = "https://pve.proxmox.com/pve-docs/api-viewer/apidoc.js"


def main() -> None:
    version = sys.argv[1]
    if len(sys.argv) > 2:
        source = Path(sys.argv[2]).read_text()
    else:
        with urllib.request.urlopen(URL, timeout=60) as resp:
            source = resp.read().decode()
    tree, _ = json.JSONDecoder().raw_decode(source[source.index("["):])

    paths: dict[str, dict] = {}

    def walk(nodes: list[dict]) -> None:
        for node in nodes:
            methods = {}
            for method, info in node.get("info", {}).items():
                props = (info.get("parameters") or {}).get("properties") or {}
                methods[method] = {
                    "params": {k: v.get("enum") for k, v in sorted(props.items())},
                    "required": sorted(k for k, v in props.items() if not v.get("optional")),
                }
            if methods:
                paths[node["path"]] = methods
            walk(node.get("children", []))

    walk(tree)
    # One path per line, so that a refresh gives a readable diff
    lines = [f"{json.dumps(p)}: {json.dumps(m, separators=(',', ':'))}" for p, m in sorted(paths.items())]
    out = Path(__file__).with_name("pve_api.json")
    out.write_text(f'{{"version": {json.dumps(version)}, "paths": {{\n' + ",\n".join(lines) + "\n}}\n")
    print(f"{len(paths)} paths written to {out}")


if __name__ == "__main__":
    main()
