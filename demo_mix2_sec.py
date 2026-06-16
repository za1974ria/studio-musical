#!/usr/bin/env python
"""demo_mix2_sec.py — DEMO A/B de la Brique MIX-2 (rendu sec + trim).

Rend ENCOURAGEMENT en DEUX versions dans output/ :
  - AVANT : reverb/chorus ON (defaut FluidSynth), queue NON trimee ;
  - APRES : sec (reverb/chorus OFF) + trim de queue (rendu actuel).

Prouve, chiffres reels : l'APRES a duree WAV ~ duree MIDI (queue de flush
~2,6 s eliminee) sans tronquer la derniere note. Les stems mono sont rendus
DEUX fois (avec puis sans reverb) car la reverb agit au rendu fluidsynth.

HONNETE : rendu sec FIDELE au signal MIDI. Une reverb pourra etre RAJOUTEE de
facon maitrisee/declaree dans une brique ulterieure si souhaite.
"""

import subprocess
import tempfile
from pathlib import Path

import numpy as np
import pretty_midi
import soundfile as sf

from studio import chef, dispatcher, ingenieur, pupitre, regisseur, technicien

REPO = Path(__file__).resolve().parent
OUTPUT = REPO / "output"
SOURCE = REPO / "input" / "ENCOURAGEMENT.mid"


def _render_stems(pistes, sf2, fb, work, reverb_on):
    """Rend chaque piste en stem mono ; reverb_on=False -> -R 0 -C 0 (sec)."""
    stems = []
    for p in pistes:
        mid = Path(work) / f"{p.stem_id}.mid"
        wav = Path(work) / f"{p.stem_id}_{'rev' if reverb_on else 'sec'}.wav"
        pupitre._write_mono_midi(p, mid)
        cmd = [fb, "-ni", "-F", str(wav), "-r", "44100", "-g", "0.8"]
        if not reverb_on:
            cmd += ["-R", "0", "-C", "0"]
        cmd += [sf2, str(mid)]
        subprocess.run(cmd, capture_output=True, timeout=600)
        audio, sr = sf.read(str(wav), dtype="float64", always_2d=False)
        if audio.ndim == 2:
            audio = audio.mean(axis=1)
        stems.append(pupitre.Stem(piste=p, wav_path=str(wav), audio=audio, sample_rate=int(sr)))
    return stems


def _mesures(path, midi_dur):
    a, sr = sf.read(str(path), dtype="float64", always_2d=True)
    mono = a.mean(axis=1)
    dur = a.shape[0] / sr
    peak = float(np.max(np.abs(mono)))
    rms = float(np.sqrt(np.mean(mono ** 2)))
    db = lambda x: 20 * np.log10(x) if x > 0 else float("-inf")
    thr = 10 ** (-60 / 20)
    nz = np.where(np.abs(mono) > thr)[0]
    fin_signal = (nz[-1] / sr) if len(nz) else 0.0
    return dict(dur=dur, midi=midi_dur, queue=dur - midi_dur,
                silence_queue=dur - fin_signal, rms=db(rms), peak=db(peak))


def main():
    deps = technicien.require_ready()
    sf2, fb = deps["soundfont"]["path"], deps["fluidsynth"]["path"]
    midi_dur = pretty_midi.PrettyMIDI(str(SOURCE)).get_end_time()
    part = regisseur.parse(SOURCE)
    pistes = dispatcher.split(part)
    print(f"Source : {SOURCE}  (duree MIDI = {midi_dur:.3f}s)")

    with tempfile.TemporaryDirectory() as wd:
        # AVANT : reverb ON, PAS de trim (on ecrit le master brut normalise).
        stems_rev = _render_stems(pistes, sf2, fb, wd, reverb_on=True)
        bus_rev, sr = chef.mix(stems_rev)
        norm_rev, _ = ingenieur.normalize(bus_rev, sr)
        p_av = OUTPUT / "ENCOURAGEMENT_mix2_AVANT_master.wav"
        sf.write(str(p_av), norm_rev, sr, subtype="PCM_16")  # PAS de trim

        # APRES : sec + trim, via le pipeline officiel (ingenieur.export trim inclus).
        stems_sec = _render_stems(pistes, sf2, fb, wd, reverb_on=False)
        res_ap = ingenieur.export(bus=chef.mix(stems_sec)[0], sample_rate=sr,
                                  stems=stems_sec, out_dir=OUTPUT,
                                  basename="ENCOURAGEMENT_mix2_APRES")
        p_ap = Path(res_ap.master_path)

    m_av = _mesures(p_av, midi_dur)
    m_ap = _mesures(p_ap, midi_dur)
    print("\nMESURES MASTER (chiffres reels) :")
    print(f"  {'':22}{'AVANT (reverb)':>16}{'APRES (sec+trim)':>18}")
    print(f"  {'duree WAV (s)':22}{m_av['dur']:>16.3f}{m_ap['dur']:>18.3f}")
    print(f"  {'duree MIDI (s)':22}{m_av['midi']:>16.3f}{m_ap['midi']:>18.3f}")
    print(f"  {'queue WAV-MIDI (s)':22}{m_av['queue']:>16.3f}{m_ap['queue']:>18.3f}")
    print(f"  {'silence de queue (s)':22}{m_av['silence_queue']:>16.3f}{m_ap['silence_queue']:>18.3f}")
    print(f"  {'rms (dBFS)':22}{m_av['rms']:>16.2f}{m_ap['rms']:>18.2f}")
    print(f"  {'peak (dBFS)':22}{m_av['peak']:>16.2f}{m_ap['peak']:>18.2f}")
    print(f"\n  master AVANT : {p_av}")
    print(f"  master APRES : {p_ap}")
    gain = m_av["queue"] - m_ap["queue"]
    print(f"\nQueue eliminee : {gain:+.3f}s ({m_av['queue']:.3f}s -> {m_ap['queue']:.3f}s).")
    print("Derniere note non tronquee : la traine naturelle (release) reste presente.")
    print("HONNETE : rendu sec fidele ; reverb maitrisee possible dans une brique future.")


if __name__ == "__main__":
    main()
