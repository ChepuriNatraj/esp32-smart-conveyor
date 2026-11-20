#!/usr/bin/env bash
set -e
cd "$(dirname "$0")/backend"
if [ ! -d .venv ]; then
  python3 -m venv .venv
fi
.venv/bin/pip install -q -r requirements.txt
if [ -f ../.env ]; then
  set -a
  . ../.env
  set +a
fi
HOST_IP="$(hostname -I 2>/dev/null | awk '{print $1}')"
BROKER_HOST="${MQTT_HOST:-localhost}"
BROKER_PORT="${MQTT_PORT:-1883}"
echo "Dashboard on this laptop:      http://localhost:${PORT:-5000}"
echo "Dashboard from other devices:  http://${HOST_IP:-<laptop-ip>}:${PORT:-5000}"
echo "Put this in firmware config.h: #define MQTT_HOST \"${HOST_IP:-<laptop-ip>}\""
case " $* " in
  *" --simulate "*) ;;
  *)
    if ! (exec 3<>"/dev/tcp/${BROKER_HOST}/${BROKER_PORT}") 2>/dev/null; then
      echo "No MQTT broker answering on ${BROKER_HOST}:${BROKER_PORT}. Install and start mosquitto first (see docs/UPGRADE_V2.md section 6)." >&2
      exit 1
    fi
    ;;
esac
if [ -z "${GEMINI_API_KEY}" ]; then
  echo "GEMINI_API_KEY is empty: the AI advisor stays off, everything else works."
fi
exec .venv/bin/python app.py "$@"
