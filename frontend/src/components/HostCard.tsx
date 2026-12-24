import React from 'react';
import {
  Cpu,
  HardDrive,
  Lock,
  MessageSquare,
  ShieldAlert,
  Terminal,
  Unlock,
  WifiOff,
  KeyRound,
} from 'lucide-react';
import type { HostItem, Lease } from '../types';

interface HostCardProps {
  item: HostItem;
  onSelect: () => void;
  onClaim: (e: React.MouseEvent) => void;
}

function formatLeaseScope(l: Lease): string {
  if (!l.gpu_indices || l.gpu_indices.length === 0) return 'HOST';
  return `GPU ${l.gpu_indices.join(',')}`;
}

export const HostCard: React.FC<HostCardProps> = ({ item, onSelect, onClaim }) => {
  const { config, snapshot, leases, watchers } = item;
  const status = snapshot?.status ?? 'unknown';
  const hasQuiet = leases.some((l) => l.mode === 'nvme_quiet') || snapshot?.nvme_quiet_active;
  const hasExclusive = leases.some((l) => l.mode === 'exclusive');

  const topDisk =
    snapshot && snapshot.disks.length > 0
      ? [...snapshot.disks].sort((a, b) => b.used_pct - a.used_pct)[0]
      : null;
  const anyDiskIo = snapshot?.disks.some((d) => d.io_active) ?? false;
  const minEta = snapshot?.disks.reduce<number | null>((acc, d) => {
    if (d.fill_eta_hours == null) return acc;
    return acc == null ? d.fill_eta_hours : Math.min(acc, d.fill_eta_hours);
  }, null);

  const memPct =
    snapshot && snapshot.mem_total_gb > 0
      ? Math.min(100, (snapshot.mem_used_gb / snapshot.mem_total_gb) * 100)
      : 0;

  const borderTone = hasQuiet
    ? 'border-rose-500/45 hover:border-rose-400/70'
    : topDisk && topDisk.used_pct >= 90
    ? 'border-amber-500/45 hover:border-amber-400/70'
    : leases.length > 0
    ? 'border-slate-700/80 hover:border-cyan-500/50'
    : 'border-slate-800/80 hover:border-slate-600/80';

  const statusDot =
    status === 'online'
      ? 'bg-emerald-400 shadow-[0_0_8px_rgba(52,211,153,0.65)]'
      : status === 'quiet_paused'
      ? 'bg-rose-400 shadow-[0_0_8px_rgba(251,113,133,0.65)]'
      : status === 'auth_error'
      ? 'bg-amber-400'
      : status === 'offline'
      ? 'bg-red-500'
      : 'bg-slate-600';

  return (
    <div
      onClick={onSelect}
      className={`group relative flex cursor-pointer flex-col justify-between rounded-xl border bg-[#101520] p-4 transition-all duration-150 hover:bg-[#131a27] ${borderTone}`}
    >
      {/* Top row: hostname + badges */}
      <div>
        <div className="flex items-start justify-between gap-2">
          <div className="flex min-w-0 items-center gap-2">
            <span className={`h-2.5 w-2.5 shrink-0 rounded-full ${statusDot}`} />
            <h3 className="truncate font-mono text-sm font-semibold text-slate-100 group-hover:text-cyan-300">
              {config.name}
            </h3>
          </div>
          <div className="flex shrink-0 items-center gap-1.5">
            {config.probe_mode === 'ssh' ? (
              <span className="rounded bg-emerald-500/15 px-1.5 py-0.5 font-mono text-[10px] font-medium text-emerald-300 ring-1 ring-emerald-500/30">
                LIVE
              </span>
            ) : config.probe_mode === 'mock' ? (
              <span className="rounded bg-indigo-500/15 px-1.5 py-0.5 font-mono text-[10px] font-medium text-indigo-300 ring-1 ring-indigo-500/30">
                MOCK
              </span>
            ) : (
              <span className="rounded bg-slate-700/40 px-1.5 py-0.5 font-mono text-[10px] text-slate-400">
                OFF
              </span>
            )}
            {config.proxy_jump && (
              <span className="rounded bg-slate-800/90 px-1.5 py-0.5 font-mono text-[10px] text-slate-400">
                via {config.proxy_jump}
              </span>
            )}
          </div>
        </div>

        {/* Lease / Claim banner */}
        <div className="mt-2.5 space-y-1.5">
          {leases.length > 0 ? (
            leases.map((lease) => {
              const isQuiet = lease.mode === 'nvme_quiet';
              const isExcl = lease.mode === 'exclusive';
              const pillCls = isQuiet
                ? 'border-rose-500/35 bg-rose-500/10 text-rose-200'
                : isExcl
                ? 'border-amber-500/30 bg-amber-500/10 text-amber-200'
                : 'border-cyan-500/25 bg-cyan-500/10 text-cyan-200';
              return (
                <div key={lease.id} className={`rounded-lg border px-2.5 py-1.5 text-xs ${pillCls}`}>
                  <div className="flex items-center justify-between gap-1.5">
                    <span className="flex items-center gap-1 font-semibold">
                      {isQuiet ? (
                        <ShieldAlert className="h-3.5 w-3.5 shrink-0 text-rose-400" />
                      ) : (
                        <Lock className="h-3 w-3 shrink-0" />
                      )}
                      {lease.project}
                    </span>
                    <span className="font-mono text-[10px] opacity-85">
                      {formatLeaseScope(lease)} · {lease.mode === 'nvme_quiet' ? 'NVMe-QUIET' : lease.mode.toUpperCase()}
                    </span>
                  </div>
                  {lease.conversation_title && (
                    <div className="mt-1 flex items-center gap-1 truncate text-[11px] opacity-80">
                      <MessageSquare className="h-3 w-3 shrink-0" />
                      <span className="truncate">{lease.conversation_title}</span>
                    </div>
                  )}
                </div>
              );
            })
          ) : (
            <div className="flex items-center justify-between rounded-lg border border-dashed border-slate-800 bg-[#0b0f17] px-2.5 py-1.5 text-xs text-slate-400">
              <span className="flex items-center gap-1.5 text-emerald-400/90">
                <Unlock className="h-3 w-3" /> 空闲可占坑
              </span>
              <button
                type="button"
                onClick={onClaim}
                className="rounded bg-slate-800 px-2 py-0.5 text-[11px] font-medium text-slate-200 transition hover:bg-cyan-600 hover:text-white"
              >
                + 占坑
              </button>
            </div>
          )}
        </div>

        {/* Status error/paused notice */}
        {status === 'quiet_paused' && (
          <div className="mt-2.5 rounded-lg bg-rose-950/40 px-2.5 py-1.5 text-[11px] text-rose-300">
            NVMe-QUIET 保护生效：已暂停实时 SSH 探测
          </div>
        )}
        {status === 'auth_error' && (
          <div className="mt-2.5 flex items-center gap-1.5 rounded-lg bg-amber-950/40 px-2.5 py-1.5 text-[11px] text-amber-300">
            <KeyRound className="h-3.5 w-3.5 shrink-0" />
            <span className="truncate">SSH 认证/票据失效，需刷新</span>
          </div>
        )}
        {status === 'offline' && (
          <div className="mt-2.5 flex items-center gap-1.5 rounded-lg bg-red-950/40 px-2.5 py-1.5 text-[11px] text-red-300">
            <WifiOff className="h-3.5 w-3.5 shrink-0" />
            <span className="truncate">{snapshot?.error || '连接超时/不可达'}</span>
          </div>
        )}

        {/* GPU slots mini-visualizer */}
        {snapshot && snapshot.gpus.length > 0 && (
          <div className="mt-3">
            <div className="mb-1 flex items-center justify-between text-[11px] text-slate-400">
              <span>
                GPU ({snapshot.gpus.length}× {snapshot.gpus[0].name.replace('NVIDIA ', '')})
              </span>
              <span className="font-mono tabular-nums text-slate-300">
                {snapshot.gpus.filter((g) => g.util_pct >= 15 || g.mem_used_mb >= 2048).length}/{snapshot.gpus.length} 忙
              </span>
            </div>
            <div className="grid grid-cols-8 gap-1">
              {snapshot.gpus.map((g) => {
                const leasedGpu = leases.some(
                  (l) => l.gpu_indices.length === 0 || l.gpu_indices.includes(g.index)
                );
                const busy = g.util_pct >= 15 || g.mem_used_mb >= 2048;
                const slotCls = busy
                  ? 'bg-cyan-500/80 text-slate-950'
                  : leasedGpu
                  ? 'bg-amber-500/25 text-amber-200 ring-1 ring-amber-500/40'
                  : 'bg-slate-800/90 text-slate-400';
                return (
                  <div
                    key={g.index}
                    title={`GPU ${g.index}: ${g.util_pct}% util | ${(g.mem_used_mb / 1024).toFixed(1)}/${(g.mem_total_mb / 1024).toFixed(0)} GB`}
                    className={`flex h-5 items-center justify-center rounded font-mono text-[10px] font-semibold tabular-nums ${slotCls}`}
                  >
                    {g.index}
                  </div>
                );
              })}
            </div>
          </div>
        )}

        {/* CPU / RAM / Disk telemetry */}
        {snapshot && status === 'online' && (
          <div className="mt-3 space-y-2 text-xs">
            <div className="grid grid-cols-2 gap-2">
              <div className="rounded-lg bg-[#0b0f17] px-2.5 py-1.5">
                <div className="flex items-center justify-between text-[11px] text-slate-400">
                  <span className="flex items-center gap-1">
                    <Cpu className="h-3 w-3" /> CPU
                  </span>
                  <span className="font-mono tabular-nums text-slate-200">{snapshot.cpu_pct.toFixed(0)}%</span>
                </div>
                <div className="mt-1 h-1.5 overflow-hidden rounded-full bg-slate-800">
                  <div
                    className="h-full rounded-full bg-cyan-400 transition-all"
                    style={{ width: `${Math.min(100, snapshot.cpu_pct)}%` }}
                  />
                </div>
              </div>
              <div className="rounded-lg bg-[#0b0f17] px-2.5 py-1.5">
                <div className="flex items-center justify-between text-[11px] text-slate-400">
                  <span>RAM</span>
                  <span className="font-mono tabular-nums text-slate-200">
                    {snapshot.mem_used_gb.toFixed(0)}/{snapshot.mem_total_gb.toFixed(0)}G
                  </span>
                </div>
                <div className="mt-1 h-1.5 overflow-hidden rounded-full bg-slate-800">
                  <div
                    className="h-full rounded-full bg-violet-400 transition-all"
                    style={{ width: `${memPct}%` }}
                  />
                </div>
              </div>
            </div>

            {topDisk && (
              <div className="rounded-lg bg-[#0b0f17] px-2.5 py-1.5">
                <div className="flex items-center justify-between text-[11px]">
                  <span className="flex items-center gap-1 truncate text-slate-400">
                    <HardDrive className="h-3 w-3 shrink-0" />
                    <span className="truncate font-mono">{topDisk.mount}</span>
                    {anyDiskIo ? (
                      <span className="rounded bg-amber-500/15 px-1 text-[9px] font-medium text-amber-300">
                        IO 忙
                      </span>
                    ) : (
                      <span className="rounded bg-emerald-500/15 px-1 text-[9px] font-medium text-emerald-300">
                        静默
                      </span>
                    )}
                  </span>
                  <span
                    className={`shrink-0 font-mono tabular-nums font-medium ${
                      topDisk.used_pct >= 92
                        ? 'text-rose-400'
                        : topDisk.used_pct >= 85
                        ? 'text-amber-300'
                        : 'text-slate-200'
                    }`}
                  >
                    {topDisk.used_pct.toFixed(1)}% · 剩 {topDisk.avail_gb.toFixed(0)}G
                  </span>
                </div>
                <div className="mt-1 h-1.5 overflow-hidden rounded-full bg-slate-800">
                  <div
                    className={`h-full rounded-full transition-all ${
                      topDisk.used_pct >= 92
                        ? 'bg-rose-500'
                        : topDisk.used_pct >= 85
                        ? 'bg-amber-400'
                        : 'bg-emerald-400'
                    }`}
                    style={{ width: `${Math.min(100, topDisk.used_pct)}%` }}
                  />
                </div>
                {minEta != null && minEta <= 12 && (
                  <div className="mt-1 font-mono text-[10px] text-rose-300">
                    ⚠ 预计约 {minEta.toFixed(1)}h 写满
                  </div>
                )}
              </div>
            )}
          </div>
        )}
      </div>

      {/* Footer: tmux & watcher badges */}
      <div className="mt-3 flex items-center justify-between border-t border-slate-800/70 pt-2 text-[11px] text-slate-400">
        <div className="flex items-center gap-2">
          <span className="flex items-center gap-1 font-mono">
            <Terminal className="h-3 w-3 text-slate-500" />
            {snapshot?.tmux_sessions.length ?? 0} tmux
          </span>
          {watchers.length > 0 && (
            <span className="rounded bg-cyan-500/15 px-1.5 py-0.5 font-mono text-[10px] text-cyan-300">
              {watchers.length} 监控中
            </span>
          )}
        </div>
        <span className="font-mono text-[10px] text-slate-500">
          {hasExclusive && !hasQuiet ? 'LOCKED' : snapshot?.rtt_ms ? `${snapshot.rtt_ms}ms` : ''}
        </span>
      </div>
    </div>
  );
};
