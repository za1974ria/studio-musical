"""traducteur.py — skill ÉTAGE 2 du compositeur : TRADUCTEUR D'INTENTION (enrichi).

L'utilisateur décrit son intention en FRANÇAIS LIBRE
(« mélancolique, lent, tension qui monte puis se résout » ;
« sombre et tendu en phrygien » ; « rêveur en lydien, en suspension ») ; ce module
EXTRAIT des paramètres musicaux EXPLICITES via une TABLE DE CORRESPONDANCE lisible
(mots-clés -> paramètres), garde une TRACE de chaque choix et de sa raison, liste
HONNÊTEMENT les mots non reconnus comme « ignorés » (jamais devinés), puis appelle
le moteur déterministe `compositeur.composer()`.

PRINCIPE : zéro fabrication, déterministe, tout choix justifié et visible.
  - AUCUNE boîte noire : la traduction est une table mots -> paramètres, pure et
    relisible. Modifier la table change la traduction, rien d'autre.
  - DÉTERMINISTE : même intention -> mêmes paramètres -> même grille -> même MIDI
    (même SHA256). Aucun aléatoire ; la graine reste fixe (0).
  - HONNÊTE : un mot non reconnu n'est jamais « deviné ». Il est listé tel quel
    dans `mots_ignores`. Chaque mot reconnu produit une ligne de justification.
    Un effet pas encore exploité par le moteur/chef est déclaré « transmis
    (exploitation partielle) », jamais simulé.
  - INSTRUMENTAL PUR : on ne fait que choisir les paramètres du quatuor à cordes
    du compositeur ; aucune voix, aucun chant.

ENRICHISSEMENT (sans casser l'existant) : plus d'humeurs, MODES anciens (dorien,
phrygien, lydien, mixolydien — gammes bâties par formule d'intervalles, accords
bâtis SUR les degrés du mode), et FORMES temporelles (crescendo global, vagues,
suspension). Les intentions historiques donnent EXACTEMENT le même résultat.
"""

from __future__ import annotations

import re
from typing import Dict, List, Optional, Tuple

from studio.skills import compositeur

# ───────────────────────────── TABLE DE CORRESPONDANCE ─────────────────────────
# Tout est explicite et modifiable ici. Chaque entrée : mot-clé -> conséquence.

# Tempo -> BPM.
TEMPO_LENT = {"lent", "lente", "calme", "contemplatif", "contemplative", "posé", "posee"}
TEMPO_MODERE = {"modéré", "modere", "moderee", "modérée", "tempéré", "tempere"}
TEMPO_RAPIDE = {"rapide", "énergique", "energique", "vif", "vive", "enlevé", "enleve"}
TEMPO_LENT_BPM = 60.0
TEMPO_MODERE_LENT_BPM = 76.0   # « modéré-lent » (tendre/doux)
TEMPO_MODERE_BPM = 92.0
TEMPO_RAPIDE_BPM = 132.0
TEMPO_DEFAUT_BPM = TEMPO_MODERE_BPM  # « modéré » par défaut

# Ampleur -> nombre de mesures (on choisit une valeur fixe dans la fourchette).
AMPLEUR_AMPLE = {"ample", "majestueux", "majestueuse", "vaste", "large", "grandiose"}
AMPLEUR_INTIME = {"intime", "court", "courte", "bref", "brève", "breve", "concis"}
AMPLEUR_AMPLE_MESURES = 16   # fourchette 12-16
AMPLEUR_INTIME_MESURES = 6   # fourchette 6-8
AMPLEUR_DEFAUT_MESURES = 8

# ── DURÉE CIBLE -> nombre de mesures (« 3 min », « 90 s », « deux minutes »).
# Une durée NOMMÉE dans l'intention PRIME sur l'ampleur (cf. bloc nb_mesures). On
# EXIGE un nombre devant l'unité et on ancre min/minute/sec/seconde sur des
# frontières de mot pour ne JAMAIS confondre avec « mineur », « diminué », « son ».
# La durée est une CIBLE musicale : le rendu ajoute ~1-2 s de traîne de reverb,
# qu'on n'efface pas (honnêteté). Bornes de sécurité : 10..600 s (hors bornes -> None).
DUREE_MIN_S = 10
DUREE_MAX_S = 600
# Nombres écrits en toutes lettres (une..dix) ; « une » avant « un » (préfixe).
_NOMBRES_FR = {
    "une": 1, "un": 1, "deux": 2, "trois": 3, "quatre": 4, "cinq": 5,
    "six": 6, "sept": 7, "huit": 8, "neuf": 9, "dix": 10,
}
# Jetons d'unité de durée (lettres seules ; les chiffres ne sont pas tokenisés) :
# servent à marquer ces mots « reconnus » (jamais listés « ignorés ») quand une
# durée est détectée.
_UNITES_DUREE = {
    "min", "mins", "minute", "minutes", "s", "sec", "secs", "seconde", "secondes",
}
_NOMBRE = r"(\d+|" + "|".join(_NOMBRES_FR) + r")"
# « 3 min », « 3min », « 3 minutes », « 2 min 30 », « 2min30 » : minutes + secondes
# d'appoint optionnelles. Le lookahead (?![a-zà-ÿ]) interdit « mineur »/« minimal »
# (lettre après « min ») tout en autorisant « min30 » (chiffre après « min »).
_DUREE_MIN_RE = re.compile(
    rf"\b{_NOMBRE}\s*min(?:ute)?s?(?![a-zà-ÿ])(?:\s*(\d{{1,2}}))?"
)
# « 90 s », « 90 sec », « 90 secondes » : secondes seules. Même garde-fou de mot.
_DUREE_SEC_RE = re.compile(rf"\b{_NOMBRE}\s*s(?:ec(?:onde)?s?)?(?![a-zà-ÿ])")


def _nombre_fr(jeton: str) -> Optional[int]:
    """Convertit un jeton numérique (chiffres OU mot FR une..dix) en entier, ou None."""
    if jeton.isdigit():
        return int(jeton)
    return _NOMBRES_FR.get(jeton)


def extraire_duree_cible(texte: str) -> Optional[int]:
    """Durée cible en SECONDES extraite d'une intention, ou None si absente/hors bornes.

    Gère « 3 min », « 3min », « 3 minutes », « 2 min 30 », « 2min30 », « 90 sec »,
    « 90 secondes », « 90s », et les nombres écrits FR « une minute », « deux minutes ».
    EXIGE un nombre devant l'unité et ancre l'unité sur une frontière de mot : ne
    matche JAMAIS « mineur », « diminué », « son ». Clamp de sécurité 10..600 s ; toute
    durée hors bornes (ou illisible) -> None (jamais de valeur fabriquée).
    """
    bas = (texte or "").lower()
    total: Optional[int] = None
    m = _DUREE_MIN_RE.search(bas)
    if m:
        minutes = _nombre_fr(m.group(1))
        if minutes is not None:
            total = minutes * 60
            if m.group(2):  # « 2 min 30 » -> secondes d'appoint
                total += int(m.group(2))
    if total is None:
        s = _DUREE_SEC_RE.search(bas)
        if s:
            secondes = _nombre_fr(s.group(1))
            if secondes is not None:
                total = secondes
    if total is None:
        return None
    if total < DUREE_MIN_S or total > DUREE_MAX_S:
        return None
    return total


# HUMEURS -> effets (mode + extras). Table LISIBLE et MODIFIABLE : ajouter un mot,
# c'est ajouter une ligne. Les humeurs « historiques » ne portent QUE le mode (le
# comportement d'origine est strictement préservé) ; les nouvelles portent des
# extras (tempo, nuance, ampleur, grille instable, valeurs longues).
HUMEURS: Dict[str, Dict] = {}


def _ajouter_humeurs(mots: List[str], **effets) -> None:
    for mot in mots:
        HUMEURS[mot] = dict(effets)


# — historiques (mode seul, inchangé) —
_ajouter_humeurs(["mélancolique", "melancolique", "mélancolie", "melancolie",
                  "triste", "tristesse", "sombre", "nostalgique", "douloureux"], mode="mineur")
_ajouter_humeurs(["joyeux", "joyeuse", "joie", "lumineux", "lumineuse", "radieux",
                  "radieuse", "gai", "gaie", "heureux", "heureuse", "éclatant"], mode="majeur")
# — nouvelles humeurs (mode + extras) —
_ajouter_humeurs(["tendre", "doux", "douce"], mode="majeur",
                 tempo=TEMPO_MODERE_LENT_BPM, nuance="douce")
_ajouter_humeurs(["héroïque", "heroique", "triomphal", "triomphale", "triomphant"],
                 mode="majeur", nuance="forte", ampleur="ample")
_ajouter_humeurs(["inquiet", "inquiète", "inquiete", "tendu", "tendue",
                  "anxieux", "anxieuse"], mode="mineur", instable=True)
_ajouter_humeurs(["solennel", "solennelle", "grave"], mode="mineur",
                 tempo=TEMPO_LENT_BPM, valeurs="longues")

# Dynamique de tension.
TENSION_MONTE = {"tension", "monte", "montée", "montee", "monter", "crescendo", "montant"}
TENSION_RESOUT = {
    "résout", "resout", "résoudre", "resoudre", "résolution", "resolution",
    "apaise", "apaisé", "apaise", "retombe", "détend", "detend", "repos",
}

# Défauts de tonalité selon le mode (si aucune tonalité n'est nommée).
DEFAUT_MINEUR = ("ré mineur", 2)   # tonique = ré (pc 2)
DEFAUT_MAJEUR = ("do majeur", 0)   # tonique = do (pc 0)

# Graine fixe : le traducteur ne pioche jamais d'aléatoire.
GRAINE_FIXE = 0

# Détection d'une tonalité NOMMÉE explicitement (« en la mineur », « do dièse
# majeur »). On EXIGE le mot « mineur »/« majeur » pour éviter les faux positifs
# (p. ex. l'article « la » dans « la tension »).
_NOTE = r"(sol|do|ré|re|mi|fa|la|si)"
_ALTER = r"(?:\s+(dièse|diese|bémol|bemol))?"
_MODE = r"(mineur|majeur)"
TONALITE_RE = re.compile(rf"\b{_NOTE}\b{_ALTER}\s+{_MODE}\b")

# Notes françaises -> pitch-class (pour « <note> <mode> », ex. « ré phrygien »).
NOTES_FR_PC = {"do": 0, "ré": 2, "re": 2, "mi": 4, "fa": 5, "sol": 7, "la": 9, "si": 11}

# Pitch-class -> nom d'accord anglais (compris par compositeur._root_pc).
PC_VERS_NOM = {
    0: "C", 1: "C#", 2: "D", 3: "Eb", 4: "E", 5: "F",
    6: "F#", 7: "G", 8: "Ab", 9: "A", 10: "Bb", 11: "B",
}
# Pitch-class -> nom français (affichage de la gamme).
PC_VERS_FR = {
    0: "Do", 1: "Do#", 2: "Ré", 3: "Mib", 4: "Mi", 5: "Fa",
    6: "Fa#", 7: "Sol", 8: "Lab", 9: "La", 10: "Sib", 11: "Si",
}

# ─────────────────────────────────── MODES ────────────────────────────────────
# Chaque mode = formule d'intervalles (demi-tons) depuis la tonique. Les modes
# « diatoniques » ci-dessous bâtissent leurs accords SUR leurs propres degrés.
INTERVALLES: Dict[str, List[int]] = {
    "majeur":     [0, 2, 4, 5, 7, 9, 11],  # ionien
    "mineur":     [0, 2, 3, 5, 7, 8, 10],  # éolien (mineur naturel)
    "dorien":     [0, 2, 3, 5, 7, 9, 10],  # mineur à sixte majeure
    "phrygien":   [0, 1, 3, 5, 7, 8, 10],  # mineur à seconde mineure
    "lydien":     [0, 2, 4, 6, 7, 9, 11],  # majeur à quarte augmentée
    "mixolydien": [0, 2, 4, 5, 7, 9, 10],  # majeur à septième mineure
}
# Modes dont la grille est bâtie par triades diatoniques (les nouveaux).
MODES_DIATONIQUES = {"dorien", "phrygien", "lydien", "mixolydien"}

# Noms reconnus dans l'intention -> mode canonique. « ionien »/« éolien » sont des
# alias de majeur/mineur (déjà couverts), routés vers le chemin historique.
MODE_ALIAS = {
    "dorien": "dorien", "dorienne": "dorien",
    "phrygien": "phrygien", "phrygienne": "phrygien",
    "lydien": "lydien", "lydienne": "lydien",
    "mixolydien": "mixolydien", "mixolydienne": "mixolydien",
    "ionien": "majeur", "ionienne": "majeur",
    "éolien": "mineur", "eolien": "mineur", "éolienne": "mineur", "eolienne": "mineur",
    "aéolien": "mineur", "aeolien": "mineur",
}

MODE_COULEUR = {
    "majeur": "majeur lumineux",
    "mineur": "mineur naturel",
    "dorien": "mineur à sixte majeure (couleur lumineuse)",
    "phrygien": "mineur à seconde mineure (couleur sombre/espagnole)",
    "lydien": "majeur à quarte augmentée (rêveur)",
    "mixolydien": "majeur à septième mineure (folk/ancien)",
}
# Couleur de base -> tonique par défaut (cohérent avec DEFAUT_MINEUR/MAJEUR).
MODES_COULEUR_MINEUR = {"mineur", "dorien", "phrygien"}


# ─────────────────────────────── VOCABULAIRE D'ACCORDS ─────────────────────────
# Construit les 4 fonctions harmoniques relativement à la tonique `t`.
# Ordre = tension croissante : tonique (stable) -> dominante (tension max).


def _nom_accord(racine_pc: int, mineur: bool) -> str:
    return PC_VERS_NOM[racine_pc % 12] + ("m" if mineur else "")


def _nommer_triade(racine_pc: int, autres: Tuple[int, int]) -> str:
    """Nomme une triade d'après sa qualité réelle (majeur/mineur/dim/aug)."""
    ints = sorted((p - racine_pc) % 12 for p in autres)
    suffixe = {(4, 7): "", (3, 7): "m", (3, 6): "dim", (4, 8): "aug"}.get(tuple(ints), "")
    return PC_VERS_NOM[racine_pc % 12] + suffixe


def _triade_diatonique(gamme: List[int], degre: int) -> Tuple[str, frozenset]:
    """Triade bâtie SUR un degré du mode (tierces empilées dans la gamme)."""
    racine = gamme[degre % 7]
    tierce = gamme[(degre + 2) % 7]
    quinte = gamme[(degre + 4) % 7]
    return _nommer_triade(racine, (tierce, quinte)), frozenset({racine, tierce, quinte})


def _vocabulaire(mode: str, tonic_pc: int) -> List[Tuple[str, frozenset]]:
    """Retourne [tonique, sous-dominante, ornement, dominante] (tension croissante).

    Pour les modes diatoniques (dorien/phrygien/lydien/mixolydien), les accords
    sont bâtis sur les degrés I, IV, VI, V du mode. Pour mineur/majeur, on garde
    le vocabulaire HISTORIQUE à l'identique (en mineur la dominante reste MAJEURE,
    mineur harmonique — sensible levée) afin de préserver la rétro-compatibilité.
    """
    t = tonic_pc % 12
    if mode in MODES_DIATONIQUES:
        gamme = [(t + i) % 12 for i in INTERVALLES[mode]]
        # degrés I (tonique), IV (sous-dom), VI (ornement), V (dominante)
        return [_triade_diatonique(gamme, d) for d in (0, 3, 5, 4)]
    if mode == "mineur":
        tonique = (_nom_accord(t, True), frozenset({t, (t + 3) % 12, (t + 7) % 12}))
        sous_dom = (_nom_accord((t + 5) % 12, True), frozenset({(t + 5) % 12, (t + 8) % 12, t}))
        dominante = (_nom_accord((t + 7) % 12, False), frozenset({(t + 7) % 12, (t + 11) % 12, (t + 2) % 12}))
        ornement = (_nom_accord((t + 8) % 12, False), frozenset({(t + 8) % 12, t, (t + 3) % 12}))
    else:  # majeur
        tonique = (_nom_accord(t, False), frozenset({t, (t + 4) % 12, (t + 7) % 12}))
        sous_dom = (_nom_accord((t + 5) % 12, False), frozenset({(t + 5) % 12, (t + 9) % 12, t}))
        dominante = (_nom_accord((t + 7) % 12, False), frozenset({(t + 7) % 12, (t + 11) % 12, (t + 2) % 12}))
        ornement = (_nom_accord((t + 9) % 12, True), frozenset({(t + 9) % 12, t, (t + 4) % 12}))
    return [tonique, sous_dom, ornement, dominante]


def _gamme_pcs(mode: str, tonic_pc: int) -> List[int]:
    """Pitch-classes de la gamme du mode (pour affichage/validation)."""
    intervalles = INTERVALLES.get(mode, INTERVALLES["majeur"])
    return [(tonic_pc + i) % 12 for i in intervalles]


def _construire_grille(
    mode: str, tonic_pc: int, monte: bool, resout: bool, nb_mesures: int,
    instable: bool = False, vagues: bool = False, suspension: bool = False,
) -> List[Tuple[str, frozenset]]:
    """Construit la grille d'accords selon la dynamique de tension et les formes.

    - `monte` (tension/crescendo) : la grille s'ÉLOIGNE progressivement de la
      tonique vers la dominante au fil des mesures.
    - `resout` (résout/apaise/retombe) : la DERNIÈRE mesure est la tonique
      (cadence finale ; le compositeur y fait retomber la conclusion).
    - `instable` (inquiet/tendu) : beaucoup de dominante, retour à la tonique différé.
    - `vagues` : alternance tension/détente.
    - `suspension` : pas de cadence finale franche (dernier accord = dominante).
    - sinon : progression standard équilibrée tonique -> sous-dom -> dominante.

    Les paramètres `instable`/`vagues`/`suspension` valent False par défaut : la
    logique historique (monte/resout) est alors STRICTEMENT préservée.
    """
    niveaux = _vocabulaire(mode, tonic_pc)
    tonique, sous_dom, _ornement, dominante = niveaux

    def _fin(grille: List[Tuple[str, frozenset]]) -> List[Tuple[str, frozenset]]:
        if grille and suspension:
            grille[-1] = dominante      # tension tenue, aucune résolution
        elif grille and resout:
            grille[-1] = tonique        # cadence franche sur la tonique
        return grille

    if vagues:
        motif = [tonique, sous_dom, dominante, sous_dom]  # détente -> tension -> détente
        return _fin([motif[i % len(motif)] for i in range(nb_mesures)])

    if instable:
        motif = [tonique, dominante, _ornement, dominante]  # dominante récurrente
        return _fin([motif[i % len(motif)] for i in range(nb_mesures)])

    if monte:
        # Répartit les mesures sur les niveaux de tension croissants. Si `resout`
        # (et pas `suspension`), on réserve la dernière mesure pour la cadence.
        zone = nb_mesures - 1 if (resout and not suspension and nb_mesures > 1) else nb_mesures
        grille: List[Tuple[str, frozenset]] = []
        for i in range(zone):
            idx = 0 if zone <= 1 else round(i * (len(niveaux) - 1) / (zone - 1))
            grille.append(niveaux[idx])
        if resout and not suspension and nb_mesures > 1:
            grille.append(tonique)
        if suspension and grille:
            grille[-1] = dominante
        return grille

    # Pas de montée explicite : cycle standard, fin selon suspension/resout.
    cycle = [tonique, sous_dom, dominante, tonique]
    return _fin([cycle[i % len(cycle)] for i in range(nb_mesures)])


# ──────────────────────────────────── OUTILS ──────────────────────────────────


def _tokens(texte: str) -> List[str]:
    """Découpe le texte en mots (minuscules, accents conservés), ponctuation ôtée."""
    return re.findall(r"[a-zàâäéèêëïîôöùûüç]+", texte.lower())


def _detecter_mode_nomme(toks: List[str]) -> Tuple[Optional[str], Optional[str], Optional[int]]:
    """Cherche un mode nommé (dorien…). Retourne (mode, mot_source, tonic_si_note).

    Une note immédiatement avant le mode (« ré phrygien ») fixe la tonique.
    """
    for i, t in enumerate(toks):
        canonique = MODE_ALIAS.get(t)
        if canonique:
            tonic = NOTES_FR_PC.get(toks[i - 1]) if i > 0 else None
            return canonique, t, tonic
    return None, None, None


# ────────────────────────────── DÉTECTION D'ENSEMBLE ───────────────────────────
# Table LISIBLE mot-clé -> clé d'ensemble (cf. compositeur.ENSEMBLES). Ordre =
# priorité : le plus spécifique d'abord. Aucun mot reconnu -> QUATUOR_CORDES.
ENSEMBLE_MOTS: List[Tuple[set, str]] = [
    ({"piano", "clavier"}, "piano"),
    ({"bois", "vents", "vent"}, "bois"),
    ({"flûte", "flute"}, "cordes_et_flute"),
    ({"quintette", "quintet"}, "quintette"),
    ({"trio"}, "trio"),
    ({"quatuor", "cordes"}, "quatuor"),
]
ENSEMBLE_DEFAUT = "quatuor"


# ────────────────────────── SIGNATURE RYTHMIQUE + RYTHME VIVANT ────────────────
# La SIGNATURE (numérateur, dénominateur) change la mesure ; le RYTHME VIVANT
# (« syncopé », « balancé ») change les motifs DANS la mesure, pas la signature.
SIGNATURE_DEFAUT = (4, 4)

# Formes NUMÉRIQUES (« 6/8 ») : la regex passe sur le texte brut car le tokeniseur
# ne garde que des lettres. Ordre = priorité (le plus spécifique d'abord).
SIGNATURE_NUM_RE: List[Tuple[object, Tuple[int, int], str]] = [
    (re.compile(r"\b6\s*/\s*8\b"), (6, 8), "6/8"),
    (re.compile(r"\b3\s*/\s*4\b"), (3, 4), "3/4"),
    (re.compile(r"\b2\s*/\s*4\b"), (2, 4), "2/4"),
]
# Caractère affiché par signature (transparence).
SIGNATURE_CARACTERE: Dict[Tuple[int, int], str] = {
    (4, 4): "quatre temps (mesure simple)",
    (3, 4): "valse à trois temps ; basse oum-pa-pa",
    (6, 8): "binaire composé, balancement ternaire (berceuse/barcarolle)",
    (2, 4): "marche vive à deux temps",
}

# Rythme vivant -> style passé au compositeur (mot reconnu -> nom canonique).
RYTHME_VIVANT_MOTS: Dict[str, str] = {
    "syncopé": "syncopé", "syncope": "syncopé", "syncopée": "syncopé",
    "syncopés": "syncopé", "syncopées": "syncopé", "syncopes": "syncopé",
    "dansant": "balancé", "dansante": "balancé", "balancé": "balancé",
    "balancée": "balancé", "balance": "balancé", "swing": "balancé",
}
RYTHME_CARACTERE: Dict[Optional[str], str] = {
    None: "plat (valeurs simples qui remplissent la mesure)",
    "syncopé": "syncopé (accents décalés sur les contretemps, positions nettes)",
    "balancé": "balancé/croches (subdivision en croches courantes)",
}


# Mots-cues de signature (pour MARQUER les mots reconnus, y compris quand la forme
# numérique « 6/8 » a décidé mais qu'un mot la corrobore, ex. « berceuse »).
SIGNATURE_VOCAB: Dict[Tuple[int, int], set] = {
    (3, 4): {"valse", "trois", "temps"},
    (6, 8): {"berceuse", "barcarolle", "six", "huit"},
    (2, 4): {"marche", "vive"},
}


def _detecter_signature(bas: str, toks: List[str]) -> Tuple[Tuple[int, int], Optional[str]]:
    """Cherche une signature dans l'intention. Retourne (signature, mot_source).

    Priorité : forme numérique (« 6/8 ») d'abord, puis vocabulaire (« valse »,
    « à trois temps », « berceuse », « six-huit », « marche vive »). Aucun indice
    -> (4, 4) (comportement historique).
    """
    for rx, sig, label in SIGNATURE_NUM_RE:
        if rx.search(bas):
            return sig, label
    jeu = set(toks)
    if "valse" in jeu:
        return (3, 4), "valse"
    if "trois" in jeu and "temps" in jeu:
        return (3, 4), "à trois temps"
    for mot in ("berceuse", "barcarolle"):
        if mot in jeu:
            return (6, 8), mot
    if "six" in jeu and "huit" in jeu:
        return (6, 8), "six-huit"
    if "marche" in jeu and "vive" in jeu:
        return (2, 4), "marche vive"
    return SIGNATURE_DEFAUT, None


def _detecter_rythme(toks: List[str]) -> Tuple[Optional[str], Optional[str]]:
    """Cherche un rythme vivant nommé. Retourne (style_canonique, mot_source).

    Premier mot reconnu dans l'ordre du texte (déterministe). Aucun -> (None, None).
    """
    for t in toks:
        style = RYTHME_VIVANT_MOTS.get(t)
        if style:
            return style, t
    return None, None


def _detecter_ensemble(toks: List[str]) -> Tuple[str, Optional[str]]:
    """Cherche un ensemble nommé dans l'intention. Retourne (clé, mot_source).

    Aucun mot reconnu -> (ENSEMBLE_DEFAUT, None) : le comportement historique
    (quatuor à cordes) reste le défaut strict.
    """
    jeu = set(toks)
    for mots, cle in ENSEMBLE_MOTS:
        commun = jeu & mots
        if commun:
            # mot_source = premier mot rencontré dans l'ordre du texte (déterministe)
            for t in toks:
                if t in commun:
                    return cle, t
    return ENSEMBLE_DEFAUT, None


# ──────────────────────────────────── TRADUIRE ─────────────────────────────────


def traduire(intention_texte: str) -> Dict:
    """Traduit une intention en français libre en paramètres musicaux explicites.

    Retourne un dict TRANSPARENT : intention, mode, mode_couleur, tonalite, gamme,
    gamme_noms, tempo, nb_mesures, graine, grille (+noms), tension_monte/resout,
    instable, formes (crescendo_global/vagues/suspension), nuance, valeurs,
    justifications (mot -> raison) et mots_ignores (non reconnus, listés).
    """
    texte = intention_texte or ""
    bas = texte.lower()
    toks = _tokens(texte)

    justifications: List[Tuple[str, str]] = []
    reconnus: set = set()

    # 1) Tonalité NOMMÉE explicitement (« la mineur ») : fixe tonique + mode de base.
    tonalite = None
    tonic_pc = None
    mode_tonalite = None
    m = TONALITE_RE.search(bas)
    if m:
        tonalite = m.group(0).strip()
        mode_tonalite = m.group(3)  # mineur | majeur
        tonic_pc = compositeur._root_pc(tonalite)
        for t in _tokens(tonalite):
            reconnus.add(t)
        justifications.append((tonalite, f"tonalité nommée -> {tonalite} (mode {mode_tonalite})"))

    # 2) MODE nommé (dorien/phrygien/lydien/mixolydien/ionien/éolien) : prioritaire.
    mode_nomme, mode_mot, tonic_du_mode = _detecter_mode_nomme(toks)
    if mode_nomme:
        reconnus.add(mode_mot)
        if tonic_du_mode is not None:
            reconnus.add(toks[toks.index(mode_mot) - 1])
        justifications.append((mode_mot, f"mode nommé -> {mode_nomme} : {MODE_COULEUR[mode_nomme]}"))

    # 3) FORMES temporelles (phrases) : suspension / vagues / crescendo global.
    formes_idx: set = set()
    suspension = vagues = crescendo_global = False
    for i in range(len(toks) - 1):
        if toks[i] == "sans" and toks[i + 1] in ("résolution", "resolution", "résolu", "resolu"):
            suspension = True
            formes_idx.update({i, i + 1})
    for i, t in enumerate(toks):
        if t == "suspension":
            suspension = True; formes_idx.add(i)
        if t in ("vagues", "vague"):
            vagues = True; formes_idx.add(i)
        if t in ("explose", "explosion", "global"):
            crescendo_global = True; formes_idx.add(i)
    for i in formes_idx:
        reconnus.add(toks[i])

    # 4) HUMEUR -> mode + extras (mode seulement si non fixé par tonalité/mode nommé).
    mode_fixe = mode_nomme or mode_tonalite
    humeur_mode = None
    humeur_tempo = None
    nuance = None
    humeur_ampleur = None
    instable = False
    valeurs = None
    for t in toks:
        eff = HUMEURS.get(t)
        if not eff:
            continue
        reconnus.add(t)
        if mode_fixe is None and humeur_mode is None and "mode" in eff:
            humeur_mode = eff["mode"]
            justifications.append((t, f"humeur -> mode {eff['mode']}"))
        if eff.get("tempo") and humeur_tempo is None:
            humeur_tempo = eff["tempo"]
        if eff.get("nuance") and nuance is None:
            nuance = eff["nuance"]
            justifications.append((t, f"humeur -> nuance {nuance} (transmise au chef, exploitation partielle)"))
        if eff.get("ampleur") and humeur_ampleur is None:
            humeur_ampleur = eff["ampleur"]
        if eff.get("instable") and not instable:
            instable = True
            justifications.append((t, "humeur -> grille instable (mouvement accru vers la dominante, retour différé)"))
        if eff.get("valeurs") and valeurs is None:
            valeurs = eff["valeurs"]
            justifications.append((t, f"humeur -> valeurs {valeurs} (transmises, exploitation partielle)"))

    # 5) Résolution du MODE final (priorité : mode nommé > tonalité > humeur > défaut).
    if mode_nomme is not None:
        mode = mode_nomme
    elif mode_tonalite is not None:
        mode = mode_tonalite
    elif humeur_mode is not None:
        mode = humeur_mode
    else:
        mode = "mineur"
        justifications.append(("(défaut)", "aucune humeur ni tonalité -> mode mineur par défaut"))

    # 6) Résolution de la TONIQUE / tonalité affichée.
    if tonalite is not None:
        pass  # déjà fixée par la tonalité nommée
    elif mode_nomme is not None and tonic_du_mode is not None:
        tonic_pc = tonic_du_mode
        note_nom = toks[toks.index(mode_mot) - 1]
        tonalite = f"{note_nom} {mode}"
        justifications.append(("(tonalité)", f"tonique nommée -> {tonalite}"))
    else:
        if mode == "mineur":
            tonalite, tonic_pc = DEFAUT_MINEUR
        elif mode == "majeur":
            tonalite, tonic_pc = DEFAUT_MAJEUR
        elif mode in MODES_COULEUR_MINEUR:
            tonic_pc = 2; tonalite = f"ré {mode}"
        else:
            tonic_pc = 0; tonalite = f"do {mode}"
        justifications.append(("(défaut)", f"aucune tonalité nommée -> {tonalite}"))

    # 7) Tempo -> BPM (mot explicite > humeur > défaut).
    tempo = None
    for t in toks:
        if t in TEMPO_LENT or t in TEMPO_MODERE or t in TEMPO_RAPIDE:
            reconnus.add(t)
            if tempo is None:
                if t in TEMPO_LENT:
                    tempo = TEMPO_LENT_BPM
                    justifications.append((t, f"tempo -> {TEMPO_LENT_BPM:g} BPM (lent)"))
                elif t in TEMPO_MODERE:
                    tempo = TEMPO_MODERE_BPM
                    justifications.append((t, f"tempo -> {TEMPO_MODERE_BPM:g} BPM (modéré)"))
                else:
                    tempo = TEMPO_RAPIDE_BPM
                    justifications.append((t, f"tempo -> {TEMPO_RAPIDE_BPM:g} BPM (rapide)"))
    if tempo is None and humeur_tempo is not None:
        tempo = humeur_tempo
        justifications.append(("(humeur)", f"tempo (humeur) -> {tempo:g} BPM"))
    if tempo is None:
        tempo = TEMPO_DEFAUT_BPM
        justifications.append(("(défaut)", f"aucun tempo nommé -> {TEMPO_DEFAUT_BPM:g} BPM (modéré)"))

    # 8) Dynamique de tension (monte / résout), en ignorant les tokens de forme.
    tension_monte = False
    tension_resout = False
    for i, t in enumerate(toks):
        if i in formes_idx:
            continue
        if t in TENSION_MONTE:
            reconnus.add(t)
            if not tension_monte:
                tension_monte = True
                justifications.append((t, "tension -> grille qui s'éloigne de la tonique vers la dominante"))
        if t in TENSION_RESOUT:
            reconnus.add(t)
            if not tension_resout:
                tension_resout = True
                justifications.append((t, "résolution -> cadence finale sur la tonique"))

    # 9) Ampleur -> nombre de mesures (mot explicite > humeur > défaut).
    nb_mesures = None
    for t in toks:
        if t in AMPLEUR_AMPLE or t in AMPLEUR_INTIME:
            reconnus.add(t)
            if nb_mesures is None:
                if t in AMPLEUR_AMPLE:
                    nb_mesures = AMPLEUR_AMPLE_MESURES
                    justifications.append((t, f"ampleur -> {AMPLEUR_AMPLE_MESURES} mesures (ample)"))
                else:
                    nb_mesures = AMPLEUR_INTIME_MESURES
                    justifications.append((t, f"ampleur -> {AMPLEUR_INTIME_MESURES} mesures (intime)"))
    if nb_mesures is None and humeur_ampleur == "ample":
        nb_mesures = AMPLEUR_AMPLE_MESURES
        justifications.append(("(humeur)", f"ampleur (humeur) -> {AMPLEUR_AMPLE_MESURES} mesures (registre large)"))
    if nb_mesures is None:
        nb_mesures = AMPLEUR_DEFAUT_MESURES
        justifications.append(("(défaut)", f"aucune ampleur nommée -> {AMPLEUR_DEFAUT_MESURES} mesures"))

    # 9bis) DURÉE CIBLE explicite (« 3 min ») : PRIME sur l'ampleur. On convertit la
    # durée en mesures via le tempo (déjà fixé en 7) et la signature. On ne touche QUE
    # nb_mesures : tempo et signature gardent leur source expressive. _detecter_signature
    # est PURE -> appel anticipé sûr (la détection « officielle » + justif reste en 12ter).
    duree_cible = extraire_duree_cible(texte)
    if duree_cible is not None:
        sig_pour_duree, _ = _detecter_signature(bas, toks)
        spb = 60.0 / tempo                                  # secondes par noire
        beats = compositeur._beats_mesure(sig_pour_duree)   # noires par mesure
        nb_mesures = max(2, round(duree_cible / (beats * spb)))
        # Les mots de durée (unités + nombre écrit) sont RECONNUS, jamais « ignorés ».
        for t in toks:
            if t in _UNITES_DUREE or t in _NOMBRES_FR:
                reconnus.add(t)
        justifications.append((
            "(durée)",
            f"durée demandée {duree_cible}s -> {nb_mesures} mesures "
            f"à {tempo:g} BPM en {compositeur.signature_label(sig_pour_duree)} "
            f"(prime sur l'ampleur ; +1-2 s de traîne de reverb au rendu)",
        ))

    # 10) Justifications des FORMES (effet réel sur la grille, ou transmis au chef).
    if vagues:
        justifications.append(("(forme)", "par vagues -> grille en alternance tension/détente (appliqué)"))
    if suspension:
        justifications.append(("(forme)", "en suspension -> pas de cadence finale franche, "
                                          "dernier accord = dominante (appliqué)"))
    if crescendo_global:
        justifications.append(("(forme)", "crescendo global -> courbe de nuances globalement croissante "
                                          "(transmis au chef, exploitation partielle)"))

    # 11) Construit la grille selon tension + formes.
    grille = _construire_grille(mode, tonic_pc, tension_monte, tension_resout,
                                nb_mesures, instable=instable, vagues=vagues,
                                suspension=suspension)
    grille_noms = [nom for nom, _ in grille]
    justifications.append(("(grille)", f"grille construite : {' '.join(grille_noms)}"))

    # 12) Gamme du mode (transparence : on AFFICHE la gamme produite).
    gamme = _gamme_pcs(mode, tonic_pc)
    gamme_noms = [PC_VERS_FR[pc] for pc in gamme]

    # 12bis) ENSEMBLE instrumental demandé (défaut : quatuor à cordes).
    ensemble_cle, ensemble_mot = _detecter_ensemble(toks)
    ensemble = compositeur.ENSEMBLES[ensemble_cle]
    ensemble_desc = compositeur.decrire_ensemble(ensemble)
    ensemble_instruments = [p["nom"] for p in ensemble_desc["pupitres"]]
    if ensemble_mot is not None:
        reconnus.add(ensemble_mot)
        justifications.append(
            (ensemble_mot, f"ensemble -> {ensemble.nom} : {', '.join(ensemble_instruments)}")
        )
    else:
        justifications.append(
            ("(défaut)", f"aucun ensemble nommé -> {ensemble.nom} : {', '.join(ensemble_instruments)}")
        )

    # 12ter) SIGNATURE RYTHMIQUE + RYTHME VIVANT.
    signature, signature_mot = _detecter_signature(bas, toks)
    sig_label = compositeur.signature_label(signature)
    sig_caractere = SIGNATURE_CARACTERE.get(signature, sig_label)
    # Marque tout mot-cue de la signature retenue (corroboration, ex. « berceuse »).
    for t in toks:
        if t in SIGNATURE_VOCAB.get(signature, set()):
            reconnus.add(t)
    if signature_mot is not None:
        justifications.append(
            (signature_mot, f"signature -> {sig_label} ({sig_caractere})")
        )
    else:
        justifications.append(
            ("(défaut)", f"aucune signature nommée -> {sig_label} ({sig_caractere})")
        )

    rythme, rythme_mot = _detecter_rythme(toks)
    rythme_caractere = RYTHME_CARACTERE.get(rythme, str(rythme))
    if rythme_mot is not None:
        reconnus.add(rythme_mot)
        justifications.append(
            (rythme_mot, f"rythme -> {rythme_caractere}")
        )

    # 13) Mots non reconnus : listés HONNÊTEMENT, jamais devinés (ordre, sans doublon).
    mots_ignores: List[str] = []
    for t in toks:
        if t not in reconnus and t not in mots_ignores:
            mots_ignores.append(t)

    return {
        "intention": texte,
        "mode": mode,
        "mode_couleur": MODE_COULEUR.get(mode, mode),
        "tonalite": tonalite,
        "gamme": gamme,
        "gamme_noms": gamme_noms,
        "tempo": tempo,
        "nb_mesures": nb_mesures,
        "graine": GRAINE_FIXE,
        "grille": grille,
        "grille_noms": grille_noms,
        "ensemble_cle": ensemble_cle,
        "ensemble": ensemble,
        "ensemble_nom": ensemble.nom,
        "ensemble_instruments": ensemble_instruments,
        "ensemble_pupitres": ensemble_desc["pupitres"],
        "signature": signature,
        "signature_str": sig_label,
        "signature_caractere": sig_caractere,
        "rythme": rythme,
        "rythme_caractere": rythme_caractere,
        "tension_monte": tension_monte,
        "tension_resout": tension_resout,
        "instable": instable,
        "nuance": nuance,
        "valeurs": valeurs,
        "formes": {
            "crescendo_global": crescendo_global,
            "vagues": vagues,
            "suspension": suspension,
        },
        "justifications": justifications,
        "mots_ignores": mots_ignores,
    }


def composer_depuis_intention(intention_texte: str, nom: str) -> Dict:
    """Traduit l'intention puis appelle le moteur déterministe `composer()`.

    Retourne le dict COMPLET : tous les paramètres + justifications de `traduire`,
    plus la `Composition` honnête renvoyée par le compositeur (faits vérifiés sur
    le MIDI réellement écrit dans input/<nom>.mid).
    """
    params = traduire(intention_texte)
    sortie = compositeur.DEFAULT_INPUT / f"{nom}.mid"
    comp = compositeur.composer(
        tonalite=params["tonalite"],
        grille_accords=params["grille"],
        graine_algorithme=params["graine"],
        nb_mesures=params["nb_mesures"],
        tempo=params["tempo"],
        ensemble=params["ensemble"],
        signature=params["signature"],
        rythme=params["rythme"],
        sortie=sortie,
    )
    return {
        **params,
        "composition": comp,
        "chemin": comp.chemin,
        "sha256": comp.sha256,
        "fautes_harmoniques": comp.fautes_harmoniques,
    }
