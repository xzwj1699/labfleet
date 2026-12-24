from __future__ import annotations

from contextlib import asynccontextmanager
from pathlib import Path
from typing import Optional

from fastapi import FastAPI, HTTPException, Query
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel

from .alerts import AlertEngine
from .config import (
    load_config,
    save_config,
    sync_ssh_hosts_into_config,
)
from .conversations import fetch_antigravity_conversations
from .db import LabFleetDB
from .models import (
    AlertConfig,
    AlertSeverity,
    AppConfig,
    HostConfig,
    LeaseCreateRequest,
    ProbeMode,
    WatcherCreateRequest,
)
from .scheduler import FleetScheduler


class HostPatchRequest(BaseModel):
    probe_mode: Optional[ProbeMode] = None
    group: Optional[str] = None
    notes: Optional[str] = None
    tags: Optional[list[str]] = None
    expected_gpus: Optional[int] = None


class SettingsUpdateRequest(BaseModel):
    alerts: Optional[AlertConfig] = None
    poll_active_sec: Optional[int] = None
    poll_idle_sec: Optional[int] = None
    max_concurrent_per_jump: Optional[int] = None
    ssh_timeout_sec: Optional[int] = None
    snapshot_retention_hours: Optional[int] = None


class TestAlertRequest(BaseModel):
    host: str = "nvme-node-01"
    severity: AlertSeverity = AlertSeverity.WARNING
    dry_run: bool = True


def create_app(
    config_path: Optional[Path] = None,
    db_path: Optional[Path] = None,
    enable_scheduler: bool = True,
) -> FastAPI:
    cfg = load_config(config_path=config_path, auto_init=True)
    db = LabFleetDB(db_path=db_path)
    alert_engine = AlertEngine(db=db, cfg=cfg.alerts)
    scheduler = FleetScheduler(cfg=cfg, db=db, alert_engine=alert_engine)

    @asynccontextmanager
    async def lifespan(_app: FastAPI):
        if enable_scheduler:
            scheduler.start()
        try:
            yield
        finally:
            if enable_scheduler:
                await scheduler.stop()

    app = FastAPI(title="LabFleet Command Center", version="0.1.0", lifespan=lifespan)
    app.add_middleware(
        CORSMiddleware,
        allow_origins=["http://127.0.0.1:5173", "http://localhost:5173", "http://127.0.0.1:8787", "http://localhost:8787"],
        allow_credentials=True,
        allow_methods=["*"],
        allow_headers=["*"],
    )

    state = {
        "cfg": cfg,
        "config_path": config_path,
        "db": db,
        "alerts": alert_engine,
        "scheduler": scheduler,
    }
    app.state.labfleet = state

    def get_cfg() -> AppConfig:
        return state["cfg"]

    def persist_cfg(new_cfg: AppConfig) -> None:
        state["cfg"] = new_cfg
        save_config(new_cfg, config_path=state["config_path"])
        scheduler.update_config(new_cfg)

    @app.get("/api/health")
    async def health():
        return {"ok": True, "version": "0.1.0", "hosts": len(get_cfg().hosts)}

    @app.get("/api/overview")
    async def overview():
        scheduler.touch_ui_activity()
        cur_cfg = get_cfg()
        snaps = db.get_latest_snapshots()
        leases = db.list_leases(active_only=True)
        watchers = db.list_watchers(active_only=True)
        unacked_alerts = db.list_alerts(limit=50, unacked_only=True)

        leases_by_host: dict[str, list] = {}
        for l in leases:
            leases_by_host.setdefault(l.host, []).append(l.model_dump(mode="json"))

        watchers_by_host: dict[str, list] = {}
        for w in watchers:
            watchers_by_host.setdefault(w.host, []).append(w.model_dump(mode="json"))

        host_items = []
        total_gpus = 0
        busy_gpus = 0
        online_count = 0
        quiet_count = 0
        leased_hosts = set()
        disk_warning_hosts = 0

        for hc in cur_cfg.hosts:
            snap = snaps.get(hc.name)
            h_leases = leases_by_host.get(hc.name, [])
            if h_leases:
                leased_hosts.add(hc.name)
            if snap:
                if snap.status.value == "online":
                    online_count += 1
                if snap.nvme_quiet_active or snap.status.value == "quiet_paused":
                    quiet_count += 1
                total_gpus += len(snap.gpus)
                busy_gpus += sum(1 for g in snap.gpus if g.util_pct >= 15.0 or g.mem_used_mb >= 2048.0)
                if any(d.used_pct >= cur_cfg.alerts.disk_warn_pct for d in snap.disks):
                    disk_warning_hosts += 1
            host_items.append(
                {
                    "config": hc.model_dump(mode="json"),
                    "snapshot": snap.model_dump(mode="json") if snap else None,
                    "leases": h_leases,
                    "watchers": watchers_by_host.get(hc.name, []),
                }
            )

        return {
            "summary": {
                "total_hosts": len(cur_cfg.hosts),
                "online_hosts": online_count,
                "leased_hosts": len(leased_hosts),
                "quiet_hosts": quiet_count,
                "total_gpus": total_gpus,
                "busy_gpus": busy_gpus,
                "active_watchers": len(watchers),
                "unacked_alerts": len(unacked_alerts),
                "disk_warning_hosts": disk_warning_hosts,
                "live_ssh_hosts": sum(1 for h in cur_cfg.hosts if h.probe_mode == ProbeMode.SSH),
                "mock_hosts": sum(1 for h in cur_cfg.hosts if h.probe_mode == ProbeMode.MOCK),
                "last_poll_ts": scheduler._last_poll_ts,
                "polling_now": scheduler._polling_now,
            },
            "hosts": host_items,
            "watchers": [w.model_dump(mode="json") for w in watchers],
            "unacked_alerts": [a.model_dump(mode="json") for a in unacked_alerts[:15]],
        }

    @app.post("/api/refresh")
    async def refresh_all():
        snaps = await scheduler.poll_all()
        return {"polled": len(snaps), "last_poll_ts": scheduler._last_poll_ts}

    @app.post("/api/hosts/{host}/probe")
    async def probe_single(host: str, ignore_quiet: bool = False):
        hc = next((h for h in get_cfg().hosts if h.name == host), None)
        if not hc:
            raise HTTPException(status_code=404, detail=f"Host '{host}' not found")
        snap = await scheduler.probe_one(hc, force_ignore_quiet=ignore_quiet)
        return snap.model_dump(mode="json")

    @app.patch("/api/hosts/{host}")
    async def patch_host(host: str, req: HostPatchRequest):
        cur_cfg = get_cfg()
        target: Optional[HostConfig] = next((h for h in cur_cfg.hosts if h.name == host), None)
        if not target:
            raise HTTPException(status_code=404, detail=f"Host '{host}' not found")
        if req.probe_mode is not None:
            target.probe_mode = req.probe_mode
        if req.group is not None:
            target.group = req.group
        if req.notes is not None:
            target.notes = req.notes
        if req.tags is not None:
            target.tags = req.tags
        if req.expected_gpus is not None:
            target.expected_gpus = req.expected_gpus
        persist_cfg(cur_cfg)
        return target.model_dump(mode="json")

    @app.delete("/api/hosts/{host}")
    async def remove_host(host: str, ignore: bool = True):
        cur_cfg = get_cfg()
        before = len(cur_cfg.hosts)
        cur_cfg.hosts = [h for h in cur_cfg.hosts if h.name != host]
        if len(cur_cfg.hosts) == before:
            raise HTTPException(status_code=404, detail=f"Host '{host}' not found")
        if ignore and host not in cur_cfg.ignored_hosts:
            cur_cfg.ignored_hosts.append(host)
        db.release_lease(host=host)
        for w in db.list_watchers(host=host, active_only=True):
            db.delete_watcher(w.id)
        persist_cfg(cur_cfg)
        return {"removed": host, "ignored": ignore}

    @app.post("/api/hosts/sync-ssh")
    async def sync_ssh():
        cur_cfg, added = sync_ssh_hosts_into_config(get_cfg())
        persist_cfg(cur_cfg)
        return {"added": added, "total_hosts": len(cur_cfg.hosts)}

    @app.get("/api/hosts/{host}/history")
    async def host_history(host: str, limit: int = Query(default=120, ge=1, le=500)):
        return {"host": host, "points": db.get_host_history(host, limit=limit)}

    @app.post("/api/hosts/{host}/disk-scan")
    async def disk_scan(
        host: str,
        mount: str = Query(..., description="Mount path to scan, e.g. /mnt/ssd1"),
        limit: int = Query(default=15, ge=1, le=50),
        ignore_quiet: bool = False,
    ):
        hc = next((h for h in get_cfg().hosts if h.name == host), None)
        if not hc:
            raise HTTPException(status_code=404, detail=f"Host '{host}' not found")
        if hc.probe_mode == ProbeMode.DISABLED:
            raise HTTPException(status_code=400, detail="Host probing is disabled")
        if hc.probe_mode == ProbeMode.SSH and db.is_host_nvme_quiet(host) and not ignore_quiet:
            raise HTTPException(
                status_code=409,
                detail="Host is under NVMe-QUIET protection; disk scan blocked to prevent I/O jitter.",
            )
        if hc.probe_mode == ProbeMode.SSH:
            res = await scheduler.ssh_prober.scan_disk_top_entries(host, mount, limit=limit)
        else:
            res = await scheduler.mock_prober.scan_disk_top_entries(host, mount, limit=limit)
        return res.model_dump(mode="json")

    # ---- Leases ----

    @app.get("/api/leases")
    async def list_leases(host: Optional[str] = None, active_only: bool = True):
        return [l.model_dump(mode="json") for l in db.list_leases(host=host, active_only=active_only)]

    @app.post("/api/leases")
    async def create_lease(req: LeaseCreateRequest):
        if not any(h.name == req.host for h in get_cfg().hosts):
            raise HTTPException(status_code=404, detail=f"Host '{req.host}' not found")
        try:
            lease = db.create_lease(req)
            return lease.model_dump(mode="json")
        except ValueError as exc:
            raise HTTPException(status_code=409, detail=str(exc))

    @app.delete("/api/leases/{lease_id}")
    async def delete_lease(lease_id: str):
        count = db.release_lease(lease_id=lease_id)
        if count == 0:
            raise HTTPException(status_code=404, detail=f"Active lease '{lease_id}' not found")
        return {"released": count, "lease_id": lease_id}

    @app.get("/api/leases/check")
    async def check_lease(
        host: str,
        gpus: Optional[str] = None,
        project: Optional[str] = None,
        conv: Optional[str] = None,
    ):
        gpu_list = [int(x.strip()) for x in gpus.split(",") if x.strip().isdigit()] if gpus else []
        res = db.check_lease(host=host, gpu_indices=gpu_list, requester_project=project, requester_conv=conv)
        return res.model_dump(mode="json")

    # ---- Watchers ----

    @app.get("/api/watchers")
    async def list_watchers(host: Optional[str] = None):
        return [w.model_dump(mode="json") for w in db.list_watchers(host=host, active_only=True)]

    @app.post("/api/watchers")
    async def create_watcher(req: WatcherCreateRequest):
        if not any(h.name == req.host for h in get_cfg().hosts):
            raise HTTPException(status_code=404, detail=f"Host '{req.host}' not found")
        w = db.create_watcher(req)
        await scheduler.poll_watchers()
        refreshed = next((x for x in db.list_watchers(host=req.host) if x.id == w.id), w)
        return refreshed.model_dump(mode="json")

    @app.delete("/api/watchers/{watcher_id}")
    async def delete_watcher(watcher_id: str):
        count = db.delete_watcher(watcher_id)
        if count == 0:
            raise HTTPException(status_code=404, detail="Watcher not found")
        return {"deleted": count}

    @app.post("/api/watchers/poll")
    async def poll_watchers_now():
        await scheduler.poll_watchers()
        return {"watchers": [w.model_dump(mode="json") for w in db.list_watchers(active_only=True)]}

    # ---- Alerts ----

    @app.get("/api/alerts")
    async def list_alerts(limit: int = 100, unacked_only: bool = False):
        return [a.model_dump(mode="json") for a in db.list_alerts(limit=limit, unacked_only=unacked_only)]

    @app.post("/api/alerts/ack")
    async def ack_alerts(alert_id: Optional[str] = None):
        n = db.ack_alert(alert_id=alert_id)
        return {"acknowledged": n}

    @app.post("/api/alerts/test")
    async def test_alert(req: TestAlertRequest):
        ev = alert_engine.emit(
            host=req.host,
            rule="manual_test",
            severity=req.severity,
            title=f"测试告警 · {req.host}",
            message="这是一条来自 LabFleet 看板的手动测试通知。",
            dedupe_suffix=str(id(req)),
            dry_run=req.dry_run,
            ignore_quiet_hours=True,
        )
        return ev.model_dump(mode="json") if ev else {"skipped": True}

    # ---- Settings & Conversations ----

    @app.get("/api/settings")
    async def get_settings():
        cur = get_cfg()
        return {
            "alerts": cur.alerts.model_dump(mode="json"),
            "poll_active_sec": cur.poll_active_sec,
            "poll_idle_sec": cur.poll_idle_sec,
            "max_concurrent_per_jump": cur.max_concurrent_per_jump,
            "ssh_timeout_sec": cur.ssh_timeout_sec,
            "snapshot_retention_hours": cur.snapshot_retention_hours,
        }

    @app.put("/api/settings")
    async def update_settings(req: SettingsUpdateRequest):
        cur = get_cfg()
        if req.alerts is not None:
            cur.alerts = req.alerts
        if req.poll_active_sec is not None:
            cur.poll_active_sec = max(5, req.poll_active_sec)
        if req.poll_idle_sec is not None:
            cur.poll_idle_sec = max(15, req.poll_idle_sec)
        if req.max_concurrent_per_jump is not None:
            cur.max_concurrent_per_jump = max(1, min(16, req.max_concurrent_per_jump))
        if req.ssh_timeout_sec is not None:
            cur.ssh_timeout_sec = max(3, min(60, req.ssh_timeout_sec))
        if req.snapshot_retention_hours is not None:
            cur.snapshot_retention_hours = max(1, req.snapshot_retention_hours)
        persist_cfg(cur)
        return await get_settings()

    @app.get("/api/conversations")
    async def get_conversations():
        convs = await fetch_antigravity_conversations(include_archived=False)
        return [c.model_dump(mode="json") for c in convs]

    # ---- Serve Built Frontend ----
    dist_dir = Path(__file__).resolve().parents[2] / "frontend" / "dist"
    if dist_dir.is_dir():
        assets_dir = dist_dir / "assets"
        if assets_dir.is_dir():
            app.mount("/assets", StaticFiles(directory=str(assets_dir)), name="assets")

        @app.get("/{full_path:path}")
        async def serve_spa(full_path: str):
            if full_path.startswith("api/"):
                raise HTTPException(status_code=404, detail="Not found")
            candidate = dist_dir / full_path
            if full_path and candidate.is_file():
                return FileResponse(str(candidate))
            index_file = dist_dir / "index.html"
            if index_file.is_file():
                return FileResponse(str(index_file))
            raise HTTPException(status_code=404, detail="Frontend not built")

    return app
