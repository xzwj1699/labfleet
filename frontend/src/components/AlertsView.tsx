import React, { useEffect, useState } from 'react';
import { Bell, CheckCheck, FlaskConical, ShieldAlert } from 'lucide-react';
import { api } from '../api';
import type { AlertEvent } from '../types';

interface AlertsViewProps {
  onMutated: () => void;
}

export const AlertsView: React.FC<AlertsViewProps> = ({ onMutated }) => {
  const [alerts, setAlerts] = useState<AlertEvent[]>([]);
  const [loading, setLoading] = useState(true);
  const [testing, setTesting] = useState(false);

  const load = async () => {
    setLoading(true);
    try {
      setAlerts(await api.getAlerts());
    } finally {
      setLoading(false);
    }
  };

  useEffect(() => {
    load();
  }, []);

  const handleAckAll = async () => {
    await api.ackAlerts();
    await load();
    onMutated();
  };

  const handleDryTest = async () => {
    setTesting(true);
    try {
      await api.testAlert('nvme-node-01', true);
      await load();
      onMutated();
    } finally {
      setTesting(false);
    }
  };

  return (
    <div className="space-y-4">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div>
          <h2 className="text-base font-semibold text-white">主动告警与事件记录</h2>
          <p className="text-xs text-slate-400">
            覆盖磁盘高水位、写满倒计时 ETA、实验异常/退出、GPU 长时间掉零、SSH 票据失效（带冷却防抖与免打扰时段）。
          </p>
        </div>
        <div className="flex items-center gap-2">
          <button
            type="button"
            onClick={handleDryTest}
            disabled={testing}
            className="flex items-center gap-1.5 rounded-lg border border-slate-700 bg-slate-800/80 px-3 py-1.5 text-xs text-slate-200 hover:bg-slate-700"
          >
            <FlaskConical className="h-3.5 w-3.5 text-cyan-400" />
            模拟测试告警 (Dry-Run)
          </button>
          <button
            type="button"
            onClick={handleAckAll}
            className="flex items-center gap-1.5 rounded-lg bg-cyan-600 px-3 py-1.5 text-xs font-semibold text-white hover:bg-cyan-500"
          >
            <CheckCheck className="h-3.5 w-3.5" /> 全部标为已读
          </button>
        </div>
      </div>

      {loading ? (
        <div className="py-10 text-center text-xs text-slate-500">加载告警历史中...</div>
      ) : alerts.length === 0 ? (
        <div className="rounded-xl border border-dashed border-slate-800 p-10 text-center text-sm text-slate-400">
          暂无告警事件，集群运行平稳。
        </div>
      ) : (
        <div className="space-y-2.5">
          {alerts.map((a) => {
            const sevCls =
              a.severity === 'critical'
                ? 'border-rose-500/40 bg-rose-500/10'
                : a.severity === 'warning'
                ? 'border-amber-500/35 bg-amber-500/10'
                : 'border-cyan-500/30 bg-cyan-500/10';
            return (
              <div
                key={a.id}
                className={`flex items-start justify-between gap-4 rounded-xl border p-4 text-xs transition ${
                  a.acknowledged ? 'border-slate-800 bg-[#0d121b] opacity-70' : sevCls
                }`}
              >
                <div className="space-y-1">
                  <div className="flex flex-wrap items-center gap-2">
                    {a.severity === 'critical' ? (
                      <ShieldAlert className="h-4 w-4 text-rose-400" />
                    ) : (
                      <Bell className="h-4 w-4 text-amber-300" />
                    )}
                    <span className="font-semibold text-white">{a.title}</span>
                    <span className="rounded bg-black/30 px-1.5 py-0.5 font-mono text-[10px] text-cyan-300">
                      {a.host}
                    </span>
                    <span className="rounded bg-black/30 px-1.5 py-0.5 font-mono text-[10px] text-slate-400">
                      {a.rule}
                    </span>
                  </div>
                  <p className="text-slate-300">{a.message}</p>
                  <div className="flex items-center gap-3 font-mono text-[10px] text-slate-500">
                    <span>{new Date(a.created_at).toLocaleString('zh-CN')}</span>
                    {a.delivered_channels.length > 0 && (
                      <span>已推送: {a.delivered_channels.join(', ')}</span>
                    )}
                  </div>
                </div>
                {!a.acknowledged && (
                  <button
                    type="button"
                    onClick={async () => {
                      await api.ackAlerts(a.id);
                      await load();
                      onMutated();
                    }}
                    className="shrink-0 rounded-md border border-slate-700 bg-slate-900/80 px-2.5 py-1 text-[11px] text-slate-200 hover:bg-slate-800"
                  >
                    已读
                  </button>
                )}
              </div>
            );
          })}
        </div>
      )}
    </div>
  );
};
