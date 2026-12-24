from __future__ import annotations

import math
import time
from typing import Optional

from .models import (
    DiskEntry,
    DiskInfo,
    DiskScanResult,
    GPUInfo,
    GPUProcess,
    HostConfig,
    HostSnapshot,
    HostStatus,
    ProbeMode,
    TmuxSessionInfo,
    TopProcessInfo,
    WatcherKind,
    WatcherState,
    utc_now_iso,
)
from .ssh_probe import parse_watcher_output


class MockProber:
    """Deterministic-with-gentle-drift simulator for safe local development & demos."""

    def __init__(self) -> None:
        self._start = time.monotonic()

    def _wave(self, seed: int, amp: float = 1.0) -> float:
        elapsed = time.monotonic() - self._start
        return math.sin(elapsed / 9.0 + seed * 1.7) * amp

    async def probe_host(self, hc: HostConfig) -> HostSnapshot:
        name = hc.name
        h = name.lower()
        seed = sum(ord(c) for c in name)
        gpu_count = hc.expected_gpus or (8 if any(k in h for k in ("h100", "h200", "a100")) else (4 if "gpu" in h else 0))

        if gpu_count >= 4:
            gpus = []
            model_name = "NVIDIA H100-80GB" if gpu_count >= 8 else "NVIDIA RTX 4090"
            mem_tot = 81559.0 if gpu_count >= 8 else 24564.0
            for i in range(gpu_count):
                busy = (i % 2 == 0)
                util = round(max(0.0, min(100.0, (82.0 + self._wave(seed + i, 8.0)) if busy else 0.0)), 1)
                mem = round(mem_tot * 0.78 if busy else 380.0, 0)
                procs = [GPUProcess(pid=21000 + i, name="python3 (train.py)", used_mb=mem)] if busy else []
                gpus.append(
                    GPUInfo(
                        index=i,
                        name=model_name,
                        util_pct=util,
                        mem_used_mb=mem,
                        mem_total_mb=mem_tot,
                        temp_c=round(66.0 + (i % 4) * 2 + self._wave(i, 1.5), 1) if busy else 33.0,
                        power_w=round(310.0 + self._wave(i, 15.0), 1) if busy else 42.0,
                        processes=procs,
                    )
                )
            return HostSnapshot(
                host=name,
                ts=utc_now_iso(),
                probe_mode=ProbeMode.MOCK,
                status=HostStatus.ONLINE,
                rtt_ms=14.2,
                uptime_sec=1428400,
                cpu_pct=round(44.0 + self._wave(seed, 5.0), 1),
                cpu_cores=128,
                load_1m=22.4,
                load_5m=20.8,
                load_15m=18.9,
                mem_used_gb=296.0,
                mem_total_gb=1024.0,
                gpus=gpus,
                disks=[
                    DiskInfo(mount="/", device="/dev/nvme0n1p2", total_gb=480.0, used_gb=198.0, avail_gb=282.0, used_pct=41.2, read_mb_s=2.4, write_mb_s=1.2, io_active=False),
                    DiskInfo(mount="/mnt/ssd1", device="/dev/nvme1n1", total_gb=3580.0, used_gb=3140.0, avail_gb=440.0, used_pct=87.7, read_mb_s=148.0, write_mb_s=62.5, io_active=True, fill_eta_hours=5.2),
                ],
                tmux_sessions=[
                    TmuxSessionInfo(name="train_main", windows=2, attached=False, active_command="python3"),
                    TmuxSessionInfo(name="eval_worker", windows=1, attached=False, active_command="python3"),
                ],
                top_processes=[
                    TopProcessInfo(pid=21002, user="researcher", cpu_pct=360.0, mem_pct=12.8, elapsed="06:42:11", command="python3 train.py --batch-size 64 --bf16"),
                ],
            )

        is_nvme = any(k in h for k in ("nvme", "storage", "node-01"))
        cores = 96 if is_nvme else 32
        mem_tot = 512.0 if is_nvme else 128.0
        base_cpu = round((58.0 if "01" in h else 4.5 + (seed % 6)) + abs(self._wave(seed, 3.0)), 1)
        disk_pct = round(30.0 + (seed % 45), 1)
        tot_gb = 3580.0 if is_nvme else 1800.0
        used_gb = round(tot_gb * disk_pct / 100.0, 1)
        io_busy = "01" in h
        return HostSnapshot(
            host=name,
            ts=utc_now_iso(),
            probe_mode=ProbeMode.MOCK,
            status=HostStatus.ONLINE,
            rtt_ms=round(10.0 + (seed % 14), 1),
            uptime_sec=750000 + (seed % 20) * 36000,
            cpu_pct=base_cpu,
            cpu_cores=cores,
            load_1m=round(base_cpu / 10.0, 2),
            load_5m=round(base_cpu / 11.0, 2),
            load_15m=round(base_cpu / 12.0, 2),
            mem_used_gb=round(mem_tot * (0.12 + (seed % 8) * 0.02), 1),
            mem_total_gb=mem_tot,
            disks=[
                DiskInfo(mount="/", device="/dev/nvme0n1p1", total_gb=500.0, used_gb=158.0, avail_gb=342.0, used_pct=31.6, read_mb_s=0.2, write_mb_s=0.1, io_active=False),
                DiskInfo(mount="/mnt/nvme0", device="/dev/nvme1n1", total_gb=tot_gb, used_gb=used_gb, avail_gb=round(tot_gb - used_gb, 1), used_pct=disk_pct, read_mb_s=520.0 if io_busy else 0.3, write_mb_s=45.0 if io_busy else 0.1, io_active=io_busy),
            ],
            tmux_sessions=[TmuxSessionInfo(name="nvme_bench", windows=1, attached=False, active_command="bench")] if io_busy else [],
            top_processes=[
                TopProcessInfo(pid=88102, user="researcher", cpu_pct=920.0, mem_pct=21.4, elapsed="01:18:09", command="./nvme_bench --dataset 100m --threads 32")
            ] if io_busy else [],
        )

    async def probe_watcher(
        self,
        host: str,
        kind: WatcherKind,
        target: str,
        progress_regex: Optional[str] = None,
        error_regex: Optional[str] = None,
    ) -> tuple[WatcherState, Optional[str], Optional[float], str]:
        step = int((time.monotonic() - self._start) // 10)
        cur = min(100, 48 + (step * 3) % 50)
        tail = (
            f"[{host}] {kind.value}:{target} running cleanly\n"
            f"[progress] completed {cur}/100 batches ({cur}%) | throughput=1420 items/s"
        )
        return parse_watcher_output(tail, progress_regex, error_regex)

    async def scan_disk_top_entries(
        self, host: str, mount: str, limit: int = 15
    ) -> DiskScanResult:
        prefix = mount.rstrip("/") or ""
        entries = [
            DiskEntry(path=f"{prefix}/datasets", size_gb=1420.5, owner="researcher", mtime="2026-12-10"),
            DiskEntry(path=f"{prefix}/checkpoints", size_gb=812.3, owner="researcher", mtime="2026-12-22"),
            DiskEntry(path=f"{prefix}/indexes", size_gb=640.0, owner="teammate", mtime="2026-11-18"),
            DiskEntry(path=f"{prefix}/hf_cache", size_gb=185.4, owner="researcher", mtime="2026-12-20"),
            DiskEntry(path=f"{prefix}/logs", size_gb=42.8, owner="researcher", mtime="2026-12-24"),
        ][:limit]
        return DiskScanResult(
            host=host,
            mount=mount,
            total_scanned_gb=round(sum(e.size_gb for e in entries), 2),
            entries=entries,
        )
