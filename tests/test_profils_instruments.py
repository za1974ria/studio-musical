"""test_profils_instruments.py — Brique 5A.3 : profils expressifs PAR INSTRUMENT.

Prouve : profils vide = sortie strictement identique a la 5A.2 (non-regression
bit-exacte) ; meme seed+surcharges = MIDI identique au hash ; surcharge partielle
ne touche QUE les champs vises ; deux pupitres a profils differents sont traites
differemment (mesure) ; surcharger un instrument laisse l'autre bit-identique
(isolation) ; rendu avec profils = signal reel.
"""

import dataclasses
import hashlib
from pathlib import Path

import pretty_midi

from studio import audio_verite, regisseur, studio
from studio.expressivite import (
    ProfilExpressif,
    SignatureRythmique,
    humaniser,
    humaniser_partition,
    profil_pour_instrument,
)


def _profil_5a2(**kw):
    """Profil 5A.2 commun (rubato + articulation actifs), surchargeable."""
    base = dict(
        seed=2024,
        rubato_ralenti_fin_pct=0.06,
        rubato_pousse_milieu_pct=0.03,
        art_legato=0.7,
        art_staccato=0.4,
    )
    base.update(kw)
    return ProfilExpressif(**base)


def _cle(notes):
    return [(n.velocity, n.pitch, round(n.start, 9), round(n.end, 9)) for n in notes]


def _sha_midi(midi, tmp_path: Path, name: str) -> str:
    p = tmp_path / name
    midi.write(str(p))
    return hashlib.sha256(p.read_bytes()).hexdigest()


def _serre(name, base_pitch=60, n=8, pas=0.5, dur=0.49):
    """Instrument aux notes serrees (classees 'lie' -> sensibles au legato)."""
    inst = pretty_midi.Instrument(program=48, name=name)
    inst.notes = [
        pretty_midi.Note(velocity=64, pitch=base_pitch + i, start=pas * i, end=pas * i + dur)
        for i in range(n)
    ]
    return inst


def _detache(name, base_pitch=72, n=8, pas=0.5, dur=0.20):
    """Instrument aux notes courtes + gros silence (classees 'detache' -> sensibles au staccato)."""
    inst = pretty_midi.Instrument(program=48, name=name)
    inst.notes = [
        pretty_midi.Note(velocity=64, pitch=base_pitch + i, start=pas * i, end=pas * i + dur)
        for i in range(n)
    ]
    return inst


def _midi_2voix(inst_a, inst_b):
    m = pretty_midi.PrettyMIDI()
    m.instruments.extend([inst_a, inst_b])
    return m


def _moy_dur(inst):
    return sum(n.end - n.start for n in inst.notes) / len(inst.notes)


def test_profils_vide_egale_5A2(k155_midi, tmp_path):
    """profils_instruments={} -> sortie STRICTEMENT identique au chemin 5A.2 (global partout)."""
    profil = _profil_5a2()  # profils_instruments vide par defaut

    h1 = regisseur.parse(k155_midi)
    humaniser_partition(h1.midi, profil)
    sha1 = _sha_midi(h1.midi, tmp_path, "vide.mid")

    # Reference 5A.2 : on applique le profil GLOBAL a chaque instrument, sans 5A.3.
    h2 = regisseur.parse(k155_midi)
    sig = SignatureRythmique.from_pretty_midi(h2.midi)
    for inst in h2.midi.instruments:
        if inst.notes:
            inst.notes = humaniser(inst.notes, profil, sig)
    sha2 = _sha_midi(h2.midi, tmp_path, "ref5a2.mid")

    assert sha1 == sha2, "profils vide a change la sortie (neutralite 5A.2 cassee)"


def test_profils_determinisme(k155_midi, tmp_path):
    """Meme partition + meme seed + memes surcharges -> MIDI identique au hash (2 runs)."""
    profil = lambda: _profil_5a2(
        profils_instruments={"Cello": {"art_legato": 1.0}, "Violin I": {"art_staccato": 0.6}}
    )
    h1 = regisseur.parse(k155_midi)
    humaniser_partition(h1.midi, profil())
    sha1 = _sha_midi(h1.midi, tmp_path, "p1.mid")

    h2 = regisseur.parse(k155_midi)
    humaniser_partition(h2.midi, profil())
    sha2 = _sha_midi(h2.midi, tmp_path, "p2.mid")

    assert sha1 == sha2, "profils par instrument non reproductibles au meme seed"


def test_surcharge_partielle():
    """Une surcharge ne portant QUE sur art_staccato laisse tous les autres champs = global."""
    glob = _profil_5a2(profils_instruments={"Cello": {"art_staccato": 0.9}})
    inst = pretty_midi.Instrument(program=48, name="Cello")
    resolu = profil_pour_instrument(glob, inst)

    assert resolu.art_staccato == 0.9  # champ surcharge
    # Tous les autres champs identiques au global (seed, velocite, rubato, art_legato...).
    for champ in (
        "seed", "vel_base", "vel_accent_temps_fort", "vel_jitter", "timing_jitter_ms",
        "duree_jitter_pct", "rubato_ralenti_fin_pct", "rubato_pousse_milieu_pct", "art_legato",
    ):
        assert getattr(resolu, champ) == getattr(glob, champ), f"champ {champ} alteré a tort"

    # Instrument non cible -> profil global TEL QUEL (meme objet).
    autre = pretty_midi.Instrument(program=48, name="Violin I")
    assert profil_pour_instrument(glob, autre) is glob


def test_deux_instruments_differents():
    """Deux pupitres a profils opposes sont traites differemment : chaque surcharge agit
    dans son sens (cello legato s'allonge, violon staccato s'ecourte) vs baseline."""
    profils = {"Cello": {"art_legato": 0.9}, "Violin I": {"art_staccato": 0.6}}

    # Baseline (sans surcharge) pour isoler l'effet du profil par instrument.
    mb = _midi_2voix(_serre("Cello"), _detache("Violin I"))
    humaniser_partition(mb, _profil_5a2())
    base_cello = _moy_dur(mb.instruments[0])
    base_violon = _moy_dur(mb.instruments[1])

    # Avec surcharges par pupitre.
    ms = _midi_2voix(_serre("Cello"), _detache("Violin I"))
    humaniser_partition(ms, _profil_5a2(profils_instruments=profils))
    sur_cello = _moy_dur(ms.instruments[0])
    sur_violon = _moy_dur(ms.instruments[1])

    assert sur_cello > base_cello, f"legato cello inactif: {sur_cello:.4f} <= {base_cello:.4f}"
    assert sur_violon < base_violon, f"staccato violon inactif: {sur_violon:.4f} >= {base_violon:.4f}"
    # Les deux pupitres finissent nettement differencies.
    assert sur_cello > sur_violon


def test_instrument_sans_surcharge_inchange():
    """Surcharger UN instrument laisse l'AUTRE bit-identique a son rendu sans surcharge."""
    # Rendu de reference (aucune surcharge).
    m_ref = _midi_2voix(_serre("Cello"), _detache("Violin I"))
    humaniser_partition(m_ref, _profil_5a2())
    ref_violon = _cle(m_ref.instruments[1].notes)

    # Rendu en surchargeant UNIQUEMENT le cello.
    m_sur = _midi_2voix(_serre("Cello"), _detache("Violin I"))
    humaniser_partition(m_sur, _profil_5a2(profils_instruments={"Cello": {"art_legato": 1.0}}))
    sur_violon = _cle(m_sur.instruments[1].notes)

    assert sur_violon == ref_violon, "le violon a change alors qu'il n'etait pas surcharge"


def test_profils_est_signal(k155_midi, tmp_path):
    """render() K155 avec profils par instrument (seed fixe) -> master.wav est du signal."""
    r = studio.render(
        k155_midi,
        basename="k155_profils",
        out_dir=tmp_path,
        profil_expressif=_profil_5a2(
            profils_instruments={"Cello": {"art_legato": 1.0}, "Violin I": {"art_staccato": 0.6}}
        ),
    )
    mes = audio_verite.niveau(r["master_path"])
    assert mes["rms_dbfs"] > -50.0, f"master profils silencieux: {mes['rms_dbfs']:.2f} dBFS"
