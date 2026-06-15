#!/usr/bin/env python
"""correcteur_cli.py — CLI du skill `correcteur` (gardien de la justesse harmonique).

Prend un MIDI quelconque, détecte les notes hors de l'accord de leur mesure, les
corrige vers la note juste la plus proche, AFFICHE un rapport transparent de
chaque correction, écrit <nom>_corrige.mid (l'original n'est jamais touché), puis
rappelle la commande pour le jouer.

Usage :
    ./venv/bin/python tools/correcteur_cli.py input/ma_piece.mid
    ./venv/bin/python tools/correcteur_cli.py input/ma_piece.mid --grille "Dm Gm A Dm Bb Gm A Dm"

PRINCIPE : aucune donnée fabriquée. Si la grille n'est pas fournie, elle est
DÉDUITE et AFFICHÉE pour validation (source « déduite »). Si la vérification
post-écriture échoue, l'exception remonte et le CLI sort en code != 0.
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from studio.skills import correcteur  # noqa: E402


def main() -> int:
    parser = argparse.ArgumentParser(
        description="Corrige les notes hors harmonie d'un MIDI (rapport transparent)."
    )
    parser.add_argument("midi", help="chemin du MIDI à corriger")
    parser.add_argument("--grille", default=None,
                        help='grille d\'accords fournie, ex. "Dm Gm A Dm Bb Gm A Dm" '
                             "(sinon la grille est DÉDUITE puis affichée)")
    parser.add_argument("--sortie", default=None,
                        help="chemin du MIDI corrigé (défaut: <nom>_corrige.mid)")
    args = parser.parse_args()

    grille_accords = None
    if args.grille:
        try:
            grille_accords = correcteur.parser_grille(args.grille.split())
        except ValueError as exc:
            print(f"\nÉCHEC — grille illisible :\n  {exc}", file=sys.stderr)
            return 1

    try:
        res = correcteur.corriger(args.midi, grille_accords=grille_accords, sortie=args.sortie)
    except (ValueError, RuntimeError) as exc:
        print(f"\nÉCHEC — correction refusée :\n  {exc}", file=sys.stderr)
        return 1

    print("== CORRECTEUR — gardien de la justesse harmonique ==")
    print(f"Source MIDI    : {res['chemin_origine']}")
    print(f"Grille ({res['source_grille']:>7}): {' '.join(res['grille_noms'])}")
    if res["source_grille"] == "déduite":
        print("  (grille DÉDUITE des basses + temps forts — à valider ; "
              "fournissez --grille pour imposer la vôtre)")
    print()
    print(f"Notes analysées : {res['n_notes']}")
    if res["deja_juste"]:
        print("CORRECTIONS     : 0 — déjà harmoniquement juste. Rien à corriger.")
    else:
        print(f"CORRECTIONS     : {res['n_corrigees']} corrigée(s), "
              f"{res['n_inchangees']} inchangée(s)")
        print()
        for c in res["corrections"]:
            print(f"  mesure {c['mesure']:>2}, {c['voix']}: "
                  f"{c['nom_avant']}({c['pitch_avant']}) -> {c['nom_apres']}({c['pitch_apres']}), "
                  f"hors accord {c['accord']} {c['accord_pcs']}")
    print()
    print(f"MIDI corrigé    : {res['chemin_corrige']}")
    print(f"  fautes après  : {res['fautes_apres']}  (vérif réelle, relecture du fichier)")
    print(f"  sha256 origine: {res['sha256_origine']}")
    print(f"  sha256 corrigé: {res['sha256_corrige']}")
    print("\nÉTAT : SUCCÈS RÉEL — MIDI corrigé produit et vérifié (0 faute). "
          "Fichier d'origine intact.")

    rel = Path(res["chemin_corrige"])
    try:
        rel = rel.relative_to(REPO_ROOT)
    except ValueError:
        pass
    print("\nPour le jouer (audio master + PDF) :")
    print(f"  ./venv/bin/python jouer.py {rel}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
