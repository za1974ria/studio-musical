#!/usr/bin/env python
"""demo_mix1_spatialisation.py — DEMO A/B de la Brique MIX-1.

Rend le quatuor ENCOURAGEMENT en DEUX masters dans output/ :
  - AVANT : placement actuel par FAMILLE (les 4 cordes au meme pan -0.40) ;
  - APRES : placement PAR VOIX (etalement quatuor deterministe).

Prouve, chiffres reels a l'appui (rien de suppose) : la version APRES a une
vraie largeur stereo (correlation L/R << 1) alors que l'AVANT est quasi-mono
(correlation ~ 1). Les stems mono sont rendus UNE fois et reutilises pour les
deux mixes : la SEULE difference est le pan par voix.

HONNETETE : c'est un placement spatial DETERMINISTE de type quatuor (aigu a
gauche -> grave a droite), PAS une vraie prise de son acoustique.
"""

import statistics
from pathlib import Path

import numpy as np
import soundfile as sf

from studio import chef, dispatcher, ingenieur, pupitre, regisseur, technicien
from studio.chef import _GAIN_TABLE, _PAN_TABLE, _pan_gains, voice_pans

REPO = Path(__file__).resolve().parent
OUTPUT = REPO / "output"
SOURCE = REPO / "input" / "ENCOURAGEMENT.mid"


def _mix_par_famille(stems):
    """Reproduit l'ANCIEN comportement : pan/gain au niveau famille (avant MIX-1)."""
    n = max(s.audio.shape[0] for s in stems)
    bus = np.zeros((n, 2), dtype=np.float64)
    for s in stems:
        g = _GAIN_TABLE.get(s.piste.pupitre, 1.0)
        gl, gr = _pan_gains(_PAN_TABLE.get(s.piste.pupitre, 0.0))
        m = s.audio
        bus[: len(m), 0] += m * g * gl
        bus[: len(m), 1] += m * g * gr
    return bus, stems[0].sample_rate


def _mesures(master_path):
    audio, sr = sf.read(str(master_path), dtype="float64", always_2d=True)
    L, R = audio[:, 0], audio[:, 1]
    corr = float(np.corrcoef(L, R)[0, 1])
    mono = audio.mean(axis=1)
    peak = float(np.max(np.abs(mono)))
    rms = float(np.sqrt(np.mean(mono ** 2)))
    db = lambda x: 20 * np.log10(x) if x > 0 else float("-inf")
    rms_l = db(float(np.sqrt(np.mean(L ** 2))))
    rms_r = db(float(np.sqrt(np.mean(R ** 2))))
    return dict(corr=corr, peak=db(peak), rms=db(rms), rms_l=rms_l, rms_r=rms_r)


def main():
    deps = technicien.require_ready()
    sf2, fb = deps["soundfont"]["path"], deps["fluidsynth"]["path"]
    print(f"Source : {SOURCE}")

    part = regisseur.parse(SOURCE)
    pistes = dispatcher.split(part)

    # Rendu des stems mono UNE seule fois (identiques pour les deux mixes).
    import tempfile
    stems = []
    with tempfile.TemporaryDirectory() as wd:
        for p in pistes:
            stems.append(pupitre.render(p, sf2_path=sf2, fluidsynth_bin=fb,
                                        work_dir=wd, sample_rate=44100))

        # Pans des deux versions.
        pans_apres = voice_pans(stems)
        print("\nPLACEMENT PAR VOIX :")
        print(f"  {'voix':14}{'prog':>5}{'median':>8}{'pan AVANT':>11}{'pan APRES':>11}")
        for s in sorted(stems, key=lambda s: s.piste.index):
            med = statistics.median([n.pitch for n in s.piste.instrument.notes])
            avant = _PAN_TABLE.get(s.piste.pupitre, 0.0)
            print(f"  {s.piste.instrument_name:14}{s.piste.program:>5}{med:>8.0f}"
                  f"{avant:>+11.2f}{pans_apres[s.piste.index]:>+11.2f}")

        # AVANT : mix par famille.
        bus_av, sr = _mix_par_famille(stems)
        r_av = ingenieur.export(bus=bus_av, sample_rate=sr, stems=stems,
                                out_dir=OUTPUT, basename="ENCOURAGEMENT_mix1_AVANT")
        # APRES : mix par voix (chef MIX-1).
        bus_ap, sr2 = chef.mix(stems)
        r_ap = ingenieur.export(bus=bus_ap, sample_rate=sr2, stems=stems,
                                out_dir=OUTPUT, basename="ENCOURAGEMENT_mix1_APRES")

    m_av = _mesures(r_av.master_path)
    m_ap = _mesures(r_ap.master_path)
    print("\nMESURES MASTER (chiffres reels) :")
    print(f"  {'':18}{'AVANT (famille)':>18}{'APRES (par voix)':>18}")
    print(f"  {'correlation L/R':18}{m_av['corr']:>18.4f}{m_ap['corr']:>18.4f}")
    print(f"  {'rms canal L dBFS':18}{m_av['rms_l']:>18.2f}{m_ap['rms_l']:>18.2f}")
    print(f"  {'rms canal R dBFS':18}{m_av['rms_r']:>18.2f}{m_ap['rms_r']:>18.2f}")
    print(f"  {'rms mono dBFS':18}{m_av['rms']:>18.2f}{m_ap['rms']:>18.2f}")
    print(f"  {'peak dBFS':18}{m_av['peak']:>18.2f}{m_ap['peak']:>18.2f}")
    print(f"\n  master AVANT : {r_av.master_path}")
    print(f"  master APRES : {r_ap.master_path}")

    verdict = "OUI" if (m_av["corr"] > 0.95 and m_ap["corr"] < 0.9) else "A VERIFIER"
    print(f"\nLargeur stereo reelle gagnee (AVANT quasi-mono ~1, APRES << 1) : {verdict}")
    print("HONNETE : placement deterministe de type quatuor, pas une prise de son reelle.")


if __name__ == "__main__":
    main()
