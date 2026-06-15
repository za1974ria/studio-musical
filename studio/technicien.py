"""technicien.py — verifie l'etat REEL des dependances du studio.

Aucun statut simule. Si fluidsynth est introuvable, ou si aucune soundfont
n'est disponible, on leve une RuntimeError explicite. Le reste du studio
refuse de demarrer un rendu tant que ce module n'a pas valide la machine.
"""

from __future__ import annotations

import json
import os
import shutil
import subprocess
from pathlib import Path
from typing import Optional

REPO_ROOT = Path(__file__).resolve().parent.parent
CONFIG_PATH = REPO_ROOT / "config.json"

# Soundfonts candidates, par ordre de priorite (FluidR3 d'abord, TimGM6mb en fallback).
SF2_CANDIDATES = (
    "/usr/share/sounds/sf2/FluidR3_GM.sf2",
    "/usr/share/sounds/sf2/TimGM6mb.sf2",
)

# Binaire fluidsynth vendorise localement (extrait par install.sh, non-root).
VENDORED_FLUIDSYNTH = REPO_ROOT / "vendor" / "fluidsynth" / "usr" / "bin" / "fluidsynth"

SAMPLE_RATE = 44100


def load_config() -> dict:
    """Charge config.json s'il existe, sinon dict vide."""
    if CONFIG_PATH.exists():
        try:
            return json.loads(CONFIG_PATH.read_text())
        except (json.JSONDecodeError, OSError):
            return {}
    return {}


def find_fluidsynth() -> Optional[str]:
    """Retourne le chemin d'un binaire fluidsynth fonctionnel, ou None.

    Ordre : config.json -> PATH systeme -> binaire vendorise local.
    """
    cfg = load_config()
    candidates = []
    if cfg.get("fluidsynth_bin"):
        candidates.append(cfg["fluidsynth_bin"])
    syspath = shutil.which("fluidsynth")
    if syspath:
        candidates.append(syspath)
    candidates.append(str(VENDORED_FLUIDSYNTH))

    for cand in candidates:
        if cand and Path(cand).is_file() and os.access(cand, os.X_OK):
            return cand
    return None


def fluidsynth_version(binary: str) -> Optional[str]:
    """Version reelle reportee par le binaire, ou None s'il ne s'execute pas."""
    try:
        out = subprocess.run(
            [binary, "--version"],
            capture_output=True,
            text=True,
            timeout=15,
        )
    except (OSError, subprocess.SubprocessError):
        return None
    blob = (out.stdout + out.stderr)
    for line in blob.splitlines():
        if "version" in line.lower():
            return line.strip()
    return blob.strip().splitlines()[0] if blob.strip() else None


def find_soundfont() -> Optional[str]:
    """Retourne le chemin d'une soundfont GM existante, ou None.

    Priorite : config.json -> FluidR3_GM.sf2 -> TimGM6mb.sf2.
    """
    cfg = load_config()
    candidates = []
    if cfg.get("sf2_path"):
        candidates.append(cfg["sf2_path"])
    candidates.extend(SF2_CANDIDATES)
    for cand in candidates:
        if cand and Path(cand).is_file():
            return cand
    return None


def _python_libs() -> dict:
    """Etat reel des libs Python requises (importe vraiment chaque module)."""
    libs = {}
    for mod in ("music21", "mido", "pretty_midi", "numpy", "soundfile"):
        try:
            imported = __import__(mod)
        except Exception as exc:  # noqa: BLE001 - on rapporte l'echec reel d'import
            libs[mod] = {"present": False, "error": repr(exc)}
            continue
        # L'import a reussi : la presence est acquise. L'extraction de version ne
        # doit jamais invalider cette presence (formats de version heterogenes).
        version = "unknown"
        try:
            raw = getattr(imported, "__version__", None) or getattr(
                imported, "version_info", None
            )
            if raw is not None:
                version = str(raw) if not isinstance(raw, (tuple, list)) else (
                    ".".join(map(str, raw))
                )
        except Exception:  # noqa: BLE001
            version = "unknown"
        libs[mod] = {"present": True, "version": version}
    return libs


def check_dependencies() -> dict:
    """Retourne un dict de l'etat REEL de chaque dependance.

    N'invente jamais "ok". Chaque champ reflete une verification effective.
    """
    fs_bin = find_fluidsynth()
    fs_version = fluidsynth_version(fs_bin) if fs_bin else None
    sf2 = find_soundfont()
    libs = _python_libs()

    report = {
        "fluidsynth": {
            "present": bool(fs_bin and fs_version),
            "path": fs_bin,
            "version": fs_version,
        },
        "soundfont": {
            "present": bool(sf2),
            "path": sf2,
            "candidates_checked": list(SF2_CANDIDATES),
        },
        "python_libs": libs,
        "sample_rate": SAMPLE_RATE,
        "config_path": str(CONFIG_PATH) if CONFIG_PATH.exists() else None,
    }
    report["all_ready"] = (
        report["fluidsynth"]["present"]
        and report["soundfont"]["present"]
        and all(v["present"] for v in libs.values())
    )
    return report


def require_ready() -> dict:
    """Valide la machine ou leve une RuntimeError explicite. Retourne le report."""
    report = check_dependencies()
    if not report["fluidsynth"]["present"]:
        raise RuntimeError(
            "fluidsynth introuvable ou non executable. "
            "Lancer ./install.sh, ou (en root) : "
            "sudo apt-get install -y fluidsynth"
        )
    if not report["soundfont"]["present"]:
        raise RuntimeError(
            "Aucune soundfont GM disponible. Cibles attendues : "
            + " ou ".join(SF2_CANDIDATES)
            + ". En root : sudo apt-get install -y fluid-soundfont-gm timgm6mb-soundfont"
        )
    missing = [m for m, v in report["python_libs"].items() if not v["present"]]
    if missing:
        raise RuntimeError(
            "Librairies Python manquantes : "
            + ", ".join(missing)
            + ". Lancer : ./venv/bin/pip install -r requirements.txt"
        )
    return report


if __name__ == "__main__":
    import pprint

    pprint.pprint(check_dependencies())
