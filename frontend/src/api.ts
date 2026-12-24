import type {
  AlertEvent,
  ConversationRef,
  DiskScanResult,
  ExperimentWatcher,
  HistoryPoint,
  HostConfig,
  HostSnapshot,
  Lease,
  LeaseMode,
  OverviewResponse,
  ProbeMode,
  SettingsData,
  WatcherKind,
} from './types';

async function req<T>(url: string, init?: RequestInit): Promise<T> {
  const res = await fetch(url, {
    headers: { 'Content-Type': 'application/json', ...(init?.headers || {}) },
    ...init,
  });
  if (!res.ok) {
    let detail = `HTTP ${res.status}`;
    try {
      const data = await res.json();
      if (data?.detail) detail = String(data.detail);
    } catch {
      // ignore
    }
    throw new Error(detail);
  }
  return res.json() as Promise<T>;
}

export const api = {
  getOverview: () => req<OverviewResponse>('/api/overview'),
  refreshAll: () => req<{ polled: number; last_poll_ts: string | null }>('/api/refresh', { method: 'POST' }),
  probeHost: (host: string, ignoreQuiet = false) =>
    req<HostSnapshot>(`/api/hosts/${encodeURIComponent(host)}/probe?ignore_quiet=${ignoreQuiet}`, {
      method: 'POST',
    }),
  patchHost: (host: string, body: Partial<{ probe_mode: ProbeMode; group: string; notes: string; tags: string[] }>) =>
    req<HostConfig>(`/api/hosts/${encodeURIComponent(host)}`, {
      method: 'PATCH',
      body: JSON.stringify(body),
    }),
  removeHost: (host: string) =>
    req<{ removed: string; ignored: boolean }>(`/api/hosts/${encodeURIComponent(host)}?ignore=true`, {
      method: 'DELETE',
    }),
  syncSsh: () => req<{ added: string[]; total_hosts: number }>('/api/hosts/sync-ssh', { method: 'POST' }),
  getHostHistory: (host: string, limit = 80) =>
    req<{ host: string; points: HistoryPoint[] }>(`/api/hosts/${encodeURIComponent(host)}/history?limit=${limit}`),
  scanDisk: (host: string, mount: string, limit = 15) =>
    req<DiskScanResult>(
      `/api/hosts/${encodeURIComponent(host)}/disk-scan?mount=${encodeURIComponent(mount)}&limit=${limit}`,
      { method: 'POST' }
    ),

  getLeases: () => req<Lease[]>('/api/leases'),
  createLease: (body: {
    host: string;
    gpu_indices: number[];
    project: string;
    mode: LeaseMode;
    conversation_id?: string | null;
    conversation_title?: string | null;
    note?: string;
    expires_at?: string | null;
    force?: boolean;
  }) => req<Lease>('/api/leases', { method: 'POST', body: JSON.stringify(body) }),
  releaseLease: (leaseId: string) =>
    req<{ released: number }>(`/api/leases/${encodeURIComponent(leaseId)}`, { method: 'DELETE' }),

  getWatchers: () => req<ExperimentWatcher[]>('/api/watchers'),
  createWatcher: (body: {
    host: string;
    name: string;
    project: string;
    kind: WatcherKind;
    target: string;
    progress_regex?: string | null;
    conversation_id?: string | null;
  }) => req<ExperimentWatcher>('/api/watchers', { method: 'POST', body: JSON.stringify(body) }),
  deleteWatcher: (id: string) =>
    req<{ deleted: number }>(`/api/watchers/${encodeURIComponent(id)}`, { method: 'DELETE' }),
  pollWatchers: () => req<{ watchers: ExperimentWatcher[] }>('/api/watchers/poll', { method: 'POST' }),

  getAlerts: () => req<AlertEvent[]>('/api/alerts?limit=100'),
  ackAlerts: (alertId?: string) =>
    req<{ acknowledged: number }>(
      alertId ? `/api/alerts/ack?alert_id=${encodeURIComponent(alertId)}` : '/api/alerts/ack',
      { method: 'POST' }
    ),
  testAlert: (host: string, dryRun: boolean) =>
    req<AlertEvent>('/api/alerts/test', {
      method: 'POST',
      body: JSON.stringify({ host, dry_run: dryRun, severity: 'warning' }),
    }),

  getSettings: () => req<SettingsData>('/api/settings'),
  updateSettings: (body: Partial<SettingsData>) =>
    req<SettingsData>('/api/settings', { method: 'PUT', body: JSON.stringify(body) }),

  getConversations: () => req<ConversationRef[]>('/api/conversations'),
};
