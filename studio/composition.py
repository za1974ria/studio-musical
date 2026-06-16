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

import hashlib
import random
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


def _mode_depuis_tonalite(tonalite: Optional[str]) -> Optional[str]:
    """Lit LITTERALEMENT le mode dans le nom de tonalite (jamais devine).

    « ré mineur » -> « mineur », « do majeur » -> « majeur ». Si le mot n'y figure
    pas explicitement, retourne None (aucune invention).
    """
    if not tonalite:
        return None
    t = tonalite.lower()
    if "mineur" in t:
        return "mineur"
    if "majeur" in t:
        return "majeur"
    return None


def persister_metadonnees(
    composition: Composition,
    basename: str,
    out_dir: Optional[Union[str, Path]] = None,
    forme: Optional[str] = None,
    catalogue_path: Optional[Union[str, Path]] = None,
) -> dict:
    """Persiste les FAITS MUSICAUX REELS d'une `Composition` dans le catalogue galerie.

    BRIQUE 6.2.1 — pont de persistance. Ne persiste QUE des champs reellement
    produits par la `Composition` ; un fait absent reste null (ZERO invention) :
      - intention : TOUJOURS null ici (jamais devinee ; seules les intentions
        reellement saisies par l'utilisateur sont enregistrees ailleurs) ;
      - mode : lu LITTERALEMENT du nom de tonalite, sinon null ;
      - forme : fait STRUCTUREL connu seulement de l'appelant (ex. « ABA' ») ;
        non fourni -> null (jamais deduit) ;
      - graine : graine algorithmique reelle de la composition.
    Passe par le chemin OFFICIEL `bibliothecaire.enregistrer` (cle = nom de base du
    master) -> IDEMPOTENT : re-persister la meme composition laisse UNE seule entree
    identique. Retourne l'entree ecrite.
    """
    from .skills import bibliothecaire  # import tardif : composition reste decouple

    out = Path(out_dir) if out_dir is not None else bibliothecaire.OUTPUT_DIR
    cat = Path(catalogue_path) if catalogue_path is not None else bibliothecaire.CATALOGUE_PATH

    master = out / f"{basename}_master.wav"
    pdf = out / f"{basename}_partition.pdf"

    # Rapport au FORMAT attendu par enregistrer() (memes cles que la chaine maestro),
    # rempli UNIQUEMENT de faits reels de la Composition. Champ absent -> None.
    rapport = {
        "nom": basename,
        "intention": None,  # jamais inventee
        "ensemble_nom": composition.ensemble_nom,
        "signature_str": compositeur.signature_label(composition.signature),
        "rythme": composition.rythme_vivant,
        "grille_noms": list(composition.grille),
        "forme": forme,
        "graine": composition.graine,
        "composed_sha": composition.sha256,
        "interprete_sha": None,
        "composed_path": None,
        "interprete_path": None,
        "master_path": str(master) if master.is_file() else None,
        "pdf_path": str(pdf) if pdf.is_file() else None,
        "traduction": {
            "mode": _mode_depuis_tonalite(composition.tonalite),
            "tonalite": composition.tonalite,
        },
    }
    return bibliothecaire.enregistrer(rapport, catalogue_path=cat)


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
    persister: bool = False,
) -> Tuple[dict, Composition]:
    """Compose puis REND via la chaine existante (compose -> .mid -> studio.render).

    Ecrit la composition dans un .mid temporaire et la passe a studio.render TEL
    QUEL (tout le pipeline + l'expressivite 5A si `profil_expressif` est fourni).
    Ne modifie pas render() ni le rendu des partitions utilisateur. Retourne le
    dict de render et la metadata Composition. Le .mid temporaire est nettoye.

    `persister` (6.2.1, defaut False -> comportement historique EXACT, rien ne change) :
    si True, persiste APRES rendu les faits musicaux reels de la Composition dans le
    catalogue galerie (cf. `persister_metadonnees`). `forme` reste null ici : une
    composition simple n'a pas de forme structurelle (jamais devinee).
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
        if persister:
            persister_metadonnees(comp, basename, out_dir=out_dir, forme=None)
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
    # --- Brique 6.2 : variation thematique. Defaut 0 -> AUCUNE variation (reprise
    #     exacte = 6.1 bit-identique). intensite_variation in [0,1] (borne a l'usage). ---
    intensite_variation: float = 0.0
    graine_variation: int = 0


def plan_ternaire(
    grille_A: Sequence[Tuple[str, frozenset]],
    grille_B: Sequence[Tuple[str, frozenset]],
    mes_A: int,
    mes_B: int,
    graine_base: int,
    decalage_B: int = 100,
    intensite_variation: float = 0.0,
    graine_variation: int = 7,
) -> List[Section]:
    """Construit un plan ternaire [A, B, A'] deterministe (aucune graine implicite).

    A  : grille_A, graine = graine_base.
    B  : grille_B (contrastante), graine = graine_base + decalage_B (decale -> contraste).
    A' : grille_A, MEME graine que A (meme matiere que A).
         - intensite_variation == 0 -> A' = reprise EXACTE de A (comportement 6.1) ;
         - intensite_variation > 0  -> A' est VARIE (6.2 : transposition d'octave
           contrainte a l'accord, deterministe via graine_variation). A et B inchanges.
    """
    gA = [(nom, frozenset(pcs)) for nom, pcs in grille_A]
    gB = [(nom, frozenset(pcs)) for nom, pcs in grille_B]
    return [
        Section("A", gA, mes_A, graine_base),
        Section("B", gB, mes_B, graine_base + decalage_B),
        Section("A'", gA, mes_A, graine_base,
                intensite_variation=intensite_variation, graine_variation=graine_variation),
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


def varier_section(
    notes_section: Sequence[pretty_midi.Note],
    grille_section: Optional[Sequence[Tuple[str, frozenset]]] = None,
    signature: Tuple[int, int] = (4, 4),
    intensite: float = 0.0,
    graine_variation: int = 0,
) -> List[pretty_midi.Note]:
    """Varie les notes d'UNE section (un pupitre) par TRANSPOSITION D'OCTAVE deterministe.

    PERIMETRE HONNETE (6.2) : transformation SIMPLE et SURE, pas du developpement
    thematique savant. On deplace d'une octave (+/-12 demi-tons) une PROPORTION
    `intensite` des notes, choisies de facon deterministe (random.Random(graine)).
    Le rythme/onsets sont INCHANGES (seule la hauteur d'octave bouge ; la variation
    rythmique viendra plus tard).

    HARMONIE PRESERVEE PAR CONSTRUCTION : +/-12 ne change pas la pitch-class
    (pitch % 12 constant) -> la note reste dans l'accord de sa mesure, quel que soit
    cet accord. `grille_section` n'est donc pas necessaire a la surete (acceptee pour
    l'API / verif defensive). Aucune note hors [0,127].

    NEUTRALITE : intensite <= 0 -> notes recopiees a l'identique (retour exact).
    DETERMINISME : meme intensite + meme graine -> meme resultat.
    """
    copies = [
        pretty_midi.Note(velocity=n.velocity, pitch=n.pitch, start=n.start, end=n.end)
        for n in notes_section
    ]
    if intensite <= 0.0 or not copies:
        return copies
    intensite = min(1.0, intensite)  # borne stricte
    rng = random.Random(graine_variation)

    pitches = [n.pitch for n in copies]
    centre = (min(pitches) + max(pitches)) / 2.0

    # Ordre fixe (start, pitch) -> consommation rng deterministe.
    for n in sorted(copies, key=lambda x: (x.start, x.pitch)):
        if rng.random() >= intensite:
            continue
        p = n.pitch
        # Transposition d'octave VERS le centre de la tessiture (reste raisonnable),
        # bornee a [0,127]. pitch-class inchange -> accord preserve.
        if p <= centre and p + 12 <= 127:
            n.pitch = p + 12
        elif p - 12 >= 0:
            n.pitch = p - 12
        elif p + 12 <= 127:
            n.pitch = p + 12
        # sinon : aucune octave possible dans [0,127] -> note inchangee.
    return copies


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
                # 6.2 : variation OPT-IN du retour. intensite 0 -> notes inchangees
                # (chemin 6.1 strict). Appliquee AVANT le decalage temporel.
                notes_src = (
                    varier_section(inst.notes, sec.grille_accords, signature,
                                   sec.intensite_variation, sec.graine_variation)
                    if sec.intensite_variation > 0.0
                    else inst.notes
                )
                for n in notes_src:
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


def composer_structure_detaille(
    plan: Sequence[Section],
    tonalite: str = "ré mineur",
    tempo: float = 92.0,
    ensemble: Union[str, Ensemble] = "quatuor",
    signature: Tuple[int, int] = (4, 4),
    rythme: Optional[str] = None,
    sortie: Optional[Union[str, Path]] = None,
) -> Tuple[pretty_midi.PrettyMIDI, Composition]:
    """Comme `composer_structure`, mais retourne AUSSI une `Composition` de FAITS REELS.

    `composer_structure` ne renvoie que le PrettyMIDI ; pour persister les metadonnees
    (Brique 6.2.1) il faut une `Composition`. On la construit a partir de faits
    REELLEMENT mesures sur la piece assemblee — aucun champ invente :
      - tonalite / tempo / signature / ensemble : parametres reels de l'assemblage ;
      - grille : grille assemblee REELLE (1 accord par mesure, sections concatenees) ;
      - graine : graine de la section INITIALE (theme A) — graine thematique de la piece ;
      - mesures : somme reelle des mesures des sections ;
      - notes / voix : comptes REELS sur le MIDI assemble ;
      - fautes_harmoniques : VERIFIEES (verifier_harmonie sur la grille assemblee) ;
      - sha256 : sha256 REEL du .mid ecrit (deterministe : meme plan -> meme sha).
    Deterministe : meme plan + memes parametres -> meme `Composition`.
    """
    if not plan:
        raise ValueError("plan vide : au moins une section requise")
    ens = _ensemble_resolu(ensemble)

    nettoyer = False
    if sortie is None:
        tmp = tempfile.NamedTemporaryFile(suffix=".mid", delete=False)
        tmp.close()
        chemin: Path = Path(tmp.name)
        nettoyer = True
    else:
        chemin = Path(sortie)

    pm = composer_structure(
        plan, tonalite=tonalite, tempo=tempo, ensemble=ens,
        signature=signature, rythme=rythme, sortie=chemin,
    )
    grille = grille_assemblee(plan, signature)  # [(nom, pcs), ...] reel
    total, fautes, _ = compositeur.verifier_harmonie(chemin, grille)
    sha = hashlib.sha256(Path(chemin).read_bytes()).hexdigest()

    comp = Composition(
        chemin=str(chemin),
        voix=len(pm.instruments),
        notes=total,
        mesures=sum(s.nb_mesures for s in plan),
        fautes_harmoniques=fautes,
        sha256=sha,
        tonalite=tonalite,
        tempo=tempo,
        graine=plan[0].graine,  # graine thematique (section A) — fait reel du plan
        grille=[nom for nom, _ in grille],
        ensemble_nom=ens.nom,
        pupitres=compositeur.decrire_ensemble(ens)["pupitres"],
        signature=signature,
        rythme_vivant=rythme,
    )
    if nettoyer:
        try:
            Path(chemin).unlink()
        except OSError:
            pass
    return pm, comp


def rendre_structure(
    plan: Sequence[Section],
    basename: str,
    out_dir: Optional[Union[str, Path]] = None,
    profil_expressif=None,
    forme: Optional[str] = None,
    tonalite: str = "ré mineur",
    tempo: float = 92.0,
    ensemble: Union[str, Ensemble] = "quatuor",
    signature: Tuple[int, int] = (4, 4),
    rythme: Optional[str] = None,
    persister: bool = False,
) -> Tuple[dict, Composition]:
    """Equivalent structure de `rendre_composition` : assemble un plan puis REND.

    Ecrit la piece assemblee dans un .mid temporaire et la passe a studio.render TEL
    QUEL. Retourne (dict de render, Composition de faits reels).

    `persister` (6.2.1, defaut False -> comportement historique EXACT) : si True,
    persiste APRES rendu les faits musicaux reels + `forme` (fait structurel fourni
    par l'appelant, ex. « ABA' » ; non fourni -> null, jamais deduit).
    """
    from . import studio  # import tardif : render() reste decouple de composition

    render_kwargs = {}
    if out_dir is not None:
        render_kwargs["out_dir"] = out_dir

    with tempfile.TemporaryDirectory() as d:
        chemin = Path(d) / f"{basename}.mid"
        _, comp = composer_structure_detaille(
            plan, tonalite=tonalite, tempo=tempo, ensemble=ensemble,
            signature=signature, rythme=rythme, sortie=chemin,
        )
        resultat = studio.render(
            comp.chemin, basename=basename, profil_expressif=profil_expressif, **render_kwargs
        )
        if persister:
            persister_metadonnees(comp, basename, out_dir=out_dir, forme=forme)
    return resultat, comp
