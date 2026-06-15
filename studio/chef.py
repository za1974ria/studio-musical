"""chef.py — sommation des stems en un bus stereo, avec gain et panoramique.

Le chef d'orchestre aligne tous les stems sur la duree maximale (zero-padding),
applique un gain par pupitre et un panoramique deterministe (loi de pan -3dB,
sin/cos), puis somme en un bus stereo float64. Tout est purement arithmetique
numpy -> reproductible au bit pres.
"""

from __future__ import annotations

import math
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
_GAIN_TABLE: Dict[str, float] = {
    "percussions": 0.85,
    "basses": 0.95,
}


def _pan_gains(pan: float) -> Tuple[float, float]:
    """Loi de panoramique -3dB a puissance constante. Retourne (gain_L, gain_R)."""
    pan = max(-1.0, min(1.0, float(pan)))
    angle = (pan + 1.0) * 0.25 * math.pi  # 0..pi/2
    return math.cos(angle), math.sin(angle)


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

    for s in stems:
        gain = _GAIN_TABLE.get(s.piste.pupitre, 1.0)
        gl, gr = _pan_gains(_PAN_TABLE.get(s.piste.pupitre, 0.0))
        mono = s.audio.astype(np.float64, copy=False)
        n = mono.shape[0]
        bus[:n, 0] += mono * gain * gl
        bus[:n, 1] += mono * gain * gr

    return bus, sample_rate
