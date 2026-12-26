"""`proxmox storage` subcommand — storage management."""

from __future__ import annotations

import argparse

from proxmox.client.client import ProxmoxClient
from proxmox.client.exceptions import ProxmoxError
from proxmox.utils.helpers import DRY_RUN_NODE


def register_storage_parser(subparsers: argparse._SubParsersAction) -> None:
    """Register the `proxmox storage` subcommand tree."""
    st_parser = subparsers.add_parser("storage", help="Manage Proxmox storage")
    st_sub = st_parser.add_subparsers(dest="action", title="actions", required=True)

    # --- storage list ---
    st_list = st_sub.add_parser("list", help="List all storages")
    st_list.add_argument("--node", help="Filter by node name")
    st_list.set_defaults(func=_st_list)

    # --- storage show ---
    st_show = st_sub.add_parser("show", help="Show storage details")
    st_show.add_argument("storage_name", help="Storage name")
    st_show.set_defaults(func=_st_show)

    # --- storage content ---
    st_content = st_sub.add_parser("content", help="List storage contents")
    st_content.add_argument("storage_name", help="Storage name")
    st_content.add_argument("--node", help="Node name (auto-detected if omitted)")
    st_content.set_defaults(func=_st_content)

    # --- storage upload ---
    st_upload = st_sub.add_parser("upload", help="Upload a file to storage")
    st_upload.add_argument("--node", required=True, help="Target node")
    st_upload.add_argument("--storage", required=True, help="Storage ID (e.g. 'local')")
    st_upload.add_argument("--file", required=True, help="Path to the local file")
    st_upload.add_argument(
        "--content-type",
        default="iso",
        choices=["iso", "vztmpl", "import"],
        help="Content type (default: iso)",
    )
    st_upload.set_defaults(func=_st_upload)

    # --- storage oci ---
    oci = st_sub.add_parser("oci", help="Get OCI images for containers (Proxmox VE 9.1+)")
    oci_sub = oci.add_subparsers(dest="oci_action", title="OCI actions", required=True)

    oci_pull = oci_sub.add_parser("pull", help="Pull an image from a registry to a storage")
    oci_pull.add_argument("reference", help="Image reference (e.g. docker.io/library/nginx:latest)")
    oci_pull.add_argument("--node", required=True, help="Target node")
    oci_pull.add_argument("--storage", required=True, help="Storage ID (e.g. 'local')")
    oci_pull.add_argument("--filename", default=None, help="Name of the file in the storage")
    oci_pull.add_argument(
        "--wait", action="store_true",
        help="Block until the image is pulled (otherwise returns the UPID immediately)",
    )
    oci_pull.add_argument(
        "--timeout", type=int, default=600,
        help="Max seconds to wait with --wait (default: 600)",
    )
    oci_pull.set_defaults(func=_st_oci_pull)

    oci_tags = oci_sub.add_parser("tags", help="List the tags of an image in a registry")
    oci_tags.add_argument("reference", help="Repository, without a tag (e.g. docker.io/library/nginx)")
    oci_tags.add_argument("--node", required=True, help="Node that queries the registry")
    oci_tags.set_defaults(func=_st_oci_tags)

    # --- storage status ---
    st_status = st_sub.add_parser("status", help="Show storage usage status")
    st_status.add_argument("storage_name", help="Storage name")
    st_status.add_argument("--node", help="Node name (auto-detected if omitted)")
    st_status.set_defaults(func=_st_status)


def _st_list(args: argparse.Namespace, client: ProxmoxClient) -> dict | list:
    if args.node:
        return client.get(f"/nodes/{args.node}/storage")
    return client.get("/storage")


def _st_show(args: argparse.Namespace, client: ProxmoxClient) -> dict:
    return client.get(f"/storage/{args.storage_name}")


def _resolve_storage_node(client: ProxmoxClient, storage: str) -> str:
    """Find a node where a storage can be queried.

    A shared storage has the same content on every node, so any will do. A
    local one is different on each node: with several, the user must choose.
    """
    resources = client.get("/cluster/resources", params={"type": "storage"})
    if client.dry_run:
        return DRY_RUN_NODE
    found = [
        r for r in (resources if isinstance(resources, list) else [])
        if isinstance(r, dict) and r.get("storage") == storage and r.get("node")
    ]
    if not found:
        raise ProxmoxError(f"Storage '{storage}' not found on any node")
    if len(found) > 1 and not found[0].get("shared"):
        nodes = ", ".join(sorted(r["node"] for r in found))
        raise ProxmoxError(
            f"Storage '{storage}' is local to each node. Use --node with one of: {nodes}"
        )
    # Prefer a node where it is online
    found.sort(key=lambda r: r.get("status") != "available")
    return found[0]["node"]


def _st_content(args: argparse.Namespace, client: ProxmoxClient) -> dict | list:
    node = args.node or _resolve_storage_node(client, args.storage_name)
    return client.get(f"/nodes/{node}/storage/{args.storage_name}/content")


def _st_upload(args: argparse.Namespace, client: ProxmoxClient) -> dict:
    return client.upload(
        node=args.node,
        storage=args.storage,
        file_path=args.file,
        content_type=args.content_type,
    )


def _st_oci_pull(args: argparse.Namespace, client: ProxmoxClient) -> dict:
    """Pull an OCI image, to use as ``container create --ostemplate``."""
    data = {"reference": args.reference}
    if args.filename:
        data["filename"] = args.filename
    upid = client.post(
        f"/nodes/{args.node}/storage/{args.storage}/oci-registry-pull", data=data
    )
    if not isinstance(upid, str):
        return upid
    if args.wait:
        return client.wait_for_task(upid, timeout_s=args.timeout)
    return {
        "data": upid,
        "async": True,
        "hint": f"Pull started. Run `proxmox task wait {upid}` to block until it completes.",
    }


def _st_oci_tags(args: argparse.Namespace, client: ProxmoxClient) -> dict | list:
    return client.get(
        f"/nodes/{args.node}/query-oci-repo-tags", params={"reference": args.reference}
    )


def _st_status(args: argparse.Namespace, client: ProxmoxClient) -> dict:
    node = args.node or _resolve_storage_node(client, args.storage_name)
    return client.get(f"/nodes/{node}/storage/{args.storage_name}/status")
