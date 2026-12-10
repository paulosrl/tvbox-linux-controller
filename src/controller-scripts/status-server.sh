#!/bin/sh
ssh -o BatchMode=yes -o ConnectTimeout=5 -i /root/.ssh/id_ed25519_server server-user@192.0.2.30 'hostname; uptime; free -h | head -2; df -h / | tail -1'
