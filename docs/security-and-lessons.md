# Security Model & Lessons Learned

**Language:** 🇺🇸 English | [🇧🇷 Português](security-and-lessons.pt-BR.md)

## Security Controls
- **Zero router port forwarding:** inbound Alexa status checks use HTTPS via Tailscale Funnel (`443 -> 127.0.0.1:8765`); power commands are pulled outbound by the controller from AWS SQS.
- **Status API hardening:** dedicated unprivileged user, 256-bit Bearer token checked with `hmac.compare_digest`, in-memory rate limit (30 req / 60 s), 5 s HTTP socket timeout, strict allowlist of host names, and systemd hardening (`ProtectSystem=strict`, `PrivateDevices=true`, capabilities dropped).
- **Signed power commands:** every SQS payload is signed with HMAC-SHA256 using a 256-bit shared key. Shutdown commands require `confirmationStatus == "CONFIRMED"` from Alexa and include `"confirmado": true` inside the HMAC signature.
- **Replay & duplicate protection:** messages expire after 60 s (`-30 s <= age <= 60 s`), UUID v4 primary key in SQLite prevents re-execution, and `INCERTO` commands are never retried automatically.
- **LAN-only Admin Dashboard:** binds strictly to the controller's LAN IP (`192.0.2.10:8780`), enforces a LAN CIDR allowlist (`403` otherwise), blocks non-GET methods (`405`), runs with `ProtectSystem=strict`, and never reads secret files.
- **Dedicated SSH keys & least privilege:** separate ED25519 keys per host, Windows SSH firewall restricted to the controller IP, Linux `sudoers.d` restricted to `reboot` and `poweroff` only.

## Key Lessons Learned
1. **Alexa+ Early Access breaks custom skills:** commands worked in the Alexa Developer Simulator yet never reached Lambda/SQS from a physical Echo device enrolled in Alexa+ Early Access. Switching back to **Classic Alexa** fixed it immediately.
2. **Intent disambiguation matters:** short phrases like *"check server"* collided with the power-on intent until ~10 explicit sample utterances were added to the status intent.
3. **Systemd `ProtectHome=true` blocks `/root/.ssh`:** use a dedicated drop-in (`ProtectHome=read-only`) on the SQS consumer unit so SSH shutdown commands can read private keys while keeping home directories read-only.
4. **Windows `shutdown.exe /f`:** closes unsaved applications abruptly — consider omitting `/f` or adding a warning delay if preferred.
5. **Pre-push audit:** always run `python3 scripts/audit-public.py` to check both working tree files and full Git history before pushing.
