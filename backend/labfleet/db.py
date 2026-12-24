from __future__ import annotations

import json
import sqlite3
import uuid
from contextlib import contextmanager
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Iterator, Optional

from .config import get_db_path
from .models import (
    AlertEvent,
    AlertSeverity,
    ExperimentWatcher,
    HostSnapshot,
    Lease,
    LeaseCheckResult,
    LeaseCreateRequest,
    LeaseMode,
    WatcherCreateRequest,
    WatcherKind,
    WatcherState,
    utc_now_iso,
)

SCHEMA_SQL = """
PRAGMA journal_mode = WAL;
PRAGMA synchronous = NORMAL;

CREATE TABLE IF NOT EXISTS snapshots (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    host TEXT NOT NULL,
    ts TEXT NOT NULL,
    status TEXT NOT NULL,
    cpu_pct REAL NOT NULL DEFAULT 0,
    mem_used_gb REAL NOT NULL DEFAULT 0,
    mem_total_gb REAL NOT NULL DEFAULT 0,
    max_disk_pct REAL NOT NULL DEFAULT 0,
    min_disk_avail_gb REAL NOT NULL DEFAULT 0,
    avg_gpu_util REAL NOT NULL DEFAULT 0,
    payload_json TEXT NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_snapshots_host_ts ON snapshots(host, ts DESC);

CREATE TABLE IF NOT EXISTS leases (
    id TEXT PRIMARY KEY,
    host TEXT NOT NULL,
    gpu_indices_json TEXT NOT NULL,
    project TEXT NOT NULL,
    mode TEXT NOT NULL,
    conversation_id TEXT,
    conversation_title TEXT,
    owner TEXT NOT NULL,
    note TEXT NOT NULL DEFAULT '',
    created_at TEXT NOT NULL,
    expires_at TEXT,
    active INTEGER NOT NULL DEFAULT 1
);

CREATE INDEX IF NOT EXISTS idx_leases_host_active ON leases(host, active);

CREATE TABLE IF NOT EXISTS watchers (
    id TEXT PRIMARY KEY,
    host TEXT NOT NULL,
    name TEXT NOT NULL,
    project TEXT NOT NULL DEFAULT '',
    kind TEXT NOT NULL,
    target TEXT NOT NULL,
    progress_regex TEXT,
    error_regex TEXT NOT NULL DEFAULT '',
    conversation_id TEXT,
    notify_on_exit INTEGER NOT NULL DEFAULT 1,
    notify_on_error INTEGER NOT NULL DEFAULT 1,
    last_state TEXT NOT NULL DEFAULT 'unknown',
    last_progress TEXT,
    last_progress_pct REAL,
    last_output_tail TEXT NOT NULL DEFAULT '',
    last_checked_at TEXT,
    created_at TEXT NOT NULL,
    active INTEGER NOT NULL DEFAULT 1
);

CREATE TABLE IF NOT EXISTS alerts (
    id TEXT PRIMARY KEY,
    host TEXT NOT NULL,
    rule TEXT NOT NULL,
    severity TEXT NOT NULL,
    title TEXT NOT NULL,
    message TEXT NOT NULL,
    created_at TEXT NOT NULL,
    acknowledged INTEGER NOT NULL DEFAULT 0,
    delivered_channels_json TEXT NOT NULL DEFAULT '[]'
);

CREATE INDEX IF NOT EXISTS idx_alerts_created ON alerts(created_at DESC);

CREATE TABLE IF NOT EXISTS alert_cooldowns (
    dedupe_key TEXT PRIMARY KEY,
    last_sent_at TEXT NOT NULL
);
"""


class LabFleetDB:
    def __init__(self, db_path: Optional[Path] = None) -> None:
        self.db_path = db_path or get_db_path()
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self._init_schema()

    @contextmanager
    def _conn(self) -> Iterator[sqlite3.Connection]:
        conn = sqlite3.connect(str(self.db_path), timeout=15.0)
        conn.row_factory = sqlite3.Row
        try:
            yield conn
            conn.commit()
        finally:
            conn.close()

    def _init_schema(self) -> None:
        with self._conn() as conn:
            conn.executescript(SCHEMA_SQL)

    # ---- Snapshots ----

    def save_snapshot(self, snap: HostSnapshot) -> None:
        max_disk_pct = max((d.used_pct for d in snap.disks), default=0.0)
        min_disk_avail = min((d.avail_gb for d in snap.disks), default=0.0)
        avg_gpu = (
            sum(g.util_pct for g in snap.gpus) / len(snap.gpus) if snap.gpus else 0.0
        )
        with self._conn() as conn:
            conn.execute(
                """
                INSERT INTO snapshots
                  (host, ts, status, cpu_pct, mem_used_gb, mem_total_gb,
                   max_disk_pct, min_disk_avail_gb, avg_gpu_util, payload_json)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    snap.host,
                    snap.ts,
                    snap.status.value,
                    snap.cpu_pct,
                    snap.mem_used_gb,
                    snap.mem_total_gb,
                    max_disk_pct,
                    min_disk_avail,
                    avg_gpu,
                    snap.model_dump_json(),
                ),
            )

    def get_latest_snapshots(self) -> dict[str, HostSnapshot]:
        with self._conn() as conn:
            rows = conn.execute(
                """
                SELECT s.host, s.payload_json
                FROM snapshots s
                INNER JOIN (
                    SELECT host, MAX(id) AS max_id FROM snapshots GROUP BY host
                ) latest ON s.id = latest.max_id
                """
            ).fetchall()
        out: dict[str, HostSnapshot] = {}
        for r in rows:
            out[r["host"]] = HostSnapshot.model_validate_json(r["payload_json"])
        return out

    def get_host_history(self, host: str, limit: int = 120) -> list[dict]:
        with self._conn() as conn:
            rows = conn.execute(
                """
                SELECT ts, status, cpu_pct, mem_used_gb, mem_total_gb,
                       max_disk_pct, min_disk_avail_gb, avg_gpu_util
                FROM snapshots
                WHERE host = ?
                ORDER BY id DESC
                LIMIT ?
                """,
                (host, limit),
            ).fetchall()
        return [dict(r) for r in reversed(rows)]

    def estimate_disk_fill_eta(self, host: str, mount: str, lookback: int = 40) -> Optional[float]:
        """Estimate hours until disk fills up based on >=10 min of steady drain."""
        with self._conn() as conn:
            rows = conn.execute(
                """
                SELECT ts, payload_json FROM snapshots
                WHERE host = ? AND status = 'online'
                ORDER BY id DESC LIMIT ?
                """,
                (host, lookback),
            ).fetchall()
        points: list[tuple[float, float]] = []
        for r in reversed(rows):
            snap = HostSnapshot.model_validate_json(r["payload_json"])
            for d in snap.disks:
                if d.mount == mount:
                    try:
                        t = datetime.fromisoformat(r["ts"]).timestamp()
                        points.append((t, d.avail_gb))
                    except ValueError:
                        pass
                    break
        if len(points) < 3:
            return None
        t0, a0 = points[0]
        t1, a1 = points[-1]
        dt_hours = (t1 - t0) / 3600.0
        # Require at least 10 minutes of window and >=1 GB net drop to avoid short-burst false ETAs
        if dt_hours < (10.0 / 60.0):
            return None
        dropped_gb = a0 - a1
        if dropped_gb < 1.0:
            return None
        drain_gb_per_hr = dropped_gb / dt_hours
        if drain_gb_per_hr <= 0.2:
            return None
        return round(max(a1, 0.0) / drain_gb_per_hr, 2)

    def prune_old_snapshots(self, retention_hours: int = 48) -> int:
        cutoff = (datetime.now(timezone.utc) - timedelta(hours=retention_hours)).isoformat(
            timespec="seconds"
        )
        with self._conn() as conn:
            cur = conn.execute("DELETE FROM snapshots WHERE ts < ?", (cutoff,))
            return cur.rowcount

    # ---- Leases ----

    def _row_to_lease(self, r: sqlite3.Row) -> Lease:
        return Lease(
            id=r["id"],
            host=r["host"],
            gpu_indices=json.loads(r["gpu_indices_json"]),
            project=r["project"],
            mode=LeaseMode(r["mode"]),
            conversation_id=r["conversation_id"],
            conversation_title=r["conversation_title"],
            owner=r["owner"],
            note=r["note"],
            created_at=r["created_at"],
            expires_at=r["expires_at"],
            active=bool(r["active"]),
        )

    def _expire_stale_leases(self, conn: sqlite3.Connection) -> None:
        now = utc_now_iso()
        conn.execute(
            "UPDATE leases SET active = 0 WHERE active = 1 AND expires_at IS NOT NULL AND expires_at <= ?",
            (now,),
        )

    def list_leases(self, host: Optional[str] = None, active_only: bool = True) -> list[Lease]:
        with self._conn() as conn:
            self._expire_stale_leases(conn)
            q = "SELECT * FROM leases WHERE 1=1"
            params: list[object] = []
            if host:
                q += " AND host = ?"
                params.append(host)
            if active_only:
                q += " AND active = 1"
            q += " ORDER BY created_at DESC"
            rows = conn.execute(q, params).fetchall()
        return [self._row_to_lease(r) for r in rows]

    def check_lease(
        self,
        host: str,
        gpu_indices: Optional[list[int]] = None,
        requester_project: Optional[str] = None,
        requester_conv: Optional[str] = None,
    ) -> LeaseCheckResult:
        req_gpus = set(gpu_indices or [])
        active = self.list_leases(host=host, active_only=True)
        if not active:
            return LeaseCheckResult(
                host=host,
                gpu_indices=sorted(req_gpus),
                allowed=True,
                severity="clear",
                reason="No active leases on this host.",
                active_leases=[],
                nvme_quiet=False,
            )

        # Filter out leases owned by the same conversation or project if explicitly matching
        conflicts: list[Lease] = []
        shared_notices: list[Lease] = []
        nvme_quiet = any(l.mode == LeaseMode.NVME_QUIET for l in active)

        for lease in active:
            same_owner_ctx = False
            if requester_conv and lease.conversation_id and lease.conversation_id == requester_conv:
                same_owner_ctx = True
            elif (
                requester_project
                and not requester_conv
                and lease.project.lower() == requester_project.lower()
            ):
                same_owner_ctx = True

            if same_owner_ctx:
                continue

            # Scope overlap check: empty gpu_indices means whole host
            lease_gpus = set(lease.gpu_indices)
            overlaps = (not lease_gpus) or (not req_gpus) or bool(lease_gpus & req_gpus)
            if not overlaps:
                continue

            if lease.mode in (LeaseMode.NVME_QUIET, LeaseMode.EXCLUSIVE):
                conflicts.append(lease)
            else:
                shared_notices.append(lease)

        if conflicts:
            top = conflicts[0]
            mode_str = "NVMe-QUIET (STRICT DO-NOT-TOUCH)" if top.mode == LeaseMode.NVME_QUIET else "EXCLUSIVE"
            reason = (
                f"BLOCKED: {host} [{top.scope_label}] is leased ({mode_str}) by project "
                f"'{top.project}'"
                + (f" — {top.note}" if top.note else "")
            )
            return LeaseCheckResult(
                host=host,
                gpu_indices=sorted(req_gpus),
                allowed=False,
                severity="blocked",
                reason=reason,
                active_leases=active,
                nvme_quiet=nvme_quiet,
            )

        if shared_notices:
            projs = ", ".join(sorted({l.project for l in shared_notices}))
            return LeaseCheckResult(
                host=host,
                gpu_indices=sorted(req_gpus),
                allowed=True,
                severity="warning",
                reason=f"Host has SHARED leases ({projs}); coordinate before heavy I/O or memory spikes.",
                active_leases=active,
                nvme_quiet=nvme_quiet,
            )

        return LeaseCheckResult(
            host=host,
            gpu_indices=sorted(req_gpus),
            allowed=True,
            severity="clear",
            reason="Requested scope does not conflict with existing leases.",
            active_leases=active,
            nvme_quiet=nvme_quiet,
        )

    def create_lease(self, req: LeaseCreateRequest) -> Lease:
        if not req.force:
            chk = self.check_lease(
                host=req.host,
                gpu_indices=req.gpu_indices,
                requester_project=req.project,
                requester_conv=req.conversation_id,
            )
            if not chk.allowed:
                raise ValueError(chk.reason)

        lease = Lease(
            id=f"lease-{uuid.uuid4().hex[:8]}",
            host=req.host,
            gpu_indices=sorted(set(req.gpu_indices)),
            project=req.project,
            mode=req.mode,
            conversation_id=req.conversation_id,
            conversation_title=req.conversation_title,
            owner=req.owner,
            note=req.note,
            created_at=utc_now_iso(),
            expires_at=req.expires_at,
            active=True,
        )
        with self._conn() as conn:
            conn.execute(
                """
                INSERT INTO leases
                  (id, host, gpu_indices_json, project, mode, conversation_id,
                   conversation_title, owner, note, created_at, expires_at, active)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 1)
                """,
                (
                    lease.id,
                    lease.host,
                    json.dumps(lease.gpu_indices),
                    lease.project,
                    lease.mode.value,
                    lease.conversation_id,
                    lease.conversation_title,
                    lease.owner,
                    lease.note,
                    lease.created_at,
                    lease.expires_at,
                ),
            )
        return lease

    def release_lease(self, lease_id: Optional[str] = None, host: Optional[str] = None) -> int:
        with self._conn() as conn:
            if lease_id:
                cur = conn.execute("UPDATE leases SET active = 0 WHERE id = ? AND active = 1", (lease_id,))
                return cur.rowcount
            if host:
                cur = conn.execute("UPDATE leases SET active = 0 WHERE host = ? AND active = 1", (host,))
                return cur.rowcount
        return 0

    def is_host_nvme_quiet(self, host: str) -> bool:
        leases = self.list_leases(host=host, active_only=True)
        return any(l.mode == LeaseMode.NVME_QUIET for l in leases)

    # ---- Watchers ----

    def _row_to_watcher(self, r: sqlite3.Row) -> ExperimentWatcher:
        return ExperimentWatcher(
            id=r["id"],
            host=r["host"],
            name=r["name"],
            project=r["project"],
            kind=WatcherKind(r["kind"]),
            target=r["target"],
            progress_regex=r["progress_regex"],
            error_regex=r["error_regex"],
            conversation_id=r["conversation_id"],
            notify_on_exit=bool(r["notify_on_exit"]),
            notify_on_error=bool(r["notify_on_error"]),
            last_state=WatcherState(r["last_state"]),
            last_progress=r["last_progress"],
            last_progress_pct=r["last_progress_pct"],
            last_output_tail=r["last_output_tail"],
            last_checked_at=r["last_checked_at"],
            created_at=r["created_at"],
            active=bool(r["active"]),
        )

    def create_watcher(self, req: WatcherCreateRequest) -> ExperimentWatcher:
        w = ExperimentWatcher(
            id=f"watch-{uuid.uuid4().hex[:8]}",
            host=req.host,
            name=req.name,
            project=req.project,
            kind=req.kind,
            target=req.target,
            progress_regex=req.progress_regex,
            error_regex=req.error_regex,
            conversation_id=req.conversation_id,
            notify_on_exit=req.notify_on_exit,
            notify_on_error=req.notify_on_error,
            created_at=utc_now_iso(),
        )
        with self._conn() as conn:
            conn.execute(
                """
                INSERT INTO watchers
                  (id, host, name, project, kind, target, progress_regex, error_regex,
                   conversation_id, notify_on_exit, notify_on_error, last_state,
                   last_progress, last_progress_pct, last_output_tail, last_checked_at,
                   created_at, active)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 1)
                """,
                (
                    w.id,
                    w.host,
                    w.name,
                    w.project,
                    w.kind.value,
                    w.target,
                    w.progress_regex,
                    w.error_regex,
                    w.conversation_id,
                    int(w.notify_on_exit),
                    int(w.notify_on_error),
                    w.last_state.value,
                    w.last_progress,
                    w.last_progress_pct,
                    w.last_output_tail,
                    w.last_checked_at,
                    w.created_at,
                ),
            )
        return w

    def list_watchers(self, host: Optional[str] = None, active_only: bool = True) -> list[ExperimentWatcher]:
        with self._conn() as conn:
            q = "SELECT * FROM watchers WHERE 1=1"
            params: list[object] = []
            if host:
                q += " AND host = ?"
                params.append(host)
            if active_only:
                q += " AND active = 1"
            q += " ORDER BY created_at DESC"
            rows = conn.execute(q, params).fetchall()
        return [self._row_to_watcher(r) for r in rows]

    def update_watcher_status(
        self,
        watcher_id: str,
        state: WatcherState,
        progress: Optional[str],
        progress_pct: Optional[float],
        tail: str,
    ) -> None:
        with self._conn() as conn:
            conn.execute(
                """
                UPDATE watchers
                SET last_state = ?, last_progress = ?, last_progress_pct = ?,
                    last_output_tail = ?, last_checked_at = ?
                WHERE id = ?
                """,
                (state.value, progress, progress_pct, tail, utc_now_iso(), watcher_id),
            )

    def delete_watcher(self, watcher_id: str) -> int:
        with self._conn() as conn:
            cur = conn.execute("UPDATE watchers SET active = 0 WHERE id = ? AND active = 1", (watcher_id,))
            return cur.rowcount

    # ---- Alerts ----

    def record_alert(self, event: AlertEvent, dedupe_prefix: Optional[str] = None) -> None:
        """Record alert, folding into an existing unacked alert for the same host+rule+target."""
        with self._conn() as conn:
            existing = None
            if dedupe_prefix:
                existing = conn.execute(
                    """
                    SELECT id FROM alerts
                    WHERE host = ? AND rule = ? AND acknowledged = 0 AND title LIKE ?
                    ORDER BY created_at DESC LIMIT 1
                    """,
                    (event.host, event.rule, f"{dedupe_prefix}%"),
                ).fetchone()
            else:
                existing = conn.execute(
                    """
                    SELECT id FROM alerts
                    WHERE host = ? AND rule = ? AND acknowledged = 0
                    ORDER BY created_at DESC LIMIT 1
                    """,
                    (event.host, event.rule),
                ).fetchone()

            if existing:
                conn.execute(
                    """
                    UPDATE alerts
                    SET severity = ?, title = ?, message = ?, created_at = ?, delivered_channels_json = ?
                    WHERE id = ?
                    """,
                    (
                        event.severity.value,
                        event.title,
                        event.message,
                        event.created_at,
                        json.dumps(event.delivered_channels),
                        existing["id"],
                    ),
                )
            else:
                conn.execute(
                    """
                    INSERT INTO alerts
                      (id, host, rule, severity, title, message, created_at, acknowledged, delivered_channels_json)
                    VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        event.id,
                        event.host,
                        event.rule,
                        event.severity.value,
                        event.title,
                        event.message,
                        event.created_at,
                        int(event.acknowledged),
                        json.dumps(event.delivered_channels),
                    ),
                )

    def auto_ack_disk_alerts(
        self,
        host: str,
        mount: str,
        used_pct: float,
        fill_eta_hours: Optional[float],
        warn_pct: float,
        crit_pct: float,
        eta_warn_hours: float,
    ) -> int:
        """Automatically acknowledge disk alerts once the mount drops back below threshold."""
        prefix = f"{host}:{mount} %"
        cleared = 0
        with self._conn() as conn:
            if used_pct < warn_pct:
                cur = conn.execute(
                    "UPDATE alerts SET acknowledged = 1 WHERE host = ? AND rule IN ('disk_warn', 'disk_crit') AND acknowledged = 0 AND title LIKE ?",
                    (host, prefix),
                )
                cleared += cur.rowcount
            elif used_pct < crit_pct:
                cur = conn.execute(
                    "UPDATE alerts SET acknowledged = 1 WHERE host = ? AND rule = 'disk_crit' AND acknowledged = 0 AND title LIKE ?",
                    (host, prefix),
                )
                cleared += cur.rowcount
            if fill_eta_hours is None or fill_eta_hours > eta_warn_hours:
                cur = conn.execute(
                    "UPDATE alerts SET acknowledged = 1 WHERE host = ? AND rule = 'disk_fill_eta' AND acknowledged = 0 AND title LIKE ?",
                    (host, prefix),
                )
                cleared += cur.rowcount
        return cleared

    def list_alerts(self, limit: int = 100, unacked_only: bool = False) -> list[AlertEvent]:
        with self._conn() as conn:
            q = "SELECT * FROM alerts"
            if unacked_only:
                q += " WHERE acknowledged = 0"
            q += " ORDER BY created_at DESC LIMIT ?"
            rows = conn.execute(q, (limit,)).fetchall()
        return [
            AlertEvent(
                id=r["id"],
                host=r["host"],
                rule=r["rule"],
                severity=AlertSeverity(r["severity"]),
                title=r["title"],
                message=r["message"],
                created_at=r["created_at"],
                acknowledged=bool(r["acknowledged"]),
                delivered_channels=json.loads(r["delivered_channels_json"]),
            )
            for r in rows
        ]

    def ack_alert(self, alert_id: Optional[str] = None) -> int:
        with self._conn() as conn:
            if alert_id:
                cur = conn.execute("UPDATE alerts SET acknowledged = 1 WHERE id = ?", (alert_id,))
                return cur.rowcount
            cur = conn.execute("UPDATE alerts SET acknowledged = 1 WHERE acknowledged = 0")
            return cur.rowcount

    def can_send_alert(self, dedupe_key: str, cooldown_minutes: int) -> bool:
        with self._conn() as conn:
            row = conn.execute(
                "SELECT last_sent_at FROM alert_cooldowns WHERE dedupe_key = ?", (dedupe_key,)
            ).fetchone()
        if not row:
            return True
        try:
            last = datetime.fromisoformat(row["last_sent_at"])
        except ValueError:
            return True
        return datetime.now(timezone.utc) - last >= timedelta(minutes=cooldown_minutes)

    def mark_alert_sent(self, dedupe_key: str) -> None:
        with self._conn() as conn:
            conn.execute(
                """
                INSERT INTO alert_cooldowns (dedupe_key, last_sent_at) VALUES (?, ?)
                ON CONFLICT(dedupe_key) DO UPDATE SET last_sent_at = excluded.last_sent_at
                """,
                (dedupe_key, utc_now_iso()),
            )
