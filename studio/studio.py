"""studio.py — orchestrateur du moteur de rendu deterministe.

Chaine : technicien.require_ready (AVANT tout rendu) -> regisseur.parse ->
dispatcher.split -> pupitre.render (par piste) -> chef.mix -> ingenieur.export.

render(path) retourne un dict honnete decrivant le rendu (chemins, hash, duree,
etat des dependances, label). Aucun statut simule : un echec leve une exception.
"""

from __future__ import annotations

import hashlib
import tempfile
from pathlib import Path
from typing import Optional

from . import HONEST_LABEL
from . import chef, dispatcher, espace, expressivite, ingenieur, pupitre, regisseur, technicien
from .expressivite import ProfilExpressif

REPO_ROOT = Path(__file__).resolve().parent.parent
DEFAULT_OUTPUT = REPO_ROOT / "output"

# Sentinel a 3 etats pour profil_expressif :
#   _AUTO            -> defaut : humanisation rubato DOUX, seed derive du CONTENU ;
#   None             -> rendu mecanique litteral (echappatoire retrocompat) ;
#   ProfilExpressif  -> profil explicite fourni par l'appelant.
_AUTO = object()

# Profil par defaut applique en mode _AUTO (le seed est injecte par render()).
_RUBATO_DOUX_FIN = 0.08
_RUBATO_DOUX_MILIEU = 0.05

# Articulation PAR FAMILLE pour le defaut _AUTO : plages de programmes GM -> override.
# cordes liees ; bois/anches/vents legerement detaches ; cuivres plus secs. L'effet
# ne mord que sur les notes dont la classe geometrique correspond (lie<->legato,
# detache<->staccato) ; l'articulation ne consomme AUCUN rng -> determinisme intact.
_ART_FAMILLES = {
    "cordes": (range(40, 48), {"art_legato": 0.35}),
    "anches": (range(64, 72), {"art_staccato": 0.18}),
    "vents": (range(72, 80), {"art_staccato": 0.18}),
    "cuivres": (range(56, 64), {"art_staccato": 0.25}),
}


def _profils_articulation_familles() -> dict:
    """Expanse _ART_FAMILLES en {programme_GM_int: {champ: valeur}} (deterministe).

    Resolution exacte par programme : se branche tel quel sur ProfilExpressif.
    profils_instruments (mecanisme deja teste). Construit une seule fois (cf. constante).
    """
    out: dict = {}
    for _famille, (plage, override) in _ART_FAMILLES.items():
        for prog in plage:
            out[int(prog)] = dict(override)
    return out


# Map programme -> override d'articulation, construite une seule fois au chargement.
_ART_PAR_PROGRAMME = _profils_articulation_familles()


def _seed_depuis_partition(partition) -> int:
    """Derive un seed entier DETERMINISTE du CONTENU musical (les notes), pas du
    fichier : meme musique -> meme seed, independamment du nom de fichier.

    Serialisation canonique, sans aucun timestamp ni ordre dependant d'un dict
    non-trie : instruments tries sur (program, is_drum), puis pour chacun ses notes
    triees sur (start, pitch, end, velocity). sha256 -> int 32 bits (8 hex de tete).
    """
    h = hashlib.sha256()
    instruments = sorted(
        partition.midi.instruments,
        key=lambda inst: (int(inst.program), int(bool(inst.is_drum))),
    )
    for inst in instruments:
        h.update(f"I:{int(inst.program)}:{int(bool(inst.is_drum))}\n".encode("utf-8"))
        notes = sorted(
            inst.notes,
            key=lambda n: (float(n.start), int(n.pitch), float(n.end), int(n.velocity)),
        )
        for n in notes:
            h.update(
                f"{n.start:.6f},{int(n.pitch)},{n.end:.6f},{int(n.velocity)}\n".encode("utf-8")
            )
    return int(h.hexdigest()[:8], 16)


def render(
    score_path: str | Path,
    basename: Optional[str] = None,
    out_dir: str | Path = DEFAULT_OUTPUT,
    profil_expressif=_AUTO,
) -> dict:
    """Rend une partition instrumentale en master + stems deterministes.

    `profil_expressif` a TROIS etats :
      - _AUTO (defaut) -> humanisation rubato DOUX (fin 8%, milieu 5%) avec un seed
        DERIVE DU CONTENU des notes : meme musique -> meme rendu, reproductible ;
      - None -> rendu mecanique litteral IDENTIQUE a l'existant (echappatoire retrocompat) ;
      - ProfilExpressif(...) -> profil explicite fourni par l'appelant.
    L'humanisation agit sur les notes AVANT le dispatch/rendu, jamais sur l'audio.

    Retourne un dict honnete. Leve RuntimeError/ValueError en cas de blocage reel.
    """
    # 1. Verification REELLE des dependances avant tout rendu.
    deps = technicien.require_ready()
    fluidsynth_bin = deps["fluidsynth"]["path"]
    sf2_path = deps["soundfont"]["path"]
    sample_rate = technicien.SAMPLE_RATE

    score_path = Path(score_path)
    if basename is None:
        basename = score_path.stem

    # 2. Parse + validation.
    partition = regisseur.parse(score_path)

    # 2bis. Resolution du defaut _AUTO : profil rubato doux + articulation par famille
    #        + seed derive du CONTENU (deterministe, meme musique -> meme seed). None
    #        reste l'echappatoire mecanique ; un ProfilExpressif explicite passe tel quel.
    if profil_expressif is _AUTO:
        seed = _seed_depuis_partition(partition)
        profil_expressif = ProfilExpressif(
            seed=seed,
            rubato_ralenti_fin_pct=_RUBATO_DOUX_FIN,
            rubato_pousse_milieu_pct=_RUBATO_DOUX_MILIEU,
            profils_instruments=_ART_PAR_PROGRAMME,
        )

    # 2ter. Humanisation (seedee, deterministe), AVANT le dispatch.
    #        profil None -> aucune modification -> rendu mecanique inchange.
    if profil_expressif is not None:
        expressivite.humaniser_partition(partition.midi, profil_expressif)

    # GARDE-FOU MIX-4 : l'espace de salle (reverb) suit EXACTEMENT le meme gate que
    # l'humanisation. profil None (mecanique) -> rendu SEC au bit pres (aucune reverb,
    # queue dry-tail intacte). _AUTO / profil explicite -> salle de concert appliquee.
    rendu_avec_espace = profil_expressif is not None

    # 3. Dispatch en pistes mono-instrument.
    pistes = dispatcher.split(partition)

    # 4. Rendu de chaque piste en stem (fluidsynth offline), dans un work dir isole.
    out = Path(out_dir)
    out.mkdir(parents=True, exist_ok=True)
    stems = []
    with tempfile.TemporaryDirectory(prefix="studio_stems_") as work_dir:
        for piste in pistes:
            # SF2 resolu PAR piste (Optional[str]); fallback honnete sur le GM
            # global si la resolution rend None (aucun chemin fabrique).
            sf2_piste = technicien.resoudre_soundfont(piste.soundfont) or sf2_path
            stem = pupitre.render(
                piste,
                sf2_path=sf2_piste,
                fluidsynth_bin=fluidsynth_bin,
                work_dir=work_dir,
                sample_rate=sample_rate,
            )
            stems.append(stem)

        # 5. Mixage stereo (gain/pan, alignement duree max).
        bus, bus_sr = chef.mix(stems)

        # 5bis. MIX-4 : espace acoustique de salle de concert sur le BUS MASTER, AVANT
        #        normalize (le limiteur anti-clip d'ingenieur cape ensuite a -1 dBFS).
        #        Gate hors du chemin mecanique None -> ce dernier reste SEC au bit pres.
        #        Les stems restent secs (la reverb ne touche que le bus master). Reverb
        #        pure numpy deterministe -> meme contenu = meme master.
        if rendu_avec_espace:
            bus = espace.appliquer_reverb(bus, bus_sr, **espace.SALLE_CONCERT)

        # 6. Normalisation + export master/stems/metadata (avant fermeture du tmp).
        source_info = {
            "source_path": partition.source_path,
            "source_format": partition.source_format,
            "n_voices": partition.n_voices,
            "total_notes": partition.total_notes(),
            "resolution": partition.resolution,
            "parsed_duration_s": partition.duration_s,
        }
        result = ingenieur.export(
            bus=bus,
            sample_rate=bus_sr,
            stems=stems,
            out_dir=out,
            basename=basename,
            source_info=source_info,
        )

    return {
        "label": HONEST_LABEL,
        "ok": True,
        "master_path": result.master_path,
        "master_sha256": result.master_sha256,
        "duration_s": result.duration_s,
        "sample_rate": result.sample_rate,
        "n_stems": len(result.stem_paths),
        "stem_paths": result.stem_paths,
        "metadata_path": result.metadata_path,
        "loudness": result.loudness,
        "dependencies": {
            "fluidsynth": deps["fluidsynth"],
            "soundfont": deps["soundfont"],
        },
        "source": source_info,
    }


def check() -> dict:
    """Expose l'etat reel des dependances sans rien rendre."""
    return technicien.check_dependencies()
