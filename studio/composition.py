"""composition.py — adaptateur FIN entre le skill compositeur et la chaine de rendu.

HONNETE SUR LE PERIMETRE : `studio.skills.compositeur` fait une GENERATION
ALGORITHMIQUE DETERMINISTE — le mouvement melodique est pilote par une suite de
Fibonacci decalee par une graine (aucun aleatoire), et chaque note est contrainte a
l'accord de sa mesure (auto-verification 0 faute harmonique a l'ecriture). Ce n'est
PAS une "composition de maitre" : c'est une partition correcte et reproductible au
hash. Cet adaptateur n'ajoute AUCUNE logique musicale — il se contente d'exposer la
sortie en PrettyMIDI et de la brancher sur studio.render (rendu + expressivite 5A
en option), sans modifier le comportement de render() pour les partitions fournies
par l'utilisateur.
"""

from __future__ import annotations

import tempfile
from dataclasses import dataclass, field
from pathlib import Path
from typing import List, Optional, Sequence, Tuple, Union

import pretty_midi

from .skills import compositeur
from .skills.compositeur import Composition, Ensemble

# Ensembles prets a l'emploi, exposes tels quels (cle canonique -> Ensemble).
ENSEMBLES = compositeur.ENSEMBLES


def _ensemble_resolu(ensemble: Union[str, Ensemble]) -> Ensemble:
    """Resout un ensemble : instance Ensemble directe, ou cle canonique connue."""
    if isinstance(ensemble, Ensemble):
        return ensemble
    if isinstance(ensemble, str):
        if ensemble not in ENSEMBLES:
            raise ValueError(
                f"ensemble inconnu {ensemble!r} ; connus : {sorted(ENSEMBLES)}"
            )
        return ENSEMBLES[ensemble]
    raise ValueError("ensemble doit etre une cle (str) ou une instance Ensemble")


def composer_detaille(
    tonalite: str = "ré mineur",
    graine: int = 0,
    nb_mesures: int = 8,
    tempo: float = 92.0,
    ensemble: Union[str, Ensemble] = "quatuor",
    signature: Tuple[int, int] = (4, 4),
    rythme: Optional[str] = None,
    grille_accords: Optional[Sequence[Tuple[str, frozenset]]] = None,
    sortie: Optional[Union[str, Path]] = None,
) -> Tuple[pretty_midi.PrettyMIDI, Composition]:
    """Compose (via le skill) et retourne (PrettyMIDI relu, metadata Composition).

    Deterministe : memes params + meme graine -> meme fichier MIDI -> meme SHA256
    (garanti par le skill). Si `sortie` est None, ecrit dans un .mid temporaire ;
    le contenu ne depend jamais du chemin. La metadata Composition contient les
    faits verifies (notes, mesures, fautes_harmoniques=0, sha256, tonalite...).
    """
    ens = _ensemble_resolu(ensemble)
    kwargs = dict(
        tonalite=tonalite,
        graine_algorithme=graine,
        nb_mesures=nb_mesures,
        tempo=tempo,
        ensemble=ens,
        signature=signature,
        rythme=rythme,
    )
    if grille_accords is not None:
        kwargs["grille_accords"] = grille_accords

    if sortie is None:
        tmp = tempfile.NamedTemporaryFile(suffix=".mid", delete=False)
        tmp.close()
        chemin: Path = Path(tmp.name)
    else:
        chemin = Path(sortie)

    comp = compositeur.composer(sortie=chemin, **kwargs)
    midi = pretty_midi.PrettyMIDI(comp.chemin)
    return midi, comp


def composer(
    tonalite: str = "ré mineur",
    graine: int = 0,
    nb_mesures: int = 8,
    tempo: float = 92.0,
    ensemble: Union[str, Ensemble] = "quatuor",
    signature: Tuple[int, int] = (4, 4),
    rythme: Optional[str] = None,
    grille_accords: Optional[Sequence[Tuple[str, frozenset]]] = None,
    sortie: Optional[Union[str, Path]] = None,
) -> pretty_midi.PrettyMIDI:
    """Genere une partition algorithmique deterministe -> PrettyMIDI (reproductible au hash)."""
    midi, _ = composer_detaille(
        tonalite=tonalite, graine=graine, nb_mesures=nb_mesures, tempo=tempo,
        ensemble=ensemble, signature=signature, rythme=rythme,
        grille_accords=grille_accords, sortie=sortie,
    )
    return midi


def rendre_composition(
    basename: str,
    out_dir: Optional[Union[str, Path]] = None,
    profil_expressif=None,
    tonalite: str = "ré mineur",
    graine: int = 0,
    nb_mesures: int = 8,
    tempo: float = 92.0,
    ensemble: Union[str, Ensemble] = "quatuor",
    signature: Tuple[int, int] = (4, 4),
    rythme: Optional[str] = None,
    grille_accords: Optional[Sequence[Tuple[str, frozenset]]] = None,
) -> Tuple[dict, Composition]:
    """Compose puis REND via la chaine existante (compose -> .mid -> studio.render).

    Ecrit la composition dans un .mid temporaire et la passe a studio.render TEL
    QUEL (tout le pipeline + l'expressivite 5A si `profil_expressif` est fourni).
    Ne modifie pas render() ni le rendu des partitions utilisateur. Retourne le
    dict de render et la metadata Composition. Le .mid temporaire est nettoye.
    """
    from . import studio  # import tardif : render() reste decouple de composition

    render_kwargs = {}
    if out_dir is not None:
        render_kwargs["out_dir"] = out_dir

    with tempfile.TemporaryDirectory() as d:
        chemin = Path(d) / f"{basename}.mid"
        _, comp = composer_detaille(
            tonalite=tonalite, graine=graine, nb_mesures=nb_mesures, tempo=tempo,
            ensemble=ensemble, signature=signature, rythme=rythme,
            grille_accords=grille_accords, sortie=chemin,
        )
        resultat = studio.render(
            comp.chemin, basename=basename, profil_expressif=profil_expressif, **render_kwargs
        )
    return resultat, comp


# ════════════════════════════════════════════════════════════════════════════
#  Brique 6.1 — STRUCTURE DE PIECE (forme ternaire A-B-A')
# ════════════════════════════════════════════════════════════════════════════
# HONNETE : c'est une MISE EN FORME ALGORITHMIQUE — on assemble des sections, chacune
# generee par le compositeur 6.0 (grille + graine), en les concatenant dans le temps.
# Pas de genie compositionnel : A' = reprise de A (meme graine, meme grille) ; B
# contraste par une autre grille et une autre graine. Tout est deterministe.


@dataclass
class Section:
    """Une section de la piece : un nom, sa grille d'accords, sa longueur, sa graine.

    Chaque section est generee independamment par composer() 6.0 puis concatenee.
    """

    nom: str
    grille_accords: List[Tuple[str, frozenset]]
    nb_mesures: int
    graine: int


def plan_ternaire(
    grille_A: Sequence[Tuple[str, frozenset]],
    grille_B: Sequence[Tuple[str, frozenset]],
    mes_A: int,
    mes_B: int,
    graine_base: int,
    decalage_B: int = 100,
) -> List[Section]:
    """Construit un plan ternaire [A, B, A'] deterministe (aucune graine implicite).

    A  : grille_A, graine = graine_base.
    B  : grille_B (contrastante), graine = graine_base + decalage_B (decale -> contraste).
    A' : grille_A, MEME graine que A -> A' reprend A a l'identique (retour thematique).
         (6.1 : A' = reprise exacte ; la variation viendra en 6.2.)
    """
    gA = [(nom, frozenset(pcs)) for nom, pcs in grille_A]
    gB = [(nom, frozenset(pcs)) for nom, pcs in grille_B]
    return [
        Section("A", gA, mes_A, graine_base),
        Section("B", gB, mes_B, graine_base + decalage_B),
        Section("A'", gA, mes_A, graine_base),
    ]


def grille_assemblee(
    plan: Sequence[Section], signature: Tuple[int, int] = (4, 4)
) -> List[Tuple[str, frozenset]]:
    """Grille par mesure de la piece entiere (1 entree par mesure, sections concatenees).

    Permet une verification harmonique globale : a la mesure globale M correspond
    l'accord reellement utilise par la section a cette mesure (grille locale modulo).
    """
    g: List[Tuple[str, frozenset]] = []
    for sec in plan:
        gr = [(nom, frozenset(pcs)) for nom, pcs in sec.grille_accords]
        for m in range(sec.nb_mesures):
            g.append(gr[m % len(gr)])
    return g


def duree_section_s(nb_mesures: int, tempo: float, signature: Tuple[int, int]) -> float:
    """Duree exacte (s) d'une section : nb_mesures x noires/mesure x (60/tempo)."""
    return nb_mesures * compositeur._beats_mesure(signature) * (60.0 / tempo)


def composer_structure(
    plan: Sequence[Section],
    tonalite: str = "ré mineur",
    tempo: float = 92.0,
    ensemble: Union[str, Ensemble] = "quatuor",
    signature: Tuple[int, int] = (4, 4),
    rythme: Optional[str] = None,
    sortie: Optional[Union[str, Path]] = None,
) -> pretty_midi.PrettyMIDI:
    """Assemble un `plan` de sections en UNE piece PrettyMIDI deterministe.

    Chaque section est generee par composer() 6.0 (AUCUNE logique musicale dupliquee),
    puis CONCATENEE dans le temps : les onsets/offsets de la section k sont decales de
    la duree cumulee des sections precedentes (duree = nb_mesures x noires x 60/tempo).
    Les notes sont fusionnees PAR PUPITRE (meme nom d'instrument) dans un seul
    Instrument, triees par (onset, pitch). La section k+1 commence exactement ou finit
    la section k (offsets = multiples entiers de la duree-mesure -> downbeats alignes,
    aucun trou ni chevauchement de frontiere). Meme plan -> meme PrettyMIDI au hash.
    """
    if not plan:
        raise ValueError("plan vide : au moins une section requise")
    ens = _ensemble_resolu(ensemble)

    pm = pretty_midi.PrettyMIDI(initial_tempo=float(tempo))
    pm.time_signature_changes.append(
        pretty_midi.TimeSignature(signature[0], signature[1], 0)
    )

    insts_par_nom: dict = {}
    ordre: List[str] = []
    offset = 0.0
    with tempfile.TemporaryDirectory() as d:
        for i, sec in enumerate(plan):
            midi_sec, _ = composer_detaille(
                tonalite=tonalite, graine=sec.graine, nb_mesures=sec.nb_mesures,
                tempo=tempo, ensemble=ens, signature=signature, rythme=rythme,
                grille_accords=sec.grille_accords, sortie=Path(d) / f"sec{i}.mid",
            )
            for inst in midi_sec.instruments:
                if inst.name not in insts_par_nom:
                    insts_par_nom[inst.name] = pretty_midi.Instrument(
                        program=inst.program, name=inst.name, is_drum=inst.is_drum
                    )
                    ordre.append(inst.name)
                cible = insts_par_nom[inst.name]
                for n in inst.notes:
                    cible.notes.append(
                        pretty_midi.Note(
                            velocity=n.velocity, pitch=n.pitch,
                            start=n.start + offset, end=n.end + offset,
                        )
                    )
            offset += duree_section_s(sec.nb_mesures, tempo, signature)

    for nom in ordre:
        inst = insts_par_nom[nom]
        inst.notes.sort(key=lambda n: (n.start, n.pitch))
        pm.instruments.append(inst)

    if sortie is not None:
        out = Path(sortie)
        out.parent.mkdir(parents=True, exist_ok=True)
        pm.write(str(out))
    return pm
