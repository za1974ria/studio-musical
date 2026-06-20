"""studio.py — orchestrateur du moteur de rendu deterministe.

Chaine : technicien.require_ready (AVANT tout rendu) -> regisseur.parse ->
dispatcher.split -> pupitre.render (par piste) -> chef.mix -> ingenieur.export.

render(path) retourne un dict honnete decrivant le rendu (chemins, hash, duree,
etat des dependances, label). Aucun statut simule : un echec leve une exception.
"""

from __future__ import annotations

import tempfile
from pathlib import Path
from typing import Optional

from . import HONEST_LABEL
from . import chef, dispatcher, expressivite, ingenieur, pupitre, regisseur, technicien
from .expressivite import ProfilExpressif

REPO_ROOT = Path(__file__).resolve().parent.parent
DEFAULT_OUTPUT = REPO_ROOT / "output"


def render(
    score_path: str | Path,
    basename: Optional[str] = None,
    out_dir: str | Path = DEFAULT_OUTPUT,
    profil_expressif: Optional[ProfilExpressif] = None,
) -> dict:
    """Rend une partition instrumentale en master + stems deterministes.

    Si `profil_expressif` est None -> rendu mecanique litteral IDENTIQUE a l'existant
    (retrocompat totale). Si un ProfilExpressif est fourni -> les notes sont
    humanisees (seedees, reproductibles) AVANT le dispatch/rendu, jamais sur l'audio.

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

    # 2bis. Humanisation OPT-IN (seedee, deterministe), AVANT le dispatch.
    #       profil None -> aucune modification -> rendu mecanique inchange.
    if profil_expressif is not None:
        expressivite.humaniser_partition(partition.midi, profil_expressif)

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
