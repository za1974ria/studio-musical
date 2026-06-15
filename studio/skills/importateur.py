"""importateur.py — skill IMPORT DE PARTITION (pont MuseScore), opt-in et isolé.

Importe une partition manuscrite exportée de MuseScore (.mxl / .musicxml / .mid /
.midi) et en produit TOUJOURS 3 versions, exactement comme à la main :

  - BRUTE       : la partition telle quelle, jouée via `jouer.jouer`.
  - CORRIGÉE    : passée par le `correcteur` (grille déduite ou fournie).
  - INTERPRÉTÉE : la corrigée passée par le `chef` (0 hauteur changée garantie).

Chaque version est rendue (master.wav + PDF) et le tout est enregistré au
catalogue (`bibliothecaire`) avec l'intention « partition importée (MuseScore) ».

Contrat (voir skills/README.md) :
  - OPT-IN / ISOLÉ : rien dans le socle audio (studio.studio) ne l'importe. Il
    LIT une partition et ÉCRIT de NOUVEAUX fichiers ; le fichier source d'origine
    n'est JAMAIS modifié (vérifié par SHA256 avant/après).
  - HONNÊTE : aucune donnée fabriquée. L'inspection (notes, mesures, tessiture,
    instrument) est LUE du fichier réel ; la conversion MusicXML->MIDI est
    DÉCLARÉE ; le rapport de correction liste chaque note déplacée ; la garantie
    « 0 hauteur changée » vient du chef qui RELIT le fichier produit. Tout échec
    d'étape est DÉCLARÉ (exception réelle), jamais masqué en faux succès.
  - DÉTERMINISTE : même source + même grille => mêmes MIDI => mêmes masters.
  - RÉTRO-COMPATIBLE : réutilise jouer/correcteur/chef/bibliothecaire sans les
    modifier ; n'ajoute aucune dépendance au socle.
  - INSTRUMENTAL PUR : on ne déplace que des hauteurs (correcteur) et on ne règle
    que vélocité/durée (chef) ; aucune voix ajoutée.
"""

from __future__ import annotations

import hashlib
import shutil
import sys
from pathlib import Path
from typing import Dict, List, Optional, Sequence, Union

import pretty_midi
import soundfile as sf

# Le point d'entrée `jouer.py` vit à la racine du dépôt : on le rend importable.
REPO_ROOT = Path(__file__).resolve().parent.parent.parent
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

import jouer  # noqa: E402  (rendu master.wav + gravure PDF, point d'entrée existant)

from studio import regisseur  # noqa: E402
from studio.skills import bibliothecaire, chef, correcteur  # noqa: E402

INPUT_DIR = REPO_ROOT / "input"
OUTPUT_DIR = REPO_ROOT / "output"

# Formats acceptés (exactement ceux du cahier des charges). Tout le reste : rejet.
SUFFIXES_XML = {".mxl", ".musicxml"}
SUFFIXES_MIDI = {".mid", ".midi"}
SUFFIXES_OK = SUFFIXES_XML | SUFFIXES_MIDI

INTENTION_IMPORT = "partition importée (MuseScore)"

# Noms français des notes, pour une tessiture lisible (60 -> « Do4 »).
_PC_FR = {0: "Do", 1: "Do#", 2: "Ré", 3: "Mib", 4: "Mi", 5: "Fa",
          6: "Fa#", 7: "Sol", 8: "Lab", 9: "La", 10: "Sib", 11: "Si"}


def _nom_note_fr(pitch: int) -> str:
    return f"{_PC_FR[pitch % 12]}{pitch // 12 - 1}"


def _sha256(path: Path) -> str:
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def _duree_wav(path: Path) -> float:
    """Durée RÉELLE lue dans l'entête WAV (jamais estimée). Lève si illisible."""
    info = sf.info(str(path))
    return round(info.frames / info.samplerate, 2)


def _convertir_xml_en_midi(src: Path, dest: Path) -> None:
    """MusicXML -> MIDI via music21 (le MÊME chemin que `regisseur` en interne).

    Écrit `dest`. Lève ValueError si la partition est illisible / non convertible.
    """
    from music21 import converter

    try:
        score = converter.parse(str(src))
    except Exception as exc:  # noqa: BLE001
        raise ValueError(f"MusicXML illisible : {src} ({exc!r})") from exc
    dest.parent.mkdir(parents=True, exist_ok=True)
    try:
        score.write("midi", fp=str(dest))
    except Exception as exc:  # noqa: BLE001
        raise ValueError(f"Conversion MusicXML->MIDI impossible : {src} ({exc!r})") from exc


def _inspecter(source: Path) -> Dict:
    """Inspection HONNÊTE lue du fichier réel : notes, mesures, tessiture, instrument."""
    partition = regisseur.parse(source)
    pm = partition.midi
    pitches = [n.pitch for inst in pm.instruments for n in inst.notes]
    instruments = [
        {
            "nom": v.name,
            "programme_gm": v.program,
            "instrument_gm": pretty_midi.program_to_instrument_name(v.program),
            "is_drum": v.is_drum,
            "notes": v.note_count,
        }
        for v in partition.voices
    ]
    tessiture = None
    if pitches:
        tessiture = {
            "grave": {"midi": min(pitches), "nom": _nom_note_fr(min(pitches))},
            "aigu": {"midi": max(pitches), "nom": _nom_note_fr(max(pitches))},
        }
    return {
        "format": partition.source_format,
        "voix": partition.n_voices,
        "notes": partition.total_notes(),
        "mesures": int(len(pm.get_downbeats())),
        "duree_parsee_s": round(partition.duration_s, 2),
        "tessiture": tessiture,
        "instruments": instruments,
    }


def _jouer(source: Path) -> Dict:
    """Joue une partition via `jouer.jouer` et VÉRIFIE les fichiers produits.

    Retourne {nom, wav, pdf, duree_s}. Lève RuntimeError si jouer échoue (code
    != 0) ou si le master / PDF attendu n'est pas réellement présent sur disque.
    """
    code = jouer.jouer(str(source))
    if code != 0:
        raise RuntimeError(
            f"Rendu refusé pour « {source} » : jouer.jouer a renvoyé le code {code} "
            f"(source invalide/malformée ou échec de rendu — voir le journal)."
        )
    base = source.stem
    wav = OUTPUT_DIR / f"{base}_master.wav"
    pdf = OUTPUT_DIR / f"{base}_partition.pdf"
    if not (wav.is_file() and wav.stat().st_size > 0):
        raise RuntimeError(f"Master WAV attendu absent ou vide : {wav}")
    if not (pdf.is_file() and pdf.stat().st_size > 0):
        raise RuntimeError(f"PDF de partition attendu absent ou vide : {pdf}")
    return {"nom": base, "wav": str(wav.resolve()), "pdf": str(pdf.resolve()),
            "duree_s": _duree_wav(wav)}


def _resoudre_grille(grille):
    """Normalise l'argument `grille` en liste d'accords correcteur, ou None.

    Accepte : None / "" (=> déduite), une chaîne « Em C C », ou une séquence de
    noms. Lève ValueError si la grille fournie est illisible (déclaré, pas deviné).
    """
    if grille is None:
        return None
    if isinstance(grille, str):
        noms = grille.split()
    elif isinstance(grille, (list, tuple)):
        noms = [str(x) for x in grille]
    else:
        raise ValueError(f"grille de type non supporté : {type(grille)!r}")
    if not noms:
        return None
    return correcteur.parser_grille(noms)


def importer(
    chemin_source: Union[str, Path],
    nom: str,
    grille: Optional[Union[str, Sequence[str]]] = None,
) -> Dict:
    """Importe une partition (.mxl/.musicxml/.mid/.midi) et produit 3 versions.

    Étapes : valide le format -> (si XML) convertit en MIDI (déclaré) -> joue la
    version BRUTE -> CORRIGE (grille déduite si None) et joue -> INTERPRÈTE
    (0 hauteur changée) et joue -> enregistre au catalogue. Retourne un rapport
    dict honnête. Le fichier source d'origine n'est JAMAIS modifié.

    Lève ValueError (format/grille invalides) ou RuntimeError (échec d'étape).
    """
    src = Path(chemin_source)
    if not src.is_file():
        raise ValueError(f"fichier source introuvable : {src}")
    if src.stat().st_size == 0:
        raise ValueError(f"fichier source vide : {src}")

    suffix = src.suffix.lower()
    if suffix not in SUFFIXES_OK:
        raise ValueError(
            f"format non supporté : {suffix!r} — acceptés : "
            f"{', '.join(sorted(SUFFIXES_OK))} (exporté de MuseScore)."
        )

    nom = (nom or "").strip()
    if not nom:
        raise ValueError("nom de pièce vide — fournissez un nom (lettres, chiffres, - _).")

    grille_objets = _resoudre_grille(grille)  # ValueError si illisible

    INPUT_DIR.mkdir(parents=True, exist_ok=True)
    OUTPUT_DIR.mkdir(parents=True, exist_ok=True)

    # Garde-fou : SHA256 du source AVANT tout traitement (preuve de non-modification).
    sha_source_avant = _sha256(src)

    # ── Inspection honnête, lue du fichier réel ──────────────────────────────
    inspection = _inspecter(src)

    est_xml = suffix in SUFFIXES_XML
    conversion: Optional[Dict] = None

    # ── Fichier jouable « brut » nommé d'après <nom> (sortie => <nom>_master.wav)
    # On ne modifie jamais l'original : on travaille sur une copie si nécessaire.
    if src.stem == nom:
        brute_source = src
    else:
        brute_source = INPUT_DIR / f"{nom}{suffix}"
        if brute_source.resolve() != src.resolve():
            shutil.copyfile(src, brute_source)

    # ── MIDI de base pour correcteur/chef (toujours input/<nom>.mid) ─────────
    midi_base = INPUT_DIR / f"{nom}.mid"
    if est_xml:
        _convertir_xml_en_midi(src, midi_base)
        conversion = {
            "effectuee": True,
            "de": "MusicXML",
            "vers": str(midi_base.resolve()),
            "outil": "music21 (score.write('midi')) — même chemin que regisseur",
        }
    else:
        # MIDI : le « midi de base » est une copie nommée <nom>.mid (original intact).
        if midi_base.resolve() != src.resolve():
            shutil.copyfile(src, midi_base)
        conversion = {"effectuee": False, "raison": "source déjà au format MIDI"}

    # ── 1) VERSION BRUTE ─────────────────────────────────────────────────────
    brute = _jouer(brute_source)

    # ── 2) VERSION CORRIGÉE ──────────────────────────────────────────────────
    corrige_midi = INPUT_DIR / f"{nom}_corrige.mid"
    rapport_corr = correcteur.corriger(
        midi_base, grille_accords=grille_objets, sortie=corrige_midi
    )
    corrigee = _jouer(corrige_midi)
    corrigee.update({
        "source_grille": rapport_corr["source_grille"],
        "grille_noms": rapport_corr["grille_noms"],
        "n_corrigees": rapport_corr["n_corrigees"],
        "n_notes": rapport_corr["n_notes"],
        "deja_juste": rapport_corr["deja_juste"],
        "fautes_apres": rapport_corr["fautes_apres"],
        "corrections": rapport_corr["corrections"],
    })

    # ── 3) VERSION INTERPRÉTÉE (0 hauteur changée garantie par le chef) ──────
    interprete_midi = INPUT_DIR / f"{nom}_interprete.mid"
    rapport_chef = chef.interpreter(
        corrige_midi, grille_accords=grille_objets, sortie=interprete_midi
    )
    if rapport_chef["n_pitch_changes"] != 0:  # le chef lève déjà, double garde-fou
        raise RuntimeError(
            f"INTERPRÉTATION REFUSÉE — {rapport_chef['n_pitch_changes']} hauteur(s) changée(s)."
        )
    interpretee = _jouer(interprete_midi)
    interpretee.update({
        "n_pitch_changes": rapport_chef["n_pitch_changes"],
        "velocites_origine": rapport_chef["velocites_origine"],
        "velocites_interprete": rapport_chef["velocites_interprete"],
        "articulations": rapport_chef["articulations"],
        "n_respirations": len(rapport_chef["respirations"]),
    })

    # ── 4) CATALOGUE — enregistre la pièce (interprétée = version finale) ────
    rapport_catalogue = {
        "intention": INTENTION_IMPORT,
        "master_path": interpretee["wav"],
        "pdf_path": interpretee["pdf"],
        "composed_path": str(corrige_midi.resolve()),
        "interprete_path": str(interprete_midi.resolve()),
        "grille_noms": rapport_corr["grille_noms"],
        "ensemble_nom": (inspection["instruments"][0]["instrument_gm"]
                         if inspection["instruments"] else None),
        "interprete_sha": rapport_chef["sha256_interprete"],
    }
    entree = bibliothecaire.enregistrer(rapport_catalogue)
    # Réindexe le disque : les 3 masters (brut/corrigé/interprété) apparaissent.
    try:
        bibliothecaire.indexer()
    except Exception:  # noqa: BLE001 — l'index ne doit pas faire échouer l'import
        pass

    # Garde-fou de sortie : le fichier source d'origine est INTACT.
    sha_source_apres = _sha256(src)
    source_intacte = sha_source_avant == sha_source_apres
    if not source_intacte:
        raise RuntimeError(
            f"ANOMALIE — le fichier source a été modifié (sha {sha_source_avant} "
            f"-> {sha_source_apres}). L'import ne doit JAMAIS toucher l'original."
        )

    return {
        "nom": nom,
        "intention": INTENTION_IMPORT,
        "source": {
            "chemin": str(src.resolve()),
            "format": "musicxml" if est_xml else "midi",
            "sha256": sha_source_avant,
            "intacte": source_intacte,
        },
        "conversion": conversion,
        "inspection": inspection,
        "grille": {
            "source": rapport_corr["source_grille"],
            "noms": rapport_corr["grille_noms"],
            "fournie": grille_objets is not None,
        },
        "versions": {
            "brute": brute,
            "corrigee": corrigee,
            "interpretee": interpretee,
        },
        "catalogue": {
            "nom": entree["nom"],
            "intention": entree["intention"],
            "grille": entree.get("grille"),
            "a_pdf": entree.get("a_pdf"),
        },
    }
