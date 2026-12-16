# Architecture & Data Flow

**Language:** 🇺🇸 English | [🇧🇷 Português](architecture.pt-BR.md)

## Components

1. **Controller (`192.0.2.10`):** ARM64 Amlogic S905X4, 2 GB RAM, 16 GB eMMC, Debian 13 (Trixie), Ethernet-connected. Runs:
   - `alexa-status-api.service`: HTTP status API on `127.0.0.1:8765`, published over HTTPS via Tailscale Funnel (`443 -> 8765`).
   - `alexa-sqs.timer` + `alexa-sqs.service`: polls AWS SQS every 10 s, verifies HMAC-SHA256 signature, enforces local permissions, deduplicates in SQLite (`/var/lib/alexa-sqs/comandos.db`), and invokes local WOL/SSH control scripts.
   - `ligapc-bot.service`: existing independent Telegram control channel; the standalone repository bot is a separate example.
   - `rede-bento-admin.service`: LAN-only (`192.0.2.10:8780`) read-only telemetry and audit UI.
2. **AWS Cloud (e.g., `us-east-2`):**
   - **Lambda (Python 3.13):** receives Alexa Skill requests. Calls the controller status API synchronously over HTTPS for status queries; publishes HMAC-SHA256 signed JSON payloads to SQS for power-on/power-off commands.
   - **SQS Standard Queue:** encrypted with SSE-SQS, 120 s consumer visibility timeout.
   - **IAM:** separate least-privilege policies for Lambda (`sqs:SendMessage`) and controller (`sqs:ReceiveMessage`, `sqs:DeleteMessage`, `sqs:GetQueueAttributes`).
3. **Target Hosts (`desktop` `192.0.2.20`, `server` `192.0.2.30`):**
   - Wake-on-LAN enabled in BIOS and OS network stack.
   - OpenSSH restricted to the controller's LAN IP (`desktop`) and restricted `sudoers.d` (`server`).

## State Machine (SQLite on Controller)

Each SQS command carries a UUID v4 and ISO-8601 UTC timestamp (`-30 s <= age <= 60 s`).

```text
PENDENTE ──► EM_EXECUCAO ──► CONCLUIDO
    │             ├──► FALHOU
    └──► FALHOU   └──► INCERTO  (never auto-retried)
```

`CONCLUIDO` indicates that the local WOL or SSH command returned exit code `0`, not that the target OS finished booting or powering off.

## Boot readiness tracking

Real Alexa power-on requests create separate `boot_attempts` records in the same SQLite database; the repository's standalone bot also supports tracking, but integration with the deployed bot has not been verified. Timestamps represent command receipt, successful WOL command, SSH reachability, and confirmation by the authenticated local status API. When the machine is already online, WOL is explicitly skipped. Failed WOL commands and timeout are terminal outcomes, separate from the SQS command state.

The independent `boot-monitor.service` checks pending attempts and resumes them after restart; it does not block the SQS timer. The default deadline is 180 seconds. Telegram readiness delivery is disabled and remains blocked even if requested until a recipient integration is verified. Disabled or blocked attempts are not marked as sent; legacy notification timestamps have unknown delivery state. The LAN-only admin panel reads a bounded recent timeline. The status API itself only checks SSH, so readiness is not application-level health.
