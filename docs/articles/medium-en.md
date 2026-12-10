<!--
MEDIUM PUBLISHING GUIDE (ENGLISH)
- Recommended Publications: AWS in Plain English, Level Up Coding, Better Programming, Towards Dev
- Recommended Tags (5 max): Homelab, AWS, Linux, Self Hosted, Alexa
- Hero Image: images/architecture-diagram.jpg
- Optional Video Embed (via YouTube/LinkedIn): media/rede-bento-timeline-matrix.mp4
- Full Open-Source Repo: https://github.com/paulosrl/tvbox-linux-controller
-->

# I Turned an Idle Android TV Box Into a Hardened Linux Homelab Controller With Alexa, AWS SQS, Telegram, and a Matrix Telemetry UI — With Zero Port Forwarding

### How a 4-watt ARM64 box running Debian 13 replaced expensive always-on setups using Wake-on-LAN, dedicated ED25519 SSH keys, HMAC-SHA256 signed SQS queues, Tailscale Funnel, and a zero-dependency LAN dashboard — at $0/month in cloud costs.

*[Insert Hero Image: `images/architecture-diagram.jpg` — Caption: End-to-end architecture of Rede Bento / TV Box Linux Controller: voice, chat, and LAN telemetry with zero router port forwarding.]*

---

Most engineers have a drawer of forgotten hardware gathering dust. Mine had an idle ARM64 Android TV Box (Amlogic S905X4, 2 GB RAM, 16 GB eMMC) running an outdated, bloated firmware.

At the same time, I wanted a clean, secure way to **power on, shut down, reboot, and check the live status** of my Windows desktop and Linux server remotely — via **Telegram** and **Amazon Alexa** — without leaving high-wattage machines running 24/7 and **without opening a single port on my home router**.

Instead of buying another SBC or relying on closed third-party smart-home bridges, I flashed Debian 13 onto the box's internal eMMC and built **Rede Bento** (a nod to Saint Benedict).

Here is the real architecture, the security trade-offs behind every layer, actual production metrics, and **the unexpected production bugs that never show up in cloud simulators**.

> **Strict security scope:** The controller only manages power and TCP/SSH availability of authorized hosts (`Desktop`, `Server`). It never inspects files, applications, or databases inside those machines. The only database in the entire system is a local SQLite file on the controller itself.

---

## 1. Rescuing Idle Hardware: Debian 13 on Internal eMMC in 5.5 Seconds

Before touching a single partition on embedded hardware, rule #1 is making sure you can roll back: I took a full raw eMMC image of the factory Android firmware (`dd` + `gzip`) and verified its uncompressed **SHA-256** checksum off-device.

*[Insert Image: `images/controller-hardware.jpg` — Caption: ARM64 Amlogic S905X4 controller (2 GB RAM, 16 GB eMMC) wired over Ethernet for 24/7 reliability.]*

Using community ARM64 boot scripts (`github.com/gabclima/b13`), I flashed **Debian 13 (Trixie)** directly to `/dev/mmcblk1p2`. Here are the real numbers in 24/7 operation:

- **Autonomous eMMC boot time:** **~5.5 seconds** (`systemd-analyze`).
- **Total RAM usage (all 7 services active):** **~275 MiB / 1.9 GiB**.
- **Disk usage:** **0.96 GiB / 11.4 GiB (8.4%)**.
- **Thermal profile:** **58–60 °C** steady idle.
- **Power draw:** ~4 watts over wired 100 Mbps Ethernet with a static DHCP lease.

---

## 2. Wake-on-LAN + Least-Privilege SSH

Because VPN overlays like Tailscale operate at Layer 3 and don't forward Layer 2 Ethernet broadcasts, having a tiny always-on Linux node **inside the LAN** is the cleanest way to fire **Wake-on-LAN (UDP port 9)** magic packets.

For shutdowns and reboots, each target host gets its own dedicated **ED25519 SSH key** with strict boundaries:

- **Desktop (Windows 11 + OpenSSH Server):** WOL enabled in BIOS (`ErP Ready = Disabled`, `Power On By PCI-E = Enabled`) and NIC settings; Windows Firewall restricts TCP port 22 **exclusively to the controller's LAN IP**.
- **Server (Linux):** Persistent WOL via `ethtool` + `nmcli`, and a dedicated `/etc/sudoers.d/` drop-in (`0440`, checked with `visudo -cf`) granting passwordless execution for **only two binaries**:

```text
server-user ALL=(root) NOPASSWD: /usr/sbin/reboot, /usr/sbin/poweroff
```

Even if the controller's SSH key were compromised, it cannot execute arbitrary root commands on the server.

---

## 3. Channel #1: Zero-Dependency Telegram Bot + Tailscale ACLs

Before touching AWS, I deployed a remote control bot written in **pure Python 3 standard library** (`urllib`, `socket`, `subprocess` — zero third-party packages).

*[Insert Image: `images/telegram-bot.jpg` — Caption: Persistent Telegram keyboard with inline confirmation prompts and strict owner-ID filtering.]*

The bot uses outbound long-polling (no inbound firewall ports required) and enforces:
1. Strict **authorized user ID** filtering (unauthorized messages are silently dropped).
2. Mandatory **inline confirmation** (*Confirm / Cancel*) for reboots and shutdowns.
3. **Real bug caught early:** substring matching caused `"Desligar PC"` (*Power Off PC*) to match `"ligar pc"` (*Power On PC*). Switching to exact matching fixed it permanently.

For private remote administration, **Tailscale** replaced its default permissive `* → *` rule with explicit least-privilege **grants/ACLs**, with key expiry disabled on the controller.

---

## 4. Channel #2: Voice Control via Alexa + AWS Lambda + SQS + Tailscale Funnel

Bridging Amazon Alexa to a residential LAN behind NAT safely is where architecture trade-offs really matter. I split read and write paths completely:

### Read Path — Synchronous Status Checks
`Alexa → AWS Lambda (Python 3.13) → HTTPS via Tailscale Funnel (:443) → Local Status API (127.0.0.1:8765)`

The local status API runs under a dedicated unprivileged systemd user, checks a **256-bit Bearer token** using `hmac.compare_digest`, enforces an in-memory sliding-window rate limit (30 req / 60 s), applies a 5-second socket timeout, and uses strict systemd hardening — improving `systemd-analyze security` from **8.7 EXPOSED** down to **4.5 OK**.

### Write Path — Asynchronous, Cryptographically Signed Power Commands
`Alexa → AWS Lambda → AWS SQS (SSE-SQS) → Controller SQS Consumer (systemd timer) → SQLite → WOL / SSH`

Never expose an inbound public webhook that can power off your machines. Instead, Lambda drops a **signed JSON command** into an encrypted SQS queue, and the controller pulls outbound every 10 seconds.

Every power command must pass **five independent security checks**:

1. **60-second TTL:** Commands outside `-30s <= age <= 60s` are rejected to stop stale replays.
2. **HMAC-SHA256 signature:** Verified against a 256-bit shared key stored in `chmod 600` on the controller and as an environment variable in Lambda.
3. **Signed verbal confirmation for shutdowns:** Lambda only enqueues a shutdown when Alexa returns `confirmationStatus == "CONFIRMED"`, and `"confirmado": true` is included **inside the HMAC-signed canonical JSON**.
4. **SQLite UUID state machine:** Every command has a UUID v4 primary key transitioning strictly through `PENDENTE → EM_EXECUCAO → CONCLUIDO / FALHOU / INCERTO`. Uncertain states are never blindly retried.
5. **Least-privilege IAM:** Lambda only gets `sqs:SendMessage`; the controller IAM user only gets `ReceiveMessage`, `DeleteMessage`, and `GetQueueAttributes`.

Monthly AWS bill: **\$0.00** (well within Free Tier, guarded by an AWS Zero-Spend Budget).

---

## 5. Three Real-World Bugs the Simulator Never Caught

> **“Everything passed 100% in the Alexa Developer Simulator. On my physical Echo Show, Alexa turned on my office lights instead of invoking my skill.”**

1. **The Alexa+ (Early Access) Trap:** Voice commands worked flawlessly in the web simulator, yet on a physical Echo Show 8 enrolled in *Alexa+ Early Access*, zero requests reached Lambda or SQLite — and Alexa replied with generic errors not present in my code. Switching the Echo Show back to **Classic Alexa** fixed 100% of voice commands immediately. **Always validate voice integrations on physical hardware.**
2. **`ProtectHome=true` vs. `/root/.ssh`:** Hardening the SQS consumer systemd unit with `ProtectHome=true` silently broke SSH shutdowns (`INCERTO`) because the service could no longer read private keys under `/root/.ssh`. Adding a dedicated drop-in with `ProtectHome=read-only` solved it cleanly without sacrificing filesystem isolation.
3. **Voice Intent Collisions:** Short utterances like *"check server"* collided with the power-on intent until we expanded `ConsultarStatusIntent` with 10 distinct sample utterances.

---

## 6. LAN-Only Observability & Pure-ASCII Matrix Homage

To monitor temperatures, eMMC health, SSH access logs, SQLite commands, and `journalctl` output without SSHing in every time, I built a **read-only LAN Admin & Telemetry Dashboard** using only Python 3's `ThreadingHTTPServer` (**~14.5 MiB RAM**, zero external packages).

Key design choices:
- **Kernel-level LAN isolation:** Bound strictly to the LAN IP (`:8780`) plus CIDR validation — unreachable over Tailscale and never published via Funnel.
- **Read-only by construction:** `POST`, `PUT`, and `DELETE` return `HTTP 405`.
- **eMMC-friendly telemetry:** 15-minute live SVG charts are buffered strictly in RAM (`collections.deque(maxlen=180)`), avoiding constant flash writes.
- **Matrix pure-ASCII homage:** Both the web splash screen (`<canvas>` 2D) and the interactive SSH login MOTD (`/etc/update-motd.d/`) render a pure-ASCII Matrix-green portrait of **Saint Benedict** (*Crux Sacra Sit Mihi Lux*), alongside three switchable UI themes (**Matrix**, **Dark**, and **Light**).

*[Insert Image: `images/matrix-ascii-splash.jpg` — Caption: Pure-ASCII Matrix rain entry screen rendering Saint Benedict in real time on HTML5 Canvas.]*

*[Insert Image: `images/dashboard-matrix.jpg` — Caption: LAN-only read-only Admin Dashboard in Matrix theme — live telemetry, systemd health, and log tabs.]*

*[Insert Image: `images/ssh-matrix-motd.jpg` — Caption: Interactive SSH Matrix pure-ASCII welcome banner replacing the default factory banner.]*

---

## 7. Open-Source, Sanitized, and Audited

Every file in the public repository is separated from private network configurations and verified with an automated pre-push security scanner (`scripts/audit-public.py`) checking working files and full Git history for RFC1918 IPs, Tailscale domains, MACs, keys, and tokens.

The complete bilingual codebase (WOL/SSH scripts, Telegram bot, hardened Status API, SQS consumer + HMAC + SQLite, AWS Lambda, Alexa Skill JSON, full 3-theme Admin UI, Matrix SSH MOTD, and a 44-second 3D Matrix tunnel timeline video) is available on GitHub:

👉 **[github.com/paulosrl/tvbox-linux-controller](https://github.com/paulosrl/tvbox-linux-controller)**

*Have you repurposed idle ARM hardware for your homelab — or run into surprises with Alexa+ Early Access? Drop your experience in the comments!*
