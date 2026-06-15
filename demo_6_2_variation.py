"""Demo Brique 6.2 : variation thematique du retour (A' varie vs reprise exacte).

HONNETE : variation ALGORITHMIQUE DETERMINISTE = transposition d'octave (+/-12)
d'une proportion `intensite` des notes de A', choisie par random.Random(graine).
La pitch-class est inchangee -> l'accord de chaque mesure est preserve par
construction (0 faute). Le rythme de A' reste celui de A (seule la hauteur d'octave
bouge). Pas de developpement thematique savant : une transformation simple et sure.

Meme piece ABA' que la demo 6.1 (memes grilles/graines) en DEUX versions :
  - reprise exacte (intensite_variation=0)         -> doit redonner 521bc4dc...
  - variee        (intensite_variation=0.3, graine 42) -> A' varie, fenetre 0<d(A',A)<d(B,A)
Rendu audio avec expressivite 5A (seed 2024) en option.
"""

import hashlib
from pathlib import Path

from studio import audio_verite, composition, studio
from studio.expressivite import ProfilExpressif
from studio.skills import compositeur

GRILLE_A = list(compositeur.GRILLE_RE_MINEUR)
GRILLE_B = [
    ("F", frozenset({5, 9, 0})),
    ("C", frozenset({0, 4, 7})),
    ("Bb", frozenset({10, 2, 5})),
    ("F", frozenset({5, 9, 0})),
]
MES_A, MES_B, GRAINE = 8, 8, 7
TEMPO, SIG = 92.0, (4, 4)
INTENSITE, GRAINE_VAR = 0.3, 42
SHA_6_1 = "521bc4dc5a520fd79dde9910db91bdd48d0e16d0957638725a25bb300337887a"
OUT = Path("output")
OUT.mkdir(exist_ok=True)


def sha_fichier(p: Path) -> str:
    return hashlib.sha256(p.read_bytes()).hexdigest()


def melo(midi, t0, t1, nom="Violon I"):
    inst = next(i for i in midi.instruments if i.name == nom)
    ns = [n for n in inst.notes if t0 - 1e-3 <= n.start < t1 - 1e-3]
    return [n.pitch for n in sorted(ns, key=lambda n: (n.start, n.pitch))]


def hamming(a, b):
    return sum(1 for x, y in zip(a, b) if x != y) + abs(len(a) - len(b))


def main() -> None:
    plan_exact = composition.plan_ternaire(GRILLE_A, GRILLE_B, MES_A, MES_B, GRAINE)
    plan_varie = composition.plan_ternaire(
        GRILLE_A, GRILLE_B, MES_A, MES_B, GRAINE,
        intensite_variation=INTENSITE, graine_variation=GRAINE_VAR,
    )

    p_exact = OUT / "variation_exacte.mid"
    composition.composer_structure(plan_exact, tempo=TEMPO, sortie=p_exact)
    sha_exact = sha_fichier(p_exact)

    p_var = OUT / f"variation_seed{GRAINE_VAR}.mid"
    midi_var = composition.composer_structure(plan_varie, tempo=TEMPO, sortie=p_var)
    sha_var1 = sha_fichier(p_var)
    p_var2 = OUT / f"variation_seed{GRAINE_VAR}_run2.mid"
    composition.composer_structure(plan_varie, tempo=TEMPO, sortie=p_var2)
    sha_var2 = sha_fichier(p_var2)

    durA = composition.duree_section_s(MES_A, TEMPO, SIG)
    durB = composition.duree_section_s(MES_B, TEMPO, SIG)
    A = melo(midi_var, 0.0, durA)
    B = melo(midi_var, durA, durA + durB)
    Ap = melo(midi_var, durA + durB, durA + durB + durA)
    d_ap, d_b = hamming(Ap, A), hamming(B, A)

    grille = composition.grille_assemblee(plan_varie, SIG)
    total, fautes, _ = compositeur.verifier_harmonie(p_var, grille)

    profil = ProfilExpressif(seed=2024, rubato_ralenti_fin_pct=0.06, art_legato=0.5)
    r_exact = studio.render(p_exact, basename="variation_exacte", out_dir=OUT, profil_expressif=profil)
    r_var = studio.render(p_var, basename=f"variation_seed{GRAINE_VAR}", out_dir=OUT, profil_expressif=profil)
    n_exact = audio_verite.niveau(r_exact["master_path"])
    n_var = audio_verite.niveau(r_var["master_path"])

    print("=== VARIATION ALGORITHMIQUE DETERMINISTE (transposition d'octave contrainte a l'accord) ===")
    print(f"plan ABA' | quatuor | {SIG[0]}/{SIG[1]} | tempo {TEMPO} | A,A' graine {GRAINE} | B graine {GRAINE+100}")
    print(f"variation : intensite {INTENSITE}, graine {GRAINE_VAR}")

    print("\n=== SHA256 MIDI ===")
    print(f"exacte (int=0) : {sha_exact}")
    print(f"variee run1    : {sha_var1}")
    print(f"variee run2    : {sha_var2}")
    print(f"NEUTRALITE exacte == 6.1 (521bc4dc...) : {'oui' if sha_exact == SHA_6_1 else 'NON'}")
    print(f"variee != exacte (la couche agit)      : {'oui' if sha_var1 != sha_exact else 'NON'}")
    print(f"variee run1 == run2 (reproductible)    : {'oui' if sha_var1 == sha_var2 else 'NON'}")

    print("\n=== FENETRE DE VARIATION (distances de pitches, melodie) ===")
    print(f"d(A_exact, A) = 0  (reference)")
    print(f"d(A', A)      = {d_ap}   (variation)")
    print(f"d(B,  A)      = {d_b}   (contraste)")
    print(f"fenetre 0 < d(A',A) < d(B,A) : {'oui' if 0 < d_ap < d_b else 'NON'}")

    print("\n=== HARMONIE & RENDU (run reel) ===")
    print(f"fautes harmoniques (piece variee) : {fautes} / {total} notes")
    print(f"exacte : rms={n_exact['rms_dbfs']:.2f} dBFS  peak={n_exact['peak_dbfs']:.2f} dBFS  -> {r_exact['master_path']}")
    print(f"variee : rms={n_var['rms_dbfs']:.2f} dBFS  peak={n_var['peak_dbfs']:.2f} dBFS  -> {r_var['master_path']}")


if __name__ == "__main__":
    main()
