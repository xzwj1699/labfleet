from __future__ import annotations

import shutil
import subprocess
import uuid
from datetime import datetime, time as dt_time
from typing import Any, Callable, Optional

import httpx

from .db import LabFleetDB
from .models import (
    AlertConfig,
    AlertEvent,
    AlertSeverity,
    ExperimentWatcher,
    HostSnapshot,
    HostStatus,
    WatcherState,
    utc_now_iso,
)

CommandRunner = Callable[[list[str]], tuple[int, str]]
HttpPoster = Callable[[str, dict[str, Any], dict[str, str]], tuple[int, str]]


def _default_runner(cmd: list[str]) -> tuple[int, str]:
    try:
        p = subprocess.run(cmd, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, timeout=15)
        return p.returncode, p.stdout.strip()
    except Exception as exc:
        return 1, str(exc)


def _default_http_poster(url: str, payload: dict[str, Any], headers: dict[str, str]) -> tuple[int, str]:
    try:
        resp = httpx.post(url, json=payload, headers=headers, timeout=8.0)
        return resp.status_code, resp.text[:200]
    except Exception as exc:
        return 0, str(exc)


def _parse_hhmm(val: Optional[str]) -> Optional[dt_time]:
    if not val:
        return None
    try:
        hh, mm = val.strip().split(":")
        return dt_time(int(hh), int(mm))
    except Exception:
        return None


def is_in_quiet_hours(cfg: AlertConfig, now_local: Optional[datetime] = None) -> bool:
    start = _parse_hhmm(cfg.quiet_hours_start)
    end = _parse_hhmm(cfg.quiet_hours_end)
    if not start or not end:
        return False
    cur = (now_local or datetime.now()).time()
    if start <= end:
        return start <= cur < end
    # Overnight wrap-around e.g. 01:00 -> 08:30 or 23:00 -> 08:00
    return cur >= start or cur < end


class AlertEngine:
    def __init__(
        self,
        db: LabFleetDB,
        cfg: AlertConfig,
        runner: Optional[CommandRunner] = None,
        http_poster: Optional[HttpPoster] = None,
    ) -> None:
        self.db = db
        self.cfg = cfg
        self.runner = runner or _default_runner
        self.http_poster = http_poster or _default_http_poster
        self._gpu_was_busy: dict[str, bool] = {}
        self._gpu_idle_since: dict[str, datetime] = {}

    def update_config(self, cfg: AlertConfig) -> None:
        self.cfg = cfg

    def _format_plain(self, event: AlertEvent) -> str:
        sev = {"critical": "[CRITICAL]", "warning": "[WARNING]", "info": "[INFO]"}[event.severity.value]
        return f"{sev} LabFleet · {event.host}\n{event.title}\n{event.message}\n(rule: {event.rule})"

    def deliver(
        self,
        event: AlertEvent,
        dry_run: bool = False,
        now_local: Optional[datetime] = None,
        ignore_quiet_hours: bool = False,
    ) -> list[str]:
        if not self.cfg.enabled:
            return []
        if (
            not ignore_quiet_hours
            and is_in_quiet_hours(self.cfg, now_local)
            and event.severity != AlertSeverity.CRITICAL
        ):
            return []

        delivered: list[str] = []
        sev_badge = {"critical": "🔴", "warning": "🟡", "info": "🔵"}[event.severity.value]
        plain_text = self._format_plain(event)

        # 1. macOS Native Notification
        if self.cfg.macos_enabled and (dry_run or shutil.which("osascript")):
            if dry_run:
                delivered.append("macos(dry-run)")
            else:
                safe_title = event.title.replace('"', "'")
                safe_msg = event.message.replace('"', "'").replace("\n", " ")[:220]
                script = f'display notification "{safe_msg}" with title "LabFleet · {safe_title}"'
                rc, _ = self.runner(["osascript", "-e", script])
                if rc == 0:
                    delivered.append("macos")

        # 2. Feishu / Lark (supports standard Webhook URL and/or local lark-cli)
        if self.cfg.lark_enabled:
            if self.cfg.lark_webhook_url:
                if dry_run:
                    delivered.append("lark_webhook(dry-run)")
                else:
                    code, _ = self.http_poster(
                        self.cfg.lark_webhook_url,
                        {"msg_type": "text", "content": {"text": f"{sev_badge} {plain_text}"}},
                        {"Content-Type": "application/json"},
                    )
                    if 200 <= code < 300:
                        delivered.append("lark_webhook")
            elif self.cfg.lark_user_open_id or self.cfg.lark_chat_id:
                lark_bin = shutil.which("lark-cli")
                if dry_run:
                    delivered.append("lark_cli(dry-run)")
                elif lark_bin:
                    target_flags = (
                        ["--chat-id", self.cfg.lark_chat_id]
                        if self.cfg.lark_chat_id
                        else ["--user-id", self.cfg.lark_user_open_id or ""]
                    )
                    md = f"**{sev_badge} LabFleet 告警 · {event.host}**\n- **事件**: {event.title}\n- **详情**: {event.message}\n- **规则**: `{event.rule}`"
                    cmd = [
                        lark_bin,
                        "im",
                        "+messages-send",
                        "--as",
                        self.cfg.lark_as,
                        *target_flags,
                        "--markdown",
                        md,
                    ]
                    rc, _ = self.runner(cmd)
                    if rc == 0:
                        delivered.append("lark_cli")

        # 3. Slack Incoming Webhook
        if self.cfg.slack_enabled and self.cfg.slack_webhook_url:
            if dry_run:
                delivered.append("slack(dry-run)")
            else:
                code, _ = self.http_poster(
                    self.cfg.slack_webhook_url,
                    {"text": f"{sev_badge} *LabFleet · {event.host}*\n*{event.title}*\n{event.message}"},
                    {"Content-Type": "application/json"},
                )
                if 200 <= code < 300:
                    delivered.append("slack")

        # 4. Discord Webhook
        if self.cfg.discord_enabled and self.cfg.discord_webhook_url:
            if dry_run:
                delivered.append("discord(dry-run)")
            else:
                code, _ = self.http_poster(
                    self.cfg.discord_webhook_url,
                    {"content": f"{sev_badge} **LabFleet · {event.host}**\n**{event.title}**\n{event.message}"},
                    {"Content-Type": "application/json"},
                )
                if 200 <= code < 300:
                    delivered.append("discord")

        # 5. Telegram Bot API
        if self.cfg.telegram_enabled and self.cfg.telegram_bot_token and self.cfg.telegram_chat_id:
            if dry_run:
                delivered.append("telegram(dry-run)")
            else:
                tg_url = f"https://api.telegram.org/bot{self.cfg.telegram_bot_token}/sendMessage"
                code, _ = self.http_poster(
                    tg_url,
                    {
                        "chat_id": self.cfg.telegram_chat_id,
                        "text": f"{sev_badge} {plain_text}",
                    },
                    {"Content-Type": "application/json"},
                )
                if 200 <= code < 300:
                    delivered.append("telegram")

        # 6. Generic JSON Webhook (WeCom, DingTalk, ntfy, Bark, PagerDuty, custom)
        if self.cfg.webhook_enabled and self.cfg.webhook_url:
            if dry_run:
                delivered.append("webhook(dry-run)")
            else:
                headers = {"Content-Type": "application/json", **self.cfg.webhook_headers}
                payload = {
                    "source": "labfleet",
                    "text": f"{sev_badge} {plain_text}",
                    "event": event.model_dump(mode="json"),
                }
                code, _ = self.http_poster(self.cfg.webhook_url, payload, headers)
                if 200 <= code < 300:
                    delivered.append("webhook")

        return delivered

    def emit(
        self,
        host: str,
        rule: str,
        severity: AlertSeverity,
        title: str,
        message: str,
        dedupe_suffix: str = "",
        dry_run: bool = False,
        now_local: Optional[datetime] = None,
        ignore_quiet_hours: bool = False,
    ) -> Optional[AlertEvent]:
        dedupe_key = f"{host}:{rule}:{dedupe_suffix}"
        if not self.db.can_send_alert(dedupe_key, self.cfg.cooldown_minutes):
            return None

        event = AlertEvent(
            id=f"alert-{uuid.uuid4().hex[:8]}",
            host=host,
            rule=rule,
            severity=severity,
            title=title,
            message=message,
            created_at=utc_now_iso(),
        )
        event.delivered_channels = self.deliver(
            event, dry_run=dry_run, now_local=now_local, ignore_quiet_hours=ignore_quiet_hours
        )
        dedupe_prefix = f"{host}:{dedupe_suffix} " if dedupe_suffix and rule.startswith("disk_") else None
        self.db.record_alert(event, dedupe_prefix=dedupe_prefix)
        self.db.mark_alert_sent(dedupe_key)
        return event

    def evaluate_snapshot(
        self,
        snap: HostSnapshot,
        prev_snap: Optional[HostSnapshot] = None,
        dry_run: bool = False,
        now_local: Optional[datetime] = None,
    ) -> list[AlertEvent]:
        fired: list[AlertEvent] = []
        if not self.cfg.enabled:
            return fired

        # 1. Auth error / ticket expiration
        if snap.status == HostStatus.AUTH_ERROR:
            ev = self.emit(
                host=snap.host,
                rule="ssh_auth_error",
                severity=AlertSeverity.WARNING,
                title=f"{snap.host} SSH 认证/票据失效",
                message=snap.error or "请检查 SSH 密钥或刷新 SSO 票据。",
                dry_run=dry_run,
                now_local=now_local,
            )
            if ev:
                fired.append(ev)
            return fired

        # 2. Online -> Offline transition
        if snap.status == HostStatus.OFFLINE and prev_snap and prev_snap.status == HostStatus.ONLINE:
            ev = self.emit(
                host=snap.host,
                rule="host_offline",
                severity=AlertSeverity.WARNING,
                title=f"{snap.host} 失联",
                message=snap.error or "节点从在线变为不可达。",
                dry_run=dry_run,
                now_local=now_local,
            )
            if ev:
                fired.append(ev)
            return fired

        if snap.status != HostStatus.ONLINE:
            return fired

        # 3. Disk usage & fill ETA (plus auto-ack resolved disk alerts)
        for d in snap.disks:
            self.db.auto_ack_disk_alerts(
                host=snap.host,
                mount=d.mount,
                used_pct=d.used_pct,
                fill_eta_hours=d.fill_eta_hours,
                warn_pct=self.cfg.disk_warn_pct,
                crit_pct=self.cfg.disk_crit_pct,
                eta_warn_hours=self.cfg.disk_eta_warn_hours,
            )
            if d.used_pct >= self.cfg.disk_crit_pct:
                ev = self.emit(
                    host=snap.host,
                    rule="disk_crit",
                    severity=AlertSeverity.CRITICAL,
                    title=f"{snap.host}:{d.mount} 磁盘危急 ({d.used_pct:.1f}%)",
                    message=f"仅剩 {d.avail_gb:.1f} GB / {d.total_gb:.1f} GB"
                    + (f"，按当前速率预计 {d.fill_eta_hours:.1f}h 写满" if d.fill_eta_hours else ""),
                    dedupe_suffix=d.mount,
                    dry_run=dry_run,
                    now_local=now_local,
                )
                if ev:
                    fired.append(ev)
            elif d.used_pct >= self.cfg.disk_warn_pct:
                ev = self.emit(
                    host=snap.host,
                    rule="disk_warn",
                    severity=AlertSeverity.WARNING,
                    title=f"{snap.host}:{d.mount} 磁盘水位偏高 ({d.used_pct:.1f}%)",
                    message=f"剩余 {d.avail_gb:.1f} GB / {d.total_gb:.1f} GB",
                    dedupe_suffix=d.mount,
                    dry_run=dry_run,
                    now_local=now_local,
                )
                if ev:
                    fired.append(ev)

            if d.fill_eta_hours is not None and d.fill_eta_hours <= self.cfg.disk_eta_warn_hours:
                ev = self.emit(
                    host=snap.host,
                    rule="disk_fill_eta",
                    severity=AlertSeverity.CRITICAL,
                    title=f"{snap.host}:{d.mount} 预计 {d.fill_eta_hours:.1f} 小时内写满",
                    message=f"当前剩余 {d.avail_gb:.1f} GB（写入 {d.write_mb_s:.1f} MB/s），请尽快清理或迁移。",
                    dedupe_suffix=d.mount,
                    dry_run=dry_run,
                    now_local=now_local,
                )
                if ev:
                    fired.append(ev)

        # 4. GPU drop-to-idle detection
        if snap.gpus:
            max_util = max(g.util_pct for g in snap.gpus)
            now_dt = now_local or datetime.now()
            if max_util >= 40.0:
                self._gpu_was_busy[snap.host] = True
                self._gpu_idle_since.pop(snap.host, None)
            elif max_util < 5.0 and self._gpu_was_busy.get(snap.host):
                since = self._gpu_idle_since.setdefault(snap.host, now_dt)
                idle_mins = (now_dt - since).total_seconds() / 60.0
                if idle_mins >= self.cfg.gpu_idle_drop_minutes:
                    ev = self.emit(
                        host=snap.host,
                        rule="gpu_idle_drop",
                        severity=AlertSeverity.INFO,
                        title=f"{snap.host} GPU 已空转 {int(idle_mins)} 分钟",
                        message="GPU 利用率从高负载跌回 <5%，实验可能已结束或卡住。",
                        dry_run=dry_run,
                        now_local=now_local,
                    )
                    if ev:
                        fired.append(ev)
                    self._gpu_was_busy[snap.host] = False
                    self._gpu_idle_since.pop(snap.host, None)

        return fired

    def evaluate_watcher(
        self,
        watcher: ExperimentWatcher,
        prev_state: WatcherState,
        new_state: WatcherState,
        tail: str,
        dry_run: bool = False,
        now_local: Optional[datetime] = None,
    ) -> list[AlertEvent]:
        fired: list[AlertEvent] = []
        if not self.cfg.enabled:
            return fired

        if watcher.notify_on_error and new_state == WatcherState.ERROR and prev_state != WatcherState.ERROR:
            last_line = tail.strip().splitlines()[-1] if tail.strip() else "命中错误关键词"
            ev = self.emit(
                host=watcher.host,
                rule="watcher_error",
                severity=AlertSeverity.CRITICAL,
                title=f"实验异常 · {watcher.name}",
                message=f"[{watcher.host}] {watcher.kind.value}:{watcher.target} 检测到报错：{last_line[:160]}",
                dedupe_suffix=watcher.id,
                dry_run=dry_run,
                now_local=now_local,
            )
            if ev:
                fired.append(ev)

        if watcher.notify_on_exit and prev_state == WatcherState.RUNNING and new_state == WatcherState.MISSING:
            ev = self.emit(
                host=watcher.host,
                rule="watcher_exit",
                severity=AlertSeverity.INFO,
                title=f"实验已退出/结束 · {watcher.name}",
                message=f"[{watcher.host}] 监控目标 {watcher.kind.value}:{watcher.target} 已不存在，请检查结果。",
                dedupe_suffix=watcher.id,
                dry_run=dry_run,
                now_local=now_local,
            )
            if ev:
                fired.append(ev)

        return fired
