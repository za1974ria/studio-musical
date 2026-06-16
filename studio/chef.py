"""chef.py — sommation des stems en un bus stereo, avec gain et panoramique.

Le chef d'orchestre aligne tous les stems sur la duree maximale (zero-padding),
applique un gain par pupitre et un panoramique deterministe (loi de pan -3dB,
sin/cos), puis somme en un bus stereo float64. Tout est purement arithmetique
numpy -> reproductible au bit pres.
"""

from __future__ import annotations

import math
import statistics
from collections import defaultdict
from typing import Dict, List, Tuple

import numpy as np

from .pupitre import Stem

# Pan deterministe par pupitre (placement d'orchestre fixe). -1.0 = gauche, +1.0 = droite.
# Tout pupitre absent de la table est centre (0.0).
_PAN_TABLE: Dict[str, float] = {
    "cordes": -0.4,
    "ensemble_cordes": -0.3,
    "claviers": 0.0,
    "orgues": 0.0,
    "guitares": 0.2,
    "basses": 0.0,
    "cuivres": 0.4,
    "anches": 0.25,
    "vents": -0.25,
    "percussions": 0.0,
    "percussions_melodiques": 0.3,
}

# Gain lineaire par pupitre (equilibre simple, fixe). Defaut = 1.0.
# NOTE MIX-3 : cette table FIXE est conservee comme reference historique, mais
# le mix applique desormais role_gain() (equilibre par registre/role) qui la
# remplace. Voir role_gain ci-dessous.
_GAIN_TABLE: Dict[str, float] = {
    "percussions": 0.85,
    "basses": 0.95,
}

# ────────────────────────────────────────────────────────────────────────────
# MIX-3 : EQUILIBRE PAR REGISTRE / ROLE (additif/correctif, deterministe, borne)
# ----------------------------------------------------------------------------
# Constat (MIX-1) : le chef appliquait des gains FIXES qui ENTERRAIENT certains
# roles : percussions a 0.85 (derbouka masquee par l'oud/bourdon) et registre
# grave (<300 Hz) qui s'efface sur petites enceintes. MIX-3 corrige cela par une
# regle PURE du (pupitre, registre) -> aucun random, aucune analyse dynamique du
# contenu audio : 100% reproductible au hash.
#
# Toutes les valeurs sont BORNEES et DECLAREES. Aucun gain ne depasse
# GAIN_CEILING pour ne jamais transformer le mix ; le limiteur anti-clip
# d'ingenieur garantit ensuite 0 echantillon clippe sur le master.
PERCU_GAIN = 1.12          # percussions DEVANT (rythme au premier plan, +2.4 dB vs 0.85)
GRAVE_GAIN_DB = 1.5        # boost compensatoire du registre grave masque
GRAVE_GAIN = 10.0 ** (GRAVE_GAIN_DB / 20.0)   # ~1.189 lineaire (< borne)
GRAVE_PITCH_MAX = 55       # hauteur mediane MIDI < 55 (~G3, < 200 Hz) = registre grave
GAIN_CEILING = 1.2         # borne haute SURE : aucun gain de role ne la depasse

# Pupitres consideres graves PAR ROLE (independamment de leur registre mesure).
_GRAVE_PUPITRES = {"basses"}


def role_gain(stem: Stem) -> float:
    """Gain lineaire d'un stem selon son ROLE et son REGISTRE (MIX-3).

    Fonction PURE de (pupitre, mediane des hauteurs) -> deterministe au hash :
      - percussions          -> PERCU_GAIN (devant) ;
      - pupitre grave (basses)
        OU registre grave mesure (mediane < GRAVE_PITCH_MAX, et stem non vide)
                               -> GRAVE_GAIN (boost compensatoire borne) ;
      - tout le reste (medium/aigu melodique) -> 1.0 (inchange, non denature).

    Le resultat est toujours <= GAIN_CEILING (borne sure declaree).
    """
    pupitre = stem.piste.pupitre
    if pupitre == "percussions":
        return PERCU_GAIN
    # Registre grave : par role (basses) ou par hauteur mediane mesuree.
    # Le garde `pitches` evite de classer grave un stem sans notes (mediane 0.0).
    pitches = stem.piste.instrument.notes
    if pupitre in _GRAVE_PUPITRES or (pitches and _median_pitch(stem) < GRAVE_PITCH_MAX):
        return GRAVE_GAIN
    return 1.0


def _pan_gains(pan: float) -> Tuple[float, float]:
    """Loi de panoramique -3dB a puissance constante. Retourne (gain_L, gain_R)."""
    pan = max(-1.0, min(1.0, float(pan)))
    angle = (pan + 1.0) * 0.25 * math.pi  # 0..pi/2
    return math.cos(angle), math.sin(angle)


# MIX-1 : eventail de pan (largeur stereo) pour ETALER les voix multiples d'UNE
# MEME famille. Placement deterministe de type quatuor classique vu du public :
# aigu a gauche -> grave a droite. Borne pour rester credible (pas de hard-pan).
FAN_PAN = 0.6


def _median_pitch(stem: Stem) -> float:
    """Hauteur mediane (registre) d'une voix. Pure -> deterministe."""
    pitches = [n.pitch for n in stem.piste.instrument.notes]
    return statistics.median(pitches) if pitches else 0.0


def voice_pans(stems: List[Stem]) -> Dict[int, float]:
    """Pan de CHAQUE voix (cle = piste.index), deterministe (MIX-1).

    - famille a 1 voix  -> pan HISTORIQUE du pupitre (retrocompat EXACTE : un
      solo, ou une voix seule de sa famille, ne bouge pas d'un iota) ;
    - famille a >= 2 voix -> voix triees par registre (mediane decroissante =
      aigu -> grave), puis etalees regulierement sur [-FAN_PAN, +FAN_PAN]
      (aigu a gauche, grave a droite : placement de quatuor classique).

    Fonction PURE du contenu des pistes : meme partition -> memes pans. Aucun
    random, aucun time(). Le placement ne touche QUE le pan, jamais le signal.
    """
    groupes: Dict[str, List[Stem]] = defaultdict(list)
    for s in stems:
        groupes[s.piste.pupitre].append(s)

    pans: Dict[int, float] = {}
    for pupitre, voix in groupes.items():
        if len(voix) <= 1:
            base = _PAN_TABLE.get(pupitre, 0.0)
            for s in voix:
                pans[s.piste.index] = base
            continue
        # Tri deterministe : mediane decroissante, puis index croissant (depart).
        ordonnees = sorted(voix, key=lambda s: (-_median_pitch(s), s.piste.index))
        k = len(ordonnees)
        for i, s in enumerate(ordonnees):
            pans[s.piste.index] = -FAN_PAN + (2.0 * FAN_PAN) * i / (k - 1)
    return pans


def mix(stems: List[Stem]) -> Tuple[np.ndarray, int]:
    """Somme les stems en un bus stereo float64 (shape (n, 2)).

    Retourne (audio_stereo, sample_rate). Leve ValueError si stems vide ou
    taux d'echantillonnage incoherents.
    """
    if not stems:
        raise ValueError("Aucun stem a mixer.")

    sample_rates = {s.sample_rate for s in stems}
    if len(sample_rates) != 1:
        raise ValueError(f"Taux d'echantillonnage incoherents entre stems: {sample_rates}")
    sample_rate = sample_rates.pop()

    n_max = max(s.audio.shape[0] for s in stems)
    bus = np.zeros((n_max, 2), dtype=np.float64)

    # MIX-1 : pan PAR VOIX (etale les familles multi-voix, solo inchange).
    pans = voice_pans(stems)
    for s in stems:
        # MIX-3 : gain par registre/role (percussions devant, graves compenses,
        # medium/aigu inchange) — remplace la table fixe. Coexiste avec le pan
        # MIX-1 (gain applique AVANT le pan, comme avant).
        gain = role_gain(s)
        gl, gr = _pan_gains(pans[s.piste.index])
        mono = s.audio.astype(np.float64, copy=False)
        n = mono.shape[0]
        bus[:n, 0] += mono * gain * gl
        bus[:n, 1] += mono * gain * gr

    return bus, sample_rate
