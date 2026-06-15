"""graveur.py — skill perfectionneur : grave une partition en PDF de notation.

Chaine : source (.mid/.musicxml/.mxl OU Partition deja parsee) -> music21 score
-> LilyPond (.ly) -> PDF via /usr/bin/lilypond.

Contrat (voir skills/README.md) :
  - OPT-IN : rien dans le socle audio (studio.studio) ne l'importe ni ne l'appelle.
  - DESACTIVABLE : si lilypond est absent, engrave() leve une RuntimeError
    explicite SANS jamais toucher au moteur de rendu audio Phase 0.
  - HONNETE : aucune donnee fabriquee. Une gravure qui echoue est declaree
    (RuntimeError avec la sortie reelle de lilypond) ; jamais de PDF factice.
  - INSTRUMENTAL : on grave la notation telle qu'ecrite dans la source.

Le graveur reutilise studio.regisseur.parse pour VALIDER la source (meme refus
net des partitions malformees que le socle), puis recharge la partition via
music21 pour produire la notation visuelle.
"""

from __future__ import annotations

import shutil
import subprocess
from dataclasses import dataclass
from pathlib import Path
from typing import Optional, Tuple, Union

from .. import regisseur, technicien

REPO_ROOT = Path(__file__).resolve().parent.parent.parent
DEFAULT_OUTPUT = REPO_ROOT / "output"

# Label honnete appose sur la gravure (tagline LilyPond -> visible sur le PDF).
GRAVURE_LABEL = "GRAVURE NOTATIONNELLE — LilyPond 2.24.3 — FIDÈLE À LA PARTITION SOURCE"

# Ligne d'embarquement (mode lilypond-book) que music21 injecte pour rogner la
# sortie a une seule ligne. On la retire pour obtenir un vrai PDF pagine.
_BOOK_PREAMBLE = '\\include "lilypond-book-preamble.ly"'


def find_lilypond() -> Optional[str]:
    """Retourne le chemin d'un binaire lilypond executable, ou None.

    Ordre : config.json (lilypond_bin) -> PATH systeme -> /usr/bin/lilypond.
    """
    cfg = technicien.load_config()
    candidates = []
    if cfg.get("lilypond_bin"):
        candidates.append(cfg["lilypond_bin"])
    syspath = shutil.which("lilypond")
    if syspath:
        candidates.append(syspath)
    candidates.append("/usr/bin/lilypond")

    import os

    for cand in candidates:
        if cand and Path(cand).is_file() and os.access(cand, os.X_OK):
            return cand
    return None


def lilypond_version(binary: str) -> Optional[str]:
    """Version reelle reportee par lilypond, ou None s'il ne s'execute pas."""
    try:
        out = subprocess.run(
            [binary, "--version"], capture_output=True, text=True, timeout=30
        )
    except (OSError, subprocess.SubprocessError):
        return None
    blob = (out.stdout + out.stderr).strip()
    return blob.splitlines()[0].strip() if blob else None


def check_available() -> Tuple[bool, dict]:
    """Etat REEL du graveur : (disponible, detail).

    Ne simule jamais "ok" : le booleen depend d'un binaire trouve ET executable
    qui reporte effectivement sa version.
    """
    binary = find_lilypond()
    version = lilypond_version(binary) if binary else None
    available = bool(binary and version)
    detail = {
        "lilypond_path": binary,
        "version": version,
        "checked": ["config.json:lilypond_bin", "PATH", "/usr/bin/lilypond"],
    }
    return available, detail


def require_available() -> dict:
    """Valide la presence de lilypond ou leve une RuntimeError explicite."""
    available, detail = check_available()
    if not available:
        raise RuntimeError(
            "graveur indisponible : lilypond introuvable ou non executable. "
            "Installer EN ROOT : sudo apt-get install -y lilypond. "
            f"(verifie: {detail['checked']})"
        )
    return detail


@dataclass
class Gravure:
    """Resultat d'une gravure reussie."""

    pdf_path: str
    ly_path: str
    lilypond_path: str
    lilypond_version: str
    source_path: str
    n_voices: int
    total_notes: int
    label: str


def _score_from_source(source_path: Path):
    """Charge un music21 Score depuis la source (deja validee par le regisseur)."""
    from music21 import converter

    try:
        return converter.parse(str(source_path))
    except Exception as exc:  # noqa: BLE001
        raise RuntimeError(f"music21 ne peut pas charger {source_path}: {exc!r}") from exc


def _ly_from_score(score, title: str) -> str:
    """Genere le source LilyPond (.ly) d'un Score, en notation paginee.

    Retire le preambule lilypond-book (rognage 1-ligne) et injecte un en-tete
    honnete (titre + tagline = GRAVURE_LABEL, visible sur le PDF).
    """
    from music21.lily import translate as lilytranslate

    conv = lilytranslate.LilypondConverter()
    text = conv.textFromMusic21Object(score)

    # 1. Retire le rognage book-preamble -> vrai PDF pagine.
    text = text.replace(_BOOK_PREAMBLE + "\n", "").replace(_BOOK_PREAMBLE, "")

    # 2. Injecte l'en-tete honnete a la place du premier \header { } vide.
    title_escaped = title.replace('"', "'")
    header_block = (
        "\\header {\n"
        f'  title = "{title_escaped}"\n'
        f'  tagline = "{GRAVURE_LABEL}"\n'
        "}"
    )
    if "\\header { }" in text:
        text = text.replace("\\header { }", header_block, 1)
    else:
        # Filet de securite : insere l'en-tete juste apres la ligne \version.
        lines = text.splitlines()
        for i, ln in enumerate(lines):
            if ln.strip().startswith("\\version"):
                lines.insert(i + 1, header_block)
                break
        text = "\n".join(lines)
    return text


def engrave(
    source: Union[str, Path, "regisseur.Partition"],
    basename: Optional[str] = None,
    out_dir: Union[str, Path] = DEFAULT_OUTPUT,
    enabled: bool = True,
) -> Gravure:
    """Grave une partition en PDF de notation. Retourne une Gravure.

    `source` : chemin (.mid/.musicxml/.mxl) OU une Partition deja parsee par le
    regisseur. `enabled=False` -> le skill est explicitement desactive (no-op qui
    leve, conformement au contrat opt-in : on ne grave rien sans demande).

    Leve RuntimeError si lilypond est absent ou si la gravure echoue.
    Leve ValueError si la source est malformee (delegue au regisseur).
    """
    if not enabled:
        raise RuntimeError("graveur desactive (enabled=False) — aucune gravure produite.")

    detail = require_available()

    # Determine le chemin source et VALIDE via le regisseur (refus net si malforme).
    if isinstance(source, regisseur.Partition):
        partition = source
        source_path = Path(partition.source_path)
    else:
        partition = regisseur.parse(source)  # leve ValueError si malformee
        source_path = Path(source)

    if basename is None:
        basename = source_path.stem

    out = Path(out_dir)
    out.mkdir(parents=True, exist_ok=True)
    ly_path = out / f"{basename}_partition.ly"
    pdf_path = out / f"{basename}_partition.pdf"

    # source -> music21 Score -> .ly
    score = _score_from_source(source_path)
    ly_text = _ly_from_score(score, title=basename)
    ly_path.write_text(ly_text, encoding="utf-8")

    # .ly -> PDF via lilypond (-o prend un basename sans extension).
    out_base = str(out / f"{basename}_partition")
    cmd = [detail["lilypond_path"], "--pdf", "-o", out_base, str(ly_path)]
    proc = subprocess.run(cmd, capture_output=True, text=True, timeout=600)

    if not pdf_path.exists() or pdf_path.stat().st_size == 0:
        raise RuntimeError(
            "Echec gravure lilypond (aucun PDF non-vide produit): "
            f"rc={proc.returncode}\ncmd={' '.join(cmd)}\n"
            f"stdout={proc.stdout}\nstderr={proc.stderr}"
        )

    # Verification honnete de l'en-tete PDF.
    with pdf_path.open("rb") as fh:
        magic = fh.read(5)
    if not magic.startswith(b"%PDF"):
        raise RuntimeError(
            f"Fichier produit non reconnu comme PDF (en-tete={magic!r}): {pdf_path}"
        )

    return Gravure(
        pdf_path=str(pdf_path),
        ly_path=str(ly_path),
        lilypond_path=detail["lilypond_path"],
        lilypond_version=detail["version"],
        source_path=str(source_path.resolve()),
        n_voices=partition.n_voices,
        total_notes=partition.total_notes(),
        label=GRAVURE_LABEL,
    )
