# TV Box Linux Controller

**Idioma:** [🇺🇸 English](README.md) | 🇧🇷 Português (Brasil)

Transforme uma TV Box ARM64 de baixo consumo rodando Debian Linux em um controlador sempre ligado na rede local para gerenciar energia e status das suas máquinas — com **Wake-on-LAN (ligar)**, **SSH (desligar / reiniciar)** e **consulta de status TCP/SSH** via **Telegram** e **Amazon Alexa (AWS Lambda + SQS)**, além de um **Painel Web Administrativo e de Telemetria restrito à LAN**.

> **Escopo estrito do projeto:** o controlador gerencia apenas energia e status online/offline dos hosts autorizados (`desktop`, `server`). Ele não acessa, lista nem inspeciona aplicações, arquivos ou bancos de dados internos dessas máquinas. O único banco de dados da arquitetura é um arquivo SQLite local no `controller`.

---

## Arquitetura

![Rede Bento — Arquitetura do TV Box Linux Controller](images/architecture-diagram.jpg)

```text
[Echo / Alexa clássica] ──► [Skill Alexa Custom] ──► [AWS Lambda (Python 3.13)]
                                                           │
        ┌── Consulta de status (HTTPS + Bearer 256-bit) ───┤
        │                                                  └── Ligar / Desligar (HMAC-SHA256 + Confirmação)
        ▼                                                                     ▼
[Tailscale Funnel :443]                                            [Fila AWS SQS Standard]
        │                                                                     │
        ▼                                                                     ▼ (timer systemd)
[API Status 127.0.0.1:8765]                                        [Consumidor SQS + SQLite]
        └───────────────────────► [ controller · Debian 13 ] ◄────────────────┘
                                     ▲            │        │
  [Bot Telegram (mobile)] ───────────┘            │        ├──► [ desktop · 192.0.2.20 ] (WOL / SSH)
  [Painel Admin LAN :8780] ◄── (somente LAN)      │        └──► [ server  · 192.0.2.30 ] (WOL / SSH)
```

---

## Hardware e Ambiente (Especificação de Referência)

| Papel | Especificação / SO | IP LAN (exemplo) | MAC (exemplo) |
| :--- | :--- | :--- | :--- |
| `controller` | ARM64 Amlogic S905X4, 2 GB RAM, 16 GB eMMC, Ethernet 100 Mbps · Debian 13 (Trixie) | `192.0.2.10` | `00:00:5E:00:53:10` |
| `desktop` | Windows 11 Pro + OpenSSH Server (WOL ativo na BIOS e NIC) | `192.0.2.20` | `00:00:5E:00:53:20` |
| `server` | Linux (base Ubuntu/Mint) + OpenSSH + `sudoers.d` restrito | `192.0.2.30` | `00:00:5E:00:53:30` |
| `mobile` | Smartphone com Telegram e cliente Tailscale | — | — |

*(Todos os IPs e MACs deste repositório seguem faixas fictícias de documentação RFC 5737 / RFC 7042.)*

---

## Principais Recursos

- **Controle de energia via Wake-on-LAN e SSH:** ligar (`wakeonlan`), reiniciar/desligar com chaves ED25519 dedicadas, firewall SSH restrito ao IP do `controller` (`desktop`) e `sudoers.d` com `NOPASSWD` limitado apenas a `/usr/sbin/reboot` e `/usr/sbin/poweroff` (`server`).
- **Integração por voz com Alexa (AWS Lambda + SQS):**
  - Consulta de status em tempo real via HTTPS (Tailscale Funnel → API local endurecida com token Bearer de 256 bits, rate limit e timeout de 5 s).
  - Comandos de energia assinados (`HMAC-SHA256`, janela de expiração de 60 s, deduplicação por UUID no SQLite e confirmação verbal assinada obrigatória para desligar).
  - Menor privilégio no IAM: Lambda possui somente `sqs:SendMessage`; usuário do controlador possui apenas `ReceiveMessage`, `DeleteMessage` e `GetQueueAttributes`.
- **Bot Telegram:** interface remota independente com restrição por ID autorizado e confirmação para ações destrutivas.
- **Painel Web Administrativo & Telemetria somente LAN (`src/admin-panel/`):**
  - Biblioteca padrão Python 3 pura (zero dependências externas, ~15 MiB de RAM).
  - HTTP somente leitura (`POST`/`PUT`/`DELETE` retornam `405`), vinculado exclusivamente à interface LAN (inacessível via Tailscale e nunca exposto no Tailscale Funnel).
  - Telemetria em tempo real (CPU, temperatura SoC/DDR, RAM, eMMC), gráficos SVG de 15 minutos em memória (sem desgaste de escrita no eMMC), marco inicial do SO, saúde dos serviços systemd, logs de acesso SSH, histórico de comandos SQLite e visualizador `journalctl`.

---

## Capturas e Hardware

### Vídeo Linha do Tempo em Túnel 3D Matrix (44s HD · MP4)
▶ **[Assistir / Baixar `media/rede-bento-timeline-matrix.mp4`](media/rede-bento-timeline-matrix.mp4)** *(1280×720, 30fps, trilha Matrix sintetizada, 100% sanitizado)*

### Tela de Entrada Matrix em ASCII Puro (Homenagem a São Bento · *Rede Bento*)
![Tela de entrada animada Matrix em ASCII puro com o retrato de São Bento (Crux Sacra Sit Mihi Lux)](images/matrix-ascii-splash.jpg)

### Login Interativo SSH — MOTD Matrix em ASCII Puro (*Rede Bento*)
![Banner SSH interativo Matrix em ASCII puro com o retrato de São Bento](images/ssh-matrix-motd.jpg)

### Painel Web Administrativo e Telemetria somente LAN (3 Temas: Matrix · Escuro · Claro)
![Painel web administrativo LAN - Tema Matrix](images/dashboard-matrix.jpg)

![Painel web administrativo LAN - Tema Escuro](images/dashboard-dark.jpg)

![Painel web administrativo LAN - Tema Claro](images/dashboard-light.jpg)

### Interface do Bot Telegram (Controle Remoto no Celular)
<img src="images/telegram-bot.jpg" alt="Interface do bot Telegram para controle remoto" width="320">

### Hardware do Controlador
![Hardware do controlador ARM64 (2 GB RAM, 16 GB eMMC, Ethernet e botões UPDATE/RESET)](images/controller-hardware.jpg)

*(Todas as capturas e fotos foram sanitizadas com IPs/MACs fictícios de documentação RFC 5737 / RFC 7042 e etiquetas removidas — nenhum dado real da rede exposto. Consulte [`images/README.md`](images/README.md).)*

---

## Estrutura do Repositório (Código Completo)

- `src/controller-scripts/` — Scripts de Wake-on-LAN e SSH (`wake-desktop.sh`, `desktop-control.sh`, `wake-server.sh`, `status-server.sh`, `reboot-server.sh`, `shutdown-server.sh`)
- `src/telegram-bot/` — Bot Telegram em biblioteca padrão Python 3 (`bot.py`) com restrição por ID autorizado e confirmações inline
- `src/alexa-status-api/` — API HTTP local de status endurecida (`server.py`, Bearer 256 bits, rate limit, timeout de 5 s)
- `src/alexa-sqs/` — Consumidor SQS assinado, validador HMAC-SHA256 e máquina de estados SQLite (`consumer.py`, `autorizacao.py`, `controle.py`, `controle_real.py`, `estados.py`)
- `src/aws/` — Função AWS Lambda Python 3.13 (`lambda_function.py`) e modelo da Skill Alexa (`interaction-model.json`)
- `src/admin-panel/` — Painel Web Administrativo & Telemetria completo somente LAN (`server.py` + `index.html` com abertura Matrix ASCII de São Bento, 3 temas, gráficos SVG e abas SSH/SQLite/journalctl/rede)
- `src/ssh-motd/` — Boas-vindas interativas SSH Matrix em ASCII puro de São Bento (`sao-bento-matrix.ascii` + `00-rede-bento-sao-bento`)
- `config/` — Modelos `.example` para permissões, `.env`, credenciais AWS, políticas IAM de menor privilégio, drop-in SSH e todas as unidades `systemd`
- `scripts/audit-public.py` — Auditor automatizado pré-push contra segredos e IPs privados

---

## Início Rápido

1. **Preparar o `controller`:** instalar o Debian 13 no eMMC (ver créditos abaixo), configurar reservas DHCP no roteador, instalar `wakeonlan`, `curl` e `tailscale`.
2. **Configurar as máquinas alvo:**
   - Ativar Wake-on-LAN na BIOS (`ErP Ready = Disabled`, `Power On By PCI-E = Enabled`) e no SO.
   - Instalar chaves SSH exclusivas do `controller` para `desktop` e `server`.
   - Restringir o `sudoers.d` do `server` apenas para `/usr/sbin/reboot, /usr/sbin/poweroff`.
3. **Copiar arquivos de exemplo e personalizar:**
   - Copiar `config/*.example` e `config/systemd/*.example`, ajustar IPs/MACs/usuários e gerar segredos novos de 256 bits (`python3 -c "import secrets; print(secrets.token_hex(32))"`).
4. **Ativar serviços no `controller`:**
   - API de status (`src/alexa-status-api/server.py`) + `tailscale funnel --bg 8765`
   - Consumidor SQS (`src/alexa-sqs/`) + timer systemd e monitor de inicialização
   - Painel Administrativo LAN (`src/admin-panel/`)
5. **Configurar AWS e Skill Alexa:** consulte [`docs/setup-guide.pt-BR.md`](docs/setup-guide.pt-BR.md) e [`src/aws/README.md`](src/aws/README.md).
6. **Rodar auditoria de privacidade antes do push:**
   ```bash
   python3 scripts/audit-public.py
   ```

---

## Preparar meu computador

Comandos reais de ligar pela Alexa e pelo Telegram são registrados no SQLite existente: recebido, WOL enviado, host acessível e pronto. O painel LAN atualiza a linha do tempo no tema selecionado. Se o host já estiver ligado, o WOL é omitido; falhas e tempos esgotados aparecem separadamente. Comandos simulados não são registrados.

Instale todos os arquivos de `src/alexa-sqs/` em `/opt/alexa-sqs`, atualize os scripts de controle e o bot e copie `config/prepare-computer.env.example` para `/etc/prepare-computer.env`. Instale os exemplos atualizados das unidades SQS e Telegram e `config/systemd/boot-monitor.service.example`. O monitor usa apenas a biblioteca padrão do Python e executa como o usuário dedicado `boot-monitor`. A tabela SQLite é criada automaticamente, sem alterar os comandos existentes.

Antes de iniciar o monitor, instale o pacote Debian `acl`, pare o timer e o consumidor SQS, o bot Telegram e o monitor caso esteja ativo, e crie a conta com as permissões necessárias:

```bash
sudo useradd --system --user-group --no-create-home --shell /usr/sbin/nologin boot-monitor
sudo setfacl -m u:boot-monitor:--x /etc/alexa-status-api
sudo setfacl -m u:boot-monitor:r-- /etc/alexa-status-api/token
sudo setfacl -m u:boot-monitor:rwx,d:u:boot-monitor:rwX /var/lib/alexa-sqs
for f in /var/lib/alexa-sqs/comandos.db /var/lib/alexa-sqs/comandos.db-journal /var/lib/alexa-sqs/comandos.db-wal /var/lib/alexa-sqs/comandos.db-shm; do
  if [ -e "$f" ]; then sudo setfacl -m u:boot-monitor:rw- "$f"; fi
done
```

A ACL padrão do diretório cobre novos arquivos SQLite; revise as ACLs existentes antes dos comandos e reaplique a ACL do token quando ele for substituído. A conta também precisa acessar e ler `/opt/alexa-sqs` e executar `/usr/bin/python3`. O systemd lê `/etc/telegram-bot.env` ao iniciar o serviço, portanto a conta não precisa acessar esse arquivo diretamente. Recarregue o systemd, reinicie os serviços existentes e habilite/inicie `boot-monitor.service`.

`BOOT_TIMEOUT_SECONDS` tem padrão 180; `BOOT_TELEGRAM_ENABLED` tem padrão `true`. Para notificações, configure `/etc/telegram-bot.env` a partir do exemplo, mantenha-o restrito ao root e reinicie o monitor após mudar a configuração. Use `false` para desativar notificações. Falhas são registradas e a entrega é repetida enquanto o monitor estiver ativo; uma interrupção entre o envio e o registro pode causar duplicatas.

“Pronto” significa que a API autenticada confirma SSH acessível, não que os aplicativos tenham terminado de iniciar. O monitor retoma tentativas pendentes após reinício e marca como esgotadas aquelas que ultrapassaram o prazo. As mensagens existentes do bot e a conclusão dos comandos SQS continuam independentes.

---

## Lições Importantes

- **Incompatibilidade com Alexa+ (Acesso Antecipado):** skills personalizadas podem funcionar no simulador do Developer Console e falhar silenciosamente em dispositivos físicos Echo rodando *Alexa+ Acesso Antecipado*. Voltar o Echo para a **Alexa clássica** resolveu 100% dos comandos de voz. Sempre valide no dispositivo físico.
- **Hardening systemd vs. chaves SSH:** `ProtectHome=true` impede a leitura das chaves em `/root/.ssh`. Use um drop-in systemd com `ProtectHome=read-only` na unidade do consumidor SQS.
- **Desligamento forçado no Windows:** `shutdown.exe /f` encerra programas sem salvar. Avalie se `/f` faz sentido para o seu uso.

---

## Documentação

- [Arquitetura e Fluxo de Dados](docs/architecture.pt-BR.md) · ([EN](docs/architecture.md))
- [Guia Passo a Passo de Implantação](docs/setup-guide.pt-BR.md) · ([EN](docs/setup-guide.md))
- [Segurança e Lições Aprendidas](docs/security-and-lessons.pt-BR.md) · ([EN](docs/security-and-lessons.md))

---

## Créditos e Referências

- Scripts e guia de boot Debian no eMMC ARM64: [github.com/gabclima/b13](https://github.com/gabclima/b13)
- Documentações oficiais: Debian Linux, systemd, OpenSSH, Tailscale (ACL/Grants e Funnel), AWS Lambda, AWS SQS, AWS IAM, Amazon Alexa Skills Kit e Telegram Bot API.
