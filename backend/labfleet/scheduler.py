from __future__ import annotations

import asyncio
import time
from typing import Optional

from .alerts import AlertEngine
from .db import LabFleetDB
from .mock_probe import MockProber
from .models import (
    AppConfig,
    HostConfig,
    HostSnapshot,
    HostStatus,
    ProbeMode,
    utc_now_iso,
)
from .ssh_probe import SSHProber


class FleetScheduler:
    def __init__(
        self,
        cfg: AppConfig,
        db: LabFleetDB,
        alert_engine: AlertEngine,
        ssh_prober: Optional[SSHProber] = None,
        mock_prober: Optional[MockProber] = None,
    ) -> None:
        self.cfg = cfg
        self.db = db
        self.alerts = alert_engine
        self.ssh_prober = ssh_prober or SSHProber(timeout_sec=cfg.ssh_timeout_sec)
        self.mock_prober = mock_prober or MockProber()
        self._task: Optional[asyncio.Task] = None
        self._stop_event = asyncio.Event()
        self._last_ui_activity = time.monotonic()
        self._jump_sems: dict[str, asyncio.Semaphore] = {}
        self._last_poll_ts: Optional[str] = None
        self._polling_now = False

    def touch_ui_activity(self) -> None:
        self._last_ui_activity = time.monotonic()

    def _get_jump_sem(self, jump: Optional[str]) -> asyncio.Semaphore:
        key = jump or "__direct__"
        if key not in self._jump_sems:
            self._jump_sems[key] = asyncio.Semaphore(max(1, self.cfg.max_concurrent_per_jump))
        return self._jump_sems[key]

    def update_config(self, cfg: AppConfig) -> None:
        self.cfg = cfg
        self.alerts.update_config(cfg.alerts)
        self.ssh_prober.timeout_sec = cfg.ssh_timeout_sec
        self._jump_sems.clear()

    async def probe_one(self, hc: HostConfig, force_ignore_quiet: bool = False) -> HostSnapshot:
        prev_map = self.db.get_latest_snapshots()
        prev_snap = prev_map.get(hc.name)

        if hc.probe_mode == ProbeMode.DISABLED:
            snap = HostSnapshot(
                host=hc.name,
                ts=utc_now_iso(),
                probe_mode=ProbeMode.DISABLED,
                status=HostStatus.DISABLED,
            )
            self.db.save_snapshot(snap)
            return snap

        quiet_active = self.db.is_host_nvme_quiet(hc.name)
        if quiet_active and hc.probe_mode == ProbeMode.SSH and not force_ignore_quiet:
            # Strict zero-interference protection for NVMe-QUIET benchmarks!
            snap = HostSnapshot(
                host=hc.name,
                ts=utc_now_iso(),
                probe_mode=ProbeMode.SSH,
                status=HostStatus.QUIET_PAUSED,
                nvme_quiet_active=True,
                error="已开启 NVMe-QUIET 保护锁，自动暂停 SSH 探测避免磁盘抖动",
            )
            self.db.save_snapshot(snap)
            return snap

        sem = self._get_jump_sem(hc.proxy_jump)
        async with sem:
            if hc.probe_mode == ProbeMode.SSH:
                snap = await self.ssh_prober.probe_host(hc)
            else:
                snap = await self.mock_prober.probe_host(hc)

        snap.nvme_quiet_active = quiet_active

        # Enrich disk fill ETA from recent DB snapshots
        if snap.status == HostStatus.ONLINE:
            for d in snap.disks:
                if d.fill_eta_hours is None:
                    d.fill_eta_hours = self.db.estimate_disk_fill_eta(hc.name, d.mount)

        self.db.save_snapshot(snap)
        # Never push real external notifications for simulated MOCK telemetry
        self.alerts.evaluate_snapshot(
            snap, prev_snap=prev_snap, dry_run=(snap.probe_mode == ProbeMode.MOCK)
        )
        return snap

    async def poll_watchers(self) -> None:
        host_map = {h.name: h for h in self.cfg.hosts}
        watchers = self.db.list_watchers(active_only=True)
        for w in watchers:
            hc = host_map.get(w.host)
            if not hc or hc.probe_mode == ProbeMode.DISABLED:
                continue
            if hc.probe_mode == ProbeMode.SSH and self.db.is_host_nvme_quiet(w.host):
                continue
            prev_state = w.last_state
            if hc.probe_mode == ProbeMode.SSH:
                new_state, prog, pct, tail = await self.ssh_prober.probe_watcher(
                    w.host, w.kind, w.target, w.progress_regex, w.error_regex
                )
            else:
                new_state, prog, pct, tail = await self.mock_prober.probe_watcher(
                    w.host, w.kind, w.target, w.progress_regex, w.error_regex
                )
            self.db.update_watcher_status(w.id, new_state, prog, pct, tail)
            self.alerts.evaluate_watcher(
                w, prev_state, new_state, tail, dry_run=(hc.probe_mode == ProbeMode.MOCK)
            )

    async def poll_all(self) -> list[HostSnapshot]:
        self._polling_now = True
        try:
            tasks = [self.probe_one(hc) for hc in self.cfg.hosts]
            snaps = list(await asyncio.gather(*tasks))
            await self.poll_watchers()
            self.db.prune_old_snapshots(self.cfg.snapshot_retention_hours)
            self._last_poll_ts = utc_now_iso()
            return snaps
        finally:
            self._polling_now = False

    async def _loop(self) -> None:
        while not self._stop_event.is_set():
            try:
                await self.poll_all()
            except Exception:
                pass
            ui_recent = (time.monotonic() - self._last_ui_activity) < 120.0
            interval = self.cfg.poll_active_sec if ui_recent else self.cfg.poll_idle_sec
            try:
                await asyncio.wait_for(self._stop_event.wait(), timeout=max(3, interval))
            except asyncio.TimeoutError:
                pass

    def start(self) -> None:
        if self._task is None or self._task.done():
            self._stop_event.clear()
            self._task = asyncio.create_task(self._loop())

    async def stop(self) -> None:
        self._stop_event.set()
        if self._task:
            try:
                await asyncio.wait_for(self._task, timeout=5.0)
            except Exception:
                self._task.cancel()
            self._task = None
