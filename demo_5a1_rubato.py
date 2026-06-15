"""Demo A/B/C Brique 5A.1 : mecanique vs 5A (souffle) vs 5A.1 (rubato de phrase).

Rend K155 mvt1 (corpus music21) en TROIS versions dans output/ et prouve, par run
reel, que chaque COUCHE ajoute quelque chose (3 SHA256 MIDI tous differents) et que
le rubato est reproductible au hash (run1 == run2, meme seed). Mesure rms/peak des
3 WAV. Verifie aussi la NEUTRALITE : la couche 5A (rubato=0) doit redonner le hash
MIDI 5A deja etabli (2cbba776...) -> 5A.1 strictement additif.
"""

import hashlib
from pathlib import Path

from music21 import corpus

from studio import audio_verite, regisseur, studio
from studio.expressivite import ProfilExpressif, humaniser_partition

SEED = 2024
# SHA256 du MIDI 5A (seed 2024, rubato=0) etabli lors de la session Brique 5A.
SHA_5A_REF = "2cbba7765c943b0242ba6d2014f231c0c30bbee7c68a96d947dd6c48d924060a"

PROFIL_5A = lambda: ProfilExpressif(seed=SEED)  # rubato par defaut = 0
PROFIL_5A1 = lambda: ProfilExpressif(
    seed=SEED, rubato_ralenti_fin_pct=0.06, rubato_pousse_milieu_pct=0.03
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

    # --- 4 SHA256 MIDI : mecanique / 5A / 5A.1-run1 / 5A.1-run2 ---
    meca = regisseur.parse(str(src_mid))
    sha_meca = sha_mid(meca.midi, OUT / "k155_meca.mid")

    a5 = regisseur.parse(str(src_mid))
    humaniser_partition(a5.midi, PROFIL_5A())
    sha_5a = sha_mid(a5.midi, OUT / "k155_5A.mid")

    r1 = regisseur.parse(str(src_mid))
    humaniser_partition(r1.midi, PROFIL_5A1())
    sha_r1 = sha_mid(r1.midi, OUT / "k155_5A1_run1.mid")

    r2 = regisseur.parse(str(src_mid))
    humaniser_partition(r2.midi, PROFIL_5A1())
    sha_r2 = sha_mid(r2.midi, OUT / "k155_5A1_run2.mid")

    # --- 3 rendus audio ---
    w_meca = studio.render(str(src_mid), basename="k155_mecanique", out_dir=OUT)
    w_5a = studio.render(str(src_mid), basename="k155_humanise_5A", out_dir=OUT, profil_expressif=PROFIL_5A())
    w_r = studio.render(str(src_mid), basename=f"k155_rubato_5A1_seed{SEED}", out_dir=OUT, profil_expressif=PROFIL_5A1())
    n_meca = audio_verite.niveau(w_meca["master_path"])
    n_5a = audio_verite.niveau(w_5a["master_path"])
    n_r = audio_verite.niveau(w_r["master_path"])

    tous_diff = len({sha_meca, sha_5a, sha_r1}) == 3

    print("\n=== SHA256 MIDI ===")
    print(f"mecanique   : {sha_meca}")
    print(f"5A (rub=0)  : {sha_5a}")
    print(f"5A.1 run1   : {sha_r1}")
    print(f"5A.1 run2   : {sha_r2}")
    print(f"3 couches toutes differentes (meca != 5A != 5A.1) : {'oui' if tous_diff else 'NON'}")
    print(f"5A.1 run1 == run2 (reproductible)                 : {'oui' if sha_r1 == sha_r2 else 'NON'}")
    print(f"NEUTRALITE 5A == ref 5A (2cbba776...)             : {'oui' if sha_5a == SHA_5A_REF else 'NON'}")

    print("\n=== NIVEAUX WAV (run reel) ===")
    for label, w, n in (("mecanique", w_meca, n_meca), ("5A souffle", w_5a, n_5a), ("5A.1 rubato", w_r, n_r)):
        print(f"{label:12s}: rms={n['rms_dbfs']:7.2f} dBFS  peak={n['peak_dbfs']:7.2f} dBFS  -> {w['master_path']}")


if __name__ == "__main__":
    main()
