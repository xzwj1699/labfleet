---
name: fleet-guard
description: >-
  Anti-collision machine lease ledger and multi-machine experiment guard via the
  local `fleet` CLI (LabFleet). MUST be used before SSHing into, compiling on,
  transferring large files to, or launching experiments/benchmarks on any remote
  lab server, or whenever the user asks which lab machines/GPUs are free, busy,
  or assigned to which project.
---

# Fleet Guard — Remote Machine Anti-Collision Protocol

LabFleet maintains a local SQLite lease ledger (`~/.labfleet/labfleet.db`) shared
across AI coding agents, the `fleet` CLI, and the local dashboard
(`http://127.0.0.1:8787`). Follow this protocol to prevent cross-session
interference on shared servers and NVMe benchmark nodes.

## 1. Check Before Touching Any Remote Host (Mandatory)

Before running any `ssh`, `scp`, `rsync`, remote build, or benchmark command on a
remote host, run:

```bash
fleet check <host> [--gpus <comma-indices>] [--project <project>] --json
```

* **Exit code `0` (`clear` / `warning`)**: Safe to proceed. If `warning` (`SHARED`
  lease exists), mention the co-tenant project and avoid heavy disk/memory spikes.
* **Exit code `2` (`blocked`)**: **STOP immediately.** Do NOT SSH into, probe,
  compile on, or read/write files on `<host>`. Especially if `nvme_quiet: true`,
  even lightweight SSH commands can disturb silent NVMe benchmarks.
  * Report the blocking lease (`project`, `scope`, `mode`, `note`, `conversation_id`)
    to the user.
  * Run `fleet ls` to suggest free alternative hosts/GPUs, or wait for explicit
    user approval to override.

## 2. Claim Machines When Starting Long Runs

```bash
# Exclusive host or specific GPU slots
fleet claim <host> --project <ProjectName> --mode exclusive [--gpus 0,1] --note "<what is running>"

# Strict NVMe silent benchmark lock (also pauses LabFleet's own live SSH probes)
fleet quiet <host> --project <ProjectName> --note "NVMe silent benchmark — do not touch"
```

Optionally register a progress/exit watcher:

```bash
fleet watch <host> --name "<short label>" --kind tmux --target <tmux_session> --project <ProjectName>
```

## 3. Release When Finished

```bash
fleet release <lease-id-or-host>
```
