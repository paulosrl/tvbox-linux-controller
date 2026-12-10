import sqlite3
from datetime import datetime, timezone

BANCO = "/var/lib/alexa-sqs/comandos.db"
HOSTS_PERMITIDOS = ("Desktop", "Server")

ESTADOS = {"PENDENTE", "EM_EXECUCAO", "CONCLUIDO", "FALHOU", "INCERTO", "SIMULADO"}

TRANSICOES = {
    "PENDENTE": {"EM_EXECUCAO", "FALHOU"},
    "EM_EXECUCAO": {"CONCLUIDO", "FALHOU", "INCERTO"},
    "CONCLUIDO": set(),
    "FALHOU": set(),
    "INCERTO": set(),
    "SIMULADO": set(),
}


def agora():
    return datetime.now(timezone.utc).isoformat()


def registrar_pendente(identificador, operacao, computador):
    if not isinstance(identificador, str) or not identificador:
        raise ValueError("Identificador invalido")
    if operacao not in ("ligar", "desligar", "status"):
        raise ValueError("Operacao invalida")
    if computador not in HOSTS_PERMITIDOS:
        raise ValueError("Computador invalido")

    with sqlite3.connect(BANCO, timeout=10) as conexao:
        cursor = conexao.execute(
            """
            INSERT OR IGNORE INTO comandos
            (id, operacao, computador, recebido_em, status)
            VALUES (?, ?, ?, ?, ?)
            """,
            (identificador, operacao, computador, agora(), "PENDENTE"),
        )
        return cursor.rowcount == 1


def consultar_estado(identificador):
    with sqlite3.connect(BANCO, timeout=10) as conexao:
        resultado = conexao.execute(
            "SELECT status FROM comandos WHERE id = ?", (identificador,)
        ).fetchone()
    return resultado[0] if resultado else None


def alterar_estado(identificador, novo_estado):
    if novo_estado not in ESTADOS:
        raise ValueError("Estado desconhecido")

    with sqlite3.connect(BANCO, timeout=10) as conexao:
        atual = conexao.execute(
            "SELECT status FROM comandos WHERE id = ?", (identificador,)
        ).fetchone()
        if atual is None:
            return False
        estado_atual = atual[0]
        if novo_estado not in TRANSICOES.get(estado_atual, set()):
            return False
        cursor = conexao.execute(
            "UPDATE comandos SET status = ? WHERE id = ? AND status = ?",
            (novo_estado, identificador, estado_atual),
        )
        return cursor.rowcount == 1


def recuperar_interrompidos():
    with sqlite3.connect(BANCO, timeout=10) as conexao:
        cursor = conexao.execute(
            "UPDATE comandos SET status = 'INCERTO' WHERE status = 'EM_EXECUCAO'"
        )
        return cursor.rowcount


def registrar_resultado(identificador, resultado):
    if not isinstance(resultado, str):
        raise ValueError("Resultado invalido")
    with sqlite3.connect(BANCO, timeout=10) as conexao:
        cursor = conexao.execute(
            "UPDATE comandos SET resultado = ? WHERE id = ? AND status = 'EM_EXECUCAO'",
            (resultado, identificador),
        )
        return cursor.rowcount == 1
