#!/usr/bin/env python
"""web/app.py — INTERFACE WEB du studio (« Atelier Nocturne »), 100 % honnête.

Sert sur 127.0.0.1:8200 une interface premium qui montre le catalogue réel et
pilote la chaîne complète (intention -> composer -> écouter + partition). Le
back-end ne fabrique RIEN : il reflète des faits vérifiés sur les fichiers du
disque et délègue toute la logique musicale à `tools/maestro.executer(...)`.

PRINCIPE (identique au reste du studio) :
  - zéro fabrication, aucun faux statut ;
  - /api/pieces lit le disque (output/*_master.wav) — jamais une liste inventée ;
  - /api/composer exécute la VRAIE chaîne et renvoie le rapport réel ;
  - une étape qui échoue est DÉCLARÉE (HTTP 4xx/5xx + message réel) ;
  - sécurité chemins : noms validés par regex, pas de « .. », pas de « / ».

ISOLATION : écoute UNIQUEMENT 127.0.0.1:8200. Aucun rapport avec la prod
AutoScan (root) ; ce serveur tourne sous l'utilisateur `studio`, sans privilège.
"""

from __future__ import annotations

import json
import logging
import os
import re
import secrets
import sys
import tempfile
from pathlib import Path
from typing import Any, Dict, List, Optional

logger = logging.getLogger("studio.web")

# ── Le studio est importable depuis la racine du dépôt ────────────────────────
REPO_ROOT = Path(__file__).resolve().parent.parent
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))
# tools/ contient maestro.py (orchestrateur de la chaîne complète).
if str(REPO_ROOT / "tools") not in sys.path:
    sys.path.insert(0, str(REPO_ROOT / "tools"))

import maestro  # noqa: E402  (chaîne complète : intention -> pièce jouée)

from studio import technicien  # noqa: E402  (résout la soundfont RÉELLE active)
from studio.skills import bibliothecaire  # noqa: E402  (catalogue + recherche)
from studio.skills import importateur  # noqa: E402  (import partition + pont MuseScore)
# L'éditeur clavier construit un MIDI monophonique puis le rend par la MÊME chaîne
# que l'import (jouer + correcteur + chef) — on ne duplique aucune logique métier.

from fastapi import Depends, FastAPI, File, Form, HTTPException, UploadFile, status  # noqa: E402
from fastapi.responses import FileResponse, HTMLResponse  # noqa: E402
from fastapi.security import HTTPBasic, HTTPBasicCredentials  # noqa: E402
from fastapi.staticfiles import StaticFiles  # noqa: E402
from fastapi.templating import Jinja2Templates  # noqa: E402
from fastapi import Request  # noqa: E402
from pydantic import BaseModel  # noqa: E402
import soundfile as sf  # noqa: E402

# ── Constantes de chemins ─────────────────────────────────────────────────────
WEB_DIR = Path(__file__).resolve().parent
OUTPUT = REPO_ROOT / "output"
INPUT = REPO_ROOT / "input"
AUTH_FILE = WEB_DIR / ".studio_auth"

# Import de partition : extensions autorisées + taille max (anti-abus). Toute
# autre extension ou un fichier plus gros est REFUSÉ NET (jamais traité).
EXTENSIONS_IMPORT = {".mxl", ".musicxml", ".mid", ".midi"}
TAILLE_MAX_IMPORT = 5 * 1024 * 1024  # 5 Mo
# Registre HONNÊTE des intentions réellement saisies (master_nom -> intention).
# On n'invente JAMAIS une intention : seules celles tapées ici y figurent.
INTENTIONS_FILE = OUTPUT / "_intentions.json"

# Nom de base autorisé : alphanumérique, tiret, underscore. Interdit « .. », « / »,
# « . », espaces — donc aucune traversée de répertoire possible.
NOM_VALIDE = re.compile(r"^[A-Za-z0-9_-]+$")

# Éditeur clavier : note scientifique stricte — lettre A–G, dièse « # » ou bémol
# « b » optionnel, octave 2–6. Toute note hors de ce motif est REFUSÉE (jamais
# corrigée en douce). Exemples valides : C4, F#3, Bb5. Invalides : H9, C, c4, A7.
NOTE_VALIDE = re.compile(r"^[A-G](#|b)?[2-6]$")
# Tempo par défaut de l'éditeur (noires). Brique 1 : une seule voix, durée fixe.
EDITEUR_TEMPO = 100

# Brique 2 — vocabulaire FERMÉ des durées (nom -> quarterLength music21). Le
# « . » suffixe une note pointée (durée × 1.5). Toute durée hors de ce dict est
# REFUSÉE (jamais devinée). « double » = double croche (1/4 de noire).
DUREES = {
    "ronde": 4.0,
    "blanche": 2.0,
    "blanche.": 3.0,
    "noire": 1.0,
    "noire.": 1.5,
    "croche": 0.5,
    "croche.": 0.75,
    "double": 0.25,
}

USERNAME = "studio"

# ── Brique 4 — INSTRUMENTS (timbres GM) ───────────────────────────────────────
# Catalogue CURÉ d'instruments mélodiques (banque GM 0). Chaque clé -> programme
# GM 0-127 + nom français + famille. La disponibilité N'EST PAS supposée : elle
# est calculée à l'exécution d'après les presets RÉELLEMENT présents dans la
# soundfont active (cf. _programmes_soundfont). Aucun instrument n'est proposé
# « disponible » si la soundfont ne le rend pas. Canal 10 / batterie = Brique 5
# (non inclus ici). Le timbre est appliqué PAR VOIX via music21 Instrument.midiProgram,
# que la chaîne existante (regisseur->dispatcher->pupitre->fluidsynth) propage déjà.
INSTRUMENTS = {
    "piano":           {"gm_program": 0,  "nom_fr": "Piano à queue",       "famille": "claviers"},
    "piano_elec":      {"gm_program": 4,  "nom_fr": "Piano électrique",    "famille": "claviers"},
    "clavecin":        {"gm_program": 6,  "nom_fr": "Clavecin",            "famille": "claviers"},
    "vibraphone":      {"gm_program": 11, "nom_fr": "Vibraphone",          "famille": "claviers"},
    "marimba":         {"gm_program": 12, "nom_fr": "Marimba",             "famille": "claviers"},
    "orgue":           {"gm_program": 16, "nom_fr": "Orgue Hammond",       "famille": "orgues"},
    "orgue_eglise":    {"gm_program": 19, "nom_fr": "Orgue d'église",      "famille": "orgues"},
    "accordeon":       {"gm_program": 21, "nom_fr": "Accordéon",           "famille": "orgues"},
    "harmonica":       {"gm_program": 22, "nom_fr": "Harmonica",           "famille": "orgues"},
    "guitare_nylon":   {"gm_program": 24, "nom_fr": "Guitare nylon",       "famille": "guitares"},
    "guitare_acier":   {"gm_program": 25, "nom_fr": "Guitare acier",       "famille": "guitares"},
    "guitare_jazz":    {"gm_program": 26, "nom_fr": "Guitare jazz",        "famille": "guitares"},
    "basse_acoustique":{"gm_program": 32, "nom_fr": "Contrebasse (basse)", "famille": "basses"},
    "violon":          {"gm_program": 40, "nom_fr": "Violon",              "famille": "cordes"},
    "alto":            {"gm_program": 41, "nom_fr": "Alto",                "famille": "cordes"},
    "violoncelle":     {"gm_program": 42, "nom_fr": "Violoncelle",         "famille": "cordes"},
    "contrebasse":     {"gm_program": 43, "nom_fr": "Contrebasse",         "famille": "cordes"},
    "harpe":           {"gm_program": 46, "nom_fr": "Harpe",               "famille": "cordes"},
    "cordes":          {"gm_program": 48, "nom_fr": "Ensemble à cordes",   "famille": "cordes"},
    "trompette":       {"gm_program": 56, "nom_fr": "Trompette",           "famille": "cuivres"},
    "trombone":        {"gm_program": 57, "nom_fr": "Trombone",            "famille": "cuivres"},
    "cor":             {"gm_program": 60, "nom_fr": "Cor d'harmonie",      "famille": "cuivres"},
    "saxo_soprano":    {"gm_program": 64, "nom_fr": "Saxophone soprano",   "famille": "anches"},
    "saxo_alto":       {"gm_program": 65, "nom_fr": "Saxophone alto",      "famille": "anches"},
    "saxo_tenor":      {"gm_program": 66, "nom_fr": "Saxophone ténor",     "famille": "anches"},
    "hautbois":        {"gm_program": 68, "nom_fr": "Hautbois",            "famille": "anches"},
    "basson":          {"gm_program": 70, "nom_fr": "Basson",              "famille": "anches"},
    "clarinette":      {"gm_program": 71, "nom_fr": "Clarinette",          "famille": "anches"},
    "flute":           {"gm_program": 73, "nom_fr": "Flûte",               "famille": "vents"},
    "flute_de_pan":    {"gm_program": 75, "nom_fr": "Flûte de Pan",        "famille": "vents"},
}
# Voix sans instrument -> piano (programme 0) : rétrocompat exacte Brique 1/2/3.
INSTRUMENT_DEFAUT = "piano"

# Cache des programmes (banque 0) RÉELLEMENT présents par fichier soundfont.
_programmes_sf_cache: Dict[str, set] = {}


def _programmes_soundfont(sf2_path: Optional[str]) -> set:
    """Ensemble des programmes (banque GM 0) RÉELLEMENT présents dans la soundfont.

    Parse le sous-chunk `phdr` (preset headers) du RIFF SF2 en ne lisant QUE le
    LIST `pdta` (jamais les ~148 Mo d'échantillons `sdta`). C'est la SEULE source
    de vérité pour la disponibilité d'un instrument. Soundfont absente/illisible
    -> set vide (tous indisponibles, jamais fabriqué). Résultat mis en cache.
    """
    if not sf2_path:
        return set()
    cle = str(sf2_path)
    if cle in _programmes_sf_cache:
        return _programmes_sf_cache[cle]
    import struct
    programmes: set = set()
    try:
        with open(sf2_path, "rb") as fh:
            entete = fh.read(12)  # 'RIFF' <size> 'sfbk'
            if entete[:4] != b"RIFF" or entete[8:12] != b"sfbk":
                raise ValueError("entête RIFF/sfbk inattendue")
            while True:
                hdr = fh.read(8)
                if len(hdr) < 8:
                    break
                cid, taille = struct.unpack("<4sI", hdr)
                if cid == b"LIST":
                    ltype = fh.read(4)
                    corps = fh.read(taille - 4)
                    if ltype == b"pdta":
                        j = corps.find(b"phdr")
                        if j >= 0:
                            psize = struct.unpack_from("<I", corps, j + 4)[0]
                            phdr = corps[j + 8: j + 8 + psize]
                            # Chaque enregistrement phdr = 38 octets ; nom(20) puis
                            # preset(uint16) + bank(uint16). On retient la banque 0.
                            for off in range(0, len(phdr) - 38 + 1, 38):
                                preset, bank = struct.unpack_from("<HH", phdr, off + 20)
                                if bank == 0:
                                    programmes.add(int(preset))
                        break  # pdta trouvé : inutile de continuer
                else:
                    fh.seek(taille, 1)  # saute le chunk (notamment sdta = échantillons)
    except Exception:  # noqa: BLE001 — soundfont illisible : aucun preset garanti
        return set()
    _programmes_sf_cache[cle] = programmes
    return programmes


# Cache des presets TOUTES BANQUES (inspection complète) par fichier soundfont.
_presets_sf_cache: Dict[str, list] = {}


def _presets_soundfont(sf2_path: Optional[str]) -> list:
    """Liste TOUS les presets RÉELS d'une soundfont, TOUTES BANQUES confondues.

    Même technique que `_programmes_soundfont` (LIST `pdta` -> `phdr`, 38 octets par
    enregistrement, jamais le `sdta` des échantillons), mais SANS filtrer la banque :
    chaque enregistrement non terminal (≠ « EOP ») donne {nom, banque, preset}. Sert
    à l'INSPECTION (API lecture seule) — n'affecte ni le rendu, ni la vérité GM
    (banque 0) de `_programmes_soundfont`, qui reste intacte. Soundfont absente /
    illisible / phdr non parsable -> liste vide (jamais fabriqué, jamais de crash).
    Résultat trié par (banque, preset) et mis en cache.
    """
    if not sf2_path:
        return []
    cle = str(sf2_path)
    if cle in _presets_sf_cache:
        return _presets_sf_cache[cle]
    import struct
    presets: list = []
    try:
        with open(sf2_path, "rb") as fh:
            entete = fh.read(12)  # 'RIFF' <size> 'sfbk'
            if entete[:4] != b"RIFF" or entete[8:12] != b"sfbk":
                raise ValueError("entête RIFF/sfbk inattendue")
            while True:
                hdr = fh.read(8)
                if len(hdr) < 8:
                    break
                cid, taille = struct.unpack("<4sI", hdr)
                if cid == b"LIST":
                    ltype = fh.read(4)
                    corps = fh.read(taille - 4)
                    if ltype == b"pdta":
                        j = corps.find(b"phdr")
                        if j >= 0:
                            psize = struct.unpack_from("<I", corps, j + 4)[0]
                            phdr = corps[j + 8: j + 8 + psize]
                            # Chaque enregistrement phdr = 38 octets ; nom(20) puis
                            # preset(uint16) + bank(uint16). On lit TOUTES les banques ;
                            # le dernier enregistrement sentinelle « EOP » est ignoré.
                            for off in range(0, len(phdr) - 38 + 1, 38):
                                nom = (phdr[off: off + 20]
                                       .split(b"\x00", 1)[0]
                                       .decode("latin-1", "replace").strip())
                                preset, bank = struct.unpack_from("<HH", phdr, off + 20)
                                if nom == "EOP":
                                    continue
                                presets.append({"nom": nom, "banque": int(bank),
                                                "preset": int(preset)})
                        break  # pdta trouvé : inutile de continuer
                else:
                    fh.seek(taille, 1)  # saute le chunk (notamment sdta = échantillons)
    except Exception:  # noqa: BLE001 — soundfont illisible : aucun preset garanti
        return []
    presets.sort(key=lambda p: (p["banque"], p["preset"]))
    _presets_sf_cache[cle] = presets
    return presets


def _catalogue_instruments() -> Dict:
    """Catalogue RÉEL : chaque instrument marqué `disponible` selon les presets
    effectivement présents dans la soundfont active. On n'efface jamais une entrée
    indisponible — on la déclare (honnêteté), avec la raison."""
    sf2 = technicien.find_soundfont()
    progs = _programmes_soundfont(sf2)
    entrees = []
    for cle, meta in INSTRUMENTS.items():
        dispo = meta["gm_program"] in progs
        entree = {
            "cle": cle,
            "nom_fr": meta["nom_fr"],
            "famille": meta["famille"],
            "gm_program": meta["gm_program"],
            "disponible": dispo,
        }
        if not dispo:
            entree["raison"] = ("preset absent de la soundfont active"
                                if sf2 else "aucune soundfont détectée")
        entrees.append(entree)
    return {"soundfont": sf2, "n": len(entrees), "instruments": entrees}


# ══════════════════════════════════════════════════════════════════════════════
#  Brique 5 — BATTERIE (canal 10 GM / index 9 0-based)
# ══════════════════════════════════════════════════════════════════════════════
# En General MIDI, le canal 10 est réservé à la percussion : le « program » n'a pas
# de sens, c'est la HAUTEUR de chaque note (35–81) qui choisit la pièce de kit. La
# table ci-dessous est la cartographie GM Percussion STANDARD (pitch -> nom français).
#
# HONNÊTETÉ — source de la disponibilité : le kit batterie de FluidR3 vit en BANQUE
# 128 (pas la banque 0 des instruments mélodiques). Le sous-chunk `phdr` du SF2 ne
# liste que des PRESETS de banque, JAMAIS les key-ranges des échantillons : on ne
# peut donc PAS prouver la présence pièce-par-pièce (pitch 35–81) depuis le phdr.
# On lit RÉELLEMENT du SF2 la seule chose prouvable — la présence d'une banque de
# percussion (128) — et on la DÉCLARE ; la disponibilité pièce-par-pièce s'appuie
# alors sur cette table GM standard, jamais présentée comme « lue du SF2 ».
PERCUSSIONS_GM = {
    35: "Grosse caisse (acoustique)",
    36: "Grosse caisse 1",
    37: "Rim shot (baguette sur cercle)",
    38: "Caisse claire (acoustique)",
    39: "Claquement de mains",
    40: "Caisse claire (électrique)",
    41: "Tom basse grave",
    42: "Charleston fermée",
    43: "Tom basse aigu",
    44: "Charleston au pied",
    45: "Tom grave",
    46: "Charleston ouverte",
    47: "Tom médium grave",
    48: "Tom médium aigu",
    49: "Cymbale crash 1",
    50: "Tom aigu",
    51: "Cymbale ride 1",
    52: "Cymbale chinoise",
    53: "Cloche de ride",
    54: "Tambourin",
    55: "Cymbale splash",
    56: "Cloche à vache (cowbell)",
    57: "Cymbale crash 2",
    58: "Vibraslap",
    59: "Cymbale ride 2",
    60: "Bongo aigu",
    61: "Bongo grave",
    62: "Conga aiguë étouffée",
    63: "Conga aiguë ouverte",
    64: "Conga grave",
    65: "Timbale aiguë",
    66: "Timbale grave",
    67: "Agogo aigu",
    68: "Agogo grave",
    69: "Cabasa",
    70: "Maracas",
    71: "Sifflet court",
    72: "Sifflet long",
    73: "Guiro court",
    74: "Guiro long",
    75: "Claves",
    76: "Bloc de bois aigu",
    77: "Bloc de bois grave",
    78: "Cuica étouffée",
    79: "Cuica ouverte",
    80: "Triangle étouffé",
    81: "Triangle ouvert",
}
PERCU_PITCH_MIN = 35
PERCU_PITCH_MAX = 81
PERCU_CANAL_GM = 10   # 1-based (canal 10) ; index 9 (0-based) côté music21/pretty_midi
PERCU_BANQUE_GM = 128  # banque GM des kits de percussion (FluidR3 : 31 kits)

# Cache (présence d'une banque de percussion) par fichier soundfont.
_percussion_sf_cache: Dict[str, tuple] = {}


def _kit_batterie_soundfont(sf2_path: Optional[str]) -> tuple:
    """Lit RÉELLEMENT le phdr du SF2 et renvoie (kit_present, n_kits) pour la banque
    de percussion GM (128).

    C'est le SEUL fait prouvable depuis le phdr : la PRÉSENCE d'au moins un preset en
    banque 128. La disponibilité pitch-par-pitch (quelle pièce de kit sonne) n'y est
    PAS lisible — elle dépend des key-ranges des échantillons, hors phdr. Soundfont
    absente/illisible -> (False, 0) (jamais fabriqué). Résultat mis en cache.
    """
    if not sf2_path:
        return (False, 0)
    cle = str(sf2_path)
    if cle in _percussion_sf_cache:
        return _percussion_sf_cache[cle]
    import struct
    presets_128: set = set()
    try:
        with open(sf2_path, "rb") as fh:
            entete = fh.read(12)  # 'RIFF' <size> 'sfbk'
            if entete[:4] != b"RIFF" or entete[8:12] != b"sfbk":
                raise ValueError("entête RIFF/sfbk inattendue")
            while True:
                hdr = fh.read(8)
                if len(hdr) < 8:
                    break
                cid, taille = struct.unpack("<4sI", hdr)
                if cid == b"LIST":
                    ltype = fh.read(4)
                    corps = fh.read(taille - 4)
                    if ltype == b"pdta":
                        j = corps.find(b"phdr")
                        if j >= 0:
                            psize = struct.unpack_from("<I", corps, j + 4)[0]
                            phdr = corps[j + 8: j + 8 + psize]
                            for off in range(0, len(phdr) - 38 + 1, 38):
                                preset, bank = struct.unpack_from("<HH", phdr, off + 20)
                                if bank == PERCU_BANQUE_GM:
                                    presets_128.add(int(preset))
                        break
                else:
                    fh.seek(taille, 1)
    except Exception:  # noqa: BLE001 — soundfont illisible : aucun kit garanti
        return (False, 0)
    res = (len(presets_128) > 0, len(presets_128))
    _percussion_sf_cache[cle] = res
    return res


def _catalogue_percussions() -> Dict:
    """Catalogue RÉEL des pièces de batterie proposables (Brique 5).

    `source` DÉCLARE honnêtement d'où vient la disponibilité : on lit du SF2 la
    présence d'une banque de percussion (128) — `kit_sf2_detecte` — mais la liste
    pièce-par-pièce reste la table GM standard (non lisible depuis le phdr). Chaque
    pièce est `disponible` SSI un kit est réellement présent dans la soundfont active.
    """
    sf2 = technicien.find_soundfont()
    kit_present, n_kits = _kit_batterie_soundfont(sf2)
    if sf2 and kit_present:
        source = ("table GM standard (kit batterie banque 128 détecté dans le SF2 ; "
                  "disponibilité pièce-par-pièce non lisible depuis le phdr)")
    elif sf2:
        source = "table GM standard (aucune banque de percussion 128 dans la soundfont active)"
    else:
        source = "table GM standard (aucune soundfont détectée)"
    pieces = [
        {"nom": nom, "pitch": pitch, "disponible": bool(sf2 and kit_present)}
        for pitch, nom in sorted(PERCUSSIONS_GM.items())
    ]
    return {
        "soundfont": sf2,
        "source": source,
        "canal_gm": PERCU_CANAL_GM,
        "kit_sf2_detecte": bool(kit_present),
        "n_kits_sf2": n_kits,
        "n": len(pieces),
        "pieces": pieces,
    }


templates = Jinja2Templates(directory=str(WEB_DIR / "templates"))
app = FastAPI(title="Studio — Atelier Nocturne", docs_url=None, redoc_url=None)
app.mount("/static", StaticFiles(directory=str(WEB_DIR / "static")), name="static")

security = HTTPBasic()


# ══════════════════════════════════════════════════════════════════════════════
#  AUTHENTIFICATION — HTTP Basic, mot de passe sur disque (généré si absent)
# ══════════════════════════════════════════════════════════════════════════════
def charger_ou_generer_mot_de_passe() -> str:
    """Lit web/.studio_auth ; le crée avec un secret aléatoire s'il est absent.

    Le fichier contient UNIQUEMENT le mot de passe (une ligne). Permissions 600.
    """
    if AUTH_FILE.exists():
        mdp = AUTH_FILE.read_text(encoding="utf-8").strip()
        if mdp:
            return mdp
    mdp = secrets.token_urlsafe(12)
    AUTH_FILE.write_text(mdp + "\n", encoding="utf-8")
    try:
        AUTH_FILE.chmod(0o600)
    except OSError:
        pass
    return mdp


MOT_DE_PASSE = charger_ou_generer_mot_de_passe()

# Au démarrage : indexe une fois les pièces DÉJÀ présentes (melancolie, ode,
# demo_*). Les intentions inconnues restent null (jamais inventées). Best-effort :
# une erreur d'indexation ne doit pas empêcher le serveur de démarrer.
try:
    bibliothecaire.indexer()
except Exception:  # noqa: BLE001
    pass


def exiger_auth(credentials: HTTPBasicCredentials = Depends(security)) -> str:
    """Vérifie l'identifiant + mot de passe en temps constant. 401 sinon."""
    ok_user = secrets.compare_digest(credentials.username, USERNAME)
    ok_pass = secrets.compare_digest(credentials.password, MOT_DE_PASSE)
    if not (ok_user and ok_pass):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Identifiants invalides.",
            headers={"WWW-Authenticate": "Basic"},
        )
    return credentials.username


# ══════════════════════════════════════════════════════════════════════════════
#  OUTILS — lecture HONNÊTE du disque, validation des noms
# ══════════════════════════════════════════════════════════════════════════════
def _valider_nom(nom: str) -> str:
    """Refuse tout nom contenant « .. », « / » ou des caractères hors [A-Za-z0-9_-]."""
    if not nom or not NOM_VALIDE.match(nom):
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"Nom invalide « {nom} » — autorisé : lettres, chiffres, - et _ uniquement.",
        )
    return nom


def _charger_intentions() -> Dict[str, str]:
    if INTENTIONS_FILE.exists():
        try:
            return json.loads(INTENTIONS_FILE.read_text(encoding="utf-8"))
        except (ValueError, OSError):
            return {}
    return {}


def _enregistrer_intention(master_nom: str, intention: str) -> None:
    """Mémorise l'intention RÉELLE associée à une pièce (jamais devinée)."""
    reg = _charger_intentions()
    reg[master_nom] = intention
    OUTPUT.mkdir(parents=True, exist_ok=True)
    INTENTIONS_FILE.write_text(json.dumps(reg, ensure_ascii=False, indent=2), encoding="utf-8")


def _lister_pieces() -> List[Dict]:
    """Énumère output/*_master.wav. Chaque entrée = faits vérifiés sur le fichier.

    `nom` = base du master (sans « _master.wav ») ; sert de clé pour /api/audio
    et /api/pdf. `intention` vient du registre réel, sinon None (jamais inventée).
    """
    intentions = _charger_intentions()
    pieces: List[Dict] = []
    if not OUTPUT.exists():
        return pieces
    for wav in sorted(OUTPUT.glob("*_master.wav")):
        nom = wav.name[: -len("_master.wav")]
        try:
            info = sf.info(str(wav))
            duree = round(info.frames / info.samplerate, 2)
        except Exception:  # fichier illisible : on le déclare tel quel
            duree = None
        pdf = OUTPUT / f"{nom}_partition.pdf"
        pieces.append({
            "nom": nom,
            "duree_s": duree,
            "taille": wav.stat().st_size,
            "a_pdf": pdf.exists(),
            "intention": intentions.get(nom),
        })
    return pieces


def _rapport_json(res: Dict) -> Dict:
    """Convertit le dict de `maestro.executer` en JSON sérialisable et honnête.

    On ne garde que des FAITS vérifiés ; on calcule le sommet de tension à partir
    du plan de nuances réel renvoyé par le chef.
    """
    tc = res["traduction"]
    comp = tc["composition"]
    corr = res["correction"]
    itp = res["interpretation"]

    plan = itp["plan_nuances"]
    sommet = max(plan, key=lambda p: (p["tension"], -p["mesure"])) if plan else None

    master_path = res.get("master_path")
    master_nom = None
    duree_s = None
    if master_path:
        mp = Path(master_path)
        master_nom = mp.name[: -len("_master.wav")] if mp.name.endswith("_master.wav") else mp.stem
        try:
            info = sf.info(str(mp))
            duree_s = round(info.frames / info.samplerate, 2)
        except Exception:
            duree_s = None

    return {
        "nom": res["nom"],
        "master_nom": master_nom,          # clé pour /api/audio et /api/pdf
        "intention": res["intention"],
        "duree_s": duree_s,
        # ── Ensemble instrumental réellement composé ──
        "ensemble": {
            "nom": res["ensemble_nom"],
            "instruments": res["ensemble_instruments"],
            "pupitres": res["ensemble_pupitres"],
        },
        # ── [1/4] Traduction — mots -> paramètres ──
        "traduction": {
            "mode": tc["mode"],
            "mode_couleur": tc["mode_couleur"],
            "tonalite": tc["tonalite"],
            "signature": tc["signature_str"],
            "signature_caractere": tc["signature_caractere"],
            "rythme": tc["rythme"],
            "rythme_caractere": tc["rythme_caractere"],
            "tempo": tc["tempo"],
            "nb_mesures": tc["nb_mesures"],
            "gamme_noms": tc["gamme_noms"],
            "grille_noms": tc["grille_noms"],
            "tension_monte": tc["tension_monte"],
            "tension_resout": tc["tension_resout"],
            "instable": tc["instable"],
            "formes": tc["formes"],
            "justifications": [[m, c] for m, c in tc["justifications"]],
            "mots_ignores": tc["mots_ignores"],
        },
        # ── [2/4] Composition — partition juste (faits sur le MIDI réel) ──
        "composition": {
            "voix": comp.voix,
            "notes": comp.notes,
            "mesures": comp.mesures,
            "fautes_harmoniques": comp.fautes_harmoniques,
            "sha256": comp.sha256,
        },
        # ── [3/4] Correction — filet de sécurité ──
        "correction": {
            "deja_juste": corr["deja_juste"],
            "n_corrigees": corr["n_corrigees"],
            "n_notes": corr["n_notes"],
            "fautes_apres": corr["fautes_apres"],
        },
        # ── [4/4] Interprétation — exécution vivante (0 hauteur changée) ──
        "interpretation": {
            "sommet": sommet,
            "articulations": itp["articulations"],
            "n_respirations": len(itp["respirations"]),
            "n_pitch_changes": res["n_pitch_changes"],
            "velocites_interprete": itp["velocites_interprete"],
            "plan_nuances": plan,
        },
        "a_pdf": bool(res.get("pdf_path") and Path(res["pdf_path"]).exists()),
    }


# ══════════════════════════════════════════════════════════════════════════════
#  MODÈLES
# ══════════════════════════════════════════════════════════════════════════════
class DemandeComposition(BaseModel):
    intention: str
    nom: str


class DemandeEditeur(BaseModel):
    """Demande de l'éditeur. TROIS formats acceptés (rétrocompat totale) :

      - Brique 1 : `notes` = liste de chaînes scientifiques (ex. ["C4", "E4"]) —
        interprétées comme des NOIRES.
      - Brique 2 : `notes` = liste d'objets {note, duree}, où `note` est une note
        scientifique ou "rest" (silence), et `duree` ∈ DUREES
        (ex. [{"note": "C4", "duree": "blanche"}, {"note": "rest", "duree": "noire"}]).
      - Brique 3 : `voix` = liste de 2 à 4 voix simultanées, chaque voix étant
        elle-même une liste au format Brique 1 OU Brique 2
        (ex. {"voix": [["C4", "E4"], [{"note": "G3", "duree": "blanche"}]]}).
      - Brique 4 : chaque voix peut être un OBJET {elements:[...], instrument:"clé"}
        portant un timbre GM par voix (ex. {"voix": [{"elements": ["C4"],
        "instrument": "violon"}, {"elements": ["G3"], "instrument": "flute"}]}).
        Une voix donnée en simple liste (Brique 3) -> instrument par défaut (piano).
        Pour la voix unique (`notes`), `instrument` au niveau racine choisit le timbre.
      - Brique 5 : UNE voix de `voix` peut être la BATTERIE (canal 10) — objet
        {batterie:true, elements:[{pitch_percu, duree}, ...]} où `pitch_percu` ∈ table
        GM Percussion (35–81) ou "rest". Une seule voix batterie autorisée (422 sinon).
        Elle peut accompagner 0 à 4 voix mélodiques ; envoyée seule, elle voyage aussi
        par `voix` (jamais par `notes`, réservé aux hauteurs mélodiques).

    `notes` (1 voix) et `voix` (multi-voix) sont mutuellement exclusifs. Si les deux
    sont fournis -> 422 (jamais deviné). `notes` reste optionnel pour permettre une
    demande purement `voix` ; le endpoint déclare 422 si AUCUN des deux n'est fourni.
    """
    notes: Optional[List[Any]] = None
    voix: Optional[List[Any]] = None
    instrument: Optional[str] = None  # timbre de la voix unique (mono) ; défaut piano
    nom: str


def _nouvelle_partie(programme: int):
    """Crée une `stream.Part` portant le timbre GM `programme` (0-127), suivie du
    tempo et de la mesure 4/4. Le program est appliqué via music21
    Instrument.midiProgram — propagé tel quel par la chaîne (regisseur -> dispatcher
    -> pupitre -> fluidsynth), qui rend le patch GM correspondant. programme 0 =
    piano (rétrocompat exacte des briques précédentes)."""
    from music21 import stream, tempo as m21tempo, meter, instrument as m21instr

    partie = stream.Part()
    instr = m21instr.Instrument()
    instr.midiProgram = int(programme)
    partie.append(instr)
    partie.append(m21tempo.MetronomeMark(number=EDITEUR_TEMPO))
    partie.append(meter.TimeSignature("4/4"))
    return partie


def _construire_midi_monophonique(notes: List[str], dest: Path, programme: int = 0) -> int:
    """Construit un flux music21 MONOPHONIQUE (toutes noires, tempo par défaut) et
    l'exporte en MIDI vers `dest`. Retourne le nombre de notes écrites.

    Périmètre Brique 1 : une seule voix, durée fixe (noire), pas d'accords. Les
    notes sont supposées DÉJÀ validées par `NOTE_VALIDE` (le « b » bémol est
    converti en « - », notation music21). Aucune hauteur n'est inventée ni déplacée.
    `programme` (Brique 4) = timbre GM ; 0 (piano) par défaut -> comportement d'origine.
    """
    from music21 import stream, note as m21note

    partie = _nouvelle_partie(programme)
    for nom_note in notes:
        # music21 note le bémol « - » (et le dièse « # ») : C4 -> C4, Bb5 -> B-5.
        n = m21note.Note(nom_note.replace("b", "-"))
        n.quarterLength = 1.0  # noire fixe
        partie.append(n)
    partition = stream.Score()
    partition.insert(0, partie)
    dest.parent.mkdir(parents=True, exist_ok=True)
    partition.write("midi", fp=str(dest))
    return len(notes)


def _construire_midi_rythme(elements: List[Dict[str, str]], dest: Path, programme: int = 0) -> int:
    """Construit un flux music21 MONOPHONIQUE à DURÉES VARIÉES + silences (Brique 2).

    `elements` = liste d'objets {note, duree} DÉJÀ validés : `note` est une note
    scientifique (ex. "C4") ou "rest" (silence) ; `duree` ∈ DUREES. Une seule
    voix, une seule Part, un seul Score. Aucune hauteur ni durée inventée : le
    quarterLength vient directement de DUREES, le bémol « b » -> « - » (music21).
    `programme` (Brique 4) = timbre GM ; 0 (piano) par défaut -> comportement d'origine.
    Retourne le nombre d'éléments écrits (notes + silences).
    """
    from music21 import stream, note as m21note

    partie = _nouvelle_partie(programme)
    for el in elements:
        ql = DUREES[el["duree"]]
        nom_note = el["note"]
        if nom_note == "rest":
            evenement = m21note.Rest()
        else:
            evenement = m21note.Note(nom_note.replace("b", "-"))
        evenement.quarterLength = ql
        partie.append(evenement)
    partition = stream.Score()
    partition.insert(0, partie)
    dest.parent.mkdir(parents=True, exist_ok=True)
    partition.write("midi", fp=str(dest))
    return len(elements)


def _valider_et_normaliser_elements(items: List[Any]) -> List[Dict[str, str]]:
    """Détecte le format (Brique 1 chaînes vs Brique 2 objets), valide STRICTEMENT
    et renvoie une liste normalisée [{note, duree}, ...].

    - Liste vide -> 422.
    - Anciens éléments (chaînes) -> {note: <chaîne>, duree: "noire"} (rétrocompat).
    - Nouveaux éléments (objets {note, duree}) tels quels.
    - Format mélangé -> 422 (malformé, jamais deviné).
    Lève HTTPException 422 avec la liste EXACTE des éléments refusés ; aucune
    écriture/compo n'est lancée tant que la validation n'est pas passée.
    """
    if not items:
        raise HTTPException(status_code=422, detail="Mélodie vide — posez au moins une note.")

    tous_chaines = all(isinstance(it, str) for it in items)
    tous_objets = all(isinstance(it, dict) for it in items)
    if not (tous_chaines or tous_objets):
        raise HTTPException(
            status_code=422,
            detail="Format mélangé : envoyez soit des chaînes (Brique 1), soit des objets {note, duree}.",
        )

    if tous_chaines:
        # Rétrocompat Brique 1 : chaque chaîne = une NOIRE. La forme d'erreur reste
        # IDENTIQUE à Brique 1 (`notes_refusees` : liste de chaînes) — contrat figé.
        notes = [str(it).strip() for it in items]
        refusees = [n for n in notes if not NOTE_VALIDE.match(n)]
        if refusees:
            raise HTTPException(
                status_code=422,
                detail={
                    "message": "Notes refusées (format attendu : A–G, # ou b optionnel, octave 2–6).",
                    "notes_refusees": refusees,
                },
            )
        return [{"note": n, "duree": "noire"} for n in notes]

    # Brique 2 : objets {note, duree}. Refus -> `elements_refuses` (liste d'objets).
    elements: List[Dict[str, str]] = []
    for it in items:
        elements.append({
            "note": str(it.get("note", "")).strip(),
            "duree": str(it.get("duree", "")).strip(),
        })
    refuses = []
    for el in elements:
        note_ok = el["note"] == "rest" or bool(NOTE_VALIDE.match(el["note"]))
        duree_ok = el["duree"] in DUREES
        if not (note_ok and duree_ok):
            refuses.append(el)
    if refuses:
        raise HTTPException(
            status_code=422,
            detail={
                "message": ("Éléments refusés — note attendue : A–G(#|b)?[2-6] ou \"rest\" ; "
                            f"durée attendue ∈ {sorted(DUREES)}."),
                "elements_refuses": refuses,
            },
        )
    return elements


# Limites STRICTES de la polyphonie (Brique 3). Hors bornes -> 422, jamais forcé.
VOIX_MIN = 2
VOIX_MAX = 4


def _resoudre_instrument(cle: Optional[str]) -> Dict:
    """Résout une clé d'instrument -> {cle, gm_program, nom_fr}. None/'' -> piano.

    Lève HTTPException 422 si la clé est INCONNUE du catalogue OU INDISPONIBLE dans
    la soundfont active (jamais fabriqué). Le détail liste l'instrument refusé.
    """
    if cle in (None, ""):
        cle = INSTRUMENT_DEFAUT
    cle = str(cle).strip()
    if cle not in INSTRUMENTS:
        raise HTTPException(
            status_code=422,
            detail={"message": f"Instrument inconnu : « {cle} ».",
                    "instruments_refuses": [cle], "connus": sorted(INSTRUMENTS)},
        )
    gm = INSTRUMENTS[cle]["gm_program"]
    if gm not in _programmes_soundfont(technicien.find_soundfont()):
        raise HTTPException(
            status_code=422,
            detail={"message": f"Instrument indisponible dans la soundfont active : « {cle} ».",
                    "instruments_refuses": [cle]},
        )
    return {"cle": cle, "gm_program": gm, "nom_fr": INSTRUMENTS[cle]["nom_fr"]}


def _valider_voix(voix: List[Any]) -> List[Dict]:
    """Valide une demande MULTI-VOIX (Brique 3/4) et renvoie les voix normalisées.

    `voix` = liste de 2 à 4 entrées ; chaque entrée est SOIT une liste d'éléments
    (Brique 3, instrument par défaut piano), SOIT un objet {elements, instrument}
    (Brique 4). Les éléments sont validés par la logique Brique 2 RÉUTILISÉE
    (`_valider_et_normaliser_elements`). Refus (422) avec le détail EXACT, AUCUNE
    compo lancée, pour :
      - nombre de voix hors [2, 4] (1 seule, 5+, ou type non-liste) ;
      - voix vide / élément invalide -> on indique QUELLE voix (1-indexée) ;
      - instrument(s) inconnu(s) ou indisponible(s) -> liste `instruments_refuses`.
    Retourne [{elements, instrument, gm_program, nom_fr}, ...].
    """
    if not isinstance(voix, list):
        raise HTTPException(
            status_code=422,
            detail=f"Polyphonie : `voix` doit être une liste de {VOIX_MIN} à {VOIX_MAX} voix.",
        )
    n = len(voix)
    if n < VOIX_MIN or n > VOIX_MAX:
        raise HTTPException(
            status_code=422,
            detail=(f"Polyphonie : {VOIX_MIN} à {VOIX_MAX} voix attendues "
                    f"(reçu {n}). Une seule voix -> utilisez `notes`."),
        )
    return _normaliser_voix_melodiques(voix)


def _normaliser_voix_melodiques(voix: List[Any]) -> List[Dict]:
    """Cœur de validation des voix MÉLODIQUES (sans contrôle de bornes 2–4).

    Identique à l'ancien corps de `_valider_voix` (étapes éléments + instruments),
    extrait pour être réutilisé par la Brique 5 où une voix batterie peut accompagner
    0 à `VOIX_MAX` voix mélodiques (le contrôle de bornes reste, lui, dans
    `_valider_voix` -> rétrocompat exacte du chemin polyphonique pur).
    """
    # 1) Éléments de chaque voix (raise per-voix). On mémorise la clé d'instrument.
    elements_par_voix: List[List[Dict[str, str]]] = []
    cles: List[Optional[str]] = []
    for i, entree in enumerate(voix):
        numero = i + 1  # 1-indexé pour l'utilisateur
        if isinstance(entree, dict):
            bruts = entree.get("elements", [])
            cle = entree.get("instrument")
        elif isinstance(entree, list):
            bruts = entree                 # Brique 3 : liste brute -> piano par défaut
            cle = None
        else:
            raise HTTPException(
                status_code=422,
                detail={"message": (f"Voix {numero} invalide : attendu une liste d'éléments "
                                    "ou un objet {elements, instrument}."), "voix": numero},
            )
        try:
            normalisee = _valider_et_normaliser_elements(bruts)
        except HTTPException as exc:
            raise HTTPException(
                status_code=422,
                detail={"message": f"Voix {numero} refusée.", "voix": numero,
                        "detail": exc.detail},
            ) from exc
        elements_par_voix.append(normalisee)
        cles.append(cle)

    # 2) Instruments : on collecte TOUS les refusés (inconnu/indispo) en une fois.
    progs = _programmes_soundfont(technicien.find_soundfont())
    refuses: List[str] = []
    instruments: List[Dict] = []
    for cle in cles:
        c = (cle if cle not in (None, "") else INSTRUMENT_DEFAUT)
        c = str(c).strip()
        if c not in INSTRUMENTS or INSTRUMENTS[c]["gm_program"] not in progs:
            refuses.append(c)
            instruments.append(None)
        else:
            instruments.append({"cle": c, "gm_program": INSTRUMENTS[c]["gm_program"],
                                "nom_fr": INSTRUMENTS[c]["nom_fr"]})
    if refuses:
        raise HTTPException(
            status_code=422,
            detail={"message": "Instrument(s) inconnu(s) ou indisponible(s) dans la soundfont.",
                    "instruments_refuses": refuses},
        )

    return [{"elements": elements_par_voix[i], **instruments[i]}
            for i in range(len(voix))]


def _construire_midi_polyphonique(voix: List[Any], dest: Path,
                                  programmes: Optional[List[int]] = None) -> Dict:
    """Construit un flux music21 POLYPHONIQUE : une Part PAR voix, toutes dans un seul
    Score, exporté en UN MIDI multipiste vers `dest`.

    `voix` = liste de listes d'éléments {note, duree} DÉJÀ validés (Brique 2). Chaque
    voix devient une `stream.Part` indépendante (même tempo/mesure) ; le Score
    regroupe toutes les Parts -> MIDI multipiste mixé en aval par la chaîne existante
    (dispatcher.split -> pupitre.render -> chef.mix). `programmes` (Brique 4) = liste
    parallèle de programmes GM (un par voix) ; None -> tout piano (program 0), soit le
    comportement Brique 3 d'origine. Aucune hauteur ni durée inventée (quarterLength
    tiré de DUREES, bémol « b » -> « - » music21).
    Retourne {n_voix, elements_par_voix} (faits réels, comptés depuis les données).
    """
    from music21 import stream, note as m21note

    if programmes is None:
        programmes = [0] * len(voix)
    partition = stream.Score()
    elements_par_voix: List[int] = []
    for elements, programme in zip(voix, programmes):
        partie = _nouvelle_partie(programme)
        for el in elements:
            ql = DUREES[el["duree"]]
            nom_note = el["note"]
            if nom_note == "rest":
                evenement = m21note.Rest()
            else:
                evenement = m21note.Note(nom_note.replace("b", "-"))
            evenement.quarterLength = ql
            partie.append(evenement)
        partition.insert(0, partie)
        elements_par_voix.append(len(elements))
    dest.parent.mkdir(parents=True, exist_ok=True)
    partition.write("midi", fp=str(dest))
    return {"n_voix": len(voix), "elements_par_voix": elements_par_voix}


def _est_voix_batterie(entree: Any) -> bool:
    """Vrai si l'entrée de voix demande le mode BATTERIE (canal 10). Une voix batterie
    est un objet portant `batterie: true` ; toute autre voix reste mélodique."""
    return isinstance(entree, dict) and bool(entree.get("batterie"))


def _valider_batterie(entree: Any) -> List[Dict[str, Any]]:
    """Valide une voix BATTERIE (canal 10) et renvoie ses frappes normalisées.

    `entree` = objet {batterie:true, elements:[{pitch_percu, duree}, ...]}. Chaque
    frappe porte un `pitch_percu` ∈ table GM Percussion (35–81) OU "rest" (silence),
    et une `duree` ∈ DUREES. Refus (422) — AUCUNE compo lancée — pour :
      - kit batterie absent de la soundfont active (même logique que l'instrument
        mélodique indisponible : jamais de rendu muet silencieux) ;
      - voix vide, ou pièce hors table / durée inconnue (liste exacte `percussions_refusees`).
    Retourne [{pitch_percu:int|"rest", duree:str}, ...].
    """
    elements = entree.get("elements", []) if isinstance(entree, dict) else []
    if not isinstance(elements, list) or not elements:
        raise HTTPException(status_code=422, detail="Voix batterie vide — posez au moins une frappe.")

    # Garde-fou disponibilité RÉELLE : un kit doit exister dans la soundfont active.
    sf2 = technicien.find_soundfont()
    kit_present, _ = _kit_batterie_soundfont(sf2)
    if not kit_present:
        raise HTTPException(
            status_code=422,
            detail={"message": ("Batterie indisponible : aucune banque de percussion (128) "
                                "dans la soundfont active."), "soundfont": sf2},
        )

    refuses: List[Any] = []
    normalises: List[Dict[str, Any]] = []
    for it in elements:
        if not isinstance(it, dict):
            refuses.append(it)
            continue
        # `pitch_percu` est la clé canonique ; on tolère `note` (rest) par symétrie.
        brut = it.get("pitch_percu", it.get("note"))
        duree = str(it.get("duree", "")).strip()
        if brut == "rest":
            if duree in DUREES:
                normalises.append({"pitch_percu": "rest", "duree": duree})
            else:
                refuses.append(it)
            continue
        try:
            pitch = int(brut)
        except (TypeError, ValueError):
            refuses.append(it)
            continue
        if pitch not in PERCUSSIONS_GM or duree not in DUREES:
            refuses.append(it)
            continue
        normalises.append({"pitch_percu": pitch, "duree": duree})

    if refuses:
        raise HTTPException(
            status_code=422,
            detail={
                "message": (f"Pièces de batterie refusées — pitch attendu ∈ table GM "
                            f"Percussion {PERCU_PITCH_MIN}–{PERCU_PITCH_MAX} ou \"rest\" ; "
                            f"durée attendue ∈ {sorted(DUREES)}."),
                "percussions_refusees": refuses,
            },
        )
    return normalises


def _nouvelle_partie_batterie():
    """Crée une `stream.Part` percussion routée sur le CANAL 10 (index 9 / banque
    batterie GM), suivie du tempo et de la mesure 4/4. music21 écrit alors les notes
    de cette Part sur le canal de percussion -> `pretty_midi` les relit avec
    `is_drum=True`, et la chaîne existante (dispatcher -> pupitre « percussions » ->
    fluidsynth) rend le kit GM. Chaque Note(midi=pitch) déclenche la pièce de kit du
    `pitch` (35–81), JAMAIS une hauteur musicale."""
    from music21 import stream, tempo as m21tempo, meter, instrument as m21instr

    partie = stream.Part()
    perc = m21instr.Percussion()
    perc.midiChannel = 9  # canal 10 (1-based) = index 9 (0-based) -> banque batterie
    partie.append(perc)
    partie.append(m21tempo.MetronomeMark(number=EDITEUR_TEMPO))
    partie.append(meter.TimeSignature("4/4"))
    return partie


def _construire_midi_avec_batterie(voix_melo: List[List[Dict[str, str]]],
                                   programmes: List[int],
                                   frappes: List[Dict[str, Any]],
                                   dest: Path) -> Dict:
    """Construit un Score mêlant 0..N voix MÉLODIQUES (Parts à timbre GM, canal auto)
    et UNE voix BATTERIE (Part canal 10). Exporté en UN MIDI multipiste vers `dest`.

    Les voix mélodiques sont écrites EXACTEMENT comme `_construire_midi_polyphonique`
    (hauteurs inchangées, quarterLength tiré de DUREES). La voix batterie porte des
    `Note(midi=pitch_percu)` sur le canal de percussion ; un "rest" -> silence. Aucun
    son fabriqué : chaque pièce vient de la table GM Percussion validée en amont.
    Retourne {n_voix_melodiques, elements_par_voix, n_batterie}.
    """
    from music21 import stream, note as m21note

    partition = stream.Score()
    elements_par_voix: List[int] = []
    for elements, programme in zip(voix_melo, programmes):
        partie = _nouvelle_partie(programme)
        for el in elements:
            ql = DUREES[el["duree"]]
            nom_note = el["note"]
            if nom_note == "rest":
                evenement = m21note.Rest()
            else:
                evenement = m21note.Note(nom_note.replace("b", "-"))
            evenement.quarterLength = ql
            partie.append(evenement)
        partition.insert(0, partie)
        elements_par_voix.append(len(elements))

    # Voix batterie (canal 10) : une frappe = une pièce de kit au pitch GM exact.
    partie_batt = _nouvelle_partie_batterie()
    for el in frappes:
        ql = DUREES[el["duree"]]
        if el["pitch_percu"] == "rest":
            evenement = m21note.Rest()
        else:
            evenement = m21note.Note(midi=int(el["pitch_percu"]))
        evenement.quarterLength = ql
        partie_batt.append(evenement)
    partition.insert(0, partie_batt)

    dest.parent.mkdir(parents=True, exist_ok=True)
    partition.write("midi", fp=str(dest))
    return {"n_voix_melodiques": len(voix_melo), "elements_par_voix": elements_par_voix,
            "n_batterie": len(frappes)}


# ══════════════════════════════════════════════════════════════════════════════
#  ENDPOINTS
# ══════════════════════════════════════════════════════════════════════════════
@app.get("/", response_class=HTMLResponse)
def page_accueil(request: Request, _: str = Depends(exiger_auth)) -> HTMLResponse:
    """Page HTML premium (thème Atelier Nocturne)."""
    return templates.TemplateResponse(request, "index.html")


@app.get("/api/pieces")
def api_pieces(_: str = Depends(exiger_auth)) -> Dict:
    """Catalogue RÉEL : reflète output/*_master.wav (aucune entrée fabriquée)."""
    return {"pieces": _lister_pieces()}


@app.get("/api/catalogue")
def api_catalogue(q: str = "", _: str = Depends(exiger_auth)) -> Dict:
    """Catalogue enrichi du bibliothécaire (faits réels). `?q=` filtre la collection.

    On réindexe à la volée pour intégrer toute pièce apparue depuis le démarrage,
    puis on renvoie `rechercher(q)` si une requête est fournie, sinon `lister()`.
    Les champs inconnus restent null (jamais inventés).
    """
    try:
        bibliothecaire.indexer()
    except Exception:  # noqa: BLE001 — l'index ne doit pas casser la lecture
        pass
    requete = (q or "").strip()
    entrees = bibliothecaire.rechercher(requete) if requete else bibliothecaire.lister()
    return {"q": requete, "n": len(entrees), "entrees": entrees}


@app.post("/api/composer")
def api_composer(demande: DemandeComposition, _: str = Depends(exiger_auth)) -> Dict:
    """Exécute la chaîne complète RÉELLE. Échec d'étape -> erreur déclarée."""
    nom = _valider_nom(demande.nom.strip())
    intention = (demande.intention or "").strip()
    if not intention:
        raise HTTPException(status_code=400, detail="Intention vide — décrivez votre musique.")

    try:
        res = maestro.executer(intention, nom, rendu=True, afficher=False)
    except maestro.EchecChaine as exc:
        # Échec RÉEL d'une étape : on le déclare tel quel (pas de fausse réussite).
        raise HTTPException(status_code=422, detail=f"Chaîne interrompue : {exc}") from exc
    except Exception as exc:  # noqa: BLE001 — toute autre erreur est déclarée honnêtement
        raise HTTPException(status_code=500, detail=f"Erreur d'exécution : {exc}") from exc

    rapport = _rapport_json(res)
    if rapport["master_nom"]:
        _enregistrer_intention(rapport["master_nom"], intention)
    return rapport


@app.get("/editeur", response_class=HTMLResponse)
def page_editeur(request: Request, _: str = Depends(exiger_auth)) -> HTMLResponse:
    """Éditeur : clavier + durées/silences + polyphonie + instruments GM (Briques 1–4)."""
    return templates.TemplateResponse(request, "editeur.html")


@app.get("/api/editeur/instruments")
def api_editeur_instruments(_: str = Depends(exiger_auth)) -> Dict:
    """Catalogue RÉEL des instruments proposables (Brique 4).

    Chaque entrée porte `gm_program`, `nom_fr`, `famille` et `disponible` (bool),
    ce dernier calculé d'après les presets effectivement présents dans la soundfont
    active — jamais supposé. Une entrée indisponible n'est pas effacée : elle est
    déclarée avec sa `raison`."""
    return _catalogue_instruments()


@app.get("/api/editeur/percussions")
def api_editeur_percussions(_: str = Depends(exiger_auth)) -> Dict:
    """Pièces de batterie RÉELLEMENT proposables sur le canal 10 (Brique 5).

    Renvoie {soundfont, source, canal_gm, kit_sf2_detecte, n_kits_sf2, pieces:[{nom,
    pitch, disponible}]}. `source` DÉCLARE l'origine de la disponibilité : présence
    d'une banque de percussion (128) LUE du SF2, mais liste pièce-par-pièce = table
    GM standard (le phdr ne prouve pas la disponibilité au pitch près). Jamais de
    « vert supposé » : `disponible` est faux si aucun kit n'existe dans la soundfont."""
    return _catalogue_percussions()


@app.get("/api/soundfonts")
def api_soundfonts(_: str = Depends(exiger_auth)) -> Dict:
    """Registre NOMMÉ des soundfonts RÉELLEMENT présentes (lecture seule, Brique tuyauterie).

    Expose `technicien.registre_soundfonts()` enrichi du nombre de presets RÉELS lus
    de chaque SF2 (`n_presets = len(_programmes_soundfont(chemin))`). N'invente aucune
    entrée : seule une soundfont dont le fichier existe figure ici. Cet endpoint NE
    CHANGE RIEN au rendu (la génération reste strictement identique) ; il ne fait que
    refléter le disque. `actif_defaut` = "gm" (le GM résolu par find_soundfont).

    Champs par soundfont : `n_presets` (banque 0, compat GM, INCHANGÉ) + (inspection
    toutes banques) `n_presets_total` et `banques` = liste triée des banques distinctes.
    Tout est LU du SF2 (jamais inventé)."""
    registre = technicien.registre_soundfonts()
    soundfonts = []
    for entree in registre.values():
        chemin = entree.get("chemin")
        # Presets RÉELS lus du SF2 (jamais inventés) ; 0 si illisible/absent.
        n_presets = len(_programmes_soundfont(chemin)) if chemin else 0
        presets_tous = _presets_soundfont(chemin) if chemin else []
        banques = sorted({p["banque"] for p in presets_tous})
        soundfonts.append({
            "nom": entree["nom"],
            "present": entree["present"],
            "origine": entree["origine"],
            "n_presets": n_presets,             # banque 0 (compat, inchangé)
            "n_presets_total": len(presets_tous),  # toutes banques (inspection)
            "banques": banques,
        })
    return {"actif_defaut": "gm", "soundfonts": soundfonts}


@app.get("/api/soundfonts/{nom}/presets")
def api_soundfont_presets(nom: str, _: str = Depends(exiger_auth)) -> Dict:
    """Liste COMPLÈTE et RÉELLE des presets d'une soundfont nommée (lecture seule).

    Résout `nom` via `technicien.resoudre_soundfont(nom)` puis lit TOUTES les banques
    du SF2 (`_presets_soundfont`). Retourne {nom, chemin, presets:[{banque, preset,
    nom}]}. Nom INCONNU du registre -> 404 explicite (jamais inventé). N'affecte ni
    le rendu, ni le routage fluidsynth."""
    registre = technicien.registre_soundfonts()
    if nom not in registre:
        raise HTTPException(
            status_code=404,
            detail=f"Soundfont inconnue : « {nom} ». Connues : {sorted(registre)}.",
        )
    chemin = technicien.resoudre_soundfont(nom)
    return {"nom": nom, "chemin": chemin, "presets": _presets_soundfont(chemin)}


@app.post("/api/editeur/composer")
def api_editeur_composer(demande: DemandeEditeur, _: str = Depends(exiger_auth)) -> Dict:
    """Rend une mélodie de l'éditeur via la chaîne EXISTANTE (1 voix OU polyphonie).

    Accepte les formats (rétrocompat) : `notes` = chaînes "C4" (Brique 1, noires)
    ou objets {note, duree} avec silences (Brique 2) -> 1 voix ; `voix` = 2 à 4 voix
    simultanées (Brique 3), chacune liste ou objet {elements, instrument} (Brique 4).
    Chaque voix porte un timbre GM (instrument par voix ; `instrument` racine pour la
    voix unique). Étapes : valide le nom + éléments (vocabulaire fermé) + instruments
    (catalogue réel, soundfont) -> construit le MIDI via le bon builder
    (mono/rythme/polyphonique, program GM par Part) -> `importateur.importer` (jouer +
    correcteur + chef, rendu réel ; la chaîne MIXE toutes les Parts dans le master.wav,
    chaque voix avec SON timbre) -> renvoie le rapport RÉEL. Élément/voix/instrument
    invalide => 422 + détail exact, AUCUNE compo lancée. Échec d'étape déclaré.
    """
    nom = _valider_nom(demande.nom.strip())

    # ── Routage de format. `notes` (1 voix) et `voix` (multi) sont EXCLUSIFS.
    multivoix = demande.voix is not None
    if multivoix and demande.notes is not None:
        raise HTTPException(
            status_code=422,
            detail="Envoyez SOIT `notes` (1 voix), SOIT `voix` (2–4 voix), pas les deux.",
        )

    INPUT.mkdir(parents=True, exist_ok=True)
    midi_path = INPUT / f"{nom}.mid"

    # Valeurs renseignées selon la branche (mono vs poly), pour le rapport final.
    elements: List[Dict[str, str]] = []
    voix_normalisees: List[Dict] = []  # [{elements, cle, gm_program, nom_fr}, ...]
    mono_instr: Optional[Dict] = None
    frappes_batterie: List[Dict[str, Any]] = []  # Brique 5 : voix batterie (canal 10)
    a_batterie = False
    format_ancien = False

    if multivoix:
        if not isinstance(demande.voix, list):
            raise HTTPException(
                status_code=422,
                detail=f"Polyphonie : `voix` doit être une liste de {VOIX_MIN} à {VOIX_MAX} voix.",
            )
        # ── Brique 5 — repérage de la voix BATTERIE (canal 10, unique en GM). ──
        idx_batterie = [i for i, v in enumerate(demande.voix) if _est_voix_batterie(v)]
        if len(idx_batterie) > 1:
            # GARDE-FOU : le canal 10 est unique -> une seule voix batterie autorisée.
            raise HTTPException(
                status_code=422,
                detail=("Une seule voix batterie autorisée — le canal 10 est unique en "
                        f"General MIDI (reçu {len(idx_batterie)} voix batterie)."),
            )
        a_batterie = len(idx_batterie) == 1

        if not a_batterie:
            # Brique 3/4 INCHANGÉE : validation STRICTE des 2–4 voix + instruments.
            voix_normalisees = _valider_voix(demande.voix)
            a_instruments = any(isinstance(v, dict) and v.get("instrument")
                                for v in demande.voix)
            format_label = "brique4" if a_instruments else "brique3"
            voix_elements = [v["elements"] for v in voix_normalisees]
            programmes = [v["gm_program"] for v in voix_normalisees]
            try:
                infos = _construire_midi_polyphonique(voix_elements, midi_path, programmes)
            except Exception as exc:  # noqa: BLE001 — échec de construction déclaré tel quel
                raise HTTPException(status_code=500, detail=f"Construction MIDI impossible : {exc}") from exc
            n_ecrites = sum(infos["elements_par_voix"])
        else:
            # ── Brique 5 : 0 à VOIX_MAX voix MÉLODIQUES + 1 voix BATTERIE. ──
            entree_batterie = demande.voix[idx_batterie[0]]
            voix_melodiques = [v for i, v in enumerate(demande.voix) if i != idx_batterie[0]]
            if len(voix_melodiques) > VOIX_MAX:
                raise HTTPException(
                    status_code=422,
                    detail=(f"Trop de voix mélodiques ({len(voix_melodiques)}) en plus de la "
                            f"batterie — maximum {VOIX_MAX}."),
                )
            # Validation STRICTE (batterie + mélodiques) AVANT toute écriture.
            frappes_batterie = _valider_batterie(entree_batterie)  # 422 si pièce/kit invalide
            voix_normalisees = (_normaliser_voix_melodiques(voix_melodiques)
                                if voix_melodiques else [])
            format_label = "brique5"
            voix_elements = [v["elements"] for v in voix_normalisees]
            programmes = [v["gm_program"] for v in voix_normalisees]
            try:
                infos = _construire_midi_avec_batterie(voix_elements, programmes,
                                                        frappes_batterie, midi_path)
            except Exception as exc:  # noqa: BLE001 — échec de construction déclaré tel quel
                raise HTTPException(status_code=500, detail=f"Construction MIDI impossible : {exc}") from exc
            n_ecrites = sum(infos["elements_par_voix"]) + infos["n_batterie"]
    else:
        # Instrument de la voix unique (Brique 4) : None -> piano (rétrocompat exacte).
        mono_instr = _resoudre_instrument(demande.instrument)  # 422 si inconnu/indispo
        items = list(demande.notes or [])
        # Routage : format Brique 1 (toutes chaînes) -> builder noires ; sinon rythmé.
        format_ancien = bool(items) and all(isinstance(it, str) for it in items)

        # Validation STRICTE (note + durée) AVANT toute écriture. 422 si un refus.
        elements = _valider_et_normaliser_elements(items)
        format_label = "brique1" if format_ancien else "brique2"
        prog = mono_instr["gm_program"]
        try:
            if format_ancien:
                # Brique 1 intacte : on garde _construire_midi_monophonique (noires).
                n_ecrites = _construire_midi_monophonique([el["note"] for el in elements], midi_path, prog)
            else:
                n_ecrites = _construire_midi_rythme(elements, midi_path, prog)
        except Exception as exc:  # noqa: BLE001 — échec de construction déclaré tel quel
            raise HTTPException(status_code=500, detail=f"Construction MIDI impossible : {exc}") from exc

    # ── Chaîne EXISTANTE : import = jouer (brut, hauteurs EXACTES) + correcteur + chef
    try:
        rapport = importateur.importer(str(midi_path), nom)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=f"Rendu refusé : {exc}") from exc
    except RuntimeError as exc:
        raise HTTPException(status_code=422, detail=f"Rendu interrompu : {exc}") from exc
    except Exception as exc:  # noqa: BLE001 — toute autre erreur déclarée honnêtement
        logger.exception("Erreur inattendue dans /api/editeur/composer")
        raise HTTPException(status_code=500, detail=f"Erreur d'exécution : {exc}") from exc

    versions = rapport["versions"]
    # La version BRUTE rejoue EXACTEMENT les notes cliquées (master_nom = <nom>) ;
    # c'est elle que sert /api/audio/{nom}. L'interprétée (vélocités vivantes, 0
    # hauteur changée) reste disponible sous <nom>_interprete.
    if a_batterie:
        intention_web = (f"clavier + batterie ({len(voix_normalisees)} voix mélodique(s) + "
                         f"batterie, {n_ecrites} éléments) — éditeur")
    elif multivoix:
        intention_web = (f"polyphonie clavier ({len(voix_normalisees)} voix, "
                         f"{n_ecrites} éléments) — éditeur")
    else:
        intention_web = f"mélodie clavier ({n_ecrites} éléments) — éditeur"
    for master in (nom, f"{nom}_interprete", f"{nom}_corrige"):
        if (OUTPUT / f"{master}_master.wav").exists():
            _enregistrer_intention(master, intention_web)

    def _carte(version: Dict) -> Dict:
        base = version["nom"]
        return {
            "nom": base,
            "duree_s": version.get("duree_s"),
            "a_pdf": (OUTPUT / f"{base}_partition.pdf").exists(),
        }

    rapport_web = {
        "nom": nom,
        "n_notes": n_ecrites,
        # `elements` (1 voix) OU concaténation des voix mélodiques (multi) : RÉELS construits.
        "elements": ([el for v in voix_normalisees for el in v["elements"]]
                     if multivoix else elements),
        "format": format_label,
        "intention": intention_web,
        "midi": str(midi_path.resolve()),
        # master_nom = version brute : on entend EXACTEMENT ce qui a été cliqué.
        "master_nom": nom,
        "duree_s": versions["brute"].get("duree_s"),
        "a_pdf": (OUTPUT / f"{nom}_partition.pdf").exists(),
        "inspection": rapport["inspection"],
        "versions": {
            "brute": _carte(versions["brute"]),
            "interpretee": _carte(versions["interpretee"]),
        },
    }
    if multivoix:
        # Faits réels de la polyphonie : nb de voix, éléments + instrument RÉELLEMENT
        # appliqué par voix (clé + programme GM + nom français). La voix batterie
        # compte comme une voix supplémentaire (canal 10).
        rapport_web["n_voix"] = len(voix_normalisees) + (1 if a_batterie else 0)
        rapport_web["elements_par_voix"] = [len(v["elements"]) for v in voix_normalisees]
        rapport_web["instruments_par_voix"] = [
            {"cle": v["cle"], "gm_program": v["gm_program"], "nom_fr": v["nom_fr"]}
            for v in voix_normalisees
        ]
        rapport_web["voix"] = voix_normalisees
        if a_batterie:
            # Faits réels de la batterie : canal GM + frappes RÉELLEMENT écrites
            # (pièce + nom français lus de la table GM, jamais fabriqués).
            rapport_web["batterie"] = {
                "canal_gm": PERCU_CANAL_GM,
                "n_frappes": len(frappes_batterie),
                "pieces": [
                    {"pitch_percu": f["pitch_percu"],
                     "nom": (PERCUSSIONS_GM.get(f["pitch_percu"]) if f["pitch_percu"] != "rest"
                             else "silence"),
                     "duree": f["duree"]}
                    for f in frappes_batterie
                ],
            }
            rapport_web["elements_par_voix"].append(len(frappes_batterie))
    else:
        # Instrument RÉELLEMENT appliqué à la voix unique (piano par défaut).
        rapport_web["instrument"] = mono_instr
    return rapport_web


def _ecrire_upload_atomique(dest: Path, contenu: bytes) -> None:
    """Écrit `contenu` vers `dest` de façon ATOMIQUE et binaire-exacte.

    Passe par un fichier temporaire dans le MÊME dossier puis `os.replace` : le
    rename remplace la cible même si celle-ci préexiste en lecture seule / autre
    propriétaire (le droit requis porte sur le DOSSIER, possédé par `studio`).
    Aucune réécriture/réencodage : un .mxl (ZIP) reste identique octet pour octet.
    """
    dest.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=str(dest.parent), prefix=".upload_", suffix=dest.suffix)
    try:
        with os.fdopen(fd, "wb") as fh:
            fh.write(contenu)
        os.replace(tmp, dest)  # atomique sur le même système de fichiers
    except BaseException:
        try:
            os.unlink(tmp)
        except OSError:
            pass
        raise


@app.post("/api/importer")
async def api_importer(
    fichier: UploadFile = File(...),
    nom: str = Form(""),
    grille: str = Form(""),
    _: str = Depends(exiger_auth),
) -> Dict:
    """Importe une partition (.mxl/.musicxml/.mid/.midi) depuis le navigateur.

    Sauvegarde le fichier sous input/<nom assaini>.<ext> (regex sûre, pas de
    « .. » ni « / »), produit TOUJOURS 3 versions (brute, corrigée, interprétée)
    via `importateur.importer`, et renvoie le rapport réel. Format/taille refusés
    -> 4xx ; échec d'étape -> erreur déclarée (jamais une fausse réussite).
    """
    # TOUT le corps est protégé : aucune exception ne doit s'échapper en 500 brut
    # non-JSON. On loggue la VRAIE stacktrace côté serveur et on renvoie un JSON
    # propre et exploitable au client (front).
    try:
        # ── Nom : repli sur le nom du fichier déposé, puis ASSAINISSEMENT strict ──
        nom_brut = (nom or "").strip() or Path(fichier.filename or "").stem
        nom_sain = _valider_nom(nom_brut)  # 400 si « .. », « / » ou caractères interdits

        # ── Extension autorisée uniquement ──────────────────────────────────────
        ext = Path(fichier.filename or "").suffix.lower()
        if ext not in EXTENSIONS_IMPORT:
            raise HTTPException(
                status_code=400,
                detail=(f"Format non supporté « {ext or '?'} » — acceptés : "
                        f"{', '.join(sorted(EXTENSIONS_IMPORT))} (exporté de MuseScore)."),
            )

        # ── Lecture bornée : refuse au-delà de la taille max (anti-abus mémoire) ─
        contenu = await fichier.read(TAILLE_MAX_IMPORT + 1)
        if len(contenu) > TAILLE_MAX_IMPORT:
            raise HTTPException(
                status_code=413,
                detail=f"Fichier trop volumineux (> {TAILLE_MAX_IMPORT // (1024 * 1024)} Mo).",
            )
        if not contenu:
            raise HTTPException(status_code=400, detail="Fichier vide — rien à importer.")

        # ── Sauvegarde ATOMIQUE dans input/ sous un nom CANONIQUE (assaini) ─────
        # CAUSE RACINE du bug 500 : `dest` pouvait pointer un fichier préexistant
        # NON inscriptible (ex. input/ma_melodie.mxl déposé en root, rw-r--r--) ;
        # un write direct levait PermissionError -> 500 brut. `input/` appartient à
        # `studio`, donc un os.replace (rename dans le dossier) remplace proprement
        # la cible même si elle est root, ET garantit une écriture binaire-exacte
        # (le .mxl est un ZIP : aucune réencodage, aucun corruption).
        INPUT.mkdir(parents=True, exist_ok=True)
        dest = INPUT / f"{nom_sain}{ext}"
        try:
            _ecrire_upload_atomique(dest, contenu)
        except OSError as exc:
            logger.exception("Échec d'écriture du fichier importé (%s)", dest)
            raise HTTPException(
                status_code=500,
                detail=(f"Impossible d'enregistrer « {dest.name} » dans input/ "
                        f"({exc.__class__.__name__}: {exc.strerror or exc})."),
            ) from exc

        grille_arg = (grille or "").strip() or None
        try:
            rapport = importateur.importer(str(dest), nom_sain, grille=grille_arg)
        except ValueError as exc:
            # Format / grille / source invalides : refus déclaré (entrée fautive).
            raise HTTPException(status_code=400, detail=f"Import refusé : {exc}") from exc
        except RuntimeError as exc:
            # Échec RÉEL d'une étape (rendu, gravure, garde-fou) : déclaré tel quel.
            raise HTTPException(status_code=422, detail=f"Import interrompu : {exc}") from exc

        # Mémorise l'intention réelle pour chacun des 3 masters produits.
        for v in rapport["versions"].values():
            master = Path(v["wav"]).name
            if master.endswith("_master.wav"):
                _enregistrer_intention(master[: -len("_master.wav")], rapport["intention"])
        return rapport
    except HTTPException:
        raise  # déjà un message JSON propre : on le laisse passer tel quel.
    except Exception as exc:  # noqa: BLE001 — filet ultime : JAMAIS de 500 brut non-JSON
        logger.exception("Erreur inattendue dans /api/importer")
        raise HTTPException(
            status_code=500,
            detail=f"Erreur d'import inattendue ({exc.__class__.__name__}) : {exc}",
        ) from exc


def _resoudre_master(nom: str) -> Path:
    """Trouve le master WAV : « {nom}_master.wav » puis repli « {nom}_interprete_master.wav »."""
    for candidat in (OUTPUT / f"{nom}_master.wav", OUTPUT / f"{nom}_interprete_master.wav"):
        if candidat.exists():
            return candidat
    raise HTTPException(status_code=404, detail=f"Audio introuvable pour « {nom} ».")


@app.get("/api/audio/{nom}")
def api_audio(nom: str, _: str = Depends(exiger_auth)) -> FileResponse:
    """Sert le master WAV de la pièce (validé, aucune traversée de répertoire)."""
    nom = _valider_nom(nom)
    chemin = _resoudre_master(nom)
    return FileResponse(str(chemin), media_type="audio/wav", filename=chemin.name)


@app.get("/api/pdf/{nom}")
def api_pdf(nom: str, _: str = Depends(exiger_auth)) -> FileResponse:
    """Sert le PDF de partition de la pièce (validé)."""
    nom = _valider_nom(nom)
    for candidat in (OUTPUT / f"{nom}_partition.pdf", OUTPUT / f"{nom}_interprete_partition.pdf"):
        if candidat.exists():
            return FileResponse(str(candidat), media_type="application/pdf", filename=candidat.name)
    raise HTTPException(status_code=404, detail=f"Partition PDF introuvable pour « {nom} ».")


if __name__ == "__main__":
    import uvicorn

    print(f"== STUDIO WEB — Atelier Nocturne ==")
    print(f"URL         : http://127.0.0.1:8200")
    print(f"Utilisateur : {USERNAME}")
    print(f"Mot de passe: {MOT_DE_PASSE}")
    uvicorn.run(app, host="127.0.0.1", port=8200, log_level="info")
