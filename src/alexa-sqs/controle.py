import json
import socket

import controle_real

PERMISSOES_ARQUIVO = "/etc/alexa-aws/controle-permissoes.json"

COMPUTADORES = {
    "Desktop": {"host": "192.0.2.20", "porta": 22},
    "Server": {"host": "192.0.2.30", "porta": 22},
}

OPERACOES = ("ligar", "desligar", "status")


def carregar_permissoes():
    with open(PERMISSOES_ARQUIVO, encoding="utf-8") as arquivo:
        return json.load(arquivo)


def validar_comando(computador, operacao):
    if computador not in COMPUTADORES:
        return False, "Computador desconhecido"
    if operacao not in OPERACOES:
        return False, "Operacao nao autorizada"
    return True, "Comando valido"


def consultar_status(computador):
    valido, _ = validar_comando(computador, "status")
    if not valido:
        return "desconhecido"
    destino = COMPUTADORES[computador]
    try:
        with socket.create_connection((destino["host"], destino["porta"]), timeout=2):
            return "ligado"
    except OSError:
        return "desligado ou indisponivel"


def executar_controle(computador, operacao):
    valido, motivo = validar_comando(computador, operacao)
    if not valido:
        return motivo
    permissoes = carregar_permissoes()
    if permissoes.get("modo") != "SIMULACAO":
        return "Modo nao autorizado"
    regras = permissoes.get("computadores", {}).get(computador, {})
    if not regras.get(operacao, False):
        return "Operacao bloqueada pelas permissoes"
    if operacao == "status":
        return consultar_status(computador)
    return f"SIMULACAO: {operacao} {computador}. Nenhuma acao real executada."


def executar_autorizado(computador, operacao):
    return executar_autorizado_detalhado(computador, operacao)[0]


def executar_autorizado_detalhado(computador, operacao):
    if computador not in COMPUTADORES or operacao not in ("ligar", "desligar"):
        return "Operacao real bloqueada", ""
    permissoes = carregar_permissoes()
    if permissoes.get("modo") != "REAL":
        return "Modo real desabilitado", ""
    regras = permissoes.get("computadores", {}).get(computador, {})
    if regras.get(operacao) is not True:
        return "Operacao bloqueada pelas permissoes", ""
    return controle_real.executar_detalhado(computador, operacao)
