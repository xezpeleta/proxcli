"""Shared snapshot logic for VMs (qemu) and containers (lxc)."""

from __future__ import annotations

import argparse
from typing import Any

from proxmox.client.client import ProxmoxClient
from proxmox.utils.helpers import attach_node


def add_snapshot_create_args(parser: argparse.ArgumentParser) -> None:
    """Add the snapshot-create options common to VMs and containers."""
    parser.add_argument("--node", help="Node name (auto-detected if omitted)")
    parser.add_argument("--description", default=None, help="Snapshot description")
    parser.add_argument(
        "--if-not-exists",
        action="store_true",
        help="Succeed (no-op) if a snapshot with this name already exists",
    )
    parser.add_argument(
        "--wait",
        action="store_true",
        help="Block until the snapshot task finishes (otherwise returns the UPID immediately)",
    )
    parser.add_argument(
        "--timeout", type=int, default=300,
        help="Max seconds to wait with --wait (default: 300)",
    )


def create_snapshot(
    args: argparse.Namespace, client: ProxmoxClient, node: str, guest_type: str
) -> dict:
    """Create a snapshot of a guest. ``guest_type`` is ``qemu`` or ``lxc``."""
    path = f"/nodes/{node}/{guest_type}/{args.vmid}/snapshot"

    # --if-not-exists: idempotent retries. Agents re-run commands on failure,
    # so a duplicate snapshot should be a clean no-op, not a 400.
    if args.if_not_exists:
        existing = client.get(path)
        if isinstance(existing, list):
            for snap in existing:
                if isinstance(snap, dict) and snap.get("name") == args.snapname:
                    return {
                        "data": {"name": args.snapname, "vmid": args.vmid},
                        "result": "already_exists",
                        "node": node,
                        "_node": node,
                        "hint": f"Snapshot '{args.snapname}' already exists; no action taken.",
                    }

    data: dict[str, Any] = {"snapname": args.snapname}
    if args.description:
        data["description"] = args.description
    if getattr(args, "vmstate", None):  # VMs only: a container has no RAM state
        data["vmstate"] = args.vmstate
    result = client.post(path, data=data)

    # Proxmox returns the task UPID as the data string. Surface it clearly so
    # an agent knows the task is async and how to wait for it.
    upid = result if isinstance(result, str) and result.startswith("UPID") else None
    if upid and args.wait:
        waited = client.wait_for_task(upid, timeout_s=args.timeout)
        waited["vmid"] = args.vmid
        waited["snapname"] = args.snapname
        attach_node(waited, node)
        return waited

    if upid:
        return {
            "data": upid,
            "vmid": args.vmid,
            "snapname": args.snapname,
            "node": node,
            "_node": node,
            "async": True,
            "hint": f"Snapshot task started. Run `proxmox task wait {upid}` to block until it completes.",
        }
    return result if isinstance(result, dict) else {"data": result}
