"""Demo A/B Brique 5A : preuve audible + reproductibilite au hash (seed fixe).

Exporte K155 mvt1 (corpus music21) en MIDI stable, puis :
  - rend la version MECANIQUE (sans profil)   -> output/k155_mecanique_master.wav
  - rend la version HUMANISEE (ProfilExpressif, seed fixe) -> output/k155_humanise_seed2024_master.wav
  - SHA256 du .mid mecanique, humanise-run1, humanise-run2 (meme seed)
  - rms/peak dBFS des deux WAV via studio.audio_verite
Tout chiffre provient d'un run reel ; aucun "vert" suppose.
"""

import hashlib
from pathlib import Path

from music21 import corpus

from studio import audio_verite, regisseur, studio
from studio.expressivite import ProfilExpressif, humaniser_partition

SEED = 2024
OUT = Path("output")
OUT.mkdir(exist_ok=True)


def sha_mid(midi, path: Path) -> str:
    midi.write(str(path))
    return hashlib.sha256(path.read_bytes()).hexdigest()


def main() -> None:
    # 1. K155 -> .mid reel stable.
    src_mid = OUT / "k155_src.mid"
    corpus.parse("mozart/k155/movement1.mxl").write("midi", fp=str(src_mid))
    print(f"source MIDI: {src_mid} ({src_mid.stat().st_size} octets)")

    # 2. SHA256 des MIDI : mecanique / humanise-run1 / humanise-run2 (meme seed).
    meca = regisseur.parse(str(src_mid))
    sha_meca = sha_mid(meca.midi, OUT / "k155_meca.mid")

    h1 = regisseur.parse(str(src_mid))
    humaniser_partition(h1.midi, ProfilExpressif(seed=SEED))
    sha_h1 = sha_mid(h1.midi, OUT / "k155_huma_run1.mid")

    h2 = regisseur.parse(str(src_mid))
    humaniser_partition(h2.midi, ProfilExpressif(seed=SEED))
    sha_h2 = sha_mid(h2.midi, OUT / "k155_huma_run2.mid")

    # 3. Rendus audio A/B.
    r_meca = studio.render(str(src_mid), basename="k155_mecanique", out_dir=OUT)
    r_huma = studio.render(
        str(src_mid),
        basename=f"k155_humanise_seed{SEED}",
        out_dir=OUT,
        profil_expressif=ProfilExpressif(seed=SEED),
    )
    n_meca = audio_verite.niveau(r_meca["master_path"])
    n_huma = audio_verite.niveau(r_huma["master_path"])

    print("\n=== SHA256 MIDI ===")
    print(f"mecanique     : {sha_meca}")
    print(f"humanise run1 : {sha_h1}")
    print(f"humanise run2 : {sha_h2}")
    print(f"humanise != mecanique : {'oui' if sha_h1 != sha_meca else 'NON'}")
    print(f"humanise run1 == run2 : {'oui' if sha_h1 == sha_h2 else 'NON'}")

    print("\n=== NIVEAUX WAV (run reel) ===")
    print(f"mecanique : {r_meca['master_path']}")
    print(f"            rms={n_meca['rms_dbfs']:.2f} dBFS  peak={n_meca['peak_dbfs']:.2f} dBFS")
    print(f"humanise  : {r_huma['master_path']}")
    print(f"            rms={n_huma['rms_dbfs']:.2f} dBFS  peak={n_huma['peak_dbfs']:.2f} dBFS")


if __name__ == "__main__":
    main()
