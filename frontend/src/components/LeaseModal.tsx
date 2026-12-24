import React, { useState } from 'react';
import { Lock, ShieldAlert, X } from 'lucide-react';
import { api } from '../api';
import type { ConversationRef, HostItem, LeaseMode } from '../types';

interface LeaseModalProps {
  hosts: HostItem[];
  conversations: ConversationRef[];
  initialHost?: string;
  onClose: () => void;
  onCreated: () => void;
}

export const LeaseModal: React.FC<LeaseModalProps> = ({
  hosts,
  conversations,
  initialHost,
  onClose,
  onCreated,
}) => {
  const [host, setHost] = useState(initialHost || hosts[0]?.config.name || '');
  const [project, setProject] = useState('');
  const [mode, setMode] = useState<LeaseMode>('exclusive');
  const [selectedGpus, setSelectedGpus] = useState<number[]>([]);
  const [convId, setConvId] = useState('');
  const [note, setNote] = useState('');
  const [hours, setHours] = useState('');
  const [force, setForce] = useState(false);
  const [submitting, setSubmitting] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const curHostItem = hosts.find((h) => h.config.name === host);
  const gpuCount = curHostItem?.snapshot?.gpus.length || curHostItem?.config.expected_gpus || 0;

  const toggleGpu = (idx: number) => {
    setSelectedGpus((prev) =>
      prev.includes(idx) ? prev.filter((x) => x !== idx) : [...prev, idx].sort((a, b) => a - b)
    );
  };

  const handleSubmit = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!project.trim()) {
      setError('请填写项目名（如 Project-Alpha / Train-V2）');
      return;
    }
    setSubmitting(true);
    setError(null);
    try {
      const convObj = conversations.find((c) => c.id === convId);
      const expiresAt =
        hours && Number(hours) > 0
          ? new Date(Date.now() + Number(hours) * 3600_000).toISOString()
          : null;
      await api.createLease({
        host,
        gpu_indices: selectedGpus,
        project: project.trim(),
        mode,
        conversation_id: convId || null,
        conversation_title: convObj?.title || null,
        note: note.trim(),
        expires_at: expiresAt,
        force,
      });
      onCreated();
      onClose();
    } catch (err) {
      setError(err instanceof Error ? err.message : String(err));
    } finally {
      setSubmitting(false);
    }
  };

  return (
    <div className="fixed inset-0 z-50 flex items-center justify-center bg-black/70 p-4 backdrop-blur-[2px]" onClick={onClose}>
      <div
        className="w-full max-w-lg rounded-2xl border border-slate-800 bg-[#0e131d] shadow-2xl"
        onClick={(e) => e.stopPropagation()}
      >
        <div className="flex items-center justify-between border-b border-slate-800 px-5 py-4">
          <div className="flex items-center gap-2">
            <Lock className="h-4 w-4 text-cyan-400" />
            <h2 className="text-sm font-semibold text-white">登记机器占坑 / 加保护锁</h2>
          </div>
          <button type="button" onClick={onClose} className="rounded p-1 text-slate-400 hover:bg-slate-800 hover:text-white">
            <X className="h-4 w-4" />
          </button>
        </div>

        <form onSubmit={handleSubmit} className="space-y-4 p-5 text-xs">
          {error && (
            <div className="rounded-lg border border-rose-500/40 bg-rose-500/10 px-3 py-2 text-rose-200">
              {error}
            </div>
          )}

          <div className="grid grid-cols-2 gap-3">
            <div>
              <label className="mb-1 block text-slate-400">目标机器</label>
              <select
                value={host}
                onChange={(e) => {
                  setHost(e.target.value);
                  setSelectedGpus([]);
                }}
                className="w-full rounded-lg border border-slate-700 bg-[#090c12] px-3 py-2 font-mono text-slate-100 focus:border-cyan-500 focus:outline-none"
              >
                {hosts.map((h) => (
                  <option key={h.config.name} value={h.config.name}>
                    {h.config.name} ({h.config.group})
                  </option>
                ))}
              </select>
            </div>
            <div>
              <label className="mb-1 block text-slate-400">所属项目</label>
              <input
                type="text"
                value={project}
                onChange={(e) => setProject(e.target.value)}
                placeholder="如 Project-Alpha / Train-V2"
                className="w-full rounded-lg border border-slate-700 bg-[#090c12] px-3 py-2 text-slate-100 placeholder-slate-600 focus:border-cyan-500 focus:outline-none"
              />
            </div>
          </div>

          {/* Mode selector */}
          <div>
            <label className="mb-1.5 block text-slate-400">隔离保护级别</label>
            <div className="grid grid-cols-3 gap-2">
              {(
                [
                  { id: 'exclusive', title: 'EXCLUSIVE', desc: '独占锁定，拦截其他会话' },
                  { id: 'nvme_quiet', title: 'NVMe-QUIET', desc: '严格静默盘，连看板都暂停探测' },
                  { id: 'shared', title: 'SHARED', desc: '登记用途，允许提醒后共享' },
                ] as const
              ).map((m) => (
                <button
                  key={m.id}
                  type="button"
                  onClick={() => setMode(m.id)}
                  className={`rounded-xl border p-2.5 text-left transition ${
                    mode === m.id
                      ? m.id === 'nvme_quiet'
                        ? 'border-rose-500 bg-rose-500/15 text-rose-100'
                        : m.id === 'exclusive'
                        ? 'border-amber-500 bg-amber-500/15 text-amber-100'
                        : 'border-cyan-500 bg-cyan-500/15 text-cyan-100'
                      : 'border-slate-800 bg-[#090c12] text-slate-400 hover:border-slate-700'
                  }`}
                >
                  <div className="flex items-center gap-1 font-mono font-semibold">
                    {m.id === 'nvme_quiet' && <ShieldAlert className="h-3.5 w-3.5 text-rose-400" />}
                    {m.title}
                  </div>
                  <div className="mt-1 text-[10px] leading-snug opacity-80">{m.desc}</div>
                </button>
              ))}
            </div>
          </div>

          {/* Optional GPU selection */}
          {gpuCount > 0 && (
            <div>
              <div className="mb-1.5 flex items-center justify-between">
                <label className="text-slate-400">
                  GPU 卡号范围（不选 = 整机锁定）
                </label>
                {selectedGpus.length > 0 && (
                  <button
                    type="button"
                    onClick={() => setSelectedGpus([])}
                    className="text-[11px] text-cyan-400 hover:underline"
                  >
                    改为整机
                  </button>
                )}
              </div>
              <div className="flex flex-wrap gap-1.5">
                {Array.from({ length: gpuCount }, (_, i) => i).map((idx) => {
                  const active = selectedGpus.includes(idx);
                  return (
                    <button
                      key={idx}
                      type="button"
                      onClick={() => toggleGpu(idx)}
                      className={`h-8 w-10 rounded-lg border font-mono text-xs font-semibold transition ${
                        active
                          ? 'border-cyan-400 bg-cyan-500/20 text-cyan-200'
                          : 'border-slate-700 bg-[#090c12] text-slate-400 hover:border-slate-500'
                      }`}
                    >
                      G{idx}
                    </button>
                  );
                })}
              </div>
            </div>
          )}

          {/* Bind Antigravity Conversation */}
          <div>
            <label className="mb-1 block text-slate-400">关联 Antigravity 会话（替代标题手写机器名）</label>
            <select
              value={convId}
              onChange={(e) => setConvId(e.target.value)}
              className="w-full rounded-lg border border-slate-700 bg-[#090c12] px-3 py-2 text-slate-100 focus:border-cyan-500 focus:outline-none"
            >
              <option value="">不绑定特定会话</option>
              {conversations.map((c) => (
                <option key={c.id} value={c.id}>
                  {c.title} ({c.id.slice(0, 8)})
                </option>
              ))}
            </select>
          </div>

          <div className="grid grid-cols-3 gap-3">
            <div className="col-span-2">
              <label className="mb-1 block text-slate-400">备注（正在跑什么实验）</label>
              <input
                type="text"
                value={note}
                onChange={(e) => setNote(e.target.value)}
                placeholder="如双盘 NVMe 基准测试，预计明早结束"
                className="w-full rounded-lg border border-slate-700 bg-[#090c12] px-3 py-2 text-slate-100 placeholder-slate-600 focus:border-cyan-500 focus:outline-none"
              />
            </div>
            <div>
              <label className="mb-1 block text-slate-400">自动过期 (小时)</label>
              <input
                type="number"
                min="0"
                step="1"
                value={hours}
                onChange={(e) => setHours(e.target.value)}
                placeholder="留空不过期"
                className="w-full rounded-lg border border-slate-700 bg-[#090c12] px-3 py-2 font-mono text-slate-100 placeholder-slate-600 focus:border-cyan-500 focus:outline-none"
              />
            </div>
          </div>

          <label className="flex items-center gap-2 text-[11px] text-slate-400">
            <input
              type="checkbox"
              checked={force}
              onChange={(e) => setForce(e.target.checked)}
              className="rounded border-slate-700 bg-slate-900"
            />
            强制覆盖冲突锁（仅在确认抢占时勾选）
          </label>

          <div className="flex justify-end gap-2 border-t border-slate-800 pt-3">
            <button
              type="button"
              onClick={onClose}
              className="rounded-lg border border-slate-700 px-4 py-2 text-slate-300 hover:bg-slate-800"
            >
              取消
            </button>
            <button
              type="submit"
              disabled={submitting}
              className="rounded-lg bg-cyan-600 px-4 py-2 font-semibold text-white hover:bg-cyan-500 disabled:opacity-50"
            >
              {submitting ? '提交中...' : '确认占坑'}
            </button>
          </div>
        </form>
      </div>
    </div>
  );
};
