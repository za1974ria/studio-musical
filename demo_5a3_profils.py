"""Demo Brique 5A.3 : orchestre differencie (un temperament par pupitre).

Rend K155 (quatuor : Violin I/II, Viola, Cello) en deux versions et prouve, par run
reel : (1) la couche profils-par-instrument agit (5A.3 != 5A.2) ; (2) NEUTRALITE
byte-exacte profils vide (5A.2 == df9b78e9...) ; (3) reproductibilite au hash
(5A.3 run1 == run2). Affiche, par pupitre, la duree moyenne des notes -> preuve que
les pupitres sont traites differemment. Mesure rms/peak des WAV.

Surcharges 5A.3 (en clair) :
  - "Cello"    : plus pose/legato     -> art_legato 0.95, art_staccato 0.0, ritardando +0.09
  - "Violin I" : plus vif/accentue    -> art_staccato 0.55, art_legato 0.0, accent fort +18
  - "Violin II": vif (legerement moins)-> art_staccato 0.45, accent fort +15
  - "Viola"    : pas de surcharge -> profil global
"""

import hashlib
from pathlib import Path

from music21 import corpus

from studio import audio_verite, regisseur, studio
from studio.expressivite import ProfilExpressif, humaniser_partition

SEED = 2024
# SHA256 du MIDI 5A.2 (seed 2024, rubato + articulation, profils vide) etabli en Brique 5A.2.
SHA_5A2_REF = "df9b78e973a5ebd3f8fa5c413404a90cc08392a2a783ce33b20865f7fdfcc991"

SURCHARGES = {
    "Cello": {"art_legato": 0.95, "art_staccato": 0.0, "rubato_ralenti_fin_pct": 0.09},
    "Violin I": {"art_staccato": 0.55, "art_legato": 0.0, "vel_accent_temps_fort": 18},
    "Violin II": {"art_staccato": 0.45, "vel_accent_temps_fort": 15},
}

PROFIL_5A2 = lambda: ProfilExpressif(
    seed=SEED, rubato_ralenti_fin_pct=0.06, rubato_pousse_milieu_pct=0.03,
    art_legato=0.7, art_staccato=0.4,
)  # profils_instruments vide par defaut
PROFIL_5A3 = lambda: ProfilExpressif(
    seed=SEED, rubato_ralenti_fin_pct=0.06, rubato_pousse_milieu_pct=0.03,
    art_legato=0.7, art_staccato=0.4, profils_instruments=SURCHARGES,
)

OUT = Path("output")
OUT.mkdir(exist_ok=True)


def sha_mid(midi, path: Path) -> str:
    midi.write(str(path))
    return hashlib.sha256(path.read_bytes()).hexdigest()


def durees_par_pupitre(midi):
    return {
        inst.name: sum(n.end - n.start for n in inst.notes) / len(inst.notes)
        for inst in midi.instruments
        if inst.notes
    }


def main() -> None:
    src_mid = OUT / "k155_src.mid"
    corpus.parse("mozart/k155/movement1.mxl").write("midi", fp=str(src_mid))
    print(f"source MIDI: {src_mid} ({src_mid.stat().st_size} octets)")

    a2 = regisseur.parse(str(src_mid))
    humaniser_partition(a2.midi, PROFIL_5A2())
    sha_5a2 = sha_mid(a2.midi, OUT / "k155_5A2.mid")
    dur_5a2 = durees_par_pupitre(a2.midi)

    r1 = regisseur.parse(str(src_mid))
    humaniser_partition(r1.midi, PROFIL_5A3())
    sha_r1 = sha_mid(r1.midi, OUT / "k155_5A3_run1.mid")
    dur_5a3 = durees_par_pupitre(r1.midi)

    r2 = regisseur.parse(str(src_mid))
    humaniser_partition(r2.midi, PROFIL_5A3())
    sha_r2 = sha_mid(r2.midi, OUT / "k155_5A3_run2.mid")

    w_5a2 = studio.render(str(src_mid), basename="k155_5A2", out_dir=OUT, profil_expressif=PROFIL_5A2())
    w_5a3 = studio.render(str(src_mid), basename=f"k155_5A3_seed{SEED}", out_dir=OUT, profil_expressif=PROFIL_5A3())
    n_5a2 = audio_verite.niveau(w_5a2["master_path"])
    n_5a3 = audio_verite.niveau(w_5a3["master_path"])

    print("\n=== SHA256 MIDI ===")
    print(f"5A.2 (vide): {sha_5a2}")
    print(f"5A.3 run1  : {sha_r1}")
    print(f"5A.3 run2  : {sha_r2}")
    print(f"5A.3 != 5A.2 (la couche agit)             : {'oui' if sha_r1 != sha_5a2 else 'NON'}")
    print(f"5A.3 run1 == run2 (reproductible)         : {'oui' if sha_r1 == sha_r2 else 'NON'}")
    print(f"NEUTRALITE 5A.2 == ref 5A.2 (df9b78e9...)  : {'oui' if sha_5a2 == SHA_5A2_REF else 'NON'}")

    print("\n=== DUREE MOYENNE DES NOTES PAR PUPITRE (preuve differenciation) ===")
    for name in dur_5a2:
        tag = " (surcharge)" if name in SURCHARGES else " (global)"
        print(f"{name:11s}{tag:13s}: 5A.2={dur_5a2[name]:.4f}s -> 5A.3={dur_5a3[name]:.4f}s")

    print("\n=== NIVEAUX WAV (run reel) ===")
    for label, w, n in (("5A.2 global", w_5a2, n_5a2), ("5A.3 differencie", w_5a3, n_5a3)):
        print(f"{label:17s}: rms={n['rms_dbfs']:7.2f} dBFS  peak={n['peak_dbfs']:7.2f} dBFS  -> {w['master_path']}")


if __name__ == "__main__":
    main()
