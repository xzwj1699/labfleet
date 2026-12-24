import React from 'react';
import { Lock, MessageSquare, Plus, ShieldAlert, Trash2 } from 'lucide-react';
import { api } from '../api';
import type { HostItem, Lease } from '../types';

interface LeasesViewProps {
  hosts: HostItem[];
  onOpenClaim: (host?: string) => void;
  onMutated: () => void;
}

export const LeasesView: React.FC<LeasesViewProps> = ({ hosts, onOpenClaim, onMutated }) => {
  const allLeases: Lease[] = hosts.flatMap((h) => h.leases);

  const handleRelease = async (id: string) => {
    await api.releaseLease(id);
    onMutated();
  };

  return (
    <div className="space-y-4">
      <div className="flex items-center justify-between">
        <div>
          <h2 className="text-base font-semibold text-white">全局机器占坑账本（取代标题记账法）</h2>
          <p className="text-xs text-slate-400">
            与 CLI <code className="text-cyan-300">fleet check &lt;host&gt;</code> 及全局防踩踏 Skill 实时共享同一份 SQLite 锁表。
          </p>
        </div>
        <button
          type="button"
          onClick={() => onOpenClaim()}
          className="flex items-center gap-1.5 rounded-lg bg-cyan-600 px-3 py-1.5 text-xs font-semibold text-white hover:bg-cyan-500"
        >
          <Plus className="h-3.5 w-3.5" /> 新增占坑
        </button>
      </div>

      <div className="overflow-hidden rounded-xl border border-slate-800 bg-[#101520]">
        <table className="w-full text-left text-xs">
          <thead className="border-b border-slate-800 bg-[#131a27] text-[11px] text-slate-400">
            <tr>
              <th className="px-4 py-3">机器</th>
              <th className="px-4 py-3">范围</th>
              <th className="px-4 py-3">项目</th>
              <th className="px-4 py-3">隔离模式</th>
              <th className="px-4 py-3">关联 Antigravity 会话</th>
              <th className="px-4 py-3">备注</th>
              <th className="px-4 py-3 text-right">操作</th>
            </tr>
          </thead>
          <tbody className="divide-y divide-slate-800/70">
            {allLeases.length === 0 ? (
              <tr>
                <td colSpan={7} className="px-4 py-8 text-center text-slate-500">
                  当前没有任何机器占坑记录，全部机器空闲。
                </td>
              </tr>
            ) : (
              allLeases.map((l) => (
                <tr key={l.id} className="hover:bg-slate-800/25">
                  <td className="px-4 py-3 font-mono font-semibold text-cyan-300">{l.host}</td>
                  <td className="px-4 py-3 font-mono text-slate-300">
                    {l.gpu_indices.length === 0 ? 'HOST' : `GPU ${l.gpu_indices.join(',')}`}
                  </td>
                  <td className="px-4 py-3 font-semibold text-white">{l.project}</td>
                  <td className="whitespace-nowrap px-4 py-3">
                    <span
                      className={`inline-flex items-center gap-1 whitespace-nowrap rounded px-2 py-0.5 font-mono text-[10px] font-semibold ${
                        l.mode === 'nvme_quiet'
                          ? 'bg-rose-500/15 text-rose-300 ring-1 ring-rose-500/35'
                          : l.mode === 'exclusive'
                          ? 'bg-amber-500/15 text-amber-300 ring-1 ring-amber-500/35'
                          : 'bg-cyan-500/15 text-cyan-300 ring-1 ring-cyan-500/30'
                      }`}
                    >
                      {l.mode === 'nvme_quiet' ? (
                        <ShieldAlert className="h-3 w-3" />
                      ) : (
                        <Lock className="h-3 w-3" />
                      )}
                      {l.mode === 'nvme_quiet' ? 'NVMe-QUIET' : l.mode.toUpperCase()}
                    </span>
                  </td>
                  <td className="max-w-[220px] truncate px-4 py-3 text-slate-300">
                    {l.conversation_title || l.conversation_id ? (
                      <span className="flex items-center gap-1.5">
                        <MessageSquare className="h-3 w-3 shrink-0 text-cyan-400" />
                        <span className="truncate">{l.conversation_title || l.conversation_id}</span>
                      </span>
                    ) : (
                      <span className="text-slate-500">—</span>
                    )}
                  </td>
                  <td className="max-w-[260px] truncate px-4 py-3 text-slate-400" title={l.note}>
                    {l.note || '—'}
                  </td>
                  <td className="whitespace-nowrap px-4 py-3 text-right">
                    <button
                      type="button"
                      onClick={() => handleRelease(l.id)}
                      className="inline-flex items-center gap-1 whitespace-nowrap rounded border border-slate-700 px-2.5 py-1 text-[11px] text-slate-300 hover:border-rose-500/50 hover:text-rose-300"
                    >
                      <Trash2 className="h-3 w-3" /> 释放
                    </button>
                  </td>
                </tr>
              ))
            )}
          </tbody>
        </table>
      </div>
    </div>
  );
};
