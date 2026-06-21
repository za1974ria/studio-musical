"""test_expressivite.py — Brique 5A : l'humanisation est DETERMINISTE (cœur du test).

Prouve : meme seed = sortie identique ; seeds differents = sorties differentes ;
velocites toujours dans [0,127] ; aucun chevauchement cree ; rendu sans profil
strictement identique au mecanique (hash MIDI) ; rendu avec profil = signal reel.
"""

import hashlib
from pathlib import Path

import pretty_midi
import pytest

from studio import audio_verite, studio
from studio.expressivite import (
    ProfilExpressif,
    SignatureRythmique,
    humaniser,
    humaniser_partition,
)


def _notes_simples():
    """Ligne melodique mono, notes jointives non chevauchantes (1 note / 0.5 s)."""
    return [
        pretty_midi.Note(velocity=64, pitch=60 + i, start=0.5 * i, end=0.5 * (i + 1))
        for i in range(16)
    ]


def _cle(notes):
    """Representation hashable exacte d'une liste de notes (pour egalite stricte)."""
    return [(n.velocity, n.pitch, round(n.start, 9), round(n.end, 9)) for n in notes]


def test_determinisme_seed():
    """Humaniser 2x les memes notes avec le meme seed -> sortie STRICTEMENT identique."""
    notes = _notes_simples()
    profil = ProfilExpressif(seed=4242)
    a = humaniser(notes, profil)
    b = humaniser(notes, profil)
    assert _cle(a) == _cle(b)


def test_seeds_differents_different():
    """Seed A vs seed B -> sorties differentes (preuve que ca humanise reellement)."""
    notes = _notes_simples()
    a = humaniser(notes, ProfilExpressif(seed=1))
    b = humaniser(notes, ProfilExpressif(seed=2))
    assert _cle(a) != _cle(b)


def test_velocite_clampee():
    """Aucune velocite hors [0,127], meme avec jitter et accent extremes."""
    notes = _notes_simples()
    profil = ProfilExpressif(seed=7, vel_base=120, vel_accent_temps_fort=60, vel_jitter=60)
    # Grille avec downbeats partout pour forcer l'accent maximal.
    sig = SignatureRythmique(beats=tuple(0.5 * i for i in range(16)),
                             downbeats=tuple(0.5 * i for i in range(16)))
    out = humaniser(notes, profil, sig)
    for n in out:
        assert 0 <= n.velocity <= 127

    # Jitter qui pousserait vers le bas : reste >= 0.
    profil_bas = ProfilExpressif(seed=9, vel_base=2, vel_accent_temps_fort=0, vel_jitter=60)
    for n in humaniser(notes, profil_bas):
        assert 0 <= n.velocity <= 127


def test_pas_de_chevauchement():
    """Apres humanisation, aucune note ne chevauche la suivante (notes a onsets distincts)."""
    notes = _notes_simples()
    profil = ProfilExpressif(seed=123, timing_jitter_ms=40.0, duree_jitter_pct=0.5)
    out = sorted(humaniser(notes, profil), key=lambda n: (n.start, n.pitch))
    for a, b in zip(out, out[1:]):
        assert b.start >= a.end - 1e-9, f"chevauchement: {a.end} > {b.start}"
        assert a.end > a.start  # duree strictement positive


def test_accord_reste_vertical():
    """Des notes simultanees (accord) partagent le meme decalage -> meme onset apres humanisation."""
    accord = [
        pretty_midi.Note(velocity=64, pitch=p, start=1.0, end=1.5) for p in (60, 64, 67)
    ]
    out = humaniser(accord, ProfilExpressif(seed=5, timing_jitter_ms=30.0))
    starts = {round(n.start, 9) for n in out}
    assert len(starts) == 1, f"accord desaligne: {starts}"


def _sha_midi_from_partition(midi: pretty_midi.PrettyMIDI, tmp_path: Path, name: str) -> str:
    p = tmp_path / name
    midi.write(str(p))
    return hashlib.sha256(p.read_bytes()).hexdigest()


def test_retrocompat_mecanique(k155_midi, tmp_path):
    """render(profil_expressif=None) = rendu mecanique : master_sha256 stable et reproductible.

    Depuis le defaut _AUTO (humanisation doux), le mecanique litteral n'est plus le
    defaut : on le force via profil_expressif=None (echappatoire retrocompat conservee).
    """
    r1 = studio.render(k155_midi, basename="k155_meca_a", out_dir=tmp_path, profil_expressif=None)
    r2 = studio.render(k155_midi, basename="k155_meca_b", out_dir=tmp_path, profil_expressif=None)
    assert r1["master_sha256"] == r2["master_sha256"], "rendu mecanique non deterministe"


def test_midi_humanise_differe_du_mecanique(k155_midi, tmp_path):
    """Le MIDI humanise differe du mecanique, et re-humaniser au meme seed redonne le meme hash."""
    from studio import regisseur

    meca = regisseur.parse(k155_midi)
    sha_meca = _sha_midi_from_partition(meca.midi, tmp_path, "meca.mid")

    h1 = regisseur.parse(k155_midi)
    humaniser_partition(h1.midi, ProfilExpressif(seed=2024))
    sha_h1 = _sha_midi_from_partition(h1.midi, tmp_path, "huma1.mid")

    h2 = regisseur.parse(k155_midi)
    humaniser_partition(h2.midi, ProfilExpressif(seed=2024))
    sha_h2 = _sha_midi_from_partition(h2.midi, tmp_path, "huma2.mid")

    assert sha_h1 != sha_meca, "humanisation sans effet (identique au mecanique)"
    assert sha_h1 == sha_h2, "humanisation non reproductible au meme seed"


def test_render_humanise_est_signal(k155_midi, tmp_path):
    """render() AVEC profil (seed fixe) sur K155 -> master.wav est du signal (rms > -50 dBFS)."""
    r = studio.render(
        k155_midi,
        basename="k155_huma",
        out_dir=tmp_path,
        profil_expressif=ProfilExpressif(seed=2024),
    )
    mes = audio_verite.niveau(r["master_path"])
    assert mes["rms_dbfs"] > -50.0, f"master humanise silencieux: {mes['rms_dbfs']:.2f} dBFS"
