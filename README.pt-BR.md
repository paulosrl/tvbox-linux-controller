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
   - Revisar `config/*.example` e `config/systemd/*.example` antes de instalar apenas os necessários. Não sobrescreva serviços ou credenciais existentes; em uma nova instalação, ajuste os exemplos e gere segredos novos de 256 bits (`python3 -c "import secrets; print(secrets.token_hex(32))"`).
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

### Demonstração isolada

Execute `python3 demo/demo.py` (Windows: `python demo\demo.py`) e abra a URL
do arquivo exibida no terminal, ou abra `demo/index.html` diretamente. Não é
necessário servidor nem conexão de rede. Escolha uma máquina fictícia e simule
sucesso ou timeout; o aviso Telegram é apenas uma prévia
visual. A demonstração independente oferece os temas claro, escuro e Matrix,
com os dados somente em memória. A demonstração não lê banco,
configuração ou credenciais de produção e não chama AWS, Alexa, Telegram,
SSH, Wake-on-LAN ou APIs externas. Ela não usa nem habilita o instalador.

Execute as verificações offline com `python3 -B -m unittest discover -s demo`
e `node --test demo/test_simulation.js` (o segundo comando exige Node.js).

Comandos reais de ligar pela Alexa são registrados no SQLite: recebido, WOL enviado, host acessível e pronto. O painel LAN atualiza a linha do tempo no tema selecionado. Se o host já estiver ligado, o WOL é omitido; falhas e tempos esgotados aparecem separadamente. Comandos simulados não são registrados. O bot independente do repositório também registra tentativas, mas a integração com outro bot instalado precisa de revisão separada.

A instalação Debian informada usa `/opt/alexa-sqs`, `/var/lib/alexa-sqs/comandos.db`, `/etc/alexa-status-api/token` e `/opt/rede-bento-admin` (`rede-bento-admin.service`). O bot existente é `/usr/local/bin/ligapc-bot.py` (`ligapc-bot.service`), com `TOKEN` em `/etc/ligapc.env`; seus handlers autorizam o remetente por `DONO`. Não substitua o bot ou seu serviço pelos exemplos independentes do repositório nem publique o ID real do proprietário. O bot do repositório e seu ambiente usam outra configuração e não substituem diretamente a instalação existente.

Revise os exemplos com as unidades instaladas antes de implantar. `config/systemd/alexa-sqs-prepare-computer.conf.example` é um drop-in opcional do SQS; `boot-monitor.service.example` é um serviço separado, não substitui o bot nem o SQS. O monitor usa a conta dedicada `boot-monitor` e não precisa de credenciais Telegram. `BOOT_TIMEOUT_SECONDS` tem padrão 180. `BOOT_TELEGRAM_ENABLED` tem padrão `false`; mesmo com `true`, a entrega permanece bloqueada e um aviso é registrado até existir uma integração com destinatário verificado. Tentativas concluídas são marcadas como `disabled` ou `blocked_unverified`, não como enviadas, e não são reenviadas automaticamente. Valores antigos de `notified_at` não distinguem envio de uma omissão anterior e recebem `legacy_unknown`.

Antes de qualquer implantação autorizada pelo operador, pause os escritores SQLite e o monitor antigo durante a migração, faça backup consistente do SQLite, inspecione proprietário, permissões, máscaras ACL e modo de journal, e revise o acesso ao banco, arquivos auxiliares e token de status. A conta do monitor precisa atravessar diretórios, ler e escrever no banco e journal e ler o token; nos diretórios de aplicação pertencentes ao root, precisa apenas de leitura e acesso. Permissão no arquivo SQLite abrange todo o banco, não apenas os registros de inicialização. Não altere proprietários recursivamente nem amplie ACLs sem revisão. Preserve e revise as ACLs existentes para reversão, considere a criação de journal/WAL e a rotação do token e verifique o acesso com a conta do serviço antes de iniciá-lo. O repositório não altera permissões.

Para integração futura, a [documentação do Telegram](https://core.telegram.org/bots/faq#what-messages-will-my-bot-get) informa que bots recebem mensagens de conversas privadas. Uma interação privada autorizada pode fornecer uma conversa candidata, mas `DONO` autentica o remetente e não prova que o destino aceita mensagens. Uma solução futura deve verificar separadamente o remetente e a conversa privada, obter consentimento explícito, proteger e revogar o destino armazenado, tratar falhas e usar o consumidor de atualizações do bot existente. Não envie mensagens de teste nem habilite entregas sem autorização e verificação separadas.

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
