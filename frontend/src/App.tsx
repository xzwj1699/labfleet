import React, { useCallback, useEffect, useMemo, useState } from 'react';
import {
  Activity,
  Bell,
  Cpu,
  HardDrive,
  LayoutGrid,
  Lock,
  Plus,
  RefreshCw,
  Search,
  Server,
  Settings,
  ShieldAlert,
  Terminal,
} from 'lucide-react';
import { api } from './api';
import { AlertsView } from './components/AlertsView';
import { ExperimentsView } from './components/ExperimentsView';
import { HostCard } from './components/HostCard';
import { HostDetailDrawer } from './components/HostDetailDrawer';
import { LeaseModal } from './components/LeaseModal';
import { LeasesView } from './components/LeasesView';
import { SettingsView } from './components/SettingsView';
import type { ConversationRef, HostItem, OverviewResponse } from './types';

type NavTab = 'cluster' | 'experiments' | 'leases' | 'alerts' | 'settings';
type HostFilter = 'all' | 'free' | 'leased' | 'gpu' | 'quiet';

export default function App() {
  const [tab, setTab] = useState<NavTab>('cluster');
  const [overview, setOverview] = useState<OverviewResponse | null>(null);
  const [conversations, setConversations] = useState<ConversationRef[]>([]);
  const [selectedHostName, setSelectedHostName] = useState<string | null>(null);
  const [claimHost, setClaimHost] = useState<string | null | undefined>(undefined);
  const [search, setSearch] = useState('');
  const [filter, setFilter] = useState<HostFilter>('all');
  const [refreshing, setRefreshing] = useState(false);
  const [watchPreset, setWatchPreset] = useState<{ host: string; target: string } | null>(null);
  const [error, setError] = useState<string | null>(null);

  const fetchOverview = useCallback(async () => {
    try {
      const data = await api.getOverview();
      setOverview(data);
      setError(null);
    } catch (e) {
      setError(e instanceof Error ? e.message : '无法连接 LabFleet 后端');
    }
  }, []);

  useEffect(() => {
    fetchOverview();
    api.getConversations().then(setConversations).catch(() => {});
    const timer = setInterval(fetchOverview, 12000);
    return () => clearInterval(timer);
  }, [fetchOverview]);

  const handleManualRefresh = async () => {
    setRefreshing(true);
    try {
      await api.refreshAll();
      await fetchOverview();
    } finally {
      setRefreshing(false);
    }
  };

  const hosts = overview?.hosts ?? [];
  const summary = overview?.summary;

  const selectedHostItem: HostItem | null = useMemo(
    () => hosts.find((h) => h.config.name === selectedHostName) ?? null,
    [hosts, selectedHostName]
  );

  const groupedHosts = useMemo(() => {
    const q = search.trim().toLowerCase();
    const filtered = hosts.filter((h) => {
      if (filter === 'free' && h.leases.length > 0) return false;
      if (filter === 'leased' && h.leases.length === 0) return false;
      if (filter === 'gpu' && (h.snapshot?.gpus.length ?? h.config.expected_gpus) === 0) return false;
      if (filter === 'quiet' && !h.leases.some((l) => l.mode === 'nvme_quiet')) return false;
      if (!q) return true;
      return (
        h.config.name.toLowerCase().includes(q) ||
        h.config.group.toLowerCase().includes(q) ||
        h.leases.some(
          (l) =>
            l.project.toLowerCase().includes(q) ||
            (l.conversation_title || '').toLowerCase().includes(q)
        )
      );
    });
    const map = new Map<string, HostItem[]>();
    for (const item of filtered) {
      const grp = item.config.group || 'Other';
      if (!map.has(grp)) map.set(grp, []);
      map.get(grp)!.push(item);
    }
    return Array.from(map.entries());
  }, [hosts, search, filter]);

  return (
    <div className="flex min-h-screen bg-[#090c12] text-slate-100">
      {/* Sidebar */}
      <aside className="sticky top-0 flex h-screen w-60 shrink-0 flex-col justify-between border-r border-slate-800/80 bg-[#0c1018] px-3 py-4">
        <div>
          <div className="flex items-center gap-2.5 px-2.5 pb-5">
            <div className="flex h-8 w-8 items-center justify-center rounded-lg bg-gradient-to-br from-cyan-500 to-indigo-600 shadow-lg shadow-cyan-500/20">
              <Server className="h-4 w-4 text-white" />
            </div>
            <div>
              <div className="text-sm font-bold tracking-tight text-white">LabFleet</div>
              <div className="font-mono text-[10px] text-slate-400">Research Command Center</div>
            </div>
          </div>

          <nav className="space-y-1 text-xs font-medium">
            {(
              [
                { id: 'cluster', label: '集群总览', icon: LayoutGrid, badge: summary?.total_hosts },
                { id: 'experiments', label: '挂机实验', icon: Terminal, badge: summary?.active_watchers },
                { id: 'leases', label: '占坑账本', icon: Lock, badge: summary?.leased_hosts },
                {
                  id: 'alerts',
                  label: '告警事件',
                  icon: Bell,
                  badge: summary?.unacked_alerts || undefined,
                  danger: Boolean(summary?.unacked_alerts),
                },
                { id: 'settings', label: '轮询与告警设置', icon: Settings },
              ] as const
            ).map((nav) => {
              const Icon = nav.icon;
              const active = tab === nav.id;
              return (
                <button
                  key={nav.id}
                  type="button"
                  onClick={() => setTab(nav.id)}
                  className={`flex w-full items-center justify-between rounded-lg px-3 py-2 transition ${
                    active
                      ? 'bg-cyan-500/15 text-cyan-200 ring-1 ring-cyan-500/30'
                      : 'text-slate-400 hover:bg-slate-800/60 hover:text-slate-200'
                  }`}
                >
                  <span className="flex items-center gap-2.5">
                    <Icon className="h-4 w-4" />
                    {nav.label}
                  </span>
                  {'badge' in nav && nav.badge !== undefined && (
                    <span
                      className={`rounded-full px-1.5 py-0.5 font-mono text-[10px] tabular-nums ${
                        'danger' in nav && nav.danger
                          ? 'bg-rose-500/25 text-rose-200'
                          : 'bg-slate-800 text-slate-300'
                      }`}
                    >
                      {nav.badge}
                    </span>
                  )}
                </button>
              );
            })}
          </nav>
        </div>

        {/* Bottom CLI quick tip */}
        <div className="rounded-xl border border-slate-800/80 bg-[#090c12] p-3 text-[11px] text-slate-400">
          <div className="font-semibold text-slate-300">CLI 防踩踏指令</div>
          <code className="mt-1.5 block rounded bg-slate-900 px-2 py-1 font-mono text-[10px] text-cyan-300">
            fleet check gpu-node-01
          </code>
          <div className="mt-1.5 text-[10px] leading-relaxed text-slate-500">
            全局 Skill 会引导所有 Antigravity 会话先查占坑锁，再访问远端节点。
          </div>
        </div>
      </aside>

      {/* Main Content */}
      <main className="flex-1 overflow-x-hidden">
        {/* Top Header */}
        <header className="sticky top-0 z-20 flex flex-wrap items-center justify-between gap-3 border-b border-slate-800/80 bg-[#090c12]/90 px-6 py-3.5 backdrop-blur-md">
          <div className="flex items-center gap-3">
            <h1 className="text-base font-bold text-white">
              {tab === 'cluster'
                ? '集群矩阵总览'
                : tab === 'experiments'
                ? '跨机实验进度'
                : tab === 'leases'
                ? '占坑与锁管理'
                : tab === 'alerts'
                ? '告警中心'
                : '系统设置'}
            </h1>
            {summary && (
              <div className="flex items-center gap-2 font-mono text-[11px] text-slate-400">
                <span className="rounded bg-indigo-500/15 px-2 py-0.5 text-indigo-300">
                  MOCK: {summary.mock_hosts}
                </span>
                <span className="rounded bg-emerald-500/15 px-2 py-0.5 text-emerald-300">
                  LIVE SSH: {summary.live_ssh_hosts}
                </span>
              </div>
            )}
          </div>
          <div className="flex items-center gap-2.5">
            {summary?.last_poll_ts && (
              <span className="hidden font-mono text-[11px] text-slate-500 sm:inline">
                更新于 {new Date(summary.last_poll_ts).toLocaleTimeString('zh-CN')}
              </span>
            )}
            <button
              type="button"
              onClick={handleManualRefresh}
              disabled={refreshing}
              className="flex items-center gap-1.5 rounded-lg border border-slate-700 bg-slate-800/80 px-3 py-1.5 text-xs font-medium text-slate-200 hover:bg-slate-700 disabled:opacity-50"
            >
              <RefreshCw className={`h-3.5 w-3.5 ${refreshing ? 'animate-spin' : ''}`} />
              刷新
            </button>
            <button
              type="button"
              onClick={() => setClaimHost('')}
              className="flex items-center gap-1.5 rounded-lg bg-cyan-600 px-3.5 py-1.5 text-xs font-semibold text-white shadow-sm shadow-cyan-500/20 hover:bg-cyan-500"
            >
              <Plus className="h-3.5 w-3.5" /> 登记占坑
            </button>
          </div>
        </header>

        <div className="space-y-6 p-6">
          {error && (
            <div className="rounded-xl border border-rose-500/40 bg-rose-500/10 px-4 py-3 text-xs text-rose-200">
              {error}
            </div>
          )}

          {/* KPI Strip */}
          {summary && tab === 'cluster' && (
            <div className="grid grid-cols-2 gap-3 lg:grid-cols-5">
              <div className="rounded-xl border border-slate-800 bg-[#101520] p-3.5">
                <div className="flex items-center justify-between text-[11px] text-slate-400">
                  <span>在线节点</span>
                  <Activity className="h-3.5 w-3.5 text-emerald-400" />
                </div>
                <div className="mt-1.5 font-mono text-2xl font-bold tabular-nums text-white">
                  {summary.online_hosts}
                  <span className="text-sm font-normal text-slate-500">/{summary.total_hosts}</span>
                </div>
              </div>
              <div className="rounded-xl border border-slate-800 bg-[#101520] p-3.5">
                <div className="flex items-center justify-between text-[11px] text-slate-400">
                  <span>已占坑 / 静默锁</span>
                  <ShieldAlert className="h-3.5 w-3.5 text-rose-400" />
                </div>
                <div className="mt-1.5 font-mono text-2xl font-bold tabular-nums text-white">
                  {summary.leased_hosts}
                  <span className="ml-2 text-xs font-medium text-rose-300">
                    ({summary.quiet_hosts} NVMe-QUIET)
                  </span>
                </div>
              </div>
              <div className="rounded-xl border border-slate-800 bg-[#101520] p-3.5">
                <div className="flex items-center justify-between text-[11px] text-slate-400">
                  <span>GPU 活跃卡数</span>
                  <Cpu className="h-3.5 w-3.5 text-cyan-400" />
                </div>
                <div className="mt-1.5 font-mono text-2xl font-bold tabular-nums text-white">
                  {summary.busy_gpus}
                  <span className="text-sm font-normal text-slate-500">/{summary.total_gpus}</span>
                </div>
              </div>
              <div className="rounded-xl border border-slate-800 bg-[#101520] p-3.5">
                <div className="flex items-center justify-between text-[11px] text-slate-400">
                  <span>磁盘高水位节点</span>
                  <HardDrive className="h-3.5 w-3.5 text-amber-400" />
                </div>
                <div className="mt-1.5 font-mono text-2xl font-bold tabular-nums text-amber-300">
                  {summary.disk_warning_hosts}
                </div>
              </div>
              <div className="rounded-xl border border-slate-800 bg-[#101520] p-3.5">
                <div className="flex items-center justify-between text-[11px] text-slate-400">
                  <span>挂机实验监控</span>
                  <Terminal className="h-3.5 w-3.5 text-violet-400" />
                </div>
                <div className="mt-1.5 font-mono text-2xl font-bold tabular-nums text-white">
                  {summary.active_watchers}
                </div>
              </div>
            </div>
          )}

          {/* Tab Views */}
          {tab === 'cluster' && (
            <div className="space-y-6">
              {/* Filter bar */}
              <div className="flex flex-wrap items-center justify-between gap-3">
                <div className="flex flex-wrap items-center gap-1.5 text-xs">
                  {(
                    [
                      { id: 'all', label: '全部节点' },
                      { id: 'free', label: '仅看空闲' },
                      { id: 'leased', label: '已占坑' },
                      { id: 'gpu', label: 'GPU 节点' },
                      { id: 'quiet', label: 'NVMe-QUIET 锁定' },
                    ] as const
                  ).map((f) => (
                    <button
                      key={f.id}
                      type="button"
                      onClick={() => setFilter(f.id)}
                      className={`rounded-lg px-3 py-1.5 font-medium transition ${
                        filter === f.id
                          ? 'bg-cyan-500/20 text-cyan-200 ring-1 ring-cyan-500/40'
                          : 'bg-[#101520] text-slate-400 hover:bg-slate-800 hover:text-slate-200'
                      }`}
                    >
                      {f.label}
                    </button>
                  ))}
                </div>
                <div className="relative w-full sm:w-64">
                  <Search className="pointer-events-none absolute left-3 top-1/2 h-3.5 w-3.5 -translate-y-1/2 text-slate-500" />
                  <input
                    value={search}
                    onChange={(e) => setSearch(e.target.value)}
                    placeholder="搜索机器、项目名、会话..."
                    className="w-full rounded-lg border border-slate-800 bg-[#101520] py-1.5 pl-9 pr-3 text-xs text-slate-100 placeholder-slate-500 focus:border-cyan-500 focus:outline-none"
                  />
                </div>
              </div>

              {groupedHosts.length === 0 ? (
                <div className="rounded-xl border border-dashed border-slate-800 p-10 text-center text-sm text-slate-500">
                  没有匹配筛选条件的主机。
                </div>
              ) : (
                groupedHosts.map(([groupName, groupItems]) => (
                  <section key={groupName} className="space-y-3">
                    <div className="flex items-center gap-2">
                      <h2 className="text-xs font-bold uppercase tracking-wider text-slate-400">
                        {groupName}
                      </h2>
                      <span className="rounded-full bg-slate-800 px-2 py-0.5 font-mono text-[10px] text-slate-400">
                        {groupItems.length}
                      </span>
                    </div>
                    <div className="grid grid-cols-1 gap-3.5 md:grid-cols-2 xl:grid-cols-3 2xl:grid-cols-4">
                      {groupItems.map((item) => (
                        <HostCard
                          key={item.config.name}
                          item={item}
                          onSelect={() => setSelectedHostName(item.config.name)}
                          onClaim={(e) => {
                            e.stopPropagation();
                            setClaimHost(item.config.name);
                          }}
                        />
                      ))}
                    </div>
                  </section>
                ))
              )}
            </div>
          )}

          {tab === 'experiments' && (
            <ExperimentsView
              watchers={overview?.watchers ?? []}
              hosts={hosts}
              onMutated={fetchOverview}
              presetHost={watchPreset?.host}
              presetTarget={watchPreset?.target}
              onClearPreset={() => setWatchPreset(null)}
            />
          )}

          {tab === 'leases' && (
            <LeasesView
              hosts={hosts}
              onOpenClaim={(host) => setClaimHost(host || '')}
              onMutated={fetchOverview}
            />
          )}

          {tab === 'alerts' && <AlertsView onMutated={fetchOverview} />}

          {tab === 'settings' && <SettingsView onMutated={fetchOverview} />}
        </div>
      </main>

      {/* Slide-over Host Detail Drawer */}
      {selectedHostItem && (
        <HostDetailDrawer
          item={selectedHostItem}
          onClose={() => setSelectedHostName(null)}
          onOpenClaim={() => setClaimHost(selectedHostItem.config.name)}
          onMutated={fetchOverview}
          onQuickWatchTmux={(host, tmuxName) => {
            setSelectedHostName(null);
            setWatchPreset({ host, target: tmuxName });
            setTab('experiments');
          }}
        />
      )}

      {/* Claim Lease Modal */}
      {claimHost !== undefined && (
        <LeaseModal
          hosts={hosts}
          conversations={conversations}
          initialHost={claimHost || undefined}
          onClose={() => setClaimHost(undefined)}
          onCreated={fetchOverview}
        />
      )}
    </div>
  );
}
