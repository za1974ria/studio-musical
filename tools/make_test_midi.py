#!/usr/bin/env python
"""make_test_midi.py — fabrique input/test.mid : 4 mesures, une voix.

Do-re-mi-fa-sol simples (C4..G4) en noires, 4/4 a 120 BPM = 16 noires =
4 mesures pleines. Aucune donnee fabriquee cote rendu : ce fichier est une
VRAIE source MIDI deterministe servant de demonstration au point d'entree.
"""

from pathlib import Path

import pretty_midi

REPO_ROOT = Path(__file__).resolve().parent.parent
OUT = REPO_ROOT / "input" / "test.mid"

# 120 BPM -> une noire = 0.5 s. 4/4 -> 4 noires par mesure.
BPM = 120.0
BEAT = 60.0 / BPM  # 0.5 s
# do re mi fa sol (C4 D4 E4 F4 G4)
GAMME = [60, 62, 64, 65, 67]


def main() -> None:
    pm = pretty_midi.PrettyMIDI(initial_tempo=BPM)
    piano = pretty_midi.Instrument(program=0, name="Piano")  # une seule voix
    # 16 noires (4 mesures) en cyclant do-re-mi-fa-sol.
    for i in range(16):
        pitch = GAMME[i % len(GAMME)]
        start = i * BEAT
        note = pretty_midi.Note(velocity=80, pitch=pitch, start=start, end=start + BEAT)
        piano.notes.append(note)
    pm.instruments.append(piano)
    OUT.parent.mkdir(parents=True, exist_ok=True)
    pm.write(str(OUT))
    print(f"Ecrit : {OUT} ({OUT.stat().st_size} octets, {len(piano.notes)} notes)")


if __name__ == "__main__":
    main()
