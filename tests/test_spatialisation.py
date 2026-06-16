"""MIX-1 : spatialisation par voix au sein d'une famille (placement quatuor).

Prouve, chiffres reels a l'appui :
  - un solo (1 voix de sa famille) ne bouge PAS (retrocompat exacte du pan) ;
  - un quatuor cordes recoit 4 pans DISTINCTS ordonnes par registre
    (aigu a gauche -> grave a droite) ;
  - le placement est DETERMINISTE (fonction pure, aucun random) ;
  - la separation est REELLE dans l'audio (correlation L/R nettement < 1).
"""

from pathlib import Path

import numpy as np
import pretty_midi
import pytest
import soundfile as sf

from studio import dispatcher, pupitre, studio
from studio.chef import FAN_PAN, _PAN_TABLE, mix, voice_pans


def _stem(index: int, program: int, pitches):
    """Construit un Stem leger (sans rendu) pour tester voice_pans (fonction pure)."""
    inst = pretty_midi.Instrument(program=program)
    for p in pitches:
        inst.notes.append(pretty_midi.Note(velocity=80, pitch=p, start=0.0, end=1.0))
    piste = dispatcher.Piste(
        index=index,
        pupitre=dispatcher.program_to_pupitre(program, False),
        program=program,
        is_drum=False,
        instrument_name=f"voix{index}",
        instrument=inst,
        note_count=len(pitches),
    )
    return pupitre.Stem(piste=piste, wav_path="", audio=np.zeros(10), sample_rate=44100)


def _quatuor_midi(path: Path) -> Path:
    """Ecrit un quatuor a cordes deterministe : 2 violons (40), alto (41), cello (42)."""
    pm = pretty_midi.PrettyMIDI()
    voix = [
        ("Violon I", 40, [76, 79, 81, 84]),   # aigu
        ("Violon II", 40, [69, 72, 74, 76]),  # medium-aigu
        ("Alto", 41, [60, 64, 67, 69]),       # medium
        ("Violoncelle", 42, [36, 40, 43, 36]),# grave
    ]
    for nm, prog, pitches in voix:
        inst = pretty_midi.Instrument(program=prog, name=nm)
        for k, p in enumerate(pitches):
            inst.notes.append(pretty_midi.Note(velocity=90, pitch=p, start=k * 0.5, end=k * 0.5 + 0.45))
        pm.instruments.append(inst)
    pm.write(str(path))
    return path


# ────────────────────────────────────────────────────────────
def test_solo_inchange():
    """1 voix de sa famille -> pan HISTORIQUE du pupitre, inchange (retrocompat)."""
    # cordes (prog 40) seul -> pan historique -0.40
    pans = voice_pans([_stem(0, 40, [67, 72, 76])])
    assert pans[0] == _PAN_TABLE["cordes"] == -0.40

    # vents (prog 73, flute) seul -> pan historique -0.25, inchange
    pans2 = voice_pans([_stem(0, 73, [72, 74, 76])])
    assert pans2[0] == _PAN_TABLE["vents"] == -0.25

    # une famille a une seule voix N'est PAS etalee meme si d'autres familles existent
    mixte = voice_pans([_stem(0, 40, [76]), _stem(1, 0, [60])])  # cordes solo + piano solo
    assert mixte[0] == _PAN_TABLE["cordes"]      # cordes seul -> inchange
    assert mixte[1] == _PAN_TABLE["claviers"]    # claviers seul -> inchange (0.0)


def test_quatuor_pans_distincts():
    """4 voix cordes -> 4 pans DISTINCTS, ordonnes aigu(gauche) -> grave(droite)."""
    stems = [
        _stem(0, 40, [74, 79, 84]),   # Violon I  (le plus aigu)
        _stem(1, 40, [67, 72, 76]),   # Violon II
        _stem(2, 41, [60, 64, 67]),   # Alto
        _stem(3, 42, [36, 40, 43]),   # Violoncelle (le plus grave)
    ]
    pans = voice_pans(stems)
    vals = [pans[0], pans[1], pans[2], pans[3]]
    # 4 valeurs distinctes
    assert len(set(vals)) == 4, f"pans non distincts: {vals}"
    # etalement regulier sur [-FAN_PAN, +FAN_PAN] (approx flottant)
    assert vals == pytest.approx([-FAN_PAN, -FAN_PAN / 3, FAN_PAN / 3, FAN_PAN])
    assert vals == pytest.approx([-0.6, -0.2, 0.2, 0.6])
    # bornes : extreme aigu pleine gauche, extreme grave pleine droite
    assert vals[0] == pytest.approx(-FAN_PAN) and vals[3] == pytest.approx(FAN_PAN)
    # ordre : aigu a gauche (pan le plus negatif) -> grave a droite (le plus positif)
    assert vals[0] < vals[1] < vals[2] < vals[3]


def test_determinisme():
    """Meme partition -> memes pans (fonction pure) ET meme master au hash."""
    def stems():
        return [
            _stem(0, 40, [74, 79, 84]),
            _stem(1, 40, [67, 72, 76]),
            _stem(2, 41, [60, 64, 67]),
            _stem(3, 42, [36, 40, 43]),
        ]
    assert voice_pans(stems()) == voice_pans(stems())


def test_determinisme_render_hash(tmp_path):
    """Quatuor rendu 2x -> master SHA256 identique (placement deterministe au hash)."""
    src = _quatuor_midi(tmp_path / "quatuor.mid")
    r1 = studio.render(src, basename="q1", out_dir=tmp_path / "a")
    r2 = studio.render(src, basename="q2", out_dir=tmp_path / "b")
    assert r1["master_sha256"] == r2["master_sha256"]


def test_separation_stereo_mesuree(tmp_path):
    """Rendu quatuor : la separation est REELLE -> correlation L/R nettement < 1."""
    src = _quatuor_midi(tmp_path / "quatuor.mid")
    r = studio.render(src, basename="q", out_dir=tmp_path)
    audio, sr = sf.read(r["master_path"], dtype="float64", always_2d=True)
    assert audio.shape[1] == 2, "master non stereo"
    L, R = audio[:, 0], audio[:, 1]
    corr = float(np.corrcoef(L, R)[0, 1])
    # un empilement mono donnerait corr ~ 1.0 ; le placement par voix decorrele.
    assert corr < 0.9, f"pas de largeur stereo reelle (corr L/R={corr:.4f})"


def test_retrocompat_rendu_solo(tmp_path):
    """Un solo (1 voix) : pan = base historique ET rendu deterministe au hash."""
    pm = pretty_midi.PrettyMIDI()
    inst = pretty_midi.Instrument(program=40, name="Violon solo")
    for k in range(6):
        inst.notes.append(pretty_midi.Note(velocity=90, pitch=67 + k, start=k * 0.4, end=k * 0.4 + 0.35))
    pm.instruments.append(inst)
    src = tmp_path / "solo.mid"
    pm.write(str(src))

    # le pan applique est EXACTEMENT l'ancien (bit-identique : meme pan -> meme bus)
    from studio import regisseur
    part = regisseur.parse(src)
    pistes = dispatcher.split(part)
    stems = [pupitre.Stem(piste=p, wav_path="", audio=np.zeros(10), sample_rate=44100) for p in pistes]
    assert voice_pans(stems)[0] == _PAN_TABLE["cordes"]

    # rendu deterministe
    r1 = studio.render(src, basename="solo_a", out_dir=tmp_path / "a")
    r2 = studio.render(src, basename="solo_b", out_dir=tmp_path / "b")
    assert r1["master_sha256"] == r2["master_sha256"]
