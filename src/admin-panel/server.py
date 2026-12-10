#!/usr/bin/env python3
"""
TV Box Linux Controller - LAN-Only Read-Only Admin & Telemetry Server.
Zero external dependencies (Python 3 stdlib only). Never reads secret files.
"""

import ipaddress
import json
import os
import platform
import re
import socket
import sqlite3
import subprocess
import threading
import time
from collections import deque
from datetime import datetime
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlparse

BIND_HOST = os.environ.get("ADMIN_BIND_HOST", "192.0.2.10")
BIND_PORT = int(os.environ.get("ADMIN_BIND_PORT", "8780"))
ALLOWED_CIDR = os.environ.get("ADMIN_ALLOWED_CIDR", "192.0.2.0/24")
ALLOWED_NETS = [
    ipaddress.ip_network(ALLOWED_CIDR, strict=False),
    ipaddress.ip_network("127.0.0.0/8"),
]

BASE_DIR = Path(__file__).resolve().parent
INDEX_HTML = BASE_DIR / "index.html"
MARCO_FILE = BASE_DIR / "marco-inicial.json"
SQLITE_DB = Path("/var/lib/alexa-sqs/comandos.db")
PERMISSOES_FILE = Path("/etc/alexa-aws/controle-permissoes.json")

COMPUTADORES = {
    "Desktop": {"host": "192.0.2.20", "porta": 22, "mac": "00:00:5E:00:53:20"},
    "Server": {"host": "192.0.2.30", "porta": 22, "mac": "00:00:5E:00:53:30"},
}

SERVICOS = [
    "telegram-bot.service",
    "alexa-status-api.service",
    "alexa-sqs.timer",
    "alexa-sqs.service",
    "tailscaled.service",
    "ssh.service",
    "admin-panel.service",
]

UNITS_LOG_PERMITIDAS = {
    "all": ["telegram-bot.service", "alexa-status-api.service", "alexa-sqs.service", "ssh.service", "tailscaled.service", "admin-panel.service"],
    "alexa-sqs.service": ["alexa-sqs.service"],
    "alexa-status-api.service": ["alexa-status-api.service"],
    "telegram-bot.service": ["telegram-bot.service"],
    "ssh.service": ["ssh.service"],
    "tailscaled.service": ["tailscaled.service"],
    "admin-panel.service": ["admin-panel.service"],
}

HISTORY_LOCK = threading.Lock()
TELEMETRY_HISTORY = deque(maxlen=180)
_PREV_CPU = None
_PREV_NET = None


def run_cmd(cmd, timeout=4):
    try:
        res = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout, check=False)
        return res.returncode, res.stdout.strip(), res.stderr.strip()
    except Exception as exc:
        return -1, "", str(exc)


def ip_permitido(ip_str):
    try:
        ip_obj = ipaddress.ip_address(ip_str)
        return any(ip_obj in net for net in ALLOWED_NETS)
    except ValueError:
        return False


def ler_cpu_percent():
    global _PREV_CPU
    try:
        with open("/proc/stat", "r", encoding="utf-8") as fh:
            vals = [int(x) for x in fh.readline().split()[1:9]]
        idle, total = vals[3] + vals[4], sum(vals)
        if _PREV_CPU is None:
            _PREV_CPU = (idle, total)
            return 0.0
        p_idle, p_total = _PREV_CPU
        _PREV_CPU = (idle, total)
        dt = total - p_total
        return round(max(0.0, min(100.0, (1.0 - (idle - p_idle) / dt) * 100.0)), 1) if dt > 0 else 0.0
    except Exception:
        return 0.0


def ler_net_bytes(iface="eth0"):
    try:
        with open("/proc/net/dev", "r", encoding="utf-8") as fh:
            for line in fh:
                if ":" in line:
                    name, data = line.split(":", 1)
                    if name.strip() == iface:
                        cols = data.split()
                        return int(cols[0]), int(cols[8])
    except Exception:
        pass
    return 0, 0


def ler_net_rates():
    global _PREV_NET
    now = time.monotonic()
    rx, tx = ler_net_bytes("eth0")
    if _PREV_NET is None:
        _PREV_NET = (now, rx, tx)
        return {"rx_kbps": 0.0, "tx_kbps": 0.0}
    dt = max(0.5, now - _PREV_NET[0])
    rx_r = max(0.0, (rx - _PREV_NET[1]) / dt / 1024.0)
    tx_r = max(0.0, (tx - _PREV_NET[2]) / dt / 1024.0)
    _PREV_NET = (now, rx, tx)
    return {"rx_kbps": round(rx_r, 1), "tx_kbps": round(tx_r, 1)}


def ler_temperaturas():
    temps = {}
    base = Path("/sys/class/thermal")
    if base.exists():
        for tz in sorted(base.glob("thermal_zone*")):
            try:
                t_type = (tz / "type").read_text(encoding="utf-8").strip()
                t_val = int((tz / "temp").read_text(encoding="utf-8").strip())
                temps[t_type] = round(t_val / 1000.0, 1)
            except Exception:
                continue
    return temps


def ler_memoria():
    info = {}
    try:
        with open("/proc/meminfo", "r", encoding="utf-8") as fh:
            for line in fh:
                k, v = line.split(":", 1)
                info[k.strip()] = int(v.strip().split()[0])
        total = info.get("MemTotal", 0)
        avail = info.get("MemAvailable", info.get("MemFree", 0))
        used = max(0, total - avail)
        return {
            "total_mib": round(total / 1024.0, 1),
            "used_mib": round(used / 1024.0, 1),
            "available_mib": round(avail / 1024.0, 1),
            "percent": round((used / total) * 100.0, 1) if total else 0.0,
        }
    except Exception:
        return {"total_mib": 0, "used_mib": 0, "available_mib": 0, "percent": 0}


def ler_disco():
    try:
        st = os.statvfs("/")
        total = st.f_blocks * st.f_frsize
        free = st.f_bavail * st.f_frsize
        used = max(0, total - st.f_bfree * st.f_frsize)
        return {
            "total_gib": round(total / (1024 ** 3), 2),
            "used_gib": round(used / (1024 ** 3), 2),
            "free_gib": round(free / (1024 ** 3), 2),
            "percent": round((used / total) * 100.0, 1) if total else 0.0,
        }
    except Exception:
        return {"total_gib": 0, "used_gib": 0, "free_gib": 0, "percent": 0}


def ler_uptime():
    try:
        with open("/proc/uptime", "r", encoding="utf-8") as fh:
            secs = int(float(fh.read().split()[0]))
        boot_dt = datetime.fromtimestamp(time.time() - secs).astimezone()
        d, rem = divmod(secs, 86400)
        h, rem = divmod(rem, 3600)
        m, _ = divmod(rem, 60)
        parts = ([f"{d}d"] if d else []) + ([f"{h}h"] if (h or d) else []) + [f"{m}m"]
        return {"seconds": secs, "human": " ".join(parts), "boot_at": boot_dt.strftime("%Y-%m-%d %H:%M:%S")}
    except Exception:
        return {"seconds": 0, "human": "-", "boot_at": "-"}


def ler_marco_inicial():
    epoch = None
    fonte = "-"
    if MARCO_FILE.exists():
        try:
            d = json.loads(MARCO_FILE.read_text(encoding="utf-8"))
            epoch, fonte = d.get("os_created_epoch"), d.get("fonte", "filesystem")
        except Exception:
            pass
    if not epoch:
        for cand in ("/lost+found", "/etc/machine-id", "/var/log/dpkg.log"):
            try:
                st = os.stat(cand)
                b = getattr(st, "st_birthtime", None) or st.st_ctime or st.st_mtime
                if b and b > 1700000000:
                    epoch, fonte = int(b), cand
                    break
            except Exception:
                continue
    if epoch:
        dt = datetime.fromtimestamp(epoch).astimezone()
        return {
            "epoch": epoch,
            "data_local": dt.strftime("%Y-%m-%d %H:%M:%S"),
            "dias_em_operacao": max(0, int((time.time() - epoch) // 86400)),
            "fonte": fonte,
        }
    return {"epoch": None, "data_local": "N/A", "dias_em_operacao": 0, "fonte": "-"}


def sampler_loop():
    ler_cpu_percent()
    ler_net_rates()
    time.sleep(0.8)
    while True:
        try:
            cpu = ler_cpu_percent()
            mem = ler_memoria()
            temps = ler_temperaturas()
            net = ler_net_rates()
            with HISTORY_LOCK:
                TELEMETRY_HISTORY.append({
                    "ts": datetime.now().astimezone().strftime("%H:%M:%S"),
                    "cpu_pct": cpu,
                    "ram_pct": mem["percent"],
                    "cpu_temp": temps.get("cpu-thermal"),
                    "ddr_temp": temps.get("ddr-thermal"),
                    "rx_kbps": net["rx_kbps"],
                    "tx_kbps": net["tx_kbps"],
                })
        except Exception:
            pass
        time.sleep(5)


def ler_servicos():
    lista = []
    for svc in SERVICOS:
        rc, out, _ = run_cmd([
            "systemctl", "show", svc,
            "--property=ActiveState,SubState,UnitFileState,MemoryCurrent,ActiveEnterTimestamp,LastTriggerUSec"
        ], timeout=3)
        props = dict(line.split("=", 1) for line in out.splitlines() if "=" in line) if rc == 0 else {}
        mr = props.get("MemoryCurrent", "")
        mem_mb = round(int(mr) / 1048576, 1) if mr.isdigit() and int(mr) < (1 << 60) else None
        lista.append({
            "unit": svc,
            "active": props.get("ActiveState", "unknown"),
            "sub": props.get("SubState", "unknown"),
            "enabled": props.get("UnitFileState", "unknown"),
            "memory_mib": mem_mb,
            "since": props.get("ActiveEnterTimestamp", ""),
            "last_trigger": props.get("LastTriggerUSec", "") if svc.endswith(".timer") else "",
        })
    return lista


def ler_maquinas():
    permissoes = {}
    if PERMISSOES_FILE.exists():
        try:
            permissoes = json.loads(PERMISSOES_FILE.read_text(encoding="utf-8"))
        except Exception:
            pass
    itens = []
    for nome, cfg in COMPUTADORES.items():
        t0 = time.monotonic()
        try:
            with socket.create_connection((cfg["host"], cfg["porta"]), timeout=1.2):
                online, ms = True, round((time.monotonic() - t0) * 1000.0, 1)
        except OSError:
            online, ms = False, None
        itens.append({
            "nome": nome,
            "host": cfg["host"],
            "porta": cfg["porta"],
            "mac": cfg["mac"],
            "online": online,
            "latency_ms": ms,
            "permissoes": permissoes.get("computadores", {}).get(nome, {}),
        })
    return {
        "modo": permissoes.get("modo", "UNKNOWN"),
        "exigir_confirmacao_desligamento": permissoes.get("exigir_confirmacao_desligamento", True),
        "bloquear_mensagens_teste": permissoes.get("bloquear_mensagens_teste", True),
        "itens": itens,
    }


def ler_comandos_sqlite(limit=100):
    if not SQLITE_DB.exists():
        return {"ok": False, "erro": "SQLite DB not found", "total": 0, "por_status": {}, "itens": []}
    try:
        con = sqlite3.connect(f"file:{SQLITE_DB}?mode=ro", uri=True, timeout=2)
        con.row_factory = sqlite3.Row
        cur = con.cursor()
        integrity = cur.execute("PRAGMA integrity_check;").fetchone()[0]
        total = cur.execute("SELECT COUNT(*) FROM comandos;").fetchone()[0]
        por_status = dict(cur.execute("SELECT status, COUNT(*) FROM comandos GROUP BY status;").fetchall())
        rows = cur.execute(
            "SELECT id, operacao, computador, recebido_em, status, resultado "
            "FROM comandos ORDER BY recebido_em DESC LIMIT ?;", (limit,)
        ).fetchall()
        con.close()
        return {"ok": integrity == "ok", "integrity": integrity, "total": total, "por_status": por_status, "itens": [dict(r) for r in rows]}
    except Exception as exc:
        return {"ok": False, "erro": str(exc), "total": 0, "por_status": {}, "itens": []}


def ler_acessos_ssh(limit=80):
    _, who_out, _ = run_cmd(["who"], timeout=3)
    _, last_out, _ = run_cmd(["last", "-n", "15", "-F", "-w"], timeout=3)
    rc, j_out, _ = run_cmd(["journalctl", "-u", "ssh.service", "-n", str(limit), "--no-pager", "-o", "json"], timeout=4)
    eventos, resumo = [], {"aceitos": 0, "falhas": 0, "sessoes_fechadas": 0}
    if rc == 0 and j_out:
        for line in j_out.splitlines():
            try:
                obj = json.loads(line)
            except Exception:
                continue
            msg = str(obj.get("MESSAGE", ""))
            ts_us = int(obj.get("__REALTIME_TIMESTAMP", 0))
            ts_str = datetime.fromtimestamp(ts_us / 1_000_000).astimezone().strftime("%Y-%m-%d %H:%M:%S") if ts_us else "-"
            tipo = "info"
            if "Accepted " in msg:
                tipo = "aceito"
                resumo["aceitos"] += 1
            elif any(k in msg for k in ("Failed ", "Invalid user", "authenticating")):
                tipo = "falha"
                resumo["falhas"] += 1
            elif "Disconnected from" in msg or "session closed" in msg:
                tipo = "desconexao"
                resumo["sessoes_fechadas"] += 1
            m = re.search(r"from (\d+\.\d+\.\d+\.\d+)", msg)
            eventos.append({"ts": ts_str, "tipo": tipo, "ip": m.group(1) if m else "-", "mensagem": msg})
    eventos.reverse()
    return {
        "sessoes_ativas": [l for l in who_out.splitlines() if l.strip()],
        "ultimos_logins": [l for l in last_out.splitlines() if l.strip() and not l.startswith("wtmp begins")],
        "resumo": resumo,
        "eventos": eventos,
    }


def ler_logs_servicos(unit_key="all", limit=100, busca=""):
    units = UNITS_LOG_PERMITIDAS.get(unit_key, UNITS_LOG_PERMITIDAS["all"])
    cmd = ["journalctl", "-n", str(max(10, min(400, int(limit)))), "--no-pager", "-o", "json"]
    for u in units:
        cmd.extend(["-u", u])
    rc, out, err = run_cmd(cmd, timeout=5)
    itens, q = [], busca.strip().lower()
    if rc == 0 and out:
        for line in out.splitlines():
            try:
                obj = json.loads(line)
            except Exception:
                continue
            msg = str(obj.get("MESSAGE", ""))
            unit = obj.get("_SYSTEMD_UNIT", obj.get("SYSLOG_IDENTIFIER", "-"))
            prio = int(obj.get("PRIORITY", 6)) if str(obj.get("PRIORITY", "")).isdigit() else 6
            ts_us = int(obj.get("__REALTIME_TIMESTAMP", 0))
            ts_str = datetime.fromtimestamp(ts_us / 1_000_000).astimezone().strftime("%Y-%m-%d %H:%M:%S") if ts_us else "-"
            if q and q not in msg.lower() and q not in unit.lower():
                continue
            itens.append({"ts": ts_str, "unit": unit, "priority": prio, "message": msg})
    itens.reverse()
    return {"unit": unit_key, "count": len(itens), "error": err if rc != 0 else "", "itens": itens}


class AdminHandler(BaseHTTPRequestHandler):
    def _verificar_lan(self):
        if not ip_permitido(self.client_address[0]):
            self._send_json(403, {"error": "LAN access only"})
            return False
        return True

    def _send_json(self, code, payload):
        body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        self.send_response(code)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self):
        if not self._verificar_lan():
            return
        parsed = urlparse(self.path)
        qs = parse_qs(parsed.query)

        if parsed.path in ("/", "/index.html"):
            body = INDEX_HTML.read_bytes()
            self.send_response(200)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.send_header("Cache-Control", "no-store")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)
            return

        if parsed.path == "/api/overview":
            with HISTORY_LOCK:
                hist = list(TELEMETRY_HISTORY)
            ultimo = hist[-1] if hist else {"cpu_pct": 0.0, "rx_kbps": 0.0, "tx_kbps": 0.0}
            l1, l5, l15 = os.getloadavg()
            return self._send_json(200, {
                "os": {"hostname": socket.gethostname(), "os": platform.platform(), "kernel": platform.release(), "arch": platform.machine(), "timezone": time.tzname[0], "now_local": datetime.now().astimezone().strftime("%Y-%m-%d %H:%M:%S")},
                "marco_inicial": ler_marco_inicial(),
                "uptime": ler_uptime(),
                "loadavg": {"1m": round(l1, 2), "5m": round(l5, 2), "15m": round(l15, 2)},
                "cpu_pct": ultimo.get("cpu_pct", 0.0),
                "memoria": ler_memoria(),
                "disco": ler_disco(),
                "temperaturas": ler_temperaturas(),
                "rede_atual": {"rx_kbps": ultimo.get("rx_kbps", 0.0), "tx_kbps": ultimo.get("tx_kbps", 0.0)},
                "historico": hist,
                "servicos": ler_servicos(),
                "maquinas": ler_maquinas(),
            })

        if parsed.path == "/api/commands":
            return self._send_json(200, ler_comandos_sqlite(int(qs.get("limit", ["100"])[0])))
        if parsed.path == "/api/access":
            return self._send_json(200, ler_acessos_ssh(int(qs.get("limit", ["80"])[0])))
        if parsed.path == "/api/logs":
            return self._send_json(200, ler_logs_servicos(qs.get("unit", ["all"])[0], qs.get("limit", ["100"])[0], qs.get("q", [""])[0]))
        self._send_json(404, {"error": "Not found"})

    def do_POST(self):
        self._send_json(405, {"error": "Read-only dashboard"})

    def do_PUT(self):
        self._send_json(405, {"error": "Read-only dashboard"})

    def do_DELETE(self):
        self._send_json(405, {"error": "Read-only dashboard"})


if __name__ == "__main__":
    threading.Thread(target=sampler_loop, daemon=True).start()
    print(f"Admin UI listening on http://{BIND_HOST}:{BIND_PORT} (LAN only)", flush=True)
    ThreadingHTTPServer((BIND_HOST, BIND_PORT), AdminHandler).serve_forever()
