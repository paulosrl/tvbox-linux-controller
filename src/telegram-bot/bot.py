#!/usr/bin/env python3
"""
Rede Bento / TV Box Linux Controller - Telegram Bot (Python 3 stdlib only).
Controls Desktop (Windows) and Server (Linux) power/status via Wake-on-LAN & SSH.
"""

import json
import os
import shutil
import socket
import sqlite3
import subprocess
import time
import urllib.error
import urllib.request
import uuid
from datetime import datetime

try:
    import boot_tracker
except ModuleNotFoundError as erro:
    if erro.name != "boot_tracker":
        raise
    boot_tracker = None
    print("Rastreamento indisponivel: instale boot_tracker em /opt/alexa-sqs", flush=True)

TOKEN = os.environ["TELEGRAM_BOT_TOKEN"]
AUTHORIZED_USER_ID = int(os.environ["AUTHORIZED_CHAT_ID"])
CONTROLLER_IP = os.environ.get("CONTROLLER_IP", "192.0.2.10")
ROUTER_IP = os.environ.get("ROUTER_IP", "192.0.2.1")
DESKTOP_IP = os.environ.get("DESKTOP_IP", "192.0.2.20")
SERVER_IP = os.environ.get("SERVER_IP", "192.0.2.30")

API = f"https://api.telegram.org/bot{TOKEN}/"

TECLADO = {
    "keyboard": [
        [{"text": "🟢 Ligar Desktop"}, {"text": "📊 Status Desktop"}],
        [{"text": "🔄 Reiniciar Desktop"}, {"text": "🔴 Desligar Desktop"}],
        [{"text": "🚀 Ligar Server"}, {"text": "📊 Status Server"}],
        [{"text": "🔄 Reiniciar Server"}, {"text": "🔴 Desligar Server"}],
        [{"text": "🖥 Status Controller"}, {"text": "🌐 Status da internet"}],
        [{"text": "📡 Dispositivos online"}, {"text": "♻️ Reiniciar o bot"}],
        [{"text": "❓ Ajuda"}],
    ],
    "resize_keyboard": True,
    "is_persistent": True,
}

CONFIRMAR_BOT = {
    "inline_keyboard": [[
        {"text": "✅ Confirmar", "callback_data": "confirmar_bot"},
        {"text": "❌ Cancelar", "callback_data": "cancelar"},
    ]]
}
CONFIRMAR_REINICIO_DESKTOP = {
    "inline_keyboard": [[
        {"text": "✅ Reiniciar", "callback_data": "confirmar_reinicio_desktop"},
        {"text": "❌ Cancelar", "callback_data": "cancelar"},
    ]]
}
CONFIRMAR_DESLIGAR_DESKTOP = {
    "inline_keyboard": [[
        {"text": "✅ Desligar", "callback_data": "confirmar_desligar_desktop"},
        {"text": "❌ Cancelar", "callback_data": "cancelar"},
    ]]
}
CONFIRMAR_REINICIO_SERVER = {
    "inline_keyboard": [[
        {"text": "✅ Reiniciar Server", "callback_data": "confirmar_reinicio_server"},
        {"text": "❌ Cancelar", "callback_data": "cancelar"},
    ]]
}
CONFIRMAR_DESLIGAR_SERVER = {
    "inline_keyboard": [[
        {"text": "✅ Desligar Server", "callback_data": "confirmar_desligar_server"},
        {"text": "❌ Cancelar", "callback_data": "cancelar"},
    ]]
}


def api(metodo, timeout_http=50, **dados):
    payload = {k: v for k, v in dados.items() if v is not None}
    req = urllib.request.Request(
        API + metodo,
        data=json.dumps(payload).encode("utf-8"),
        headers={"Content-Type": "application/json"},
    )
    with urllib.request.urlopen(req, timeout=timeout_http) as resp:
        return json.load(resp)


def responder(chat, texto, teclado=TECLADO):
    api("sendMessage", chat_id=chat, text=texto, reply_markup=teclado)


def responder_callback(callback_id, texto=None):
    api("answerCallbackQuery", callback_query_id=callback_id, text=texto)


def editar(chat, message_id, texto):
    api("editMessageText", chat_id=chat, message_id=message_id, text=texto)


def executar(comando, timeout=30):
    return subprocess.run(comando, text=True, capture_output=True, timeout=timeout, check=False)


def porta_aberta(host, porta=22, timeout=2):
    try:
        with socket.create_connection((host, porta), timeout=timeout):
            return True
    except OSError:
        return False


def esperar_host(ip, quer_ligado, limite=120):
    fim = time.time() + limite
    while time.time() < fim:
        if porta_aberta(ip, 22, 2) == quer_ligado:
            return True
        time.sleep(5)
    return False


def iniciar_rastreamento(computador):
    if boot_tracker is None:
        return None, None
    try:
        tracker = boot_tracker.BootTracker()
        identifier = str(uuid.uuid4())
        tracker.start(identifier, computador, boot_tracker.timeout_seconds())
        return tracker, identifier
    except (sqlite3.Error, OSError, ValueError) as erro:
        print(f"Falha ao iniciar rastreamento: {type(erro).__name__}", flush=True)
        return None, None


def atualizar_rastreamento(tracker, identifier, action, *args):
    if tracker is not None:
        try:
            getattr(tracker, action)(identifier, *args)
        except sqlite3.Error as erro:
            print(f"Falha ao atualizar rastreamento: {type(erro).__name__}", flush=True)


def ligar_desktop(chat):
    tracker, identifier = iniciar_rastreamento("Desktop")
    if porta_aberta(DESKTOP_IP):
        atualizar_rastreamento(tracker, identifier, "already_online")
        responder(chat, "✅ O Desktop já está ligado.")
        return
    res = executar(["/usr/local/bin/desktop-control.sh", "ligar"])
    if res.returncode != 0:
        atualizar_rastreamento(tracker, identifier, "fail", "wol_failed")
    elif res.stdout.strip() == "ja_ligado":
        atualizar_rastreamento(tracker, identifier, "already_online")
    else:
        atualizar_rastreamento(tracker, identifier, "advance", "wol_sent")
    if res.returncode != 0:
        responder(chat, "❌ Não consegui enviar o sinal Wake-on-LAN.")
        return
    responder(chat, "⏳ Sinal enviado. Aguardando o Desktop iniciar...")
    if esperar_host(DESKTOP_IP, True, 120):
        responder(chat, "✅ Desktop ligado e serviço SSH disponível.")
    else:
        responder(chat, "⚠️ O Desktop não respondeu pela porta SSH em 120 segundos.")


def reiniciar_desktop(chat):
    if not porta_aberta(DESKTOP_IP):
        responder(chat, "⚫ O Desktop está desligado.")
        return
    res = executar(["/usr/local/bin/desktop-control.sh", "reiniciar"])
    if res.returncode != 0:
        responder(chat, "❌ Não consegui solicitar a reinicialização.")
        return
    responder(chat, "🔄 Reinicialização solicitada. Aguardando o Desktop voltar...")
    caiu = esperar_host(DESKTOP_IP, False, 60)
    voltou = esperar_host(DESKTOP_IP, True, 180) if caiu else False
    if voltou:
        responder(chat, "✅ Desktop reiniciado e disponível novamente.")
    elif caiu:
        responder(chat, "⚠️ O Desktop desligou para reiniciar, mas ainda não voltou.")
    else:
        responder(chat, "⚠️ Não consegui confirmar o início da reinicialização.")


def desligar_desktop(chat):
    if not porta_aberta(DESKTOP_IP):
        responder(chat, "⚫ O Desktop já está desligado.")
        return
    res = executar(["/usr/local/bin/desktop-control.sh", "desligar"])
    if res.returncode != 0:
        responder(chat, "❌ Não consegui solicitar o desligamento.")
        return
    responder(chat, "🔴 Desligamento solicitado. Aguardando confirmação...")
    if esperar_host(DESKTOP_IP, False, 90):
        responder(chat, "✅ Desktop desligado.")
    else:
        responder(chat, "⚠️ O Desktop ainda responde pela porta SSH.")


def ligar_server(chat):
    tracker, identifier = iniciar_rastreamento("Server")
    if porta_aberta(SERVER_IP):
        atualizar_rastreamento(tracker, identifier, "already_online")
        responder(chat, "✅ O Server já está ligado.")
        return
    res = executar(["/usr/local/bin/wake-server.sh"])
    if res.returncode == 0:
        atualizar_rastreamento(tracker, identifier, "advance", "wol_sent")
    else:
        atualizar_rastreamento(tracker, identifier, "fail", "wol_failed")
    if res.returncode != 0:
        responder(chat, "❌ Não consegui enviar o Wake-on-LAN para o Server.")
        return
    responder(chat, "⏳ Wake-on-LAN enviado. Aguardando o Server iniciar...")
    if esperar_host(SERVER_IP, True, 180):
        responder(chat, "✅ Server ligado e SSH disponível.")
    else:
        responder(chat, "⚠️ O Server não respondeu pela porta SSH em 180 segundos.")


def status_server(chat):
    if not porta_aberta(SERVER_IP):
        responder(chat, "⚫ Server desligado ou SSH indisponível.")
        return
    res = executar(["/usr/local/bin/status-server.sh"])
    if res.returncode != 0:
        responder(chat, "❌ Não consegui consultar o status do Server.")
        return
    responder(chat, "🖥 STATUS DO SERVER\n\n" + res.stdout.strip())


def reiniciar_server(chat):
    if not porta_aberta(SERVER_IP):
        responder(chat, "⚫ O Server está desligado.")
        return
    res = executar(["/usr/local/bin/reboot-server.sh"])
    if res.returncode != 0:
        responder(chat, "❌ Não consegui solicitar a reinicialização do Server.")
        return
    responder(chat, "🔄 Reinicialização solicitada. Aguardando o Server voltar...")
    caiu = esperar_host(SERVER_IP, False, 60)
    voltou = esperar_host(SERVER_IP, True, 180) if caiu else False
    if voltou:
        responder(chat, "✅ Server reiniciado e disponível novamente.")
    elif caiu:
        responder(chat, "⚠️ O Server iniciou a reinicialização, mas ainda não voltou.")
    else:
        responder(chat, "⚠️ Não consegui confirmar a reinicialização do Server.")


def desligar_server(chat):
    if not porta_aberta(SERVER_IP):
        responder(chat, "⚫ O Server já está desligado.")
        return
    res = executar(["/usr/local/bin/shutdown-server.sh"])
    if res.returncode != 0:
        responder(chat, "❌ Não consegui solicitar o desligamento do Server.")
        return
    responder(chat, "🔴 Desligamento solicitado. Aguardando confirmação...")
    if esperar_host(SERVER_IP, False, 90):
        responder(chat, "✅ Server desligado.")
    else:
        responder(chat, "⚠️ O Server ainda responde pela porta SSH.")


def temperatura():
    valores = []
    pasta = "/sys/class/thermal"
    try:
        for nome in os.listdir(pasta):
            if not nome.startswith("thermal_zone"):
                continue
            try:
                with open(os.path.join(pasta, nome, "temp"), encoding="utf-8") as fh:
                    valores.append(int(fh.read().strip()) / 1000.0)
            except (OSError, ValueError):
                pass
    except OSError:
        pass
    return max(valores) if valores else None


def status_controller():
    uso = shutil.disk_usage("/")
    temp_c = temperatura()
    uptime = executar(["uptime", "-p"]).stdout.strip()
    mem = executar(["free", "-m"]).stdout.splitlines()
    cols = mem[1].split() if len(mem) > 1 else []
    usada = cols[2] if len(cols) > 2 else "?"
    total = cols[1] if len(cols) > 1 else "?"
    ts_ip = executar(["tailscale", "ip", "-4"]).stdout.strip() or "indisponível"
    temp_txt = f"{temp_c:.1f} °C" if temp_c is not None else "indisponível"
    return (
        "🖥 STATUS DO CONTROLLER\n\n"
        f"Hostname: {socket.gethostname()}\n"
        f"Uptime: {uptime}\n"
        f"Temperatura: {temp_txt}\n"
        f"Memória: {usada} MiB / {total} MiB\n"
        f"Disco: {uso.used / 1024**3:.1f} GiB / {uso.total / 1024**3:.1f} GiB\n"
        f"IP local: {CONTROLLER_IP}\n"
        f"Tailscale: {ts_ip}\n"
        f"Data: {datetime.now().strftime('%d/%m/%Y %H:%M:%S')}"
    )


def status_internet():
    inicio = time.monotonic()
    dns_ok = False
    https_ok = False
    try:
        socket.getaddrinfo("api.telegram.org", 443)
        dns_ok = True
    except OSError:
        pass
    if dns_ok:
        try:
            with urllib.request.urlopen("https://api.telegram.org", timeout=8) as r:
                https_ok = r.status in (200, 302)
        except urllib.error.HTTPError as err:
            https_ok = err.code in (200, 302, 404)
        except OSError:
            pass
    latencia = int((time.monotonic() - inicio) * 1000)
    ts_ok = executar(["tailscale", "status"]).returncode == 0
    return (
        "🌐 STATUS DA INTERNET\n\n"
        f"DNS: {'✅ OK' if dns_ok else '❌ Falhou'}\n"
        f"HTTPS: {'✅ OK' if https_ok else '❌ Falhou'}\n"
        f"Teste: {latencia} ms\n"
        f"Tailscale: {'✅ Ativo' if ts_ok else '❌ Indisponível'}"
    )


def dispositivos_online():
    res = executar(["arp-scan", "--interface=eth0", "--localnet", "--plain"], timeout=20)
    linhas, vistos = [], set()
    for linha in res.stdout.splitlines():
        partes = linha.split("\t")
        if len(partes) < 2:
            continue
        ip, mac = partes[0].strip(), partes[1].strip().lower()
        fab = partes[2].strip() if len(partes) > 2 else "Desconhecido"
        if (ip, mac) in vistos:
            continue
        vistos.add((ip, mac))
        nome = {ROUTER_IP: "Router", DESKTOP_IP: "Desktop", SERVER_IP: "Server", CONTROLLER_IP: "Controller"}.get(ip, "")
        desc = f" — {nome}" if nome else ""
        linhas.append(f"• {ip} — {mac}{desc}\n  {fab}")
    if not linhas:
        return "📡 Nenhum dispositivo respondeu à varredura."
    exibidas = linhas[:15]
    restante = len(linhas) - len(exibidas)
    texto = f"📡 DISPOSITIVOS ONLINE: {len(linhas)}\n\n" + "\n".join(exibidas)
    if restante:
        texto += f"\n\n… e mais {restante} dispositivo(s)."
    return texto


def ajuda():
    return (
        "❓ AJUDA — Rede Bento Controller Bot\n\n"
        "🟢 Ligar Desktop / 🚀 Ligar Server: envia Wake-on-LAN.\n"
        "📊 Status Desktop / Status Server: consulta porta SSH e status.\n"
        "🔄 Reiniciar / 🔴 Desligar: pede confirmação inline antes de executar.\n"
        "🖥 Status Controller: temperatura, memória, disco, uptime e Tailscale.\n"
        "🌐 Status da internet: testa DNS, HTTPS e Tailscale.\n"
        "📡 Dispositivos online: varredura LAN via arp-scan.\n"
        "♻️ Reiniciar o bot: reinicia o serviço systemd.\n\n"
        "Apenas o proprietário autorizado pode usar estes comandos."
    )


def tratar_mensagem(mensagem):
    if mensagem.get("from", {}).get("id") != AUTHORIZED_USER_ID:
        return
    chat = mensagem["chat"]["id"]
    texto = (mensagem.get("text") or "").strip().lower()

    if texto in ("🟢 ligar desktop", "ligar desktop"):
        ligar_desktop(chat)
    elif "status desktop" in texto:
        responder(chat, "🟢 Desktop ligado." if porta_aberta(DESKTOP_IP) else "⚫ Desktop desligado.")
    elif "reiniciar desktop" in texto:
        responder(chat, "⚠️ Reiniciar o Desktop agora?", CONFIRMAR_REINICIO_DESKTOP)
    elif "desligar desktop" in texto:
        responder(chat, "⚠️ Desligar o Desktop agora?", CONFIRMAR_DESLIGAR_DESKTOP)
    elif texto in ("🚀 ligar server", "ligar server"):
        ligar_server(chat)
    elif "status server" in texto:
        status_server(chat)
    elif "reiniciar server" in texto:
        responder(chat, "⚠️ Reiniciar o Server agora?", CONFIRMAR_REINICIO_SERVER)
    elif "desligar server" in texto:
        responder(chat, "⚠️ Desligar o Server agora?", CONFIRMAR_DESLIGAR_SERVER)
    elif "status controller" in texto:
        responder(chat, status_controller())
    elif "status da internet" in texto:
        responder(chat, status_internet())
    elif "dispositivos online" in texto:
        responder(chat, dispositivos_online())
    elif "reiniciar o bot" in texto:
        responder(chat, "⚠️ Reiniciar o serviço do bot agora?", CONFIRMAR_BOT)
    elif "ajuda" in texto or texto.startswith("/start"):
        responder(chat, ajuda())
    else:
        responder(chat, "Use os botões abaixo ou toque em ❓ Ajuda.")


def tratar_callback(callback):
    if callback.get("from", {}).get("id") != AUTHORIZED_USER_ID:
        return
    responder_callback(callback["id"])
    dados = callback.get("data")
    msg = callback.get("message", {})
    chat, mid = msg.get("chat", {}).get("id"), msg.get("message_id")

    if dados == "cancelar":
        editar(chat, mid, "❌ Operação cancelada.")
    elif dados == "confirmar_reinicio_desktop":
        editar(chat, mid, "✅ Reinicialização do Desktop confirmada.")
        reiniciar_desktop(chat)
    elif dados == "confirmar_desligar_desktop":
        editar(chat, mid, "✅ Desligamento do Desktop confirmado.")
        desligar_desktop(chat)
    elif dados == "confirmar_reinicio_server":
        editar(chat, mid, "✅ Reinicialização do Server confirmada.")
        reiniciar_server(chat)
    elif dados == "confirmar_desligar_server":
        editar(chat, mid, "✅ Desligamento do Server confirmado.")
        desligar_server(chat)
    elif dados == "confirmar_bot":
        editar(chat, mid, "♻️ Reiniciando o bot...")
        responder(chat, "♻️ O bot será reiniciado agora.")
        os._exit(0)


def main():
    offset = None
    while True:
        try:
            resp = api("getUpdates", timeout_http=45, timeout=30, offset=offset, allowed_updates=["message", "callback_query"])
            for upd in resp.get("result", []):
                offset = upd["update_id"] + 1
                if "message" in upd:
                    tratar_mensagem(upd["message"])
                elif "callback_query" in upd:
                    tratar_callback(upd["callback_query"])
        except Exception as erro:
            print(f"erro: {erro}", flush=True)
            time.sleep(10)


if __name__ == "__main__":
    main()
