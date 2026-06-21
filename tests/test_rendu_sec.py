"""MIX-2 : rendu SEC fidele (reverb/chorus off + trim de queue).

Prouve, chiffres reels :
  - la queue de flush fast-render (~2,6 s) est eliminee : duree WAV ~ duree MIDI
    + traine naturelle bornee (< 0,6 s, vs ~2,6 s avant) ;
  - la derniere note n'est PAS tronquee (energie preservee jusqu'a la fin notee) ;
  - rendu deterministe au hash ;
  - le master reste du vrai signal (pas de silence cree par un trim trop agressif) ;
  - MIX-1 (spatialisation) et MIX-2 (sec) coexistent sans casse.
"""

from pathlib import Path

import numpy as np
import pretty_midi
import soundfile as sf

from studio import studio


def _solo(path: Path) -> float:
    """4 notes legato (1 violon). Retourne la duree MIDI."""
    pm = pretty_midi.PrettyMIDI()
    inst = pretty_midi.Instrument(program=40, name="Violon")
    for k in range(4):
        inst.notes.append(pretty_midi.Note(velocity=95, pitch=64 + k, start=k * 0.5, end=k * 0.5 + 0.45))
    pm.instruments.append(inst)
    pm.write(str(path))
    return pm.get_end_time()


def _quatuor(path: Path) -> float:
    pm = pretty_midi.PrettyMIDI()
    voix = [("Violon I", 40, [76, 79, 81, 84]), ("Violon II", 40, [69, 72, 74, 76]),
            ("Alto", 41, [60, 64, 67, 69]), ("Violoncelle", 42, [36, 40, 43, 36])]
    for nm, prog, pitches in voix:
        inst = pretty_midi.Instrument(program=prog, name=nm)
        for k, p in enumerate(pitches):
            inst.notes.append(pretty_midi.Note(velocity=90, pitch=p, start=k * 0.5, end=k * 0.5 + 0.45))
        pm.instruments.append(inst)
    pm.write(str(path))
    return pm.get_end_time()


def _mono(path):
    a, sr = sf.read(str(path), dtype="float64", always_2d=True)
    return a.mean(axis=1), sr, a.shape[0] / sr


def _rms_db(x):
    r = float(np.sqrt(np.mean(x ** 2))) if x.size else 0.0
    return 20 * np.log10(r) if r > 0 else float("-inf")


# ────────────────────────────────────────────────────────────
def test_pas_de_reverb_queue(tmp_path):
    """duree WAV - duree MIDI < 0,6 s (vs ~2,6 s avant MIX-2)."""
    src = tmp_path / "solo.mid"
    midi_dur = _solo(src)
    # profil_expressif=None : ce test valide le trim MIX-2 (dry-tail), orthogonal a
    # l'expressivite ; on compare a la duree MIDI MECANIQUE, pas humanisee.
    r = studio.render(src, basename="solo", out_dir=tmp_path, profil_expressif=None)
    _, _, wav_dur = _mono(r["master_path"])
    queue = wav_dur - midi_dur
    assert queue < 0.6, f"queue trop longue: +{queue:.3f}s (reverb/flush non coupes ?)"
    assert wav_dur >= midi_dur, "le WAV ne doit pas etre plus court que le MIDI"


def test_derniere_note_non_tronquee(tmp_path):
    """L'energie juste avant la fin notee est preservee (le trim ne coupe pas utile)."""
    src = tmp_path / "solo.mid"
    midi_dur = _solo(src)
    r = studio.render(src, basename="solo", out_dir=tmp_path)
    mono, sr, wav_dur = _mono(r["master_path"])
    # fenetre = derniers 200 ms AVANT la fin notee : la derniere note doit y sonner.
    a = int((midi_dur - 0.20) * sr)
    b = int(midi_dur * sr)
    rms_fin = _rms_db(mono[a:b])
    assert rms_fin > -45.0, f"derniere note tronquee/absente: rms fin notee={rms_fin:.1f}dBFS"
    # la traine naturelle (release) doit s'etendre APRES la fin notee (pas de coupe nette).
    assert wav_dur > midi_dur, "release de la derniere note coupee a la fin notee"


def test_determinisme_rendu_sec(tmp_path):
    """Meme partition 2x -> master identique au hash."""
    src = tmp_path / "solo.mid"
    _solo(src)
    r1 = studio.render(src, basename="a", out_dir=tmp_path / "a")
    r2 = studio.render(src, basename="b", out_dir=tmp_path / "b")
    assert r1["master_sha256"] == r2["master_sha256"]


def test_rendu_sec_est_signal(tmp_path):
    """Le master reste du vrai signal (rms > -50 dBFS) : le trim n'a pas tout coupe."""
    src = tmp_path / "solo.mid"
    _solo(src)
    r = studio.render(src, basename="solo", out_dir=tmp_path)
    mono, _, _ = _mono(r["master_path"])
    assert _rms_db(mono) > -50.0, "master silencieux apres trim"


def test_solo_et_quatuor(tmp_path):
    """MIX-1 (spatialisation) + MIX-2 (sec) coexistent : solo ET quatuor OK."""
    # solo : queue bornee, signal present
    s = tmp_path / "solo.mid"
    md_s = _solo(s)
    rs = studio.render(s, basename="solo", out_dir=tmp_path / "s", profil_expressif=None)
    mono_s, _, wd_s = _mono(rs["master_path"])
    assert (wd_s - md_s) < 0.6 and _rms_db(mono_s) > -50.0

    # quatuor : queue bornee, signal present, ET largeur stereo MIX-1 conservee
    q = tmp_path / "quatuor.mid"
    md_q = _quatuor(q)
    rq = studio.render(q, basename="quatuor", out_dir=tmp_path / "q", profil_expressif=None)
    aq, sr = sf.read(rq["master_path"], dtype="float64", always_2d=True)
    wd_q = aq.shape[0] / sr
    assert (wd_q - md_q) < 0.6, f"queue quatuor: +{wd_q - md_q:.3f}s"
    corr = float(np.corrcoef(aq[:, 0], aq[:, 1])[0, 1])
    assert corr < 0.9, f"largeur stereo MIX-1 perdue: corr L/R={corr:.4f}"
    assert _rms_db(aq.mean(axis=1)) > -50.0
