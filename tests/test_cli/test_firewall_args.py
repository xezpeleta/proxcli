"""Firewall verdicts and partial rule updates."""

from __future__ import annotations

import pytest

from proxmox.cli.firewall_helpers import build_rule_data
from proxmox.cli.main import build_root_parser


def parse(*args: str):
    return build_root_parser().parse_args(["vm", "firewall", *args])


@pytest.mark.parametrize("verdict", ["DROP", "drop", "DENY", "deny"])
def test_drop_and_its_alias(verdict):
    args = parse("rules", "add", "100", "--action", verdict)
    assert build_rule_data(args) == {"action": "DROP", "type": "in", "enable": 1}
    assert parse("policy", "100", "--in-policy", verdict).in_policy == "DROP"


def test_unknown_verdict():
    with pytest.raises(SystemExit):
        parse("rules", "add", "100", "--action", "ALLOW")


def test_update_sends_only_the_given_fields():
    assert build_rule_data(parse("rules", "update", "100", "3", "--comment", "x")) == {"comment": "x"}
    assert build_rule_data(parse("rules", "update", "100", "3", "--enable", "0")) == {"enable": 0}


def test_any_protocol():
    assert "proto" not in build_rule_data(
        parse("rules", "add", "100", "--action", "DROP", "--proto", "any")
    )
    assert build_rule_data(parse("rules", "update", "100", "3", "--proto", "any")) == {"delete": "proto"}
