#!/usr/bin/env python3
"""Serve a synthetic, in-memory demo on an ephemeral loopback port."""

from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path


HERE = Path(__file__).resolve().parent
PANEL = HERE.parent / "src" / "admin-panel" / "index.html"
CSP = ("default-src 'none'; script-src 'self'; style-src 'self'; "
       "connect-src 'none'; img-src 'none'; object-src 'none'; "
       "base-uri 'none'; form-action 'none'; frame-ancestors 'none'")


def section(text, start, end):
    if text.count(start) != 1:
        raise ValueError("The existing panel no longer has the expected demo anchor")
    _, rest = text.split(start, 1)
    if end not in rest:
        raise ValueError("The existing panel no longer has the expected demo boundary")
    return start + rest.split(end, 1)[0]


def build_assets():
    panel = PANEL.read_text(encoding="utf-8")
    css = section(panel, "<style>", "</style>")[len("<style>"):]
    escape = section(panel, "function esc(s) {", "function drawAreaChart")
    renderer = section(panel, "async function loadBoots() {", "async function loadCommands()")
    for label in ("WOL enviado", "Host acessível", "API confirmou"):
        if renderer.count(label) != 1:
            raise ValueError("The existing timeline labels have changed")
        renderer = renderer.replace(label, label + " (simulado)")
    timeline = section(
        panel,
        '  <section class="card">\n    <div class="card-head">\n'
        '      <span class="kpi-label">Preparar computador',
        "\n  </section>",
    ) + "\n  </section>"
    subtitle = "Pronto = SSH confirmado pela API"
    if timeline.count(subtitle) != 1:
        raise ValueError("The existing timeline subtitle has changed")
    timeline = timeline.replace(subtitle, "Somente simulação · nenhuma API consultada")
    template = (HERE / "index.html").read_text(encoding="utf-8")
    if template.count("<!-- EXISTING_TIMELINE -->") != 1:
        raise ValueError("The demo timeline placeholder is missing or ambiguous")
    page = template.replace("<!-- EXISTING_TIMELINE -->", timeline)
    return {
        "/": ("text/html; charset=utf-8", page.encode("utf-8")),
        "/panel.css": ("text/css; charset=utf-8", css.encode("utf-8")),
        "/demo.css": ("text/css; charset=utf-8", (HERE / "demo.css").read_bytes()),
        "/timeline.js": ("text/javascript; charset=utf-8", (escape + renderer).encode("utf-8")),
        "/simulation.js": ("text/javascript; charset=utf-8", (HERE / "simulation.js").read_bytes()),
        "/demo.js": ("text/javascript; charset=utf-8", (HERE / "demo.js").read_bytes()),
    }


def make_server():
    assets = build_assets()

    class Handler(BaseHTTPRequestHandler):
        def do_GET(self):
            if self.headers.get("Host") != f"127.0.0.1:{self.server.server_port}":
                self.send_error(400)
                return
            asset = assets.get(self.path)
            if asset is None:
                self.send_error(404)
                return
            content_type, body = asset
            self.send_response(200)
            self.send_header("Content-Type", content_type)
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Content-Security-Policy", CSP)
            self.send_header("Cache-Control", "no-store")
            self.send_header("X-Content-Type-Options", "nosniff")
            self.end_headers()
            self.wfile.write(body)

        def log_message(self, format, *args):
            pass

    return ThreadingHTTPServer(("127.0.0.1", 0), Handler)


def main():
    with make_server() as server:
        print(f"DEMO / SIMULATION: http://127.0.0.1:{server.server_port}/", flush=True)
        try:
            server.serve_forever()
        except KeyboardInterrupt:
            pass


if __name__ == "__main__":
    main()
