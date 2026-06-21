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

# Dossier des soundfonts custom versionnees dans le repo. On y DEPOSE des .sf2
# (ex. timbres maghrebins) ; le nom de fichier (sans extension) devient le nom de
# la soundfont dans le registre. FluidR3 (GM systeme) n'y est JAMAIS copie : il
# reste a son emplacement systeme, reference par chemin (cf. find_soundfont).
SOUNDFONTS_DIR = REPO_ROOT / "soundfonts"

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

    Priorite : MuseScore_General.sf3 (soundfonts/) -> config.json -> FluidR3_GM.sf2 -> TimGM6mb.sf2.
    """
    cfg = load_config()
    candidates = []
    # Bascule GM par defaut vers MuseScore_General.sf3 si reellement present
    # sur disque (teste EN PREMIER). Sinon fallback strictement inchange.
    _musescore = SOUNDFONTS_DIR / "MuseScore_General.sf3"
    if _musescore.is_file():
        candidates.append(str(_musescore))
    if cfg.get("sf2_path"):
        candidates.append(cfg["sf2_path"])
    candidates.extend(SF2_CANDIDATES)
    for cand in candidates:
        if cand and Path(cand).is_file():
            return cand
    return None


def registre_soundfonts() -> dict:
    """Construit le registre NOMME des soundfonts REELLEMENT presentes sur disque.

    - Entree "gm" : presente uniquement si find_soundfont() retourne un chemin
      existant (le GM systeme/config, reference par chemin, jamais copie).
    - Une entree par fichier *.sf2 reellement present dans SOUNDFONTS_DIR ; le nom
      de fichier sans extension devient le nom de la soundfont.
    - Aucune entree fantome : `present` est teste par Path(...).is_file(), jamais
      suppose. Dossier soundfonts/ absent ou vide => le registre ne contient QUE "gm".

    Retourne {nom: {"nom", "chemin", "present", "origine"}}.
    """
    registre: dict = {}

    # 1) GM par defaut (source unique : find_soundfont, INCHANGEE).
    gm = find_soundfont()
    if gm and Path(gm).is_file():
        registre["gm"] = {
            "nom": "gm",
            "chemin": gm,
            "present": True,
            "origine": "systeme/config",
        }

    # 2) Soundfonts custom reellement deposees dans soundfonts/ (nom = stem du .sf2).
    if SOUNDFONTS_DIR.is_dir():
        for sf2 in sorted(list(SOUNDFONTS_DIR.glob("*.sf2")) + list(SOUNDFONTS_DIR.glob("*.sf3"))):
            if not sf2.is_file():
                continue
            nom = sf2.stem
            # Le nom reserve "gm" reste celui du GM systeme : on ne l'ecrase pas avec
            # un fichier local homonyme (le GM par defaut reste autoritaire et honnete).
            if nom == "gm" and "gm" in registre:
                continue
            registre[nom] = {
                "nom": nom,
                "chemin": str(sf2),
                "present": True,
                "origine": "dossier soundfonts",
            }
    return registre


def resoudre_soundfont(nom: Optional[str] = None) -> Optional[str]:
    """Resout un nom de soundfont vers un chemin SF2 reel (ou None si aucun GM).

    - nom None / "gm" / inconnu  -> find_soundfont() (GM par defaut, fallback honnete).
    - nom present dans le registre -> son chemin reel teste sur disque.

    Ne leve JAMAIS sur un nom inconnu : repli silencieux sur le GM par defaut, pas de
    crash, jamais de chemin fabrique.
    """
    if nom is None or nom == "gm":
        return find_soundfont()
    entree = registre_soundfonts().get(nom)
    if entree and entree.get("present"):
        return entree["chemin"]
    # Nom inconnu / absent : fallback GM honnete.
    return find_soundfont()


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
