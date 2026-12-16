import gc
import importlib.util
import os
import sqlite3
import sys
import tempfile
import unittest
from contextlib import closing
from concurrent.futures import ThreadPoolExecutor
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

    def test_admin_logs_accept_deployed_and_existing_service_names(self):
        path = Path(__file__).resolve().parent.parent / "admin-panel" / "server.py"
        spec = importlib.util.spec_from_file_location("test_admin_server", path)
        admin = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(admin)
        with patch.object(admin, "run_cmd", return_value=(0, "", "")) as run:
            for name in ("ligapc-bot.service", "rede-bento-admin.service", "telegram-bot.service"):
                admin.ler_logs_servicos(name)
                self.assertEqual(run.call_args.args[0][-2:], ["-u", name])

    def test_admin_hides_missing_service_aliases_when_alternative_exists(self):
        path = Path(__file__).resolve().parent.parent / "admin-panel" / "server.py"
        spec = importlib.util.spec_from_file_location("test_admin_server", path)
        admin = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(admin)
        missing = {"telegram-bot.service", "admin-panel.service", "boot-monitor.service"}

        def fake_systemctl(command, timeout):
            state = "not-found" if command[2] in missing else "loaded"
            return 0, f"LoadState={state}\nActiveState=active", ""

        with patch.object(admin, "run_cmd", side_effect=fake_systemctl):
            services = {item["unit"] for item in admin.ler_servicos()}
        self.assertIn("ligapc-bot.service", services)
        self.assertIn("rede-bento-admin.service", services)
        self.assertFalse(services & missing)

    def test_disabled_notifications_do_not_claim_delivery(self):
        self.tracker.start("request", "Desktop", 180)
        self.tracker.fail("request", "timeout")
        with patch.dict(os.environ, {}, clear=True), \
             patch("boot_monitor.urllib.request.urlopen") as urlopen:
            enabled = boot_monitor.notification_setting()
            boot_monitor.record_unavailable_notifications(self.tracker, enabled)
        self.assertFalse(enabled)
        self.assertEqual(self.row()["notification_state"], "disabled")
        self.assertIsNone(self.row()["notified_at"])
        self.assertEqual(self.tracker.unnotified(), [])
        urlopen.assert_not_called()

    def test_enabled_notifications_still_block_unverified_recipient(self):
        self.tracker.start("request", "Desktop", 180)
        self.tracker.fail("request", "timeout")
        with patch.dict(os.environ, {"BOOT_TELEGRAM_ENABLED": "true", "TOKEN": "placeholder",
                                     "AUTHORIZED_CHAT_ID": "placeholder"}, clear=True), \
             patch("boot_monitor.urllib.request.urlopen") as urlopen:
            enabled = boot_monitor.notification_setting()
            boot_monitor.record_unavailable_notifications(self.tracker, enabled)
        self.assertTrue(enabled)
        self.assertEqual(self.row()["notification_state"], "blocked_unverified")
        self.assertIsNone(self.row()["notified_at"])
        self.assertFalse(self.tracker.mark_notified("request"))
        urlopen.assert_not_called()

    def test_notification_setting_rejects_invalid_values(self):
        with patch.dict(os.environ, {"BOOT_TELEGRAM_ENABLED": "invalid"}, clear=True):
            with self.assertRaises(ValueError):
                boot_monitor.notification_setting()

    def test_legacy_notification_status_is_not_assumed_sent(self):
        path = os.path.join(self.tmp.name, "legacy-boot.db")
        with closing(sqlite3.connect(path)) as db, db:
            db.execute("""
                CREATE TABLE boot_attempts (
                    id TEXT PRIMARY KEY, machine TEXT NOT NULL, received_at REAL NOT NULL,
                    deadline_at REAL NOT NULL, wol_sent_at REAL, wol_skipped INTEGER DEFAULT 0,
                    reachable_at REAL, ready_at REAL, failed_at REAL, failure TEXT, notified_at REAL
                )
            """)
            db.execute("INSERT INTO boot_attempts (id, machine, received_at, deadline_at, ready_at, notified_at) "
                       "VALUES ('old', 'Desktop', 1, 181, 2, 3)")
            db.execute("INSERT INTO boot_attempts (id, machine, received_at, deadline_at, failed_at, failure) "
                       "VALUES ('pending', 'Server', 1, 181, 181, 'timeout')")
        with ThreadPoolExecutor(max_workers=4) as pool:
            trackers = list(pool.map(lambda _: BootTracker(path, clock=lambda: self.now), range(4)))
        tracker = trackers[0]
        self.assertEqual([row["id"] for row in tracker.unnotified()], ["pending"])
        with closing(sqlite3.connect(path)) as db:
            self.assertEqual(db.execute("SELECT notified_at, notification_state FROM boot_attempts "
                                        "WHERE id = 'old'").fetchone(), (3, "legacy_unknown"))
        with closing(sqlite3.connect(path)) as db, db:
            db.execute("INSERT INTO boot_attempts (id, machine, received_at, deadline_at, ready_at, notified_at) "
                       "VALUES ('old-writer', 'Desktop', 1, 181, 2, 4)")
        BootTracker(path)
        with closing(sqlite3.connect(path)) as db:
            self.assertEqual(db.execute("SELECT notification_state FROM boot_attempts "
                                        "WHERE id = 'old-writer'").fetchone()[0], "legacy_unknown")

    def test_existing_bot_rejects_unauthorized_sender(self):
        path = Path(__file__).resolve().parent.parent / "telegram-bot" / "bot.py"
        spec = importlib.util.spec_from_file_location("test_telegram_bot", path)
        bot = importlib.util.module_from_spec(spec)
        with patch.dict(os.environ, {"TELEGRAM_BOT_TOKEN": "placeholder", "AUTHORIZED_CHAT_ID": "1"}):
            spec.loader.exec_module(bot)
        with patch.object(bot, "responder") as respond, patch.object(bot, "ligar_desktop") as power_on, \
             patch.object(bot, "responder_callback") as callback_response:
            bot.tratar_mensagem({"from": {"id": 2}, "chat": {"id": 3, "type": "private"},
                                 "text": "ligar desktop"})
            bot.tratar_callback({"from": {"id": 2}})
        respond.assert_not_called()
        power_on.assert_not_called()
        callback_response.assert_not_called()

    def test_existing_bot_group_message_does_not_create_recipient(self):
        path = Path(__file__).resolve().parent.parent / "telegram-bot" / "bot.py"
        spec = importlib.util.spec_from_file_location("test_telegram_bot", path)
        bot = importlib.util.module_from_spec(spec)
        with patch.dict(os.environ, {"TELEGRAM_BOT_TOKEN": "placeholder", "AUTHORIZED_CHAT_ID": "1"}):
            spec.loader.exec_module(bot)
        with patch.object(bot, "responder") as respond, patch.object(bot, "porta_aberta", return_value=True), \
             patch("boot_monitor.urllib.request.urlopen") as urlopen:
            bot.tratar_mensagem({"from": {"id": 1}, "chat": {"id": -1, "type": "group"},
                                 "text": "status desktop"})
        respond.assert_called_once()
        urlopen.assert_not_called()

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
