# Arquitetura e Fluxo de Dados

**Idioma:** [🇺🇸 English](architecture.md) | 🇧🇷 Português

## Componentes

1. **Controller (`192.0.2.10`):** ARM64 Amlogic S905X4, 2 GB RAM, 16 GB eMMC, Debian 13 (Trixie), conectado via cabo Ethernet. Executa:
   - `alexa-status-api.service`: API HTTP de status em `127.0.0.1:8765`, publicada via HTTPS pelo Tailscale Funnel (`443 -> 8765`).
   - `alexa-sqs.timer` + `alexa-sqs.service`: consulta o AWS SQS a cada 10 s, valida assinatura HMAC-SHA256, aplica permissões locais, deduplica no SQLite (`/var/lib/alexa-sqs/comandos.db`) e executa os scripts locais de WOL/SSH.
   - `telegram-bot.service`: canal remoto independente via Telegram.
   - `admin-panel.service`: painel web somente leitura restrito à LAN (`192.0.2.10:8780`) para telemetria e logs.
2. **AWS Cloud (ex.: `us-east-2`):**
   - **Lambda (Python 3.13):** recebe requisições da Skill Alexa. Consulta a API de status por HTTPS de forma síncrona; envia mensagens JSON assinadas com HMAC-SHA256 para o SQS em comandos de ligar/desligar.
   - **Fila SQS Standard:** criptografia SSE-SQS e `VisibilityTimeout` de 120 s no consumidor.
   - **IAM:** políticas distintas de menor privilégio para a Lambda (`sqs:SendMessage`) e para o controlador (`sqs:ReceiveMessage`, `sqs:DeleteMessage`, `sqs:GetQueueAttributes`).
3. **Máquinas Controladas (`desktop` `192.0.2.20`, `server` `192.0.2.30`):**
   - Wake-on-LAN ativado na BIOS e no sistema operacional.
   - OpenSSH restrito ao IP LAN do `controller` (`desktop`) e `sudoers.d` restrito (`server`).

## Máquina de Estados (SQLite no Controller)

Cada comando SQS possui UUID v4 e timestamp UTC ISO-8601 (`-30 s <= idade <= 60 s`).

```text
PENDENTE ──► EM_EXECUCAO ──► CONCLUIDO
    │             ├──► FALHOU
    └──► FALHOU   └──► INCERTO  (nunca reexecutado automaticamente)
```

`CONCLUIDO` indica que o comando local (WOL ou SSH) retornou código `0`, e não que o sistema alvo concluiu a inicialização ou o desligamento físico.
