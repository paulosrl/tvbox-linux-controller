import json
import os
import sqlite3
import uuid
from datetime import datetime, timezone

import boto3
import boot_tracker
import estados
from autorizacao import autorizar
from controle import executar_autorizado_detalhado, executar_controle

REGIAO = os.environ.get("AWS_REGION", "us-east-2")
FILA = os.environ.get("SQS_QUEUE_NAME", "alexa-power-commands")
HOSTS_PERMITIDOS = ("Desktop", "Server")

estados.BANCO = "/var/lib/alexa-sqs/comandos.db"

sqs = boto3.client("sqs", region_name=REGIAO)


def validar_base(dados):
    if not isinstance(dados, dict):
        return False, "Formato invalido"
    if dados.get("computador") not in HOSTS_PERMITIDOS:
        return False, "Computador desconhecido"
    if dados.get("operacao") not in ("ligar", "desligar", "status"):
        return False, "Operacao desconhecida"

    try:
        identificador = dados["id"]
        if not isinstance(identificador, str) or str(uuid.UUID(identificador)) != identificador:
            return False, "ID invalido"

        criado = datetime.fromisoformat(dados["criado_em"])
        if criado.tzinfo is None:
            return False, "Data sem fuso"

        idade = (datetime.now(timezone.utc) - criado.astimezone(timezone.utc)).total_seconds()
        if not -30 <= idade <= 60:
            return False, "Mensagem expirada"
    except (KeyError, ValueError, TypeError, AttributeError):
        return False, "Identificador ou data invalida"

    return True, "Valido"


def validar(dados):
    valido, motivo = validar_base(dados)
    if not valido:
        return False, motivo

    if dados.get("tipo") == "TESTE":
        if dados.get("executar") is not False:
            return False, "Teste invalido"
        return True, "Teste valido"

    if dados.get("tipo") == "REAL":
        if dados.get("computador") not in HOSTS_PERMITIDOS or dados.get("operacao") not in ("ligar", "desligar"):
            return False, "Operacao real bloqueada"
        return autorizar(dados)

    return False, "Tipo nao permitido"


def processar(dados):
    identificador = dados["id"]
    novo = estados.registrar_pendente(identificador, dados["operacao"], dados["computador"])

    if not novo:
        atual = estados.consultar_estado(identificador)
        print("Mensagem duplicada:", atual)
        return atual in ("CONCLUIDO", "FALHOU", "SIMULADO")

    if not estados.alterar_estado(identificador, "EM_EXECUCAO"):
        return False

    real = dados["tipo"] == "REAL"
    tracker = None
    try:
        if real:
            permitido, motivo = autorizar(dados)
            if not permitido:
                resultado = motivo
                final = "FALHOU"
            else:
                if dados["operacao"] == "ligar":
                    try:
                        tracker = boot_tracker.BootTracker()
                        tracker.start(identificador, dados["computador"], boot_tracker.timeout_seconds())
                    except (sqlite3.Error, OSError, ValueError) as erro:
                        print("Falha ao iniciar rastreamento:", type(erro).__name__)
                        tracker = None
                resultado, detalhe = executar_autorizado_detalhado(dados["computador"], dados["operacao"])
                if tracker is not None:
                    try:
                        if resultado != "Comando executado":
                            tracker.fail(identificador, "wol_failed")
                        elif detalhe == "ja_ligado":
                            tracker.already_online(identificador)
                        else:
                            tracker.advance(identificador, "wol_sent")
                    except sqlite3.Error as erro:
                        print("Falha ao atualizar rastreamento:", type(erro).__name__)
                final = "CONCLUIDO" if resultado == "Comando executado" else "INCERTO"
        else:
            resultado = executar_controle(dados["computador"], dados["operacao"])
            final = (
                "FALHOU"
                if resultado in (
                    "Operacao bloqueada pelas permissoes",
                    "Modo nao autorizado",
                    "Computador desconhecido",
                    "Operacao nao autorizada",
                )
                else "CONCLUIDO"
            )
    except Exception as erro:
        print("Falha de processamento:", type(erro).__name__)
        resultado = "Resultado incerto"
        final = "INCERTO"

    if not estados.registrar_resultado(identificador, resultado):
        return False
    if not estados.alterar_estado(identificador, final):
        return False

    print("Host:", dados["computador"], "| Op:", dados["operacao"], "| Final:", final)
    return final in ("CONCLUIDO", "FALHOU")


def main():
    recuperados = estados.recuperar_interrompidos()
    if recuperados:
        print("Operacoes incertas:", recuperados)

    conta = boto3.client("sts", region_name=REGIAO).get_caller_identity()["Account"]
    url = f"https://sqs.{REGIAO}.amazonaws.com/{conta}/{FILA}"

    resposta = sqs.receive_message(
        QueueUrl=url,
        MaxNumberOfMessages=1,
        WaitTimeSeconds=5,
        VisibilityTimeout=120,
    )

    for mensagem in resposta.get("Messages", []):
        try:
            dados = json.loads(mensagem["Body"])
            valido, motivo = validar(dados)
            if not valido:
                print("Mensagem rejeitada:", motivo)
                continue
            if processar(dados):
                sqs.delete_message(QueueUrl=url, ReceiptHandle=mensagem["ReceiptHandle"])
                print("Mensagem removida do SQS")
        except (ValueError, TypeError, KeyError) as erro:
            print("Mensagem invalida:", type(erro).__name__)
        except sqlite3.Error:
            print("Erro SQLite")
            raise


if __name__ == "__main__":
    main()
