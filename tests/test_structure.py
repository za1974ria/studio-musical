"""test_structure.py — Brique 6.1 : forme ternaire A-B-A' (assemblage deterministe).

Prouve : determinisme au hash ; plan d'une section == 6.0 (bit-identique) ; A' reprend
A (retour thematique mesure) ; B contraste avec A (mesure) ; sections enchainees sans
trou (continuite temporelle, epsilon documente) ; 0 faute harmonique sur la piece
assemblee ; piece reellement jouable (render -> signal).
"""

import hashlib
from pathlib import Path

import pretty_midi

from studio import audio_verite, composition, studio
from studio.skills import compositeur

EPS = 1e-3  # tolerance temporelle (arrondi tick MIDI a l'ecriture)

GRILLE_A = list(compositeur.GRILLE_RE_MINEUR)
GRILLE_B = [  # contraste : fa majeur (relatif), accords distincts de A
    ("F", frozenset({5, 9, 0})),
    ("C", frozenset({0, 4, 7})),
    ("Bb", frozenset({10, 2, 5})),
    ("F", frozenset({5, 9, 0})),
]
MES_A, MES_B, GRAINE = 8, 8, 7
TEMPO = 92.0
SIG = (4, 4)


def _plan():
    return composition.plan_ternaire(GRILLE_A, GRILLE_B, MES_A, MES_B, GRAINE)


def _sha(midi: pretty_midi.PrettyMIDI, tmp_path: Path, name: str) -> str:
    p = tmp_path / name
    midi.write(str(p))
    return hashlib.sha256(p.read_bytes()).hexdigest()


def _pitches_fenetre(midi, t0, t1, nom_inst):
    """Sequence de pitches d'un pupitre dans [t0, t1), triee par (onset, pitch)."""
    for inst in midi.instruments:
        if inst.name == nom_inst:
            notes = [n for n in inst.notes if t0 - EPS <= n.start < t1 - EPS]
            return [n.pitch for n in sorted(notes, key=lambda n: (n.start, n.pitch))]
    raise AssertionError(f"instrument {nom_inst!r} absent")


def test_structure_determinisme(tmp_path):
    """Meme plan -> PrettyMIDI serialise identique au hash (2 runs)."""
    m1 = composition.composer_structure(_plan(), tempo=TEMPO)
    m2 = composition.composer_structure(_plan(), tempo=TEMPO)
    assert _sha(m1, tmp_path, "s1.mid") == _sha(m2, tmp_path, "s2.mid")


def test_section_unique_egale_6_0(tmp_path):
    """Un plan d'UNE section == composer() 6.0 (bit-identique : meme .mid au hash)."""
    sec = [composition.Section("A", GRILLE_A, MES_A, GRAINE)]
    composition.composer_structure(sec, tonalite="ré mineur", tempo=TEMPO, sortie=tmp_path / "s.mid")
    sha_61 = hashlib.sha256((tmp_path / "s.mid").read_bytes()).hexdigest()

    composition.composer(tonalite="ré mineur", graine=GRAINE, nb_mesures=MES_A, tempo=TEMPO,
                         grille_accords=GRILLE_A, sortie=tmp_path / "c60.mid")
    sha_60 = hashlib.sha256((tmp_path / "c60.mid").read_bytes()).hexdigest()

    assert sha_61 == sha_60, "section unique 6.1 != 6.0 (neutralite cassee)"


def test_forme_ABA_retour():
    """A' reprend A : la sequence de pitches de la melodie en A' == celle de A."""
    midi = composition.composer_structure(_plan(), tempo=TEMPO)
    durA = composition.duree_section_s(MES_A, TEMPO, SIG)
    durB = composition.duree_section_s(MES_B, TEMPO, SIG)
    melo = "Violon I"
    pa = _pitches_fenetre(midi, 0.0, durA, melo)
    pap = _pitches_fenetre(midi, durA + durB, durA + durB + durA, melo)
    assert pa == pap, "A' ne reprend pas A (retour thematique absent)"
    assert len(pa) > 0


def test_forme_B_contraste():
    """B differe de A : sequence de pitches de la melodie distincte (contraste reel)."""
    midi = composition.composer_structure(_plan(), tempo=TEMPO)
    durA = composition.duree_section_s(MES_A, TEMPO, SIG)
    durB = composition.duree_section_s(MES_B, TEMPO, SIG)
    melo = "Violon I"
    pa = _pitches_fenetre(midi, 0.0, durA, melo)
    pb = _pitches_fenetre(midi, durA, durA + durB, melo)
    assert pb != pa, "B identique a A (aucun contraste)"


def test_sections_enchainees_sans_trou():
    """B commence ou finit A, A' commence ou finit B (continuite, tolerance EPS)."""
    midi = composition.composer_structure(_plan(), tempo=TEMPO)
    durA = composition.duree_section_s(MES_A, TEMPO, SIG)
    durB = composition.duree_section_s(MES_B, TEMPO, SIG)
    toutes = [n for inst in midi.instruments for n in inst.notes]

    for frontiere in (durA, durA + durB):
        fin_avant = max(n.end for n in toutes if n.start < frontiere - EPS)
        debut_apres = min(n.start for n in toutes if n.start >= frontiere - EPS)
        assert abs(fin_avant - frontiere) <= EPS, f"trou avant {frontiere}: fin={fin_avant}"
        assert abs(debut_apres - frontiere) <= EPS, f"trou apres {frontiere}: debut={debut_apres}"


def test_structure_harmonie_0_faute(tmp_path):
    """0 faute harmonique sur la piece assemblee (chaque note dans l'accord de sa mesure)."""
    p = tmp_path / "aba.mid"
    composition.composer_structure(_plan(), tempo=TEMPO, sortie=p)
    grille = composition.grille_assemblee(_plan(), SIG)
    total, fautes, details = compositeur.verifier_harmonie(p, grille)
    assert total > 0
    assert fautes == 0, f"{fautes} faute(s):\n  " + "\n  ".join(details[:5])


def test_structure_rendable(tmp_path):
    """composer_structure -> render() -> master.wav est du signal (rms > -50 dBFS)."""
    p = tmp_path / "aba.mid"
    composition.composer_structure(_plan(), tempo=TEMPO, sortie=p)
    r = studio.render(p, basename="aba", out_dir=tmp_path)
    mes = audio_verite.niveau(r["master_path"])
    assert mes["rms_dbfs"] > -50.0, f"piece structuree silencieuse: {mes['rms_dbfs']:.2f} dBFS"
