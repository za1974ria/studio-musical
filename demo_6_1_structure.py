"""Demo Brique 6.1 : piece structuree ABA' (mise en forme algorithmique deterministe).

HONNETE : ce n'est pas du genie compositionnel — on ASSEMBLE des sections, chacune
generee par le compositeur 6.0 (grille d'accords + graine), concatenees dans le temps.
A' reprend A (meme graine, meme grille) ; B contraste (autre grille + graine decalee).
Tout est deterministe : meme plan -> meme MIDI au hash.

Plan documente en clair :
  A  : grille ré mineur (Dm Gm A Dm Bb Gm A Dm), 8 mesures, graine 7
  B  : grille fa majeur (F C Bb F), 8 mesures, graine 107 (= 7 + 100, contraste)
  A' : reprise de A (grille ré mineur, graine 7)
  ensemble quatuor a cordes | 4/4 | tempo 92 bpm
Rendu audio AVEC profil expressif 5A (seed 2024) en option.
"""

import hashlib
from pathlib import Path

import pretty_midi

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
OUT = Path("output")
OUT.mkdir(exist_ok=True)


def sha_fichier(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def pitches(midi, t0, t1, nom):
    inst = next(i for i in midi.instruments if i.name == nom)
    notes = [n for n in inst.notes if t0 - 1e-3 <= n.start < t1 - 1e-3]
    return [n.pitch for n in sorted(notes, key=lambda n: (n.start, n.pitch))]


def main() -> None:
    plan = composition.plan_ternaire(GRILLE_A, GRILLE_B, MES_A, MES_B, GRAINE)

    mid1 = OUT / f"structure_seed{GRAINE}.mid"
    midi = composition.composer_structure(plan, tonalite="ré mineur", tempo=TEMPO, sortie=mid1)
    sha1 = sha_fichier(mid1)
    mid2 = OUT / f"structure_seed{GRAINE}_run2.mid"
    composition.composer_structure(plan, tonalite="ré mineur", tempo=TEMPO, sortie=mid2)
    sha2 = sha_fichier(mid2)

    durA = composition.duree_section_s(MES_A, TEMPO, SIG)
    durB = composition.duree_section_s(MES_B, TEMPO, SIG)
    melo = "Violon I"
    pa = pitches(midi, 0.0, durA, melo)
    pb = pitches(midi, durA, durA + durB, melo)
    pap = pitches(midi, durA + durB, durA + durB + durA, melo)

    grille = composition.grille_assemblee(plan, SIG)
    total, fautes, _ = compositeur.verifier_harmonie(mid1, grille)
    n_notes = sum(len(i.notes) for i in midi.instruments)

    resultat = studio.render(
        mid1, basename=f"structure_seed{GRAINE}", out_dir=OUT,
        profil_expressif=ProfilExpressif(seed=2024, rubato_ralenti_fin_pct=0.06, art_legato=0.5),
    )
    niveau = audio_verite.niveau(resultat["master_path"])

    print("=== MISE EN FORME ALGORITHMIQUE — FORME TERNAIRE A-B-A' ===")
    for sec in plan:
        print(f"  {sec.nom:3s} : {len(sec.grille_accords)} accords, {sec.nb_mesures} mesures, graine {sec.graine}")
    print(f"ensemble quatuor a cordes | {SIG[0]}/{SIG[1]} | tempo {TEMPO} bpm")
    print(f"duree totale : {midi.get_end_time():.2f} s   notes : {n_notes}   voix : {len(midi.instruments)}")

    print("\n=== DETERMINISME (SHA256 .mid, 2 runs meme plan) ===")
    print(f"run1 : {sha1}")
    print(f"run2 : {sha2}")
    print(f"run1 == run2 : {'oui' if sha1 == sha2 else 'NON'}")

    print("\n=== FORME (sequences de pitches melodie, distance de Hamming) ===")
    ham_aap = sum(1 for x, y in zip(pa, pap) if x != y) + abs(len(pa) - len(pap))
    ham_ab = sum(1 for x, y in zip(pa, pb) if x != y) + abs(len(pa) - len(pb))
    print(f"A' == A : {'oui' if pa == pap else 'NON'}  (distance A/A' = {ham_aap})")
    print(f"B  != A : {'oui' if pb != pa else 'NON'}  (distance A/B   = {ham_ab})")

    print("\n=== HARMONIE & RENDU (run reel) ===")
    print(f"fautes harmoniques (piece assemblee) : {fautes} / {total} notes")
    print(f"master : {resultat['master_path']}")
    print(f"duree  : {resultat['duration_s']:.2f} s   rms={niveau['rms_dbfs']:.2f} dBFS  peak={niveau['peak_dbfs']:.2f} dBFS")


if __name__ == "__main__":
    main()
