"""Firewall helpers shared across cluster, node, and VM subcommands."""

from __future__ import annotations

import argparse
from typing import Any

VERDICTS = ["ACCEPT", "DROP", "REJECT"]


def firewall_verdict(value: str) -> str:
    """Argparse type for a verdict. DENY is the name that ufw uses for DROP."""
    value = value.upper()
    return "DROP" if value == "DENY" else value


def add_firewall_policy_args(parser: argparse.ArgumentParser) -> None:
    """Add the default-policy arguments to a parser."""
    parser.add_argument("--in-policy", type=firewall_verdict, choices=VERDICTS, default=None,
                        help="Default input policy")
    parser.add_argument("--out-policy", type=firewall_verdict, choices=VERDICTS, default=None,
                        help="Default output policy")


def add_firewall_rule_args(parser: argparse.ArgumentParser, *, update: bool = False) -> None:
    """Add common rule-form arguments to a parser.

    With ``update`` nothing is required and there are no defaults, so that only
    the given fields of the rule change.
    """
    parser.add_argument("--action", required=not update, default=None,
                        type=firewall_verdict, choices=VERDICTS, help="Rule action")
    parser.add_argument("--type", default=None if update else "in", choices=["in", "out"],
                        help="Traffic direction" + ("" if update else " (default: in)"))
    parser.add_argument("--iface", default=None, help="Network interface (e.g. net0)")
    parser.add_argument("--source", default=None, help="Source IP/CIDR")
    parser.add_argument("--dest", default=None, help="Destination IP/CIDR")
    parser.add_argument("--dport", default=None, help="Destination port")
    parser.add_argument("--sport", default=None, help="Source port")
    parser.add_argument("--proto", default=None, choices=["tcp", "udp", "icmp", "any"],
                        help="Protocol")
    parser.add_argument("--comment", default=None, help="Comment / description")
    parser.add_argument("--enable", type=int, default=None if update else 1, choices=[0, 1],
                        help="Enable the rule" + ("" if update else " (default: 1)"))
    parser.add_argument("--macro", default=None, help="Pre-defined macro (e.g. SSH, HTTP)")
    parser.add_argument("--log", default=None, choices=["emerg", "alert", "crit", "err",
                          "warning", "notice", "info", "debug", "nolog"],
                        help="Log level")


def build_rule_data(args: argparse.Namespace) -> dict[str, Any]:
    """Convert parsed firewall rule args into the POST/PUT body dict."""
    fields = ("action", "type", "enable", "macro", "iface", "source", "dest",
              "dport", "sport", "proto", "comment", "log")
    data = {f: getattr(args, f) for f in fields if getattr(args, f) not in (None, "")}
    if args.macro:
        data.pop("proto", None)
    if data.get("proto") == "any":  # Proxmox has no such name: it means no protocol
        del data["proto"]
        if hasattr(args, "pos"):  # updating a rule that may have one
            data["delete"] = "proto"
    return data
