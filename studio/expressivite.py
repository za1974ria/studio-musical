"""expressivite.py — humanisation DETERMINISTE et reproductible au hash (Brique 5A).

Le socle de rendu est litteral : la velocite et le timing des notes proviennent
tels quels du MIDI source (pretty_midi.Note.velocity / .start / .end). Ce module,
OPT-IN et isole, ajoute un "souffle" : accent metrique, micro-variation de
velocite, micro-decalage d'attaque et variation legere de duree.

DETERMINISME STRICT : toute variation est tiree d'un unique random.Random(seed)
derive du ProfilExpressif. Aucun random global, aucun time(), aucun os.urandom.
Meme notes + meme seed => sortie identique au hash pres. C'est teste, pas suppose.

GARANTIES :
  - velocite clampee dans [1, 127] (jamais note-off accidentel, jamais hors borne) ;
  - les notes simultanees (accords) partagent le MEME decalage d'attaque -> l'accord
    reste vertical ;
  - le micro-decalage d'attaque est borne a la moitie de l'ecart aux onsets voisins
    -> deux onsets distincts ne peuvent jamais se croiser (pas de chevauchement cree) ;
  - duree > 0, et l'extension de duree est plafonnee a l'onset suivant.
"""

from __future__ import annotations

import random
from dataclasses import dataclass, field
from typing import List, Optional, Sequence, Tuple

import pretty_midi

# Duree minimale d'une note humanisee (s) : garde-fou anti-duree nulle/negative.
_MIN_DUR_S = 0.001


@dataclass
class ProfilExpressif:
    """Parametres bornes de l'humanisation. Valeurs par defaut = souffle leger neutre.

    seed                  : graine unique -> reproductibilite au hash.
    vel_base              : velocite de reference avant accent/jitter.
    vel_accent_temps_fort : bonus de velocite sur un temps fort (downbeat).
    vel_jitter            : amplitude max (+/-) du bruit de velocite (entier).
    timing_jitter_ms      : micro-decalage d'attaque max (+/-), en millisecondes.
    duree_jitter_pct      : variation max (+/-) de duree, en fraction (0.04 = +/-4%).
    """

    seed: int
    vel_base: int = 72
    vel_accent_temps_fort: int = 12
    vel_jitter: int = 6
    timing_jitter_ms: float = 8.0
    duree_jitter_pct: float = 0.04


@dataclass
class SignatureRythmique:
    """Grille metrique reelle d'une partition (en secondes), pour placer les accents.

    beats     : onsets de tous les temps (sec).
    downbeats : onsets des temps forts / debuts de mesure (sec).
    Si la grille est vide (pas d'info de tempo), aucun accent metrique n'est applique
    (declare tel quel : pure variation de velocite, pas d'accentuation).
    """

    numerator: int = 4
    denominator: int = 4
    beats: Tuple[float, ...] = field(default_factory=tuple)
    downbeats: Tuple[float, ...] = field(default_factory=tuple)

    @classmethod
    def from_pretty_midi(cls, midi: pretty_midi.PrettyMIDI) -> "SignatureRythmique":
        """Construit la grille metrique reelle a partir de l'objet PrettyMIDI."""
        num, den = 4, 4
        if midi.time_signature_changes:
            ts = midi.time_signature_changes[0]
            num, den = int(ts.numerator), int(ts.denominator)
        beats = tuple(float(b) for b in midi.get_beats())
        downbeats = tuple(float(b) for b in midi.get_downbeats())
        return cls(numerator=num, denominator=den, beats=beats, downbeats=downbeats)

    def _tolerance(self) -> float:
        """Tolerance d'alignement (sec) : ~6% de l'ecart median entre temps."""
        if len(self.beats) >= 2:
            spacings = [b - a for a, b in zip(self.beats, self.beats[1:]) if b > a]
            if spacings:
                spacings.sort()
                median = spacings[len(spacings) // 2]
                return max(0.005, 0.06 * median)
        return 0.06  # fallback honnete si pas de grille exploitable

    def accent(self, t: float, profil: ProfilExpressif) -> int:
        """Bonus de velocite metrique a l'instant t : fort sur downbeat, moitie sur temps."""
        if not self.beats:
            return 0
        tol = self._tolerance()
        if self.downbeats and min(abs(t - d) for d in self.downbeats) <= tol:
            return profil.vel_accent_temps_fort
        if min(abs(t - b) for b in self.beats) <= tol:
            return profil.vel_accent_temps_fort // 2
        return 0


def _clamp_velocity(v: int) -> int:
    """Clampe une velocite dans [1, 127] (inclus dans [0,127], jamais note-off)."""
    return max(1, min(127, int(v)))


def humaniser(
    notes: Sequence[pretty_midi.Note],
    profil: ProfilExpressif,
    signature_rythmique: Optional[SignatureRythmique] = None,
) -> List[pretty_midi.Note]:
    """Retourne une NOUVELLE liste de notes humanisees, deterministe pour (notes, seed).

    N'altere jamais les notes d'entree. Tri stable par (start, pitch). Un unique
    random.Random(seed) est consomme dans un ordre fixe -> reproductible au hash.
    """
    sig = signature_rythmique or SignatureRythmique()
    rng = random.Random(profil.seed)

    src = sorted(notes, key=lambda n: (n.start, n.pitch))
    if not src:
        return []

    max_shift_s = profil.timing_jitter_ms / 1000.0

    # --- Onsets distincts (les accords partagent un onset) ---
    distinct: List[float] = []
    for n in src:
        if not distinct or n.start != distinct[-1]:
            distinct.append(n.start)

    # --- Passe 1 : un decalage d'attaque par onset distinct, borne a +/- la moitie
    #     de l'ecart aux onsets voisins -> deux onsets ne peuvent jamais se croiser. ---
    new_onset: dict[float, float] = {}
    for i, s in enumerate(distinct):
        gap_prev = s - distinct[i - 1] if i > 0 else float("inf")
        gap_next = distinct[i + 1] - s if i + 1 < len(distinct) else float("inf")
        low = -min(max_shift_s, 0.5 * gap_prev)
        high = min(max_shift_s, 0.5 * gap_next)
        offset = rng.uniform(low, high) if high > low else 0.0
        new_onset[s] = max(0.0, s + offset)

    # Onset suivant (pour plafonner l'extension de duree, anti-chevauchement).
    next_onset_new: dict[float, float] = {}
    for i, s in enumerate(distinct):
        next_onset_new[s] = new_onset[distinct[i + 1]] if i + 1 < len(distinct) else float("inf")

    # --- Passe 2 : velocite (accent + jitter) et duree (jitter), ordre fixe. ---
    out: List[pretty_midi.Note] = []
    for n in src:
        ns = new_onset[n.start]
        accent = sig.accent(n.start, profil)
        vel = _clamp_velocity(profil.vel_base + accent + rng.randint(-profil.vel_jitter, profil.vel_jitter))

        orig_dur = n.end - n.start
        dur = orig_dur * (1.0 + rng.uniform(-profil.duree_jitter_pct, profil.duree_jitter_pct))
        dur = max(_MIN_DUR_S, dur)
        # Fin plafonnee au nouvel onset suivant -> a.end <= b.start (aucun chevauchement cree).
        # cap > ns toujours (onsets strictement croissants), donc duree reste > 0.
        cap = next_onset_new[n.start]
        ne = min(ns + dur, cap)

        out.append(pretty_midi.Note(velocity=vel, pitch=int(n.pitch), start=float(ns), end=float(ne)))

    return out


def humaniser_partition(partition_midi: pretty_midi.PrettyMIDI, profil: ProfilExpressif) -> None:
    """Humanise EN PLACE chaque instrument d'un PrettyMIDI selon le profil (seede).

    Chaque instrument est humanise avec le meme seed -> meme partition + meme seed =
    sortie identique. Les pistes de percussion (canal drum) sont humanisees aussi
    (velocite/timing), ce qui reste musicalement valide.
    """
    sig = SignatureRythmique.from_pretty_midi(partition_midi)
    for inst in partition_midi.instruments:
        if not inst.notes:
            continue
        inst.notes = humaniser(inst.notes, profil, sig)
