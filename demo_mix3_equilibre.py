#!/usr/bin/env python3
"""demo_mix3_equilibre.py — A/B audible MIX-3 sur MONDIAL2026 (piece orientale).

Rend MONDIAL2026 en DEUX masters dans output/ :
  - AVANT : ancienne table fixe (_GAIN_TABLE : percussions 0.85, basses 0.95) ;
  - APRES : equilibre MIX-3 (role_gain : percussions devant + graves compenses).

Les stems FluidSynth sont rendus UNE SEULE fois et reutilises pour les deux mixes :
seul l'etage de gain differe -> A/B honnete, deterministe au hash.

Honnetete : c'est un reequilibrage de NIVEAU borne deterministe. Le TIMBRE de la
derbouka reste General MIDI (pas une vraie derbouka) ; seul son NIVEAU change.
"""

from __future__ import annotations

import tempfile
from pathlib import Path

import numpy as np
import soundfile as sf

from studio import chef, dispatcher, ingenieur, pupitre, regisseur, technicien

MONDIAL = Path(__file__).resolve().parent / "input" / "MONDIAL2026.mid"
OUT = Path(__file__).resolve().parent / "output"


def _rms_db(x):
    r = float(np.sqrt(np.mean(np.square(x)))) if x.size else 0.0
    return 20.0 * np.log10(r) if r > 0 else float("-inf")


def _mix_with(stems, gainfn):
    """chef.mix() avec gainfn parametrable. Retourne (bus, contributions[index])."""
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


def _measure(bus, contrib, stems, perc_idx):
    bus_mono = bus.mean(axis=1)
    out = {"par_pupitre": {}, "bus_rms_db": _rms_db(bus_mono)}
    for s in stems:
        cm = contrib[s.piste.index].mean(axis=1)
        out["par_pupitre"][s.piste.index] = {
            "pupitre": s.piste.pupitre,
            "gain": chef.role_gain(s),  # informatif
            "rms_db": _rms_db(cm),
            "rel": _rms_db(cm) - out["bus_rms_db"],  # rms relatif au mix (dB)
        }
    perc_mono = contrib[perc_idx].mean(axis=1)
    bus_r = float(np.sqrt(np.mean(np.square(bus_mono))))
    perc_r = float(np.sqrt(np.mean(np.square(perc_mono))))
    out["percu_rel_lin"] = perc_r / bus_r if bus_r > 0 else 0.0
    return out


def _export_master(bus, sr, basename):
    norm, loud = ingenieur.normalize(bus, sr)
    mono = norm.mean(axis=1)
    cut = ingenieur._trim_tail_index(mono, sr)
    norm = norm[:cut]
    path = OUT / f"{basename}_master.wav"
    sf.write(str(path), norm, sr, subtype="PCM_16")
    re, _ = sf.read(str(path), dtype="float64", always_2d=True)
    peak = float(np.max(np.abs(re)))
    n_clip = int(np.sum(np.abs(re) >= 1.0))
    return {"path": str(path), "peak": peak, "peak_dbfs": _dbfs(peak),
            "n_clip": n_clip, "loudness": loud}


def _dbfs(a):
    return 20.0 * np.log10(a) if a > 0 else float("-inf")


def main():
    deps = technicien.require_ready()
    sr = technicien.SAMPLE_RATE
    part = regisseur.parse(MONDIAL)
    pistes = dispatcher.split(part)

    with tempfile.TemporaryDirectory(prefix="demo_mix3_") as wd:
        stems = [pupitre.render(p, sf2_path=deps["soundfont"]["path"],
                                fluidsynth_bin=deps["fluidsynth"]["path"],
                                work_dir=wd, sample_rate=sr) for p in pistes]

        perc_idx = next(s.piste.index for s in stems if s.piste.pupitre == "percussions")

        old_fn = lambda s: chef._GAIN_TABLE.get(s.piste.pupitre, 1.0)
        bus_old, c_old = _mix_with(stems, old_fn)
        bus_new, c_new = _mix_with(stems, chef.role_gain)

        m_old = _measure(bus_old, c_old, stems, perc_idx)
        m_new = _measure(bus_new, c_new, stems, perc_idx)

        OUT.mkdir(exist_ok=True)
        e_old = _export_master(bus_old, sr, "MONDIAL2026_mix3_AVANT")
        e_new = _export_master(bus_new, sr, "MONDIAL2026_mix3_APRES")

    def show(titre, m, e):
        print(f"\n=== {titre} ===")
        print(f"  master: {Path(e['path']).name}")
        print(f"  peak={e['peak']:.4f} ({e['peak_dbfs']:.2f} dBFS)  clip={e['n_clip']}  "
              f"loudness={e['loudness'].get('method')} "
              f"in={e['loudness'].get('input_lufs', 'n/a')}")
        print("  rms par pupitre (gaine+panne dans le mix) :")
        for idx, d in sorted(m["par_pupitre"].items()):
            mark = "  <-- DERBOUKA" if d["pupitre"] == "percussions" else ""
            print(f"    idx{idx} {d['pupitre']:18s} gain={d['gain']:.3f}  "
                  f"rms={d['rms_db']:7.2f}dB  rel_au_mix={d['rel']:+6.2f}dB{mark}")
        print(f"  rms relatif percu/mix (lineaire) = {m['percu_rel_lin']:.4f}")

    show("AVANT (table fixe : percu 0.85)", m_old, e_old)
    show("APRES (MIX-3 : percu 1.12 + graves +1.5dB)", m_new, e_new)

    ratio = m_new["percu_rel_lin"] / m_old["percu_rel_lin"]
    print("\n=== PREUVE ===")
    print(f"  percu rel/mix : AVANT={m_old['percu_rel_lin']:.4f} -> "
          f"APRES={m_new['percu_rel_lin']:.4f}  ({ratio:.2f}x)  "
          f"=> derbouka {'DEVANT' if ratio > 1 else 'PAS remontee'}")
    print(f"  clipping APRES : {e_new['n_clip']} echantillon(s)  "
          f"peak={e_new['peak_dbfs']:.2f} dBFS  => "
          f"{'PROPRE' if e_new['n_clip'] == 0 else 'CLIPPE'}")
    print("  honnetete : niveau seul reequilibre ; timbre derbouka reste GM.")


if __name__ == "__main__":
    main()
