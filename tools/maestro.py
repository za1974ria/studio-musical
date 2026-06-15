#!/usr/bin/env python
"""maestro.py — ORCHESTRATEUR de bout en bout : une intention -> une pièce jouée.

Enchaîne TOUTE la chaîne du studio à partir d'UNE intention en français libre, en
UNE commande, en rapportant CHAQUE étape de façon transparente :

    intention (mots)
      [1/4] traducteur   : mots -> paramètres (affichés, mots ignorés listés)
      [2/4] compositeur  : paramètres -> partition juste (0 faute vérifiée)
      [3/4] correcteur   : filet de sécurité (confirme 0 faute, ou « déjà juste »)
      [4/4] chef         : interprétation (nuances + raisons, articulation, respiration)
      RENDU              : jouer.py -> audio master + stems + PDF de partition

Usage :
    ./venv/bin/python tools/maestro.py --nom ma_piece \
        "mélancolique, lent, tension qui monte puis se résout"

PRINCIPE : zéro fabrication, déterministe au hash, chaque étape visible. Toute
étape qui échoue ARRÊTE la chaîne avec un message clair (pas de fausse
continuation) ; le code de sortie est != 0.
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path
from typing import Dict, List, Optional

REPO_ROOT = Path(__file__).resolve().parent.parent
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

import pretty_midi  # noqa: E402

import jouer  # réutilise la logique de rendu (studio.render + graveur.engrave)  # noqa: E402
from studio.skills import bibliothecaire, chef, compositeur, correcteur, traducteur  # noqa: E402


class EchecChaine(RuntimeError):
    """Échec déclaré d'une étape de la chaîne (arrête tout, message clair)."""


def _pitches(path) -> List[int]:
    pm = pretty_midi.PrettyMIDI(str(path))
    return [n.pitch for inst in pm.instruments for n in inst.notes]


def executer(
    intention_texte: str,
    nom: str,
    rendu: bool = True,
    afficher: bool = True,
) -> Dict:
    """Exécute la chaîne complète et retourne un dict de faits vérifiés.

    `rendu=False` arrête juste avant le rendu audio/PDF (utile pour les tests de
    déterminisme/justesse, qui ne portent que sur les MIDI). Lève `EchecChaine`
    si une étape échoue.
    """
    def out(msg: str = "") -> None:
        if afficher:
            print(msg)

    input_dir = compositeur.DEFAULT_INPUT

    # ───────────────── [1/4] TRADUCTION + [2/4] COMPOSITION ─────────────────
    try:
        tc = traducteur.composer_depuis_intention(intention_texte, nom)
    except (ValueError, RuntimeError) as exc:
        raise EchecChaine(f"[traduction/composition] {exc}") from exc
    comp = tc["composition"]
    grille = tc["grille"]  # grille (nom, pitch-classes) issue de la traduction
    composed_path = tc["chemin"]

    out("== MAESTRO — de l'intention à la pièce jouée (chaîne complète) ==")
    out(f'Intention : « {tc["intention"]} »')
    out(f"Nom       : {nom}")
    out("")
    out("[1/4] TRADUCTION — chaque mot-clé -> son paramètre (déterministe) :")
    for mot, consequence in tc["justifications"]:
        out(f"    {mot:<14} -> {consequence}")
    if tc["mots_ignores"]:
        out(f"    mots ignorés (non devinés) : {', '.join(tc['mots_ignores'])}")
    else:
        out("    mots ignorés : aucun")
    out(f"    => mode={tc['mode']}, tonalité={tc['tonalite']}, tempo={tc['tempo']:g} BPM, "
        f"mesures={tc['nb_mesures']}")
    out("")
    out("[2/4] COMPOSITION — partition harmoniquement juste (vérifiée) :")
    out(f"    ensemble    : {tc['ensemble_nom']} ({len(tc['ensemble_instruments'])} pupitres)")
    for pup in tc["ensemble_pupitres"]:
        out(f"        - {pup['nom']:<22} GM{pup['programme_gm']:<3} {pup['role']}")
    out(f"    signature   : {tc['signature_str']} ({tc['signature_caractere']})")
    out(f"    rythme      : {tc['rythme_caractere']}")
    out(f"    grille      : {' '.join(tc['grille_noms'])}")
    out(f"    voix/notes  : {comp.voix} voix / {comp.notes} notes")
    out(f"    mesures     : {comp.mesures}  (downbeats MIDI réels)")
    # Preuve que la TimeSignature est encodée : espacement réel des downbeats.
    _db = list(pretty_midi.PrettyMIDI(composed_path).get_downbeats())
    _steps = sorted({round(float(_db[i + 1] - _db[i]), 4) for i in range(len(_db) - 1)})
    out(f"    downbeats   : {len(_db)} frontières, espacement {_steps} s "
        f"(TimeSignature {tc['signature_str']} encodée)")
    out(f"    fautes harm.: {comp.fautes_harmoniques}  (relecture du fichier réel)")
    out(f"    MIDI        : {composed_path}")
    out(f"    sha256      : {comp.sha256}")

    # ───────────────────────── [3/4] CORRECTION ─────────────────────────────
    corrige_path = input_dir / f"{nom}_corrige.mid"
    try:
        corr = correcteur.corriger(composed_path, grille_accords=grille, sortie=corrige_path)
    except (ValueError, RuntimeError) as exc:
        raise EchecChaine(f"[correction] {exc}") from exc
    out("")
    out("[3/4] CORRECTION — filet de sécurité harmonique :")
    if corr["deja_juste"]:
        out(f"    déjà harmoniquement juste — 0 note à corriger sur {corr['n_notes']}.")
    else:
        out(f"    {corr['n_corrigees']} note(s) corrigée(s) sur {corr['n_notes']} :")
        for c in corr["corrections"]:
            out(f"      mesure {c['mesure']:>2}, {c['voix']}: "
                f"{c['nom_avant']}({c['pitch_avant']}) -> {c['nom_apres']}({c['pitch_apres']}), "
                f"hors accord {c['accord']}")
    out(f"    fautes après correction : {corr['fautes_apres']}  (vérif réelle)")

    # ──────────────────────── [4/4] INTERPRÉTATION ──────────────────────────
    interprete_path = input_dir / f"{nom}_interprete.mid"
    try:
        itp = chef.interpreter(corrige_path, grille_accords=grille, sortie=interprete_path)
    except (ValueError, RuntimeError) as exc:
        raise EchecChaine(f"[interprétation] {exc}") from exc

    # Preuve indépendante : aucune hauteur changée entre COMPOSÉ et INTERPRÉTÉ.
    p_comp = _pitches(composed_path)
    p_itp = _pitches(itp["chemin_interprete"])
    pitch_changes = sum(1 for a, b in zip(p_comp, p_itp) if a != b)
    if pitch_changes != 0 or len(p_comp) != len(p_itp):
        raise EchecChaine(
            f"[interprétation] {pitch_changes} hauteur(s) changée(s) entre composé et "
            f"interprété — le chef ne doit JAMAIS altérer une note."
        )

    sommet = max(itp["plan_nuances"], key=lambda p: (p["tension"], -p["mesure"]))
    a = itp["articulations"]
    out("")
    out("[4/4] INTERPRÉTATION — exécution déterministe et vivante :")
    out(f"    sommet de tension : mesure {sommet['mesure']} accord {sommet['accord']} "
        f"({sommet['fonction']}) -> vélocité {sommet['velocite_base']}")
    vo, vi = itp["velocites_origine"], itp["velocites_interprete"]
    out(f"    vélocités         : composé min/max/moy {vo['min']}/{vo['max']}/{vo['moy']} "
        f"-> interprété {vi['min']}/{vi['max']}/{vi['moy']}")
    out(f"    articulations     : {a['legato']} legato (~98%), {a['detache']} détaché (~85%)")
    if itp["respirations"]:
        ms = itp["respirations"][0]["micro_silence_ms"]
        pts = ", ".join(f"m{r['mesure']}/{r['voix']}" for r in itp["respirations"])
        out(f"    respirations      : {len(itp['respirations'])} (−{ms} ms) : {pts}")
    else:
        out("    respirations      : aucune (pièce courte)")
    out(f"    hauteurs changées : {pitch_changes}  (0 = aucune fausse note introduite)")
    out(f"    MIDI interprété   : {itp['chemin_interprete']}")
    out(f"    sha256            : {itp['sha256_interprete']}")

    resultat = {
        "nom": nom,
        "intention": intention_texte,
        "ensemble_nom": tc["ensemble_nom"],
        "ensemble_instruments": tc["ensemble_instruments"],
        "ensemble_pupitres": tc["ensemble_pupitres"],
        "signature_str": tc["signature_str"],
        "signature_caractere": tc["signature_caractere"],
        "rythme": tc["rythme"],
        "rythme_caractere": tc["rythme_caractere"],
        "grille_noms": tc["grille_noms"],
        "composed_path": composed_path,
        "composed_sha": comp.sha256,
        "corrige_path": str(Path(corrige_path).resolve()),
        "interprete_path": itp["chemin_interprete"],
        "interprete_sha": itp["sha256_interprete"],
        "n_pitch_changes": pitch_changes,
        "traduction": tc,
        "correction": corr,
        "interpretation": itp,
        "rendu_rc": None,
    }

    # ───────────────────────────── RENDU ────────────────────────────────────
    if rendu:
        out("")
        out("RENDU — audio master + stems + PDF (jouer.py : studio.render + graveur) :")
        out("")
        try:
            rc = jouer.jouer(itp["chemin_interprete"])
        except (RuntimeError, ValueError) as exc:
            raise EchecChaine(f"[rendu] {exc}") from exc
        if rc != 0:
            raise EchecChaine(f"[rendu] jouer.py a échoué (code {rc}).")
        resultat["rendu_rc"] = rc
        stem = Path(itp["chemin_interprete"]).stem
        resultat["master_path"] = str((jouer.OUTPUT / f"{stem}_master.wav").resolve())
        resultat["pdf_path"] = str((jouer.OUTPUT / f"{stem}_partition.pdf").resolve())
        out("")
        out("== ÉTAT FINAL : SUCCÈS RÉEL — chaîne complète exécutée et vérifiée. ==")
        out(f"  composé    : {composed_path}")
        out(f"  interprété : {itp['chemin_interprete']}")
        out(f"  master.wav : {resultat['master_path']}")
        out(f"  PDF        : {resultat['pdf_path']}")

    # ───────────────────────── CATALOGAGE (bibliothécaire) ──────────────────────
    # Ajout en FIN de chaîne : n'altère ni la musique ni les SHA. Best-effort —
    # un échec de catalogage ne doit pas invalider une génération réussie, mais il
    # est déclaré honnêtement (jamais avalé en silence).
    try:
        entree = bibliothecaire.enregistrer(resultat)
        resultat["catalogue_entree"] = entree
        out("")
        out(f"CATALOGUE — pièce « {entree['nom']} » enregistrée "
            f"(ensemble {entree['ensemble']}, signature {entree['signature']}).")
    except Exception as exc:  # noqa: BLE001 — déclaré, pas avalé
        resultat["catalogue_entree"] = None
        out(f"CATALOGUE — avertissement : entrée non enregistrée ({exc}).")

    return resultat


def main() -> int:
    parser = argparse.ArgumentParser(
        description="Orchestre la chaîne complète : intention -> pièce jouée (audio + PDF)."
    )
    parser.add_argument("--nom", default="maestro",
                        help="nom de base des fichiers produits (défaut: maestro)")
    parser.add_argument("intention", nargs="+",
                        help="intention en français libre (entre guillemets)")
    args = parser.parse_args()
    intention_texte = " ".join(args.intention)

    try:
        executer(intention_texte, args.nom, rendu=True, afficher=True)
    except EchecChaine as exc:
        print(f"\nÉCHEC — chaîne interrompue : {exc}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
