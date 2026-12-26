"""HA rules, OCI images and restores over another guest (Proxmox VE 9.x)."""

from __future__ import annotations

from urllib.parse import parse_qs

import pytest

from proxmox.cli.main import build_root_parser

BASE = "https://pve:8006/api2/json"
UPID = "UPID:pve01:00000001:00000001:00000001:ociregistrypull::root@pam:"


def run(client, *args: str):
    ns = build_root_parser().parse_args(args)
    return ns.func(ns, client)


@pytest.mark.parametrize(
    ("args", "query"),
    [
        ([], ""),
        (["list"], ""),
        (["list", "--type", "node-affinity", "--resource", "vm:100"],
         "?type=node-affinity&resource=vm:100"),
    ],
)
def test_ha_rules(httpx_mock, client, args, query):
    httpx_mock.add_response(url=f"{BASE}/cluster/ha/rules{query}", json={"data": [{"rule": "r"}]})
    assert run(client, "cluster", "ha", "rules", *args) == [{"rule": "r"}]


def test_ha_rule_show(httpx_mock, client):
    httpx_mock.add_response(url=f"{BASE}/cluster/ha/rules/r", json={"data": {"rule": "r"}})
    assert run(client, "cluster", "ha", "rules", "show", "r") == {"rule": "r"}


PULL = ["storage", "oci", "pull", "docker.io/library/nginx:latest", "--node", "pve01", "--storage", "local"]


def test_oci_pull(httpx_mock, client):
    httpx_mock.add_response(
        method="POST", url=f"{BASE}/nodes/pve01/storage/local/oci-registry-pull", json={"data": UPID}
    )
    result = run(client, *PULL, "--filename", "nginx")
    assert result["data"] == UPID
    assert UPID in result["hint"]
    assert parse_qs(httpx_mock.get_requests()[0].content.decode()) == {
        "reference": ["docker.io/library/nginx:latest"], "filename": ["nginx"],
    }


def test_oci_pull_wait(httpx_mock, client):
    httpx_mock.add_response(method="POST", json={"data": UPID})
    httpx_mock.add_response(
        method="GET", json={"data": {"status": "stopped", "exitstatus": "manifest unknown"}}
    )
    assert run(client, *PULL, "--wait")["result"] == "error"


def test_oci_tags(httpx_mock, client):
    httpx_mock.add_response(
        url=f"{BASE}/nodes/pve01/query-oci-repo-tags?reference=docker.io/library/nginx",
        json={"data": ["latest"]},
    )
    assert run(client, "storage", "oci", "tags", "docker.io/library/nginx", "--node", "pve01") == ["latest"]


@pytest.mark.parametrize("kind", ["qemu", "lxc"])
def test_restore_over_another_guest(httpx_mock, client, kind):
    httpx_mock.add_response(method="POST", url=f"{BASE}/nodes/n/{kind}", json={"data": UPID}, is_reusable=True)
    restore = ["backup", "restore", f"local:backup/vzdump-{kind}-5.x", "--vmid", "5", "--node", "n"]
    run(client, *restore)
    run(client, *restore, "--force", "--allow-identity-mismatch")
    plain, forced = (parse_qs(r.content.decode()) for r in httpx_mock.get_requests())
    assert "force" not in plain
    assert "allow-identity-mismatch" not in plain
    assert forced["force"] == forced["allow-identity-mismatch"] == ["1"]
