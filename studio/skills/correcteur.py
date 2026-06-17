"""correcteur.py — skill GARDIEN DE LA JUSTESSE HARMONIQUE.

Prend une partition MIDI (de N'IMPORTE quelle origine : compositeur, import,
saisie main, source externe), détecte les notes hors de l'accord de leur mesure
et les CORRIGE en les déplaçant vers la note juste LA PLUS PROCHE (en demi-tons),
en RAPPORTANT chaque correction de façon transparente.

Contrat (voir skills/README.md) :
  - OPT-IN / ISOLÉ : rien dans le socle audio (studio.studio) ne l'importe. Il LIT
    un MIDI et en ÉCRIT un nouveau ; il ne touche JAMAIS le fichier d'origine.
  - DÉTERMINISTE : même entrée + même grille => même MIDI corrigé => même SHA256.
    Aucun aléatoire ; toute égalité est tranchée déterministe (note la plus grave).
  - HONNÊTE : aucune donnée fabriquée. Chaque correction est rapportée (mesure,
    voix, avant -> après, accord). Si la grille est DÉDUITE (non fournie), la
    source est marquée « déduite » et la grille est AFFICHÉE pour validation —
    pas de fausse certitude. Après écriture, le module RELIT le MIDI corrigé et
    VÉRIFIE 0 faute ; sinon RuntimeError (jamais de faux « 0 frottement »).
  - ASSIGNATION DES MESURES via les downbeats RÉELS du fichier relu (jamais un
    calcul de temps flottant accumulé — piège du tempo ré-encodé).
  - INSTRUMENTAL PUR : on ne déplace que des hauteurs ; aucune voix ajoutée.
"""

from __future__ import annotations

import hashlib
from pathlib import Path
from typing import Dict, List, Optional, Sequence, Tuple, Union

import pretty_midi

from studio.skills import compositeur

# Noms français des notes (pitch-class -> nom), pour un rapport lisible.
PC_FR = {
    0: "Do", 1: "Do#", 2: "Ré", 3: "Mib", 4: "Mi", 5: "Fa",
    6: "Fa#", 7: "Sol", 8: "Lab", 9: "La", 10: "Sib", 11: "Si",
}
# Noms anglais des fondamentales (pitch-class -> nom d'accord), pour la grille.
PC_NOM_ACCORD = {
    0: "C", 1: "C#", 2: "D", 3: "Eb", 4: "E", 5: "F",
    6: "F#", 7: "G", 8: "Ab", 9: "A", 10: "Bb", 11: "B",
}


def _nom_note_fr(pitch: int) -> str:
    """MIDI -> nom français avec octave (60 -> « Do4 », 61 -> « Do#4 »)."""
    return f"{PC_FR[pitch % 12]}{pitch // 12 - 1}"


# ───────────────────────── DICTIONNAIRE D'ACCORDS COURANTS ─────────────────────
# Triades majeures et mineures sur les 12 fondamentales (24 accords). Base de la
# DÉDUCTION harmonique quand aucune grille n'est fournie.


def _triade(racine_pc: int, mineur: bool) -> Tuple[str, frozenset]:
    tierce = 3 if mineur else 4
    nom = PC_NOM_ACCORD[racine_pc % 12] + ("m" if mineur else "")
    return nom, frozenset({racine_pc % 12, (racine_pc + tierce) % 12, (racine_pc + 7) % 12})


def _dictionnaire_accords() -> List[Tuple[str, int, bool, frozenset]]:
    """Tous les accords candidats : (nom, racine_pc, mineur, pitch_classes)."""
    accords: List[Tuple[str, int, bool, frozenset]] = []
    for racine in range(12):
        for mineur in (False, True):  # majeur d'abord (ordre déterministe)
            nom, pcs = _triade(racine, mineur)
            accords.append((nom, racine, mineur, pcs))
    return accords


def parser_grille(noms: Sequence[str]) -> List[Tuple[str, frozenset]]:
    """Construit une grille `[(nom, pitch_classes)]` à partir de noms d'accords.

    « Dm Gm A Bb » -> triades correspondantes. Le suffixe « m » marque le mineur
    (aucune lettre de note anglaise n'est « m »). La fondamentale est lue par
    `compositeur._root_pc` (français/anglais, altérations comprises).
    """
    grille: List[Tuple[str, frozenset]] = []
    for nom in noms:
        nom = nom.strip()
        if not nom:
            continue
        racine = compositeur._root_pc(nom)
        mineur = nom.rstrip().endswith("m") or "min" in nom.lower()
        _, pcs = _triade(racine, mineur)
        grille.append((nom, pcs))
    if not grille:
        raise ValueError("grille fournie vide")
    return grille


# ─────────────────────────── DÉDUCTION DE LA GRILLE ────────────────────────────


def _deduire_accord_mesure(
    notes_mesure: List[Tuple[int, float]], debut_mesure: float, duree_temps: float
) -> Tuple[str, frozenset]:
    """Déduit l'accord le PLUS PROBABLE d'une mesure parmi le dictionnaire.

    `notes_mesure` = [(pitch, start), …]. On pondère chaque note : la basse (note
    la plus grave) et les notes sur le 1er temps comptent plus — elles portent la
    fonction harmonique. L'accord retenu maximise le poids des notes qu'il
    couvre ; les fausses notes (minoritaires) ne le détournent pas. Égalités
    tranchées déterministe (racine == basse, puis majeur, puis pitch-class).
    """
    if not notes_mesure:
        # Mesure vide : accord neutre par défaut (Do majeur), marqué tel quel.
        return _triade(0, False)

    basse_pc = min(notes_mesure, key=lambda pn: pn[0])[0] % 12
    poids: Dict[int, float] = {}
    for pitch, start in notes_mesure:
        pc = pitch % 12
        w = 1.0
        if pitch == min(p for p, _ in notes_mesure):
            w += 2.0  # la basse porte la fondamentale
        if duree_temps > 0 and (start - debut_mesure) < duree_temps + 1e-3:
            w += 1.0  # 1er temps (temps fort)
        poids[pc] = poids.get(pc, 0.0) + w

    meilleur = None
    for nom, racine, mineur, pcs in _dictionnaire_accords():
        score = sum(p for pc, p in poids.items() if pc in pcs)
        # Clé de tri déterministe : score max, puis racine==basse, majeur, racine.
        cle = (-score, 0 if racine == basse_pc else 1, 1 if mineur else 0, racine)
        if meilleur is None or cle < meilleur[0]:
            meilleur = (cle, (nom, pcs))
    return meilleur[1]


def _deduire_grille(
    pm: pretty_midi.PrettyMIDI, downbeats: Sequence[float]
) -> List[Tuple[str, frozenset]]:
    """Déduit une grille (un accord par mesure) à partir des notes du fichier."""
    n_mes = len(downbeats)
    # Durée d'un temps (pour repérer le 1er temps) via le tempo réel encodé.
    _, tempi = pm.get_tempo_changes()
    tempo_reel = float(tempi[0]) if len(tempi) else 120.0
    duree_temps = 60.0 / tempo_reel

    par_mesure: List[List[Tuple[int, float]]] = [[] for _ in range(n_mes)]
    for inst in pm.instruments:
        if inst.is_drum:
            continue  # la batterie (canal 10) n'a pas de classe de hauteur harmonique
        for note in inst.notes:
            m = compositeur._index_mesure(note.start, downbeats)
            par_mesure[m].append((note.pitch, note.start))

    grille: List[Tuple[str, frozenset]] = []
    for m in range(n_mes):
        debut = downbeats[m]
        grille.append(_deduire_accord_mesure(par_mesure[m], debut, duree_temps))
    return grille


# ─────────────────────────────── CORRECTION ───────────────────────────────────


def _note_juste_la_plus_proche(pitch: int, pcs: frozenset) -> int:
    """Hauteur la plus proche (en demi-tons) dont la pitch-class ∈ accord.

    Recherche symétrique vers le grave PUIS l'aigu à distance croissante : en cas
    d'égalité de distance, la note GRAVE l'emporte (déterministe). Préserve le
    registre (déplacement ≤ 6 demi-tons).
    """
    for d in range(1, 13):
        bas = pitch - d
        if bas >= 0 and (bas % 12) in pcs:
            return bas
        haut = pitch + d
        if haut <= 127 and (haut % 12) in pcs:
            return haut
    raise ValueError(f"aucune note juste trouvée pour pitch={pitch}, accord={sorted(pcs)}")


def corriger(
    midi_path: Union[str, Path],
    grille_accords: Optional[Sequence[Tuple[str, frozenset]]] = None,
    sortie: Optional[Union[str, Path]] = None,
) -> Dict:
    """Corrige les notes hors harmonie d'un MIDI et écrit un nouveau fichier.

    Retourne un dict HONNÊTE : source de la grille, grille (objets + noms),
    corrections détaillées, compteurs, SHA256 origine/corrigé, fautes après (0).
    Lève RuntimeError si la vérification post-écriture trouve la moindre faute.
    Le fichier d'origine n'est JAMAIS modifié.
    """
    src = Path(midi_path)
    if not src.is_file():
        raise ValueError(f"fichier introuvable : {src}")

    sha_origine = hashlib.sha256(src.read_bytes()).hexdigest()

    pm = pretty_midi.PrettyMIDI(str(src))
    downbeats = list(pm.get_downbeats())
    if not downbeats:
        raise ValueError(f"aucune mesure (downbeat) lisible dans {src}")

    # Référence harmonique : fournie OU déduite (transparente).
    if grille_accords is not None:
        grille = [(nom, frozenset(pcs)) for nom, pcs in grille_accords]
        if not grille:
            raise ValueError("grille_accords fournie vide")
        source_grille = "fournie"
    else:
        grille = _deduire_grille(pm, downbeats)
        source_grille = "déduite"

    # Parcours déterministe : instruments dans l'ordre, notes dans l'ordre.
    corrections: List[Dict] = []
    n_notes = 0
    for vi, inst in enumerate(pm.instruments):
        if inst.is_drum:
            continue  # batterie (canal 10) : le pitch désigne une pièce de kit, pas une hauteur
        for note in inst.notes:
            n_notes += 1
            m = compositeur._index_mesure(note.start, downbeats)
            nom, pcs = compositeur._accord_de_mesure(grille, m)
            if (note.pitch % 12) in pcs:
                continue
            avant = note.pitch
            apres = _note_juste_la_plus_proche(avant, pcs)
            note.pitch = apres  # modification en place du MIDI corrigé
            corrections.append({
                "mesure": m,
                "voix_index": vi,
                "voix": inst.name or f"voix {vi}",
                "pitch_avant": avant,
                "pitch_apres": apres,
                "nom_avant": _nom_note_fr(avant),
                "nom_apres": _nom_note_fr(apres),
                "accord": nom,
                "accord_pcs": sorted(pcs),
                "start": note.start,
            })

    # Rapport ordonné (mesure, voix, position, hauteur) — purement déterministe.
    corrections.sort(key=lambda c: (c["mesure"], c["voix_index"], c["start"], c["pitch_avant"]))

    if sortie is None:
        sortie = src.with_name(f"{src.stem}_corrige.mid")
    out = Path(sortie)
    out.parent.mkdir(parents=True, exist_ok=True)
    pm.write(str(out))

    # VÉRIFICATION HONNÊTE post-écriture : on relit le fichier corrigé réel.
    total, fautes, details = compositeur.verifier_harmonie(out, grille)
    if fautes != 0:
        out.unlink(missing_ok=True)
        raise RuntimeError(
            f"CORRECTION REFUSÉE — {fautes} faute(s) subsistante(s) sur {total} notes "
            f"après correction. JAMAIS de faux 0 frottement.\n  " + "\n  ".join(details[:10])
        )

    sha_corrige = hashlib.sha256(out.read_bytes()).hexdigest()

    return {
        "chemin_origine": str(src.resolve()),
        "chemin_corrige": str(out.resolve()),
        "source_grille": source_grille,
        "grille": grille,
        "grille_noms": [nom for nom, _ in grille],
        "corrections": corrections,
        "n_corrigees": len(corrections),
        "n_inchangees": n_notes - len(corrections),
        "n_notes": n_notes,
        "deja_juste": len(corrections) == 0,
        "fautes_apres": fautes,
        "sha256_origine": sha_origine,
        "sha256_corrige": sha_corrige,
    }
