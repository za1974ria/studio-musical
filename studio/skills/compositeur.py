"""compositeur.py — skill GÉNÉRATEUR : compose une pièce algorithmique multi-voix
HARMONIQUEMENT JUSTE et l'écrit en MIDI, prête pour jouer.py.

Contrat (voir skills/README.md) :
  - OPT-IN / ISOLÉ : rien dans le socle audio (studio.studio) ne l'importe. Ce
    skill GÉNÈRE une source (un .mid dans input/), il n'altère aucun rendu.
  - DÉTERMINISTE AU BIT PRÈS : même (tonalite, grille, graine, nb_mesures, tempo,
    ENSEMBLE) => MIDI identique => même SHA256. Aucun aléatoire non graine (le
    « mouvement » mélodique est piloté par une suite déterministe, Fibonacci).
  - HONNÊTE : aucune donnée fabriquée, aucun faux statut. Après écriture, le module
    RELIT le MIDI produit et VÉRIFIE lui-même que 100 % des notes tombent dans
    l'accord de leur mesure (index de mesure réel, dérivé des downbeats du fichier,
    pas d'un calcul de temps flottant accumulé). Une seule faute => RuntimeError.
    JAMAIS de faux « 0 frottement ».
  - INSTRUMENTAL PUR : aucune voix, aucun chant — uniquement des pupitres
    instrumentaux (timbres General MIDI).

ENSEMBLES PARAMÉTRABLES : le compositeur n'est plus figé sur le quatuor à cordes.
Il accepte une DÉFINITION D'ENSEMBLE (liste de pupitres : nom, programme GM, rôle
∈ {mélodie, intérieure, basse}, registre). `QUATUOR_CORDES` reste l'ensemble PAR
DÉFAUT, défini avec EXACTEMENT les mêmes programmes/registres/rôles/rythmes
qu'avant -> rétro-compatibilité au bit près (même SHA256). D'autres ensembles
prêts sont fournis (trio, quintette, piano, cordes+flûte, bois), chacun une simple
donnée lisible et extensible.

PRINCIPE MUSICAL : la suite de Fibonacci pilote le MOUVEMENT (quel ton de l'accord,
quel registre), MAIS chaque note est CONTRAINTE à une pitch-class de l'accord en
cours — on ne pioche jamais hors de l'accord. Les pupitres de rôle « basse »
tiennent la fondamentale ; la cadence finale des pupitres « mélodie » retombe sur
la fondamentale de l'accord conclusif (la tonique quand la grille s'achève dessus).
"""

from __future__ import annotations

import bisect
import hashlib
from dataclasses import dataclass, field
from pathlib import Path
from typing import Dict, List, Sequence, Tuple, Union

import pretty_midi

REPO_ROOT = Path(__file__).resolve().parent.parent.parent
DEFAULT_INPUT = REPO_ROOT / "input"

# Programmes General MIDI utilisés par les ensembles fournis.
GM_VIOLON = 40   # Violin
GM_ALTO = 41     # Viola
GM_VIOLONCELLE = 42  # Cello
GM_CONTREBASSE = 43  # Contrabass
GM_PIANO = 0     # Acoustic Grand Piano
GM_FLUTE = 73    # Flute
GM_HAUTBOIS = 68  # Oboe
GM_CLARINETTE = 71  # Clarinet
GM_BASSON = 70   # Bassoon

BEATS_PAR_MESURE = 4  # 4/4 — nb de temps (noires) par mesure pour la signature défaut
SIGNATURE_DEFAUT = (4, 4)  # (numérateur, dénominateur) par défaut -> rétro-compat
VELOCITE = 80

# Pitch-classes des notes (français + anglais), pour parser tonalité et accords.
_BASE_PC = {
    "do": 0, "ré": 2, "re": 2, "mi": 4, "fa": 5, "sol": 7, "la": 9, "si": 11,
    "c": 0, "d": 2, "e": 4, "f": 5, "g": 7, "a": 9, "b": 11,
}

# Grille d'accords par défaut en ré mineur : Dm Gm A Dm Bb Gm A Dm.
# Structure claire : [(nom, {pitch_classes}), ...].
GRILLE_RE_MINEUR: List[Tuple[str, frozenset]] = [
    ("Dm", frozenset({2, 5, 9})),    # ré fa la
    ("Gm", frozenset({7, 10, 2})),   # sol si♭ ré
    ("A", frozenset({9, 1, 4})),     # la do♯ mi  (dominante majeure)
    ("Dm", frozenset({2, 5, 9})),    # ré fa la
    ("Bb", frozenset({10, 2, 5})),   # si♭ ré fa
    ("Gm", frozenset({7, 10, 2})),   # sol si♭ ré
    ("A", frozenset({9, 1, 4})),     # la do♯ mi
    ("Dm", frozenset({2, 5, 9})),    # ré fa la  (cadence sur la tonique)
]

# Registres (intervalle MIDI fermé) historiques du quatuor. Chaque intervalle
# couvre > 1 octave : pour toute pitch-class il existe au moins un candidat.
REGISTRE_VIOLON_I = (67, 84)   # G4..C6
REGISTRE_VIOLON_II = (62, 79)  # D4..G5
REGISTRE_ALTO = (55, 72)       # G3..C5
REGISTRE_VIOLONCELLE = (36, 55)  # C2..G3


# ════════════════════════════════════════════════════════════════════════════
#  ENSEMBLES — définition paramétrable (pupitres : nom, GM, rôle, registre, rythme)
# ════════════════════════════════════════════════════════════════════════════
# Rôles reconnus. Ils pilotent la génération : « basse » tient la fondamentale
# (pas de Fibonacci) ; « mélodie » porte la cadence finale ; « intérieure » étoffe.
ROLE_MELODIE = "mélodie"
ROLE_INTERIEURE = "intérieure"
ROLE_BASSE = "basse"
ROLES_VALIDES = {ROLE_MELODIE, ROLE_INTERIEURE, ROLE_BASSE}

# Rythmes nommés -> liste d'évènements (offset_en_temps, durée_en_temps). 4/4.
# « noires » = 4 noires ; « blanches » = 2 blanches ; « ronde » = 1 ronde.
RYTHMES: Dict[str, List[Tuple[int, int]]] = {
    "noires": [(0, 1), (1, 1), (2, 1), (3, 1)],
    "blanches": [(0, 2), (2, 2)],
    "ronde": [(0, 4)],
}
# Rythme par défaut selon le rôle (si le pupitre ne le précise pas).
RYTHME_DEFAUT_ROLE = {
    ROLE_MELODIE: "noires",
    ROLE_INTERIEURE: "noires",
    ROLE_BASSE: "ronde",
}

# ════════════════════════════════════════════════════════════════════════════
#  SIGNATURES RYTHMIQUES — patterns d'évènements qui REMPLISSENT exactement la mesure
# ════════════════════════════════════════════════════════════════════════════
# Une SIGNATURE (numérateur, dénominateur) est encodée telle quelle dans le MIDI
# (pretty_midi.TimeSignature) -> get_downbeats() rend les VRAIES frontières de
# mesure. Les durées des patterns sont en TEMPS (= noires), converties en secondes
# via spb (60/tempo) comme aujourd'hui. La somme des durées d'un pattern vaut le
# nombre de NOIRES par mesure : `_beats_mesure((num, den)) = num * 4 / den`.
#   4/4 -> 4 noires ; 3/4 -> 3 ; 6/8 -> 3 (six croches = trois noires) ; 2/4 -> 2.
SIGNATURES_SUPPORTEES = {(4, 4), (3, 4), (6, 8), (2, 4)}


def _beats_mesure(signature: Tuple[int, int]) -> float:
    """Nombre de NOIRES par mesure pour une signature (num/den)."""
    num, den = signature
    return num * 4.0 / den


# Patterns par (signature, rôle) pour les signatures NON-défaut, rythme « plat ».
# La basse n'y figure pas : elle tient la fondamentale sur TOUTE la mesure (gérée
# génériquement dans `_evenements`). Le 4/4 plat n'utilise jamais cette table : il
# passe par la logique HISTORIQUE (RYTHMES par pupitre) -> rétro-compat au bit près.
SIGNATURE_PATTERNS: Dict[Tuple[int, int], Dict[str, List[Tuple[float, float]]]] = {
    # 3/4 — valse « oum-pa-pa » : basse temps 1, accords légers temps 2-3.
    (3, 4): {
        ROLE_MELODIE:    [(0, 1), (1, 1), (2, 1)],
        ROLE_INTERIEURE: [(1, 1), (2, 1)],
    },
    # 6/8 — groupé en deux temps pointés : mélodie en six croches, voix internes
    # en deux noires pointées (la basse tient la noire pointée x2 = mesure pleine).
    (6, 8): {
        ROLE_MELODIE:    [(0, 0.5), (0.5, 0.5), (1, 0.5), (1.5, 0.5), (2, 0.5), (2.5, 0.5)],
        ROLE_INTERIEURE: [(0, 1.5), (1.5, 1.5)],
    },
    # 2/4 — marche vive à deux temps.
    (2, 4): {
        ROLE_MELODIE:    [(0, 1), (1, 1)],
        ROLE_INTERIEURE: [(0, 1), (1, 1)],
    },
}


# ── RYTHMES VIVANTS — motifs animés, DÉTERMINISTES, alignés sur des positions nettes
# Ils REMPLACENT les noires plates des voix non-basse par des motifs plus vivants
# (toujours contraints à l'accord par le moteur). Définis comme fonctions du nombre
# de noires `beats` pour s'adapter à TOUTE signature ; positions sur la demi-noire,
# aucune dérive flottante. La basse reste tenue (gérée à part).
def _style_croches(beats: float) -> List[Tuple[float, float]]:
    """Balancé : croches courantes (subdivision en demi-temps) sur toute la mesure."""
    n = int(round(beats * 2))
    return [(i * 0.5, 0.5) for i in range(n)]


def _style_syncope(beats: float) -> List[Tuple[float, float]]:
    """Syncopé : attaque sur le 1er demi-temps puis notes décalées sur les contretemps.

    Pour `beats` noires : une croche d'élan, des notes d'un temps posées sur les
    contretemps (positions .5, 1.5, …), une croche de chute. Somme = beats.
    """
    n = int(round(beats))
    evts: List[Tuple[float, float]] = [(0.0, 0.5)]
    pos = 0.5
    for _ in range(n - 1):
        evts.append((pos, 1.0)); pos += 1.0
    evts.append((pos, 0.5))
    return evts


STYLES_VIVANTS = {
    "syncopé": _style_syncope,
    "balancé": _style_croches,
}


@dataclass(frozen=True)
class Pupitre:
    """Un pupitre instrumental : nom, programme GM, rôle, registre, rythme.

    `rythme=None` => rythme par défaut du rôle (mélodie/intérieure -> noires,
    basse -> ronde). Le registre (lo, hi) doit couvrir au moins une octave pour
    qu'une pitch-class y ait toujours un candidat.
    """

    nom: str
    programme_gm: int
    role: str
    registre: Tuple[int, int]
    rythme: str = None  # type: ignore[assignment]

    def evenements(self) -> List[Tuple[int, int]]:
        """Liste (offset_temps, durée_temps) du pupitre selon son rythme (4/4)."""
        nom_rythme = self.rythme or RYTHME_DEFAUT_ROLE[self.role]
        return RYTHMES[nom_rythme]


def _evenements(
    pupitre: "Pupitre", signature: Tuple[int, int], style: str = None  # type: ignore[assignment]
) -> List[Tuple[float, float]]:
    """Évènements (offset, durée) en temps d'un pupitre pour une signature/un style.

    - 4/4 SANS rythme vivant -> logique HISTORIQUE EXACTE (rétro-compat au bit près).
    - basse -> tient la fondamentale sur toute la mesure, quel que soit le style.
    - rythme vivant (`style`) -> motif animé des voix non-basse (croches/syncopé).
    - sinon -> pattern de la signature pour le rôle (SIGNATURE_PATTERNS).
    """
    role = pupitre.role
    if signature == SIGNATURE_DEFAUT and style is None:
        return pupitre.evenements()
    beats = _beats_mesure(signature)
    if role == ROLE_BASSE:
        return [(0.0, beats)]
    if style is not None:
        return STYLES_VIVANTS[style](beats)
    return [(float(o), float(d)) for o, d in SIGNATURE_PATTERNS[signature][role]]


@dataclass(frozen=True)
class Ensemble:
    """Un ensemble = un nom + une liste ordonnée de pupitres."""

    nom: str
    pupitres: Tuple[Pupitre, ...]

    def __post_init__(self):
        if not self.pupitres:
            raise ValueError(f"ensemble {self.nom!r} sans pupitre")
        for p in self.pupitres:
            if p.role not in ROLES_VALIDES:
                raise ValueError(f"rôle inconnu {p.role!r} dans {self.nom!r}")
            lo, hi = p.registre
            if hi - lo < 11:
                raise ValueError(
                    f"registre trop étroit pour {p.nom!r} dans {self.nom!r} : "
                    f"{p.registre} (doit couvrir ≥ 1 octave)"
                )


# ── QUATUOR À CORDES — ensemble PAR DÉFAUT (rétro-compatible au bit près) ──────
# Les rôles/registres/rythmes reproduisent EXACTEMENT la génération historique :
#   Violon I  = mélodie, noires (cadence finale) ; Violon II = intérieure, noires ;
#   Alto      = intérieure, blanches ; Violoncelle = basse, ronde (fondamentale).
QUATUOR_CORDES = Ensemble("quatuor à cordes", (
    Pupitre("Violon I", GM_VIOLON, ROLE_MELODIE, REGISTRE_VIOLON_I),
    Pupitre("Violon II", GM_VIOLON, ROLE_INTERIEURE, REGISTRE_VIOLON_II),
    Pupitre("Alto", GM_ALTO, ROLE_INTERIEURE, REGISTRE_ALTO, rythme="blanches"),
    Pupitre("Violoncelle", GM_VIOLONCELLE, ROLE_BASSE, REGISTRE_VIOLONCELLE),
))

# ── TRIO À CORDES — Violon, Alto, Violoncelle ─────────────────────────────────
TRIO_CORDES = Ensemble("trio à cordes", (
    Pupitre("Violon", GM_VIOLON, ROLE_MELODIE, (62, 84)),
    Pupitre("Alto", GM_ALTO, ROLE_INTERIEURE, (55, 74), rythme="blanches"),
    Pupitre("Violoncelle", GM_VIOLONCELLE, ROLE_BASSE, REGISTRE_VIOLONCELLE),
))

# ── QUINTETTE À CORDES — 2 Violons, Alto, Violoncelle, Contrebasse ────────────
QUINTETTE_CORDES = Ensemble("quintette à cordes", (
    Pupitre("Violon I", GM_VIOLON, ROLE_MELODIE, REGISTRE_VIOLON_I),
    Pupitre("Violon II", GM_VIOLON, ROLE_INTERIEURE, REGISTRE_VIOLON_II),
    Pupitre("Alto", GM_ALTO, ROLE_INTERIEURE, REGISTRE_ALTO, rythme="blanches"),
    Pupitre("Violoncelle", GM_VIOLONCELLE, ROLE_BASSE, REGISTRE_VIOLONCELLE),
    Pupitre("Contrebasse", GM_CONTREBASSE, ROLE_BASSE, (28, 48)),
))

# ── PIANO — un clavier GM0 réalisé en plusieurs voix (droite / médium / gauche).
PIANO = Ensemble("piano", (
    Pupitre("Piano (main droite)", GM_PIANO, ROLE_MELODIE, (60, 84)),
    Pupitre("Piano (médium)", GM_PIANO, ROLE_INTERIEURE, (48, 67), rythme="blanches"),
    Pupitre("Piano (main gauche)", GM_PIANO, ROLE_BASSE, (36, 55)),
))

# ── CORDES ET FLÛTE — quatuor + Flûte GM73 en mélodie aiguë ───────────────────
CORDES_ET_FLUTE = Ensemble("cordes et flûte", (
    Pupitre("Flûte", GM_FLUTE, ROLE_MELODIE, (74, 96)),
    Pupitre("Violon I", GM_VIOLON, ROLE_INTERIEURE, REGISTRE_VIOLON_I),
    Pupitre("Violon II", GM_VIOLON, ROLE_INTERIEURE, REGISTRE_VIOLON_II),
    Pupitre("Alto", GM_ALTO, ROLE_INTERIEURE, REGISTRE_ALTO, rythme="blanches"),
    Pupitre("Violoncelle", GM_VIOLONCELLE, ROLE_BASSE, REGISTRE_VIOLONCELLE),
))

# ── BOIS — Flûte, Hautbois, Clarinette, Basson ────────────────────────────────
BOIS = Ensemble("quatuor de bois", (
    Pupitre("Flûte", GM_FLUTE, ROLE_MELODIE, (72, 96)),
    Pupitre("Hautbois", GM_HAUTBOIS, ROLE_INTERIEURE, (58, 84)),
    Pupitre("Clarinette", GM_CLARINETTE, ROLE_INTERIEURE, (50, 77), rythme="blanches"),
    Pupitre("Basson", GM_BASSON, ROLE_BASSE, (34, 55)),
))

# ── TAKHT — ensemble oriental : ney, kanun, oud ───────────────────────────────
# Les NOMS de pupitres ("ney"/"kanun"/"oud", minuscules) declenchent le mapping
# dispatcher.INSTRUMENTS_MAGHREBINS : le timbre final vient des presets ArabTurk
# (bank 20) via split(), qui SURCHARGE le program. Le programme_gm ci-dessous est
# donc un placeholder GM valide (0-127), sans effet sur le timbre rendu.
TAKHT = Ensemble("takht oriental", (
    Pupitre("ney", GM_FLUTE, ROLE_MELODIE, (74, 96)),
    Pupitre("kanun", 46, ROLE_INTERIEURE, (55, 79)),
    Pupitre("oud", 24, ROLE_BASSE, (40, 60)),
))

# Registre des ensembles prêts à l'emploi (clé canonique -> Ensemble).
ENSEMBLES: Dict[str, Ensemble] = {
    "quatuor": QUATUOR_CORDES,
    "trio": TRIO_CORDES,
    "quintette": QUINTETTE_CORDES,
    "piano": PIANO,
    "cordes_et_flute": CORDES_ET_FLUTE,
    "bois": BOIS,
    "takht": TAKHT,
}


def decrire_ensemble(ensemble: "Ensemble") -> Dict:
    """Description lisible et sérialisable d'un ensemble (pour rapport/web)."""
    return {
        "nom": ensemble.nom,
        "n_pupitres": len(ensemble.pupitres),
        "pupitres": [
            {
                "nom": p.nom,
                "programme_gm": p.programme_gm,
                "role": p.role,
                "registre": list(p.registre),
                "rythme": p.rythme or RYTHME_DEFAUT_ROLE[p.role],
            }
            for p in ensemble.pupitres
        ],
    }


@dataclass
class Composition:
    """Résultat HONNÊTE d'une génération (uniquement des faits vérifiés)."""

    chemin: str
    voix: int
    notes: int
    mesures: int
    fautes_harmoniques: int
    sha256: str
    tonalite: str
    tempo: float
    graine: int
    grille: List[str]
    ensemble_nom: str = "quatuor à cordes"
    pupitres: List[Dict] = field(default_factory=list)
    signature: Tuple[int, int] = SIGNATURE_DEFAUT
    rythme_vivant: str = None  # type: ignore[assignment]


def signature_label(signature: Tuple[int, int]) -> str:
    """Affichage canonique d'une signature : (3, 4) -> « 3/4 »."""
    return f"{signature[0]}/{signature[1]}"


def _root_pc(nom: str) -> int:
    """Pitch-class de la fondamentale d'un nom d'accord/tonalité.

    Accepte les noms anglais d'accords (« Dm », « Bb », « C#m », « A ») et les
    noms français de tonalité (« ré mineur », « do dièse »). Lève ValueError si
    la racine est illisible (aucune devinette silencieuse).
    """
    s = nom.strip().lower()
    if not s:
        raise ValueError("nom d'accord/tonalité vide")

    base = None
    rest = ""
    # Noms français multi-lettres d'abord (sol, ré…), puis lettres anglaises.
    for token in ("sol", "do", "ré", "re", "mi", "fa", "la", "si"):
        if s.startswith(token):
            base = _BASE_PC[token]
            rest = s[len(token):]
            break
    if base is None:
        head = s[0]
        if head in _BASE_PC:
            base = _BASE_PC[head]
            rest = s[1:]
    if base is None:
        raise ValueError(f"fondamentale illisible dans {nom!r}")

    rest = rest.lstrip()
    # Altération immédiatement après la fondamentale.
    if rest[:1] in ("#", "♯") or rest.startswith("dièse") or rest.startswith("diese"):
        base += 1
    elif rest[:1] in ("b", "♭") or rest.startswith("bémol") or rest.startswith("bemol"):
        base -= 1
    return base % 12


def _suite_fibonacci(longueur: int, graine: int) -> List[int]:
    """Suite de Fibonacci déterministe, décalée par `graine` (≥ 0).

    `graine` choisit le point de départ dans la suite : générateur déterministe,
    aucun aléatoire. La suite pilote le mouvement mélodique (choix du ton de
    l'accord et du registre), jamais l'appartenance harmonique.
    """
    if graine < 0:
        raise ValueError(f"graine doit être ≥ 0 (reçu {graine})")
    besoin = longueur + graine + 2
    fib = [1, 1]
    while len(fib) < besoin:
        fib.append(fib[-1] + fib[-2])
    return fib[graine:graine + longueur]


def _candidats(pc: int, registre: Tuple[int, int]) -> List[int]:
    lo, hi = registre
    return [p for p in range(lo, hi + 1) if p % 12 == pc]


def _accord_de_mesure(
    grille: Sequence[Tuple[str, frozenset]], mesure: int
) -> Tuple[str, frozenset]:
    return grille[mesure % len(grille)]


def _index_mesure(start: float, downbeats: Sequence[float]) -> int:
    """Index de mesure RÉEL d'un temps de départ, via les downbeats du fichier.

    On indexe dans la grille réelle des downbeats (bisect) plutôt que de calculer
    floor(temps / durée_mesure) — pas de dérive de flottant accumulée. La petite
    tolérance absorbe l'arrondi d'encodage MIDI d'une note posée sur le downbeat.
    """
    i = bisect.bisect_right(downbeats, start + 1e-4) - 1
    if i < 0:
        i = 0
    if i >= len(downbeats):
        i = len(downbeats) - 1
    return i


def verifier_harmonie(
    midi_path: Union[str, Path],
    grille: Sequence[Tuple[str, frozenset]],
) -> Tuple[int, int, List[str]]:
    """RELIT un MIDI et vérifie que chaque note tombe dans l'accord de sa mesure.

    Vérification indépendante de la construction : on repart du fichier écrit, on
    récupère les downbeats réels, et pour chaque note on teste
    `pitch % 12 ∈ accord(mesure)`. Retourne (notes_total, fautes, details_fautes).
    """
    pm = pretty_midi.PrettyMIDI(str(midi_path))
    downbeats = list(pm.get_downbeats())
    total = 0
    fautes: List[str] = []
    for inst in pm.instruments:
        if inst.is_drum:
            continue  # batterie (canal 10) : pitch = pièce de kit, hors logique harmonique
        for note in inst.notes:
            total += 1
            m = _index_mesure(note.start, downbeats)
            nom, pcs = _accord_de_mesure(grille, m)
            if (note.pitch % 12) not in pcs:
                fautes.append(
                    f"{inst.name} pitch={note.pitch} (pc={note.pitch % 12}) "
                    f"à t={note.start:.3f}s mesure {m} hors accord {nom} {sorted(pcs)}"
                )
    return total, len(fautes), fautes


def composer(
    tonalite: str = "ré mineur",
    grille_accords: Sequence[Tuple[str, frozenset]] = tuple(GRILLE_RE_MINEUR),
    graine_algorithme: int = 0,
    nb_mesures: int = 8,
    tempo: float = 92.0,
    ensemble: "Ensemble" = QUATUOR_CORDES,
    signature: Tuple[int, int] = SIGNATURE_DEFAUT,
    rythme: str = None,  # type: ignore[assignment]
    sortie: Union[str, Path] = DEFAULT_INPUT / "demo_quatuor.mid",
) -> Composition:
    """Compose une pièce harmoniquement juste pour `ensemble` et l'écrit en MIDI.

    `ensemble` (défaut `QUATUOR_CORDES`) décrit les pupitres (nom, programme GM,
    rôle, registre, rythme). La logique — Fibonacci contraint à l'accord, basse
    sur la fondamentale, cadence finale, vérification 0 faute — s'applique à
    CHAQUE pupitre selon son rôle, quel que soit leur nombre.

    `signature` (défaut (4, 4)) est ENCODÉE dans le MIDI (TimeSignature) : les
    patterns de chaque rôle remplissent exactement la mesure et les downbeats réels
    relus en découlent. `rythme` (None par défaut) sélectionne un RYTHME VIVANT
    (« syncopé », « balancé ») pour les voix non-basse. (4, 4) + rythme None
    reproduit la génération historique au bit près.

    Retourne une `Composition` (faits vérifiés). Lève RuntimeError si la
    vérification harmonique post-écriture trouve la moindre faute, ou ValueError
    sur des paramètres invalides.
    """
    if nb_mesures < 1:
        raise ValueError(f"nb_mesures doit être ≥ 1 (reçu {nb_mesures})")
    if tempo <= 0:
        raise ValueError(f"tempo doit être > 0 (reçu {tempo})")
    if not isinstance(ensemble, Ensemble):
        raise ValueError("ensemble doit être une instance de Ensemble")
    signature = (int(signature[0]), int(signature[1]))
    if signature not in SIGNATURES_SUPPORTEES:
        raise ValueError(
            f"signature non supportée {signature[0]}/{signature[1]} ; "
            f"supportées : {sorted(SIGNATURES_SUPPORTEES)}"
        )
    if rythme is not None and rythme not in STYLES_VIVANTS:
        raise ValueError(
            f"rythme vivant inconnu {rythme!r} ; connus : {sorted(STYLES_VIVANTS)}"
        )
    grille = [(nom, frozenset(pcs)) for nom, pcs in grille_accords]
    if not grille:
        raise ValueError("grille_accords vide")
    for nom, pcs in grille:
        if not pcs:
            raise ValueError(f"accord {nom!r} sans pitch-class")
        # Garde-fou honnête : la fondamentale nommée doit appartenir à l'accord.
        if _root_pc(nom) not in pcs:
            raise ValueError(
                f"incohérence : fondamentale de {nom!r} (pc={_root_pc(nom)}) "
                f"absente de l'accord {sorted(pcs)}"
            )

    spb = 60.0 / tempo  # secondes par noire (par temps)
    beats_mesure = _beats_mesure(signature)  # nb de noires par mesure (= somme patterns)

    pm = pretty_midi.PrettyMIDI(initial_tempo=float(tempo))
    # La SIGNATURE est encodée telle quelle : get_downbeats() rend les VRAIES
    # frontières de mesure (espacées de beats_mesure noires). (4, 4) reproduit
    # exactement l'octet historique TimeSignature(4, 4, 0).
    pm.time_signature_changes.append(
        pretty_midi.TimeSignature(signature[0], signature[1], 0)
    )

    # Un Instrument par pupitre (ordre = ordre de l'ensemble -> déterministe).
    instruments = [
        pretty_midi.Instrument(program=p.programme_gm, name=p.nom)
        for p in ensemble.pupitres
    ]

    # Évènements de CHAQUE pupitre selon la signature et le rythme (ordre fixe).
    evts_par_pupitre = [_evenements(p, signature, rythme) for p in ensemble.pupitres]

    # Décalage de ton (voff) attribué dans l'ordre aux voix NON-basse : étoffe
    # l'harmonie en choisissant des tons d'accord distincts. Pour le quatuor, cela
    # redonne exactement voff = 0 (Violon I), 1 (Violon II), 2 (Alto).
    voff = {}
    vo = 0
    for p in ensemble.pupitres:
        if p.role != ROLE_BASSE:
            voff[id(p)] = vo
            vo += 1

    # Nombre total de pas de Fibonacci = somme des évènements des voix non-basse,
    # recompté sur les patterns réels (ordre fixe -> consommation déterministe).
    # (Le quatuor 4/4 plat consomme nb_mesures*(4+4+2) -> identique à l'historique.)
    n_pas = nb_mesures * sum(
        len(evts)
        for p, evts in zip(ensemble.pupitres, evts_par_pupitre)
        if p.role != ROLE_BASSE
    )
    fib = _suite_fibonacci(n_pas, graine_algorithme)
    k = 0

    def poser(inst, pc, registre, contour, start, duree):
        cands = _candidats(pc, registre)
        pitch = cands[contour % len(cands)]
        inst.notes.append(
            pretty_midi.Note(
                velocity=VELOCITE, pitch=pitch, start=start, end=start + duree
            )
        )

    for m in range(nb_mesures):
        nom, pcs = _accord_de_mesure(grille, m)
        pcs_tries = sorted(pcs)
        racine_pc = _root_pc(nom)
        derniere_mesure = m == nb_mesures - 1
        base_t = m * beats_mesure * spb

        for p, inst, evts in zip(ensemble.pupitres, instruments, evts_par_pupitre):
            dernier_idx = len(evts) - 1
            if p.role == ROLE_BASSE:
                # Tient la FONDAMENTALE (contour fixe 0), aucun pas de Fibonacci.
                for off, dur in evts:
                    poser(inst, racine_pc, p.registre, 0,
                          base_t + off * spb, dur * spb)
            else:
                off_ton = voff[id(p)]
                for e, (off, dur) in enumerate(evts):
                    f = fib[k]; k += 1
                    if p.role == ROLE_MELODIE and derniere_mesure and e == dernier_idx:
                        pc = racine_pc  # cadence : note conclusive sur la fondamentale
                    else:
                        pc = pcs_tries[(f + off_ton) % len(pcs_tries)]
                    poser(inst, pc, p.registre, f, base_t + off * spb, dur * spb)

    for inst in instruments:
        pm.instruments.append(inst)

    out = Path(sortie)
    out.parent.mkdir(parents=True, exist_ok=True)
    pm.write(str(out))

    # VÉRIFICATION HONNÊTE post-écriture : on relit le fichier réel.
    total, fautes, details = verifier_harmonie(out, grille)
    if fautes != 0:
        out.unlink(missing_ok=True)  # pas de source fautive laissée derrière
        raise RuntimeError(
            f"COMPOSITION REFUSÉE — {fautes} frottement(s) harmonique(s) détecté(s) "
            f"sur {total} notes. JAMAIS de faux 0 frottement.\n  "
            + "\n  ".join(details[:10])
        )

    pm_relu = pretty_midi.PrettyMIDI(str(out))
    n_mesures_reel = len(pm_relu.get_downbeats())
    sha = hashlib.sha256(out.read_bytes()).hexdigest()

    return Composition(
        chemin=str(out.resolve()),
        voix=len(pm_relu.instruments),
        notes=total,
        mesures=n_mesures_reel,
        fautes_harmoniques=fautes,
        sha256=sha,
        tonalite=tonalite,
        tempo=float(tempo),
        graine=int(graine_algorithme),
        grille=[nom for nom, _ in grille],
        ensemble_nom=ensemble.nom,
        pupitres=decrire_ensemble(ensemble)["pupitres"],
        signature=signature,
        rythme_vivant=rythme,
    )
