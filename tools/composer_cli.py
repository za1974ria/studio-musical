#!/usr/bin/env python
"""composer_cli.py — CLI du skill `compositeur`.

Génère une pièce algorithmique HARMONIQUEMENT JUSTE dans input/<nom>.mid via
studio.skills.compositeur.composer(), affiche un rapport honnête (faits vérifiés
sur le fichier réellement écrit), puis rappelle la commande pour la jouer.

Usage :
    ./venv/bin/python tools/composer_cli.py --nom ma_piece --mesures 8

PRINCIPE : aucune donnée fabriquée. Si la vérification harmonique post-écriture
échoue, le skill lève et le CLI sort en code != 0 (échec déclaré).
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from studio.skills import compositeur  # noqa: E402


def main() -> int:
    parser = argparse.ArgumentParser(
        description="Génère un quatuor à cordes algorithmique harmoniquement juste."
    )
    parser.add_argument("--nom", default="demo_quatuor",
                        help="nom de base du MIDI écrit dans input/ (défaut: demo_quatuor)")
    parser.add_argument("--mesures", type=int, default=8,
                        help="nombre de mesures (défaut: 8)")
    parser.add_argument("--tonalite", default="ré mineur",
                        help="tonalité, pour la cadence finale (défaut: « ré mineur »)")
    parser.add_argument("--graine", type=int, default=0,
                        help="graine de la suite de Fibonacci (défaut: 0)")
    parser.add_argument("--tempo", type=float, default=92.0,
                        help="tempo en BPM (défaut: 92)")
    args = parser.parse_args()

    sortie = compositeur.DEFAULT_INPUT / f"{args.nom}.mid"

    try:
        comp = compositeur.composer(
            tonalite=args.tonalite,
            grille_accords=compositeur.GRILLE_RE_MINEUR,
            graine_algorithme=args.graine,
            nb_mesures=args.mesures,
            tempo=args.tempo,
            sortie=sortie,
        )
    except (ValueError, RuntimeError) as exc:
        print(f"\nÉCHEC — composition refusée :\n  {exc}", file=sys.stderr)
        return 1

    print("== COMPOSITEUR — quatuor à cordes algorithmique (harmoniquement juste) ==")
    print(f"Tonalité       : {comp.tonalite}")
    print(f"Grille accords : {' '.join(comp.grille)}")
    print(f"Suite (graine) : Fibonacci (graine={comp.graine})")
    print(f"Tempo          : {comp.tempo:g} BPM")
    print(f"MIDI écrit     : {comp.chemin}")
    print(f"  voix         : {comp.voix} (Violon I/II GM40, Alto GM41, Violoncelle GM42)")
    print(f"  notes        : {comp.notes}")
    print(f"  mesures      : {comp.mesures}  (downbeats MIDI réels)")
    print(f"  fautes harm. : {comp.fautes_harmoniques}  (vérif réelle, relecture du fichier)")
    print(f"  sha256       : {comp.sha256}")
    print("\nÉTAT : SUCCÈS RÉEL — MIDI produit et vérifié (0 faute harmonique).")
    rel = Path(comp.chemin)
    try:
        rel = rel.relative_to(REPO_ROOT)
    except ValueError:
        pass
    print(f"\nPour le jouer (audio master + PDF) :")
    print(f"  ./venv/bin/python jouer.py {rel}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
