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
    """Mélodie MONOPHONIQUE de l'éditeur. Deux formats acceptés (rétrocompat) :

      - Brique 1 : liste de chaînes scientifiques (ex. ["C4", "E4", "G4"]) —
        interprétées comme des NOIRES.
      - Brique 2 : liste d'objets {note, duree}, où `note` est une note
        scientifique ou "rest" (silence), et `duree` ∈ DUREES
        (ex. [{"note": "C4", "duree": "blanche"}, {"note": "rest", "duree": "noire"}]).

    `notes` reste le nom du champ dans les deux cas (un seul point d'entrée).
    """
    notes: List[Any]
    nom: str


def _construire_midi_monophonique(notes: List[str], dest: Path) -> int:
    """Construit un flux music21 MONOPHONIQUE (toutes noires, tempo par défaut) et
    l'exporte en MIDI vers `dest`. Retourne le nombre de notes écrites.

    Périmètre Brique 1 : une seule voix, durée fixe (noire), pas d'accords. Les
    notes sont supposées DÉJÀ validées par `NOTE_VALIDE` (le « b » bémol est
    converti en « - », notation music21). Aucune hauteur n'est inventée ni déplacée.
    """
    from music21 import stream, note as m21note, tempo as m21tempo, meter

    partie = stream.Part()
    partie.append(m21tempo.MetronomeMark(number=EDITEUR_TEMPO))
    partie.append(meter.TimeSignature("4/4"))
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


def _construire_midi_rythme(elements: List[Dict[str, str]], dest: Path) -> int:
    """Construit un flux music21 MONOPHONIQUE à DURÉES VARIÉES + silences (Brique 2).

    `elements` = liste d'objets {note, duree} DÉJÀ validés : `note` est une note
    scientifique (ex. "C4") ou "rest" (silence) ; `duree` ∈ DUREES. Une seule
    voix, une seule Part, un seul Score. Aucune hauteur ni durée inventée : le
    quarterLength vient directement de DUREES, le bémol « b » -> « - » (music21).
    Retourne le nombre d'éléments écrits (notes + silences).
    """
    from music21 import stream, note as m21note, tempo as m21tempo, meter

    partie = stream.Part()
    partie.append(m21tempo.MetronomeMark(number=EDITEUR_TEMPO))
    partie.append(meter.TimeSignature("4/4"))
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
    """Mini-éditeur : clavier cliquable + portée VexFlow (self-hosté). Brique 1."""
    return templates.TemplateResponse(request, "editeur.html")


@app.post("/api/editeur/composer")
def api_editeur_composer(demande: DemandeEditeur, _: str = Depends(exiger_auth)) -> Dict:
    """Rend une mélodie MONOPHONIQUE de l'éditeur via la chaîne EXISTANTE.

    Accepte les DEUX formats (rétrocompat) : chaînes "C4" (Brique 1, noires) ou
    objets {note, duree} avec silences (Brique 2). Étapes : valide le nom + chaque
    élément (note + durée, vocabulaire fermé) -> construit le MIDI via le bon
    builder -> `importateur.importer` (jouer + correcteur + chef, rendu réel) ->
    renvoie le rapport RÉEL. Élément invalide => 422 + liste exacte des refusés,
    AUCUNE compo lancée. Échec d'étape déclaré (jamais de faux succès).
    """
    nom = _valider_nom(demande.nom.strip())

    items = list(demande.notes or [])
    # Routage : format Brique 1 (toutes chaînes) -> builder noires ; sinon rythmé.
    format_ancien = bool(items) and all(isinstance(it, str) for it in items)

    # Validation STRICTE (note + durée) AVANT toute écriture. 422 si un refus.
    elements = _valider_et_normaliser_elements(items)

    INPUT.mkdir(parents=True, exist_ok=True)
    midi_path = INPUT / f"{nom}.mid"
    try:
        if format_ancien:
            # Brique 1 intacte : on garde _construire_midi_monophonique (noires).
            n_ecrites = _construire_midi_monophonique([el["note"] for el in elements], midi_path)
        else:
            n_ecrites = _construire_midi_rythme(elements, midi_path)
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

    return {
        "nom": nom,
        "n_notes": n_ecrites,
        "elements": elements,
        "format": "brique1" if format_ancien else "brique2",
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
