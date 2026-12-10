import hashlib
import hmac
import json
from pathlib import Path

PERMISSOES = "/etc/alexa-aws/controle-permissoes.json"
SEGREDO = "/etc/alexa-aws/comando-hmac.key"
HOSTS_PERMITIDOS = ("Desktop", "Server")


def assinatura(dados):
    campos = ("id", "tipo", "executar", "computador", "operacao", "criado_em")
    mensagem = {campo: dados.get(campo) for campo in campos}

    if dados.get("operacao") == "desligar":
        mensagem["confirmado"] = dados.get("confirmado")

    conteudo = json.dumps(
        mensagem, sort_keys=True, separators=(",", ":"), ensure_ascii=False
    ).encode("utf-8")

    chave = bytes.fromhex(Path(SEGREDO).read_text(encoding="utf-8").strip())
    return hmac.new(chave, conteudo, hashlib.sha256).hexdigest()


def autorizar(dados):
    if not isinstance(dados, dict):
        return False, "Formato invalido"

    with open(PERMISSOES, encoding="utf-8") as f:
        config = json.load(f)

    if config.get("modo") != "REAL":
        return False, "Modo real desabilitado"

    if dados.get("tipo") != "REAL":
        return False, "Tipo nao autorizado"

    if dados.get("executar") is not True:
        return False, "Execucao nao autorizada"

    computador = dados.get("computador")
    operacao = dados.get("operacao")

    if computador not in HOSTS_PERMITIDOS:
        return False, "Computador desconhecido"

    if operacao not in ("ligar", "desligar"):
        return False, "Operacao desconhecida"

    regras = config.get("computadores", {}).get(computador, {})
    if regras.get(operacao) is not True:
        return False, "Operacao bloqueada"

    recebida = dados.get("assinatura")
    if not isinstance(recebida, str):
        return False, "Assinatura ausente"

    if not hmac.compare_digest(recebida, assinatura(dados)):
        return False, "Assinatura invalida"

    if operacao == "desligar":
        if config.get("exigir_confirmacao_desligamento") is not True:
            return False, "Confirmacao obrigatoria desativada"
        if dados.get("confirmado") is not True:
            return False, "Confirmacao ausente"

    return True, "Autorizado"
