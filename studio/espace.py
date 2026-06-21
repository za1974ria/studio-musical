"""espace.py — espace acoustique de salle de concert (reverb Freeverb deterministe).

MIX-4 : applique une reverb de salle sur le BUS MASTER stereo, en numpy PUR, sans
aucun rng ni time() -> sortie bit-exacte reproductible pour (audio, parametres).
Le rendu mecanique (chemin profil_expressif=None de studio.render) NE passe PAS par
ce module : il reste strictement SEC (cf. studio.render, gate sur le rendu humanise).

Architecture Freeverb classique (Schroeder/Moorer, tunings Jezar) :
  - 8 filtres COMB en parallele (feedback + amortissement passe-bas 1 pole) par canal ;
  - 4 filtres ALLPASS en serie par canal (diffusion) ;
  - reseaux L/R DECORRELES : le canal droit decale toutes les longueurs de +23
    samples (« stereospread ») -> correlation L/R basse, image large ;
  - melange wet/dry final ; la sortie a la MEME longueur que l'entree + une QUEUE
    (_TAIL_S de traine de salle, le signal direct etant zero-padde sur la queue).

DETERMINISME ET PERFORMANCE : les filtres a feedback sont vectorises par BLOCS de
la longueur du delai D (la dependance recurrente est a lag D : un bloc ne depend
que du bloc precedent, deja calcule). C'est ALGORITHMIQUEMENT IDENTIQUE a une boucle
par echantillon (verifie au 1e-9 pres), mais en O(n/D) iterations Python -> rapide.
Le pole d'amortissement (lag 1) du comb est calcule par un lfilter 1-pole exact.
"""

from __future__ import annotations

import numpy as np
from scipy.signal import lfilter

# Longueurs de delai de reference (samples @ 44100 Hz), tunings historiques Jezar.
_COMB_TUNING = (1116, 1188, 1277, 1356, 1422, 1491, 1557, 1617)
_ALLPASS_TUNING = (556, 441, 341, 225)
_STEREO_SPREAD = 23  # decalage du canal droit -> decorrelation L/R

_ALLPASS_FEEDBACK = 0.5
_FIXED_GAIN = 0.015  # gain d'entree Freeverb (evite la surcharge des combs)
_TAIL_S = 3.5        # queue laissee apres la fin du signal (decroissance de salle)

# Salle de concert ample par defaut (dosage valide a l'oreille via A/B).
SALLE_CONCERT = dict(room_size=0.85, damping=0.25, width=1.0, wet=0.28, dry=0.85)


def _scale(length: int, sr: int) -> int:
    """Met une longueur de delai de reference (44100) a l'echelle du sr reel."""
    if sr == 44100:
        return int(length)
    return max(1, int(round(length * sr / 44100.0)))


def _pad_blocks(x: np.ndarray, delay: int) -> "tuple[np.ndarray, int]":
    """Zero-pad x a un multiple de delay. Retourne (x_pad, n_original)."""
    n = x.shape[0]
    nblocks = (n + delay - 1) // delay
    pad = nblocks * delay - n
    if pad:
        x = np.concatenate([x, np.zeros(pad, dtype=np.float64)])
    return x, n


def _comb(x: np.ndarray, delay: int, feedback: float, damp: float) -> np.ndarray:
    """Comb amorti (lowpass-feedback) vectorise par blocs de `delay`. Exact.

    Recurrence (Freeverb) : out[n]=buf[n-D] ; fs[n]=(1-damp)buf[n-D]+damp*fs[n-1] ;
    buf[n]=x[n]+feedback*fs[n]. Par bloc de D, buf[n-D] = buffer du bloc precedent
    -> on calcule fs par un lfilter 1-pole (b=[1-damp], a=[1,-damp]) sur ce buffer.
    """
    x_pad, n = _pad_blocks(x, delay)
    nblocks = x_pad.shape[0] // delay
    y = np.empty_like(x_pad)
    buf_prev = np.zeros(delay, dtype=np.float64)   # buffer du bloc precedent (= buf[n-D])
    fs_zi = np.zeros(1, dtype=np.float64)          # etat du pole d'amortissement (lag 1)
    b = np.array([1.0 - damp], dtype=np.float64)
    a = np.array([1.0, -damp], dtype=np.float64)
    for k in range(nblocks):
        seg = x_pad[k * delay:(k + 1) * delay]
        fs_block, fs_zi = lfilter(b, a, buf_prev, zi=fs_zi)
        y[k * delay:(k + 1) * delay] = buf_prev      # out[n] = buf[n-D]
        buf_prev = seg + feedback * fs_block         # buf[n] = x[n] + fb*fs[n]
    return y[:n]


def _allpass(x: np.ndarray, delay: int, feedback: float) -> np.ndarray:
    """Allpass de diffusion (Schroeder) vectorise par blocs de `delay`. Exact.

    out[n] = -x[n] + ap[n-D] ; ap[n] = x[n] + feedback*ap[n-D]. Pas d'amortissement
    -> pur vecteur par bloc (le bloc ne depend que de ap du bloc precedent).
    """
    x_pad, n = _pad_blocks(x, delay)
    nblocks = x_pad.shape[0] // delay
    y = np.empty_like(x_pad)
    ap_prev = np.zeros(delay, dtype=np.float64)
    for k in range(nblocks):
        seg = x_pad[k * delay:(k + 1) * delay]
        y[k * delay:(k + 1) * delay] = -seg + ap_prev
        ap_prev = seg + feedback * ap_prev
    return y[:n]


def _reverb_canal(mono: np.ndarray, sr: int, room_size: float, damping: float,
                  spread: int) -> np.ndarray:
    """Reseau Freeverb d'un canal : 8 combs en parallele (somme) + 4 allpass serie."""
    acc = np.zeros(mono.shape[0], dtype=np.float64)
    for tuning in _COMB_TUNING:
        acc += _comb(mono, _scale(tuning + spread, sr), room_size, damping)
    out = acc
    for tuning in _ALLPASS_TUNING:
        out = _allpass(out, _scale(tuning + spread, sr), _ALLPASS_FEEDBACK)
    return out


def appliquer_reverb(audio_stereo: np.ndarray, sr: int,
                     room_size: float = 0.85, damping: float = 0.25,
                     width: float = 1.0, wet: float = 0.28,
                     dry: float = 0.85) -> np.ndarray:
    """Reverb de salle stereo decorrelee (Freeverb). Retourne un stereo float64.

    audio_stereo : (n, 2) float (ou (n,) -> duplique). Sortie : (n + queue, 2), meme sr.
    room_size in [0,1) (taille/RT60), damping in [0,1] (amortissement aigus),
    width in [0,1] (largeur stereo du wet), wet/dry = niveaux de melange. Pur numpy,
    deterministe. Reseaux L/R distincts (droit decale de _STEREO_SPREAD) -> corr L/R basse.
    """
    a = np.asarray(audio_stereo, dtype=np.float64)
    if a.ndim == 1:
        a = np.stack([a, a], axis=1)
    n = a.shape[0]
    tail = int(round(_TAIL_S * sr))
    # Prolonge l'entree (zero-pad) pour laisser la reverb decroitre apres la fin.
    L = np.concatenate([a[:, 0], np.zeros(tail, dtype=np.float64)])
    R = np.concatenate([a[:, 1], np.zeros(tail, dtype=np.float64)])

    # Entree mixee mono, attenuee par le gain fixe Freeverb, injectee dans les 2 reseaux.
    mono_in = (L + R) * _FIXED_GAIN
    wetL = _reverb_canal(mono_in, sr, room_size, damping, spread=0)
    wetR = _reverb_canal(mono_in, sr, room_size, damping, spread=_STEREO_SPREAD)

    # Largeur stereo du wet : width=1 -> L/R pleinement distincts ; width=0 -> mono.
    w1 = width * 0.5 + 0.5
    w2 = (1.0 - width) * 0.5
    outL = wetL * w1 + wetR * w2
    outR = wetR * w1 + wetL * w2

    out = np.empty((n + tail, 2), dtype=np.float64)
    out[:, 0] = outL * wet + L * dry
    out[:, 1] = outR * wet + R * dry
    return out
