#!/usr/bin/env bash
# serve_web.sh — lance l'interface web du studio sur 127.0.0.1:8200 (uvicorn).
#
# Idempotent : si un serveur écoute déjà 8200, on ne relance pas — on affiche
# simplement l'URL + le mot de passe. Écoute UNIQUEMENT 127.0.0.1 (jamais 0.0.0.0,
# jamais root). Accès distant via tunnel SSH : ssh -L 8200:127.0.0.1:8200 <hôte>.
set -euo pipefail

REPO_ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
VENV_PY="${REPO_ROOT}/venv/bin/python"
HOST="127.0.0.1"
PORT="8200"
AUTH_FILE="${REPO_ROOT}/web/.studio_auth"
LOG="${REPO_ROOT}/web/serveur.log"

cd "${REPO_ROOT}"

# Le mot de passe est généré par l'app au premier import si .studio_auth est absent.
"${VENV_PY}" - >/dev/null 2>&1 <<'PY'
import sys
sys.path.insert(0, "web")
import app  # déclenche la génération/lecture du mot de passe si .studio_auth absent
PY
MOT_DE_PASSE="$(cat "${AUTH_FILE}")"

deja_lance() {
  # Vrai si quelque chose écoute déjà 127.0.0.1:8200.
  if command -v ss >/dev/null 2>&1; then
    ss -ltn 2>/dev/null | grep -q "127.0.0.1:${PORT} "
  else
    "${VENV_PY}" - <<PY
import socket, sys
s = socket.socket()
sys.exit(0 if s.connect_ex(("127.0.0.1", ${PORT})) == 0 else 1)
PY
  fi
}

if deja_lance; then
  echo "== Serveur DÉJÀ en marche sur ${HOST}:${PORT} (idempotent, non relancé) =="
else
  echo "== Démarrage du serveur web sur ${HOST}:${PORT} =="
  nohup "${VENV_PY}" -m uvicorn app:app \
    --app-dir "${REPO_ROOT}/web" \
    --host "${HOST}" --port "${PORT}" \
    > "${LOG}" 2>&1 &
  # Laisse uvicorn ouvrir le port.
  for _ in $(seq 1 40); do
    deja_lance && break
    sleep 0.25
  done
fi

echo
echo "URL          : http://${HOST}:${PORT}"
echo "Utilisateur  : studio"
echo "Mot de passe : ${MOT_DE_PASSE}"
echo "Tunnel SSH   : ssh -L ${PORT}:127.0.0.1:${PORT} <hôte>"
echo "Journal      : ${LOG}"
