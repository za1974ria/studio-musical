"""test_rubato.py — Brique 5A.1 : phrasé/rubato de phrase DETERMINISTE.

Prouve : rubato=0 strictement identique a la 5A (neutralite/non-regression) ;
meme seed+params = MIDI identique au hash ; onsets strictement croissants apres
composition rubato+micro-timing ; la fin de phrase ralentit reellement (mesure) ;
detection de phrases correcte sur un silence ; rendu avec rubato = signal reel.
"""

import hashlib
from pathlib import Path

import pretty_midi

from studio import audio_verite, regisseur, studio
from studio.expressivite import (
    ProfilExpressif,
    detecter_phrases,
    humaniser,
    humaniser_partition,
)


def _phrase_egale(n=8, pas=0.5):
    """Une phrase mono, onsets reguliers, sans silence -> une seule phrase."""
    return [
        pretty_midi.Note(velocity=64, pitch=60 + i, start=pas * i, end=pas * (i + 1))
        for i in range(n)
    ]


def _cle(notes):
    return [(x.velocity, x.pitch, round(x.start, 9), round(x.end, 9)) for x in notes]


def _sha_midi(midi, tmp_path: Path, name: str) -> str:
    p = tmp_path / name
    midi.write(str(p))
    return hashlib.sha256(p.read_bytes()).hexdigest()


def test_rubato_neutre_egale_5A():
    """rubato_*_pct=0 -> sortie STRICTEMENT identique a la 5A ; rubato actif -> change."""
    notes = _phrase_egale()
    a = humaniser(notes, ProfilExpressif(seed=2024))  # defauts rubato = 0
    b = humaniser(
        notes,
        ProfilExpressif(seed=2024, rubato_ralenti_fin_pct=0.0, rubato_pousse_milieu_pct=0.0),
    )
    assert _cle(a) == _cle(b), "rubato=0 a modifie la sortie (neutralite cassee)"

    c = humaniser(
        notes,
        ProfilExpressif(seed=2024, rubato_ralenti_fin_pct=0.06, rubato_pousse_milieu_pct=0.03),
    )
    assert _cle(a) != _cle(c), "rubato actif n'a rien change (effet nul)"


def test_rubato_determinisme(k155_midi, tmp_path):
    """Meme partition + meme seed + memes params rubato -> MIDI identique au hash."""
    profil = lambda: ProfilExpressif(
        seed=2024, rubato_ralenti_fin_pct=0.06, rubato_pousse_milieu_pct=0.03
    )
    h1 = regisseur.parse(k155_midi)
    humaniser_partition(h1.midi, profil())
    sha1 = _sha_midi(h1.midi, tmp_path, "r1.mid")

    h2 = regisseur.parse(k155_midi)
    humaniser_partition(h2.midi, profil())
    sha2 = _sha_midi(h2.midi, tmp_path, "r2.mid")

    assert sha1 == sha2, "rubato non reproductible au meme seed"


def test_rubato_onsets_croissants(k155_midi):
    """Apres rubato + micro-timing, dans chaque voix les onsets distincts sont strictement
    croissants et aucune note ne deborde sur l'onset distinct suivant (zero chevauchement)."""
    h = regisseur.parse(k155_midi)
    humaniser_partition(
        h.midi,
        ProfilExpressif(
            seed=2024,
            rubato_ralenti_fin_pct=0.06,
            rubato_pousse_milieu_pct=0.03,
            timing_jitter_ms=8.0,
        ),
    )
    for inst in h.midi.instruments:
        if not inst.notes:
            continue
        notes = sorted(inst.notes, key=lambda n: (n.start, n.pitch))
        distinct = sorted({n.start for n in notes})
        for a, b in zip(distinct, distinct[1:]):
            assert b > a, f"onsets non strictement croissants: {a} >= {b}"
        # Chaque note finit au plus tard a son onset distinct suivant (cap anti-chevauchement).
        suivant = {distinct[i]: distinct[i + 1] for i in range(len(distinct) - 1)}
        for n in notes:
            cap = suivant.get(n.start)
            assert n.end > n.start
            if cap is not None:
                assert n.end <= cap + 1e-6, f"chevauchement: end={n.end} > cap={cap}"


def test_rubato_ralentit_la_fin():
    """Sur une phrase, l'ecart inter-onset moyen des 3 dernieres notes > celui du milieu."""
    notes = _phrase_egale(n=8, pas=0.5)
    out = sorted(
        humaniser(
            notes,
            ProfilExpressif(
                seed=1,
                vel_jitter=0,
                timing_jitter_ms=0.0,  # micro-timing neutralise -> on mesure le rubato pur
                duree_jitter_pct=0.0,
                rubato_ralenti_fin_pct=0.30,
                rubato_pousse_milieu_pct=0.0,
            ),
        ),
        key=lambda n: n.start,
    )
    onsets = [n.start for n in out]
    ecarts = [b - a for a, b in zip(onsets, onsets[1:])]
    milieu = ecarts[2:5]
    fin = ecarts[-3:]
    moy_milieu = sum(milieu) / len(milieu)
    moy_fin = sum(fin) / len(fin)
    assert moy_fin > moy_milieu, f"pas de ralenti: fin={moy_fin:.4f} <= milieu={moy_milieu:.4f}"


def test_detection_phrases():
    """Une melodie avec un silence net au milieu -> exactement 2 phrases."""
    avant = [
        pretty_midi.Note(velocity=64, pitch=60 + i, start=0.5 * i, end=0.5 * i + 0.4)
        for i in range(4)
    ]  # finit ~2.0 s
    apres = [
        pretty_midi.Note(velocity=64, pitch=60 + i, start=4.0 + 0.5 * i, end=4.0 + 0.5 * i + 0.4)
        for i in range(4)
    ]  # gap de ~2 s >> 1 temps (0.5 s)
    phrases = detecter_phrases(avant + apres, beat_s=0.5)
    assert len(phrases) == 2, f"attendu 2 phrases, obtenu {len(phrases)}"
    assert len(phrases[0].indices) == 4 and len(phrases[1].indices) == 4


def test_rubato_est_signal(k155_midi, tmp_path):
    """render() K155 avec rubato actif (seed fixe) -> master.wav est du signal (rms > -50)."""
    r = studio.render(
        k155_midi,
        basename="k155_rubato",
        out_dir=tmp_path,
        profil_expressif=ProfilExpressif(
            seed=2024, rubato_ralenti_fin_pct=0.06, rubato_pousse_milieu_pct=0.03
        ),
    )
    mes = audio_verite.niveau(r["master_path"])
    assert mes["rms_dbfs"] > -50.0, f"master rubato silencieux: {mes['rms_dbfs']:.2f} dBFS"
