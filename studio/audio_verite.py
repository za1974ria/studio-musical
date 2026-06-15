"""audio_verite.py — mesure REELLE du niveau d'un WAV (preuve signal vs silence).

Lit le fichier audio sur disque via soundfile et calcule RMS et crete (peak) en
dBFS reels, plus la duree et le nombre de frames. Aucune valeur supposee : tout
provient des echantillons lus. La reference plein-echelle est 1.0 (audio float),
donc 0 dBFS == amplitude 1.0.

Un fichier strictement silencieux (que des zeros) donne rms_dbfs == -inf et
peak_dbfs == -inf : c'est declare tel quel, jamais maquille en valeur finie.
"""

from __future__ import annotations

import math
from pathlib import Path
from typing import Union

import numpy as np
import soundfile as sf

# Plancher de quantification 16 bit ~ -96 dBFS ; en-dessous on considere silence.
SILENCE_FLOOR_DBFS = -90.0


def _dbfs(amplitude: float) -> float:
    """Convertit une amplitude lineaire (reference plein-echelle 1.0) en dBFS.

    Retourne -inf pour une amplitude nulle (silence absolu), sans tricher.
    """
    if amplitude <= 0.0:
        return float("-inf")
    return 20.0 * math.log10(amplitude)


def niveau(path: Union[str, Path]) -> dict:
    """Mesure le niveau reel d'un WAV. Retourne rms_dbfs, peak_dbfs, duree_s, n_frames.

    Le calcul est fait sur le down-mix mono (moyenne des canaux) si le fichier est
    multicanal, de facon a refleter le niveau global du programme. Leve une
    exception si le fichier est introuvable ou illisible (echec declare, pas masque).
    """
    p = Path(path)
    if not p.exists():
        raise FileNotFoundError(f"Audio introuvable : {p}")

    audio, sr = sf.read(str(p), dtype="float64", always_2d=False)
    n_frames = int(audio.shape[0]) if audio.ndim >= 1 else 0
    duree_s = float(n_frames / sr) if sr else 0.0

    if audio.size == 0:
        return {
            "path": str(p),
            "rms_dbfs": float("-inf"),
            "peak_dbfs": float("-inf"),
            "duree_s": duree_s,
            "n_frames": n_frames,
            "sample_rate": int(sr),
            "channels": 0,
        }

    channels = int(audio.shape[1]) if audio.ndim == 2 else 1
    mono = audio.mean(axis=1) if audio.ndim == 2 else audio

    peak = float(np.max(np.abs(mono)))
    rms = float(np.sqrt(np.mean(np.square(mono))))

    return {
        "path": str(p),
        "rms_dbfs": _dbfs(rms),
        "peak_dbfs": _dbfs(peak),
        "duree_s": duree_s,
        "n_frames": n_frames,
        "sample_rate": int(sr),
        "channels": channels,
    }


def est_silence(path: Union[str, Path], seuil_dbfs: float = SILENCE_FLOOR_DBFS) -> bool:
    """True si le RMS reel du fichier est sous le seuil (donc silence). Mesure reelle."""
    return niveau(path)["rms_dbfs"] <= seuil_dbfs
