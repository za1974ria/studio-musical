"""chef.py — skill CHEF D'ORCHESTRE : interprétation déterministe et vivante.

Là où le compositeur ÉCRIT les notes et le correcteur les NETTOIE, le chef décide
COMMENT on les joue : nuances (vélocité), équilibre des voix, articulations,
respiration. Tout est DÉTERMINISTE et JUSTIFIÉ — dérivé de la partition, jamais
d'aléatoire, jamais d'humanisation au hasard.

Contrat (voir skills/README.md) :
  - OPT-IN / ISOLÉ : rien dans le socle audio (studio.studio) ne l'importe. Il LIT
    un MIDI et en ÉCRIT un nouveau ; le fichier d'origine n'est JAMAIS modifié.
  - NE CHANGE AUCUNE HAUTEUR : l'interprétation ne touche QUE la vélocité et la
    durée. Après écriture, le module RELIT le fichier et VÉRIFIE que toutes les
    hauteurs sont identiques à l'origine (sinon RuntimeError) — garantie qu'aucune
    fausse note n'est introduite.
  - DÉTERMINISTE : même entrée => même sortie => même SHA256. Aucun random.
  - HONNÊTE : chaque réglage est rapporté avec sa raison (nuance par mesure,
    articulations, points de respiration). Aucune donnée fabriquée.
  - ASSIGNATION DES MESURES via les downbeats RÉELS du fichier relu (jamais un
    calcul de temps flottant accumulé — piège du tempo ré-encodé).
  - INSTRUMENTAL PUR : aucune voix ajoutée.
"""

from __future__ import annotations

import hashlib
from collections import Counter
from pathlib import Path
from typing import Dict, List, Optional, Sequence, Tuple, Union

import pretty_midi

from studio.skills import compositeur, correcteur

# ─────────────────────────────── RÉGLAGES (table) ─────────────────────────────
# Bornes dures de vélocité (contrat).
VELOCITE_MIN = 40
VELOCITE_MAX = 112
# Courbe de base (avant offset de rôle), insérée dans [40,112] pour laisser de la
# marge aux offsets : tonique (tension 0) -> doux ; dominante (tension 1) -> fort.
BASE_DOUX = 50
BASE_FORT = 104

# Fonction harmonique par INTERVALLE (demi-tons) entre la fondamentale de l'accord
# et la tonique. tension ∈ [0,1] : tonique=0 (repos), dominante=1 (tension max),
# sous-dominante=moyen. Table explicite, lisible, modifiable.
FONCTION_PAR_INTERVALLE: Dict[int, Tuple[str, float]] = {
    0:  ("tonique",               0.00),
    1:  ("dominante (bII)",       0.70),
    2:  ("sous-dominante (ii)",   0.50),
    3:  ("tonique (bIII)",        0.30),
    4:  ("tonique (médiante)",    0.25),
    5:  ("sous-dominante (IV)",   0.50),
    6:  ("dominante (#IV)",       0.70),
    7:  ("dominante (V)",         1.00),
    8:  ("sous-dominante (bVI)",  0.45),
    9:  ("tonique (vi)",          0.30),
    10: ("sous-dominante (bVII)", 0.55),
    11: ("dominante (vii)",       0.90),
}

# Équilibre des voix : offset de vélocité fixe par RÔLE.
ROLE_OFFSET = {"mélodie": 8, "intérieure": -4, "basse": 0}

# Articulation dérivée de la durée NOTÉE. Seuil = une noire pointée (1,5 temps) :
# au-delà -> note « longue » (legato) ; une noire ou plus court -> détaché. Le
# 1,5 place franchement la frontière ENTRE la noire (1 temps) et la blanche
# (2 temps), insensible à l'arrondi du tempo ré-encodé.
ARTIC_SEUIL_TEMPS = 1.5  # en multiples de noire (noire pointée)
ARTIC_LEGATO = 0.98      # notes longues : tenues
ARTIC_DETACHE = 0.85     # notes courtes : léger détaché

# Respiration de fin de phrase (groupe de 4 mesures) : micro-silence.
PHRASE_MESURES = 4
RESPIRATION_S = 0.030
DUREE_MIN_S = 0.020  # plancher de durée jouée (jamais de note nulle)


def _role(inst: pretty_midi.Instrument, idx: int, total: int) -> str:
    """Rôle d'une voix d'après son nom ; repli déterministe par position."""
    nom = (inst.name or "").lower()
    if "violoncelle" in nom or "cello" in nom or "basse" in nom or "contrebasse" in nom:
        return "basse"
    if "alto" in nom or "viola" in nom:
        return "intérieure"
    if "violon ii" in nom or "violon 2" in nom or "violin ii" in nom:
        return "intérieure"
    if "violon i" in nom or "violon 1" in nom or "violin i" in nom or nom == "violon":
        return "mélodie"
    # Repli : 1re voix = mélodie, dernière = basse, autres = intérieures.
    if idx == 0:
        return "mélodie"
    if idx == total - 1:
        return "basse"
    return "intérieure"


def _tonique_pc(grille: Sequence[Tuple[str, frozenset]]) -> int:
    """Tonique = fondamentale la plus fréquente de la grille ; égalité tranchée
    par l'accord final (la cadence résout sur la tonique). Déterministe."""
    racines = [compositeur._root_pc(nom) for nom, _ in grille]
    cnt = Counter(racines)
    maxc = max(cnt.values())
    # candidats à count max, dans l'ordre d'apparition, dédupliqués
    top: List[int] = []
    for r in racines:
        if cnt[r] == maxc and r not in top:
            top.append(r)
    derniere = racines[-1]
    return derniere if derniere in top else top[0]


def _plan_nuances(
    grille: Sequence[Tuple[str, frozenset]], tonique_pc: int, n_mes: int
) -> List[Dict]:
    """Calcule, par mesure, fonction harmonique + tension + vélocité de base."""
    plan: List[Dict] = []
    for m in range(n_mes):
        nom, pcs = compositeur._accord_de_mesure(grille, m)
        intervalle = (compositeur._root_pc(nom) - tonique_pc) % 12
        fonction, tension = FONCTION_PAR_INTERVALLE.get(intervalle, ("autre", 0.50))
        base = round(BASE_DOUX + tension * (BASE_FORT - BASE_DOUX))
        derniere = m == n_mes - 1
        if derniere and tension <= 0.05:
            raison = (f"accord {nom} = {fonction} : résolution finale -> "
                      f"decrescendo doux (vélocité {base})")
        else:
            raison = (f"accord {nom} = {fonction}, tension {tension:.0%} de la tonique "
                      f"-> vélocité de base {base}")
        plan.append({
            "mesure": m, "accord": nom, "fonction": fonction,
            "tension": tension, "velocite_base": base, "raison": raison,
        })
    return plan


def _pitches(pm: pretty_midi.PrettyMIDI) -> List[int]:
    return [n.pitch for inst in pm.instruments for n in inst.notes]


def interpreter(
    midi_path: Union[str, Path],
    grille_accords: Optional[Sequence[Tuple[str, frozenset]]] = None,
    sortie: Optional[Union[str, Path]] = None,
) -> Dict:
    """Règle l'exécution d'une partition MIDI (nuances, équilibre, articulation,
    respiration) de façon déterministe et justifiée.

    Retourne un dict HONNÊTE : source de la grille, plan de nuances (par mesure +
    raison), résumé des articulations, points de respiration, stats de vélocité
    origine vs interprété, SHA256 origine/interprété, et n_pitch_changes (== 0).
    Lève RuntimeError si une hauteur a changé (jamais de fausse note).
    """
    src = Path(midi_path)
    if not src.is_file():
        raise ValueError(f"fichier introuvable : {src}")
    sha_origine = hashlib.sha256(src.read_bytes()).hexdigest()

    pm = pretty_midi.PrettyMIDI(str(src))
    downbeats = list(pm.get_downbeats())
    if not downbeats:
        raise ValueError(f"aucune mesure (downbeat) lisible dans {src}")
    n_mes = len(downbeats)

    pitches_origine = _pitches(pm)
    vel_origine = [n.velocity for inst in pm.instruments for n in inst.notes]

    # Référence harmonique : fournie OU déduite (transparente).
    if grille_accords is not None:
        grille = [(nom, frozenset(pcs)) for nom, pcs in grille_accords]
        if not grille:
            raise ValueError("grille_accords fournie vide")
        source_grille = "fournie"
    else:
        grille = correcteur._deduire_grille(pm, downbeats)
        source_grille = "déduite"

    tonique_pc = _tonique_pc(grille)
    plan = _plan_nuances(grille, tonique_pc, n_mes)

    # Seuil d'articulation : une noire pointée au tempo réel encodé.
    _, tempi = pm.get_tempo_changes()
    tempo_reel = float(tempi[0]) if len(tempi) else 120.0
    seuil_noire = 60.0 / tempo_reel
    seuil_artic = seuil_noire * ARTIC_SEUIL_TEMPS

    # Mesures de fin de phrase (respiration), jamais la toute dernière mesure.
    mesures_respiration = {
        m for m in range(n_mes) if (m + 1) % PHRASE_MESURES == 0 and m != n_mes - 1
    }

    n_legato = 0
    n_detache = 0
    # Pour la respiration : dernière note (start max) par (voix, mesure de phrase).
    derniere_par_vm: Dict[Tuple[int, int], pretty_midi.Note] = {}

    for vi, inst in enumerate(pm.instruments):
        role = _role(inst, vi, len(pm.instruments))
        offset = ROLE_OFFSET[role]
        for note in inst.notes:
            m = compositeur._index_mesure(note.start, downbeats)

            # NUANCE : tension de la mesure + équilibre des voix (offset de rôle).
            vel = plan[m]["velocite_base"] + offset
            note.velocity = max(VELOCITE_MIN, min(VELOCITE_MAX, vel))

            # ARTICULATION : dérivée de la durée NOTÉE (seuil = noire).
            duree = note.end - note.start
            facteur = ARTIC_LEGATO if duree >= seuil_artic - 1e-9 else ARTIC_DETACHE
            if facteur == ARTIC_LEGATO:
                n_legato += 1
            else:
                n_detache += 1
            jouee = max(DUREE_MIN_S, duree * facteur)
            note.end = note.start + jouee

            if m in mesures_respiration:
                cle = (vi, m)
                prev = derniere_par_vm.get(cle)
                if prev is None or note.start > prev.start:
                    derniere_par_vm[cle] = note

    # RESPIRATION : raccourcir la dernière note de chaque phrase (micro-silence).
    respirations: List[Dict] = []
    for (vi, m), note in sorted(derniere_par_vm.items()):
        nouvelle_fin = max(note.start + DUREE_MIN_S, note.end - RESPIRATION_S)
        note.end = nouvelle_fin
        respirations.append({
            "mesure": m, "voix_index": vi,
            "voix": pm.instruments[vi].name or f"voix {vi}",
            "micro_silence_ms": round(RESPIRATION_S * 1000),
        })

    if sortie is None:
        sortie = src.with_name(f"{src.stem}_interprete.mid")
    out = Path(sortie)
    out.parent.mkdir(parents=True, exist_ok=True)
    pm.write(str(out))

    # VÉRIFICATION HONNÊTE : aucune hauteur ne doit avoir changé.
    pm_relu = pretty_midi.PrettyMIDI(str(out))
    pitches_relus = _pitches(pm_relu)
    changes = sum(1 for a, b in zip(pitches_origine, pitches_relus) if a != b)
    if changes != 0 or len(pitches_origine) != len(pitches_relus):
        out.unlink(missing_ok=True)
        raise RuntimeError(
            f"INTERPRÉTATION REFUSÉE — {changes} hauteur(s) modifiée(s) "
            f"(origine {len(pitches_origine)} notes, relu {len(pitches_relus)}). "
            f"Le chef ne doit JAMAIS changer une hauteur."
        )

    vel_interprete = [n.velocity for inst in pm_relu.instruments for n in inst.notes]
    sha_interprete = hashlib.sha256(out.read_bytes()).hexdigest()

    def _stats(vs: List[int]) -> Dict:
        return {"min": min(vs), "max": max(vs), "moy": round(sum(vs) / len(vs), 1)}

    return {
        "chemin_origine": str(src.resolve()),
        "chemin_interprete": str(out.resolve()),
        "source_grille": source_grille,
        "grille_noms": [nom for nom, _ in grille],
        "tonique_pc": tonique_pc,
        "plan_nuances": plan,
        "articulations": {"legato": n_legato, "detache": n_detache,
                          "seuil_s": round(seuil_artic, 4),
                          "seuil_noire_s": round(seuil_noire, 4)},
        "respirations": respirations,
        "n_pitch_changes": changes,
        "velocites_origine": _stats(vel_origine),
        "velocites_interprete": _stats(vel_interprete),
        "n_notes": len(pitches_origine),
        "sha256_origine": sha_origine,
        "sha256_interprete": sha_interprete,
    }
