"""bibliothecaire.py — skill CATALOGUE : indexe, enregistre et recherche les pièces.

Dernier skill de la roadmap. Là où le compositeur ÉCRIT, le correcteur NETTOIE et
le chef INTERPRÈTE, le bibliothécaire RANGE : il tient un catalogue persistant des
pièces RÉELLES du studio (métadonnées vérifiées sur le disque) et permet de les
rechercher.

Contrat (voir skills/README.md) :
  - OPT-IN / ISOLÉ : rien dans le socle audio (studio.studio) ne l'importe. Il LIT
    des fichiers (output/*_master.wav, output/<nom>_metadata.json, le registre
    d'intentions) et tient un index JSON ; il ne rend aucun audio, ne touche aucun
    master.
  - HONNÊTE : aucune donnée fabriquée. Un champ inconnu vaut `null`, JAMAIS deviné.
    Une pièce sans métadonnée garde au moins {nom, durée réelle, a_pdf, date du
    fichier}. Les faits musicaux (signature, mode, grille…) ne sont écrits que
    lorsqu'ils sont RÉELLEMENT connus (via le rapport de maestro).
  - DÉTERMINISTE : recherche et listes triées de façon stable (date décroissante
    puis nom). Idempotent : enregistrer deux fois la même pièce -> une entrée.
  - INSTRUMENTAL PUR : ne génère ni note ni voix ; pure indexation.

CLÉ canonique d'une entrée = le nom de base du master (« demo_valse_interprete »),
celui qu'attendent /api/audio et /api/pdf. C'est sur cette clé que `indexer` (scan
disque) et `enregistrer` (rapport maestro) CONVERGENT, sans doublon.
"""

from __future__ import annotations

import hashlib
import json
import unicodedata
from datetime import datetime
from pathlib import Path
from typing import Dict, List, Optional, Sequence, Union

REPO_ROOT = Path(__file__).resolve().parent.parent.parent
OUTPUT_DIR = REPO_ROOT / "output"
INPUT_DIR = REPO_ROOT / "input"
CATALOGUE_PATH = REPO_ROOT / "web" / "catalogue.json"
INTENTIONS_PATH = OUTPUT_DIR / "_intentions.json"

# Champs « musicaux » : connus uniquement via un rapport maestro (enregistrer).
# `indexer` ne les invente jamais — il les laisse à null s'il les ignore.
_CHAMPS_MUSICAUX = ("intention", "ensemble", "signature", "rythme", "mode",
                    "tonalite", "grille", "forme", "graine")
# Champs sur lesquels porte la recherche plein-texte.
_CHAMPS_RECHERCHE = ("nom", "intention", "ensemble", "mode", "signature",
                     "tonalite", "rythme")


# ─────────────────────────────────── OUTILS ────────────────────────────────────


def _sans_accents(s: str) -> str:
    """Minuscule + suppression des accents (recherche insensible casse/accents)."""
    nfkd = unicodedata.normalize("NFKD", s or "")
    return "".join(c for c in nfkd if not unicodedata.combining(c)).lower()


def _sha256_fichier(path: Path) -> Optional[str]:
    """SHA256 d'un fichier réel, ou None s'il est absent (jamais inventé)."""
    try:
        return hashlib.sha256(path.read_bytes()).hexdigest()
    except OSError:
        return None


def _date_iso_fichier(path: Path) -> Optional[str]:
    """Date de modification (ISO, à la seconde) d'un fichier réel, sinon None."""
    try:
        return datetime.fromtimestamp(path.stat().st_mtime).isoformat(timespec="seconds")
    except OSError:
        return None


def _duree_master(master: Path, metadata: Optional[Dict]) -> Optional[float]:
    """Durée réelle du master : métadonnée si présente, sinon lecture du WAV."""
    if metadata and isinstance(metadata.get("duration_s"), (int, float)):
        return round(float(metadata["duration_s"]), 2)
    try:
        import soundfile as sf  # dépendance déjà présente (rendu/web), pas le socle
        info = sf.info(str(master))
        return round(info.frames / info.samplerate, 2)
    except Exception:  # noqa: BLE001 — fichier illisible : durée inconnue, déclarée None
        return None


def _charger_json(path: Path) -> Optional[Union[Dict, List]]:
    try:
        return json.loads(Path(path).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None


def _charger_catalogue(catalogue_path: Path) -> Dict[str, Dict]:
    """Lit le catalogue (liste d'entrées) et l'indexe par `nom`. {} si absent."""
    data = _charger_json(catalogue_path)
    entrees = data.get("entrees") if isinstance(data, dict) else data
    if not isinstance(entrees, list):
        return {}
    par_nom: Dict[str, Dict] = {}
    for e in entrees:
        if isinstance(e, dict) and e.get("nom"):
            par_nom[e["nom"]] = e
    return par_nom


def _entree_vide(nom: str) -> Dict:
    """Squelette d'entrée : tous les faits inconnus à null (jamais devinés)."""
    return {
        "nom": nom,
        "intention": None,
        "date_iso": None,
        "ensemble": None,
        "signature": None,
        "rythme": None,
        "mode": None,
        "tonalite": None,
        "grille": None,
        # Brique 6.2.1 — faits STRUCTURELS additifs (null par défaut, jamais devinés).
        # `forme` (ex. « ABA' ») n'est connu qu'au niveau structure ; `graine` est la
        # graine algorithmique réelle de la composition. Absents -> restent null.
        "forme": None,
        "graine": None,
        "duree_s": None,
        "sha256_compose": None,
        "sha256_interprete": None,
        "a_pdf": False,
        "chemins": {},
    }


def _trier(entrees: List[Dict], tri: str) -> List[Dict]:
    """Tri STABLE et déterministe. « date » -> date décroissante puis nom ; « nom »
    -> nom croissant. Les dates inconnues (None) passent en dernier."""
    if tri == "nom":
        return sorted(entrees, key=lambda e: e.get("nom") or "")
    # défaut : date décroissante, puis nom croissant (clé composite déterministe).
    return sorted(
        entrees,
        key=lambda e: ((e.get("date_iso") or ""), _inverse_nom(e.get("nom") or "")),
        reverse=True,
    )


def _inverse_nom(nom: str) -> str:
    """Astuce de tri : permet « date desc PUIS nom asc » avec un seul reverse=True
    en inversant l'ordre lexicographique du nom (complément des points de code)."""
    return "".join(chr(0x10FFFF - ord(c)) for c in nom)


# ─────────────────────────────────── INDEXER ───────────────────────────────────


def _lire_metadata(output_dir: Path, nom: str) -> Optional[Dict]:
    meta = _charger_json(output_dir / f"{nom}_metadata.json")
    return meta if isinstance(meta, dict) else None


def _chemins_pieces(output_dir: Path, nom: str, metadata: Optional[Dict]) -> Dict:
    """Chemins RÉELS associés à une pièce (clé absente si le fichier n'existe pas)."""
    chemins: Dict[str, str] = {}
    master = output_dir / f"{nom}_master.wav"
    if master.is_file():
        chemins["master"] = str(master.resolve())
    pdf = output_dir / f"{nom}_partition.pdf"
    if pdf.is_file():
        chemins["pdf"] = str(pdf.resolve())
    meta_path = output_dir / f"{nom}_metadata.json"
    if meta_path.is_file():
        chemins["metadata"] = str(meta_path.resolve())
    # MIDI réellement rendu (source du master, d'après la métadonnée honnête).
    src = (metadata or {}).get("source", {}).get("source_path") if metadata else None
    if src and Path(src).is_file():
        chemins["midi_interprete"] = str(Path(src).resolve())
    return chemins


def _construire_entree_disque(
    output_dir: Path, nom: str, intentions: Dict[str, str], existant: Dict
) -> Dict:
    """Construit/rafraîchit l'entrée d'une pièce à partir des FAITS du disque.

    Préserve les faits musicaux déjà connus (`existant`, posés par `enregistrer`),
    rafraîchit les faits dérivés du fichier (durée, pdf, date, sha lisibles). Les
    champs encore inconnus restent null — aucune invention.
    """
    metadata = _lire_metadata(output_dir, nom)
    master = output_dir / f"{nom}_master.wav"

    entree = _entree_vide(nom)
    # 1) Reprend les faits musicaux DÉJÀ connus (catalogue existant), sans inventer.
    for champ in _CHAMPS_MUSICAUX:
        if existant.get(champ) is not None:
            entree[champ] = existant[champ]
    if existant.get("sha256_compose"):
        entree["sha256_compose"] = existant["sha256_compose"]

    # 2) Intention : registre réel sinon valeur déjà connue, sinon None (jamais devinée).
    if entree["intention"] is None:
        entree["intention"] = intentions.get(nom)

    # 3) Faits dérivés du FICHIER (toujours rafraîchis depuis le disque réel).
    entree["duree_s"] = _duree_master(master, metadata)
    entree["a_pdf"] = (output_dir / f"{nom}_partition.pdf").is_file()
    entree["date_iso"] = _date_iso_fichier(master) or existant.get("date_iso")
    entree["chemins"] = _chemins_pieces(output_dir, nom, metadata)

    # 4) SHA de l'interprété : sha du MIDI réellement rendu (source du master).
    src = (metadata or {}).get("source", {}).get("source_path") if metadata else None
    if src and Path(src).is_file():
        entree["sha256_interprete"] = _sha256_fichier(Path(src))
    elif existant.get("sha256_interprete"):
        entree["sha256_interprete"] = existant["sha256_interprete"]

    # 5) SHA du composé : best-effort honnête depuis input/ si la convention
    #    « <base>_interprete » s'applique ; sinon on garde ce qu'on savait (ou None).
    if entree["sha256_compose"] is None and nom.endswith("_interprete"):
        base = nom[: -len("_interprete")]
        midi_compose = INPUT_DIR / f"{base}.mid"
        if midi_compose.is_file():
            entree["sha256_compose"] = _sha256_fichier(midi_compose)
            entree["chemins"]["midi_compose"] = str(midi_compose.resolve())
    return entree


def indexer(
    output_dir: Union[str, Path] = OUTPUT_DIR,
    catalogue_path: Union[str, Path] = CATALOGUE_PATH,
    intentions_path: Union[str, Path] = INTENTIONS_PATH,
    ecrire: bool = True,
) -> List[Dict]:
    """SCANNE output/*_master.wav et construit/rafraîchit le catalogue (faits réels).

    Croise chaque master avec sa métadonnée (`<nom>_metadata.json`) et le registre
    d'intentions, en PRÉSERVANT les faits musicaux déjà enregistrés. Aucune
    invention : un champ inconnu reste null. Écrit le catalogue (si `ecrire`) et
    retourne la liste triée (date décroissante puis nom).
    """
    output_dir = Path(output_dir)
    catalogue_path = Path(catalogue_path)
    existants = _charger_catalogue(catalogue_path)
    registre = _charger_json(Path(intentions_path))
    intentions: Dict[str, str] = registre if isinstance(registre, dict) else {}

    par_nom: Dict[str, Dict] = {}
    if output_dir.is_dir():
        for master in sorted(output_dir.glob("*_master.wav")):
            nom = master.name[: -len("_master.wav")]
            par_nom[nom] = _construire_entree_disque(
                output_dir, nom, intentions, existants.get(nom, {})
            )

    entrees = _trier(list(par_nom.values()), "date")
    if ecrire:
        _ecrire_catalogue(catalogue_path, entrees)
    return entrees


# ───────────────────────────────── ENREGISTRER ─────────────────────────────────


def _nom_canonique(rapport: Dict) -> str:
    """Clé canonique = nom de base du master ; repli sur l'interprété puis `nom`."""
    mp = rapport.get("master_path")
    if mp:
        stem = Path(mp).name
        if stem.endswith("_master.wav"):
            return stem[: -len("_master.wav")]
        return Path(mp).stem
    if rapport.get("interprete_path"):
        return Path(rapport["interprete_path"]).stem
    return rapport.get("nom") or "sans_nom"


def enregistrer(
    rapport: Dict, catalogue_path: Union[str, Path] = CATALOGUE_PATH
) -> Dict:
    """Ajoute/MAJ une entrée à partir du dict retourné par `maestro.executer`.

    Idempotent (clé = nom canonique du master) : deux appels avec le même rapport
    laissent UNE seule entrée. Ne lit que des FAITS du rapport et du disque ; aucun
    champ deviné. Retourne l'entrée écrite.
    """
    catalogue_path = Path(catalogue_path)
    par_nom = _charger_catalogue(catalogue_path)

    nom = _nom_canonique(rapport)
    tc = rapport.get("traduction") or {}
    ancienne = par_nom.get(nom, {})

    entree = _entree_vide(nom)
    entree["intention"] = rapport.get("intention") or tc.get("intention")
    entree["ensemble"] = rapport.get("ensemble_nom") or tc.get("ensemble_nom")
    entree["signature"] = rapport.get("signature_str") or tc.get("signature_str")
    entree["rythme"] = rapport.get("rythme") if rapport.get("rythme") is not None else tc.get("rythme")
    entree["mode"] = tc.get("mode")
    entree["tonalite"] = tc.get("tonalite")
    entree["grille"] = rapport.get("grille_noms") or tc.get("grille_noms")
    # Faits structurels additifs (6.2.1) : repris du rapport s'ils existent, sinon null.
    entree["forme"] = rapport.get("forme") if rapport.get("forme") is not None else tc.get("forme")
    entree["graine"] = rapport.get("graine") if rapport.get("graine") is not None else tc.get("graine")
    entree["sha256_compose"] = rapport.get("composed_sha")
    entree["sha256_interprete"] = rapport.get("interprete_sha")

    # Faits du fichier (si le rendu a produit un master réel).
    master_path = rapport.get("master_path")
    master = Path(master_path) if master_path else None
    metadata = None
    if master and master.is_file():
        meta_path = master.with_name(master.name.replace("_master.wav", "_metadata.json"))
        metadata = _charger_json(meta_path) if meta_path.is_file() else None
        entree["duree_s"] = _duree_master(master, metadata if isinstance(metadata, dict) else None)
        entree["date_iso"] = _date_iso_fichier(master)
    # Date : à défaut de master, on préserve une date déjà connue (jamais inventée).
    if entree["date_iso"] is None:
        entree["date_iso"] = ancienne.get("date_iso")

    pdf_path = rapport.get("pdf_path")
    entree["a_pdf"] = bool(pdf_path and Path(pdf_path).is_file())

    chemins: Dict[str, str] = {}
    for cle, val in (("master", master_path), ("pdf", pdf_path),
                     ("midi_compose", rapport.get("composed_path")),
                     ("midi_interprete", rapport.get("interprete_path"))):
        if val and Path(val).is_file():
            chemins[cle] = str(Path(val).resolve())
    entree["chemins"] = chemins

    par_nom[nom] = entree  # idempotent : remplace l'entrée de même clé
    _ecrire_catalogue(catalogue_path, _trier(list(par_nom.values()), "date"))
    return entree


# ──────────────────────────── RECHERCHE / LISTE ───────────────────────────────


def lister(
    tri: str = "date", catalogue_path: Union[str, Path] = CATALOGUE_PATH
) -> List[Dict]:
    """Tout le catalogue, trié (« date » décroissante par défaut, ou « nom »)."""
    par_nom = _charger_catalogue(Path(catalogue_path))
    return _trier(list(par_nom.values()), tri)


def _texte_recherche(entree: Dict) -> str:
    """Concatène les champs cherchables d'une entrée (normalisés sans accents)."""
    morceaux: List[str] = []
    for champ in _CHAMPS_RECHERCHE:
        val = entree.get(champ)
        if val:
            morceaux.append(str(val))
    grille = entree.get("grille")
    if grille:
        morceaux.append(" ".join(str(x) for x in grille))
    return _sans_accents(" ".join(morceaux))


def rechercher(
    requete: str, catalogue_path: Union[str, Path] = CATALOGUE_PATH
) -> List[Dict]:
    """Filtre le catalogue par mots-clés (insensible casse/accents), tri déterministe.

    Sémantique ET : chaque mot de la requête doit apparaître dans le texte
    cherchable (intention, ensemble, mode, signature, tonalité, rythme, nom,
    grille). Une requête vide -> tout le catalogue (équivalent `lister`).
    """
    mots = _sans_accents(requete or "").split()
    entrees = lister("date", catalogue_path)
    if not mots:
        return entrees
    resultats = []
    for e in entrees:
        texte = _texte_recherche(e)
        if all(mot in texte for mot in mots):
            resultats.append(e)
    return resultats


# ─────────────────────────────────── ÉCRITURE ──────────────────────────────────


def _ecrire_catalogue(catalogue_path: Path, entrees: List[Dict]) -> None:
    """Écrit le catalogue (liste d'entrées triée) en JSON lisible et stable."""
    catalogue_path = Path(catalogue_path)
    catalogue_path.parent.mkdir(parents=True, exist_ok=True)
    catalogue_path.write_text(
        json.dumps(entrees, ensure_ascii=False, indent=2), encoding="utf-8"
    )
