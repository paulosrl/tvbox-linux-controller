# Step-by-Step Setup Guide

**Language:** 🇺🇸 English | [🇧🇷 Português](setup-guide.pt-BR.md)

## 1. Controller OS & Network (`192.0.2.10`)
- Install Debian 13 (ARM64) to eMMC using the reference boot scripts (`github.com/gabclima/b13`) after making a full raw eMMC backup of the original firmware.
- Create static DHCP reservations on your router for `controller` (`192.0.2.10`), `desktop` (`192.0.2.20`), and `server` (`192.0.2.30`).
- Install base tools and Tailscale:
  ```bash
  apt update && apt install -y curl wakeonlan python3-venv
  curl -fsSL https://tailscale.com/install.sh | sh
  tailscale up
  ```
- Disable key expiry for `controller` in the Tailscale admin console.

## 2. Target Host: `desktop` (Windows 11 Pro · `192.0.2.20`)
- BIOS: `ErP Ready = Disabled`, `Power On By PCI-E = Enabled`, `Restore AC Power Loss = Power On`.
- NIC properties: enable *Wake on Magic Packet*, *Allow this device to wake the computer*, and *Only allow a magic packet to wake the computer*. Disable Fast Startup.
- PowerShell (Administrator):
  ```powershell
  Add-WindowsCapability -Online -Name OpenSSH.Server~~~~0.0.1.0
  Start-Service sshd
  Set-Service -Name sshd -StartupType Automatic
  Set-NetConnectionProfile -InterfaceAlias "Ethernet" -NetworkCategory Private
  Set-NetFirewallRule -Name "OpenSSH-Server-In-TCP" -RemoteAddress 192.0.2.10
  ```
- Generate a dedicated ED25519 key on `controller` (`/root/.ssh/id_ed25519_desktop`) and install its public key into `C:\ProgramData\ssh\administrators_authorized_keys` with strict ACLs (`Administrators` + `SYSTEM` only).

## 3. Target Host: `server` (Linux · `192.0.2.30`)
- Enable persistent Wake-on-LAN:
  ```bash
  sudo ethtool -s eth0 wol g
  sudo nmcli connection modify "Wired connection 1" 802-3-ethernet.wake-on-lan magic
  ```
- Install dedicated SSH key from `controller` (`/root/.ssh/id_ed25519_server`) via `ssh-copy-id`.
- Create `/etc/sudoers.d/controller-power` (mode `0440`, validated with `visudo -cf`):
  ```text
  server-user ALL=(root) NOPASSWD: /usr/sbin/reboot, /usr/sbin/poweroff
  ```

## 4. Controller Services (Status API, SQS Consumer & LAN Admin UI)
- Create Python venv for boto3:
  ```bash
  python3 -m venv /opt/alexa-aws-venv
  /opt/alexa-aws-venv/bin/pip install boto3
  ```
- Copy sanitized code from `src/controller-scripts/`, `src/alexa-status-api/`, `src/alexa-sqs/`, and `src/admin-panel/` and adapt host IPs/MACs.
- Generate 256-bit secrets for `/etc/alexa-status-api/token` (mode `640`) and `/etc/alexa-aws/comando-hmac.key` (mode `600`).
- Initialize SQLite table:
  ```sql
  CREATE TABLE comandos (
      id TEXT PRIMARY KEY,
      operacao TEXT NOT NULL,
      computador TEXT NOT NULL,
      recebido_em TEXT NOT NULL,
      status TEXT NOT NULL,
      resultado TEXT
  );
  ```
- Copy systemd units from `config/systemd/*.example`, run `systemctl daemon-reload`, enable services, and publish the status API only:
  ```bash
  tailscale funnel --bg 8765
  ```

## 5. AWS & Alexa Skill
- Create SQS Standard queue (`alexa-power-commands`) with SSE-SQS encryption.
- Apply least-privilege IAM policies from `config/iam-*.json.example`.
- Create Python 3.13 Lambda function with environment variables `SQS_QUEUE_URL`, `STATUS_API_URL`, `STATUS_API_TOKEN`, and `COMMAND_HMAC_KEY`, plus Alexa Skills Kit trigger scoped to your Skill ID.
- Configure Alexa Custom Skill with `PowerOnIntent`, `PowerOffIntent` (with verbal confirmation), and `CheckStatusIntent` (include ~10 varied sample utterances to avoid intent collisions).
- **Important:** validate on a physical Echo device running **Classic Alexa** (not Alexa+ Early Access).
