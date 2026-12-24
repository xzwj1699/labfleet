import React, { useState } from 'react';
import { Check, Copy, Eye, Plus, RefreshCw, Terminal, Trash2 } from 'lucide-react';
import { api } from '../api';
import type { ExperimentWatcher, HostItem, WatcherKind } from '../types';

interface ExperimentsViewProps {
  watchers: ExperimentWatcher[];
  hosts: HostItem[];
  onMutated: () => void;
  presetHost?: string;
  presetTarget?: string;
  onClearPreset?: () => void;
}

export const ExperimentsView: React.FC<ExperimentsViewProps> = ({
  watchers,
  hosts,
  onMutated,
  presetHost,
  presetTarget,
  onClearPreset,
}) => {
  const [showAdd, setShowAdd] = useState(Boolean(presetHost && presetTarget));
  const [host, setHost] = useState(presetHost || hosts[0]?.config.name || '');
  const [name, setName] = useState(presetTarget ? `${presetHost} · ${presetTarget}` : '');
  const [project, setProject] = useState('');
  const [kind, setKind] = useState<WatcherKind>('tmux');
  const [target, setTarget] = useState(presetTarget || '');
  const [regex, setRegex] = useState('');
  const [polling, setPolling] = useState(false);
  const [copiedId, setCopiedId] = useState<string | null>(null);

  const handleCreate = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!name.trim() || !target.trim()) return;
    await api.createWatcher({
      host,
      name: name.trim(),
      project: project.trim(),
      kind,
      target: target.trim(),
      progress_regex: regex.trim() || null,
    });
    setShowAdd(false);
    setName('');
    setTarget('');
    setRegex('');
    onClearPreset?.();
    onMutated();
  };

  const handlePoll = async () => {
    setPolling(true);
    try {
      await api.pollWatchers();
      onMutated();
    } finally {
      setPolling(false);
    }
  };

  const handleCopy = (id: string, text: string) => {
    navigator.clipboard.writeText(text).catch(() => {});
    setCopiedId(id);
    setTimeout(() => setCopiedId(null), 1600);
  };

  return (
    <div className="space-y-5">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div>
          <h2 className="text-base font-semibold text-white">跨机挂机实验与日志监控台</h2>
          <p className="text-xs text-slate-400">
            统一追踪各机器上的 <code className="text-cyan-300">tmux</code> / 日志进度条与尾部输出；异常报错或任务退出自动告警。
          </p>
        </div>
        <div className="flex items-center gap-2">
          <button
            type="button"
            onClick={handlePoll}
            disabled={polling}
            className="flex items-center gap-1.5 rounded-lg border border-slate-700 bg-slate-800/80 px-3 py-1.5 text-xs text-slate-200 hover:bg-slate-700"
          >
            <RefreshCw className={`h-3.5 w-3.5 ${polling ? 'animate-spin' : ''}`} />
            刷新进度
          </button>
          <button
            type="button"
            onClick={() => setShowAdd((s) => !s)}
            className="flex items-center gap-1.5 rounded-lg bg-cyan-600 px-3 py-1.5 text-xs font-semibold text-white hover:bg-cyan-500"
          >
            <Plus className="h-3.5 w-3.5" /> 添加实验监控
          </button>
        </div>
      </div>

      {showAdd && (
        <form
          onSubmit={handleCreate}
          className="grid grid-cols-1 gap-3 rounded-xl border border-cyan-500/35 bg-[#101624] p-4 text-xs md:grid-cols-3"
        >
          <div>
            <label className="mb-1 block text-slate-400">机器</label>
            <select
              value={host}
              onChange={(e) => setHost(e.target.value)}
              className="w-full rounded-lg border border-slate-700 bg-[#090c12] px-2.5 py-2 font-mono text-slate-100"
            >
              {hosts.map((h) => (
                <option key={h.config.name} value={h.config.name}>
                  {h.config.name}
                </option>
              ))}
            </select>
          </div>
          <div>
            <label className="mb-1 block text-slate-400">实验名称</label>
            <input
              value={name}
              onChange={(e) => setName(e.target.value)}
              placeholder="如 Benchmark Stage 3"
              className="w-full rounded-lg border border-slate-700 bg-[#090c12] px-2.5 py-2 text-slate-100"
            />
          </div>
          <div>
            <label className="mb-1 block text-slate-400">项目名</label>
            <input
              value={project}
              onChange={(e) => setProject(e.target.value)}
              placeholder="如 Project-Alpha"
              className="w-full rounded-lg border border-slate-700 bg-[#090c12] px-2.5 py-2 text-slate-100"
            />
          </div>
          <div>
            <label className="mb-1 block text-slate-400">监控类型</label>
            <select
              value={kind}
              onChange={(e) => setKind(e.target.value as WatcherKind)}
              className="w-full rounded-lg border border-slate-700 bg-[#090c12] px-2.5 py-2 font-mono text-slate-100"
            >
              <option value="tmux">tmux 会话</option>
              <option value="logfile">日志文件路径</option>
              <option value="process">进程关键词 (pgrep)</option>
            </select>
          </div>
          <div>
            <label className="mb-1 block text-slate-400">目标名 / 路径</label>
            <input
              value={target}
              onChange={(e) => setTarget(e.target.value)}
              placeholder="如 nvme_offload 或 /tmp/run.log"
              className="w-full rounded-lg border border-slate-700 bg-[#090c12] px-2.5 py-2 font-mono text-slate-100"
            />
          </div>
          <div>
            <label className="mb-1 block text-slate-400">进度正则（可选，留空自动识别 % / a/b）</label>
            <input
              value={regex}
              onChange={(e) => setRegex(e.target.value)}
              placeholder="如 R(\d+)/(\d+)"
              className="w-full rounded-lg border border-slate-700 bg-[#090c12] px-2.5 py-2 font-mono text-slate-100"
            />
          </div>
          <div className="flex justify-end gap-2 md:col-span-3">
            <button
              type="button"
              onClick={() => setShowAdd(false)}
              className="rounded-lg border border-slate-700 px-3 py-1.5 text-slate-300"
            >
              取消
            </button>
            <button
              type="submit"
              className="rounded-lg bg-cyan-600 px-4 py-1.5 font-semibold text-white hover:bg-cyan-500"
            >
              保存并开始监控
            </button>
          </div>
        </form>
      )}

      {watchers.length === 0 ? (
        <div className="rounded-xl border border-dashed border-slate-800 p-10 text-center text-sm text-slate-400">
          暂无实验监控项。点击右上角「添加实验监控」或在任意机器详情中一键监控 <code className="text-cyan-300">tmux</code>。
        </div>
      ) : (
        <div className="grid grid-cols-1 gap-4 xl:grid-cols-2">
          {watchers.map((w) => {
            const stateBadge =
              w.last_state === 'running'
                ? 'bg-emerald-500/15 text-emerald-300 ring-emerald-500/30'
                : w.last_state === 'error'
                ? 'bg-rose-500/15 text-rose-300 ring-rose-500/30'
                : w.last_state === 'missing'
                ? 'bg-amber-500/15 text-amber-300 ring-amber-500/30'
                : 'bg-slate-700/40 text-slate-300 ring-slate-600/30';

            const attachCmd =
              w.kind === 'tmux'
                ? `ssh -t ${w.host} "tmux attach -t ${w.target}"`
                : w.kind === 'logfile'
                ? `ssh ${w.host} "tail -f ${w.target}"`
                : `ssh ${w.host} "pgrep -af ${w.target}"`;

            return (
              <div
                key={w.id}
                className="flex flex-col justify-between rounded-xl border border-slate-800 bg-[#101520] p-4"
              >
                <div>
                  <div className="flex items-start justify-between gap-2">
                    <div>
                      <div className="flex items-center gap-2">
                        <Eye className="h-4 w-4 text-cyan-400" />
                        <h3 className="text-sm font-semibold text-white">{w.name}</h3>
                        {w.project && (
                          <span className="rounded bg-slate-800 px-1.5 py-0.5 text-[10px] font-medium text-slate-300">
                            {w.project}
                          </span>
                        )}
                      </div>
                      <div className="mt-1 flex items-center gap-2 font-mono text-[11px] text-slate-400">
                        <span className="text-cyan-300">{w.host}</span>
                        <span>·</span>
                        <span>
                          {w.kind}:{w.target}
                        </span>
                      </div>
                    </div>
                    <div className="flex items-center gap-1.5">
                      <span className={`rounded px-2 py-0.5 font-mono text-[10px] uppercase ring-1 ${stateBadge}`}>
                        {w.last_state}
                      </span>
                      <button
                        type="button"
                        onClick={async () => {
                          await api.deleteWatcher(w.id);
                          onMutated();
                        }}
                        className="rounded p-1 text-slate-500 hover:bg-slate-800 hover:text-rose-400"
                      >
                        <Trash2 className="h-3.5 w-3.5" />
                      </button>
                    </div>
                  </div>

                  {/* Progress bar */}
                  {w.last_progress_pct != null && (
                    <div className="mt-3">
                      <div className="mb-1 flex items-center justify-between text-xs">
                        <span className="font-mono text-slate-400">{w.last_progress || '进度'}</span>
                        <span className="font-mono font-semibold tabular-nums text-cyan-300">
                          {w.last_progress_pct.toFixed(1)}%
                        </span>
                      </div>
                      <div className="h-2 overflow-hidden rounded-full bg-slate-800">
                        <div
                          className="h-full rounded-full bg-gradient-to-r from-cyan-500 to-emerald-400 transition-all"
                          style={{ width: `${Math.min(100, w.last_progress_pct)}%` }}
                        />
                      </div>
                    </div>
                  )}

                  {/* Log tail */}
                  <pre className="mt-3 max-h-36 overflow-auto rounded-lg border border-slate-800/80 bg-[#080b10] p-3 font-mono text-[11px] leading-relaxed text-slate-300">
                    {w.last_output_tail || '(等待首次采样...)'}
                  </pre>
                </div>

                <div className="mt-3 flex items-center justify-between border-t border-slate-800/70 pt-2.5 text-[11px]">
                  <span className="font-mono text-slate-500">
                    {w.last_checked_at ? `更新: ${new Date(w.last_checked_at).toLocaleTimeString('zh-CN')}` : ''}
                  </span>
                  <button
                    type="button"
                    onClick={() => handleCopy(w.id, attachCmd)}
                    className="flex items-center gap-1.5 rounded bg-slate-800 px-2.5 py-1 font-mono text-slate-200 hover:bg-slate-700"
                  >
                    {copiedId === w.id ? (
                      <>
                        <Check className="h-3 w-3 text-emerald-400" /> 已复制连接命令
                      </>
                    ) : (
                      <>
                        <Terminal className="h-3 w-3 text-cyan-400" />
                        <Copy className="h-3 w-3" /> 复制 SSH 命令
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
  );
};
