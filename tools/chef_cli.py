#!/usr/bin/env python
"""chef_cli.py — CLI du skill `chef` (chef d'orchestre, interprétation déterministe).

Prend un MIDI harmoniquement juste et règle son EXÉCUTION (nuances liées à la
tension, équilibre des voix, articulations, respiration), AFFICHE le plan
d'interprétation transparent, écrit <nom>_interprete.mid (l'original n'est jamais
touché, aucune hauteur changée), puis rappelle la commande pour le jouer.

Usage :
    ./venv/bin/python tools/chef_cli.py input/ma_piece.mid
    ./venv/bin/python tools/chef_cli.py input/ma_piece.mid --grille "Dm Dm Gm Bb Bb Bb A Dm"

PRINCIPE : aucune donnée fabriquée. Sans --grille, la grille est DÉDUITE et
affichée. Si une hauteur changeait, l'exception remonte et le CLI sort != 0.
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from studio.skills import chef, correcteur  # noqa: E402


def main() -> int:
    parser = argparse.ArgumentParser(
        description="Règle l'interprétation d'un MIDI (nuances, équilibre, articulation, respiration)."
    )
    parser.add_argument("midi", help="chemin du MIDI à interpréter")
    parser.add_argument("--grille", default=None,
                        help='grille d\'accords fournie, ex. "Dm Dm Gm Bb Bb Bb A Dm" '
                             "(sinon la grille est DÉDUITE puis affichée)")
    parser.add_argument("--sortie", default=None,
                        help="chemin du MIDI interprété (défaut: <nom>_interprete.mid)")
    args = parser.parse_args()

    grille_accords = None
    if args.grille:
        try:
            grille_accords = correcteur.parser_grille(args.grille.split())
        except ValueError as exc:
            print(f"\nÉCHEC — grille illisible :\n  {exc}", file=sys.stderr)
            return 1

    try:
        res = chef.interpreter(args.midi, grille_accords=grille_accords, sortie=args.sortie)
    except (ValueError, RuntimeError) as exc:
        print(f"\nÉCHEC — interprétation refusée :\n  {exc}", file=sys.stderr)
        return 1

    print("== CHEF D'ORCHESTRE — plan d'interprétation (déterministe, justifié) ==")
    print(f"Source MIDI    : {res['chemin_origine']}")
    print(f"Grille ({res['source_grille']:>7}): {' '.join(res['grille_noms'])}")
    if res["source_grille"] == "déduite":
        print("  (grille DÉDUITE — fournissez --grille pour imposer la vôtre)")
    print()
    print("NUANCES par mesure (vélocité liée à la tension harmonique) :")
    for p in res["plan_nuances"]:
        print(f"  mesure {p['mesure']:>2} : {p['raison']}")
    print()
    a = res["articulations"]
    print(f"ARTICULATION (seuil = noire {a['seuil_s']:g}s) : "
          f"{a['legato']} legato (notes longues, ~98%), "
          f"{a['detache']} détaché (notes courtes, ~85%)")
    print()
    if res["respirations"]:
        print("RESPIRATION (micro-silence en fin de phrase, jamais la dernière note) :")
        for r in res["respirations"]:
            print(f"  mesure {r['mesure']:>2}, {r['voix']} : -{r['micro_silence_ms']} ms")
    else:
        print("RESPIRATION : aucun point de phrase intermédiaire.")
    print()
    vo, vi = res["velocites_origine"], res["velocites_interprete"]
    print("VÉLOCITÉS (preuve que les nuances vivent) :")
    print(f"  origine    : min {vo['min']}  max {vo['max']}  moy {vo['moy']}")
    print(f"  interprété : min {vi['min']}  max {vi['max']}  moy {vi['moy']}")
    print()
    print(f"MIDI interprété : {res['chemin_interprete']}")
    print(f"  hauteurs changées : {res['n_pitch_changes']}  (0 = aucune fausse note introduite)")
    print(f"  sha256 origine    : {res['sha256_origine']}")
    print(f"  sha256 interprété : {res['sha256_interprete']}")
    print("\nÉTAT : SUCCÈS RÉEL — MIDI interprété produit, 0 hauteur changée. "
          "Fichier d'origine intact.")

    rel = Path(res["chemin_interprete"])
    try:
        rel = rel.relative_to(REPO_ROOT)
    except ValueError:
        pass
    print("\nPour le jouer (audio master + PDF) :")
    print(f"  ./venv/bin/python jouer.py {rel}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
