import hmac
import json
import socket
import time
from collections import deque
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlparse

COMPUTADORES = {
    "Desktop": ("192.0.2.20", 22),
    "Server": ("192.0.2.30", 22),
}

REQUISICOES = deque()
LIMITE = 30
JANELA = 60


class Handler(BaseHTTPRequestHandler):
    def setup(self):
        super().setup()
        self.connection.settimeout(5)

    def autenticado(self):
        token_arquivo = Path("/etc/alexa-status-api/token")
        token_esperado = token_arquivo.read_text(encoding="utf-8").strip()
        token_recebido = self.headers.get("Authorization", "")

        if not token_recebido.startswith("Bearer "):
            return False

        return hmac.compare_digest(token_recebido[7:], token_esperado)

    def do_GET(self):
        if not self.autenticado():
            return self.responder(401, {"erro": "Nao autorizado"})

        agora = time.monotonic()
        while REQUISICOES and agora - REQUISICOES[0] >= JANELA:
            REQUISICOES.popleft()

        if len(REQUISICOES) >= LIMITE:
            return self.responder(429, {"erro": "Limite de requisicoes excedido"})

        REQUISICOES.append(agora)

        url = urlparse(self.path)
        if url.path != "/status":
            return self.responder(404, {"erro": "Rota desconhecida"})

        parametros = parse_qs(url.query)
        computador = parametros.get("computador", [None])[0]

        if computador not in COMPUTADORES:
            return self.responder(400, {"erro": "Computador invalido"})

        host, porta = COMPUTADORES[computador]
        try:
            with socket.create_connection((host, porta), timeout=2):
                estado = "ligado"
        except OSError:
            estado = "desligado ou indisponivel"

        self.responder(200, {"computador": computador, "estado": estado})

    def responder(self, codigo, dados):
        corpo = json.dumps(dados).encode("utf-8")
        self.send_response(codigo)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(corpo)))
        self.end_headers()
        self.wfile.write(corpo)


if __name__ == "__main__":
    servidor = HTTPServer(("127.0.0.1", 8765), Handler)
    print("LOCAL STATUS API STARTED", flush=True)
    servidor.serve_forever()
