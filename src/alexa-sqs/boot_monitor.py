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


def notify(attempt):
    token = os.environ.get("TELEGRAM_BOT_TOKEN")
    chat_id = os.environ.get("AUTHORIZED_CHAT_ID")
    if not token or not chat_id:
        raise ValueError("Telegram credentials are not configured")
    if attempt["ready_at"] is not None:
        seconds = max(0, round(attempt["ready_at"] - attempt["received_at"]))
        text = f'{attempt["machine"]} ready in {seconds} s'
    elif attempt["failure"] == "timeout":
        text = f'{attempt["machine"]} failed to become ready before timeout'
    else:
        text = f'{attempt["machine"]} Wake-on-LAN command failed or could not be confirmed'
    body = json.dumps({"chat_id": chat_id, "text": text}).encode("utf-8")
    request = urllib.request.Request(
        f"https://api.telegram.org/bot{token}/sendMessage",
        data=body, headers={"Content-Type": "application/json"},
    )
    with urllib.request.urlopen(request, timeout=10) as response:
        result = json.load(response)
    if not result.get("ok"):
        raise RuntimeError("Telegram rejected notification")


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


def main():
    enabled = os.environ.get("BOOT_TELEGRAM_ENABLED", "true").lower()
    if enabled not in ("true", "false"):
        raise ValueError("BOOT_TELEGRAM_ENABLED must be true or false")
    tracker = BootTracker()
    while True:
        check_pending(tracker)
        for attempt in tracker.unnotified():
            if enabled == "true":
                try:
                    notify(attempt)
                    tracker.mark_notified(attempt["id"])
                except (OSError, ValueError, KeyError, RuntimeError, urllib.error.URLError) as exc:
                    print(f"Telegram notification failed; check credentials and connectivity: {type(exc).__name__}", flush=True)
            else:
                tracker.mark_notified(attempt["id"])
        time.sleep(INTERVAL)


if __name__ == "__main__":
    main()
