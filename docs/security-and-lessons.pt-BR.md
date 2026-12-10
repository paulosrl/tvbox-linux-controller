# Segurança e Lições Aprendidas

**Idioma:** [🇺🇸 English](security-and-lessons.md) | 🇧🇷 Português

## Controles de Segurança
- **Sem redirecionamento de portas no roteador:** consultas de status usam HTTPS via Tailscale Funnel (`443 -> 127.0.0.1:8765`); comandos de energia são puxados de saída pelo `controller` a partir do AWS SQS.
- **Endurecimento da API de status:** usuário dedicado sem privilégios, token Bearer de 256 bits comparado com `hmac.compare_digest`, rate limit em memória (30 req / 60 s), timeout de socket de 5 s, allowlist estrita de hosts e hardening systemd (`ProtectSystem=strict`, `PrivateDevices=true`, capacidades removidas).
- **Comandos de energia assinados:** cada mensagem SQS é assinada com HMAC-SHA256 usando chave de 256 bits. Comandos de desligamento exigem `confirmationStatus == "CONFIRMED"` na Alexa e incluem `"confirmado": true` dentro da assinatura HMAC.
- **Proteção contra replay e duplicidade:** mensagens expiram em 60 s (`-30 s <= idade <= 60 s`), UUID v4 como chave primária no SQLite evita reexecução e estados `INCERTO` nunca são repetidos automaticamente.
- **Painel Administrativo restrito à LAN:** escuta exclusivamente no IP LAN do `controller` (`192.0.2.10:8780`), valida faixa CIDR da LAN (`403` fora dela), bloqueia métodos de escrita (`405`), roda com `ProtectSystem=strict` e nunca lê arquivos de segredos.
- **Chaves SSH dedicadas e menor privilégio:** uma chave ED25519 por máquina alvo, firewall SSH do Windows restrito ao IP do `controller` e `sudoers.d` no Linux liberando apenas `reboot` e `poweroff`.

## Principais Lições Aprendidas
1. **Alexa+ (Acesso Antecipado) quebra skills personalizadas:** os comandos funcionavam no simulador do Developer Console, mas não chegavam à Lambda/SQS pelo Echo físico com Alexa+. Voltar o Echo para a **Alexa clássica** resolveu imediatamente.
2. **Desambiguação de intents:** frases curtas como *"consultar servidor"* caíam na intent de ligar até adicionarmos ~10 frases de exemplo explícitas na intent de consulta.
3. **`ProtectHome=true` no systemd bloqueia `/root/.ssh`:** use um drop-in dedicado (`ProtectHome=read-only`) na unidade do consumidor SQS para permitir leitura das chaves SSH sem liberar escrita.
4. **`shutdown.exe /f` no Windows:** fecha programas abertos sem salvar — avalie remover `/f` ou aumentar o tempo de aviso conforme sua preferência.
5. **Auditoria pré-push:** execute sempre `python3 scripts/audit-public.py` para auditar arquivos e todo o histórico Git antes de publicar.
