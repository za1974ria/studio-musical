"""Demo Brique 5A.2 : empilement mecanique -> 5A.1 (rubato) -> 5A.2 (articulation).

Rend K155 mvt1 (corpus music21) en versions empilees dans output/ et prouve, par run
reel : (1) la couche articulation ajoute quelque chose (5A.2 != 5A.1) ; (2) NEUTRALITE
byte-exacte de la couche articulation=0 (5A.1 == 8a709803...) ; (3) reproductibilite au
hash (5A.2 run1 == run2). Mesure rms/peak des WAV via audio_verite.
"""

import hashlib
from pathlib import Path

from music21 import corpus

from studio import audio_verite, regisseur, studio
from studio.expressivite import ProfilExpressif, humaniser_partition

SEED = 2024
# SHA256 du MIDI 5A.1 (seed 2024, rubato actif, articulation=0) etabli en Brique 5A.1.
SHA_5A1_REF = "8a70980357d041fbbebd31884f7358a74f4bb9487d40668ca05512cf1f84ce65"

PROFIL_5A1 = lambda: ProfilExpressif(
    seed=SEED, rubato_ralenti_fin_pct=0.06, rubato_pousse_milieu_pct=0.03
)  # articulation par defaut = 0
PROFIL_5A2 = lambda: ProfilExpressif(
    seed=SEED, rubato_ralenti_fin_pct=0.06, rubato_pousse_milieu_pct=0.03,
    art_legato=0.7, art_staccato=0.4,
)

OUT = Path("output")
OUT.mkdir(exist_ok=True)


def sha_mid(midi, path: Path) -> str:
    midi.write(str(path))
    return hashlib.sha256(path.read_bytes()).hexdigest()


def main() -> None:
    src_mid = OUT / "k155_src.mid"
    corpus.parse("mozart/k155/movement1.mxl").write("midi", fp=str(src_mid))
    print(f"source MIDI: {src_mid} ({src_mid.stat().st_size} octets)")

    meca = regisseur.parse(str(src_mid))
    sha_meca = sha_mid(meca.midi, OUT / "k155_meca.mid")

    a1 = regisseur.parse(str(src_mid))
    humaniser_partition(a1.midi, PROFIL_5A1())
    sha_5a1 = sha_mid(a1.midi, OUT / "k155_5A1.mid")

    r1 = regisseur.parse(str(src_mid))
    humaniser_partition(r1.midi, PROFIL_5A2())
    sha_r1 = sha_mid(r1.midi, OUT / "k155_5A2_run1.mid")

    r2 = regisseur.parse(str(src_mid))
    humaniser_partition(r2.midi, PROFIL_5A2())
    sha_r2 = sha_mid(r2.midi, OUT / "k155_5A2_run2.mid")

    w_meca = studio.render(str(src_mid), basename="k155_mecanique", out_dir=OUT)
    w_5a1 = studio.render(str(src_mid), basename="k155_5A1", out_dir=OUT, profil_expressif=PROFIL_5A1())
    w_5a2 = studio.render(str(src_mid), basename=f"k155_5A2_seed{SEED}", out_dir=OUT, profil_expressif=PROFIL_5A2())
    n_meca = audio_verite.niveau(w_meca["master_path"])
    n_5a1 = audio_verite.niveau(w_5a1["master_path"])
    n_5a2 = audio_verite.niveau(w_5a2["master_path"])

    print("\n=== SHA256 MIDI ===")
    print(f"mecanique : {sha_meca}")
    print(f"5A.1 (art=0): {sha_5a1}")
    print(f"5A.2 run1 : {sha_r1}")
    print(f"5A.2 run2 : {sha_r2}")
    print(f"5A.2 != 5A.1 (la couche ajoute qqch)       : {'oui' if sha_r1 != sha_5a1 else 'NON'}")
    print(f"5A.2 run1 == run2 (reproductible)          : {'oui' if sha_r1 == sha_r2 else 'NON'}")
    print(f"NEUTRALITE 5A.1 == ref 5A.1 (8a709803...)  : {'oui' if sha_5a1 == SHA_5A1_REF else 'NON'}")

    print("\n=== NIVEAUX WAV (run reel) ===")
    for label, w, n in (("mecanique", w_meca, n_meca), ("5A.1 rubato", w_5a1, n_5a1), ("5A.2 articul", w_5a2, n_5a2)):
        print(f"{label:13s}: rms={n['rms_dbfs']:7.2f} dBFS  peak={n['peak_dbfs']:7.2f} dBFS  -> {w['master_path']}")


if __name__ == "__main__":
    main()
