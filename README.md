# LabFleet

**Zero-agent multi-machine research command center, GPU/NVMe lease ledger, macOS menu bar monitor, and AI coding agent anti-collision guard.**

Built for Systems / ML / AI Infra researchers juggling multiple SSH clusters, ProxyJump bastions, GPU boxes, NVMe benchmark nodes, and parallel AI coding sessions — so you never have to tag machine names in chat titles or accidentally step on a silent NVMe benchmark again.

![LabFleet Command Center Preview](./docs/dashboard-preview.png)

---

## Key Features

- **Agentless Read-Only SSH Probing**: Zero daemons or open ports on remote servers. Parses `~/.ssh/config`, multiplexes connections via SSH `ControlMaster`, rate-limits concurrent probes per `ProxyJump` bastion, and collects CPU, RAM, per-GPU VRAM/util/temp/processes, NVMe mounts + live R/W MB/s + disk-fill ETA, active `tmux` sessions, and top processes in a single lightweight read-only shot.
- **Safe-by-Default (`MOCK` → per-host `LIVE SSH`)**: Newly discovered hosts start in `mock` mode so LabFleet never sends unsolicited traffic to busy nodes. Enable `LIVE SSH` per host when ready, and remove expired/rented hosts into `ignored_hosts` with one click (`fleet rm <host>`).
- **GPU & Whole-Host Lease Ledger + `NVMe-QUIET` Shield**:
  - Claim a whole host or specific GPU indices (`--gpus 2,3,6,7`) with `SHARED`, `EXCLUSIVE`, or `NVMe-QUIET` protection.
  - `NVMe-QUIET` blocks other agents **and** pauses LabFleet's own live SSH probes on that node for zero benchmark jitter.
  - Shared local SQLite ledger (`~/.labfleet/labfleet.db`) — CLI & agent collision checks (`fleet check`) work even when the web daemon is stopped.
- **Cross-Host `tmux` & Log Progress Watchers**: Track running experiments across machines with automatic regex progress extraction (`%` or `a/b`), live log tails, error pattern detection, and one-click `ssh -t <host> tmux attach` copy.
- **Multi-Channel Alert Engine (Auto-Resolve + Quiet Hours + Cooldown)**:
  - Alerts on disk usage thresholds, sustained disk-fill ETA, experiment exit/error, GPU drop-to-idle, and SSH auth/ticket expiration.
  - Automatically folds duplicate unacked alerts and auto-acknowledges disk alerts once space is reclaimed.
  - Pluggable channels: **macOS Native Notifications**, **Feishu / Lark** (Custom Bot Webhook or local `lark-cli`), **Slack**, **Discord**, **Telegram Bot**, and **Generic JSON Webhook** (WeCom / DingTalk / ntfy / Bark / PagerDuty).
- **Native macOS Menu Bar App (`LabFleetBar.app`)**: Lightweight Swift AppKit menu bar indicator (`● 10/10 · ⚠1`) with quick dashboard open, active lease SSH copy, alert acknowledge, and `launchd` daemon controls.
- **AI Agent Integration (`fleet-guard` Skill)**: Drop-in agent skill ([`skills/fleet-guard/SKILL.md`](./skills/fleet-guard/SKILL.md)) so parallel AI coding sessions automatically check `fleet check <host>` before touching remote servers.

---

## Architecture

```mermaid
flowchart LR
    MB["macOS Menu Bar App<br/>(Swift NSStatusBar)"] <--> API["FastAPI + Async Scheduler<br/>SQLite Lease & Metrics Store"]
    UI["Web Command Center<br/>(React + Tailwind)"] <--> API
    CLI["fleet CLI / Agent Skill<br/>(works offline via SQLite)"] <--> API
    API -->|"SSH ControlMaster + Jump Semaphore<br/>Read-only Collector (skips NVMe-QUIET)"| Jump["ProxyJump Bastions"]
    API -->|"Direct SSH"| Direct["Lab / Workstation Nodes"]
    Jump --> Cluster["GPU & NVMe Compute Nodes"]
    API --> Notify["macOS / Feishu / Slack / Discord<br/>Telegram / Generic Webhook"]
```

---

## Quick Start

### 1. Install Backend & CLI

```bash
python3 -m venv .venv
.venv/bin/pip install -e ".[dev]"

# Optional: expose `fleet` globally on PATH
ln -sf "$(pwd)/.venv/bin/fleet" "$HOME/.local/bin/fleet"
```

### 2. Build Frontend

```bash
cd frontend
npm install
npm run build
cd ..
```

### 3. Initialize & Launch

```bash
# Discover hosts from ~/.ssh/config in safe MOCK mode (add --seed-demo for sample leases)
fleet init --seed-demo

# Start the web dashboard on http://127.0.0.1:8787
fleet serve
```

### 4. macOS Menu Bar App + Background Auto-Start (`launchd`)

```bash
# Compile native Swift menu bar app (~/Applications/LabFleetBar.app) and install launchd services
bash scripts/install_launchd.sh install-all

# Check status or uninstall anytime
bash scripts/install_launchd.sh status
bash scripts/install_launchd.sh uninstall
```

---

## CLI Cheat Sheet

```bash
fleet ls                                                        # Show fleet status, leases, CPU/RAM/Disk, tmux
fleet check gpu-node-01 --gpus 0,1 --project Project-Alpha      # Anti-collision check (exits 2 if BLOCKED)
fleet claim gpu-node-01 --gpus 0,1 --project Project-Alpha      # Claim specific GPU slots exclusively
fleet quiet nvme-node-01 --project Project-Beta --note "bench"  # Claim NVMe-QUIET lock (pauses live probes)
fleet release nvme-node-01                                      # Release lease(s)
fleet mode gpu-node-01 ssh                                      # Switch host from mock -> live read-only SSH
fleet rm expired-rented-node                                    # Remove stale host & add to ignored_hosts
fleet watch gpu-node-01 --name "Train" --kind tmux --target run # Attach progress/exit watcher
fleet alerts --unacked                                          # List unacknowledged alerts
```

---

## Multi-Channel Alerts Configuration

All channels can be configured in the **Settings** tab or `~/.labfleet/config.yaml`:

| Channel | Config Fields |
| :--- | :--- |
| **macOS Notification** | `macos_enabled: true` (uses native `osascript`) |
| **Feishu / Lark** | `lark_enabled: true` + `lark_webhook_url` (recommended) or local `lark-cli` (`lark_user_open_id` / `lark_chat_id`) |
| **Slack** | `slack_enabled: true` + `slack_webhook_url` |
| **Discord** | `discord_enabled: true` + `discord_webhook_url` |
| **Telegram** | `telegram_enabled: true` + `telegram_bot_token` + `telegram_chat_id` |
| **Generic JSON Webhook** | `webhook_enabled: true` + `webhook_url` (+ optional `webhook_headers`) |

---

## Development & Tests

```bash
.venv/bin/pytest -v
cd frontend && npm run typecheck && npm run build
```

## License

MIT
