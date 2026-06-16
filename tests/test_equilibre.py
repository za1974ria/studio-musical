"""MIX-3 : equilibre par registre/role (percussions devant + graves compenses).

Prouve, chiffres reels a l'appui :
  - les PERCUSSIONS remontent : leur rms RELATIF dans le mix augmente vs l'ancienne
    table fixe (derbouka DEVANT) ;
  - le registre GRAVE recoit un gain borne > 1.0 (valeur exacte declaree) ;
  - le MEDIUM/AIGU melodique reste a 1.0 (aucune denaturation) ;
  - un SOLO change de facon BORNEE et declaree selon son pupitre ;
  - aucun gain de role ne depasse la borne sure (GAIN_CEILING) ;
  - le master ne clippe PAS (limiteur anti-clip tient) sur une piece dense ;
  - le rendu est DETERMINISTE au hash (gains = fonction pure).
"""

import hashlib
from pathlib import Path

import numpy as np
import pretty_midi
import pytest
import soundfile as sf

from studio import chef, dispatcher, pupitre, studio
from studio.chef import (
    GAIN_CEILING,
    GRAVE_GAIN,
    GRAVE_PITCH_MAX,
    PERCU_GAIN,
    role_gain,
)

MONDIAL = Path(__file__).resolve().parent.parent / "input" / "MONDIAL2026.mid"


def _sha256(path) -> str:
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def _stem(index, program, pitches, is_drum=False, n_audio=4000, amp=0.2):
    """Stem leger avec AUDIO non nul (sinus deterministe) pour tester le mix reel."""
    inst = pretty_midi.Instrument(program=program, is_drum=is_drum)
    for k, p in enumerate(pitches):
        inst.notes.append(pretty_midi.Note(velocity=90, pitch=p, start=k * 0.1, end=k * 0.1 + 0.09))
    pupitre_nom = dispatcher.program_to_pupitre(program, is_drum)
    piste = dispatcher.Piste(
        index=index, pupitre=pupitre_nom, program=program, is_drum=is_drum,
        instrument_name=f"voix{index}", instrument=inst, note_count=len(pitches),
    )
    t = np.arange(n_audio)
    audio = amp * np.sin(2.0 * np.pi * (index + 1) * 0.01 * t)  # deterministe, non nul
    return pupitre.Stem(piste=piste, wav_path="", audio=audio, sample_rate=44100)


def _mix_contrib(stems, gainfn):
    """Reproduit exactement chef.mix() mais avec gainfn parametrable.

    Retourne (bus, contributions) ou contributions[index] = signal gaine+panne
    de CHAQUE stem dans le bus -> permet de mesurer le rms relatif d'un pupitre.
    """
    pans = chef.voice_pans(stems)
    n_max = max(s.audio.shape[0] for s in stems)
    bus = np.zeros((n_max, 2), dtype=np.float64)
    contrib = {}
    for s in stems:
        g = gainfn(s)
        gl, gr = chef._pan_gains(pans[s.piste.index])
        mono = s.audio.astype(np.float64, copy=False)
        n = mono.shape[0]
        c = np.zeros((n_max, 2), dtype=np.float64)
        c[:n, 0] = mono * g * gl
        c[:n, 1] = mono * g * gr
        contrib[s.piste.index] = c
        bus += c
    return bus, contrib


def _rms(x):
    return float(np.sqrt(np.mean(np.square(x))))


def _mondial_scene():
    """Stems synthetiques refletant MONDIAL : oud/bourdon (medium), cordes graves,
    derbouka (percussion). Memes registres que la vraie piece."""
    return [
        _stem(0, 104, [67, 67, 69]),            # ethniques (oud/bourdon) medium ~392Hz
        _stem(4, 42, [50, 48, 50]),             # cordes registre grave ~147Hz
        _stem(5, 0, [38, 38, 38], is_drum=True),  # derbouka (percussion)
    ]


# ────────────────────────────────────────────────────────────────────────────
def test_percussions_devant():
    """Le rms RELATIF de la percussion dans le mix MONTE vs l'ancienne table fixe."""
    stems = _mondial_scene()
    perc_idx = 5

    bus_old, c_old = _mix_contrib(stems, lambda s: chef._GAIN_TABLE.get(s.piste.pupitre, 1.0))
    bus_new, c_new = _mix_contrib(stems, role_gain)

    rel_old = _rms(c_old[perc_idx]) / _rms(bus_old)
    rel_new = _rms(c_new[perc_idx]) / _rms(bus_new)

    assert rel_new > rel_old, f"percu pas remontee: old={rel_old:.4f} new={rel_new:.4f}"
    # hausse nette du rms relatif (~+13% ici ; le bus entier monte aussi un peu).
    assert rel_new / rel_old > 1.10, f"hausse insuffisante: {rel_new / rel_old:.3f}x"
    # preuve directe : le gain percu applique a remonte (0.85 -> 1.12).
    perc_stem = next(s for s in stems if s.piste.index == perc_idx)
    assert role_gain(perc_stem) == PERCU_GAIN > chef._GAIN_TABLE["percussions"]


def test_graves_compenses():
    """Un pupitre/registre grave recoit un gain BORNE > 1.0 (valeur exacte declaree)."""
    grave = _stem(4, 42, [50, 48, 50])      # cordes registre grave (mediane 50 < 55)
    basse = _stem(1, 34, [40, 41, 43])      # pupitre basses (grave par role)
    assert role_gain(grave) == GRAVE_GAIN
    assert role_gain(basse) == GRAVE_GAIN
    assert GRAVE_GAIN > 1.0
    assert GRAVE_GAIN == pytest.approx(10.0 ** (1.5 / 20.0))  # +1.5 dB declare
    assert GRAVE_GAIN <= GAIN_CEILING


def test_medium_inchange():
    """Un pupitre medium/aigu (cordes aigues seules, ethniques) garde son gain 1.0."""
    aigu = _stem(0, 40, [76, 79, 84])       # cordes aigues (mediane 79 >= 55)
    oud = _stem(0, 104, [67, 69, 67])       # ethniques medium (mediane 67 >= 55)
    vents = _stem(1, 73, [78, 80, 78])      # vents aigus
    assert role_gain(aigu) == 1.0
    assert role_gain(oud) == 1.0
    assert role_gain(vents) == 1.0


def test_solo_borne():
    """Un solo change de facon BORNEE et declaree selon son pupitre.

    - solo medium/aigu -> inchange (1.0) ;
    - solo percussion   -> PERCU_GAIN borne ;
    - solo grave        -> GRAVE_GAIN borne.
    Aucun gain ne depasse GAIN_CEILING.
    """
    solo_medium = _stem(0, 40, [67, 69, 72])
    solo_perc = _stem(0, 0, [38], is_drum=True)
    solo_grave = _stem(0, 42, [48, 50])
    assert role_gain(solo_medium) == 1.0
    for st in (solo_medium, solo_perc, solo_grave):
        assert role_gain(st) <= GAIN_CEILING
    assert role_gain(solo_perc) == PERCU_GAIN
    assert role_gain(solo_grave) == GRAVE_GAIN


def test_bornes_sures():
    """AUCUN gain de role ne depasse la borne sure declaree."""
    assert PERCU_GAIN <= GAIN_CEILING
    assert GRAVE_GAIN <= GAIN_CEILING
    assert PERCU_GAIN > 0.85  # bien remonte vs l'ancienne valeur enterree


@pytest.mark.skipif(not MONDIAL.exists(), reason="MONDIAL2026.mid absent")
def test_pas_de_clipping(tmp_path):
    """Piece dense (MONDIAL, 6 instruments) -> master 0 echantillon clippe."""
    r = studio.render(MONDIAL, basename="clip", out_dir=tmp_path)
    audio, sr = sf.read(r["master_path"], dtype="float64", always_2d=True)
    peak = float(np.max(np.abs(audio)))
    n_clip = int(np.sum(np.abs(audio) >= 1.0))
    assert n_clip == 0, f"{n_clip} echantillons clippes (peak={peak:.4f})"
    assert peak <= 1.0


@pytest.mark.skipif(not MONDIAL.exists(), reason="MONDIAL2026.mid absent")
def test_determinisme(tmp_path):
    """Meme piece rendue 2x -> master identique au hash (gains = fonction pure)."""
    r1 = studio.render(MONDIAL, basename="d1", out_dir=tmp_path / "a")
    r2 = studio.render(MONDIAL, basename="d2", out_dir=tmp_path / "b")
    assert r1["master_sha256"] == r2["master_sha256"]
    assert _sha256(r1["master_path"]) == _sha256(r2["master_path"])
