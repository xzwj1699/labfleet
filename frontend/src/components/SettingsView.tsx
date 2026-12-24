import React, { useEffect, useState } from 'react';
import { RefreshCw, Save } from 'lucide-react';
import { api } from '../api';
import type { AlertConfig, SettingsData } from '../types';

interface SettingsViewProps {
  onMutated: () => void;
}

export const SettingsView: React.FC<SettingsViewProps> = ({ onMutated }) => {
  const [settings, setSettings] = useState<SettingsData | null>(null);
  const [saving, setSaving] = useState(false);
  const [syncing, setSyncing] = useState(false);
  const [msg, setMsg] = useState<string | null>(null);

  useEffect(() => {
    api.getSettings().then(setSettings).catch(() => {});
  }, []);

  if (!settings) {
    return <div className="py-10 text-center text-xs text-slate-500">加载配置中...</div>;
  }

  const setAlerts = (patch: Partial<AlertConfig>) => {
    setSettings((prev) => (prev ? { ...prev, alerts: { ...prev.alerts, ...patch } } : prev));
  };

  const handleSave = async (e: React.FormEvent) => {
    e.preventDefault();
    setSaving(true);
    setMsg(null);
    try {
      const updated = await api.updateSettings(settings);
      setSettings(updated);
      setMsg('配置已保存至 ~/.labfleet/config.yaml，实时生效。');
      onMutated();
    } finally {
      setSaving(false);
    }
  };

  const handleSyncSsh = async () => {
    setSyncing(true);
    setMsg(null);
    try {
      const res = await api.syncSsh();
      setMsg(
        res.added.length > 0
          ? `已同步 ~/.ssh/config，新增 ${res.added.length} 台主机：${res.added.join(', ')}`
          : `已同步 ~/.ssh/config，无新增主机（当前共 ${res.total_hosts} 台）`
      );
      onMutated();
    } finally {
      setSyncing(false);
    }
  };

  const a = settings.alerts;

  return (
    <form onSubmit={handleSave} className="max-w-3xl space-y-6 text-xs">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div>
          <h2 className="text-base font-semibold text-white">轮询策略与多渠道告警设置</h2>
          <p className="text-xs text-slate-400">
            跳板机并发保护、macOS / 飞书（Webhook 或 <code className="text-cyan-300">lark-cli</code>）/ Slack / Discord / Telegram / 通用 Webhook。
          </p>
        </div>
        <div className="flex items-center gap-2">
          <button
            type="button"
            onClick={handleSyncSsh}
            disabled={syncing}
            className="flex items-center gap-1.5 rounded-lg border border-slate-700 bg-slate-800 px-3 py-1.5 text-slate-200 hover:bg-slate-700"
          >
            <RefreshCw className={`h-3.5 w-3.5 ${syncing ? 'animate-spin' : ''}`} />
            同步 ~/.ssh/config
          </button>
          <button
            type="submit"
            disabled={saving}
            className="flex items-center gap-1.5 rounded-lg bg-cyan-600 px-4 py-1.5 font-semibold text-white hover:bg-cyan-500"
          >
            <Save className="h-3.5 w-3.5" />
            {saving ? '保存中...' : '保存配置'}
          </button>
        </div>
      </div>

      {msg && (
        <div className="rounded-lg border border-emerald-500/35 bg-emerald-500/10 px-3 py-2 text-emerald-200">
          {msg}
        </div>
      )}

      {/* Polling & Jump-Host Protection */}
      <div className="rounded-xl border border-slate-800 bg-[#101520] p-5">
        <h3 className="mb-3 font-semibold text-slate-200">跳板机限流与自适应轮询</h3>
        <div className="grid grid-cols-2 gap-4 sm:grid-cols-4">
          <div>
            <label className="mb-1 block text-slate-400">前台活跃间隔 (s)</label>
            <input
              type="number"
              value={settings.poll_active_sec}
              onChange={(e) => setSettings({ ...settings, poll_active_sec: Number(e.target.value) })}
              className="w-full rounded-lg border border-slate-700 bg-[#090c12] px-3 py-2 font-mono text-slate-100"
            />
          </div>
          <div>
            <label className="mb-1 block text-slate-400">后台闲置间隔 (s)</label>
            <input
              type="number"
              value={settings.poll_idle_sec}
              onChange={(e) => setSettings({ ...settings, poll_idle_sec: Number(e.target.value) })}
              className="w-full rounded-lg border border-slate-700 bg-[#090c12] px-3 py-2 font-mono text-slate-100"
            />
          </div>
          <div>
            <label className="mb-1 block text-slate-400">单跳板最大并发</label>
            <input
              type="number"
              value={settings.max_concurrent_per_jump}
              onChange={(e) =>
                setSettings({ ...settings, max_concurrent_per_jump: Number(e.target.value) })
              }
              className="w-full rounded-lg border border-slate-700 bg-[#090c12] px-3 py-2 font-mono text-slate-100"
            />
          </div>
          <div>
            <label className="mb-1 block text-slate-400">SSH 超时 (s)</label>
            <input
              type="number"
              value={settings.ssh_timeout_sec}
              onChange={(e) => setSettings({ ...settings, ssh_timeout_sec: Number(e.target.value) })}
              className="w-full rounded-lg border border-slate-700 bg-[#090c12] px-3 py-2 font-mono text-slate-100"
            />
          </div>
        </div>
      </div>

      {/* Multi-Channel Notification Adapters */}
      <div className="space-y-4 rounded-xl border border-slate-800 bg-[#101520] p-5">
        <div className="flex items-center justify-between">
          <h3 className="font-semibold text-slate-200">通知渠道（多平台自由组合）</h3>
          <label className="flex items-center gap-2 text-slate-200">
            <input
              type="checkbox"
              checked={a.enabled}
              onChange={(e) => setAlerts({ enabled: e.target.checked })}
            />
            启用全局告警
          </label>
        </div>

        {/* macOS */}
        <div className="rounded-lg border border-slate-800/80 bg-[#0b0f17] p-3.5">
          <label className="flex items-center gap-2 font-medium text-slate-200">
            <input
              type="checkbox"
              checked={a.macos_enabled}
              onChange={(e) => setAlerts({ macos_enabled: e.target.checked })}
            />
            macOS 原生桌面通知（零配置）
          </label>
        </div>

        {/* Feishu / Lark */}
        <div className="space-y-3 rounded-lg border border-slate-800/80 bg-[#0b0f17] p-3.5">
          <label className="flex items-center gap-2 font-medium text-slate-200">
            <input
              type="checkbox"
              checked={a.lark_enabled}
              onChange={(e) => setAlerts({ lark_enabled: e.target.checked })}
            />
            飞书 / Lark（填 Webhook URL 优先走群机器人；留空则回退本地 lark-cli）
          </label>
          <div className="grid grid-cols-1 gap-3 sm:grid-cols-2">
            <div className="sm:col-span-2">
              <label className="mb-1 block text-slate-400">飞书自定义机器人 Webhook URL（推荐，无需 CLI）</label>
              <input
                type="text"
                value={a.lark_webhook_url || ''}
                onChange={(e) => setAlerts({ lark_webhook_url: e.target.value || null })}
                placeholder="https://open.feishu.cn/open-apis/bot/v2/hook/..."
                className="w-full rounded-lg border border-slate-700 bg-[#090c12] px-3 py-2 font-mono text-slate-100"
              />
            </div>
            <div>
              <label className="mb-1 block text-slate-400">或本地 lark-cli OpenID (--user-id)</label>
              <input
                type="text"
                value={a.lark_user_open_id || ''}
                onChange={(e) => setAlerts({ lark_user_open_id: e.target.value || null })}
                placeholder="ou_..."
                className="w-full rounded-lg border border-slate-700 bg-[#090c12] px-3 py-2 font-mono text-slate-100"
              />
            </div>
            <div>
              <label className="mb-1 block text-slate-400">或本地 lark-cli 群 ID (--chat-id)</label>
              <input
                type="text"
                value={a.lark_chat_id || ''}
                onChange={(e) => setAlerts({ lark_chat_id: e.target.value || null })}
                placeholder="oc_..."
                className="w-full rounded-lg border border-slate-700 bg-[#090c12] px-3 py-2 font-mono text-slate-100"
              />
            </div>
          </div>
        </div>

        {/* Slack & Discord */}
        <div className="grid grid-cols-1 gap-3 sm:grid-cols-2">
          <div className="space-y-2 rounded-lg border border-slate-800/80 bg-[#0b0f17] p-3.5">
            <label className="flex items-center gap-2 font-medium text-slate-200">
              <input
                type="checkbox"
                checked={a.slack_enabled}
                onChange={(e) => setAlerts({ slack_enabled: e.target.checked })}
              />
              Slack Incoming Webhook
            </label>
            <input
              type="text"
              value={a.slack_webhook_url || ''}
              onChange={(e) => setAlerts({ slack_webhook_url: e.target.value || null })}
              placeholder="https://hooks.slack.com/services/..."
              className="w-full rounded-lg border border-slate-700 bg-[#090c12] px-3 py-2 font-mono text-slate-100"
            />
          </div>
          <div className="space-y-2 rounded-lg border border-slate-800/80 bg-[#0b0f17] p-3.5">
            <label className="flex items-center gap-2 font-medium text-slate-200">
              <input
                type="checkbox"
                checked={a.discord_enabled}
                onChange={(e) => setAlerts({ discord_enabled: e.target.checked })}
              />
              Discord Webhook
            </label>
            <input
              type="text"
              value={a.discord_webhook_url || ''}
              onChange={(e) => setAlerts({ discord_webhook_url: e.target.value || null })}
              placeholder="https://discord.com/api/webhooks/..."
              className="w-full rounded-lg border border-slate-700 bg-[#090c12] px-3 py-2 font-mono text-slate-100"
            />
          </div>
        </div>

        {/* Telegram */}
        <div className="space-y-2 rounded-lg border border-slate-800/80 bg-[#0b0f17] p-3.5">
          <label className="flex items-center gap-2 font-medium text-slate-200">
            <input
              type="checkbox"
              checked={a.telegram_enabled}
              onChange={(e) => setAlerts({ telegram_enabled: e.target.checked })}
            />
            Telegram Bot API
          </label>
          <div className="grid grid-cols-1 gap-3 sm:grid-cols-2">
            <input
              type="password"
              value={a.telegram_bot_token || ''}
              onChange={(e) => setAlerts({ telegram_bot_token: e.target.value || null })}
              placeholder="Bot Token (123456:ABC-...)"
              className="w-full rounded-lg border border-slate-700 bg-[#090c12] px-3 py-2 font-mono text-slate-100"
            />
            <input
              type="text"
              value={a.telegram_chat_id || ''}
              onChange={(e) => setAlerts({ telegram_chat_id: e.target.value || null })}
              placeholder="Chat ID (e.g. 123456789)"
              className="w-full rounded-lg border border-slate-700 bg-[#090c12] px-3 py-2 font-mono text-slate-100"
            />
          </div>
        </div>

        {/* Generic JSON Webhook */}
        <div className="space-y-2 rounded-lg border border-slate-800/80 bg-[#0b0f17] p-3.5">
          <label className="flex items-center gap-2 font-medium text-slate-200">
            <input
              type="checkbox"
              checked={a.webhook_enabled}
              onChange={(e) => setAlerts({ webhook_enabled: e.target.checked })}
            />
            通用 JSON Webhook（兼容企业微信 / 钉钉 / Bark / ntfy / 自建服务）
          </label>
          <input
            type="text"
            value={a.webhook_url || ''}
            onChange={(e) => setAlerts({ webhook_url: e.target.value || null })}
            placeholder="https://ntfy.sh/my-labfleet 或自定义 POST Endpoint"
            className="w-full rounded-lg border border-slate-700 bg-[#090c12] px-3 py-2 font-mono text-slate-100"
          />
        </div>
      </div>

      {/* Thresholds & Quiet Hours */}
      <div className="space-y-4 rounded-xl border border-slate-800 bg-[#101520] p-5">
        <h3 className="font-semibold text-slate-200">告警阈值与免打扰时段</h3>
        <div className="grid grid-cols-2 gap-4 sm:grid-cols-5">
          <div>
            <label className="mb-1 block text-slate-400">磁盘警告 (%)</label>
            <input
              type="number"
              value={a.disk_warn_pct}
              onChange={(e) => setAlerts({ disk_warn_pct: Number(e.target.value) })}
              className="w-full rounded-lg border border-slate-700 bg-[#090c12] px-3 py-2 font-mono text-slate-100"
            />
          </div>
          <div>
            <label className="mb-1 block text-slate-400">磁盘危急 (%)</label>
            <input
              type="number"
              value={a.disk_crit_pct}
              onChange={(e) => setAlerts({ disk_crit_pct: Number(e.target.value) })}
              className="w-full rounded-lg border border-slate-700 bg-[#090c12] px-3 py-2 font-mono text-slate-100"
            />
          </div>
          <div>
            <label className="mb-1 block text-slate-400">写满预警 (h)</label>
            <input
              type="number"
              step="0.5"
              value={a.disk_eta_warn_hours}
              onChange={(e) => setAlerts({ disk_eta_warn_hours: Number(e.target.value) })}
              className="w-full rounded-lg border border-slate-700 bg-[#090c12] px-3 py-2 font-mono text-slate-100"
            />
          </div>
          <div>
            <label className="mb-1 block text-slate-400">冷却防抖 (min)</label>
            <input
              type="number"
              value={a.cooldown_minutes}
              onChange={(e) => setAlerts({ cooldown_minutes: Number(e.target.value) })}
              className="w-full rounded-lg border border-slate-700 bg-[#090c12] px-3 py-2 font-mono text-slate-100"
            />
          </div>
          <div>
            <label className="mb-1 block text-slate-400">GPU掉零 (min)</label>
            <input
              type="number"
              value={a.gpu_idle_drop_minutes}
              onChange={(e) => setAlerts({ gpu_idle_drop_minutes: Number(e.target.value) })}
              className="w-full rounded-lg border border-slate-700 bg-[#090c12] px-3 py-2 font-mono text-slate-100"
            />
          </div>
        </div>

        <div className="grid grid-cols-2 gap-4 sm:grid-cols-4">
          <div>
            <label className="mb-1 block text-slate-400">免打扰开始 (HH:MM)</label>
            <input
              type="text"
              value={a.quiet_hours_start || ''}
              onChange={(e) => setAlerts({ quiet_hours_start: e.target.value || null })}
              className="w-full rounded-lg border border-slate-700 bg-[#090c12] px-3 py-2 font-mono text-slate-100"
            />
          </div>
          <div>
            <label className="mb-1 block text-slate-400">免打扰结束 (HH:MM)</label>
            <input
              type="text"
              value={a.quiet_hours_end || ''}
              onChange={(e) => setAlerts({ quiet_hours_end: e.target.value || null })}
              className="w-full rounded-lg border border-slate-700 bg-[#090c12] px-3 py-2 font-mono text-slate-100"
            />
          </div>
        </div>
      </div>
    </form>
  );
};
