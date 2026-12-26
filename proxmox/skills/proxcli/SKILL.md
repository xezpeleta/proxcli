---
name: proxcli
description: Manage Proxmox VE with the proxmox command (package proxcli). Use it to list, inspect, create, start, stop, clone, migrate or snapshot virtual machines (QEMU) and LXC containers, to run commands in a VM, and to check nodes, storage, backups, tasks, firewall, Ceph, HA or SDN of a Proxmox server or cluster.
---

# Proxmox VE with proxcli

The command is `proxmox` (also installed as `proxcli`). If it is missing, tell
the user to install it with `uv tool install proxcli`.

```
proxmox <resource> <action> [id] [--flags]
```

Run `proxmox --help`, `proxmox vm --help` or `proxmox vm create --help` to find
commands and flags. Do not guess them.

## Rules

1. **Look before you change.** Find the guest with `list` or `show`, and check
   its name as well as its ID. IDs are easy to confuse.
2. **Preview each change** with `--dry-run`: it prints the request and sends
   nothing.
3. **Ask the user before** you delete, stop, roll back, restore over a guest,
   or change the firewall, unless they asked for exactly that. A rollback
   loses everything since the snapshot, and `backup restore --force` replaces
   the disks of the guest.
4. **Take a snapshot before a risky change** in a guest. A snapshot is not a
   backup.
5. **On HTTP 403, stop.** The token does not have that permission, often on
   purpose: by default it cannot create or delete backups. Tell the user which
   permission is missing. Do not look for another way, and do not run
   `proxmox auth setup` unless they ask.
6. **Never print or copy** `~/.config/proxmox-cli/credentials.json`.

## Output

- JSON on stdout by default. Errors have an `error` field, or go to stderr.
- Exit codes: `0` success, `1` failure, `2` wrong command line.
- `--node` is optional for an existing guest: proxcli finds the node.

## Tasks

Most changes start a task in Proxmox and return its UPID at once. The change is
not done yet. Wait for it, and check that `result` is `ok`:

```bash
proxmox task wait UPID:pve01:00000001:00000001:00000001:qmstart:100:root@pam:
```

Snapshot commands and `storage oci pull` have `--wait`, which does the same.

## Common commands

```bash
proxmox auth status
proxmox node list
proxmox vm list --name web
proxmox container list --name dns
proxmox vm show 100
proxmox vm ip 100
proxmox vm start 100
proxmox vm snapshot create 100 before-update --wait
proxmox vm snapshot rollback 100 before-update --dry-run
proxmox vm clone 9000 --newid 120 --name web2 --full
proxmox vm create --node pve01 --memory 2048 --cores 2 --name web --dry-run
proxmox vm agent exec 100 --shell -- df -h
proxmox storage list
proxmox backup list
proxmox task list
proxmox cluster status
```

After `--`, all the text is the command for the guest.

For an API endpoint without a command of its own:

```bash
proxmox api --list-endpoints
proxmox api GET /nodes/pve01/status
```
