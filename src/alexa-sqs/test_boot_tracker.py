import gc
import importlib.util
import os
import sqlite3
import sys
import tempfile
import unittest
from contextlib import closing
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock, patch

import boot_monitor
from boot_tracker import BootTracker


class BootTrackerTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.addCleanup(gc.collect)
        self.path = os.path.join(self.tmp.name, "commands.db")
        self.now = 1000.0
        self.tracker = BootTracker(self.path, clock=lambda: self.now)

    def row(self):
        with closing(sqlite3.connect(self.path)) as db:
            db.row_factory = sqlite3.Row
            return dict(db.execute("SELECT * FROM boot_attempts WHERE id = 'request'").fetchone())

    def test_order_deduplication_and_persistence(self):
        self.assertTrue(self.tracker.start("request", "Desktop", 180))
        self.assertFalse(self.tracker.start("request", "Desktop", 180))
        self.assertFalse(self.tracker.advance("request", "ready"))
        self.assertFalse(self.tracker.advance("request", "reachable"))
        self.now += 2
        self.assertTrue(self.tracker.advance("request", "wol_sent"))
        self.assertFalse(self.tracker.advance("request", "wol_sent"))
        self.now += 3
        self.assertTrue(self.tracker.advance("request", "reachable"))
        self.now += 33
        restarted = BootTracker(self.path, clock=lambda: self.now)
        self.assertTrue(restarted.advance("request", "ready"))
        self.assertFalse(restarted.fail("request", "timeout"))
        row = self.row()
        self.assertEqual((row["received_at"], row["wol_sent_at"], row["reachable_at"], row["ready_at"]),
                         (1000, 1002, 1005, 1038))
        self.assertEqual(len(restarted.unnotified()), 1)
        self.assertTrue(restarted.mark_notified("request"))
        self.assertFalse(restarted.mark_notified("request"))
        self.assertEqual(restarted.unnotified(), [])

    def test_already_online_skips_wol(self):
        self.tracker.start("request", "Server", 180)
        self.assertTrue(self.tracker.already_online("request"))
        self.assertFalse(self.tracker.advance("request", "wol_sent"))
        self.assertTrue(self.tracker.advance("request", "reachable"))
        self.assertTrue(self.tracker.advance("request", "ready"))
        self.assertIsNone(self.row()["wol_sent_at"])

    def test_wol_failure_is_terminal(self):
        self.tracker.start("request", "Server", 180)
        self.assertTrue(self.tracker.fail("request", "wol_failed"))
        self.assertFalse(self.tracker.advance("request", "wol_sent"))
        self.assertEqual(self.row()["failure"], "wol_failed")

    @patch("boot_monitor.status_ready")
    @patch("boot_monitor.reachable")
    def test_monitor_requires_status_confirmation(self, reachable, status):
        self.tracker.start("request", "Desktop", 180)
        self.tracker.advance("request", "wol_sent")
        reachable.return_value = True
        status.return_value = False
        boot_monitor.check_pending(self.tracker, now=lambda: self.now)
        self.assertEqual(self.row()["reachable_at"], self.now)
        self.assertIsNone(self.row()["ready_at"])
        status.return_value = True
        self.now += 4
        boot_monitor.check_pending(self.tracker, now=lambda: self.now)
        self.assertEqual(self.row()["ready_at"], self.now)

    @patch("boot_monitor.status_ready")
    @patch("boot_monitor.reachable")
    def test_timeout_after_restart_without_network(self, reachable, status):
        self.tracker.start("request", "Desktop", 180)
        self.tracker.advance("request", "wol_sent")
        self.now += 180
        restarted = BootTracker(self.path, clock=lambda: self.now)
        boot_monitor.check_pending(restarted, now=lambda: self.now)
        self.assertEqual(self.row()["failure"], "timeout")
        reachable.assert_not_called()
        status.assert_not_called()

    @patch("boot_monitor.status_ready", side_effect=OSError("unavailable"))
    @patch("boot_monitor.reachable", return_value=True)
    def test_status_errors_remain_pending_until_timeout(self, reachable, status):
        self.tracker.start("request", "Desktop", 180)
        self.tracker.advance("request", "wol_sent")
        boot_monitor.check_pending(self.tracker, now=lambda: self.now)
        self.assertIsNone(self.row()["ready_at"])
        self.now += 180
        boot_monitor.check_pending(self.tracker, now=lambda: self.now)
        self.assertEqual(self.row()["failure"], "timeout")

    def test_existing_database_is_preserved(self):
        with closing(sqlite3.connect(self.path)) as db, db:
            db.execute("CREATE TABLE comandos (id TEXT)")
            db.execute("INSERT INTO comandos VALUES ('existing')")
        BootTracker(self.path)
        with closing(sqlite3.connect(self.path)) as db:
            self.assertEqual(db.execute("SELECT id FROM comandos").fetchone()[0], "existing")

    def test_admin_reads_recent_boots_and_legacy_databases(self):
        path = Path(__file__).resolve().parent.parent / "admin-panel" / "server.py"
        spec = importlib.util.spec_from_file_location("test_admin_server", path)
        admin = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(admin)
        legacy = Path(self.tmp.name) / "legacy.db"
        with closing(sqlite3.connect(legacy)):
            pass
        with patch.object(admin, "SQLITE_DB", legacy):
            self.assertEqual(admin.ler_boots_sqlite()["itens"], [])
        self.tracker.start("request", "Desktop", 180)
        with patch.object(admin, "SQLITE_DB", Path(self.path)):
            result = admin.ler_boots_sqlite()
        self.assertTrue(result["ok"])
        self.assertEqual(result["itens"][0]["machine"], "Desktop")
        self.assertNotIn("id", result["itens"][0])

    def test_telegram_ready_message(self):
        attempt = {"machine": "Desktop", "received_at": 1000, "ready_at": 1038, "failure": None}
        response = Mock()
        response.__enter__ = Mock(return_value=response)
        response.__exit__ = Mock(return_value=False)
        response.read.return_value = b'{"ok": true}'
        with patch.dict(os.environ, {"TELEGRAM_BOT_TOKEN": "placeholder", "AUTHORIZED_CHAT_ID": "placeholder"}):
            with patch("boot_monitor.urllib.request.urlopen", return_value=response) as urlopen:
                boot_monitor.notify(attempt)
        request = urlopen.call_args.args[0]
        self.assertIn(b"Desktop ready in 38 s", request.data)

    def test_telegram_power_on_tracks_already_online(self):
        path = Path(__file__).resolve().parent.parent / "telegram-bot" / "bot.py"
        spec = importlib.util.spec_from_file_location("test_telegram_bot", path)
        bot = importlib.util.module_from_spec(spec)
        with patch.dict(os.environ, {"TELEGRAM_BOT_TOKEN": "placeholder", "AUTHORIZED_CHAT_ID": "1"}):
            spec.loader.exec_module(bot)
        with patch.object(bot.boot_tracker, "BootTracker", return_value=self.tracker), \
             patch.object(bot.uuid, "uuid4", return_value="request"), \
             patch.object(bot, "porta_aberta", return_value=True), \
             patch.object(bot, "executar") as execute, \
             patch.object(bot, "responder"):
            bot.ligar_desktop(1)
        execute.assert_not_called()
        self.assertEqual(self.row()["wol_skipped"], 1)

    def test_telegram_wol_failure_is_not_reported_as_sent(self):
        path = Path(__file__).resolve().parent.parent / "telegram-bot" / "bot.py"
        spec = importlib.util.spec_from_file_location("test_telegram_bot", path)
        bot = importlib.util.module_from_spec(spec)
        with patch.dict(os.environ, {"TELEGRAM_BOT_TOKEN": "placeholder", "AUTHORIZED_CHAT_ID": "1"}):
            spec.loader.exec_module(bot)
        with patch.object(bot.boot_tracker, "BootTracker", return_value=self.tracker), \
             patch.object(bot.uuid, "uuid4", return_value="request"), \
             patch.object(bot, "porta_aberta", return_value=False), \
             patch.object(bot, "executar", return_value=SimpleNamespace(returncode=1, stdout="")), \
             patch.object(bot, "responder") as respond, \
             patch.object(bot, "esperar_host") as wait:
            bot.ligar_desktop(1)
        self.assertEqual(self.row()["failure"], "wol_failed")
        self.assertIn("Wake-on-LAN", respond.call_args.args[1])
        wait.assert_not_called()

    def test_alexa_duplicate_does_not_repeat_wol(self):
        path = Path(__file__).resolve().parent / "consumer.py"
        spec = importlib.util.spec_from_file_location("test_consumer", path)
        consumer = importlib.util.module_from_spec(spec)
        with patch.dict(sys.modules, {"boto3": SimpleNamespace(client=Mock())}):
            spec.loader.exec_module(consumer)
        with closing(sqlite3.connect(self.path)) as db, db:
            db.execute("CREATE TABLE comandos (id TEXT PRIMARY KEY, operacao TEXT, computador TEXT, "
                       "recebido_em TEXT, status TEXT, resultado TEXT)")
        data = {"id": "request", "operacao": "ligar", "computador": "Desktop", "tipo": "REAL"}
        with patch.object(consumer.estados, "BANCO", self.path), \
             patch.object(consumer.boot_tracker, "BootTracker", return_value=self.tracker), \
             patch.object(consumer, "autorizar", return_value=(True, "ok")), \
             patch.object(consumer, "executar_autorizado_detalhado", return_value=("Comando executado", "sinal_enviado")) as execute:
            self.assertTrue(consumer.processar(data))
            self.assertTrue(consumer.processar(data))
        execute.assert_called_once()
        self.assertIsNotNone(self.row()["wol_sent_at"])


if __name__ == "__main__":
    unittest.main()
