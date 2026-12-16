"""Persistent, network-independent tracking for power-on requests."""

import os
import sqlite3
import time
from contextlib import closing

DB_PATH = "/var/lib/alexa-sqs/comandos.db"
STAGES = ("received", "wol_sent", "reachable", "ready")


class BootTracker:
    def __init__(self, path=DB_PATH, clock=time.time):
        self.path = path
        self.clock = clock
        with closing(self.connect()) as db, db:
            db.execute("BEGIN IMMEDIATE")
            db.execute("""
                CREATE TABLE IF NOT EXISTS boot_attempts (
                    id TEXT PRIMARY KEY,
                    machine TEXT NOT NULL,
                    received_at REAL NOT NULL,
                    deadline_at REAL NOT NULL,
                    wol_sent_at REAL,
                    wol_skipped INTEGER NOT NULL DEFAULT 0,
                    reachable_at REAL,
                    ready_at REAL,
                    failed_at REAL,
                    failure TEXT,
                    notified_at REAL,
                    notification_state TEXT
                )
            """)
            columns = {row["name"] for row in db.execute("PRAGMA table_info(boot_attempts)")}
            if "notification_state" not in columns:
                db.execute("ALTER TABLE boot_attempts ADD COLUMN notification_state TEXT")
            db.execute(
                "UPDATE boot_attempts SET notification_state = 'legacy_unknown' "
                "WHERE notified_at IS NOT NULL AND notification_state IS NULL"
            )

    def connect(self):
        db = sqlite3.connect(self.path, timeout=10)
        db.row_factory = sqlite3.Row
        return db

    def start(self, identifier, machine, timeout):
        if not identifier or machine not in ("Desktop", "Server") or timeout <= 0:
            raise ValueError("Invalid boot request")
        now = self.clock()
        with closing(self.connect()) as db, db:
            result = db.execute(
                "INSERT OR IGNORE INTO boot_attempts (id, machine, received_at, deadline_at) VALUES (?, ?, ?, ?)",
                (identifier, machine, now, now + timeout),
            )
            return result.rowcount == 1

    def advance(self, identifier, stage):
        if stage not in STAGES[1:]:
            raise ValueError("Invalid boot stage")
        conditions = {
            "wol_sent": "wol_sent_at IS NULL AND wol_skipped = 0",
            "reachable": "(wol_sent_at IS NOT NULL OR wol_skipped = 1) AND reachable_at IS NULL",
            "ready": "reachable_at IS NOT NULL AND ready_at IS NULL",
        }
        with closing(self.connect()) as db, db:
            result = db.execute(
                f"UPDATE boot_attempts SET {stage}_at = ? WHERE id = ? "
                f"AND failed_at IS NULL AND ready_at IS NULL AND {conditions[stage]}",
                (self.clock(), identifier),
            )
            return result.rowcount == 1

    def already_online(self, identifier):
        with closing(self.connect()) as db, db:
            return db.execute(
                "UPDATE boot_attempts SET wol_skipped = 1 WHERE id = ? AND wol_sent_at IS NULL "
                "AND failed_at IS NULL AND ready_at IS NULL",
                (identifier,),
            ).rowcount == 1

    def fail(self, identifier, reason):
        if reason not in ("timeout", "wol_failed"):
            raise ValueError("Invalid failure reason")
        with closing(self.connect()) as db, db:
            return db.execute(
                "UPDATE boot_attempts SET failed_at = ?, failure = ? WHERE id = ? "
                "AND failed_at IS NULL AND ready_at IS NULL",
                (self.clock(), reason, identifier),
            ).rowcount == 1

    def pending(self):
        with closing(self.connect()) as db, db:
            return [dict(row) for row in db.execute(
                "SELECT * FROM boot_attempts WHERE ready_at IS NULL AND failed_at IS NULL ORDER BY received_at"
            )]

    def unnotified(self):
        with closing(self.connect()) as db, db:
            return [dict(row) for row in db.execute(
                "SELECT * FROM boot_attempts WHERE notified_at IS NULL AND notification_state IS NULL AND "
                "(ready_at IS NOT NULL OR failed_at IS NOT NULL) ORDER BY received_at"
            )]

    def mark_notified(self, identifier):
        with closing(self.connect()) as db, db:
            return db.execute(
                "UPDATE boot_attempts SET notified_at = ?, notification_state = 'sent' "
                "WHERE id = ? AND notified_at IS NULL AND notification_state IS NULL "
                "AND (ready_at IS NOT NULL OR failed_at IS NOT NULL)",
                (self.clock(), identifier),
            ).rowcount == 1

    def skip_notification(self, identifier, reason):
        if reason not in ("disabled", "blocked_unverified"):
            raise ValueError("Invalid notification reason")
        with closing(self.connect()) as db, db:
            return db.execute(
                "UPDATE boot_attempts SET notification_state = ? WHERE id = ? "
                "AND notified_at IS NULL AND notification_state IS NULL "
                "AND (ready_at IS NOT NULL OR failed_at IS NOT NULL)",
                (reason, identifier),
            ).rowcount == 1


def timeout_seconds():
    value = int(os.environ.get("BOOT_TIMEOUT_SECONDS", "180"))
    if value <= 0:
        raise ValueError("BOOT_TIMEOUT_SECONDS must be positive")
    return value
