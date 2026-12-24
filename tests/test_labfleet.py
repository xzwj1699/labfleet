from __future__ import annotations

from datetime import datetime
from pathlib import Path
from unittest.mock import AsyncMock

import pytest
from click.testing import CliRunner
from fastapi.testclient import TestClient

from labfleet.alerts import AlertEngine, is_in_quiet_hours
from labfleet.api import create_app
from labfleet.cli import main as cli_main
from labfleet.config import parse_ssh_config, save_config, sync_ssh_hosts_into_config
from labfleet.db import LabFleetDB
from labfleet.models import (
    AlertConfig,
    AlertEvent,
    AlertSeverity,
    AppConfig,
    DiskInfo,
    HostConfig,
    HostSnapshot,
    HostStatus,
    LeaseCreateRequest,
    LeaseMode,
    ProbeMode,
    WatcherState,
)
from labfleet.scheduler import FleetScheduler
from labfleet.ssh_probe import classify_ssh_error, parse_watcher_output


SAMPLE_SSH_CONFIG = """
Host bitbucket.org ssh.bitbucket.org
  HostName bitbucket.org

Host *
  ServerAliveInterval 60

Host bastion-1
  HostName 10.0.0.1

Host gpu-h100-01
  HostName 10.0.0.2
  ProxyJump bastion-1

Host nvme-node-02
  HostName 10.0.0.12
  ProxyJump bastion-1

Host lab-gpu-01
  HostName 10.0.1.10
  Port 22

Host workstation-edge
  HostName ws.example.com
  Port 39919
"""


def test_parse_ssh_config_filters_and_classifies(tmp_path: Path):
    cfg_file = tmp_path / "ssh_config"
    cfg_file.write_text(SAMPLE_SSH_CONFIG, encoding="utf-8")

    hosts = parse_ssh_config(cfg_file)
    names = [h.name for h in hosts]
    assert "bitbucket.org" not in names
    assert "*" not in names
    assert set(names) == {"bastion-1", "gpu-h100-01", "nvme-node-02", "lab-gpu-01", "workstation-edge"}

    by_name = {h.name: h for h in hosts}
    assert by_name["nvme-node-02"].proxy_jump == "bastion-1"
    assert by_name["nvme-node-02"].probe_mode == ProbeMode.MOCK
    assert by_name["gpu-h100-01"].expected_gpus == 8
    assert by_name["lab-gpu-01"].expected_gpus == 4
    assert by_name["workstation-edge"].group == "Workstations"
    assert by_name["workstation-edge"].port == 39919


def test_lease_gpu_granularity_and_nvme_quiet(tmp_path: Path):
    db = LabFleetDB(tmp_path / "test.db")

    # Claim GPUs 2,3,6,7 exclusively for Project-Alpha
    l1 = db.create_lease(
        LeaseCreateRequest(
            host="gpu-h100-01",
            gpu_indices=[2, 3, 6, 7],
            project="Project-Alpha",
            mode=LeaseMode.EXCLUSIVE,
            conversation_id="conv-alpha",
            note="4xGPU training run",
        )
    )
    assert l1.scope_label == "GPU 2,3,6,7"

    # Another project requesting GPUs 0,1 should be ALLOWED
    chk_free = db.check_lease("gpu-h100-01", gpu_indices=[0, 1], requester_project="Project-Beta", requester_conv="conv-beta")
    assert chk_free.allowed is True
    assert chk_free.severity == "clear"

    # Overlapping GPU 3 should be BLOCKED
    chk_overlap = db.check_lease("gpu-h100-01", gpu_indices=[1, 3], requester_project="Project-Beta", requester_conv="conv-beta")
    assert chk_overlap.allowed is False
    assert chk_overlap.severity == "blocked"

    # Same conversation should be ALLOWED
    chk_same = db.check_lease("gpu-h100-01", gpu_indices=[2, 3], requester_project="Project-Alpha", requester_conv="conv-alpha")
    assert chk_same.allowed is True

    # Whole-host NVMe-QUIET blocks everyone else
    db.create_lease(
        LeaseCreateRequest(
            host="nvme-node-02",
            project="Project-Alpha",
            mode=LeaseMode.NVME_QUIET,
            conversation_id="conv-alpha",
            note="Silent NVMe bench",
        )
    )
    assert db.is_host_nvme_quiet("nvme-node-02") is True
    chk_quiet = db.check_lease("nvme-node-02", requester_project="Project-Gamma", requester_conv="conv-gamma")
    assert chk_quiet.allowed is False
    assert chk_quiet.nvme_quiet is True
    assert "NVMe-QUIET" in chk_quiet.reason

    released = db.release_lease(host="nvme-node-02")
    assert released == 1
    assert db.is_host_nvme_quiet("nvme-node-02") is False


@pytest.mark.asyncio
async def test_scheduler_skips_ssh_probe_when_nvme_quiet(tmp_path: Path):
    db = LabFleetDB(tmp_path / "test.db")
    cfg = AppConfig(
        hosts=[HostConfig(name="nvme-node-02", group="Compute & NVMe", probe_mode=ProbeMode.SSH)]
    )
    db.create_lease(
        LeaseCreateRequest(
            host="nvme-node-02",
            project="Project-Alpha",
            mode=LeaseMode.NVME_QUIET,
            note="Do not disturb",
        )
    )
    ssh_mock = AsyncMock()
    sched = FleetScheduler(cfg=cfg, db=db, alert_engine=AlertEngine(db, cfg.alerts), ssh_prober=ssh_mock)

    snap = await sched.probe_one(cfg.hosts[0])
    assert snap.status == HostStatus.QUIET_PAUSED
    assert snap.nvme_quiet_active is True
    ssh_mock.probe_host.assert_not_called()


@pytest.mark.asyncio
async def test_mock_probe_never_triggers_real_external_alerts(tmp_path: Path):
    db = LabFleetDB(tmp_path / "mock_alert.db")
    calls: list[list[str]] = []
    http_calls: list[tuple[str, dict, dict]] = []

    def fake_runner(cmd: list[str]) -> tuple[int, str]:
        calls.append(cmd)
        return 0, "ok"

    def fake_http(url: str, payload: dict, headers: dict) -> tuple[int, str]:
        http_calls.append((url, payload, headers))
        return 200, "ok"

    cfg = AppConfig(
        hosts=[HostConfig(name="gpu-h100-01", group="GPU Nodes", expected_gpus=8, probe_mode=ProbeMode.MOCK)],
        alerts=AlertConfig(
            enabled=True,
            macos_enabled=True,
            slack_enabled=True,
            slack_webhook_url="https://hooks.slack.com/services/T/B/X",
            quiet_hours_start=None,
            quiet_hours_end=None,
        ),
    )
    sched = FleetScheduler(
        cfg=cfg,
        db=db,
        alert_engine=AlertEngine(db, cfg.alerts, runner=fake_runner, http_poster=fake_http),
    )
    await sched.probe_one(cfg.hosts[0])
    assert calls == []
    assert http_calls == []
    recorded = db.list_alerts()
    assert len(recorded) >= 1
    assert all("dry-run" in ch for a in recorded for ch in a.delivered_channels)


def test_ssh_error_classification_and_watcher_parsing():
    assert classify_ssh_error("Permission denied (publickey,gssapi-keyex).") == HostStatus.AUTH_ERROR
    assert classify_ssh_error("SSO ticket expired, please re-login") == HostStatus.AUTH_ERROR
    assert classify_ssh_error("ssh: connect to host 10.0.0.1 port 22: Operation timed out") == HostStatus.OFFLINE

    st, prog, pct, _ = parse_watcher_output("Round R8/12 (28M rows) QPS=2400", r"R(\d+)/(\d+)", r"Exception")
    assert st == WatcherState.RUNNING
    assert prog == "R8/12"
    assert pct == 66.7

    st_err, _, _, _ = parse_watcher_output("RuntimeError: CUDA out of memory at step 4", None, r"(CUDA out of memory|Traceback)")
    assert st_err == WatcherState.ERROR


def test_alert_engine_multichannel_and_auto_resolve(tmp_path: Path):
    db = LabFleetDB(tmp_path / "alerts.db")
    cmd_calls: list[list[str]] = []
    http_calls: list[tuple[str, dict, dict]] = []

    def fake_runner(cmd: list[str]) -> tuple[int, str]:
        cmd_calls.append(cmd)
        return 0, "ok"

    def fake_http(url: str, payload: dict, headers: dict) -> tuple[int, str]:
        http_calls.append((url, payload, headers))
        return 200, "ok"

    acfg = AlertConfig(
        enabled=True,
        macos_enabled=True,
        lark_enabled=True,
        lark_webhook_url="https://open.feishu.cn/open-apis/bot/v2/hook/test",
        slack_enabled=True,
        slack_webhook_url="https://hooks.slack.com/services/test",
        discord_enabled=True,
        discord_webhook_url="https://discord.com/api/webhooks/test",
        telegram_enabled=True,
        telegram_bot_token="123:tok",
        telegram_chat_id="999",
        webhook_enabled=True,
        webhook_url="https://ntfy.sh/test-labfleet",
        disk_warn_pct=85.0,
        disk_crit_pct=92.0,
        disk_eta_warn_hours=2.0,
        cooldown_minutes=30,
        quiet_hours_start="01:00",
        quiet_hours_end="08:30",
    )
    assert is_in_quiet_hours(acfg, datetime(2026, 12, 25, 2, 15)) is True
    assert is_in_quiet_hours(acfg, datetime(2026, 12, 25, 14, 0)) is False

    engine = AlertEngine(db=db, cfg=acfg, runner=fake_runner, http_poster=fake_http)

    # All 6 channels fire on daytime critical alert
    snap = HostSnapshot(
        host="lab-gpu-01",
        status=HostStatus.ONLINE,
        disks=[DiskInfo(mount="/", total_gb=1800, used_gb=1710, avail_gb=90, used_pct=95.0, write_mb_s=50.0, fill_eta_hours=1.5)],
    )
    fired = engine.evaluate_snapshot(snap, now_local=datetime(2026, 12, 25, 15, 0))
    assert any("lark_webhook" in e.delivered_channels for e in fired)
    assert any("slack" in e.delivered_channels for e in fired)
    assert any("discord" in e.delivered_channels for e in fired)
    assert any("telegram" in e.delivered_channels for e in fired)
    assert any("webhook" in e.delivered_channels for e in fired)
    assert len(http_calls) >= 5

    # Cooldown suppresses immediate duplicate
    assert engine.evaluate_snapshot(snap, now_local=datetime(2026, 12, 25, 15, 1)) == []

    # Quiet hours suppress WARNING pushes, still record in DB; recovery auto-acknowledges
    http_calls.clear()
    cmd_calls.clear()
    warn_snap = HostSnapshot(
        host="gpu-h100-01",
        status=HostStatus.ONLINE,
        disks=[DiskInfo(mount="/mnt/ssd1", total_gb=3580, used_gb=3150, avail_gb=430, used_pct=88.0)],
    )
    ev_warn = engine.evaluate_snapshot(warn_snap, now_local=datetime(2026, 12, 25, 3, 0))
    assert len(ev_warn) == 1
    assert ev_warn[0].delivered_channels == []
    assert http_calls == []

    clean_snap = HostSnapshot(
        host="gpu-h100-01",
        status=HostStatus.ONLINE,
        disks=[DiskInfo(mount="/mnt/ssd1", total_gb=3580, used_gb=1200, avail_gb=2380, used_pct=33.5)],
    )
    engine.evaluate_snapshot(clean_snap, now_local=datetime(2026, 12, 25, 3, 5))
    assert [a for a in db.list_alerts(unacked_only=True) if a.host == "gpu-h100-01"] == []


def test_fastapi_endpoints_and_host_removal(tmp_path: Path):
    cfg_path = tmp_path / "config.yaml"
    db_path = tmp_path / "labfleet.db"
    ssh_file = tmp_path / "ssh_cfg"
    ssh_file.write_text(SAMPLE_SSH_CONFIG, encoding="utf-8")

    save_config(
        AppConfig(
            hosts=[
                HostConfig(name="gpu-h100-01", group="GPU Nodes", expected_gpus=8, probe_mode=ProbeMode.MOCK),
                HostConfig(name="nvme-node-02", group="Compute & NVMe", probe_mode=ProbeMode.MOCK),
            ]
        ),
        cfg_path,
    )
    app = create_app(config_path=cfg_path, db_path=db_path, enable_scheduler=False)
    client = TestClient(app)

    assert client.get("/api/health").json()["ok"] is True
    assert client.post("/api/refresh").json()["polled"] == 2

    ov = client.get("/api/overview").json()
    assert ov["summary"]["total_hosts"] == 2
    assert ov["summary"]["online_hosts"] == 2
    assert ov["summary"]["total_gpus"] == 8

    # Create lease + conflict check
    r_lease = client.post(
        "/api/leases",
        json={"host": "nvme-node-02", "project": "Project-Alpha", "mode": "nvme_quiet", "note": "Silent bench"},
    )
    assert r_lease.status_code == 200
    lease_id = r_lease.json()["id"]

    assert client.post(
        "/api/leases",
        json={"host": "nvme-node-02", "project": "Project-Beta", "mode": "exclusive"},
    ).status_code == 409

    assert client.get("/api/leases/check", params={"host": "nvme-node-02", "project": "Project-Beta"}).json()["allowed"] is False

    # Switch host probe mode via PATCH
    r_patch = client.patch("/api/hosts/nvme-node-02", json={"probe_mode": "disabled"})
    assert r_patch.status_code == 200
    assert r_patch.json()["probe_mode"] == "disabled"

    # Watcher creation
    r_w = client.post(
        "/api/watchers",
        json={"host": "gpu-h100-01", "name": "Train Main", "project": "Project-Alpha", "kind": "tmux", "target": "train_main"},
    )
    assert r_w.status_code == 200
    assert r_w.json()["last_state"] == "running"

    # Manual dry-run test alert ignores quiet hours
    r_a = client.post("/api/alerts/test", json={"host": "gpu-h100-01", "dry_run": True})
    assert r_a.status_code == 200
    assert "macos(dry-run)" in r_a.json()["delivered_channels"]

    # Read-only disk scan endpoint works in mock mode
    r_scan = client.post("/api/hosts/gpu-h100-01/disk-scan", params={"mount": "/mnt/ssd1"})
    assert r_scan.status_code == 200
    assert len(r_scan.json()["entries"]) >= 3

    # Release lease & remove stale host
    assert client.delete(f"/api/leases/{lease_id}").status_code == 200
    assert client.delete("/api/hosts/nvme-node-02?ignore=true").status_code == 200

    # Syncing SSH config respects ignored_hosts
    cfg_after, added = sync_ssh_hosts_into_config(app.state.labfleet["cfg"], ssh_config_path=ssh_file)
    assert "nvme-node-02" not in [h.name for h in cfg_after.hosts]
    assert "nvme-node-02" not in added


def test_cli_claim_check_exit_codes(tmp_path: Path, monkeypatch):
    monkeypatch.setenv("LABFLEET_DATA_DIR", str(tmp_path))
    monkeypatch.delenv("ANTIGRAVITY_CONVERSATION_ID", raising=False)
    save_config(
        AppConfig(hosts=[HostConfig(name="nvme-node-02", group="Compute & NVMe", probe_mode=ProbeMode.MOCK)]),
        tmp_path / "config.yaml",
    )
    runner = CliRunner()

    assert runner.invoke(cli_main, ["claim", "nvme-node-02", "--project", "Project-Alpha", "--mode", "nvme_quiet"]).exit_code == 0
    assert runner.invoke(cli_main, ["check", "nvme-node-02", "--project", "Project-Beta", "--json"]).exit_code == 2
    assert runner.invoke(cli_main, ["check", "nvme-node-02", "--project", "Project-Alpha", "--json"]).exit_code == 0
    assert runner.invoke(cli_main, ["release", "nvme-node-02"]).exit_code == 0
    assert runner.invoke(cli_main, ["check", "nvme-node-02", "--project", "Project-Beta"]).exit_code == 0
