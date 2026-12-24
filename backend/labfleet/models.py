from __future__ import annotations

from datetime import datetime, timezone
from enum import Enum
from typing import Literal, Optional

from pydantic import BaseModel, Field


def utc_now_iso() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


class ProbeMode(str, Enum):
    MOCK = "mock"
    SSH = "ssh"
    DISABLED = "disabled"


class LeaseMode(str, Enum):
    SHARED = "shared"
    EXCLUSIVE = "exclusive"
    NVME_QUIET = "nvme_quiet"


class HostStatus(str, Enum):
    ONLINE = "online"
    OFFLINE = "offline"
    AUTH_ERROR = "auth_error"
    QUIET_PAUSED = "quiet_paused"
    DISABLED = "disabled"
    UNKNOWN = "unknown"


class DiskEntry(BaseModel):
    path: str
    size_gb: float
    owner: str = ""
    mtime: str = ""
    is_dir: bool = True


class DiskScanResult(BaseModel):
    host: str
    mount: str
    total_scanned_gb: float = 0.0
    entries: list[DiskEntry] = Field(default_factory=list)
    ts: str = Field(default_factory=utc_now_iso)
    error: Optional[str] = None


class HostConfig(BaseModel):
    name: str
    group: str = "Other"
    proxy_jump: Optional[str] = None
    port: Optional[int] = None
    probe_mode: ProbeMode = ProbeMode.MOCK
    notes: str = ""
    tags: list[str] = Field(default_factory=list)
    expected_gpus: int = 0
    important_mounts: list[str] = Field(default_factory=lambda: ["/", "/mnt", "/data", "/home"])
    poll_interval_sec: Optional[int] = None


class GPUProcess(BaseModel):
    pid: int
    name: str
    used_mb: float = 0.0


class GPUInfo(BaseModel):
    index: int
    name: str = "Unknown GPU"
    util_pct: float = 0.0
    mem_used_mb: float = 0.0
    mem_total_mb: float = 0.0
    temp_c: Optional[float] = None
    power_w: Optional[float] = None
    processes: list[GPUProcess] = Field(default_factory=list)


class DiskInfo(BaseModel):
    mount: str
    device: str = ""
    total_gb: float = 0.0
    used_gb: float = 0.0
    avail_gb: float = 0.0
    used_pct: float = 0.0
    read_mb_s: float = 0.0
    write_mb_s: float = 0.0
    io_active: bool = False
    fill_eta_hours: Optional[float] = None


class TmuxSessionInfo(BaseModel):
    name: str
    windows: int = 1
    attached: bool = False
    created_ts: Optional[int] = None
    active_command: str = ""


class TopProcessInfo(BaseModel):
    pid: int
    user: str = ""
    cpu_pct: float = 0.0
    mem_pct: float = 0.0
    elapsed: str = ""
    command: str = ""


class HostSnapshot(BaseModel):
    host: str
    ts: str = Field(default_factory=utc_now_iso)
    probe_mode: ProbeMode = ProbeMode.MOCK
    status: HostStatus = HostStatus.ONLINE
    error: Optional[str] = None
    rtt_ms: Optional[float] = None
    uptime_sec: Optional[int] = None
    cpu_pct: float = 0.0
    cpu_cores: int = 0
    load_1m: float = 0.0
    load_5m: float = 0.0
    load_15m: float = 0.0
    mem_used_gb: float = 0.0
    mem_total_gb: float = 0.0
    swap_used_gb: float = 0.0
    swap_total_gb: float = 0.0
    gpus: list[GPUInfo] = Field(default_factory=list)
    disks: list[DiskInfo] = Field(default_factory=list)
    tmux_sessions: list[TmuxSessionInfo] = Field(default_factory=list)
    top_processes: list[TopProcessInfo] = Field(default_factory=list)
    nvme_quiet_active: bool = False


class Lease(BaseModel):
    id: str
    host: str
    gpu_indices: list[int] = Field(default_factory=list)  # empty = whole host
    project: str
    mode: LeaseMode = LeaseMode.EXCLUSIVE
    conversation_id: Optional[str] = None
    conversation_title: Optional[str] = None
    owner: str = "default"
    note: str = ""
    created_at: str = Field(default_factory=utc_now_iso)
    expires_at: Optional[str] = None
    active: bool = True

    @property
    def scope_label(self) -> str:
        if not self.gpu_indices:
            return "HOST"
        return "GPU " + ",".join(str(i) for i in sorted(self.gpu_indices))


class LeaseCreateRequest(BaseModel):
    host: str
    gpu_indices: list[int] = Field(default_factory=list)
    project: str
    mode: LeaseMode = LeaseMode.EXCLUSIVE
    conversation_id: Optional[str] = None
    conversation_title: Optional[str] = None
    owner: str = "default"
    note: str = ""
    expires_at: Optional[str] = None
    force: bool = False


class LeaseCheckResult(BaseModel):
    host: str
    gpu_indices: list[int] = Field(default_factory=list)
    allowed: bool
    severity: Literal["clear", "warning", "blocked"]
    reason: str
    active_leases: list[Lease] = Field(default_factory=list)
    nvme_quiet: bool = False


class WatcherKind(str, Enum):
    TMUX = "tmux"
    LOGFILE = "logfile"
    PROCESS = "process"


class WatcherState(str, Enum):
    RUNNING = "running"
    COMPLETED = "completed"
    MISSING = "missing"
    ERROR = "error"
    UNKNOWN = "unknown"


class ExperimentWatcher(BaseModel):
    id: str
    host: str
    name: str
    project: str = ""
    kind: WatcherKind = WatcherKind.TMUX
    target: str  # tmux session name, logfile path, or process substring
    progress_regex: Optional[str] = None
    error_regex: str = r"(Traceback|CUDA out of memory|OOM|Segmentation fault|FATAL|Exception)"
    conversation_id: Optional[str] = None
    notify_on_exit: bool = True
    notify_on_error: bool = True
    last_state: WatcherState = WatcherState.UNKNOWN
    last_progress: Optional[str] = None
    last_progress_pct: Optional[float] = None
    last_output_tail: str = ""
    last_checked_at: Optional[str] = None
    created_at: str = Field(default_factory=utc_now_iso)
    active: bool = True


class WatcherCreateRequest(BaseModel):
    host: str
    name: str
    project: str = ""
    kind: WatcherKind = WatcherKind.TMUX
    target: str
    progress_regex: Optional[str] = None
    error_regex: str = r"(Traceback|CUDA out of memory|OOM|Segmentation fault|FATAL|Exception)"
    conversation_id: Optional[str] = None
    notify_on_exit: bool = True
    notify_on_error: bool = True


class AlertSeverity(str, Enum):
    INFO = "info"
    WARNING = "warning"
    CRITICAL = "critical"


class AlertEvent(BaseModel):
    id: str
    host: str
    rule: str
    severity: AlertSeverity = AlertSeverity.WARNING
    title: str
    message: str
    created_at: str = Field(default_factory=utc_now_iso)
    acknowledged: bool = False
    delivered_channels: list[str] = Field(default_factory=list)


class AlertConfig(BaseModel):
    enabled: bool = True
    macos_enabled: bool = True
    # Feishu / Lark (supports either local lark-cli or standard Custom Bot Webhook)
    lark_enabled: bool = False
    lark_user_open_id: Optional[str] = None
    lark_chat_id: Optional[str] = None
    lark_as: Literal["bot", "user"] = "bot"
    lark_webhook_url: Optional[str] = None
    # Universal chat & webhook channels
    slack_enabled: bool = False
    slack_webhook_url: Optional[str] = None
    discord_enabled: bool = False
    discord_webhook_url: Optional[str] = None
    telegram_enabled: bool = False
    telegram_bot_token: Optional[str] = None
    telegram_chat_id: Optional[str] = None
    webhook_enabled: bool = False
    webhook_url: Optional[str] = None
    webhook_headers: dict[str, str] = Field(default_factory=dict)
    # Thresholds & debounce
    disk_warn_pct: float = 85.0
    disk_crit_pct: float = 92.0
    disk_eta_warn_hours: float = 2.0
    gpu_idle_drop_minutes: int = 10
    cooldown_minutes: int = 30
    quiet_hours_start: Optional[str] = "01:00"  # HH:MM local time
    quiet_hours_end: Optional[str] = "08:30"


class AppConfig(BaseModel):
    hosts: list[HostConfig] = Field(default_factory=list)
    ignored_hosts: list[str] = Field(default_factory=list)
    alerts: AlertConfig = Field(default_factory=AlertConfig)
    poll_active_sec: int = 15
    poll_idle_sec: int = 60
    max_concurrent_per_jump: int = 3
    ssh_timeout_sec: int = 10
    snapshot_retention_hours: int = 48
    server_host: str = "127.0.0.1"
    server_port: int = 8787


class ConversationRef(BaseModel):
    id: str
    title: str
    summary: str = ""
    run_state: str = "RUN_STATE_IDLE"
    update_time: str = ""
    archived: bool = False
