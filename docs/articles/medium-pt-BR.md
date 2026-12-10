<!--
GUIA DE PUBLICAÇÃO NO MEDIUM (PT-BR)
- Tags recomendadas (máx. 5): Homelab, Linux, AWS, Self Hosted, Raspberry Pi (ou Alexa / Automation)
- Imagem de capa (Hero): images/architecture-diagram.jpg
- Vídeo opcional (embed via YouTube/LinkedIn): media/rede-bento-timeline-matrix.mp4
- Código completo: https://github.com/paulosrl/tvbox-linux-controller
-->

# Transformei uma TV Box parada em um controlador Linux com Alexa, AWS, Telegram e painel Matrix — sem abrir uma única porta no roteador

### Como reaproveitei um hardware ARM64 de 4 watts com Debian 13, Wake-on-LAN, SSH endurecido, AWS Lambda + SQS + HMAC-SHA256 e Tailscale Funnel para ligar, desligar e monitorar minhas máquinas por voz e celular — com custo zero na nuvem.

*[Inserir imagem de capa: `images/architecture-diagram.jpg` — Legenda: Arquitetura completa do projeto Rede Bento / TV Box Linux Controller: voz, chat e observabilidade LAN sem port forwarding.]*

---

Quase todo mundo que mexe com tecnologia tem uma gaveta cheia de eletrônicos encostados. No meu caso, era uma TV Box ARM64 parada (Amlogic S905X4, 2 GB de RAM, 16 GB de eMMC) com um Android antigo que não servia mais para nada.

Ao mesmo tempo, eu tinha um problema bem prático em casa: queria **ligar, desligar, reiniciar e consultar o status** do meu desktop Windows e do meu servidor Linux à distância — pelo celular (Telegram) e por voz (Amazon Alexa) — **sem deixar as máquinas ligadas 24/7** e **sem abrir nenhuma porta no roteador doméstico**.

A solução óbvia seria comprar um Raspberry Pi ou assinar algum serviço pago. Em vez disso, decidi transformar aquela TV Box esquecida em um controlador Linux dedicado — batizado de **Rede Bento**, em homenagem a São Bento.

Neste artigo, compartilho a arquitetura final, as decisões de segurança, os números reais em produção e **os bugs reais que só aparecem fora do simulador** (incluindo uma armadilha curiosa da Alexa+ que quase me fez perder horas).

> **Escopo estrito por segurança:** o controlador gerencia apenas energia e disponibilidade (TCP/SSH) das máquinas autorizadas. Ele nunca acessa, lista ou inspeciona arquivos, aplicações ou bancos de dados internos dos hosts controlados. O único banco do projeto é um SQLite local na própria TV Box.

---

## 1. Do e-lixo ao Debian 13 no eMMC em 5,5 segundos

Antes de encostar em qualquer partição, a primeira regra de ouro em hardware embarcado é garantir volta atrás: fiz um backup integral (`dd` + `gzip`) da memória eMMC original e validei o hash **SHA-256** do conteúdo descompactado fora da box.

*[Inserir imagem: `images/controller-hardware.jpg` — Legenda: Hardware ARM64 (Amlogic S905X4, 2 GB RAM, 16 GB eMMC) conectado via Ethernet cabeado 24/7.]*

Com o backup salvo e verificado, removi o Android antigo e instalei o **Debian 13 (Trixie, ARM64)** diretamente no eMMC interno usando os scripts comunitários de boot (`github.com/gabclima/b13`).

O resultado surpreendeu pela leveza:

- **Tempo de boot autônomo pelo eMMC:** ~**5,5 segundos** (`systemd-analyze`).
- **Consumo de RAM em operação completa (7 serviços ativos):** **~275 MiB** de 1,9 GiB.
- **Armazenamento ocupado:** **0,96 GiB** de 11,4 GiB (**8,4%**).
- **Temperatura estável 24/7:** **58–60 °C** em repouso.
- **Consumo elétrico:** ~4 watts (menos do que uma lâmpada noturna).

Como Wi-Fi e Bluetooth não possuem driver estável nessa placa, a conexão é 100% **Ethernet cabeada** com reserva DHCP fixa — exatamente o que você quer para um nó de infraestrutura.

---

## 2. Wake-on-LAN e SSH com menor privilégio

O Wake-on-LAN (WOL) funciona na Camada 2 da rede local (pacote mágico UDP porta 9). VPNs como o Tailscale operam em Camada 3 e não atravessam broadcast L2 diretamente — por isso um nó sempre ligado **dentro da LAN** faz toda a diferença.

Na TV Box, cada máquina controlada recebeu sua própria chave **SSH ED25519** exclusiva e regras mínimas:

- **Desktop (Windows 11 + OpenSSH Server):** WOL habilitado na BIOS (`ErP Ready = Disabled`, `Power On By PCI-E = Enabled`) e na placa de rede; regra de firewall da porta 22 liberada **exclusivamente para o IP da TV Box**.
- **Server (Linux):** WOL persistente via `ethtool` + `nmcli`, e um arquivo dedicado em `/etc/sudoers.d/` (modo `0440`, validado com `visudo -cf`) liberando sem senha **somente** dois binários:

```text
server-user ALL=(root) NOPASSWD: /usr/sbin/reboot, /usr/sbin/poweroff
```

Se a chave SSH da TV Box fosse comprometida, ela ainda não conseguiria rodar nada como `root` além de reiniciar ou desligar.

---

## 3. Primeiro canal remoto: Telegram + Tailscale (zero port forwarding)

Antes de ir para a nuvem da AWS, coloquei um bot Telegram em produção rodando em **Python 3 puro** (zero dependências externas via `pip`, apenas `urllib` e `socket` da biblioteca padrão).

*[Inserir imagem: `images/telegram-bot.jpg` — Legenda: Bot Telegram com teclado persistente, confirmação inline e restrição por ID do proprietário.]*

O bot funciona por *long polling* de saída (não exige porta aberta nem Tailscale ligado no celular) e aplica três camadas simples de proteção:

1. Ignora silenciosamente qualquer mensagem cujo `from.id` não seja o ID autorizado.
2. Exige **confirmação inline** (botões *Confirmar / Cancelar*) antes de reiniciar ou desligar qualquer máquina.
3. **Lição real:** na primeira versão, o teste de texto usava substring (`"ligar pc" in texto`), o que fazia o botão `"Desligar PC"` disparar a ação de ligar! Corrigido imediatamente usando igualdade exata.

Para acesso administrativo remoto, o **Tailscale** fechou a rede privada (WireGuard) com **grants/ACLs explícitos**, substituindo a regra padrão aberta `* → *` e desativando a expiração de chave na TV Box.

---

## 4. Integração por voz: Alexa + AWS Lambda + SQS + Tailscale Funnel

Aqui estava o desafio de arquitetura mais interessante: **como conectar a Alexa na nuvem a uma rede residencial atrás de NAT sem abrir portas no roteador e sem permitir que qualquer pessoa desligue seus computadores?**

A solução dividiu o tráfego em **dois caminhos distintos**:

### Caminho A — Consulta de status em tempo real (síncrono)
`Alexa → AWS Lambda → HTTPS (Tailscale Funnel :443) → API Local (127.0.0.1:8765)`

A API local na TV Box roda sob usuário dedicado sem shell, valida um **token Bearer de 256 bits** com `hmac.compare_digest`, aplica *rate limit* em memória (30 req/60 s), timeout de socket de 5 s e hardening no systemd — o que baixou a pontuação do `systemd-analyze security` de **8,7 EXPOSED** para **4,5 OK**.

### Caminho B — Comandos de energia (assíncrono e assinado)
`Alexa → AWS Lambda → AWS SQS (SSE-SQS) → Consumidor na TV Box (systemd timer) → SQLite → WOL / SSH`

Em vez de expor um endpoint público que aceita comandos destrutivos, a Lambda publica um JSON assinado com **HMAC-SHA256** na fila SQS, e a TV Box puxa as mensagens de saída a cada 10 segundos.

Cada comando precisa passar por **5 barreiras** antes de executar:

1. **Validade temporal curta:** janela de expiração de 60 segundos (`-30s <= idade <= 60s`).
2. **Assinatura HMAC-SHA256:** chave simétrica de 256 bits compartilhada apenas entre a variável de ambiente da Lambda e `/etc/alexa-aws/comando-hmac.key` (`chmod 600`).
3. **Confirmação verbal assinada para desligar:** a Lambda só envia comando de desligamento quando a Alexa devolve `confirmationStatus == "CONFIRMED"` — e o campo `"confirmado": true` entra **dentro do payload assinado pelo HMAC**.
4. **Deduplicação e máquina de estados no SQLite:** cada mensagem carrega um UUID v4 único (`PENDENTE → EM_EXECUCAO → CONCLUIDO / FALHOU / INCERTO`). Operações `INCERTO` nunca são reexecutadas automaticamente.
5. **IAM de menor privilégio:** a Lambda só tem permissão `sqs:SendMessage`; o usuário da TV Box só tem `ReceiveMessage`, `DeleteMessage` e `GetQueueAttributes`.

Tudo operando dentro do **AWS Free Tier** (com orçamento de gasto zero configurado).

---

## 5. Três bugs reais que só apareceram no mundo físico

Se você está construindo algo parecido, estas três lições economizam horas de depuração:

> **“No simulador funcionava 100% do tempo. No dispositivo físico, a Alexa ligava as luzes do escritório em vez de chamar a minha skill.”**

1. **A armadilha da Alexa+ (Acesso Antecipado):** durante os testes no Echo Show 8, os comandos de voz nunca chegavam na Lambda — zero registros no SQLite e respostas genéricas que não existiam no código. O simulador do Developer Console funcionava perfeitamente. A causa empírica: o Echo estava inscrito em **Alexa+ Acesso Antecipado**. Ao voltar o dispositivo para a **Alexa clássica**, 100% dos comandos (consultar, ligar e desligar ambos os hosts) passaram a funcionar de primeira. **Nunca declare uma skill concluída sem testar no dispositivo físico.**
2. **Hardening `ProtectHome=true` bloqueando SSH:** ao endurecer o consumidor SQS no systemd, desligar via SSH passou a falhar com estado `INCERTO`. O motivo: `ProtectHome=true` impedia o serviço de ler as chaves privadas em `/root/.ssh`. A solução limpa foi um drop-in dedicado com `ProtectHome=read-only`.
3. **Colisão de intents de voz:** dizer *"consultar Server"* caía em `LigarComputadorIntent` e ligava a máquina. Adicionar 10 variações de frases de exemplo na `ConsultarStatusIntent` (*consultar, status, verificar, como está, está ligado*) eliminou o conflito.

---

## 6. Observabilidade LAN-Only e a homenagem Matrix em ASCII puro

Com toda a automação funcionando, faltava uma forma elegante de acompanhar a saúde da TV Box sem abrir terminal toda hora. Construí um **Painel Web Administrativo e de Telemetria** usando apenas a biblioteca padrão do Python (`ThreadingHTTPServer`), consumindo **~14,5 MiB de RAM** e **zero dependências externas**.

Por segurança, o painel:
- Escuta **exclusivamente no IP da LAN** (`:8780`) — fisicamente inacessível via Tailscale e nunca publicado no Funnel.
- É **estritamente somente leitura** (`POST`/`PUT`/`DELETE` retornam `HTTP 405`).
- Mantém o histórico dos últimos 15 minutos de CPU, temperatura SoC/DDR e RAM em um `deque` **em memória** — gerando gráficos SVG em tempo real com **zero desgaste de escrita no eMMC**.

E como o projeto se chama **Rede Bento**, adicionei uma assinatura pessoal tanto na abertura web quanto no login SSH interativo: um retrato de **São Bento** renderizado em **caracteres ASCII puros** em chuva Matrix verde fósforo (*Crux Sacra Sit Mihi Lux*), além de 3 temas selecionáveis no painel (**Matrix**, **Escuro** e **Claro**).

*[Inserir imagem: `images/matrix-ascii-splash.jpg` — Legenda: Tela de abertura animada em Canvas 2D com caracteres ASCII puros formando o retrato de São Bento.]*

*[Inserir imagem: `images/dashboard-matrix.jpg` — Legenda: Painel Administrativo LAN no Tema Matrix — telemetria ao vivo, saúde dos serviços systemd e logs SSH/SQLite/journalctl.]*

*[Inserir imagem: `images/ssh-matrix-motd.jpg` — Legenda: Login interativo SSH na TV Box com MOTD em ASCII puro verde Matrix e status do sistema.]*

---

## 7. Código aberto, auditado e pronto para reutilizar

Antes de publicar no GitHub, mantive a documentação privada de manutenção completamente separada do repositório público e criei um **script auditor automático** (`scripts/audit-public.py`) que varre todos os arquivos e o histórico Git para garantir zero vazamento de IPs reais, MACs, tokens, chaves ou dados pessoais.

Todo o código sanitizado — scripts WOL/SSH, Bot Telegram, API de Status, Consumidor SQS + HMAC + SQLite, AWS Lambda, modelo JSON da Skill Alexa, Painel Web completo, MOTD SSH Matrix e o vídeo de 44s em túnel 3D — está aberto no GitHub (em inglês e português):

👉 **[github.com/paulosrl/tvbox-linux-controller](https://github.com/paulosrl/tvbox-linux-controller)**

*(Se você também já ressuscitou algum hardware parado para o seu homelab — ou já tropeçou em algum comportamento curioso da Alexa+ — conte nos comentários!)*
