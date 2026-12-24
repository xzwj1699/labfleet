import React, { useEffect, useState } from 'react';
import {
  Check,
  Copy,
  Eye,
  FolderSearch,
  HardDrive,
  Lock,
  MessageSquare,
  RefreshCw,
  ShieldAlert,
  Terminal,
  Trash2,
  X,
} from 'lucide-react';
import { api } from '../api';
import type { DiskScanResult, HistoryPoint, HostItem, ProbeMode } from '../types';
import { Sparkline } from './Sparkline';

interface HostDetailDrawerProps {
  item: HostItem;
  onClose: () => void;
  onOpenClaim: () => void;
  onMutated: () => void;
  onQuickWatchTmux: (host: string, tmuxName: string) => void;
}

export const HostDetailDrawer: React.FC<HostDetailDrawerProps> = ({
  item,
  onClose,
  onOpenClaim,
  onMutated,
  onQuickWatchTmux,
}) => {
  const { config, snapshot, leases } = item;
  const [history, setHistory] = useState<HistoryPoint[]>([]);
  const [busyMode, setBusyMode] = useState(false);
  const [probing, setProbing] = useState(false);
  const [confirmRemove, setConfirmRemove] = useState(false);
  const [scanningMount, setScanningMount] = useState<string | null>(null);
  const [scanResult, setScanResult] = useState<DiskScanResult | null>(null);
  const [copiedCmd, setCopiedCmd] = useState<string | null>(null);
  const [err, setErr] = useState<string | null>(null);

  useEffect(() => {
    let alive = true;
    api
      .getHostHistory(config.name, 80)
      .then((res) => {
        if (alive) setHistory(res.points);
      })
      .catch(() => {});
    return () => {
      alive = false;
    };
  }, [config.name, snapshot?.ts]);

  const handleModeChange = async (mode: ProbeMode) => {
    setBusyMode(true);
    setErr(null);
    try {
      await api.patchHost(config.name, { probe_mode: mode });
      if (mode !== 'disabled') {
        await api.probeHost(config.name, false);
      }
      onMutated();
    } catch (e) {
      setErr(e instanceof Error ? e.message : String(e));
    } finally {
      setBusyMode(false);
    }
  };

  const handleProbeNow = async () => {
    setProbing(true);
    setErr(null);
    try {
      await api.probeHost(config.name, false);
      onMutated();
    } catch (e) {
      setErr(e instanceof Error ? e.message : String(e));
    } finally {
      setProbing(false);
    }
  };

  const handleRelease = async (leaseId: string) => {
    try {
      await api.releaseLease(leaseId);
      onMutated();
    } catch (e) {
      setErr(e instanceof Error ? e.message : String(e));
    }
  };

  const handleScanDisk = async (mount: string) => {
    setScanningMount(mount);
    setErr(null);
    try {
      const res = await api.scanDisk(config.name, mount, 15);
      setScanResult(res);
      if (res.error) setErr(res.error);
    } catch (e) {
      setErr(e instanceof Error ? e.message : String(e));
    } finally {
      setScanningMount(null);
    }
  };

  const copyText = (text: string) => {
    navigator.clipboard.writeText(text).catch(() => {});
    setCopiedCmd(text);
    setTimeout(() => setCopiedCmd(null), 1800);
  };

  return (
    <div className="fixed inset-0 z-40 flex justify-end bg-black/60 backdrop-blur-[2px]" onClick={onClose}>
      <div
        className="flex h-full w-full max-w-2xl flex-col border-l border-slate-800 bg-[#0c1018] shadow-2xl"
        onClick={(e) => e.stopPropagation()}
      >
        {/* Header */}
        <div className="flex items-center justify-between border-b border-slate-800 px-6 py-4">
          <div>
            <div className="flex items-center gap-2.5">
              <h2 className="font-mono text-lg font-bold text-white">{config.name}</h2>
              <span className="rounded bg-slate-800 px-2 py-0.5 text-xs text-slate-300">{config.group}</span>
              {config.proxy_jump && (
                <span className="rounded bg-slate-800/70 px-2 py-0.5 font-mono text-xs text-slate-400">
                  ProxyJump: {config.proxy_jump}
                </span>
              )}
            </div>
            <p className="mt-0.5 font-mono text-xs text-slate-400">
              {snapshot?.ts ? `最近采样: ${new Date(snapshot.ts).toLocaleTimeString('zh-CN')}` : '尚未采样'}
              {snapshot?.rtt_ms ? ` · RTT ${snapshot.rtt_ms}ms` : ''}
            </p>
          </div>
          <div className="flex items-center gap-2">
            <button
              type="button"
              onClick={handleProbeNow}
              disabled={probing}
              className="flex items-center gap-1.5 rounded-lg border border-slate-700 bg-slate-800/80 px-3 py-1.5 text-xs font-medium text-slate-200 hover:bg-slate-700 disabled:opacity-50"
            >
              <RefreshCw className={`h-3.5 w-3.5 ${probing ? 'animate-spin' : ''}`} />
              立即探测
            </button>
            <button
              type="button"
              onClick={onClose}
              className="rounded-lg p-1.5 text-slate-400 hover:bg-slate-800 hover:text-white"
            >
              <X className="h-5 w-5" />
            </button>
          </div>
        </div>

        {/* Scrollable Body */}
        <div className="flex-1 space-y-6 overflow-y-auto px-6 py-5">
          {err && (
            <div className="rounded-lg border border-rose-500/40 bg-rose-500/10 px-3 py-2 text-xs text-rose-200">
              {err}
            </div>
          )}

          {/* Probe Mode Control */}
          <div className="rounded-xl border border-slate-800 bg-[#111622] p-4">
            <div className="flex flex-wrap items-center justify-between gap-3">
              <div>
                <div className="text-xs font-semibold text-slate-200">探测模式（单机独立切换）</div>
                <div className="mt-0.5 text-[11px] text-slate-400">
                  支持单机切 Live SSH 只读探测（NVMe-QUIET 锁定期间会自动暂停）；过时/退租机器可直接移除。
                </div>
              </div>
              <div className="flex items-center gap-2">
                <div className="flex rounded-lg border border-slate-700/80 bg-[#090c12] p-0.5 text-xs">
                  {(['mock', 'ssh', 'disabled'] as ProbeMode[]).map((m) => (
                    <button
                      key={m}
                      type="button"
                      disabled={busyMode}
                      onClick={() => handleModeChange(m)}
                      className={`rounded-md px-3 py-1 font-mono font-medium transition ${
                        config.probe_mode === m
                          ? m === 'ssh'
                            ? 'bg-emerald-600 text-white'
                            : m === 'mock'
                            ? 'bg-indigo-600 text-white'
                            : 'bg-slate-700 text-white'
                          : 'text-slate-400 hover:text-slate-200'
                      }`}
                    >
                      {m === 'ssh' ? 'LIVE SSH' : m.toUpperCase()}
                    </button>
                  ))}
                </div>
                {!confirmRemove ? (
                  <button
                    type="button"
                    onClick={() => setConfirmRemove(true)}
                    className="rounded-lg border border-slate-700 bg-slate-900 px-2.5 py-1.5 text-[11px] text-slate-400 hover:border-rose-500/50 hover:text-rose-300"
                    title="从看板移除并加入忽略列表（sync-ssh 不会再加回）"
                  >
                    移除过时机
                  </button>
                ) : (
                  <button
                    type="button"
                    onClick={async () => {
                      await api.removeHost(config.name);
                      onMutated();
                      onClose();
                    }}
                    className="rounded-lg bg-rose-600 px-2.5 py-1.5 text-[11px] font-semibold text-white hover:bg-rose-500"
                  >
                    确认移除
                  </button>
                )}
              </div>
            </div>
          </div>

          {/* Active Leases */}
          <div>
            <div className="mb-2.5 flex items-center justify-between">
              <h3 className="flex items-center gap-1.5 text-xs font-semibold uppercase tracking-wider text-slate-400">
                <Lock className="h-3.5 w-3.5" /> 当前占坑记录 ({leases.length})
              </h3>
              <button
                type="button"
                onClick={onOpenClaim}
                className="rounded-lg bg-cyan-600 px-3 py-1 text-xs font-medium text-white hover:bg-cyan-500"
              >
                + 新建占坑 / 加锁
              </button>
            </div>
            {leases.length === 0 ? (
              <div className="rounded-lg border border-dashed border-slate-800 px-4 py-3 text-xs text-slate-400">
                当前无占坑记录，可供任意实验/会话使用。
              </div>
            ) : (
              <div className="space-y-2">
                {leases.map((l) => (
                  <div
                    key={l.id}
                    className={`flex items-start justify-between gap-3 rounded-lg border p-3 text-xs ${
                      l.mode === 'nvme_quiet'
                        ? 'border-rose-500/40 bg-rose-500/10'
                        : l.mode === 'exclusive'
                        ? 'border-amber-500/35 bg-amber-500/10'
                        : 'border-cyan-500/30 bg-cyan-500/10'
                    }`}
                  >
                    <div className="min-w-0 space-y-1">
                      <div className="flex flex-wrap items-center gap-2">
                        {l.mode === 'nvme_quiet' && <ShieldAlert className="h-3.5 w-3.5 text-rose-400" />}
                        <span className="font-semibold text-white">{l.project}</span>
                        <span className="rounded bg-black/30 px-1.5 py-0.5 font-mono text-[10px] text-slate-200">
                          {l.gpu_indices.length === 0 ? 'HOST' : `GPU ${l.gpu_indices.join(',')}`}
                        </span>
                        <span className="rounded bg-black/30 px-1.5 py-0.5 font-mono text-[10px] uppercase">
                          {l.mode}
                        </span>
                      </div>
                      {l.note && <p className="text-slate-300">{l.note}</p>}
                      {l.conversation_id && (
                        <div className="flex items-center gap-1.5 text-[11px] text-slate-300">
                          <MessageSquare className="h-3 w-3 text-cyan-300" />
                          <span className="truncate">{l.conversation_title || l.conversation_id}</span>
                          <button
                            type="button"
                            onClick={() => copyText(`conversation://${l.conversation_id}`)}
                            className="ml-1 rounded bg-black/30 px-1.5 py-0.5 font-mono text-[10px] text-cyan-300 hover:bg-black/50"
                          >
                            {copiedCmd === `conversation://${l.conversation_id}` ? '已复制' : '复制会话链接'}
                          </button>
                        </div>
                      )}
                    </div>
                    <button
                      type="button"
                      onClick={() => handleRelease(l.id)}
                      className="flex shrink-0 items-center gap-1 rounded-md border border-slate-700 bg-slate-900/70 px-2.5 py-1 text-[11px] text-slate-300 hover:border-rose-500/50 hover:text-rose-300"
                    >
                      <Trash2 className="h-3 w-3" /> 释放
                    </button>
                  </div>
                ))}
              </div>
            )}
          </div>

          {/* Sparklines */}
          {history.length > 0 && (
            <div className="grid grid-cols-1 gap-3 sm:grid-cols-3">
              <Sparkline
                label="CPU 趋势"
                values={history.map((p) => p.cpu_pct)}
                color="#22d3ee"
                max={100}
              />
              <Sparkline
                label="最高磁盘水位"
                values={history.map((p) => p.max_disk_pct)}
                color="#f59e0b"
                max={100}
              />
              <Sparkline
                label="GPU 平均利用"
                values={history.map((p) => p.avg_gpu_util)}
                color="#a78bfa"
                max={100}
              />
            </div>
          )}

          {/* GPUs Table */}
          {snapshot && snapshot.gpus.length > 0 && (
            <div>
              <h3 className="mb-2 text-xs font-semibold uppercase tracking-wider text-slate-400">
                GPU 卡槽明细 ({snapshot.gpus.length})
              </h3>
              <div className="overflow-hidden rounded-xl border border-slate-800">
                <table className="w-full text-left text-xs">
                  <thead className="bg-[#111622] text-[11px] text-slate-400">
                    <tr>
                      <th className="px-3 py-2">#</th>
                      <th className="px-3 py-2">型号</th>
                      <th className="px-3 py-2">算力</th>
                      <th className="px-3 py-2">显存</th>
                      <th className="px-3 py-2">温度/功耗</th>
                      <th className="px-3 py-2">进程</th>
                    </tr>
                  </thead>
                  <tbody className="divide-y divide-slate-800/70 bg-[#0d121b] font-mono tabular-nums">
                    {snapshot.gpus.map((g) => (
                      <tr key={g.index} className="hover:bg-slate-800/30">
                        <td className="px-3 py-2 font-semibold text-cyan-300">{g.index}</td>
                        <td className="px-3 py-2 text-slate-300">{g.name.replace('NVIDIA ', '')}</td>
                        <td className="px-3 py-2 text-slate-200">{g.util_pct.toFixed(0)}%</td>
                        <td className="px-3 py-2 text-slate-200">
                          {(g.mem_used_mb / 1024).toFixed(1)}/{(g.mem_total_mb / 1024).toFixed(0)}G
                        </td>
                        <td className="px-3 py-2 text-slate-400">
                          {g.temp_c ? `${g.temp_c}°C` : '—'}
                          {g.power_w ? ` · ${g.power_w.toFixed(0)}W` : ''}
                        </td>
                        <td className="max-w-[160px] truncate px-3 py-2 text-[11px] text-slate-400">
                          {g.processes.length > 0
                            ? g.processes.map((p) => `${p.name}(${p.pid})`).join(', ')
                            : 'idle'}
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            </div>
          )}

          {/* Disks & NVMe Table */}
          {snapshot && snapshot.disks.length > 0 && (
            <div>
              <h3 className="mb-2 flex items-center gap-1.5 text-xs font-semibold uppercase tracking-wider text-slate-400">
                <HardDrive className="h-3.5 w-3.5" /> NVMe / 磁盘挂载点
              </h3>
              <div className="overflow-hidden rounded-xl border border-slate-800">
                <table className="w-full text-left text-xs">
                  <thead className="bg-[#111622] text-[11px] text-slate-400">
                    <tr>
                      <th className="px-3 py-2">挂载点</th>
                      <th className="px-3 py-2">已用 / 总量</th>
                      <th className="px-3 py-2">剩余</th>
                      <th className="px-3 py-2">实时 R/W</th>
                      <th className="px-3 py-2">预计写满</th>
                      <th className="px-3 py-2 text-right">诊断</th>
                    </tr>
                  </thead>
                  <tbody className="divide-y divide-slate-800/70 bg-[#0d121b] font-mono tabular-nums">
                    {snapshot.disks.map((d) => (
                      <tr key={d.mount} className="hover:bg-slate-800/30">
                        <td className="max-w-[160px] truncate px-3 py-2 text-slate-200" title={d.mount}>
                          {d.mount}
                        </td>
                        <td className="px-3 py-2">
                          <span
                            className={
                              d.used_pct >= 92
                                ? 'font-semibold text-rose-400'
                                : d.used_pct >= 85
                                ? 'font-semibold text-amber-300'
                                : 'text-slate-200'
                            }
                          >
                            {d.used_pct.toFixed(1)}%
                          </span>
                          <span className="ml-1.5 text-slate-500">
                            ({d.used_gb.toFixed(0)}/{d.total_gb.toFixed(0)}G)
                          </span>
                        </td>
                        <td className="px-3 py-2 text-emerald-300">{d.avail_gb.toFixed(0)}G</td>
                        <td className="px-3 py-2 text-slate-300">
                          {d.read_mb_s.toFixed(1)} / {d.write_mb_s.toFixed(1)} MB/s
                        </td>
                        <td className="px-3 py-2 text-rose-300">
                          {d.fill_eta_hours != null ? `${d.fill_eta_hours.toFixed(1)}h` : '—'}
                        </td>
                        <td className="whitespace-nowrap px-3 py-2 text-right">
                          <button
                            type="button"
                            disabled={scanningMount !== null}
                            onClick={() => handleScanDisk(d.mount)}
                            className="inline-flex items-center gap-1 rounded bg-slate-800 px-2 py-1 font-sans text-[11px] text-cyan-300 hover:bg-slate-700 disabled:opacity-50"
                          >
                            <FolderSearch className="h-3 w-3" />
                            {scanningMount === d.mount ? '扫描中...' : '查大目录'}
                          </button>
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>

              {scanResult && scanResult.host === config.name && scanResult.entries.length > 0 && (
                <div className="mt-3 rounded-xl border border-cyan-500/30 bg-[#0d1420] p-3.5 text-xs">
                  <div className="mb-2 flex items-center justify-between">
                    <span className="font-semibold text-cyan-200">
                      Top 目录诊断 · <code className="font-mono">{scanResult.mount}</code>（已扫 {scanResult.total_scanned_gb.toFixed(1)} GB）
                    </span>
                    <button
                      type="button"
                      onClick={() => setScanResult(null)}
                      className="text-[11px] text-slate-400 hover:text-white"
                    >
                      收起
                    </button>
                  </div>
                  <div className="space-y-1.5 font-mono text-[11px]">
                    {scanResult.entries.map((ent) => {
                      const pct =
                        scanResult.total_scanned_gb > 0
                          ? Math.min(100, (ent.size_gb / scanResult.total_scanned_gb) * 100)
                          : 0;
                      return (
                        <div key={ent.path} className="space-y-0.5">
                          <div className="flex items-center justify-between gap-2">
                            <span className="truncate text-slate-200" title={ent.path}>
                              {ent.path}
                            </span>
                            <span className="shrink-0 tabular-nums text-slate-300">
                              <span className="mr-2 text-slate-500">{ent.owner || '-'}</span>
                              <span className="mr-2 text-slate-500">{ent.mtime || ''}</span>
                              <span className="font-semibold text-cyan-300">{ent.size_gb.toFixed(1)} GB</span>
                            </span>
                          </div>
                          <div className="h-1 overflow-hidden rounded-full bg-slate-800">
                            <div className="h-full rounded-full bg-cyan-500/80" style={{ width: `${pct}%` }} />
                          </div>
                        </div>
                      );
                    })}
                  </div>
                </div>
              )}
            </div>
          )}

          {/* Tmux Sessions */}
          {snapshot && (
            <div>
              <h3 className="mb-2 flex items-center gap-1.5 text-xs font-semibold uppercase tracking-wider text-slate-400">
                <Terminal className="h-3.5 w-3.5" /> 活跃 tmux 会话 ({snapshot.tmux_sessions.length})
              </h3>
              {snapshot.tmux_sessions.length === 0 ? (
                <div className="rounded-lg border border-slate-800/80 bg-[#0d121b] px-4 py-3 text-xs text-slate-500">
                  无活跃 tmux 会话
                </div>
              ) : (
                <div className="space-y-2">
                  {snapshot.tmux_sessions.map((t) => {
                    const sshCmd = `ssh -t ${config.name} "tmux attach -t ${t.name}"`;
                    return (
                      <div
                        key={t.name}
                        className="flex items-center justify-between gap-2 rounded-lg border border-slate-800 bg-[#0d121b] px-3 py-2 text-xs"
                      >
                        <div className="min-w-0">
                          <span className="font-mono font-semibold text-cyan-300">{t.name}</span>
                          <span className="ml-2 text-slate-400">
                            {t.windows} win · cmd: <code className="text-slate-300">{t.active_command || 'shell'}</code>
                          </span>
                        </div>
                        <div className="flex shrink-0 items-center gap-1.5">
                          <button
                            type="button"
                            onClick={() => onQuickWatchTmux(config.name, t.name)}
                            className="flex items-center gap-1 rounded bg-cyan-500/15 px-2 py-1 text-[11px] text-cyan-300 hover:bg-cyan-500/25"
                          >
                            <Eye className="h-3 w-3" /> 监控
                          </button>
                          <button
                            type="button"
                            onClick={() => copyText(sshCmd)}
                            className="flex items-center gap-1 rounded bg-slate-800 px-2 py-1 font-mono text-[11px] text-slate-300 hover:bg-slate-700"
                          >
                            {copiedCmd === sshCmd ? (
                              <>
                                <Check className="h-3 w-3 text-emerald-400" /> 已复制
                              </>
                            ) : (
                              <>
                                <Copy className="h-3 w-3" /> attach
                              </>
                            )}
                          </button>
                        </div>
                      </div>
                    );
                  })}
                </div>
              )}
            </div>
          )}

          {/* Top Processes */}
          {snapshot && snapshot.top_processes.length > 0 && (
            <div>
              <h3 className="mb-2 text-xs font-semibold uppercase tracking-wider text-slate-400">
                主要计算进程
              </h3>
              <div className="space-y-1.5">
                {snapshot.top_processes.map((p) => (
                  <div
                    key={p.pid}
                    className="rounded-lg border border-slate-800/80 bg-[#0d121b] px-3 py-2 font-mono text-[11px]"
                  >
                    <div className="flex items-center justify-between text-slate-400">
                      <span>
                        PID {p.pid} · {p.user} · {p.elapsed}
                      </span>
                      <span className="text-cyan-300">
                        CPU {p.cpu_pct.toFixed(0)}% · MEM {p.mem_pct.toFixed(1)}%
                      </span>
                    </div>
                    <div className="mt-1 truncate text-slate-200" title={p.command}>
                      {p.command}
                    </div>
                  </div>
                ))}
              </div>
            </div>
          )}
        </div>
      </div>
    </div>
  );
};
