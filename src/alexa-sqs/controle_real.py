import subprocess

COMANDOS = {
    "Desktop": {
        "ligar": ["/usr/local/bin/desktop-control.sh", "ligar"],
        "desligar": ["/usr/local/bin/desktop-control.sh", "desligar"],
    },
    "Server": {
        "ligar": ["/usr/local/bin/wake-server.sh"],
        "desligar": ["/usr/local/bin/shutdown-server.sh"],
    },
}


def executar(computador, operacao):
    return executar_detalhado(computador, operacao)[0]


def executar_detalhado(computador, operacao):
    comando = COMANDOS.get(computador, {}).get(operacao)
    if comando is None:
        return "Comando nao autorizado", ""

    try:
        resultado = subprocess.run(
            comando,
            capture_output=True,
            text=True,
            timeout=30,
            check=False,
        )
    except subprocess.TimeoutExpired:
        return "Tempo limite excedido", ""
    except OSError:
        return "Falha ao iniciar comando", ""

    if resultado.returncode != 0:
        print("RETURN CODE:", resultado.returncode)
        print("STDERR:", resultado.stderr.strip()[:500])
        return "Falha na execucao", ""

    return "Comando executado", resultado.stdout.strip()
