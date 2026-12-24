from __future__ import annotations

import os
import re
from pathlib import Path
from typing import Optional

import yaml

from .models import AlertConfig, AppConfig, HostConfig, ProbeMode

DEFAULT_DATA_DIR = Path.home() / ".labfleet"
DEFAULT_CONFIG_PATH = DEFAULT_DATA_DIR / "config.yaml"
DEFAULT_DB_PATH = DEFAULT_DATA_DIR / "labfleet.db"
DEFAULT_CONV_CACHE_PATH = DEFAULT_DATA_DIR / "conversations_cache.json"
DEFAULT_CONTROL_DIR = DEFAULT_DATA_DIR / "ssh_mux"

SKIP_HOST_PATTERNS = (
    "*",
    "bitbucket.org",
    "github.com",
    "gitlab.com",
    "ssh.bitbucket.org",
)


def classify_host_group(host: str, proxy_jump: Optional[str] = None) -> str:
    h = host.lower()
    if any(k in h for k in ("gpu", "h100", "h200", "h20", "a100", "4090", "5090", "rtx")):
        return "GPU Nodes"
    if any(k in h for k in ("nvme", "amx", "storage", "inner")):
        return f"Compute ({proxy_jump})" if proxy_jump else "Compute & NVMe"
    if any(k in h for k in ("workstation", "desktop", "edge", "mini")):
        return "Workstations"
    if proxy_jump:
        return f"Cluster ({proxy_jump})"
    return "Other Nodes"


def infer_expected_gpus(host: str) -> int:
    h = host.lower()
    if any(k in h for k in ("h100", "h200", "h20", "a100")):
        return 8
    if "gpu" in h:
        return 4
    if any(k in h for k in ("4090", "5090", "rtx")):
        return 1
    return 0


def parse_ssh_config(ssh_config_path: Optional[Path] = None) -> list[HostConfig]:
    """Parse ~/.ssh/config into deduplicated HostConfig entries, filtering git/wildcard hosts."""
    path = ssh_config_path or (Path.home() / ".ssh" / "config")
    if not path.is_file():
        return []

    raw_blocks: list[tuple[list[str], dict[str, str]]] = []
    cur_aliases: list[str] = []
    cur_opts: dict[str, str] = {}

    for line in path.read_text(errors="replace").splitlines():
        s = line.strip()
        if not s or s.startswith("#"):
            continue
        m = re.match(r"^Host\s+(.+)$", s, re.I)
        if m:
            if cur_aliases:
                raw_blocks.append((cur_aliases, cur_opts))
            cur_aliases = m.group(1).split()
            cur_opts = {}
            continue
        if not cur_aliases:
            continue
        parts = re.split(r"[\s=]+", s, maxsplit=1)
        if len(parts) == 2:
            k, v = parts[0].lower(), parts[1].strip()
            if k not in cur_opts:
                cur_opts[k] = v

    if cur_aliases:
        raw_blocks.append((cur_aliases, cur_opts))

    seen: set[str] = set()
    hosts: list[HostConfig] = []

    for aliases, opts in raw_blocks:
        for alias in aliases:
            if any(ch in alias for ch in ("*", "?", "!")):
                continue
            if alias.lower() in SKIP_HOST_PATTERNS:
                continue
            if alias in seen:
                continue
            seen.add(alias)

            proxy_jump = opts.get("proxyjump")
            port: Optional[int] = None
            if "port" in opts:
                try:
                    port = int(opts["port"])
                except ValueError:
                    port = None

            group = classify_host_group(alias, proxy_jump)
            expected_gpus = infer_expected_gpus(alias)
            tags: list[str] = []
            if expected_gpus > 0:
                tags.append("gpu")
            if any(k in alias.lower() for k in ("nvme", "amx")):
                tags.append("nvme")
            if proxy_jump:
                tags.append(f"jump:{proxy_jump}")

            hosts.append(
                HostConfig(
                    name=alias,
                    group=group,
                    proxy_jump=proxy_jump,
                    port=port,
                    probe_mode=ProbeMode.MOCK,  # Safe default: never touch live hosts until opted in
                    expected_gpus=expected_gpus,
                    tags=tags,
                )
            )

    def sort_key(hc: HostConfig) -> tuple[str, list[object]]:
        parts = [int(p) if p.isdigit() else p.lower() for p in re.split(r"(\d+)", hc.name)]
        return (hc.group.lower(), parts)

    hosts.sort(key=sort_key)
    return hosts


def detect_default_lark_open_id() -> Optional[str]:
    env_id = os.environ.get("LABFLEET_LARK_OPEN_ID")
    return env_id or None


def get_data_dir() -> Path:
    env_dir = os.environ.get("LABFLEET_DATA_DIR")
    return Path(env_dir).expanduser() if env_dir else DEFAULT_DATA_DIR


def get_config_path() -> Path:
    return get_data_dir() / "config.yaml"


def get_db_path() -> Path:
    return get_data_dir() / "labfleet.db"


def load_config(config_path: Optional[Path] = None, auto_init: bool = True) -> AppConfig:
    path = config_path or get_config_path()
    if path.is_file():
        data = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
        return AppConfig.model_validate(data)

    hosts = parse_ssh_config()
    cfg = AppConfig(
        hosts=hosts,
        alerts=AlertConfig(lark_user_open_id=detect_default_lark_open_id()),
    )
    if auto_init:
        save_config(cfg, path)
    return cfg


def save_config(cfg: AppConfig, config_path: Optional[Path] = None) -> Path:
    path = config_path or get_config_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    payload = cfg.model_dump(mode="json")
    path.write_text(
        yaml.safe_dump(payload, sort_keys=False, allow_unicode=True),
        encoding="utf-8",
    )
    return path


def sync_ssh_hosts_into_config(
    cfg: AppConfig, ssh_config_path: Optional[Path] = None
) -> tuple[AppConfig, list[str]]:
    """Merge newly discovered SSH hosts into existing config without overwriting user overrides."""
    discovered = parse_ssh_config(ssh_config_path)
    existing_names = {h.name for h in cfg.hosts}
    ignored = set(cfg.ignored_hosts)
    added: list[str] = []
    for hc in discovered:
        if hc.name not in existing_names and hc.name not in ignored:
            cfg.hosts.append(hc)
            added.append(hc.name)
    return cfg, added
