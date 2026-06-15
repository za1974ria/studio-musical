#!/usr/bin/env python
"""demo_k155.py — DEMO OBLIGATOIRE.

Mozart K155 mvt1 (corpus music21) -> export MIDI -> studio.render() ->
output/k155_master.wav + stems par pupitre. Rend DEUX fois pour prouver le
determinisme (meme SHA256). N'imprime que des faits verifies.
"""

import hashlib
import tempfile
from pathlib import Path

import soundfile as sf
from music21 import corpus

from studio import HONEST_LABEL, studio

REPO_ROOT = Path(__file__).resolve().parent
OUTPUT = REPO_ROOT / "output"


def sha256(path: str) -> str:
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def main() -> None:
    print("Etat reel des dependances :")
    deps = studio.check()
    print(f"  fluidsynth : {deps['fluidsynth']['path']} ({deps['fluidsynth']['version']})")
    print(f"  soundfont  : {deps['soundfont']['path']}")
    print(f"  all_ready  : {deps['all_ready']}")

    # 1. Corpus -> MIDI.
    score = corpus.parse("mozart/k155/movement1.mxl")
    with tempfile.TemporaryDirectory() as td:
        mid = Path(td) / "k155_mvt1.mid"
        score.write("midi", fp=str(mid))

        # 2. Rendu officiel dans output/.
        r1 = studio.render(mid, basename="k155", out_dir=OUTPUT)

        # 3. Second rendu (temp) pour preuve de determinisme.
        r2 = studio.render(mid, basename="k155_check", out_dir=Path(td))

    info = sf.info(r1["master_path"])
    print("\nRendu :")
    print(f"  master      : {r1['master_path']}")
    print(f"  duree       : {info.frames / info.samplerate:.2f} s")
    print(f"  sample rate : {info.samplerate} Hz, {info.channels} canaux")
    print(f"  stems       : {r1['n_stems']}")
    for sp in r1["stem_paths"]:
        print(f"    - {Path(sp).name}")
    print(f"  loudness    : {r1['loudness']['method']}")
    print("\nDeterminisme :")
    print(f"  SHA256 rendu #1 : {r1['master_sha256']}")
    print(f"  SHA256 rendu #2 : {r2['master_sha256']}")
    print(f"  identiques      : {r1['master_sha256'] == r2['master_sha256']}")
    print(f"\nLABEL : {HONEST_LABEL}")


if __name__ == "__main__":
    main()
