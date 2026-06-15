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
from pathlib import Path
from typing import Optional, Sequence, Tuple, Union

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
