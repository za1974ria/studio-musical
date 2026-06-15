"""maestro : la chaîne complète (intention -> pièce jouée) en une commande.

Vérifie que l'orchestrateur enchaîne traducteur -> compositeur -> correcteur ->
chef -> rendu, que la version finale est juste (0 faute, vérif indépendante),
que le chef n'altère aucune hauteur, et que tout est déterministe au SHA256.
"""

import bisect
import hashlib
import importlib.util
from pathlib import Path

import pretty_midi
import pytest

from studio import regisseur
from studio.skills import compositeur

# Charge tools/maestro.py (hors package) par chemin.
_MAESTRO_PATH = Path(__file__).resolve().parent.parent / "tools" / "maestro.py"
_spec = importlib.util.spec_from_file_location("maestro", _MAESTRO_PATH)
maestro = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(maestro)

INTENTION = "mélancolique, lent, tension qui monte puis se résout"


def _sha256(path) -> str:
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def _pitches(path):
    pm = pretty_midi.PrettyMIDI(str(path))
    return [n.pitch for inst in pm.instruments for n in inst.notes]


def _verif_independante(midi_path, grille) -> int:
    """Vérif harmonique indépendante (frontières via tempo réel encodé)."""
    pm = pretty_midi.PrettyMIDI(str(midi_path))
    _, tempi = pm.get_tempo_changes()
    mesure_s = compositeur.BEATS_PAR_MESURE * 60.0 / float(tempi[0])
    n_mes = len(pm.get_downbeats())
    frontieres = [m * mesure_s for m in range(n_mes + 1)]
    fautes = 0
    for inst in pm.instruments:
        for note in inst.notes:
            m = bisect.bisect_right(frontieres, note.start + 1e-3) - 1
            _, pcs = grille[m % len(grille)]
            if (note.pitch % 12) not in pcs:
                fautes += 1
    return fautes


def _nettoyer(nom):
    """Supprime les artefacts produits dans input/ et output/ pour ce nom."""
    inp = compositeur.DEFAULT_INPUT
    out = _MAESTRO_PATH.parent.parent / "output"
    for p in list(inp.glob(f"{nom}*")) + list(out.glob(f"{nom}*")):
        p.unlink(missing_ok=True)


def test_chaine_complete_produit_audio_et_pdf():
    nom = "test_maestro_chaine"
    try:
        res = maestro.executer(INTENTION, nom, rendu=True, afficher=False)
        composed = Path(res["composed_path"])
        interprete = Path(res["interprete_path"])
        master = Path(res["master_path"])
        pdf = Path(res["pdf_path"])
        # tous les artefacts de la chaîne existent
        assert composed.is_file() and composed.stat().st_size > 0
        assert interprete.is_file() and interprete.stat().st_size > 0
        # master.wav non vide et lisible (durée > 0)
        assert master.is_file() and master.stat().st_size > 0
        info = __import__("soundfile").info(str(master))
        assert info.frames / info.samplerate > 0
        # PDF valide (entête %PDF)
        assert pdf.is_file() and pdf.stat().st_size > 0
        with pdf.open("rb") as fh:
            assert fh.read(5).startswith(b"%PDF")
        # l'interprété reste jouable/parseable
        partition = regisseur.parse(interprete)
        assert partition.n_voices == 4 and partition.total_notes() > 0
    finally:
        _nettoyer(nom)


def test_version_finale_zero_faute():
    nom = "test_maestro_juste"
    try:
        res = maestro.executer(INTENTION, nom, rendu=False, afficher=False)
        grille = res["traduction"]["grille"]
        assert _verif_independante(res["interprete_path"], grille) == 0
    finally:
        _nettoyer(nom)


def test_chef_zero_hauteur_changee():
    nom = "test_maestro_pitch"
    try:
        res = maestro.executer(INTENTION, nom, rendu=False, afficher=False)
        assert res["n_pitch_changes"] == 0
        assert _pitches(res["composed_path"]) == _pitches(res["interprete_path"])
    finally:
        _nettoyer(nom)


def test_determinisme_sha256():
    nom = "test_maestro_det"
    try:
        a = maestro.executer(INTENTION, nom, rendu=False, afficher=False)
        sha_comp_a, sha_itp_a = a["composed_sha"], a["interprete_sha"]
        b = maestro.executer(INTENTION, nom, rendu=False, afficher=False)
        # mêmes SHA256 sur le composé ET l'interprété
        assert a["composed_sha"] == b["composed_sha"] == sha_comp_a
        assert a["interprete_sha"] == b["interprete_sha"] == sha_itp_a
        # cohérence avec les fichiers réels
        assert _sha256(b["composed_path"]) == sha_comp_a
        assert _sha256(b["interprete_path"]) == sha_itp_a
    finally:
        _nettoyer(nom)
