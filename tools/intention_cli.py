#!/usr/bin/env python
"""intention_cli.py — CLI de l'ÉTAGE 2 du compositeur : le TRADUCTEUR D'INTENTION.

Décrivez votre intention en FRANÇAIS LIBRE ; le traducteur AFFICHE chaque mot-clé
reconnu et le paramètre musical qu'il fixe (transparence totale), liste les mots
IGNORÉS honnêtement, puis génère input/<nom>.mid via le moteur déterministe
`compositeur.composer()` et rappelle la commande pour le jouer.

Usage :
    ./venv/bin/python tools/intention_cli.py --nom melancolie \
        "mélancolique, lent, tension qui monte puis se résout"

PRINCIPE : aucune donnée fabriquée. Si la vérification harmonique post-écriture du
compositeur échoue, l'exception remonte et le CLI sort en code != 0.
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from studio.skills import traducteur  # noqa: E402


def main() -> int:
    parser = argparse.ArgumentParser(
        description="Traduit une intention en français libre en une pièce harmoniquement juste."
    )
    parser.add_argument("--nom", default="intention",
                        help="nom de base du MIDI écrit dans input/ (défaut: intention)")
    parser.add_argument("intention", nargs="+",
                        help="intention en français libre (entre guillemets)")
    args = parser.parse_args()

    intention_texte = " ".join(args.intention)

    try:
        res = traducteur.composer_depuis_intention(intention_texte, args.nom)
    except (ValueError, RuntimeError) as exc:
        print(f"\nÉCHEC — traduction/composition refusée :\n  {exc}", file=sys.stderr)
        return 1

    comp = res["composition"]

    print("== TRADUCTEUR D'INTENTION — étage 2 du compositeur ==")
    print(f'Intention      : « {res["intention"]} »')
    print()
    print("TRADUCTION (chaque mot-clé -> son paramètre, déterministe et visible) :")
    for mot, consequence in res["justifications"]:
        print(f"  {mot:<14} -> {consequence}")
    print()
    if res["mots_ignores"]:
        print(f"MOTS IGNORÉS (non reconnus, NON devinés) : {', '.join(res['mots_ignores'])}")
    else:
        print("MOTS IGNORÉS : aucun.")
    print()
    print("PARAMÈTRES EXTRAITS :")
    print(f"  mode         : {res['mode']}  ({res['mode_couleur']})")
    print(f"  tonalité     : {res['tonalite']}")
    print(f"  gamme        : {' '.join(res['gamme_noms'])}")
    print(f"  tempo        : {res['tempo']:g} BPM")
    print(f"  mesures      : {res['nb_mesures']}")
    print(f"  tension      : monte={res['tension_monte']}  résout={res['tension_resout']}  "
          f"instable={res['instable']}")
    f = res["formes"]
    print(f"  formes       : crescendo_global={f['crescendo_global']}  "
          f"vagues={f['vagues']}  suspension={f['suspension']}")
    if res["nuance"] or res["valeurs"]:
        print(f"  transmis chef: nuance={res['nuance']}  valeurs={res['valeurs']}  "
              f"(exploitation partielle)")
    print(f"  grille       : {' '.join(res['grille_noms'])}")
    print(f"  graine       : {res['graine']} (fixe — aucun aléatoire)")
    print()
    print("== RÉSULTAT COMPOSITEUR (faits vérifiés sur le MIDI réel) ==")
    print(f"  MIDI écrit   : {comp.chemin}")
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
    print("\nPour le jouer (audio master + PDF) :")
    print(f"  ./venv/bin/python jouer.py {rel}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
