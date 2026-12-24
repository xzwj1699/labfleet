from __future__ import annotations

import asyncio
import json
import os
import sys
from datetime import datetime, timedelta, timezone
from typing import Optional

import click
import uvicorn
from rich.console import Console
from rich.table import Table

from .alerts import AlertEngine
from .api import create_app
from .config import (
    get_config_path,
    load_config,
    save_config,
    sync_ssh_hosts_into_config,
)
from .conversations import fetch_antigravity_conversations_sync
from .db import LabFleetDB
from .models import (
    AlertSeverity,
    LeaseCreateRequest,
    LeaseMode,
    ProbeMode,
    WatcherCreateRequest,
    WatcherKind,
)
from .scheduler import FleetScheduler

console = Console()


def _parse_gpus(gpus_str: Optional[str]) -> list[int]:
    if not gpus_str:
        return []
    out = []
    for part in gpus_str.split(","):
        part = part.strip()
        if part.isdigit():
            out.append(int(part))
    return sorted(set(out))


def _resolve_conv_context(conv_id: Optional[str]) -> tuple[Optional[str], Optional[str]]:
    cid = conv_id or os.environ.get("ANTIGRAVITY_CONVERSATION_ID")
    convs = fetch_antigravity_conversations_sync(include_archived=False)
    if cid:
        for c in convs:
            if c.id == cid:
                return cid, c.title
    return cid, None


@click.group()
def main() -> None:
    """LabFleet CLI — Multi-machine research dashboard, lease ledger & anti-collision guard."""


@main.command("init")
@click.option("--seed-demo", is_flag=True, help="Seed realistic demo leases & watchers matching active projects.")
@click.option("--lark-open-id", default=None, help="Optional Feishu open_id for Lark alerts.")
def cmd_init(seed_demo: bool, lark_open_id: Optional[str]) -> None:
    """Initialize ~/.labfleet/config.yaml from ~/.ssh/config (safe MOCK mode by default)."""
    cfg = load_config(auto_init=True)
    cfg, added = sync_ssh_hosts_into_config(cfg)
    if lark_open_id:
        cfg.alerts.lark_user_open_id = lark_open_id
    save_config(cfg)
    convs = fetch_antigravity_conversations_sync(include_archived=False)
    db = LabFleetDB()

    if seed_demo:
        if not cfg.hosts:
            from .models import HostConfig

            cfg.hosts = [
                HostConfig(name="gpu-node-01", group="GPU Nodes", expected_gpus=8, probe_mode=ProbeMode.MOCK),
                HostConfig(name="nvme-node-01", group="Compute & NVMe", proxy_jump="bastion", probe_mode=ProbeMode.MOCK),
                HostConfig(name="nvme-node-02", group="Compute & NVMe", proxy_jump="bastion", probe_mode=ProbeMode.MOCK),
                HostConfig(name="workstation-01", group="Workstations", expected_gpus=1, probe_mode=ProbeMode.MOCK),
            ]
            save_config(cfg)
        if not db.list_leases(active_only=True) and cfg.hosts:
            h0 = cfg.hosts[0].name
            db.create_lease(
                LeaseCreateRequest(
                    host=h0,
                    gpu_indices=[0, 1] if cfg.hosts[0].expected_gpus >= 4 else [],
                    project="Project-Alpha",
                    mode=LeaseMode.EXCLUSIVE,
                    note="Demo exclusive lease",
                    force=True,
                )
            )
            if len(cfg.hosts) >= 2:
                h1 = cfg.hosts[1].name
                db.create_lease(
                    LeaseCreateRequest(
                        host=h1,
                        project="Project-Beta",
                        mode=LeaseMode.NVME_QUIET,
                        note="NVMe silent benchmark — do not touch",
                        force=True,
                    )
                )
                db.create_watcher(
                    WatcherCreateRequest(
                        host=h1,
                        name="NVMe Benchmark Run",
                        project="Project-Beta",
                        kind=WatcherKind.TMUX,
                        target="nvme_bench",
                        progress_regex=r"(\d+)/(\d+) batches",
                    )
                )

    # Run one initial mock/disabled poll so snapshots exist immediately
    alerts = AlertEngine(db=db, cfg=cfg.alerts)
    sched = FleetScheduler(cfg=cfg, db=db, alert_engine=alerts)
    asyncio.run(sched.poll_all())

    console.print(f"[green]Initialized LabFleet[/green] at {get_config_path()}")
    console.print(f"Hosts discovered: [bold]{len(cfg.hosts)}[/bold] (newly added: {len(added)}) | Antigravity conversations cached: [bold]{len(convs)}[/bold]")
    console.print("All hosts default to [cyan]probe_mode=mock[/cyan] (zero live SSH touched). Flip idle hosts with: [bold]fleet mode <host> ssh[/bold]")


@main.command("sync-ssh")
def cmd_sync_ssh() -> None:
    """Merge newly added hosts from ~/.ssh/config into LabFleet config."""
    cfg = load_config()
    cfg, added = sync_ssh_hosts_into_config(cfg)
    save_config(cfg)
    console.print(f"Synced SSH config. Added: {added or 'none'} (total: {len(cfg.hosts)} hosts)")


@main.command("ls")
@click.option("--group", default=None, help="Filter by cluster group.")
@click.option("--json", "as_json", is_flag=True, help="Output machine-readable JSON.")
def cmd_ls(group: Optional[str], as_json: bool) -> None:
    """List all hosts, probe modes, active leases, and latest telemetry."""
    fetch_antigravity_conversations_sync(include_archived=False)
    cfg = load_config()
    db = LabFleetDB()
    snaps = db.get_latest_snapshots()
    leases = db.list_leases(active_only=True)
    leases_by_host: dict[str, list] = {}
    for l in leases:
        leases_by_host.setdefault(l.host, []).append(l)

    items = []
    for hc in cfg.hosts:
        if group and group.lower() not in hc.group.lower():
            continue
        snap = snaps.get(hc.name)
        hl = leases_by_host.get(hc.name, [])
        items.append(
            {
                "host": hc.name,
                "group": hc.group,
                "probe_mode": hc.probe_mode.value,
                "status": snap.status.value if snap else "unknown",
                "leases": [l.model_dump(mode="json") for l in hl],
                "cpu_pct": snap.cpu_pct if snap else None,
                "mem": f"{snap.mem_used_gb:.0f}/{snap.mem_total_gb:.0f}G" if snap and snap.mem_total_gb else "-",
                "max_disk_pct": max((d.used_pct for d in snap.disks), default=None) if snap else None,
                "gpus": len(snap.gpus) if snap else hc.expected_gpus,
                "tmux": [t.name for t in snap.tmux_sessions] if snap else [],
            }
        )

    if as_json:
        click.echo(json.dumps(items, ensure_ascii=False, indent=2))
        return

    table = Table(title="LabFleet — Multi-Machine Experiment Inventory")
    table.add_column("Host", style="bold cyan")
    table.add_column("Group")
    table.add_column("Probe")
    table.add_column("Status")
    table.add_column("Active Leases (Project / Scope / Mode)")
    table.add_column("CPU / RAM")
    table.add_column("Max Disk")
    table.add_column("Tmux")

    for it in items:
        lease_strs = []
        for l in it["leases"]:
            scope = "HOST" if not l["gpu_indices"] else "GPU:" + ",".join(map(str, l["gpu_indices"]))
            m = l["mode"].upper()
            color = "red" if m == "NVME_QUIET" else ("yellow" if m == "EXCLUSIVE" else "green")
            lease_strs.append(f"[{color}]{l['project']} ({scope}·{m})[/{color}]")
        disk_s = f"{it['max_disk_pct']:.1f}%" if it["max_disk_pct"] is not None else "-"
        cpu_s = f"{it['cpu_pct']:.0f}% | {it['mem']}" if it["cpu_pct"] is not None else "-"
        table.add_row(
            it["host"],
            it["group"],
            it["probe_mode"],
            it["status"],
            "\n".join(lease_strs) if lease_strs else "[dim]free[/dim]",
            cpu_s,
            disk_s,
            ", ".join(it["tmux"]) or "-",
        )
    console.print(table)


@main.command("status")
@click.option("--json", "as_json", is_flag=True, help="Output JSON.")
@click.pass_context
def cmd_status(ctx: click.Context, as_json: bool) -> None:
    """Alias for `fleet ls`."""
    ctx.invoke(cmd_ls, as_json=as_json)


@main.command("check")
@click.argument("host")
@click.option("--gpus", default=None, help="Comma-separated GPU indices you intend to use, e.g. 0,1.")
@click.option("--project", default=None, help="Caller project name.")
@click.option("--conv", default=None, help="Caller conversation ID (defaults to $ANTIGRAVITY_CONVERSATION_ID).")
@click.option("--json", "as_json", is_flag=True, help="Output JSON.")
def cmd_check(
    host: str,
    gpus: Optional[str],
    project: Optional[str],
    conv: Optional[str],
    as_json: bool,
) -> None:
    """Anti-collision check before accessing a remote host. Exits 2 if BLOCKED."""
    cid, _ = _resolve_conv_context(conv)
    db = LabFleetDB()
    res = db.check_lease(
        host=host,
        gpu_indices=_parse_gpus(gpus),
        requester_project=project,
        requester_conv=cid,
    )
    if as_json:
        click.echo(res.model_dump_json(indent=2))
    else:
        badge = {"clear": "[green]CLEAR[/green]", "warning": "[yellow]WARNING[/yellow]", "blocked": "[bold red]BLOCKED[/bold red]"}[res.severity]
        console.print(f"{badge} · {res.reason}")
        for l in res.active_leases:
            console.print(f"  - [{l.id}] {l.project} ({l.scope_label}, {l.mode.value}) conv={l.conversation_id or '-'} note={l.note}")
    if not res.allowed:
        sys.exit(2)


@main.command("claim")
@click.argument("host")
@click.option("--project", required=True, help="Project name (e.g. Project-Alpha, Train-V2).")
@click.option("--mode", type=click.Choice(["shared", "exclusive", "nvme_quiet"]), default="exclusive")
@click.option("--gpus", default=None, help="Optional GPU indices (e.g. 2,3,6,7). Omit to claim whole host.")
@click.option("--note", default="", help="Reason or benchmark note.")
@click.option("--conv", default=None, help="Antigravity conversation ID (auto-detected if omitted).")
@click.option("--hours", type=float, default=None, help="Auto-expire after N hours.")
@click.option("--force", is_flag=True, help="Override existing conflicts.")
def cmd_claim(
    host: str,
    project: str,
    mode: str,
    gpus: Optional[str],
    note: str,
    conv: Optional[str],
    hours: Optional[float],
    force: bool,
) -> None:
    """Claim a host or specific GPUs in the LabFleet lease ledger."""
    cfg = load_config()
    if not any(h.name == host for h in cfg.hosts):
        console.print(f"[red]Unknown host '{host}'. Run `fleet ls` or `fleet sync-ssh`.[/red]")
        sys.exit(1)
    cid, ctitle = _resolve_conv_context(conv)
    expires_at = (
        (datetime.now(timezone.utc) + timedelta(hours=hours)).isoformat(timespec="seconds")
        if hours
        else None
    )
    db = LabFleetDB()
    try:
        lease = db.create_lease(
            LeaseCreateRequest(
                host=host,
                gpu_indices=_parse_gpus(gpus),
                project=project,
                mode=LeaseMode(mode),
                conversation_id=cid,
                conversation_title=ctitle,
                note=note,
                expires_at=expires_at,
                force=force,
            )
        )
        console.print(f"[green]Claimed[/green] {lease.host} [{lease.scope_label}] for [bold]{lease.project}[/bold] ({lease.mode.value}) -> {lease.id}")
    except ValueError as exc:
        console.print(f"[bold red]{exc}[/bold red]")
        sys.exit(2)


@main.command("quiet")
@click.argument("host")
@click.option("--project", required=True)
@click.option("--note", default="NVMe quiet benchmark — do not touch")
@click.option("--hours", type=float, default=None)
@click.option("--force", is_flag=True)
@click.pass_context
def cmd_quiet(ctx: click.Context, host: str, project: str, note: str, hours: Optional[float], force: bool) -> None:
    """Shorthand for `fleet claim <host> --mode nvme_quiet` (also pauses live SSH probes)."""
    ctx.invoke(cmd_claim, host=host, project=project, mode="nvme_quiet", gpus=None, note=note, conv=None, hours=hours, force=force)


@main.command("release")
@click.argument("target")
def cmd_release(target: str) -> None:
    """Release a lease by lease_id (lease-xxxx) or release all active leases on a host."""
    db = LabFleetDB()
    if target.startswith("lease-"):
        n = db.release_lease(lease_id=target)
    else:
        n = db.release_lease(host=target)
    console.print(f"Released [bold]{n}[/bold] lease(s) matching '{target}'.")


@main.command("mode")
@click.argument("host")
@click.argument("probe_mode", type=click.Choice(["mock", "ssh", "disabled"]))
def cmd_mode(host: str, probe_mode: str) -> None:
    """Switch a host between mock, live ssh, or disabled probing."""
    cfg = load_config()
    hc = next((h for h in cfg.hosts if h.name == host), None)
    if not hc:
        console.print(f"[red]Host '{host}' not found.[/red]")
        sys.exit(1)
    hc.probe_mode = ProbeMode(probe_mode)
    save_config(cfg)
    console.print(f"Updated [bold cyan]{host}[/bold cyan] probe_mode -> [bold]{probe_mode}[/bold]")


@main.command("rm")
@click.argument("host")
def cmd_rm(host: str) -> None:
    """Remove a stale/expired host from LabFleet and add it to ignored_hosts."""
    cfg = load_config()
    before = len(cfg.hosts)
    cfg.hosts = [h for h in cfg.hosts if h.name != host]
    if len(cfg.hosts) == before:
        console.print(f"[red]Host '{host}' not found.[/red]")
        sys.exit(1)
    if host not in cfg.ignored_hosts:
        cfg.ignored_hosts.append(host)
    save_config(cfg)
    db = LabFleetDB()
    db.release_lease(host=host)
    console.print(f"Removed & ignored stale host [bold]{host}[/bold].")


@main.command("watch")
@click.argument("host")
@click.option("--name", required=True, help="Human-friendly experiment label.")
@click.option("--kind", type=click.Choice(["tmux", "logfile", "process"]), default="tmux")
@click.option("--target", required=True, help="tmux session name, logfile path, or process pattern.")
@click.option("--project", default="", help="Associated project.")
@click.option("--regex", "progress_regex", default=None, help="Optional regex with 1 (pct) or 2 (cur/total) groups.")
def cmd_watch(
    host: str,
    name: str,
    kind: str,
    target: str,
    project: str,
    progress_regex: Optional[str],
) -> None:
    """Attach an experiment progress/exit watcher to a host."""
    cid, _ = _resolve_conv_context(None)
    db = LabFleetDB()
    w = db.create_watcher(
        WatcherCreateRequest(
            host=host,
            name=name,
            project=project,
            kind=WatcherKind(kind),
            target=target,
            progress_regex=progress_regex,
            conversation_id=cid,
        )
    )
    console.print(f"[green]Watcher created[/green] {w.id}: [{w.host}] {w.name} ({w.kind.value}:{w.target})")


@main.command("unwatch")
@click.argument("watcher_id")
def cmd_unwatch(watcher_id: str) -> None:
    db = LabFleetDB()
    n = db.delete_watcher(watcher_id)
    console.print(f"Removed {n} watcher(s).")


@main.command("alerts")
@click.option("--unacked", is_flag=True)
@click.option("--ack-all", is_flag=True)
def cmd_alerts(unacked: bool, ack_all: bool) -> None:
    db = LabFleetDB()
    if ack_all:
        n = db.ack_alert()
        console.print(f"Acknowledged {n} alerts.")
        return
    rows = db.list_alerts(limit=30, unacked_only=unacked)
    if not rows:
        console.print("[dim]No alerts.[/dim]")
        return
    for a in rows:
        flag = "✓" if a.acknowledged else "!"
        console.print(f"[{flag}] [{a.severity.value.upper()}] {a.created_at} {a.host} · {a.title} — {a.message}")


@main.command("test-alert")
@click.option("--host", default="nvme-node-01")
@click.option("--dry-run/--live", default=True, help="Default --dry-run avoids sending real notifications.")
def cmd_test_alert(host: str, dry_run: bool) -> None:
    cfg = load_config()
    db = LabFleetDB()
    engine = AlertEngine(db=db, cfg=cfg.alerts)
    ev = engine.emit(
        host=host,
        rule="cli_test",
        severity=AlertSeverity.WARNING,
        title=f"CLI 测试告警 · {host}",
        message="验证 LabFleet 通知链路正常。",
        dedupe_suffix=str(datetime.now().timestamp()),
        dry_run=dry_run,
    )
    console.print(f"Alert recorded: {ev.id if ev else 'skipped'} | channels={ev.delivered_channels if ev else []}")


@main.command("serve")
@click.option("--host", default="127.0.0.1")
@click.option("--port", default=8787, type=int)
def cmd_serve(host: str, port: int) -> None:
    """Run the LabFleet backend + Web UI server."""
    fetch_antigravity_conversations_sync(include_archived=False)
    app = create_app(enable_scheduler=True)
    console.print(f"[bold green]LabFleet Command Center[/bold green] listening on http://{host}:{port}")
    uvicorn.run(app, host=host, port=port, log_level="warning")


if __name__ == "__main__":
    main()
