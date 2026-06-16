"""repersister_compos_studio.py — BRIQUE 6.2.1 (Phase 4, APPLICATION RÉELLE).

Re-persiste dans le VRAI catalogue galerie (web/catalogue.json) les métadonnées
musicales RÉELLES des compositions studio déjà présentes dans output/, avec leur
forme connue (« ABA' »). Faits réels uniquement ; AUCUNE intention inventée (laissée
null) : la galerie affichera les FAITS (« ré mineur · ABA' · graine 7 »), pas une
intention fabriquée.

Déterministe : on régénère la Composition par composer_structure_detaille (même plan,
mêmes paramètres que les démos 6.1/6.2) -> mêmes faits et même sha que les masters
existants. Idempotent : ré-exécuter ne crée pas de doublon.

Usage : python tools/repersister_compos_studio.py
"""

import json
import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from studio import composition  # noqa: E402
from studio.skills import bibliothecaire as B  # noqa: E402
from studio.skills import compositeur  # noqa: E402

# ── Plan ABA' commun aux démos 6.1 / 6.2 (mêmes grilles/graines -> mêmes masters) ──
GRILLE_A = list(compositeur.GRILLE_RE_MINEUR)
GRILLE_B = [
    ("F", frozenset({5, 9, 0})),
    ("C", frozenset({0, 4, 7})),
    ("Bb", frozenset({10, 2, 5})),
    ("F", frozenset({5, 9, 0})),
]
MES_A, MES_B, GRAINE, TEMPO = 8, 8, 7, 92.0

# (basename, plan, forme)
CIBLES = [
    ("structure_seed7",
     composition.plan_ternaire(GRILLE_A, GRILLE_B, MES_A, MES_B, GRAINE),
     "ABA'"),
    ("variation_exacte",
     composition.plan_ternaire(GRILLE_A, GRILLE_B, MES_A, MES_B, GRAINE),
     "ABA'"),
    ("variation_seed42",
     composition.plan_ternaire(GRILLE_A, GRILLE_B, MES_A, MES_B, GRAINE,
                               intensite_variation=0.3, graine_variation=42),
     "ABA'"),
]

_CHAMPS = ("intention", "ensemble", "signature", "mode", "tonalite", "grille",
           "forme", "graine", "sha256_compose")


def _snapshot(catalogue_path):
    par_nom = {}
    if Path(catalogue_path).is_file():
        for e in json.loads(Path(catalogue_path).read_text(encoding="utf-8")):
            par_nom[e["nom"]] = e
    return par_nom


def _ligne(nom, e):
    if e is None:
        return f"  {nom}: ABSENT du catalogue"
    vals = {c: e.get(c) for c in _CHAMPS}
    return f"  {nom}: " + " | ".join(f"{c}={vals[c]!r}" for c in _CHAMPS)


def main():
    cat = B.CATALOGUE_PATH
    avant = _snapshot(cat)

    print("=== AVANT (catalogue réel) ===")
    for nom, _, _ in CIBLES:
        print(_ligne(nom, avant.get(nom)))

    for basename, plan, forme in CIBLES:
        _, comp = composition.composer_structure_detaille(plan, tempo=TEMPO)
        entree = composition.persister_metadonnees(comp, basename, forme=forme)
        assert comp.fautes_harmoniques == 0, f"{basename}: harmonie non vérifiée !"

    apres = _snapshot(cat)
    print("\n=== APRÈS (catalogue réel, faits persistés) ===")
    for nom, _, _ in CIBLES:
        print(_ligne(nom, apres.get(nom)))

    print("\n=== DELTA null -> réel ===")
    for nom, _, _ in CIBLES:
        a, b = avant.get(nom, {}), apres.get(nom, {})
        changes = [c for c in _CHAMPS if a.get(c) != b.get(c)]
        print(f"  {nom}: champs passés null->réel : {changes or 'aucun'}")


if __name__ == "__main__":
    main()
