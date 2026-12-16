#!/usr/bin/env python3
"""
Rede Bento - Painel Administrativo e Telemetria da TV Box
Servidor HTTP somente leitura, restrito a rede local (LAN), zero dependencias externas.
Nunca le nem expoe arquivos de segredos (/etc/ligapc.env, credentials, hmac, token, chaves SSH).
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
from contextlib import closing
from datetime import datetime
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlparse

BIND_HOST = os.environ.get("ADMIN_BIND_HOST", "192.0.2.10")
BIND_PORT = int(os.environ.get("ADMIN_BIND_PORT", "8780"))
ALLOWED_NETS = [
    ipaddress.ip_network("192.0.2.0/24"),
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
    "ligapc-bot.service",
    "alexa-status-api.service",
    "alexa-sqs.timer",
    "alexa-sqs.service",
    "tailscaled.service",
    "ssh.service",
    "admin-panel.service",
    "rede-bento-admin.service",
    "boot-monitor.service",
]

UNITS_LOG_PERMITIDAS = {
    "all": ["telegram-bot.service", "ligapc-bot.service", "alexa-status-api.service", "alexa-sqs.service", "ssh.service", "tailscaled.service", "admin-panel.service", "rede-bento-admin.service", "boot-monitor.service"],
    "alexa-sqs.service": ["alexa-sqs.service"],
    "alexa-status-api.service": ["alexa-status-api.service"],
    "telegram-bot.service": ["telegram-bot.service"],
    "ligapc-bot.service": ["ligapc-bot.service"],
    "ssh.service": ["ssh.service"],
    "tailscaled.service": ["tailscaled.service"],
    "admin-panel.service": ["admin-panel.service"],
    "rede-bento-admin.service": ["rede-bento-admin.service"],
    "boot-monitor.service": ["boot-monitor.service"],
}

HISTORY_LOCK = threading.Lock()
TELEMETRY_HISTORY = deque(maxlen=180)  # 15 min @ 5s interval (em memoria, sem escrita no eMMC)

_PREV_CPU = None
_PREV_NET = None


def run_cmd(cmd, timeout=4):
    try:
        res = subprocess.run(
            cmd,
            capture_output=True,
            text=True,
            timeout=timeout,
            check=False,
        )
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
            parts = fh.readline().split()[1:9]
        vals = [int(x) for x in parts]
        idle = vals[3] + vals[4]
        total = sum(vals)
        if _PREV_CPU is None:
            _PREV_CPU = (idle, total)
            return 0.0
        prev_idle, prev_total = _PREV_CPU
        _PREV_CPU = (idle, total)
        diff_total = total - prev_total
        diff_idle = idle - prev_idle
        if diff_total <= 0:
            return 0.0
        return round(max(0.0, min(100.0, (1.0 - diff_idle / diff_total) * 100.0)), 1)
    except Exception:
        return 0.0


def ler_net_bytes(iface="eth0"):
    try:
        with open("/proc/net/dev", "r", encoding="utf-8") as fh:
            for line in fh:
                if ":" not in line:
                    continue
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
        return {"rx_kbps": 0.0, "tx_kbps": 0.0, "rx_total_mb": round(rx / 1048576, 2), "tx_total_mb": round(tx / 1048576, 2)}
    dt = max(0.5, now - _PREV_NET[0])
    rx_rate = max(0.0, (rx - _PREV_NET[1]) / dt / 1024.0)
    tx_rate = max(0.0, (tx - _PREV_NET[2]) / dt / 1024.0)
    _PREV_NET = (now, rx, tx)
    return {
        "rx_kbps": round(rx_rate, 1),
        "tx_kbps": round(tx_rate, 1),
        "rx_total_mb": round(rx / 1048576, 2),
        "tx_total_mb": round(tx / 1048576, 2),
    }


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
                info[k.strip()] = int(v.strip().split()[0])  # KiB
        total = info.get("MemTotal", 0)
        avail = info.get("MemAvailable", info.get("MemFree", 0))
        used = max(0, total - avail)
        pct = round((used / total) * 100.0, 1) if total else 0.0
        return {
            "total_mib": round(total / 1024.0, 1),
            "used_mib": round(used / 1024.0, 1),
            "available_mib": round(avail / 1024.0, 1),
            "percent": pct,
        }
    except Exception:
        return {"total_mib": 0, "used_mib": 0, "available_mib": 0, "percent": 0}


def ler_disco():
    try:
        st = os.statvfs("/")
        total = st.f_blocks * st.f_frsize
        free = st.f_bavail * st.f_frsize
        used = max(0, total - st.f_bfree * st.f_frsize)
        pct = round((used / total) * 100.0, 1) if total else 0.0
        return {
            "total_gib": round(total / (1024 ** 3), 2),
            "used_gib": round(used / (1024 ** 3), 2),
            "free_gib": round(free / (1024 ** 3), 2),
            "percent": pct,
        }
    except Exception:
        return {"total_gib": 0, "used_gib": 0, "free_gib": 0, "percent": 0}


def ler_uptime():
    try:
        with open("/proc/uptime", "r", encoding="utf-8") as fh:
            secs = int(float(fh.read().split()[0]))
        boot_ts = time.time() - secs
        boot_dt = datetime.fromtimestamp(boot_ts).astimezone()
        dias, rem = divmod(secs, 86400)
        horas, rem = divmod(rem, 3600)
        mins, _ = divmod(rem, 60)
        partes = []
        if dias:
            partes.append(f"{dias}d")
        if horas or dias:
            partes.append(f"{horas}h")
        partes.append(f"{mins}m")
        return {
            "seconds": secs,
            "human": " ".join(partes),
            "boot_at": boot_dt.strftime("%d/%m/%Y %H:%M:%S"),
        }
    except Exception:
        return {"seconds": 0, "human": "-", "boot_at": "-"}


def ler_loadavg():
    try:
        l1, l5, l15 = os.getloadavg()
        return {"1m": round(l1, 2), "5m": round(l5, 2), "15m": round(l15, 2), "cpus": os.cpu_count() or 1}
    except Exception:
        return {"1m": 0, "5m": 0, "15m": 0, "cpus": 1}


def ler_marco_inicial():
    dados = {}
    if MARCO_FILE.exists():
        try:
            dados = json.loads(MARCO_FILE.read_text(encoding="utf-8"))
        except Exception:
            dados = {}

    epoch = dados.get("os_created_epoch")
    fonte = dados.get("fonte", "filesystem")
    if not epoch:
        for cand in ("/lost+found", "/etc/machine-id", "/var/log/dpkg.log"):
            try:
                st = os.stat(cand)
                b = getattr(st, "st_birthtime", None) or st.st_ctime or st.st_mtime
                if b and b > 1700000000:
                    epoch = int(b)
                    fonte = cand
                    break
            except Exception:
                continue

    if epoch:
        dt = datetime.fromtimestamp(epoch).astimezone()
        dias_operacao = max(0, int((time.time() - epoch) // 86400))
        return {
            "epoch": epoch,
            "data_local": dt.strftime("%d/%m/%Y %H:%M:%S"),
            "iso": dt.isoformat(timespec="seconds"),
            "dias_em_operacao": dias_operacao,
            "fonte": fonte,
        }
    return {"epoch": None, "data_local": "Indisponivel", "iso": None, "dias_em_operacao": 0, "fonte": "-"}


def ler_os_info():
    pretty = f"{platform.system()} {platform.release()}"
    try:
        for line in Path("/etc/os-release").read_text(encoding="utf-8").splitlines():
            if line.startswith("PRETTY_NAME="):
                pretty = line.split("=", 1)[1].strip().strip('"')
                break
    except Exception:
        pass
    return {
        "hostname": socket.gethostname(),
        "os": pretty,
        "kernel": platform.release(),
        "arch": platform.machine(),
        "timezone": time.tzname[0],
        "now_local": datetime.now().astimezone().strftime("%d/%m/%Y %H:%M:%S"),
    }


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
            ponto = {
                "ts": datetime.now().astimezone().strftime("%H:%M:%S"),
                "cpu_pct": cpu,
                "ram_pct": mem["percent"],
                "cpu_temp": temps.get("cpu-thermal"),
                "ddr_temp": temps.get("ddr-thermal"),
                "rx_kbps": net["rx_kbps"],
                "tx_kbps": net["tx_kbps"],
            }
            with HISTORY_LOCK:
                TELEMETRY_HISTORY.append(ponto)
        except Exception:
            pass
        time.sleep(5)


def ler_servicos():
    lista = []
    load_states = {}
    for svc in SERVICOS:
        rc, out, _ = run_cmd([
            "systemctl", "show", svc,
            "--property=LoadState,ActiveState,SubState,UnitFileState,MemoryCurrent,ActiveEnterTimestamp,NextElapseUSecRealtime,LastTriggerUSec"
        ], timeout=3)
        props = {}
        if rc == 0:
            for line in out.splitlines():
                if "=" in line:
                    k, v = line.split("=", 1)
                    props[k] = v
        load_states[svc] = props.get("LoadState", "unknown")
        mem_raw = props.get("MemoryCurrent", "")
        mem_mb = None
        if mem_raw.isdigit() and int(mem_raw) < (1 << 60):
            mem_mb = round(int(mem_raw) / (1024 * 1024), 1)
        lista.append({
            "unit": svc,
            "active": props.get("ActiveState", "unknown"),
            "sub": props.get("SubState", "unknown"),
            "enabled": props.get("UnitFileState", "unknown"),
            "memory_mib": mem_mb,
            "since": props.get("ActiveEnterTimestamp", ""),
            "next_trigger": props.get("NextElapseUSecRealtime", "") if svc.endswith(".timer") else "",
            "last_trigger": props.get("LastTriggerUSec", "") if svc.endswith(".timer") else "",
        })
    alternatives = {
        "telegram-bot.service": "ligapc-bot.service",
        "ligapc-bot.service": "telegram-bot.service",
        "admin-panel.service": "rede-bento-admin.service",
        "rede-bento-admin.service": "admin-panel.service",
    }
    return [
        item for item in lista
        if not (
            load_states[item["unit"]] == "not-found"
            and (
                item["unit"] == "boot-monitor.service"
                or load_states.get(alternatives.get(item["unit"])) == "loaded"
            )
        )
    ]


def testar_porta_tcp(host, porta, timeout=1.2):
    t0 = time.monotonic()
    try:
        with socket.create_connection((host, porta), timeout=timeout):
            ms = round((time.monotonic() - t0) * 1000.0, 1)
            return True, ms
    except OSError:
        return False, None


def ler_maquinas():
    permissoes = {}
    if PERMISSOES_FILE.exists():
        try:
            permissoes = json.loads(PERMISSOES_FILE.read_text(encoding="utf-8"))
        except Exception:
            permissoes = {}

    comps_perm = permissoes.get("computadores", {})
    resultados = []
    for nome, cfg in COMPUTADORES.items():
        online, latency_ms = testar_porta_tcp(cfg["host"], cfg["porta"])
        resultados.append({
            "nome": nome,
            "host": cfg["host"],
            "porta": cfg["porta"],
            "mac": cfg["mac"],
            "online": online,
            "latency_ms": latency_ms,
            "permissoes": comps_perm.get(nome, {}),
        })
    return {
        "modo": permissoes.get("modo", "DESCONHECIDO"),
        "exigir_confirmacao_desligamento": permissoes.get("exigir_confirmacao_desligamento", True),
        "bloquear_mensagens_teste": permissoes.get("bloquear_mensagens_teste", True),
        "itens": resultados,
    }


def ler_rede_e_tailscale():
    ifaces = []
    rc, out, _ = run_cmd(["ip", "-j", "addr", "show"], timeout=3)
    if rc == 0 and out:
        try:
            for item in json.loads(out):
                name = item.get("ifname")
                if name not in ("eth0", "tailscale0", "lo"):
                    continue
                addrs = [
                    f"{a.get('local')}/{a.get('prefixlen')}"
                    for a in item.get("addr_info", [])
                    if a.get("family") == "inet"
                ]
                ifaces.append({
                    "name": name,
                    "state": item.get("operstate", "UNKNOWN"),
                    "mac": item.get("address", "-"),
                    "ipv4": addrs,
                })
        except Exception:
            pass

    funnel = {"ativo": False, "destino": "-", "url": "-"}
    rc_f, out_f, _ = run_cmd(["tailscale", "funnel", "status", "--json"], timeout=3)
    if rc_f == 0 and out_f:
        try:
            fj = json.loads(out_f)
            web = fj.get("Web", {})
            if web:
                host_port = next(iter(web.keys()))
                handlers = web[host_port].get("Handlers", {})
                proxy = handlers.get("/", {}).get("Proxy", "-")
                funnel = {"ativo": True, "url": f"https://{host_port}", "destino": proxy}
        except Exception:
            pass

    ts_peers = []
    ts_self = {}
    rc_t, out_t, _ = run_cmd(["tailscale", "status", "--json"], timeout=3)
    if rc_t == 0 and out_t:
        try:
            tj = json.loads(out_t)
            s = tj.get("Self", {})
            ts_self = {
                "hostname": s.get("HostName", "-"),
                "dns": s.get("DNSName", "-").rstrip("."),
                "ips": s.get("TailscaleIPs", []),
                "online": s.get("Online", False),
            }
            for peer in tj.get("Peer", {}).values():
                ts_peers.append({
                    "hostname": peer.get("HostName", "-"),
                    "os": peer.get("OS", "-"),
                    "ips": [ip for ip in peer.get("TailscaleIPs", []) if "." in ip],
                    "online": peer.get("Online", False),
                    "active": peer.get("Active", False),
                    "last_seen": peer.get("LastSeen", ""),
                })
        except Exception:
            pass

    # Vizinhos ARP (instantaneo via kernel, sem varredura ativa)
    vizinhos = []
    rc_n, out_n, _ = run_cmd(["ip", "-4", "neigh", "show"], timeout=3)
    if rc_n == 0 and out_n:
        for line in out_n.splitlines():
            parts = line.split()
            if len(parts) >= 4:
                ip_v = parts[0]
                dev = parts[2] if parts[1] == "dev" else "-"
                mac = parts[4] if len(parts) >= 5 and parts[3] == "lladdr" else "-"
                state = parts[-1]
                vizinhos.append({"ip": ip_v, "dev": dev, "mac": mac, "state": state})

    # Portas TCP em escuta
    portas = []
    rc_s, out_s, _ = run_cmd(["ss", "-ltnpH"], timeout=3)
    if rc_s == 0 and out_s:
        for line in out_s.splitlines():
            cols = line.split(None, 5)
            if len(cols) >= 5:
                proc = cols[5] if len(cols) > 5 else "-"
                m = re.search(r'"([^"]+)"', proc)
                portas.append({
                    "local": cols[3],
                    "processo": m.group(1) if m else proc,
                })

    return {
        "interfaces": ifaces,
        "funnel": funnel,
        "tailscale_self": ts_self,
        "tailscale_peers": sorted(ts_peers, key=lambda x: (not x["online"], x["hostname"].lower())),
        "vizinhos_lan": vizinhos,
        "portas_escuta": portas,
        "journal_disk": run_cmd(["journalctl", "--disk-usage"], timeout=3)[1],
    }


def ler_boots_sqlite(limit=12):
    if not SQLITE_DB.exists():
        return {"ok": False, "erro": "Banco SQLite nao encontrado", "itens": []}
    try:
        with closing(sqlite3.connect(f"file:{SQLITE_DB}?mode=ro", uri=True, timeout=2)) as con:
            con.row_factory = sqlite3.Row
            exists = con.execute(
                "SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = 'boot_attempts'"
            ).fetchone()
            if not exists:
                return {"ok": True, "itens": []}
            rows = con.execute(
                "SELECT machine, received_at, wol_sent_at, wol_skipped, reachable_at, "
                "ready_at, failed_at, failure FROM boot_attempts ORDER BY received_at DESC LIMIT ?",
                (limit,),
            ).fetchall()
            return {"ok": True, "itens": [dict(row) for row in rows]}
    except sqlite3.Error as exc:
        return {"ok": False, "erro": str(exc), "itens": []}


def ler_comandos_sqlite(limit=100):
    if not SQLITE_DB.exists():
        return {"ok": False, "erro": "Banco SQLite nao encontrado", "total": 0, "por_status": {}, "itens": []}
    try:
        con = sqlite3.connect(f"file:{SQLITE_DB}?mode=ro", uri=True, timeout=2)
        con.row_factory = sqlite3.Row
        cur = con.cursor()
        integrity = cur.execute("PRAGMA integrity_check;").fetchone()[0]
        total = cur.execute("SELECT COUNT(*) FROM comandos;").fetchone()[0]
        por_status = dict(cur.execute("SELECT status, COUNT(*) FROM comandos GROUP BY status;").fetchall())
        rows = cur.execute(
            "SELECT id, operacao, computador, recebido_em, status, resultado "
            "FROM comandos ORDER BY recebido_em DESC LIMIT ?;",
            (limit,),
        ).fetchall()
        con.close()
        return {
            "ok": integrity == "ok",
            "integrity": integrity,
            "tamanho_bytes": SQLITE_DB.stat().st_size,
            "total": total,
            "por_status": por_status,
            "itens": [dict(r) for r in rows],
        }
    except Exception as exc:
        return {"ok": False, "erro": str(exc), "total": 0, "por_status": {}, "itens": []}


def ler_acessos_ssh(limit=80):
    # Sessoes ativas
    _, who_out, _ = run_cmd(["who"], timeout=3)
    sessoes_ativas = [line for line in who_out.splitlines() if line.strip()]

    # Ultimos logins (wtmp)
    _, last_out, _ = run_cmd(["last", "-n", "15", "-F", "-w"], timeout=3)
    ultimos_logins = [
        line for line in last_out.splitlines()
        if line.strip() and not line.startswith("wtmp begins")
    ]

    # Eventos SSH no journald
    rc, j_out, _ = run_cmd([
        "journalctl", "-u", "ssh.service", "-n", str(limit),
        "--no-pager", "-o", "json"
    ], timeout=4)

    eventos = []
    resumo = {"aceitos": 0, "falhas": 0, "sessoes_fechadas": 0}
    if rc == 0 and j_out:
        for line in j_out.splitlines():
            try:
                obj = json.loads(line)
            except Exception:
                continue
            msg = str(obj.get("MESSAGE", ""))
            ts_us = int(obj.get("__REALTIME_TIMESTAMP", 0))
            ts_str = datetime.fromtimestamp(ts_us / 1_000_000).astimezone().strftime("%d/%m/%Y %H:%M:%S") if ts_us else "-"

            tipo = "info"
            if "Accepted " in msg:
                tipo = "aceito"
                resumo["aceitos"] += 1
            elif any(k in msg for k in ("Failed ", "Invalid user", "Disconnected from authenticating", "Connection closed by authenticating")):
                tipo = "falha"
                resumo["falhas"] += 1
            elif "Disconnected from" in msg or "session closed" in msg:
                tipo = "desconexao"
                resumo["sessoes_fechadas"] += 1

            ip_match = re.search(r"from (\d+\.\d+\.\d+\.\d+)", msg)
            eventos.append({
                "ts": ts_str,
                "tipo": tipo,
                "ip": ip_match.group(1) if ip_match else "-",
                "mensagem": msg,
            })

    eventos.reverse()
    return {
        "sessoes_ativas": sessoes_ativas,
        "ultimos_logins": ultimos_logins,
        "resumo": resumo,
        "eventos": eventos,
    }


def ler_logs_servicos(unit_key="all", limit=100, busca=""):
    units = UNITS_LOG_PERMITIDAS.get(unit_key, UNITS_LOG_PERMITIDAS["all"])
    limit = max(10, min(400, int(limit)))
    cmd = ["journalctl", "-n", str(limit), "--no-pager", "-o", "json"]
    for u in units:
        cmd.extend(["-u", u])

    rc, out, err = run_cmd(cmd, timeout=5)
    itens = []
    busca_low = busca.strip().lower()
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
            ts_str = datetime.fromtimestamp(ts_us / 1_000_000).astimezone().strftime("%d/%m/%Y %H:%M:%S") if ts_us else "-"
            if busca_low and busca_low not in msg.lower() and busca_low not in unit.lower():
                continue
            itens.append({
                "ts": ts_str,
                "unit": unit,
                "priority": prio,
                "message": msg,
            })
    itens.reverse()
    return {"unit": unit_key, "count": len(itens), "error": err if rc != 0 else "", "itens": itens}


class AdminHandler(BaseHTTPRequestHandler):
    def log_message(self, fmt, *args):
        print(f"[{datetime.now().astimezone().strftime('%Y-%m-%d %H:%M:%S')}] {self.client_address[0]} - {fmt % args}", flush=True)

    def _verificar_lan(self):
        client_ip = self.client_address[0]
        if not ip_permitido(client_ip):
            self._send_json(403, {"erro": "Acesso restrito a rede local (LAN)"})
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

    def _send_html(self):
        if not INDEX_HTML.exists():
            self._send_json(500, {"erro": "index.html ausente"})
            return
        body = INDEX_HTML.read_bytes()
        self.send_response(200)
        self.send_header("Content-Type", "text/html; charset=utf-8")
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self):
        if not self._verificar_lan():
            return

        parsed = urlparse(self.path)
        path = parsed.path
        qs = parse_qs(parsed.query)

        if path in ("/", "/index.html"):
            return self._send_html()

        if path == "/api/overview":
            with HISTORY_LOCK:
                hist = list(TELEMETRY_HISTORY)
            ultimo = hist[-1] if hist else {"cpu_pct": ler_cpu_percent(), "rx_kbps": 0.0, "tx_kbps": 0.0}
            return self._send_json(200, {
                "os": ler_os_info(),
                "marco_inicial": ler_marco_inicial(),
                "uptime": ler_uptime(),
                "loadavg": ler_loadavg(),
                "cpu_pct": ultimo.get("cpu_pct", 0.0),
                "memoria": ler_memoria(),
                "disco": ler_disco(),
                "temperaturas": ler_temperaturas(),
                "rede_atual": {"rx_kbps": ultimo.get("rx_kbps", 0.0), "tx_kbps": ultimo.get("tx_kbps", 0.0)},
                "historico": hist,
                "servicos": ler_servicos(),
                "maquinas": ler_maquinas(),
            })

        if path == "/api/network":
            return self._send_json(200, ler_rede_e_tailscale())

        if path == "/api/boots":
            return self._send_json(200, ler_boots_sqlite())

        if path == "/api/commands":
            limit = int(qs.get("limit", ["100"])[0])
            return self._send_json(200, ler_comandos_sqlite(max(10, min(500, limit))))

        if path == "/api/access":
            limit = int(qs.get("limit", ["80"])[0])
            return self._send_json(200, ler_acessos_ssh(max(10, min(300, limit))))

        if path == "/api/logs":
            unit = qs.get("unit", ["all"])[0]
            limit = qs.get("limit", ["100"])[0]
            q = qs.get("q", [""])[0]
            return self._send_json(200, ler_logs_servicos(unit, limit, q))

        self._send_json(404, {"erro": "Rota nao encontrada"})

    def do_POST(self):
        self._send_json(405, {"erro": "Painel somente leitura"})

    def do_PUT(self):
        self._send_json(405, {"erro": "Painel somente leitura"})

    def do_DELETE(self):
        self._send_json(405, {"erro": "Painel somente leitura"})


def main():
    t = threading.Thread(target=sampler_loop, daemon=True)
    t.start()
    server = ThreadingHTTPServer((BIND_HOST, BIND_PORT), AdminHandler)
    print(f"Rede Bento Admin ouvindo em http://{BIND_HOST}:{BIND_PORT} (somente LAN)", flush=True)
    server.serve_forever()


if __name__ == "__main__":
    main()
