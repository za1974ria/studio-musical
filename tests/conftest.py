"""Fixtures partagees : export du Mozart K155 mvt1 (corpus music21) en MIDI."""

import sys
from pathlib import Path

import pytest

# Rend le package `studio` importable depuis la racine du repo.
REPO_ROOT = Path(__file__).resolve().parent.parent
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))


@pytest.fixture(scope="session")
def k155_midi(tmp_path_factory) -> str:
    """Exporte Mozart K155 mvt1 du corpus music21 vers un .mid reel. Chemin retourne."""
    from music21 import corpus

    score = corpus.parse("mozart/k155/movement1.mxl")
    out_dir = tmp_path_factory.mktemp("k155")
    mid_path = out_dir / "k155_mvt1.mid"
    score.write("midi", fp=str(mid_path))
    assert mid_path.exists() and mid_path.stat().st_size > 0
    return str(mid_path)
