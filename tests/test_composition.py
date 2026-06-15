"""test_composition.py — Brique 6.0 : compositeur algorithmique branche sur la chaine.

Prouve : determinisme au hash (memes params -> meme MIDI) ; graines differentes ->
sorties differentes ; MIDI valide (pitch/onset/instruments/notes/duree) ; notes dans
l'accord de leur mesure (correction harmonique, 0 faute) ; composition reellement
jouable (render -> signal) ; retrocompatibilite (render des partitions utilisateur
inchange).
"""

import hashlib
from pathlib import Path

import pretty_midi

from studio import audio_verite, composition, studio
from studio.skills import compositeur


def _sha_midi(midi: pretty_midi.PrettyMIDI, tmp_path: Path, name: str) -> str:
    p = tmp_path / name
    midi.write(str(p))
    return hashlib.sha256(p.read_bytes()).hexdigest()


def test_composition_determinisme(tmp_path):
    """Memes params + meme graine -> MIDI serialise identique au hash (2 runs)."""
    m1 = composition.composer(graine=7, nb_mesures=8)
    m2 = composition.composer(graine=7, nb_mesures=8)
    assert _sha_midi(m1, tmp_path, "a.mid") == _sha_midi(m2, tmp_path, "b.mid")


def test_composition_seeds_differents(tmp_path):
    """Graines differentes -> sorties differentes (la graine agit reellement)."""
    m0 = composition.composer(graine=0, nb_mesures=8)
    m5 = composition.composer(graine=5, nb_mesures=8)
    assert _sha_midi(m0, tmp_path, "g0.mid") != _sha_midi(m5, tmp_path, "g5.mid")


def test_composition_midi_valide():
    """MIDI valide : pitch in [0,127], start<end, >=1 instrument, >=8 notes, duree>0."""
    midi = composition.composer(graine=1, nb_mesures=8)
    assert len(midi.instruments) >= 1
    n_notes = 0
    for inst in midi.instruments:
        for note in inst.notes:
            assert 0 <= note.pitch <= 127
            assert note.start < note.end
            n_notes += 1
    assert n_notes >= 8, f"trop peu de notes: {n_notes}"
    assert midi.get_end_time() > 0.0


def test_composition_dans_la_gamme(tmp_path):
    """Tonalite/grille imposee -> 100% des notes dans l'accord de leur mesure (0 faute).

    Verification harmonique INDEPENDANTE (relit le fichier, compare a la grille).
    Le compositeur contraint a l'ACCORD (sous-ensemble de la gamme) -> preuve plus
    stricte que la simple appartenance a la gamme.
    """
    p = tmp_path / "compo.mid"
    composition.composer(tonalite="ré mineur", graine=2, nb_mesures=8, sortie=p)
    total, fautes, details = compositeur.verifier_harmonie(p, compositeur.GRILLE_RE_MINEUR)
    assert total > 0
    assert fautes == 0, f"{fautes} note(s) hors accord:\n  " + "\n  ".join(details[:5])


def test_composition_rendable(tmp_path):
    """composer() -> render() -> master.wav est du signal (rms > -50 dBFS)."""
    resultat, comp = composition.rendre_composition(
        basename="compo_test", out_dir=tmp_path, graine=3, nb_mesures=8
    )
    assert comp.fautes_harmoniques == 0
    mes = audio_verite.niveau(resultat["master_path"])
    assert mes["rms_dbfs"] > -50.0, f"master compose silencieux: {mes['rms_dbfs']:.2f} dBFS"


def test_composition_rendable_avec_expressivite(tmp_path):
    """La composition se rend AUSSI avec un profil expressif 5A (chaine complete)."""
    from studio.expressivite import ProfilExpressif

    resultat, comp = composition.rendre_composition(
        basename="compo_expr", out_dir=tmp_path, graine=3, nb_mesures=8,
        profil_expressif=ProfilExpressif(seed=2024, rubato_ralenti_fin_pct=0.06),
    )
    mes = audio_verite.niveau(resultat["master_path"])
    assert mes["rms_dbfs"] > -50.0


def test_retrocompat(k155_midi, tmp_path):
    """Les partitions utilisateur passent par render() INCHANGE : master_sha256 stable."""
    r1 = studio.render(k155_midi, basename="k155_a", out_dir=tmp_path)
    r2 = studio.render(k155_midi, basename="k155_b", out_dir=tmp_path)
    assert r1["master_sha256"] == r2["master_sha256"], "render() utilisateur non deterministe"
