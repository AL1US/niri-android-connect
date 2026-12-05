#!/usr/bin/env bash
set -euo pipefail

PORT="${NIRI_CONNECT_PORT:-8765}"
DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"

if command -v adb >/dev/null 2>&1 && adb get-state >/dev/null 2>&1; then
  adb reverse "tcp:${PORT}" "tcp:${PORT}" >/dev/null
  echo "USB (adb reverse): http://localhost:${PORT}"
fi

LOCAL_IP="$(ip -4 route get 1.1.1.1 2>/dev/null | awk '{for(i=1;i<=NF;i++) if($i=="src") {print $(i+1); exit}}' || true)"
if [[ -n "${LOCAL_IP}" ]]; then
  echo "Wi-Fi:             http://${LOCAL_IP}:${PORT}"
fi

exec python3 "${DIR}/server.py"
