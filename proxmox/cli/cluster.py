"""`proxmox cluster` subcommand — cluster management."""

from __future__ import annotations

import argparse

from proxmox.cli.firewall_helpers import (
    add_firewall_policy_args,
    add_firewall_rule_args,
    build_rule_data,
)
from proxmox.client.client import ProxmoxClient


def register_cluster_parser(subparsers: argparse._SubParsersAction) -> None:
    """Register the `proxmox cluster` subcommand tree."""
    cl_parser = subparsers.add_parser("cluster", help="Manage Proxmox cluster")
    cl_sub = cl_parser.add_subparsers(dest="action", title="actions", required=True)

    # --- cluster status ---
    cl_status = cl_sub.add_parser("status", help="Show cluster status")
    cl_status.set_defaults(func=_cl_status)

    # --- cluster log ---
    cl_log = cl_sub.add_parser("log", help="Show cluster log")
    cl_log.add_argument("--limit", type=int, default=50, help="Number of entries (default: 50)")
    cl_log.add_argument("--follow", "-f", action="store_true", help="Follow log output")
    cl_log.set_defaults(func=_cl_log, output_format="log")

    # --- cluster options ---
    cl_opts = cl_sub.add_parser("options", help="Show cluster-wide options")
    cl_opts.set_defaults(func=_cl_options)

    # --- firewall ---
    fw = cl_sub.add_parser("firewall", help="Manage cluster firewall")
    fw_sub = fw.add_subparsers(dest="fw_resource", title="resources", required=True)

    # firewall options
    fw_opts = fw_sub.add_parser("options", help="Show cluster firewall options")
    fw_opts.set_defaults(func=_cl_fw_options)

    fw_opts_set = fw_sub.add_parser("enable", help="Enable cluster firewall")
    fw_opts_set.set_defaults(func=_cl_fw_enable)

    fw_opts_disable = fw_sub.add_parser("disable", help="Disable cluster firewall")
    fw_opts_disable.set_defaults(func=_cl_fw_disable)

    fw_policy = fw_sub.add_parser("policy", help="Set default firewall policy")
    add_firewall_policy_args(fw_policy)
    fw_policy.set_defaults(func=_cl_fw_policy)

    # firewall rules
    rules = fw_sub.add_parser("rules", help="Manage cluster firewall rules")
    rules.set_defaults(func=_cl_fw_rules)
    rules_sub = rules.add_subparsers(dest="fw_action", title="rule actions", required=False)

    rules_list = rules_sub.add_parser("list", help="List rules")
    rules_list.set_defaults(func=_cl_fw_rules)

    rules_add = rules_sub.add_parser("add", help="Add a rule")
    add_firewall_rule_args(rules_add)
    rules_add.set_defaults(func=_cl_fw_rule_add)

    rules_show = rules_sub.add_parser("show", help="Show a rule by position")
    rules_show.add_argument("pos", type=int, help="Rule position")
    rules_show.set_defaults(func=_cl_fw_rule_show)

    rules_upd = rules_sub.add_parser("update", help="Update a rule by position")
    rules_upd.add_argument("pos", type=int, help="Rule position")
    add_firewall_rule_args(rules_upd, update=True)
    rules_upd.set_defaults(func=_cl_fw_rule_upd)

    rules_del = rules_sub.add_parser("delete", help="Delete a rule by position")
    rules_del.add_argument("pos", type=int, help="Rule position")
    rules_del.set_defaults(func=_cl_fw_rule_del)

    # firewall aliases
    aliases = fw_sub.add_parser("aliases", help="Manage firewall aliases")
    aliases.set_defaults(func=_cl_fw_aliases)
    aliases_sub = aliases.add_subparsers(dest="fw_action", title="alias actions", required=False)

    aliases_list = aliases_sub.add_parser("list", help="List aliases")
    aliases_list.set_defaults(func=_cl_fw_aliases)

    aliases_add = aliases_sub.add_parser("add", help="Add an alias")
    aliases_add.add_argument("name", help="Alias name")
    aliases_add.add_argument("--cidr", required=True, help="CIDR notation (e.g. 10.0.0.0/8)")
    aliases_add.add_argument("--comment", default=None, help="Comment / description")
    aliases_add.set_defaults(func=_cl_fw_alias_add)

    aliases_del = aliases_sub.add_parser("delete", help="Delete an alias")
    aliases_del.add_argument("name", help="Alias name")
    aliases_del.set_defaults(func=_cl_fw_alias_del)

    # firewall ipsets
    ipsets = fw_sub.add_parser("ipsets", help="Manage firewall ipsets")
    ipsets.set_defaults(func=_cl_fw_ipsets)
    ipsets_sub = ipsets.add_subparsers(dest="fw_action", title="ipset actions", required=False)

    ipsets_list = ipsets_sub.add_parser("list", help="List ipsets")
    ipsets_list.set_defaults(func=_cl_fw_ipsets)

    ipsets_add = ipsets_sub.add_parser("add", help="Add an ipset")
    ipsets_add.add_argument("name", help="IPset name")
    ipsets_add.add_argument("--comment", default=None, help="Comment / description")
    ipsets_add.set_defaults(func=_cl_fw_ipset_add)

    ipsets_show = ipsets_sub.add_parser("show", help="Show ipset contents")
    ipsets_show.add_argument("name", help="IPset name")
    ipsets_show.set_defaults(func=_cl_fw_ipset_show)

    ipsets_del = ipsets_sub.add_parser("delete", help="Delete an ipset")
    ipsets_del.add_argument("name", help="IPset name")
    ipsets_del.set_defaults(func=_cl_fw_ipset_del)

    ipsets_add_cidr = ipsets_sub.add_parser("add-cidr", help="Add a CIDR to an ipset")
    ipsets_add_cidr.add_argument("name", help="IPset name")
    ipsets_add_cidr.add_argument("--cidr", required=True, help="CIDR to add")
    ipsets_add_cidr.add_argument("--comment", default=None, help="Comment")
    ipsets_add_cidr.add_argument("--nomatch", action="store_true", help="Exclude match")
    ipsets_add_cidr.set_defaults(func=_cl_fw_ipset_add_cidr)

    ipsets_del_cidr = ipsets_sub.add_parser("delete-cidr", help="Remove a CIDR from an ipset")
    ipsets_del_cidr.add_argument("name", help="IPset name")
    ipsets_del_cidr.add_argument("--cidr", required=True, help="CIDR to remove")
    ipsets_del_cidr.set_defaults(func=_cl_fw_ipset_del_cidr)

    # firewall refs
    fw_refs = fw_sub.add_parser("refs", help="List firewall references")
    fw_refs.add_argument("--type", default=None, choices=["alias", "ipset"],
                         help="Filter by reference type")
    fw_refs.set_defaults(func=_cl_fw_refs)

    # --- HA (read-only) ---
    # High Availability inspection only. Mutating operations (add/remove HA
    # resources, arm/disarm) are intentionally omitted: they affect cluster
    # fencing behaviour and are unsafe for an unattended production cluster.
    # Use `proxmox api POST /cluster/ha/...` with --dry-run if you truly need them.
    ha = cl_sub.add_parser("ha", help="Inspect High Availability (read-only)")
    ha_sub = ha.add_subparsers(dest="ha_resource", title="resources", required=True)

    ha_status = ha_sub.add_parser("status", help="Current HA service status")
    ha_status.set_defaults(func=_cl_ha_status)

    ha_config = ha_sub.add_parser("config", help="HA configuration: resources and rules")
    ha_config.set_defaults(func=_cl_ha_config)

    ha_res = ha_sub.add_parser("resources", help="HA-managed resources")
    ha_res.set_defaults(func=_cl_ha_resources)
    ha_res_sub = ha_res.add_subparsers(dest="ha_action", title="actions", required=False)
    ha_res_list = ha_res_sub.add_parser("list", help="List HA resources")
    ha_res_list.set_defaults(func=_cl_ha_resources)
    ha_res_show = ha_res_sub.add_parser("show", help="Show an HA resource")
    ha_res_show.add_argument("sid", help="Resource ID (e.g. vm:100 or ct:200)")
    ha_res_show.set_defaults(func=_cl_ha_resource_show)

    ha_rules = ha_sub.add_parser("rules", help="HA affinity rules (Proxmox VE 9+)")
    ha_rules_sub = ha_rules.add_subparsers(dest="ha_action", title="actions", required=False)
    ha_rules.set_defaults(func=_cl_ha_rules, type=None, resource_id=None)
    ha_rules_list = ha_rules_sub.add_parser("list", help="List HA rules")
    ha_rules_list.add_argument("--type", default=None,
                               choices=["node-affinity", "resource-affinity"],
                               help="Only the rules of this type")
    ha_rules_list.add_argument("--resource", dest="resource_id", default=None,
                               help="Only the rules that affect this resource (e.g. vm:100)")
    ha_rules_list.set_defaults(func=_cl_ha_rules)
    ha_rules_show = ha_rules_sub.add_parser("show", help="Show an HA rule")
    ha_rules_show.add_argument("rule", help="Rule ID")
    ha_rules_show.set_defaults(func=_cl_ha_rule_show)

    ha_grp = ha_sub.add_parser("groups", help="HA node groups (replaced by rules in Proxmox VE 9)")
    ha_grp.set_defaults(func=_cl_ha_groups)
    ha_grp_sub = ha_grp.add_subparsers(dest="ha_action", title="actions", required=False)
    ha_grp_list = ha_grp_sub.add_parser("list", help="List HA groups")
    ha_grp_list.set_defaults(func=_cl_ha_groups)
    ha_grp_show = ha_grp_sub.add_parser("show", help="Show an HA group")
    ha_grp_show.add_argument("group", help="Group name")
    ha_grp_show.set_defaults(func=_cl_ha_group_show)

    # --- SDN (read-only) ---
    # Software-Defined Networking inspection only. Creating/applying SDN
    # objects reconfigures live cluster networking and is omitted for safety.
    sdn = cl_sub.add_parser("sdn", help="Inspect Software-Defined Networking (read-only)")
    sdn_sub = sdn.add_subparsers(dest="sdn_resource", title="resources", required=True)

    sdn_overview = sdn_sub.add_parser("overview", help="SDN overview / status")
    sdn_overview.set_defaults(func=_cl_sdn_overview)

    sdn_pending = sdn_sub.add_parser("pending", help="Pending (unapplied) SDN changes")
    sdn_pending.set_defaults(func=_cl_sdn_pending)

    sdn_zones = sdn_sub.add_parser("zones", help="SDN zones")
    sdn_zones.set_defaults(func=_cl_sdn_zones)
    sdn_zones_sub = sdn_zones.add_subparsers(dest="sdn_action", title="actions", required=False)
    sdn_zones_list = sdn_zones_sub.add_parser("list", help="List zones")
    sdn_zones_list.set_defaults(func=_cl_sdn_zones)
    sdn_zones_show = sdn_zones_sub.add_parser("show", help="Show a zone")
    sdn_zones_show.add_argument("zone", help="Zone name")
    sdn_zones_show.set_defaults(func=_cl_sdn_zone_show)

    sdn_vnets = sdn_sub.add_parser("vnets", help="SDN virtual networks")
    sdn_vnets.set_defaults(func=_cl_sdn_vnets)
    sdn_vnets_sub = sdn_vnets.add_subparsers(dest="sdn_action", title="actions", required=False)
    sdn_vnets_list = sdn_vnets_sub.add_parser("list", help="List VNets")
    sdn_vnets_list.set_defaults(func=_cl_sdn_vnets)
    sdn_vnets_show = sdn_vnets_sub.add_parser("show", help="Show a VNet")
    sdn_vnets_show.add_argument("vnet", help="VNet name")
    sdn_vnets_show.set_defaults(func=_cl_sdn_vnet_show)

    sdn_ctrl = sdn_sub.add_parser("controllers", help="SDN controllers")
    sdn_ctrl.set_defaults(func=_cl_sdn_controllers)
    sdn_ctrl_sub = sdn_ctrl.add_subparsers(dest="sdn_action", title="actions", required=False)
    sdn_ctrl_list = sdn_ctrl_sub.add_parser("list", help="List controllers")
    sdn_ctrl_list.set_defaults(func=_cl_sdn_controllers)
    sdn_ctrl_show = sdn_ctrl_sub.add_parser("show", help="Show a controller")
    sdn_ctrl_show.add_argument("controller", help="Controller ID")
    sdn_ctrl_show.set_defaults(func=_cl_sdn_controller_show)

    sdn_subnets = sdn_sub.add_parser("subnets", help="SDN subnets")
    sdn_subnets.set_defaults(func=_cl_sdn_subnets)
    sdn_subnets_sub = sdn_subnets.add_subparsers(dest="sdn_action", title="actions", required=False)
    sdn_subnets_list = sdn_subnets_sub.add_parser("list", help="List subnets")
    sdn_subnets_list.set_defaults(func=_cl_sdn_subnets)
    sdn_subnets_show = sdn_subnets_sub.add_parser("show", help="Show a subnet")
    sdn_subnets_show.add_argument("subnet", help="Subnet ID")
    sdn_subnets_show.set_defaults(func=_cl_sdn_subnet_show)

    sdn_ipams = sdn_sub.add_parser("ipams", help="SDN IPAM plugins")
    sdn_ipams.set_defaults(func=_cl_sdn_ipams)
    sdn_ipams_sub = sdn_ipams.add_subparsers(dest="sdn_action", title="actions", required=False)
    sdn_ipams_list = sdn_ipams_sub.add_parser("list", help="List IPAM plugins")
    sdn_ipams_list.set_defaults(func=_cl_sdn_ipams)

    sdn_dns = sdn_sub.add_parser("dns", help="SDN DNS plugins")
    sdn_dns.set_defaults(func=_cl_sdn_dns)
    sdn_dns_sub = sdn_dns.add_subparsers(dest="sdn_action", title="actions", required=False)
    sdn_dns_list = sdn_dns_sub.add_parser("list", help="List DNS plugins")
    sdn_dns_list.set_defaults(func=_cl_sdn_dns)


# ---------------------------------------------------------------------------
# Handlers
# ---------------------------------------------------------------------------

def _cl_status(_args: argparse.Namespace, client: ProxmoxClient) -> dict | list:
    return client.get("/cluster/status")


def _cl_log(args: argparse.Namespace, client: ProxmoxClient) -> list | None:
    if args.follow:
        client.stream_log("/cluster/log", follow=True, params={"max": args.limit})
        return None
    data = client.get("/cluster/log", params={"max": args.limit})
    return list(reversed(data)) if isinstance(data, list) else data


def _cl_options(_args: argparse.Namespace, client: ProxmoxClient) -> dict:
    return client.get("/cluster/options")


# --- Firewall options ---

def _cl_fw_options(_args: argparse.Namespace, client: ProxmoxClient) -> dict:
    return client.get("/cluster/firewall/options")


def _cl_fw_enable(_args: argparse.Namespace, client: ProxmoxClient) -> dict:
    return client.put("/cluster/firewall/options", data={"enable": 1})


def _cl_fw_disable(_args: argparse.Namespace, client: ProxmoxClient) -> dict:
    return client.put("/cluster/firewall/options", data={"enable": 0})


def _cl_fw_policy(args: argparse.Namespace, client: ProxmoxClient) -> dict:
    data: dict = {}
    if args.in_policy is not None:
        data["policy_in"] = args.in_policy
    if args.out_policy is not None:
        data["policy_out"] = args.out_policy
    if not data:
        return {"error": "No policy specified. Use --in-policy or --out-policy"}
    return client.put("/cluster/firewall/options", data=data)


# --- Firewall rules ---

def _cl_fw_rules(_args: argparse.Namespace, client: ProxmoxClient) -> dict | list:
    return client.get("/cluster/firewall/rules")


def _cl_fw_rule_add(args: argparse.Namespace, client: ProxmoxClient) -> dict:
    return client.post("/cluster/firewall/rules", data=build_rule_data(args))


def _cl_fw_rule_show(args: argparse.Namespace, client: ProxmoxClient) -> dict:
    return client.get(f"/cluster/firewall/rules/{args.pos}")


def _cl_fw_rule_upd(args: argparse.Namespace, client: ProxmoxClient) -> dict:
    data = build_rule_data(args)
    if not data:
        return {"error": "No fields to update"}
    return client.put(f"/cluster/firewall/rules/{args.pos}", data=data)


def _cl_fw_rule_del(args: argparse.Namespace, client: ProxmoxClient) -> dict:
    return client.delete(f"/cluster/firewall/rules/{args.pos}")


# --- Firewall aliases ---

def _cl_fw_aliases(_args: argparse.Namespace, client: ProxmoxClient) -> dict | list:
    return client.get("/cluster/firewall/aliases")


def _cl_fw_alias_add(args: argparse.Namespace, client: ProxmoxClient) -> dict:
    data = {"name": args.name, "cidr": args.cidr}
    if args.comment:
        data["comment"] = args.comment
    return client.post("/cluster/firewall/aliases", data=data)


def _cl_fw_alias_del(args: argparse.Namespace, client: ProxmoxClient) -> dict:
    return client.delete(f"/cluster/firewall/aliases/{args.name}")


# --- Firewall ipsets ---

def _cl_fw_ipsets(_args: argparse.Namespace, client: ProxmoxClient) -> dict | list:
    return client.get("/cluster/firewall/ipset")


def _cl_fw_ipset_add(args: argparse.Namespace, client: ProxmoxClient) -> dict:
    data: dict = {"name": args.name}
    if args.comment:
        data["comment"] = args.comment
    return client.post("/cluster/firewall/ipset", data=data)


def _cl_fw_ipset_show(args: argparse.Namespace, client: ProxmoxClient) -> dict:
    return client.get(f"/cluster/firewall/ipset/{args.name}")


def _cl_fw_ipset_del(args: argparse.Namespace, client: ProxmoxClient) -> dict:
    return client.delete(f"/cluster/firewall/ipset/{args.name}")


def _cl_fw_ipset_add_cidr(args: argparse.Namespace, client: ProxmoxClient) -> dict:
    data: dict = {"cidr": args.cidr}
    if args.comment:
        data["comment"] = args.comment
    if args.nomatch:
        data["nomatch"] = 1
    return client.post(f"/cluster/firewall/ipset/{args.name}", data=data)


def _cl_fw_ipset_del_cidr(args: argparse.Namespace, client: ProxmoxClient) -> dict:
    return client.delete(f"/cluster/firewall/ipset/{args.name}/{args.cidr}")


# --- Firewall refs ---

def _cl_fw_refs(args: argparse.Namespace, client: ProxmoxClient) -> dict | list:
    params = {"type": args.type} if args.type else None
    return client.get("/cluster/firewall/refs", params=params)


# --- HA (read-only) ---

def _cl_ha_status(_args: argparse.Namespace, client: ProxmoxClient) -> dict | list:
    return client.get("/cluster/ha/status/current")


def _cl_ha_config(_args: argparse.Namespace, client: ProxmoxClient) -> dict:
    return {
        "resources": client.get("/cluster/ha/resources"),
        "rules": client.get("/cluster/ha/rules"),
    }


def _cl_ha_resources(_args: argparse.Namespace, client: ProxmoxClient) -> dict | list:
    return client.get("/cluster/ha/resources")


def _cl_ha_resource_show(args: argparse.Namespace, client: ProxmoxClient) -> dict:
    return client.get(f"/cluster/ha/resources/{args.sid}")


def _cl_ha_rules(args: argparse.Namespace, client: ProxmoxClient) -> dict | list:
    params = {}
    if args.type:
        params["type"] = args.type
    if args.resource_id:
        params["resource"] = args.resource_id
    return client.get("/cluster/ha/rules", params=params or None)


def _cl_ha_rule_show(args: argparse.Namespace, client: ProxmoxClient) -> dict:
    return client.get(f"/cluster/ha/rules/{args.rule}")


def _cl_ha_groups(_args: argparse.Namespace, client: ProxmoxClient) -> dict | list:
    return client.get("/cluster/ha/groups")


def _cl_ha_group_show(args: argparse.Namespace, client: ProxmoxClient) -> dict:
    return client.get(f"/cluster/ha/groups/{args.group}")


# --- SDN (read-only) ---

def _cl_sdn_overview(_args: argparse.Namespace, client: ProxmoxClient) -> dict | list:
    return client.get("/cluster/sdn")


def _cl_sdn_pending(_args: argparse.Namespace, client: ProxmoxClient) -> dict | list:
    pending = {"pending": 1}
    objects = []
    for kind in ("zone", "vnet", "controller"):
        found = client.get(f"/cluster/sdn/{kind}s", params=pending)
        objects += [(kind, o) for o in (found if isinstance(found, list) else [])]
    objects += [("subnet", s) for s in _sdn_subnets(client, pending)]
    # Only the objects with changes have a state: new, changed or deleted
    return [{"kind": kind, **o} for kind, o in objects if o.get("state")]


def _cl_sdn_zones(_args: argparse.Namespace, client: ProxmoxClient) -> dict | list:
    return client.get("/cluster/sdn/zones")


def _cl_sdn_zone_show(args: argparse.Namespace, client: ProxmoxClient) -> dict:
    return client.get(f"/cluster/sdn/zones/{args.zone}")


def _cl_sdn_vnets(_args: argparse.Namespace, client: ProxmoxClient) -> dict | list:
    return client.get("/cluster/sdn/vnets")


def _cl_sdn_vnet_show(args: argparse.Namespace, client: ProxmoxClient) -> dict:
    return client.get(f"/cluster/sdn/vnets/{args.vnet}")


def _cl_sdn_controllers(_args: argparse.Namespace, client: ProxmoxClient) -> dict | list:
    return client.get("/cluster/sdn/controllers")


def _cl_sdn_controller_show(args: argparse.Namespace, client: ProxmoxClient) -> dict:
    return client.get(f"/cluster/sdn/controllers/{args.controller}")


def _sdn_subnets(client: ProxmoxClient, params: dict | None = None) -> list[dict]:
    """List the subnets of all the VNets: the API only lists those of one."""
    vnets = client.get("/cluster/sdn/vnets", params=params)
    if client.dry_run:
        vnets = [{"vnet": "<vnet>"}]
    subnets: list[dict] = []
    for vnet in vnets if isinstance(vnets, list) else []:
        found = client.get(f"/cluster/sdn/vnets/{vnet['vnet']}/subnets", params=params)
        subnets += [{"vnet": vnet["vnet"], **s} for s in (found if isinstance(found, list) else [])]
    return subnets


def _cl_sdn_subnets(_args: argparse.Namespace, client: ProxmoxClient) -> dict | list:
    return _sdn_subnets(client)


def _cl_sdn_subnet_show(args: argparse.Namespace, client: ProxmoxClient) -> dict:
    for subnet in _sdn_subnets(client):
        if subnet.get("subnet") == args.subnet:
            return client.get(f"/cluster/sdn/vnets/{subnet['vnet']}/subnets/{args.subnet}")
    return {"error": f"Subnet {args.subnet} not found on any VNet"}


def _cl_sdn_ipams(_args: argparse.Namespace, client: ProxmoxClient) -> dict | list:
    return client.get("/cluster/sdn/ipams")


def _cl_sdn_dns(_args: argparse.Namespace, client: ProxmoxClient) -> dict | list:
    return client.get("/cluster/sdn/dns")
