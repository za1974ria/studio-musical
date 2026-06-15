"""Demo Brique 6.0 : composition algorithmique deterministe -> MIDI -> rendu audible.

HONNETE : generation ALGORITHMIQUE deterministe (mouvement pilote par Fibonacci
decale par une graine, chaque note contrainte a l'accord de sa mesure, 0 faute
harmonique verifiee). Ce n'est pas une "composition de maitre" : une partition
correcte, reproductible au hash, et reellement jouable.

Parametres documentes en clair :
  ensemble = quatuor a cordes | tonalite = ré mineur | signature 4/4
  graine = 7 | nb_mesures = 12 | tempo = 92 bpm
Le rendu audio utilise EN PLUS un profil expressif 5A (seed 2024) pour la jouer
avec souffle/rubato (option, n'altere pas le MIDI compose).
"""

import hashlib
from pathlib import Path

from studio import audio_verite, composition
from studio.expressivite import ProfilExpressif

GRAINE = 7
NB_MESURES = 12
TONALITE = "ré mineur"
TEMPO = 92.0
OUT = Path("output")
OUT.mkdir(exist_ok=True)


def sha_fichier(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def main() -> None:
    mid_path = OUT / f"compo_seed{GRAINE}.mid"

    # --- Composition (2 runs meme graine -> SHA256 identiques) ---
    _, comp1 = composition.composer_detaille(
        tonalite=TONALITE, graine=GRAINE, nb_mesures=NB_MESURES, tempo=TEMPO,
        ensemble="quatuor", sortie=mid_path,
    )
    sha_run1 = sha_fichier(mid_path)
    mid_path2 = OUT / f"compo_seed{GRAINE}_run2.mid"
    _, comp2 = composition.composer_detaille(
        tonalite=TONALITE, graine=GRAINE, nb_mesures=NB_MESURES, tempo=TEMPO,
        ensemble="quatuor", sortie=mid_path2,
    )
    sha_run2 = sha_fichier(mid_path2)

    # --- Rendu audible via la chaine (avec expressivite 5A en option) ---
    resultat, comp = composition.rendre_composition(
        basename=f"compo_seed{GRAINE}", out_dir=OUT,
        tonalite=TONALITE, graine=GRAINE, nb_mesures=NB_MESURES, tempo=TEMPO,
        ensemble="quatuor",
        profil_expressif=ProfilExpressif(seed=2024, rubato_ralenti_fin_pct=0.06, art_legato=0.5),
    )
    niveau = audio_verite.niveau(resultat["master_path"])

    print("=== COMPOSITION ALGORITHMIQUE DETERMINISTE (perimetre honnete) ===")
    print(f"ensemble    : {comp.ensemble_nom}")
    print(f"tonalite    : {comp.tonalite}   signature : {comp.signature[0]}/{comp.signature[1]}")
    print(f"graine      : {comp.graine}   tempo : {comp.tempo} bpm")
    print(f"grille      : {' '.join(comp.grille)}")
    print(f"mesures     : {comp.mesures}   voix : {comp.voix}   notes : {comp.notes}")
    print(f"fautes harmoniques (auto-verif) : {comp.fautes_harmoniques}")

    print("\n=== DETERMINISME (SHA256 du .mid, 2 runs meme graine) ===")
    print(f"run1 : {sha_run1}")
    print(f"run2 : {sha_run2}")
    print(f"run1 == run2 : {'oui' if sha_run1 == sha_run2 else 'NON'}")

    print("\n=== RENDU AUDIBLE (run reel) ===")
    print(f"master : {resultat['master_path']}")
    print(f"duree  : {resultat['duration_s']:.2f} s")
    print(f"rms={niveau['rms_dbfs']:.2f} dBFS  peak={niveau['peak_dbfs']:.2f} dBFS")


if __name__ == "__main__":
    main()
