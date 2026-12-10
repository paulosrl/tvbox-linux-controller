# Guia Passo a Passo de Implantação

**Idioma:** [🇺🇸 English](setup-guide.md) | 🇧🇷 Português

## 1. Sistema e Rede do `controller` (`192.0.2.10`)
- Instale o Debian 13 (ARM64) no eMMC seguindo os scripts de referência (`github.com/gabclima/b13`) após realizar backup integral do firmware original do eMMC.
- Crie reservas DHCP no roteador para `controller` (`192.0.2.10`), `desktop` (`192.0.2.20`) e `server` (`192.0.2.30`).
- Instale pacotes básicos e Tailscale:
  ```bash
  apt update && apt install -y curl wakeonlan python3-venv
  curl -fsSL https://tailscale.com/install.sh | sh
  tailscale up
  ```
- Desative a expiração da chave (*Disable key expiry*) para o `controller` no painel do Tailscale.

## 2. Máquina Alvo: `desktop` (Windows 11 Pro · `192.0.2.20`)
- BIOS: `ErP Ready = Disabled`, `Power On By PCI-E = Enabled`, `Restore AC Power Loss = Power On`.
- Propriedades da placa de rede: habilitar *Wake on Magic Packet*, *Permitir que este dispositivo ative o computador* e *Permitir apenas pacote mágico*. Desativar Inicialização Rápida.
- PowerShell (Administrador):
  ```powershell
  Add-WindowsCapability -Online -Name OpenSSH.Server~~~~0.0.1.0
  Start-Service sshd
  Set-Service -Name sshd -StartupType Automatic
  Set-NetConnectionProfile -InterfaceAlias "Ethernet" -NetworkCategory Private
  Set-NetFirewallRule -Name "OpenSSH-Server-In-TCP" -RemoteAddress 192.0.2.10
  ```
- Gere uma chave ED25519 exclusiva no `controller` (`/root/.ssh/id_ed25519_desktop`) e instale a chave pública em `C:\ProgramData\ssh\administrators_authorized_keys` com ACL restrita apenas a Administradores e SYSTEM.

## 3. Máquina Alvo: `server` (Linux · `192.0.2.30`)
- Habilite Wake-on-LAN persistente:
  ```bash
  sudo ethtool -s eth0 wol g
  sudo nmcli connection modify "Wired connection 1" 802-3-ethernet.wake-on-lan magic
  ```
- Instale a chave SSH dedicada do `controller` (`/root/.ssh/id_ed25519_server`) via `ssh-copy-id`.
- Crie `/etc/sudoers.d/controller-power` (modo `0440`, validado com `visudo -cf`):
  ```text
  server-user ALL=(root) NOPASSWD: /usr/sbin/reboot, /usr/sbin/poweroff
  ```

## 4. Serviços no `controller` (API Status, Consumidor SQS e Painel LAN)
- Crie o ambiente virtual Python para o `boto3`:
  ```bash
  python3 -m venv /opt/alexa-aws-venv
  /opt/alexa-aws-venv/bin/pip install boto3
  ```
- Copie o código sanitizado de `src/controller-scripts/`, `src/alexa-status-api/`, `src/alexa-sqs/` e `src/admin-panel/`, ajustando os IPs e MACs da sua rede.
- Gere segredos de 256 bits para `/etc/alexa-status-api/token` (modo `640`) e `/etc/alexa-aws/comando-hmac.key` (modo `600`).
- Crie a tabela SQLite:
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
- Copie as unidades de `config/systemd/*.example`, execute `systemctl daemon-reload`, habilite os serviços e publique **apenas** a API de status no Funnel:
  ```bash
  tailscale funnel --bg 8765
  ```

## 5. AWS e Skill Alexa
- Crie a fila SQS Standard (`alexa-power-commands`) com criptografia SSE-SQS.
- Aplique as políticas IAM de menor privilégio em `config/iam-*.json.example`.
- Crie a função Lambda Python 3.13 com as variáveis `SQS_QUEUE_URL`, `STATUS_API_URL`, `STATUS_API_TOKEN` e `COMMAND_HMAC_KEY`, e o gatilho Alexa Skills Kit restrito ao seu Skill ID.
- Configure a Skill Alexa com `LigarComputadorIntent`, `DesligarComputadorIntent` (com confirmação verbal) e `ConsultarStatusIntent` (inclua ~10 frases de exemplo variadas para evitar colisão de intents).
- **Importante:** valide em dispositivo físico Echo rodando **Alexa clássica** (não *Alexa+ Acesso Antecipado*).
