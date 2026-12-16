import ast
from contextlib import redirect_stdout
from html.parser import HTMLParser
import importlib.util
import io
from pathlib import Path
import socket
import sqlite3
import subprocess
import unittest
from unittest.mock import patch


HERE = Path(__file__).resolve().parent
spec = importlib.util.spec_from_file_location("isolated_demo", HERE / "demo.py")
demo = importlib.util.module_from_spec(spec)
spec.loader.exec_module(demo)


class References(HTMLParser):
    def __init__(self):
        super().__init__()
        self.urls = []
        self.csp = ""

    def handle_starttag(self, tag, attrs):
        attrs = dict(attrs)
        for key in ("src", "href", "action"):
            if key in attrs:
                self.urls.append(attrs[key])
        if tag == "meta" and attrs.get("http-equiv") == "Content-Security-Policy":
            self.csp = attrs.get("content", "")


class DemoIsolationTests(unittest.TestCase):
    def test_launcher_checks_only_local_demo_assets_without_network_or_database(self):
        allowed = {HERE / name for name in demo.ASSETS}
        original_is_file = Path.is_file
        checked = set()

        def guarded_is_file(path):
            self.assertIn(path, allowed)
            checked.add(path)
            return original_is_file(path)

        output = io.StringIO()
        with patch.object(Path, "is_file", guarded_is_file), \
             patch.object(sqlite3, "connect", side_effect=AssertionError("database access")), \
             patch.object(subprocess, "Popen", side_effect=AssertionError("process execution")), \
             patch.object(socket, "socket", side_effect=AssertionError("network access")), \
             redirect_stdout(output):
            demo.main()
        self.assertEqual(checked, allowed)
        self.assertEqual(output.getvalue().strip(),
                         "DEMO / SIMULATION: " + (HERE / "index.html").as_uri())

    def test_page_references_only_local_files_and_blocks_connections(self):
        page = (HERE / "index.html").read_text(encoding="utf-8")
        self.assertIn("DEMO / SIMULATION", page)
        self.assertIn("Nenhuma conexão ou mensagem real", page)
        for stage in ("command", "wol", "connecting", "ready"):
            self.assertIn('id="step-' + stage + '"', page)
        self.assertIn("Alexa, prepare my computer", page)
        self.assertLess(page.index("Alexa, prepare my computer"), page.index('id="step-command"'))
        self.assertIn("Testar timeout", page)
        self.assertIn('class="toast-region" aria-live="polite"', page)
        self.assertLess(page.index('id="toast"'), page.index("</main>"))
        references = References()
        references.feed(page)
        self.assertEqual(set(references.urls), {"./demo.css", "./simulation.js", "./demo.js"})
        self.assertIn("connect-src 'none'", references.csp)
        self.assertIn("default-src 'none'", references.csp)

    def test_demo_has_no_outbound_or_production_dependencies(self):
        tree = ast.parse((HERE / "demo.py").read_text(encoding="utf-8"))
        imports = []
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                imports.extend(alias.name for alias in node.names)
            elif isinstance(node, ast.ImportFrom):
                imports.append(node.module)
        self.assertEqual(set(imports), {"pathlib"})
        for name in ("simulation.js", "demo.js"):
            source = (HERE / name).read_text(encoding="utf-8")
            self.assertNotRegex(source, r"\bfetch\s*\(")
            for name in ("XMLHttpRequest", "WebSocket", "EventSource", "sendBeacon",
                         "localStorage", "sessionStorage", "indexedDB",
                         "getUserMedia", "mediaDevices", "SpeechRecognition"):
                self.assertNotIn(name, source)

    def test_missing_asset_fails_without_advertising_a_demo(self):
        original_is_file = Path.is_file

        def is_file(path):
            return False if path == HERE / "demo.js" else original_is_file(path)

        output = io.StringIO()
        with patch.object(Path, "is_file", is_file), redirect_stdout(output):
            with self.assertRaises(FileNotFoundError):
                demo.main()
        self.assertEqual(output.getvalue(), "")


if __name__ == "__main__":
    unittest.main()
