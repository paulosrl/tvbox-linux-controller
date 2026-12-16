# TV Box Linux Controller

**Language:** 🇺🇸 English | [🇧🇷 Português (Brasil)](README.pt-BR.md)

Turn an always-on low-power ARM64 TV Box running Debian Linux into a local network power & status controller for your machines — supporting **Wake-on-LAN (power on)**, **SSH (shutdown / reboot)**, and **TCP/SSH status checks** via **Telegram** and **Amazon Alexa (AWS Lambda + SQS)**, plus a **LAN-only Web Admin & Telemetry Dashboard**.

> **Strict project scope:** The controller only manages power and online/offline status of authorized hosts (`desktop`, `server`). It never accesses, lists, or inspects applications, files, or databases inside those hosts. The only database in the architecture is a local SQLite file on the `controller`.

---

## Architecture

![Rede Bento — TV Box Linux Controller Architecture](images/architecture-diagram.jpg)

```text
[Voice Device (Classic Alexa)] ──► [Alexa Custom Skill] ──► [AWS Lambda (Python 3.13)]
                                                                 │
            ┌── Status check (HTTPS + 256-bit Bearer) ───────────┤
            │                                                    └── Power On / Off (HMAC-SHA256 + Verbal Confirm)
            ▼                                                                       ▼
  [Tailscale Funnel :443]                                                [AWS SQS Standard Queue]
            │                                                                       │
            ▼                                                                       ▼ (systemd timer)
  [Status API 127.0.0.1:8765]                                            [SQS Consumer + SQLite]
            └────────────────────────► [ controller · Debian 13 ] ◄─────────────────┘
                                          ▲            │        │
      [Telegram Bot (mobile)] ────────────┘            │        ├──► [ desktop · 192.0.2.20 ] (WOL / SSH)
      [LAN Admin UI :8780] ◄── (LAN only, read-only)   │        └──► [ server  · 192.0.2.30 ] (WOL / SSH)
```

---

## Hardware & Environment (Reference Specification)

| Role | Specification / OS | Example LAN IP | Example MAC |
| :--- | :--- | :--- | :--- |
| `controller` | ARM64 Amlogic S905X4, 2 GB RAM, 16 GB eMMC, 100 Mbps Ethernet · Debian 13 (Trixie) | `192.0.2.10` | `00:00:5E:00:53:10` |
| `desktop` | Windows 11 Pro + OpenSSH Server (WOL enabled in BIOS & NIC) | `192.0.2.20` | `00:00:5E:00:53:20` |
| `server` | Linux (Ubuntu/Mint base) + OpenSSH + restricted `sudoers.d` | `192.0.2.30` | `00:00:5E:00:53:30` |
| `mobile` | Smartphone with Telegram & Tailscale client | — | — |

*(All IPs and MACs in this repository follow RFC 5737 / RFC 7042 documentation ranges.)*

---

## Key Features

- **Wake-on-LAN & SSH Power Control:** Power on (`wakeonlan`), gracefully reboot/shutdown over dedicated ED25519 SSH keys with restricted firewall rules (`desktop`) and `NOPASSWD` limited strictly to `/usr/sbin/reboot` and `/usr/sbin/poweroff` (`server`).
- **Alexa Voice Integration (AWS Lambda + SQS):**
  - Real-time status query via HTTPS (Tailscale Funnel → local hardened status API with 256-bit Bearer token, rate limiting, and 5 s socket timeout).
  - Signed power commands (`HMAC-SHA256`, 60-second expiration window, SQLite UUID deduplication, mandatory signed verbal confirmation for shutdown).
  - Least-privilege IAM: Lambda only has `sqs:SendMessage`; the controller IAM user only has `ReceiveMessage`, `DeleteMessage`, and `GetQueueAttributes`.
- **Telegram Bot Control:** Independent remote interface with authorized chat ID check and confirmation prompts for destructive actions.
- **LAN-Only Web Admin & Telemetry Dashboard (`src/admin-panel/`):**
  - Pure Python 3 standard library (zero external dependencies, ~15 MiB RAM).
  - Read-only HTTP (`POST`/`PUT`/`DELETE` return `405`), bound exclusively to the LAN interface (unreachable from Tailscale and never exposed on Tailscale Funnel).
  - Live CPU, SoC/DDR temperature, RAM, eMMC, 15-minute in-memory SVG charts (zero eMMC wear), OS start milestone, systemd service health, SSH access logs, SQLite command history, and `journalctl` viewer.

---

## Screenshots & Hardware

### Matrix 3D Tunnel Timeline Video (44s HD · MP4)
▶ **[Watch / Download `media/rede-bento-timeline-matrix.mp4`](media/rede-bento-timeline-matrix.mp4)** *(1280×720, 30fps, synthesized Matrix soundtrack, 100% sanitized)*

### Matrix ASCII Entry Screen (Homage to Saint Benedict · *Rede Bento*)
![Animated Matrix pure-ASCII entry screen featuring Saint Benedict (Crux Sacra Sit Mihi Lux)](images/matrix-ascii-splash.jpg)

### Interactive SSH Login MOTD (Matrix Pure-ASCII · *Rede Bento*)
![SSH interactive Matrix pure-ASCII MOTD banner featuring Saint Benedict](images/ssh-matrix-motd.jpg)

### LAN-Only Admin & Telemetry Dashboard (3 Themes: Matrix · Dark · Light)
![LAN-only admin dashboard - Matrix theme](images/dashboard-matrix.jpg)

![LAN-only admin dashboard - Dark theme](images/dashboard-dark.jpg)

![LAN-only admin dashboard - Light theme](images/dashboard-light.jpg)

### Telegram Bot Interface (Mobile Remote Control)
<img src="images/telegram-bot.jpg" alt="Telegram bot remote control interface" width="320">

### Controller Hardware
![ARM64 TV Box Controller hardware (2 GB RAM, 16 GB eMMC, Ethernet & UPDATE/RESET pins)](images/controller-hardware.jpg)

*(All screenshots and photos are sanitized with RFC 5737 / RFC 7042 documentation IPs/MACs and redacted labels — zero real network data exposed. See [`images/README.md`](images/README.md).)*

---

## Repository Structure (Complete Codebase)

- `src/controller-scripts/` — Wake-on-LAN and SSH control scripts (`wake-desktop.sh`, `desktop-control.sh`, `wake-server.sh`, `status-server.sh`, `reboot-server.sh`, `shutdown-server.sh`)
- `src/telegram-bot/` — Standalone Python 3 stdlib Telegram bot (`bot.py`) with authorized user ID and inline confirmations
- `src/alexa-status-api/` — Hardened local HTTP status API (`server.py`, Bearer 256-bit, rate limit, 5 s timeout)
- `src/alexa-sqs/` — Signed SQS command consumer, HMAC-SHA256 verifier, and SQLite state machine (`consumer.py`, `autorizacao.py`, `controle.py`, `controle_real.py`, `estados.py`)
- `src/aws/` — AWS Lambda Python 3.13 handler (`lambda_function.py`) and Alexa Custom Skill model (`interaction-model.json`)
- `src/admin-panel/` — Full LAN-only read-only Web Admin & Telemetry UI (`server.py` + `index.html` with Matrix pure-ASCII Saint Benedict entry screen, 3 themes, SVG charts, SSH/SQLite/journalctl/network tabs)
- `src/ssh-motd/` — Matrix pure-ASCII Saint Benedict interactive SSH welcome (`sao-bento-matrix.ascii` + `00-rede-bento-sao-bento`)
- `config/` — `.example` templates for permissions, `.env`, AWS credentials, IAM least-privilege policies, SSH banner drop-in, and all `systemd` units
- `scripts/audit-public.py` — Automated pre-push secret and private-IP scanner

---

## Quick Start

1. **Prepare the `controller`:** Flash Debian 13 to eMMC (see credits below), configure static DHCP reservations, install `wakeonlan`, `curl`, and `tailscale`.
2. **Configure target hosts:**
   - Enable Wake-on-LAN in BIOS (`ErP Ready = Disabled`, `Power On By PCI-E = Enabled`) and OS.
   - Install dedicated SSH keys from `controller` to `desktop` and `server`.
   - Restrict `server` sudoers to `/usr/sbin/reboot, /usr/sbin/poweroff`.
3. **Copy example configs & customize:**
   - Review `config/*.example` and `config/systemd/*.example` before installing only those needed. Do not overwrite existing services or credentials; replace placeholders and generate fresh 256-bit secrets when setting up a new installation (`python3 -c "import secrets; print(secrets.token_hex(32))"`).
4. **Deploy services on `controller`:**
   - Status API (`src/alexa-status-api/server.py`) + `tailscale funnel --bg 8765`
   - SQS Consumer (`src/alexa-sqs/`) + systemd timer and boot monitor
   - LAN Admin Dashboard (`src/admin-panel/`)
5. **Configure AWS & Alexa Skill:** See [`docs/setup-guide.md`](docs/setup-guide.md) and [`src/aws/README.md`](src/aws/README.md).
6. **Run pre-push privacy audit:**
   ```bash
   python3 scripts/audit-public.py
   ```

---

## Prepare my computer

### Isolated demo

Run `python3 demo/demo.py` (Windows: `python demo\demo.py`) and open the
local file URL printed in the terminal, or open `demo/index.html` directly.
No server or network connection is needed. Choose a synthetic machine and
simulate success or timeout; the Telegram toast is a visual preview
only. The standalone demo provides light, dark and Matrix themes, with all state
in memory. The demo reads no production database, configuration or credentials,
and makes no AWS, Alexa, Telegram, SSH, Wake-on-LAN or external API calls.
It does not use or enable the deployment installer.

Run its offline checks with `python3 -B -m unittest discover -s demo` and
`node --test demo/test_simulation.js` (the latter requires Node.js).

Real Alexa power-on requests are tracked in SQLite: received, WOL sent, host reachable, and ready. The LAN panel refreshes the timeline using its selected theme. An already-online host skips WOL; failures and timeouts are separate. Simulated commands are not tracked. The repository's standalone bot also includes tracking, but integration with a different deployed bot must be reviewed separately.

The supplied Debian deployment uses `/opt/alexa-sqs`, `/var/lib/alexa-sqs/comandos.db`, `/etc/alexa-status-api/token`, and `/opt/rede-bento-admin` (`rede-bento-admin.service`). Its existing bot is `/usr/local/bin/ligapc-bot.py` (`ligapc-bot.service`), with `TOKEN` in `/etc/ligapc.env`; its handlers authorize senders against `DONO`. Do not replace that bot or its service with the repository's standalone examples or commit its real owner ID. The repository bot and its environment example use a different configuration and are not a drop-in replacement.

Review the examples against the installed units before deployment. `config/systemd/alexa-sqs-prepare-computer.conf.example` is an optional SQS drop-in; `boot-monitor.service.example` is a separate service, not a replacement for the existing bot or SQS service. The monitor runs as a dedicated `boot-monitor` account and needs no Telegram credentials. `BOOT_TIMEOUT_SECONDS` defaults to 180. `BOOT_TELEGRAM_ENABLED` defaults to `false`; even if set to `true`, delivery remains blocked and a warning is logged until a verified recipient integration is implemented. Terminal attempts are marked `disabled` or `blocked_unverified`, not sent, and are not automatically replayed. Older `notified_at` values cannot distinguish a send from a previous skip and are marked `legacy_unknown`.

Before any operator-approved deployment, quiesce existing SQLite writers and the old monitor during migration, back up SQLite using a consistent SQLite backup, inspect the existing directory and file ownership, ACL masks and journal mode, and review access to the database, sidecars and status token. The monitor account needs directory traversal, database and journal read/write access, and status-token read access; it only needs read/traverse access to root-owned application directories. SQLite permissions grant access to the entire database, not just boot records. Do not recursively change ownership or blindly widen ACLs. Preserve and review existing ACLs for rollback, account for journal/WAL creation and token rotation, and verify access under the service account before starting it. No permission changes are made by this repository.

For a future notification integration, [Telegram's bot documentation](https://core.telegram.org/bots/faq#what-messages-will-my-bot-get) says bots receive messages from private chats. An authorized private interaction could provide a candidate chat, but `DONO` is a sender authorization check, not proof of a sendable destination. Any future design must verify the sender and private chat separately, obtain explicit consent, protect and revoke the stored destination, handle delivery failures, and use the existing bot's update consumer. Do not send test messages or enable delivery without separate authorization and verification.

“Ready” means the authenticated status API confirms SSH is reachable, not that applications have finished starting. The monitor resumes pending attempts after a restart; an expired attempt becomes a timeout. Existing bot messages and SQS command completion remain separate.

---

## Important Lessons Learned

- **Alexa+ (Early Access) incompatibility:** Custom skills may work in the Developer Console Simulator while failing silently on physical Echo devices running *Alexa+ Early Access*. Switching the Echo device back to **Classic Alexa** resolved 100% of voice commands. Always test on physical hardware.
- **Systemd hardening vs. SSH keys:** `ProtectHome=true` blocks reading keys under `/root/.ssh`. Use a systemd drop-in with `ProtectHome=read-only` on the SQS consumer unit.
- **Windows forced shutdown:** `shutdown.exe /f` closes open programs without saving. Review whether `/f` matches your workflow.

---

## Documentation

- [Architecture & Data Flow](docs/architecture.md) · ([PT-BR](docs/architecture.pt-BR.md))
- [Step-by-Step Setup Guide](docs/setup-guide.md) · ([PT-BR](docs/setup-guide.pt-BR.md))
- [Security Model & Lessons Learned](docs/security-and-lessons.md) · ([PT-BR](docs/security-and-lessons.pt-BR.md))

---

## Credits & References

- ARM64 Debian eMMC boot scripts & guide: [github.com/gabclima/b13](https://github.com/gabclima/b13)
- Official documentation: Debian Linux, systemd, OpenSSH, Tailscale (ACL/Grants & Funnel), AWS Lambda, AWS SQS, AWS IAM, Amazon Alexa Skills Kit, and Telegram Bot API.
