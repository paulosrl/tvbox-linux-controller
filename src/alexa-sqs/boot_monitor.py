"""Monitor tracked boots independently of the short-lived SQS consumer."""

import json
import os
import socket
import time
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path

from boot_tracker import BootTracker
from controle import COMPUTADORES

STATUS_URL = "http://127.0.0.1:8765/status"
TOKEN_PATH = Path("/etc/alexa-status-api/token")
INTERVAL = 5


def reachable(machine):
    target = COMPUTADORES[machine]
    try:
        with socket.create_connection((target["host"], target["porta"]), timeout=2):
            return True
    except OSError:
        return False


def status_ready(machine):
    token = TOKEN_PATH.read_text(encoding="utf-8").strip()
    request = urllib.request.Request(
        STATUS_URL + "?" + urllib.parse.urlencode({"computador": machine}),
        headers={"Authorization": "Bearer " + token},
    )
    with urllib.request.urlopen(request, timeout=4) as response:
        result = json.load(response)
    return result.get("computador") == machine and result.get("estado") == "ligado"


def check_pending(tracker, now=time.time):
    for attempt in tracker.pending():
        identifier = attempt["id"]
        if now() >= attempt["deadline_at"]:
            tracker.fail(identifier, "timeout")
            continue
        if attempt["wol_sent_at"] is None and not attempt["wol_skipped"]:
            continue
        if attempt["reachable_at"] is None:
            if not reachable(attempt["machine"]):
                continue
            tracker.advance(identifier, "reachable")
        try:
            if status_ready(attempt["machine"]) and now() < attempt["deadline_at"]:
                tracker.advance(identifier, "ready")
        except (OSError, ValueError, urllib.error.URLError) as exc:
            print(f"Status API check failed: {type(exc).__name__}", flush=True)


def notification_setting():
    enabled = os.environ.get("BOOT_TELEGRAM_ENABLED", "false").lower()
    if enabled not in ("true", "false"):
        raise ValueError("BOOT_TELEGRAM_ENABLED must be true or false")
    return enabled == "true"


def record_unavailable_notifications(tracker, enabled):
    reason = "blocked_unverified" if enabled else "disabled"
    for attempt in tracker.unnotified():
        tracker.skip_notification(attempt["id"], reason)


def main():
    enabled = notification_setting()
    if enabled:
        print("Telegram notifications are blocked: recipient handling is not verified", flush=True)
    tracker = BootTracker()
    while True:
        check_pending(tracker)
        record_unavailable_notifications(tracker, enabled)
        time.sleep(INTERVAL)


if __name__ == "__main__":
    main()
