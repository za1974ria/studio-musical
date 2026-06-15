"""test_variation.py — Brique 6.2 : variation thematique du retour (A' varie).

Prouve : intensite 0 = reprise exacte 6.1 (bit-identique) ; determinisme au hash ;
la variation AGIT (A' != A) ; mais A' reste un RETOUR (fenetre 0 < d(A',A) < d(B,A)) ;
0 faute harmonique sur la piece variee (transposition d'octave -> accord preserve) ;
pitches valides ; piece variee rendable.
"""

import hashlib
from pathlib import Path

import pretty_midi

from studio import audio_verite, composition, studio
from studio.skills import compositeur

EPS = 1e-3
GRILLE_A = list(compositeur.GRILLE_RE_MINEUR)
GRILLE_B = [
    ("F", frozenset({5, 9, 0})),
    ("C", frozenset({0, 4, 7})),
    ("Bb", frozenset({10, 2, 5})),
    ("F", frozenset({5, 9, 0})),
]
MES_A, MES_B, GRAINE = 8, 8, 7
TEMPO, SIG = 92.0, (4, 4)
INTENSITE, GRAINE_VAR = 0.3, 42
SHA_6_1 = "521bc4dc5a520fd79dde9910db91bdd48d0e16d0957638725a25bb300337887a"


def _plan_exact():
    return composition.plan_ternaire(GRILLE_A, GRILLE_B, MES_A, MES_B, GRAINE)


def _plan_varie():
    return composition.plan_ternaire(
        GRILLE_A, GRILLE_B, MES_A, MES_B, GRAINE,
        intensite_variation=INTENSITE, graine_variation=GRAINE_VAR,
    )


def _sha(midi, tmp_path, name):
    p = tmp_path / name
    midi.write(str(p))
    return hashlib.sha256(p.read_bytes()).hexdigest()


def _melo(midi, t0, t1, nom="Violon I"):
    inst = next(i for i in midi.instruments if i.name == nom)
    ns = [n for n in inst.notes if t0 - EPS <= n.start < t1 - EPS]
    return [n.pitch for n in sorted(ns, key=lambda n: (n.start, n.pitch))]


def _hamming(a, b):
    return sum(1 for x, y in zip(a, b) if x != y) + abs(len(a) - len(b))


def _fenetres(midi):
    durA = composition.duree_section_s(MES_A, TEMPO, SIG)
    durB = composition.duree_section_s(MES_B, TEMPO, SIG)
    A = _melo(midi, 0.0, durA)
    B = _melo(midi, durA, durA + durB)
    Ap = _melo(midi, durA + durB, durA + durB + durA)
    return A, B, Ap


def test_variation_nulle_egale_6_1(tmp_path):
    """intensite_variation=0 -> piece STRICTEMENT identique a la 6.1 (hash 521bc4dc)."""
    m = composition.composer_structure(_plan_exact(), tempo=TEMPO)
    assert _sha(m, tmp_path, "exact.mid") == SHA_6_1


def test_variation_determinisme(tmp_path):
    """Meme intensite + meme graine -> MIDI identique au hash (2 runs)."""
    m1 = composition.composer_structure(_plan_varie(), tempo=TEMPO)
    m2 = composition.composer_structure(_plan_varie(), tempo=TEMPO)
    assert _sha(m1, tmp_path, "v1.mid") == _sha(m2, tmp_path, "v2.mid")


def test_variation_agit():
    """intensite>0 -> A' differe de A (la variation modifie reellement le retour)."""
    A, _, Ap = _fenetres(composition.composer_structure(_plan_varie(), tempo=TEMPO))
    assert _hamming(Ap, A) > 0, "A' identique a A malgre la variation"


def test_variation_reste_proche():
    """FENETRE : 0 < d(A',A) < d(B,A) -> A' reste un RETOUR, pas une nouvelle section."""
    A, B, Ap = _fenetres(composition.composer_structure(_plan_varie(), tempo=TEMPO))
    d_ap = _hamming(Ap, A)
    d_b = _hamming(B, A)
    assert 0 < d_ap < d_b, f"fenetre violee: d(A',A)={d_ap}, d(B,A)={d_b}"


def test_variation_harmonie_0_faute(tmp_path):
    """0 faute harmonique sur la piece variee (octave -> pitch-class -> accord preserves)."""
    p = tmp_path / "varie.mid"
    composition.composer_structure(_plan_varie(), tempo=TEMPO, sortie=p)
    grille = composition.grille_assemblee(_plan_varie(), SIG)
    total, fautes, details = compositeur.verifier_harmonie(p, grille)
    assert total > 0
    assert fautes == 0, f"{fautes} faute(s):\n  " + "\n  ".join(details[:5])


def test_variation_pitch_valide():
    """Toutes les notes restent dans [0,127] apres variation."""
    m = composition.composer_structure(_plan_varie(), tempo=TEMPO)
    for inst in m.instruments:
        for n in inst.notes:
            assert 0 <= n.pitch <= 127


def test_variation_rendable(tmp_path):
    """composer_structure(variee) -> render() -> master.wav est du signal (rms > -50)."""
    p = tmp_path / "varie.mid"
    composition.composer_structure(_plan_varie(), tempo=TEMPO, sortie=p)
    r = studio.render(p, basename="varie", out_dir=tmp_path)
    mes = audio_verite.niveau(r["master_path"])
    assert mes["rms_dbfs"] > -50.0, f"piece variee silencieuse: {mes['rms_dbfs']:.2f} dBFS"
