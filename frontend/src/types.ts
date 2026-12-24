export type ProbeMode = 'mock' | 'ssh' | 'disabled';
export type LeaseMode = 'shared' | 'exclusive' | 'nvme_quiet';
export type HostStatus = 'online' | 'offline' | 'auth_error' | 'quiet_paused' | 'disabled' | 'unknown';
export type WatcherKind = 'tmux' | 'logfile' | 'process';
export type WatcherState = 'running' | 'completed' | 'missing' | 'error' | 'unknown';
export type AlertSeverity = 'info' | 'warning' | 'critical';

export interface HostConfig {
  name: string;
  group: string;
  proxy_jump: string | null;
  port: number | null;
  probe_mode: ProbeMode;
  notes: string;
  tags: string[];
  expected_gpus: number;
  important_mounts: string[];
  poll_interval_sec: number | null;
}

export interface GPUProcess {
  pid: number;
  name: string;
  used_mb: number;
}

export interface GPUInfo {
  index: number;
  name: string;
  util_pct: number;
  mem_used_mb: number;
  mem_total_mb: number;
  temp_c: number | null;
  power_w: number | null;
  processes: GPUProcess[];
}

export interface DiskEntry {
  path: string;
  size_gb: number;
  owner: string;
  mtime: string;
  is_dir: boolean;
}

export interface DiskScanResult {
  host: string;
  mount: string;
  total_scanned_gb: number;
  entries: DiskEntry[];
  ts: string;
  error: string | null;
}

export interface DiskInfo {
  mount: string;
  device: string;
  total_gb: number;
  used_gb: number;
  avail_gb: number;
  used_pct: number;
  read_mb_s: number;
  write_mb_s: number;
  io_active: boolean;
  fill_eta_hours: number | null;
}

export interface TmuxSessionInfo {
  name: string;
  windows: number;
  attached: boolean;
  created_ts: number | null;
  active_command: string;
}

export interface TopProcessInfo {
  pid: number;
  user: string;
  cpu_pct: number;
  mem_pct: number;
  elapsed: string;
  command: string;
}

export interface HostSnapshot {
  host: string;
  ts: string;
  probe_mode: ProbeMode;
  status: HostStatus;
  error: string | null;
  rtt_ms: number | null;
  uptime_sec: number | null;
  cpu_pct: number;
  cpu_cores: number;
  load_1m: number;
  load_5m: number;
  load_15m: number;
  mem_used_gb: number;
  mem_total_gb: number;
  swap_used_gb: number;
  swap_total_gb: number;
  gpus: GPUInfo[];
  disks: DiskInfo[];
  tmux_sessions: TmuxSessionInfo[];
  top_processes: TopProcessInfo[];
  nvme_quiet_active: boolean;
}

export interface Lease {
  id: string;
  host: string;
  gpu_indices: number[];
  project: string;
  mode: LeaseMode;
  conversation_id: string | null;
  conversation_title: string | null;
  owner: string;
  note: string;
  created_at: string;
  expires_at: string | null;
  active: boolean;
}

export interface ExperimentWatcher {
  id: string;
  host: string;
  name: string;
  project: string;
  kind: WatcherKind;
  target: string;
  progress_regex: string | null;
  error_regex: string;
  conversation_id: string | null;
  notify_on_exit: boolean;
  notify_on_error: boolean;
  last_state: WatcherState;
  last_progress: string | null;
  last_progress_pct: number | null;
  last_output_tail: string;
  last_checked_at: string | null;
  created_at: string;
  active: boolean;
}

export interface AlertEvent {
  id: string;
  host: string;
  rule: string;
  severity: AlertSeverity;
  title: string;
  message: string;
  created_at: string;
  acknowledged: boolean;
  delivered_channels: string[];
}

export interface AlertConfig {
  enabled: boolean;
  macos_enabled: boolean;
  lark_enabled: boolean;
  lark_user_open_id: string | null;
  lark_chat_id: string | null;
  lark_as: 'bot' | 'user';
  lark_webhook_url: string | null;
  slack_enabled: boolean;
  slack_webhook_url: string | null;
  discord_enabled: boolean;
  discord_webhook_url: string | null;
  telegram_enabled: boolean;
  telegram_bot_token: string | null;
  telegram_chat_id: string | null;
  webhook_enabled: boolean;
  webhook_url: string | null;
  webhook_headers: Record<string, string>;
  disk_warn_pct: number;
  disk_crit_pct: number;
  disk_eta_warn_hours: number;
  gpu_idle_drop_minutes: number;
  cooldown_minutes: number;
  quiet_hours_start: string | null;
  quiet_hours_end: string | null;
}

export interface SettingsData {
  alerts: AlertConfig;
  poll_active_sec: number;
  poll_idle_sec: number;
  max_concurrent_per_jump: number;
  ssh_timeout_sec: number;
  snapshot_retention_hours: number;
}

export interface ConversationRef {
  id: string;
  title: string;
  summary: string;
  run_state: string;
  update_time: string;
  archived: boolean;
}

export interface HostItem {
  config: HostConfig;
  snapshot: HostSnapshot | null;
  leases: Lease[];
  watchers: ExperimentWatcher[];
}

export interface OverviewSummary {
  total_hosts: number;
  online_hosts: number;
  leased_hosts: number;
  quiet_hosts: number;
  total_gpus: number;
  busy_gpus: number;
  active_watchers: number;
  unacked_alerts: number;
  disk_warning_hosts: number;
  live_ssh_hosts: number;
  mock_hosts: number;
  last_poll_ts: string | null;
  polling_now: boolean;
}

export interface OverviewResponse {
  summary: OverviewSummary;
  hosts: HostItem[];
  watchers: ExperimentWatcher[];
  unacked_alerts: AlertEvent[];
}

export interface HistoryPoint {
  ts: string;
  status: string;
  cpu_pct: number;
  mem_used_gb: number;
  mem_total_gb: number;
  max_disk_pct: number;
  min_disk_avail_gb: number;
  avg_gpu_util: number;
}
