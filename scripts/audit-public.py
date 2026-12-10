#!/usr/bin/env python3
"""
Generic pre-push secret & private-network auditor for TV Box Linux Controller.
Checks all repository files and Git history for accidental secrets, RFC1918 LAN IPs,
Tailscale CGNAT IPs/domains, private keys, and bot tokens.
"""

import pathlib
import re
import subprocess
import sys

ROOT = pathlib.Path(__file__).resolve().parent.parent
SELF = pathlib.Path(__file__).resolve()
SKIP_DIRS = {".git", "__pycache__", ".venv", "venv"}

PATTERNS = [
    ("RFC1918 LAN IP", r"\b(192\.168\.\d+\.\d+|10\.\d+\.\d+\.\d+)\b"),
    ("Tailscale CGNAT IP", r"\b100\.(6[4-9]|[7-9]\d|1[0-1]\d|12[0-7])\.\d+\.\d+\b"),
    ("Tailscale MagicDNS domain", r"\b[a-z0-9-]+\.tail[a-z0-9]+\.ts\.net\b"),
    ("AWS Access Key", r"AKIA[0-9A-Z]{16}"),
    ("Private SSH/PEM key", r"BEGIN (OPENSSH|RSA|EC) PRIVATE KEY"),
    ("Telegram Bot Token", r"\b\d{8,10}:[A-Za-z0-9_-]{30,}\b"),
    ("256-bit hex secret", r"(?i)(token|hmac|secret|key)\s*[:=]\s*['\"]?[0-9a-f]{64}['\"]?"),
]


def scan(label, text):
    hits = []
    for name, pat in PATTERNS:
        for m in re.finditer(pat, text):
            hits.append((label, name, m.group(0)))
    return hits


def main():
    findings = []
    count = 0
    for path in sorted(ROOT.rglob("*")):
        if not path.is_file() or any(p in SKIP_DIRS for p in path.parts) or path.resolve() == SELF:
            continue
        count += 1
        findings.extend(scan(str(path.relative_to(ROOT)), path.read_text(encoding="utf-8", errors="ignore")))

    if (ROOT / ".git").exists():
        res = subprocess.run(["git", "-C", str(ROOT), "log", "-p", "--all"], capture_output=True, text=True, errors="ignore", check=False)
        if res.returncode == 0 and res.stdout:
            findings.extend(scan("git-history", res.stdout))

    if findings:
        print(f"AUDIT FAILED ({len(findings)} findings):")
        for loc, name, val in findings[:50]:
            print(f"  - [{name}] {loc}: {val!r}")
        return 1

    print(f"GENERIC AUDIT PASSED: 0 leaks across {count} files.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
