from __future__ import annotations

import asyncio
import base64
import json
import re
import shlex
import time
from pathlib import Path
from typing import Optional

from .config import DEFAULT_CONTROL_DIR, get_data_dir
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

# Strictly read-only remote collector. Writes zero files, reads only /proc, df, nvidia-smi, tmux, ps.
REMOTE_COLLECTOR_PY = r"""
import json, os, shutil, subprocess, time

def run(cmd, timeout=4):
    try:
        p = subprocess.run(cmd, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, text=True, timeout=timeout)
        return p.stdout if p.returncode == 0 else ""
    except Exception:
        return ""

def read_cpu():
    try:
        with open("/proc/stat") as f:
            parts = [int(x) for x in f.readline().split()[1:]]
        idle = parts[3] + (parts[4] if len(parts) > 4 else 0)
        return idle, sum(parts)
    except Exception:
        return 0, 0

def read_diskstats():
    stats = {}
    try:
        with open("/proc/diskstats") as f:
            for line in f:
                p = line.split()
                if len(p) >= 14:
                    # dev -> (sectors_read, sectors_written)
                    stats[p[2]] = (int(p[5]), int(p[9]))
    except Exception:
        pass
    return stats

i0, t0 = read_cpu()
d0 = read_diskstats()
ts0 = time.monotonic()
time.sleep(0.2)
i1, t1 = read_cpu()
d1 = read_diskstats()
dt = max(time.monotonic() - ts0, 0.05)

cpu_pct = round(100.0 * (1.0 - (i1 - i0) / max(t1 - t0, 1)), 1) if t1 > t0 else 0.0
try:
    la = os.getloadavg()
except Exception:
    la = (0.0, 0.0, 0.0)
cores = os.cpu_count() or 0

uptime_sec = None
try:
    with open("/proc/uptime") as f:
        uptime_sec = int(float(f.read().split()[0]))
except Exception:
    pass

mem = {}
try:
    with open("/proc/meminfo") as f:
        for line in f:
            if ":" in line:
                k, v = line.split(":", 1)
                mem[k.strip()] = int(v.strip().split()[0])
except Exception:
    pass

mem_total_gb = round(mem.get("MemTotal", 0) / 1048576.0, 2)
mem_avail_gb = round(mem.get("MemAvailable", mem.get("MemFree", 0)) / 1048576.0, 2)
mem_used_gb = round(max(mem_total_gb - mem_avail_gb, 0.0), 2)
swap_total_gb = round(mem.get("SwapTotal", 0) / 1048576.0, 2)
swap_used_gb = round(max(swap_total_gb - mem.get("SwapFree", 0) / 1048576.0, 0.0), 2)

# Disks
dev_io = {}
for dev, (r1, w1) in d1.items():
    if dev in d0:
        r0, w0 = d0[dev]
        dev_io[dev] = (
            round(max(r1 - r0, 0) * 512 / 1048576.0 / dt, 2),
            round(max(w1 - w0, 0) * 512 / 1048576.0 / dt, 2),
        )

disks = []
df_out = run(["df", "-PB1", "-x", "tmpfs", "-x", "devtmpfs", "-x", "overlay", "-x", "squashfs"])
seen_mounts = set()
for line in df_out.splitlines()[1:]:
    p = line.split()
    if len(p) < 6:
        continue
    dev, total_b, used_b, avail_b, pct_s, mount = p[0], p[1], p[2], p[3], p[4], p[5]
    if not dev.startswith("/dev/") or mount in seen_mounts:
        continue
    if mount.startswith(("/boot", "/snap", "/run", "/sys", "/proc")):
        continue
    seen_mounts.add(mount)
    try:
        total_gb = round(int(total_b) / (1024**3), 1)
        used_gb = round(int(used_b) / (1024**3), 1)
        avail_gb = round(int(avail_b) / (1024**3), 1)
        used_pct = float(pct_s.rstrip("%"))
    except Exception:
        continue
    if total_gb < 10.0 and mount != "/":
        continue
    base_dev = os.path.basename(dev)
    rmb, wmb = dev_io.get(base_dev, (0.0, 0.0))
    if rmb == 0.0 and wmb == 0.0:
        # fallback strip partition suffix (nvme0n1p1 -> nvme0n1, sda1 -> sda)
        parent = base_dev.rstrip("0123456789")
        if parent.endswith("p") and base_dev.startswith("nvme"):
            parent = parent[:-1]
        rmb, wmb = dev_io.get(parent, (0.0, 0.0))
    disks.append({
        "mount": mount,
        "device": dev,
        "total_gb": total_gb,
        "used_gb": used_gb,
        "avail_gb": avail_gb,
        "used_pct": used_pct,
        "read_mb_s": rmb,
        "write_mb_s": wmb,
        "io_active": (rmb + wmb) >= 2.0,
    })

# GPUs
gpus = []
if shutil.which("nvidia-smi"):
    g_out = run([
        "nvidia-smi",
        "--query-gpu=index,name,utilization.gpu,memory.used,memory.total,temperature.gpu,power.draw,uuid",
        "--format=csv,noheader,nounits",
    ])
    uuid_to_idx = {}
    for line in g_out.splitlines():
        parts = [x.strip() for x in line.split(",")]
        if len(parts) < 8:
            continue
        def fval(s):
            try:
                return float(s)
            except Exception:
                return None
        idx = int(parts[0])
        uuid_to_idx[parts[7]] = idx
        gpus.append({
            "index": idx,
            "name": parts[1],
            "util_pct": fval(parts[2]) or 0.0,
            "mem_used_mb": fval(parts[3]) or 0.0,
            "mem_total_mb": fval(parts[4]) or 0.0,
            "temp_c": fval(parts[5]),
            "power_w": fval(parts[6]),
            "processes": [],
        })
    p_out = run([
        "nvidia-smi",
        "--query-compute-apps=gpu_uuid,pid,process_name,used_gpu_memory",
        "--format=csv,noheader,nounits",
    ])
    idx_map = {g["index"]: g for g in gpus}
    for line in p_out.splitlines():
        parts = [x.strip() for x in line.split(",")]
        if len(parts) < 4:
            continue
        gidx = uuid_to_idx.get(parts[0])
        if gidx is not None and gidx in idx_map:
            try:
                idx_map[gidx]["processes"].append({
                    "pid": int(parts[1]),
                    "name": os.path.basename(parts[2]),
                    "used_mb": float(parts[3]) if parts[3] not in ("[N/A]", "N/A", "") else 0.0,
                })
            except Exception:
                pass

# Tmux
tmux_sessions = []
if shutil.which("tmux"):
    t_out = run([
        "tmux", "list-sessions", "-F",
        "#{session_name}\t#{session_windows}\t#{session_attached}\t#{session_created}"
    ])
    pane_cmds = {}
    p_out = run(["tmux", "list-panes", "-a", "-F", "#{session_name}\t#{pane_current_command}"])
    for pl in p_out.splitlines():
        pp = pl.split("\t")
        if len(pp) >= 2 and pp[0] not in pane_cmds:
            pane_cmds[pp[0]] = pp[1]
    for line in t_out.splitlines():
        parts = line.split("\t")
        if len(parts) >= 4:
            tmux_sessions.append({
                "name": parts[0],
                "windows": int(parts[1]) if parts[1].isdigit() else 1,
                "attached": parts[2] not in ("0", ""),
                "created_ts": int(parts[3]) if parts[3].isdigit() else None,
                "active_command": pane_cmds.get(parts[0], ""),
            })

# Top processes
top_procs = []
ps_out = run(["ps", "-eo", "pid,user,pcpu,pmem,etime,args", "--sort=-pcpu"])
for line in ps_out.splitlines()[1:9]:
    p = line.split(None, 5)
    if len(p) == 6:
        try:
            cpu_v = float(p[2])
            mem_v = float(p[3])
            if cpu_v < 1.0 and mem_v < 1.0:
                continue
            top_procs.append({
                "pid": int(p[0]),
                "user": p[1],
                "cpu_pct": cpu_v,
                "mem_pct": mem_v,
                "elapsed": p[4],
                "command": p[5][:140],
            })
        except Exception:
            pass

print(json.dumps({
    "uptime_sec": uptime_sec,
    "cpu_pct": cpu_pct,
    "cpu_cores": cores,
    "load_1m": round(la[0], 2),
    "load_5m": round(la[1], 2),
    "load_15m": round(la[2], 2),
    "mem_used_gb": mem_used_gb,
    "mem_total_gb": mem_total_gb,
    "swap_used_gb": swap_used_gb,
    "swap_total_gb": swap_total_gb,
    "gpus": gpus,
    "disks": disks,
    "tmux_sessions": tmux_sessions,
    "top_processes": top_procs,
}))
""".strip()

AUTH_ERROR_PATTERNS = (
    "permission denied",
    "authentication failed",
    "verification code",
    "sso",
    "ticket expired",
    "too many authentication failures",
    "host key verification failed",
    "password:",
)


def classify_ssh_error(stderr: str) -> HostStatus:
    low = stderr.lower()
    for pat in AUTH_ERROR_PATTERNS:
        if pat in low:
            return HostStatus.AUTH_ERROR
    return HostStatus.OFFLINE


class SSHProber:
    def __init__(self, timeout_sec: int = 10, control_dir: Optional[Path] = None) -> None:
        self.timeout_sec = timeout_sec
        self.control_dir = control_dir or (get_data_dir() / "ssh_mux")
        self.control_dir.mkdir(parents=True, exist_ok=True)
        self._encoded_collector = base64.b64encode(REMOTE_COLLECTOR_PY.encode("utf-8")).decode("ascii")

    def _base_ssh_cmd(self, host: str) -> list[str]:
        ctrl_path = str(self.control_dir / "cm-%C")
        return [
            "ssh",
            "-o", "BatchMode=yes",
            "-o", f"ConnectTimeout={self.timeout_sec}",
            "-o", "ServerAliveInterval=15",
            "-o", "ServerAliveCountMax=2",
            "-o", "ControlMaster=auto",
            "-o", "ControlPersist=300",
            "-o", f"ControlPath={ctrl_path}",
            host,
        ]

    async def _run_ssh(self, host: str, remote_cmd: str, timeout: Optional[int] = None) -> tuple[int, str, str, float]:
        cmd = self._base_ssh_cmd(host) + [remote_cmd]
        t0 = time.monotonic()
        proc = await asyncio.create_subprocess_exec(
            *cmd,
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.PIPE,
        )
        try:
            stdout_b, stderr_b = await asyncio.wait_for(
                proc.communicate(), timeout=timeout or (self.timeout_sec + 5)
            )
            rtt_ms = round((time.monotonic() - t0) * 1000.0, 1)
            return (
                proc.returncode or 0,
                stdout_b.decode("utf-8", errors="replace"),
                stderr_b.decode("utf-8", errors="replace"),
                rtt_ms,
            )
        except asyncio.TimeoutError:
            try:
                proc.kill()
                await proc.wait()
            except Exception:
                pass
            return 124, "", f"SSH command timed out after {timeout or self.timeout_sec}s", round((time.monotonic() - t0) * 1000.0, 1)

    async def probe_host(self, hc: HostConfig) -> HostSnapshot:
        remote_cmd = (
            f"python3 -c \"import base64; exec(base64.b64decode('{self._encoded_collector}').decode())\""
        )
        rc, stdout, stderr, rtt_ms = await self._run_ssh(hc.name, remote_cmd)
        if rc != 0:
            status = classify_ssh_error(stderr)
            err_msg = (stderr.strip() or f"SSH exited with code {rc}")[:240]
            return HostSnapshot(
                host=hc.name,
                ts=utc_now_iso(),
                probe_mode=ProbeMode.SSH,
                status=status,
                error=err_msg,
                rtt_ms=rtt_ms,
            )

        try:
            data = json.loads(stdout.strip().splitlines()[-1])
        except Exception as exc:
            return HostSnapshot(
                host=hc.name,
                ts=utc_now_iso(),
                probe_mode=ProbeMode.SSH,
                status=HostStatus.OFFLINE,
                error=f"Malformed collector JSON: {exc}",
                rtt_ms=rtt_ms,
            )

        return HostSnapshot(
            host=hc.name,
            ts=utc_now_iso(),
            probe_mode=ProbeMode.SSH,
            status=HostStatus.ONLINE,
            rtt_ms=rtt_ms,
            uptime_sec=data.get("uptime_sec"),
            cpu_pct=data.get("cpu_pct", 0.0),
            cpu_cores=data.get("cpu_cores", 0),
            load_1m=data.get("load_1m", 0.0),
            load_5m=data.get("load_5m", 0.0),
            load_15m=data.get("load_15m", 0.0),
            mem_used_gb=data.get("mem_used_gb", 0.0),
            mem_total_gb=data.get("mem_total_gb", 0.0),
            swap_used_gb=data.get("swap_used_gb", 0.0),
            swap_total_gb=data.get("swap_total_gb", 0.0),
            gpus=[
                GPUInfo(
                    index=g["index"],
                    name=g.get("name", "GPU"),
                    util_pct=g.get("util_pct", 0.0),
                    mem_used_mb=g.get("mem_used_mb", 0.0),
                    mem_total_mb=g.get("mem_total_mb", 0.0),
                    temp_c=g.get("temp_c"),
                    power_w=g.get("power_w"),
                    processes=[GPUProcess(**p) for p in g.get("processes", [])],
                )
                for g in data.get("gpus", [])
            ],
            disks=[DiskInfo(**d) for d in data.get("disks", [])],
            tmux_sessions=[TmuxSessionInfo(**t) for t in data.get("tmux_sessions", [])],
            top_processes=[TopProcessInfo(**p) for p in data.get("top_processes", [])],
        )

    async def probe_watcher(
        self,
        host: str,
        kind: WatcherKind,
        target: str,
        progress_regex: Optional[str] = None,
        error_regex: Optional[str] = None,
    ) -> tuple[WatcherState, Optional[str], Optional[float], str]:
        q_target = shlex.quote(target)
        if kind == WatcherKind.TMUX:
            cmd = f"tmux has-session -t {q_target} 2>/dev/null && tmux capture-pane -p -t {q_target} -S -35"
        elif kind == WatcherKind.LOGFILE:
            cmd = f"test -f {q_target} && tail -n 35 {q_target}"
        else:
            cmd = f"pgrep -af {q_target}"

        rc, stdout, stderr, _ = await self._run_ssh(host, cmd)
        if rc != 0:
            if kind == WatcherKind.TMUX:
                return WatcherState.MISSING, None, None, stderr.strip()[:300]
            if kind == WatcherKind.PROCESS:
                return WatcherState.MISSING, None, None, "Process not found"
            return WatcherState.MISSING, None, None, stderr.strip()[:300]

        tail = stdout.strip()[-1800:]
        return parse_watcher_output(tail, progress_regex, error_regex)

    async def scan_disk_top_entries(
        self, host: str, mount: str, limit: int = 15, timeout_sec: int = 45
    ) -> DiskScanResult:
        """Strictly read-only top-level directory size + owner + mtime breakdown for a mount."""
        if not mount.startswith("/") or any(c in mount for c in ("\n", "\r", "\x00")):
            return DiskScanResult(host=host, mount=mount, error="Invalid mount path")

        scan_py = (
            "import json, os, pwd, subprocess, time\n"
            f"mount = {json.dumps(mount)}\n"
            f"limit = {int(limit)}\n"
            "p = subprocess.run(['du', '-xB1', '--max-depth=1', mount], stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, text=True, timeout=40)\n"
            "rows = []\n"
            "total_b = 0\n"
            "for line in p.stdout.splitlines():\n"
            "    parts = line.split('\\t', 1)\n"
            "    if len(parts) != 2: continue\n"
            "    try: sz = int(parts[0])\n"
            "    except ValueError: continue\n"
            "    path = parts[1]\n"
            "    if path.rstrip('/') == mount.rstrip('/'):\n"
            "        total_b = sz\n"
            "        continue\n"
            "    owner, mtime, is_dir = '', '', True\n"
            "    try:\n"
            "        st = os.lstat(path)\n"
            "        is_dir = os.path.isdir(path)\n"
            "        try: owner = pwd.getpwuid(st.st_uid).pw_name\n"
            "        except Exception: owner = str(st.st_uid)\n"
            "        mtime = time.strftime('%Y-%m-%d', time.localtime(st.st_mtime))\n"
            "    except Exception:\n"
            "        pass\n"
            "    rows.append({'path': path, 'size_gb': round(sz / (1024**3), 2), 'owner': owner, 'mtime': mtime, 'is_dir': is_dir})\n"
            "rows.sort(key=lambda r: -r['size_gb'])\n"
            "print(json.dumps({'total_scanned_gb': round(total_b / (1024**3), 2), 'entries': rows[:limit]}))\n"
        )
        encoded = base64.b64encode(scan_py.encode("utf-8")).decode("ascii")
        remote_cmd = f"python3 -c \"import base64; exec(base64.b64decode('{encoded}').decode())\""
        rc, stdout, stderr, _ = await self._run_ssh(host, remote_cmd, timeout=timeout_sec)
        if rc != 0:
            return DiskScanResult(
                host=host,
                mount=mount,
                error=(stderr.strip() or f"SSH disk scan failed (exit {rc})")[:240],
            )
        try:
            data = json.loads(stdout.strip().splitlines()[-1])
            return DiskScanResult(
                host=host,
                mount=mount,
                total_scanned_gb=data.get("total_scanned_gb", 0.0),
                entries=[DiskEntry(**e) for e in data.get("entries", [])],
            )
        except Exception as exc:
            return DiskScanResult(host=host, mount=mount, error=f"Malformed scan JSON: {exc}")


def parse_watcher_output(
    tail: str,
    progress_regex: Optional[str] = None,
    error_regex: Optional[str] = None,
) -> tuple[WatcherState, Optional[str], Optional[float], str]:
    state = WatcherState.RUNNING
    if error_regex:
        try:
            if re.search(error_regex, tail, re.I):
                state = WatcherState.ERROR
        except re.error:
            pass

    progress_str: Optional[str] = None
    progress_pct: Optional[float] = None

    if progress_regex:
        try:
            matches = list(re.finditer(progress_regex, tail))
            if matches:
                m = matches[-1]
                progress_str = m.group(0)
                if m.lastindex and m.lastindex >= 2:
                    cur_v, tot_v = float(m.group(1)), float(m.group(2))
                    if tot_v > 0:
                        progress_pct = round(min(100.0, max(0.0, cur_v / tot_v * 100.0)), 1)
                elif m.lastindex == 1:
                    val = float(m.group(1))
                    if 0.0 <= val <= 100.0:
                        progress_pct = round(val, 1)
        except Exception:
            pass
    else:
        # Generic auto-detection for "34/64", "R7/12", or "65%"
        frac = list(re.finditer(r"\b(\d+)\s*/\s*(\d+)\b", tail))
        pct = list(re.finditer(r"\b(\d{1,3}(?:\.\d+)?)\s*%", tail))
        if pct:
            m = pct[-1]
            val = float(m.group(1))
            if 0.0 <= val <= 100.0:
                progress_str = m.group(0)
                progress_pct = round(val, 1)
        elif frac:
            m = frac[-1]
            cur_v, tot_v = float(m.group(1)), float(m.group(2))
            if 0 < cur_v <= tot_v <= 100000:
                progress_str = m.group(0)
                progress_pct = round(cur_v / tot_v * 100.0, 1)

    return state, progress_str, progress_pct, tail
