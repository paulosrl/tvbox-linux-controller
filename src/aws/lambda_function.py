import hashlib
import hmac
import json
import os
import urllib.error
import urllib.request
import uuid
from datetime import datetime, timezone
from urllib.parse import urlencode

import boto3


# ============================================================
# CONFIGURACOES
# ============================================================

REGIAO = os.environ.get("AWS_REGION", "us-east-2")

SQS_QUEUE_URL = os.environ["SQS_QUEUE_URL"]
STATUS_API_URL = os.environ["STATUS_API_URL"].rstrip("/")
STATUS_API_TOKEN = os.environ["STATUS_API_TOKEN"]
COMMAND_HMAC_KEY = os.environ["COMMAND_HMAC_KEY"]

sqs = boto3.client("sqs", region_name=REGIAO)

INTENCOES = {
    "LigarComputadorIntent": "ligar",
    "DesligarComputadorIntent": "desligar",
    "ConsultarStatusIntent": "status",
}

COMPUTADORES = {"Desktop", "Server"}


# ============================================================
# RESPOSTAS DA ALEXA
# ============================================================

def responder(texto, encerrar=False):
    return {
        "version": "1.0",
        "response": {
            "outputSpeech": {
                "type": "PlainText",
                "text": texto,
            },
            "shouldEndSession": encerrar,
        },
    }


# ============================================================
# IDENTIFICACAO DO COMPUTADOR
# ============================================================

def identificar_computador(intent):
    slots = intent.get("slots") or {}
    slot = slots.get("computador") or {}

    resolucoes = (
        (slot.get("resolutions") or {})
        .get("resolutionsPerAuthority") or []
    )

    for resolucao in resolucoes:
        status = (resolucao.get("status") or {}).get("code")
        if status != "ER_SUCCESS_MATCH":
            continue

        for item in resolucao.get("values") or []:
            nome = (item.get("value") or {}).get("name")
            if nome in COMPUTADORES:
                return nome

    return None


# ============================================================
# CONSULTA DE STATUS HTTPS
# ============================================================

def consultar_status_https(computador):
    if computador not in COMPUTADORES:
        return None

    url = f"{STATUS_API_URL}/status?" + urlencode({"computador": computador})

    requisicao = urllib.request.Request(
        url,
        headers={"Authorization": f"Bearer {STATUS_API_TOKEN}"},
        method="GET",
    )

    try:
        with urllib.request.urlopen(requisicao, timeout=3) as resposta:
            dados = json.load(resposta)

        if dados.get("computador") != computador:
            return None

        estado = dados.get("estado")
        if estado in ("ligado", "desligado ou indisponivel"):
            return estado

    except (urllib.error.URLError, TimeoutError, OSError, ValueError):
        return None

    return None


# ============================================================
# ASSINATURA HMAC-SHA256
# ============================================================

def assinar_mensagem(dados):
    campos = ("id", "tipo", "executar", "computador", "operacao", "criado_em")
    mensagem = {campo: dados.get(campo) for campo in campos}

    # A confirmacao integra a assinatura somente nos desligamentos.
    if dados.get("operacao") == "desligar":
        mensagem["confirmado"] = dados.get("confirmado")

    conteudo = json.dumps(
        mensagem,
        sort_keys=True,
        separators=(",", ":"),
        ensure_ascii=False,
    ).encode("utf-8")

    chave = bytes.fromhex(COMMAND_HMAC_KEY)
    return hmac.new(chave, conteudo, hashlib.sha256).hexdigest()


# ============================================================
# ENVIO DE COMANDOS AO SQS
# ============================================================

def enviar_comando(computador, operacao, confirmado=False):
    if computador not in COMPUTADORES:
        raise ValueError("Computador nao autorizado")

    if operacao not in ("ligar", "desligar"):
        raise ValueError("Operacao nao autorizada")

    real = operacao == "ligar" or (operacao == "desligar" and confirmado is True)
    if not real:
        raise ValueError("Confirmacao obrigatoria")

    dados = {
        "id": str(uuid.uuid4()),
        "tipo": "REAL",
        "operacao": operacao,
        "computador": computador,
        "criado_em": datetime.now(timezone.utc).isoformat(),
        "executar": True,
    }

    if operacao == "desligar":
        dados["confirmado"] = True

    dados["assinatura"] = assinar_mensagem(dados)

    sqs.send_message(QueueUrl=SQS_QUEUE_URL, MessageBody=json.dumps(dados))
    return True


# ============================================================
# FUNCAO PRINCIPAL DA ALEXA
# ============================================================

def lambda_handler(event, context):
    request = event.get("request") or {}
    tipo = request.get("type")

    if tipo == "LaunchRequest":
        return responder(
            "Olá! Controle de computadores iniciado. "
            "Posso ligar, desligar ou consultar o Desktop e o Server."
        )

    if tipo == "SessionEndedRequest":
        return {"version": "1.0", "response": {}}

    if tipo != "IntentRequest":
        return responder("Não consegui processar a solicitação.")

    intent = request.get("intent") or {}
    nome = intent.get("name", "")

    if nome in ("AMAZON.StopIntent", "AMAZON.CancelIntent"):
        return responder("Até logo!", True)

    if nome == "AMAZON.HelpIntent":
        return responder(
            "Você pode pedir para ligar, desligar ou consultar o Desktop e o Server."
        )

    if nome not in INTENCOES:
        return responder("Não reconheci esse comando.")

    computador = identificar_computador(intent)
    if computador is None:
        return responder(
            "Não identifiquei o computador. Diga Desktop ou Server."
        )

    operacao = INTENCOES[nome]

    if operacao == "status":
        estado = consultar_status_https(computador)
        if estado == "ligado":
            return responder(f"O computador {computador} está ligado.", True)
        if estado == "desligado ou indisponivel":
            return responder(
                f"O computador {computador} está desligado ou indisponível na rede.",
                True,
            )
        return responder(
            f"Não consegui consultar o estado do computador {computador} neste momento.",
            True,
        )

    confirmado = False
    if operacao == "desligar":
        confirmacao = intent.get("confirmationStatus", "NONE")
        if confirmacao == "DENIED":
            return responder(f"Desligamento do {computador} cancelado.", True)
        if confirmacao != "CONFIRMED":
            return responder(
                f"O desligamento do {computador} não foi confirmado. Operação cancelada.",
                True,
            )
        confirmado = True

    try:
        enviar_comando(computador, operacao, confirmado)
    except Exception:
        print("ERRO: falha ao registrar comando SQS")
        return responder(
            "Não consegui registrar o comando. Tente novamente mais tarde.",
            True,
        )

    if operacao == "desligar":
        return responder(
            f"Desligamento do computador {computador} solicitado. Aguarde o encerramento.",
            True,
        )

    return responder(
        f"Comando para ligar o computador {computador} enviado. Aguarde a inicialização.",
        True,
    )
