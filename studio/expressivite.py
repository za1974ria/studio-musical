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

import math
import random
from dataclasses import dataclass, field, replace
from typing import Dict, List, Optional, Sequence, Tuple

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

    --- Brique 5A.1 : rubato de phrase (MACRO-timing). Defaut = 0 -> AUCUN effet,
        donc un profil 5A reste bit-identique a l'existant (5A.1 strictement additif). ---
    rubato_ralenti_fin_pct   : ritardando de cadence en fin de phrase (0.06 = +6%).
    rubato_pousse_milieu_pct : legere poussee vers le sommet melodique (0.03 = -3%).
    rubato_courbe            : forme de la courbe ("cosine" ; toute autre valeur -> cosine).
    """

    seed: int
    vel_base: int = 72
    vel_accent_temps_fort: int = 12
    vel_jitter: int = 6
    timing_jitter_ms: float = 8.0
    duree_jitter_pct: float = 0.04
    rubato_ralenti_fin_pct: float = 0.0
    rubato_pousse_milieu_pct: float = 0.0
    rubato_courbe: str = "cosine"
    # --- Brique 5A.2 : articulation par note. Defaut = 0 -> AUCUN effet, donc un profil
    #     5A.1 reste bit-identique (5A.2 strictement additif). ---
    # art_legato   : 0..1, fraction du gap comblee pour les notes "lie" (1 -> bord-a-bord).
    # art_staccato : 0..1, raccourcissement des notes "detache" (0.4 -> duree x0.6).
    art_legato: float = 0.0
    art_staccato: float = 0.0
    # --- Brique 5A.3 : profils par instrument. Defaut = {} -> AUCUNE surcharge, donc
    #     un profil global reste bit-identique a la 5A.2 (5A.3 strictement additif). ---
    # Cle = nom d'instrument (str, ex. "Cello") OU programme GM (int, ex. 42) ; valeur =
    # dict partiel des champs a surcharger pour ce pupitre (les absents -> valeur globale).
    profils_instruments: Dict = field(default_factory=dict)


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

    def beat_duration(self) -> float:
        """Duree mediane d'un temps (sec), pour seuiller la detection de phrases.

        Tiree de l'ecart median entre temps reels. Fallback honnete 0.5 s (120 bpm)
        si la grille est absente -> la detection reste deterministe et bornee.
        """
        if len(self.beats) >= 2:
            spacings = [b - a for a, b in zip(self.beats, self.beats[1:]) if b > a]
            if spacings:
                spacings.sort()
                return spacings[len(spacings) // 2]
        return 0.5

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


@dataclass
class Phrase:
    """Un segment musical d'une voix : indices ordonnes de notes + bornes temporelles.

    indices : positions (dans la liste de notes triee passee a detecter_phrases).
    debut   : onset de la 1re note (sec). fin : fin de la note la plus tardive (sec).
    """

    indices: List[int]
    debut: float
    fin: float


def detecter_phrases(
    notes: Sequence[pretty_midi.Note],
    beat_s: float = 0.5,
    max_beats: float = 8.0,
) -> List[Phrase]:
    """Decoupe une VOIX en phrases, deterministe et sans aucun ML.

    CRITERE de frontiere (reproductible) : on ouvre une nouvelle phrase des qu'UN
    des deux est vrai entre la note courante et la phrase en cours :
      1) SILENCE : l'ecart (note.start - fin_max_de_la_phrase) >= 1 temps (beat_s) ;
      2) LONGUEUR MAX : la phrase couvre deja >= max_beats temps (defaut 8) -> on
         coupe pour eviter une phrase interminable.
    Les notes sont triees par onset ; `fin_max` suit la note la plus tardive (gere
    la polyphonie). Sans note -> aucune phrase.
    """
    src = sorted(range(len(notes)), key=lambda i: (notes[i].start, notes[i].pitch))
    if not src:
        return []

    gap_seuil = beat_s
    longueur_max = max_beats * beat_s

    phrases: List[Phrase] = []
    cur: List[int] = []
    debut = 0.0
    fin_max = 0.0
    for i in src:
        n = notes[i]
        if cur and (
            (n.start - fin_max) >= gap_seuil or (n.start - debut) >= longueur_max
        ):
            phrases.append(Phrase(indices=cur, debut=debut, fin=fin_max))
            cur = []
        if not cur:
            debut = n.start
            fin_max = n.end
        cur.append(i)
        fin_max = max(fin_max, n.end)
    if cur:
        phrases.append(Phrase(indices=cur, debut=debut, fin=fin_max))
    return phrases


def _courbe_rubato(p: float, p_peak: float, profil: ProfilExpressif) -> float:
    """Facteur de tempo LISSE en position p in [0,1] de la phrase (deterministe, sans rng).

    - ritardando de fin : poids (1-cos(pi*p))/2, ~0 au debut -> 1 a la cadence ;
    - poussee de sommet : bosse en cosinus surelevee, =1 au sommet melodique p_peak,
      ->0 a une demi-phrase de distance.
    factor > 1 = plus lent (intervalle dilate) ; < 1 = plus rapide (intervalle comprime).
    Clamp de securite a 0.2 -> jamais nul/negatif (onsets restent croissants).
    """
    fin = (1.0 - math.cos(math.pi * p)) / 2.0
    d = abs(p - p_peak)
    sommet = max(0.0, math.cos(math.pi * min(1.0, 2.0 * d)))
    factor = 1.0 + profil.rubato_ralenti_fin_pct * fin - profil.rubato_pousse_milieu_pct * sommet
    return max(0.2, factor)


def appliquer_rubato(
    phrase: Phrase, notes: Sequence[pretty_midi.Note], profil: ProfilExpressif
) -> dict[float, float]:
    """Re-place les onsets d'une phrase selon la courbe de rubato (macro-timing).

    Retourne un mapping {onset_original -> onset_rubato} pour les onsets DISTINCTS
    de la phrase. Methode : chaque intervalle inter-onset est dilate/comprime par le
    facteur de courbe, PUIS l'ensemble est renormalise pour conserver la duree totale
    de la phrase. Consequences garanties :
      - debut et fin de phrase INCHANGES -> les frontieres (et la synchro inter-voix)
        sont preservees ; le rubato ne fait que redistribuer le temps a l'interieur ;
      - tous les facteurs > 0 -> onsets STRICTEMENT croissants (jamais de croisement) ;
      - purement deterministe (aucun rng) : neutralite exacte quand les pct valent 0.
    """
    distinct = sorted({notes[i].start for i in phrase.indices})
    if len(distinct) < 2:
        return {d: d for d in distinct}
    span = distinct[-1] - distinct[0]
    if span <= 0:
        return {d: d for d in distinct}

    # Sommet melodique = note la plus aigue (onset le plus tot en cas d'egalite).
    peak_i = max(phrase.indices, key=lambda i: (notes[i].pitch, -notes[i].start))
    p_peak = (notes[peak_i].start - distinct[0]) / span

    intervals = [distinct[i + 1] - distinct[i] for i in range(len(distinct) - 1)]
    scaled: List[float] = []
    for i, iv in enumerate(intervals):
        milieu = ((distinct[i] + distinct[i + 1]) / 2.0 - distinct[0]) / span
        scaled.append(iv * _courbe_rubato(milieu, p_peak, profil))

    total = sum(intervals)
    total_scaled = sum(scaled)
    norm = total / total_scaled if total_scaled > 0 else 1.0

    mapping = {distinct[0]: distinct[0]}
    cum = distinct[0]
    for i in range(len(intervals)):
        cum += scaled[i] * norm
        mapping[distinct[i + 1]] = cum
    return mapping


def classer_articulation(
    notes: Sequence[pretty_midi.Note],
    seuil_legato: float = 0.10,
    seuil_staccato: float = 0.50,
) -> List[str]:
    """Classe chaque note d'une voix en "lie" / "detache" / "neutre" (deterministe, sans ML/rng).

    Critere purement geometrique base sur le GAP RELATIF vers la note suivante de la
    voix (= 1re note dont l'onset est strictement plus tard, ce qui gere les accords) :
        intervalle = onset_suivant - onset_note
        gap        = onset_suivant - fin_note      (sur durees d'origine)
        ratio      = gap / intervalle              (intervalle > 0, sinon "neutre")
    Seuils retenus (documentes) :
        ratio <= 0.10 (seuil_legato)   -> "lie"     (notes serrees, a lier bord-a-bord)
        ratio >= 0.50 (seuil_staccato) -> "detache" (note qui respire, a ecourter)
        sinon                          -> "neutre"  (on ne touche pas)
    La derniere note (pas de suivante) est "neutre". Resultat aligne sur l'ordre
    d'entree de `notes`.
    """
    order = sorted(range(len(notes)), key=lambda i: (notes[i].start, notes[i].pitch))
    labels = ["neutre"] * len(notes)
    for pos, i in enumerate(order):
        ni = notes[i]
        nxt = None
        for pos2 in range(pos + 1, len(order)):
            cand = notes[order[pos2]]
            if cand.start > ni.start:
                nxt = cand
                break
        if nxt is None:
            continue
        intervalle = nxt.start - ni.start
        if intervalle <= 0:
            continue
        ratio = (nxt.start - ni.end) / intervalle
        if ratio <= seuil_legato:
            labels[i] = "lie"
        elif ratio >= seuil_staccato:
            labels[i] = "detache"
    return labels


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

    # --- Rubato de phrase (MACRO-timing), applique AVANT le micro-timing 5A ---
    #     Courbe deterministe (aucun rng). Si les deux pct rubato valent 0 -> on garde
    #     les onsets d'origine (r[s] == s) -> sortie BIT-IDENTIQUE a la 5A (neutralite).
    rubato_actif = (
        profil.rubato_ralenti_fin_pct != 0.0 or profil.rubato_pousse_milieu_pct != 0.0
    )
    if rubato_actif:
        beat_s = sig.beat_duration()
        rubato_map: dict[float, float] = {}
        for phrase in detecter_phrases(src, beat_s):
            rubato_map.update(appliquer_rubato(phrase, src, profil))
        r = {s: rubato_map.get(s, s) for s in distinct}
    else:
        r = {s: s for s in distinct}

    # --- Passe 1 : un decalage d'attaque par onset distinct, borne a +/- la moitie
    #     de l'ecart (post-rubato) aux onsets voisins -> deux onsets ne se croisent jamais.
    #     Les ecarts/onsets de reference sont ceux APRES rubato (composition macro+micro). ---
    new_onset: dict[float, float] = {}
    for i, s in enumerate(distinct):
        rs = r[s]
        gap_prev = rs - r[distinct[i - 1]] if i > 0 else float("inf")
        gap_next = r[distinct[i + 1]] - rs if i + 1 < len(distinct) else float("inf")
        low = -min(max_shift_s, 0.5 * gap_prev)
        high = min(max_shift_s, 0.5 * gap_next)
        offset = rng.uniform(low, high) if high > low else 0.0
        new_onset[s] = max(0.0, rs + offset)

    # Onset suivant (pour plafonner l'extension de duree, anti-chevauchement).
    next_onset_new: dict[float, float] = {}
    next_onset_orig: dict[float, float] = {}
    for i, s in enumerate(distinct):
        next_onset_new[s] = new_onset[distinct[i + 1]] if i + 1 < len(distinct) else float("inf")
        next_onset_orig[s] = distinct[i + 1] if i + 1 < len(distinct) else float("inf")

    # --- Articulation 5A.2 (classe -> duree de BASE), deterministe, AUCUN rng. ---
    #     art_legato=art_staccato=0 -> base == orig_dur pour toute classe -> la suite
    #     est bit-identique a la 5A.1 (neutralite, a prouver par test).
    articulations = classer_articulation(src)

    # --- Passe 2 : velocite (accent + jitter) ; duree = BASE articulee puis jitter 5A,
    #     enfin plafonnement anti-chevauchement (ordre fixe). ---
    out: List[pretty_midi.Note] = []
    for idx, n in enumerate(src):
        ns = new_onset[n.start]
        accent = sig.accent(n.start, profil)
        vel = _clamp_velocity(profil.vel_base + accent + rng.randint(-profil.vel_jitter, profil.vel_jitter))

        orig_dur = n.end - n.start
        art = articulations[idx]
        if art == "lie":
            # Comble une fraction du gap vers l'onset suivant (le cap garde end <= suivant).
            gap = next_onset_orig[n.start] - n.end
            base = orig_dur + profil.art_legato * max(0.0, gap)
        elif art == "detache":
            # Ecourte la note -> agrandit le silence, n'affecte pas l'onset suivant.
            base = orig_dur * (1.0 - profil.art_staccato)
        else:
            base = orig_dur

        # Le jitter de duree 5A module AUTOUR de la base articulee (tirage rng inchange).
        dur = base * (1.0 + rng.uniform(-profil.duree_jitter_pct, profil.duree_jitter_pct))
        dur = max(_MIN_DUR_S, dur)
        # Fin plafonnee au nouvel onset suivant -> a.end <= b.start (aucun chevauchement cree).
        # cap > ns toujours (onsets strictement croissants), donc duree reste > 0.
        cap = next_onset_new[n.start]
        ne = min(ns + dur, cap)

        out.append(pretty_midi.Note(velocity=vel, pitch=int(n.pitch), start=float(ns), end=float(ne)))

    return out


def profil_pour_instrument(
    profil_global: ProfilExpressif, instrument: pretty_midi.Instrument
) -> ProfilExpressif:
    """Resout le profil effectif d'UN instrument (surcharge opt-in par pupitre).

    Sans surcharge applicable -> RETOURNE LE PROFIL GLOBAL TEL QUEL (meme objet) :
    neutralite absolue (sortie bit-identique a la 5A.2). Sinon -> COPIE du global
    (dataclasses.replace) avec UNIQUEMENT les champs surcharges remplaces ; les
    champs absents gardent la valeur globale, le SEED reste celui du global sauf
    surcharge explicite. La cle est resolue de facon deterministe :
        1) nom de l'instrument (str) s'il figure dans profils_instruments ;
        2) sinon programme GM (int) s'il y figure ;
        3) sinon aucune surcharge -> profil global.
    Le champ profils_instruments lui-meme n'est jamais surchargeable (ignore).
    """
    overrides = profil_global.profils_instruments
    if not overrides:
        return profil_global

    cle = None
    if instrument.name in overrides:
        cle = instrument.name
    elif instrument.program in overrides:
        cle = instrument.program
    if cle is None:
        return profil_global

    surcharge = {
        k: v for k, v in overrides[cle].items() if k != "profils_instruments"
    }
    if not surcharge:
        return profil_global
    return replace(profil_global, **surcharge)


def humaniser_partition(partition_midi: pretty_midi.PrettyMIDI, profil: ProfilExpressif) -> None:
    """Humanise EN PLACE chaque instrument d'un PrettyMIDI selon le profil (seede).

    Chaque instrument est humanise avec le profil RESOLU pour ce pupitre (5A.3 :
    surcharge opt-in). Si profils_instruments est vide, chaque instrument recoit le
    profil global inchange -> meme partition + meme seed = sortie bit-identique a la
    5A.2. Les pistes de percussion (canal drum) sont humanisees aussi (velocite/timing).
    """
    sig = SignatureRythmique.from_pretty_midi(partition_midi)
    for inst in partition_midi.instruments:
        if not inst.notes:
            continue
        profil_inst = profil_pour_instrument(profil, inst)
        inst.notes = humaniser(inst.notes, profil_inst, sig)
