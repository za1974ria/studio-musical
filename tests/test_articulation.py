"""test_articulation.py — Brique 5A.2 : articulation (legato/staccato) DETERMINISTE.

Prouve : articulation=0 strictement identique a la 5A.1 (non-regression bit-exacte) ;
meme seed+params = MIDI identique au hash ; aucun chevauchement dur cree ; le legato
allonge reellement les notes serrees, le staccato les ecourte (mesure) ; classification
correcte ; rendu avec articulation = signal reel.
"""

import hashlib
from pathlib import Path

import pretty_midi

from studio import audio_verite, regisseur, studio
from studio.expressivite import (
    ProfilExpressif,
    classer_articulation,
    humaniser,
    humaniser_partition,
)


def _serre(n=8, pas=0.5, dur=0.49):
    """Notes quasi bord-a-bord (gap ratio ~0.02 <= 0.10) -> classees "lie"."""
    return [
        pretty_midi.Note(velocity=64, pitch=60 + i, start=pas * i, end=pas * i + dur)
        for i in range(n)
    ]


def _detache(n=8, pas=0.5, dur=0.20):
    """Notes courtes avec gros silence (gap ratio ~0.60 >= 0.50) -> classees "detache"."""
    return [
        pretty_midi.Note(velocity=64, pitch=60 + i, start=pas * i, end=pas * i + dur)
        for i in range(n)
    ]


def _cle(notes):
    return [(x.velocity, x.pitch, round(x.start, 9), round(x.end, 9)) for x in notes]


def _sha_midi(midi, tmp_path: Path, name: str) -> str:
    p = tmp_path / name
    midi.write(str(p))
    return hashlib.sha256(p.read_bytes()).hexdigest()


def _profil_5a1(**kw):
    """Profil 5A.1 (rubato actif) commun, surchargeable pour l'articulation."""
    base = dict(seed=2024, rubato_ralenti_fin_pct=0.06, rubato_pousse_milieu_pct=0.03)
    base.update(kw)
    return ProfilExpressif(**base)


def test_articulation_neutre_egale_5A1():
    """art_*=0 -> sortie STRICTEMENT identique a la 5A.1 ; articulation active -> change."""
    notes = _serre()
    a = humaniser(notes, _profil_5a1())  # art defaut = 0
    b = humaniser(notes, _profil_5a1(art_legato=0.0, art_staccato=0.0))
    assert _cle(a) == _cle(b), "articulation=0 a modifie la sortie (neutralite cassee)"

    c = humaniser(notes, _profil_5a1(art_legato=0.8))
    assert _cle(a) != _cle(c), "legato actif n'a rien change (effet nul)"


def test_articulation_determinisme(k155_midi, tmp_path):
    """Meme partition + meme seed + memes params articulation -> MIDI identique au hash."""
    h1 = regisseur.parse(k155_midi)
    humaniser_partition(h1.midi, _profil_5a1(art_legato=0.7, art_staccato=0.4))
    sha1 = _sha_midi(h1.midi, tmp_path, "a1.mid")

    h2 = regisseur.parse(k155_midi)
    humaniser_partition(h2.midi, _profil_5a1(art_legato=0.7, art_staccato=0.4))
    sha2 = _sha_midi(h2.midi, tmp_path, "a2.mid")

    assert sha1 == sha2, "articulation non reproductible au meme seed"


def test_articulation_pas_de_chevauchement(k155_midi):
    """Apres articulation+rubato+micro-timing, dans chaque voix end <= onset distinct suivant."""
    h = regisseur.parse(k155_midi)
    humaniser_partition(h.midi, _profil_5a1(art_legato=1.0, art_staccato=0.4, timing_jitter_ms=8.0))
    for inst in h.midi.instruments:
        if not inst.notes:
            continue
        notes = sorted(inst.notes, key=lambda n: (n.start, n.pitch))
        distinct = sorted({n.start for n in notes})
        suivant = {distinct[i]: distinct[i + 1] for i in range(len(distinct) - 1)}
        for n in notes:
            assert n.end > n.start
            cap = suivant.get(n.start)
            if cap is not None:
                assert n.end <= cap + 1e-6, f"chevauchement: end={n.end} > suivant={cap}"


def test_legato_comble_le_gap():
    """Sur une sequence serree (classee 'lie'), la duree moyenne AUGMENTE avec art_legato>0."""
    notes = _serre()
    # micro-timing/jitter neutralises -> on isole l'effet articulation.
    p0 = ProfilExpressif(seed=1, timing_jitter_ms=0.0, duree_jitter_pct=0.0)
    p1 = ProfilExpressif(seed=1, timing_jitter_ms=0.0, duree_jitter_pct=0.0, art_legato=0.9)
    d0 = [n.end - n.start for n in humaniser(notes, p0)]
    d1 = [n.end - n.start for n in humaniser(notes, p1)]
    moy0 = sum(d0) / len(d0)
    moy1 = sum(d1) / len(d1)
    assert moy1 > moy0, f"legato n'allonge pas: {moy1:.4f} <= {moy0:.4f}"


def test_staccato_ecourte():
    """Sur une sequence detachee (classee 'detache'), la duree moyenne DIMINUE avec art_staccato>0."""
    notes = _detache()
    p0 = ProfilExpressif(seed=1, timing_jitter_ms=0.0, duree_jitter_pct=0.0)
    p1 = ProfilExpressif(seed=1, timing_jitter_ms=0.0, duree_jitter_pct=0.0, art_staccato=0.5)
    d0 = [n.end - n.start for n in humaniser(notes, p0)]
    d1 = [n.end - n.start for n in humaniser(notes, p1)]
    moy0 = sum(d0) / len(d0)
    moy1 = sum(d1) / len(d1)
    assert moy1 < moy0, f"staccato n'ecourte pas: {moy1:.4f} >= {moy0:.4f}"


def test_classification():
    """1 paire serree -> 'lie' ; 1 paire avec gros silence -> 'detache'."""
    # paire serree : gap ratio = (1.0-0.95)/1.0 = 0.05 <= 0.10
    serre = [
        pretty_midi.Note(velocity=64, pitch=60, start=0.0, end=0.95),
        pretty_midi.Note(velocity=64, pitch=62, start=1.0, end=1.95),
    ]
    # paire detachee : gap ratio = (1.0-0.40)/1.0 = 0.60 >= 0.50
    detache = [
        pretty_midi.Note(velocity=64, pitch=60, start=0.0, end=0.40),
        pretty_midi.Note(velocity=64, pitch=62, start=1.0, end=1.40),
    ]
    assert classer_articulation(serre)[0] == "lie"
    assert classer_articulation(detache)[0] == "detache"
    # derniere note de chaque voix = neutre (pas de suivante).
    assert classer_articulation(serre)[1] == "neutre"


def test_articulation_est_signal(k155_midi, tmp_path):
    """render() K155 avec articulation active (seed fixe) -> master.wav est du signal (rms > -50)."""
    r = studio.render(
        k155_midi,
        basename="k155_artic",
        out_dir=tmp_path,
        profil_expressif=_profil_5a1(art_legato=0.7, art_staccato=0.4),
    )
    mes = audio_verite.niveau(r["master_path"])
    assert mes["rms_dbfs"] > -50.0, f"master articule silencieux: {mes['rms_dbfs']:.2f} dBFS"
