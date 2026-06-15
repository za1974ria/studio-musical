#!/usr/bin/env bash
# install.sh — installation idempotente du STUDIO MUSICAL (utilisateur studio, non-root).
#
# - Cree le venv ./venv et installe requirements.txt.
# - Assure fluidsynth : binaire systeme si present, SINON tentative root
#   (sudo apt-get), SINON vendorisation locale non-root (apt-get download + dpkg -x)
#   en s'appuyant sur libfluidsynth.so deja presente sur la machine.
# - Detecte la soundfont : FluidR3_GM.sf2 prioritaire, sinon TimGM6mb.sf2.
# - Ecrit config.json (chemin sf2 + binaire fluidsynth retenus).
# - Affiche l'etat REEL de chaque dependance — jamais "ok" par defaut.
#
# Ce script ne ment pas : toute dependance reellement manquante est declaree comme
# BLOCAGE avec la commande exacte a lancer en root.

set -u
ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
cd "$ROOT"

VENDOR_FS="$ROOT/vendor/fluidsynth/usr/bin/fluidsynth"
SF2_FLUIDR3="/usr/share/sounds/sf2/FluidR3_GM.sf2"
SF2_TIMGM="/usr/share/sounds/sf2/TimGM6mb.sf2"

BLOCKERS=0
note()  { printf '  [ %-7s ] %s\n' "$1" "$2"; }

echo "============================================================"
echo " STUDIO MUSICAL — install.sh (non-root, utilisateur: $(whoami))"
echo " Racine: $ROOT"
echo "============================================================"

# ----------------------------------------------------------------------------
# 1. venv + dependances Python
# ----------------------------------------------------------------------------
echo
echo "[1/4] Environnement Python"
if [ ! -x "$ROOT/venv/bin/python" ]; then
  python3 -m venv "$ROOT/venv" || { note "BLOCAGE" "python3 -m venv a echoue (paquet python3-venv ?)"; BLOCKERS=$((BLOCKERS+1)); }
fi
if [ -x "$ROOT/venv/bin/python" ]; then
  "$ROOT/venv/bin/python" -m pip install --upgrade pip -q
  if "$ROOT/venv/bin/pip" install -q -r "$ROOT/requirements.txt" && "$ROOT/venv/bin/pip" install -q pytest; then
    PYV="$("$ROOT/venv/bin/python" --version 2>&1)"
    note "OK" "venv pret ($PYV), requirements.txt + pytest installes"
  else
    note "BLOCAGE" "pip install -r requirements.txt a echoue"
    BLOCKERS=$((BLOCKERS+1))
  fi
fi

# Etat reel de chaque lib Python.
if [ -x "$ROOT/venv/bin/python" ]; then
  "$ROOT/venv/bin/python" - <<'PY'
import importlib
for mod in ("music21","mido","pretty_midi","numpy","soundfile","pyloudnorm"):
    try:
        m = importlib.import_module(mod)
        v = getattr(m,'__version__',None) or getattr(m,'version_info','?')
        print(f"  [ OK      ] python:{mod} {v}")
    except Exception as e:
        print(f"  [ MANQUE  ] python:{mod} -> {e!r}")
PY
fi

# ----------------------------------------------------------------------------
# 2. fluidsynth
# ----------------------------------------------------------------------------
echo
echo "[2/4] fluidsynth (rendu offline)"
FS_BIN=""
if command -v fluidsynth >/dev/null 2>&1; then
  FS_BIN="$(command -v fluidsynth)"
  note "OK" "fluidsynth systeme: $FS_BIN ($("$FS_BIN" --version 2>&1 | head -1))"
elif [ -x "$VENDOR_FS" ]; then
  FS_BIN="$VENDOR_FS"
  note "OK" "fluidsynth vendorise: $FS_BIN ($("$FS_BIN" --version 2>&1 | head -1))"
else
  # Tentative 1 : installation systeme si root/sudo disponible.
  if sudo -n true >/dev/null 2>&1; then
    echo "  ... sudo disponible : sudo apt-get install -y fluidsynth"
    sudo apt-get install -y fluidsynth >/dev/null 2>&1 || true
    command -v fluidsynth >/dev/null 2>&1 && FS_BIN="$(command -v fluidsynth)"
  fi
  # Tentative 2 : vendorisation locale non-root (le binaire CLI seul ; la lib
  # libfluidsynth.so est deja presente sur la machine).
  if [ -z "$FS_BIN" ]; then
    echo "  ... sudo indisponible : vendorisation locale (apt-get download + dpkg -x)"
    if ldconfig -p 2>/dev/null | grep -q libfluidsynth; then
      DL="$ROOT/vendor/dl"
      mkdir -p "$DL" "$ROOT/vendor/fluidsynth"
      ( cd "$DL" && apt-get download fluidsynth >/dev/null 2>&1 )
      DEB="$(ls -1 "$DL"/fluidsynth_*.deb 2>/dev/null | head -1)"
      if [ -n "$DEB" ]; then
        dpkg -x "$DEB" "$ROOT/vendor/fluidsynth" >/dev/null 2>&1
        rm -rf "$DL"
      fi
      if [ -x "$VENDOR_FS" ] && "$VENDOR_FS" --version >/dev/null 2>&1; then
        FS_BIN="$VENDOR_FS"
        note "OK" "fluidsynth vendorise: $FS_BIN ($("$FS_BIN" --version 2>&1 | head -1))"
      fi
    else
      note "INFO" "libfluidsynth.so absente du systeme — vendorisation du CLI seul impossible"
    fi
  fi
  if [ -z "$FS_BIN" ]; then
    note "BLOCAGE" "fluidsynth indisponible. Lancer EN ROOT: sudo apt-get install -y fluidsynth"
    BLOCKERS=$((BLOCKERS+1))
  fi
fi

# ----------------------------------------------------------------------------
# 3. soundfont GM
# ----------------------------------------------------------------------------
echo
echo "[3/4] soundfont General MIDI"
SF2=""
if [ -f "$SF2_FLUIDR3" ]; then
  SF2="$SF2_FLUIDR3"
  note "OK" "FluidR3_GM (prioritaire): $SF2"
elif [ -f "$SF2_TIMGM" ]; then
  SF2="$SF2_TIMGM"
  note "OK" "TimGM6mb (fallback): $SF2"
else
  # Tentative d'installation si root.
  if sudo -n true >/dev/null 2>&1; then
    sudo apt-get install -y fluid-soundfont-gm >/dev/null 2>&1 || true
    [ -f "$SF2_FLUIDR3" ] && SF2="$SF2_FLUIDR3"
  fi
  if [ -z "$SF2" ]; then
    note "BLOCAGE" "Aucune soundfont. Lancer EN ROOT: sudo apt-get install -y fluid-soundfont-gm timgm6mb-soundfont"
    BLOCKERS=$((BLOCKERS+1))
  fi
fi

# ----------------------------------------------------------------------------
# 4. config.json
# ----------------------------------------------------------------------------
echo
echo "[4/4] config.json"
cat > "$ROOT/config.json" <<JSON
{
  "sf2_path": "${SF2}",
  "fluidsynth_bin": "${FS_BIN}",
  "sample_rate": 44100,
  "label": "RENDU MECANIQUE — FIDELITE NOTATIONNELLE — TIMBRE SOUNDFONT GM — NON HUMANISE — INSTRUMENTAL"
}
JSON
note "OK" "config.json ecrit -> sf2='${SF2}' fluidsynth='${FS_BIN}'"

# ----------------------------------------------------------------------------
# Bilan
# ----------------------------------------------------------------------------
echo
echo "============================================================"
if [ "$BLOCKERS" -eq 0 ]; then
  echo " ETAT: PRET — 0 blocage. Lancer:  ./venv/bin/pytest -q"
  echo "============================================================"
  exit 0
else
  echo " ETAT: $BLOCKERS BLOCAGE(S) reel(s) declare(s) ci-dessus."
  echo " Resoudre les lignes [ BLOCAGE ] puis relancer ./install.sh"
  echo "============================================================"
  exit 1
fi
