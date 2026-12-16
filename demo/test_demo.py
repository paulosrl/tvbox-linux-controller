import ast
import http.client
import importlib.util
from pathlib import Path
import socket
import sqlite3
import subprocess
import threading
import unittest
from unittest.mock import patch


HERE = Path(__file__).resolve().parent
spec = importlib.util.spec_from_file_location("isolated_demo", HERE / "demo.py")
demo = importlib.util.module_from_spec(spec)
spec.loader.exec_module(demo)


class DemoIsolationTests(unittest.TestCase):
    def test_only_allowlisted_ui_files_are_read(self):
        allowed = {demo.PANEL, HERE / "index.html", HERE / "demo.css",
                   HERE / "simulation.js", HERE / "demo.js"}
        original_open = Path.open
        reads = set()

        def guarded_open(path, *args, **kwargs):
            self.assertIn(path, allowed)
            reads.add(path)
            return original_open(path, *args, **kwargs)

        with patch.object(Path, "open", guarded_open), \
             patch.object(sqlite3, "connect", side_effect=AssertionError("database access")), \
             patch.object(subprocess, "Popen", side_effect=AssertionError("process execution")), \
             patch.object(socket.socket, "connect", side_effect=AssertionError("network connection")):
            assets = demo.build_assets()
        self.assertEqual(reads, allowed)
        self.assertEqual(set(assets), {"/", "/panel.css", "/demo.css", "/timeline.js",
                                      "/simulation.js", "/demo.js"})
        page = assets["/"][1].decode("utf-8")
        self.assertIn("DEMO / SIMULATION", page)
        self.assertIn('id="bootTimeline"', page)
        self.assertIn("nenhuma API consultada", page)
        timeline_js = assets["/timeline.js"][1].decode("utf-8")
        self.assertIn("async function loadBoots()", timeline_js)
        self.assertIn("API confirmou (simulado)", timeline_js)

    def test_local_server_rejects_production_paths_and_other_hosts(self):
        connections = []
        original_connect = socket.socket.connect

        def guarded_connect(sock, address):
            self.assertEqual(address[0], "127.0.0.1")
            connections.append(address)
            return original_connect(sock, address)

        with patch.object(sqlite3, "connect", side_effect=AssertionError("database access")), \
             patch.object(subprocess, "Popen", side_effect=AssertionError("process execution")), \
             patch.object(socket.socket, "connect", guarded_connect):
            with demo.make_server() as server:
                self.assertEqual(server.server_address[0], "127.0.0.1")
                thread = threading.Thread(target=server.serve_forever)
                thread.start()
                try:
                    def request(path, method="GET", headers=None):
                        connection = http.client.HTTPConnection("127.0.0.1", server.server_port, timeout=3)
                        connection.request(method, path, headers=headers or {})
                        response = connection.getresponse()
                        data = response.read()
                        result = response.status, response.getheader("Content-Security-Policy"), data
                        connection.close()
                        return result

                    status, csp, data = request("/")
                    self.assertEqual(status, 200)
                    self.assertIn("connect-src 'none'", csp)
                    self.assertIn(b"DEMO / SIMULATION", data)
                    for path in ("/api/boots", "/api/overview", "/../demo.py", "/demo.py",
                                 "/index.html?file=anything"):
                        self.assertEqual(request(path)[0], 404)
                    self.assertEqual(request("/", "POST")[0], 501)
                    self.assertEqual(request("/", headers={"Host": "example.invalid"})[0], 400)
                    for path in ("/panel.css", "/demo.css", "/timeline.js",
                                 "/simulation.js", "/demo.js"):
                        self.assertEqual(request(path)[0], 200)
                finally:
                    server.shutdown()
                    thread.join(timeout=3)
                self.assertFalse(thread.is_alive())
        self.assertTrue(connections)

    def test_demo_has_no_outbound_or_production_dependencies(self):
        tree = ast.parse((HERE / "demo.py").read_text(encoding="utf-8"))
        imports = []
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                imports.extend(alias.name for alias in node.names)
            elif isinstance(node, ast.ImportFrom):
                imports.append(node.module)
        self.assertEqual(set(imports), {"http.server", "pathlib"})
        assets = demo.build_assets()
        for path in ("/timeline.js", "/simulation.js", "/demo.js"):
            source = assets[path][1].decode("utf-8")
            self.assertNotRegex(source, r"\bfetch\s*\(")
            for name in ("XMLHttpRequest", "WebSocket", "EventSource", "sendBeacon"):
                self.assertNotIn(name, source)
        self.assertIn("connect-src 'none'", demo.CSP)

    def test_changed_panel_contract_fails_closed(self):
        panel = demo.PANEL.read_text(encoding="utf-8")
        for original in ("Pronto = SSH confirmado pela API", "API confirmou"):
            with self.subTest(original=original):
                def read_text(path, *args, **kwargs):
                    if path == demo.PANEL:
                        return panel.replace(original, "changed")
                    return original_read_text(path, *args, **kwargs)

                original_read_text = Path.read_text
                with patch.object(Path, "read_text", read_text):
                    with self.assertRaises(ValueError):
                        demo.build_assets()


if __name__ == "__main__":
    unittest.main()
