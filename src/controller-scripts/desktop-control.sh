#!/bin/bash
# Power & status controller for the Windows desktop host

PC_IP="192.0.2.20"
PC_USER="desktop-user"
SSH_KEY="/root/.ssh/id_ed25519_desktop"

SSH_OPTS=(
  -i "$SSH_KEY"
  -o BatchMode=yes
  -o ConnectTimeout=5
  -o StrictHostKeyChecking=yes
)

pc_online() {
  timeout 3 bash -c "</dev/tcp/$PC_IP/22" 2>/dev/null
}

case "${1:-}" in
  status)
    if pc_online; then
      echo "ligado"
      exit 0
    else
      echo "desligado"
      exit 1
    fi
    ;;

  ligar)
    if pc_online; then
      echo "ja_ligado"
    else
      /usr/local/bin/wake-desktop.sh >/dev/null || exit $?
      echo "sinal_enviado"
    fi
    ;;

  reiniciar)
    if ! pc_online; then
      echo "desligado"
      exit 1
    fi
    ssh "${SSH_OPTS[@]}" "$PC_USER@$PC_IP" \
      'shutdown.exe /r /t 5 /f /c "Reboot requested by controller"' >/dev/null
    echo "reiniciando"
    ;;

  desligar)
    if ! pc_online; then
      echo "ja_desligado"
      exit 0
    fi
    ssh "${SSH_OPTS[@]}" "$PC_USER@$PC_IP" \
      'shutdown.exe /s /t 5 /f /c "Shutdown requested by controller"' >/dev/null
    echo "desligando"
    ;;

  *)
    echo "Usage: desktop-control.sh {status|ligar|reiniciar|desligar}"
    exit 2
    ;;
esac
