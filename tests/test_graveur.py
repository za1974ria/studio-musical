"""graveur : grave une vraie partition en PDF ; etat reel, refus net si malforme.

Aucun statut simule. Si lilypond est present (cas de cette machine), on grave
reellement le K155 et on verifie le PDF produit. Si lilypond est absent, on
verifie que le skill leve une RuntimeError explicite et reste opt-in/desactivable
sans toucher au socle audio (skip propre du test de gravure).
"""

from pathlib import Path

import pytest

from music21 import corpus

from studio import regisseur
from studio.skills import graveur


@pytest.fixture(scope="session")
def k155_mxl(tmp_path_factory) -> str:
    """Exporte Mozart K155 mvt1 (corpus music21) en MusicXML reel. Chemin retourne."""
    score = corpus.parse("mozart/k155/movement1.mxl")
    out_dir = tmp_path_factory.mktemp("k155_mxl")
    mxl = out_dir / "k155_mvt1.musicxml"
    score.write("musicxml", fp=str(mxl))
    assert mxl.exists() and mxl.stat().st_size > 0
    return str(mxl)


def test_check_available_is_real():
    available, detail = graveur.check_available()
    assert isinstance(available, bool)
    assert set(detail) >= {"lilypond_path", "version", "checked"}
    # Coherence : disponible <=> chemin ET version reels.
    assert available == bool(detail["lilypond_path"] and detail["version"])


def test_engrave_k155_produces_pdf(k155_mxl, tmp_path):
    available, detail = graveur.check_available()
    if not available:
        pytest.skip("lilypond absent — gravure non testable sur cette machine")

    g = graveur.engrave(k155_mxl, basename="k155", out_dir=tmp_path)

    pdf = Path(g.pdf_path)
    assert pdf.exists()
    assert pdf.stat().st_size > 0
    # En-tete PDF reel.
    with pdf.open("rb") as fh:
        assert fh.read(5).startswith(b"%PDF")

    # Le .ly intermediaire est conserve et porte le label honnete.
    ly = Path(g.ly_path)
    assert ly.exists() and ly.stat().st_size > 0
    assert graveur.GRAVURE_LABEL in ly.read_text(encoding="utf-8")

    # Provenance honnete.
    assert g.lilypond_version and "LilyPond" in g.lilypond_version
    assert g.n_voices >= 2
    assert g.total_notes > 0


def test_engrave_accepts_parsed_partition(k155_mxl, tmp_path):
    available, _ = graveur.check_available()
    if not available:
        pytest.skip("lilypond absent")
    partition = regisseur.parse(k155_mxl)
    g = graveur.engrave(partition, basename="k155_part", out_dir=tmp_path)
    assert Path(g.pdf_path).stat().st_size > 0


def test_engrave_disabled_raises(k155_mxl, tmp_path):
    # Desactivable : enabled=False ne grave rien et le declare.
    with pytest.raises(RuntimeError):
        graveur.engrave(k155_mxl, basename="k155", out_dir=tmp_path, enabled=False)


def test_engrave_malformed_source_raises(tmp_path):
    available, _ = graveur.check_available()
    if not available:
        pytest.skip("lilypond absent")
    corrupt = tmp_path / "corrompu.mid"
    corrupt.write_bytes(b"MThd\x00\x00\x00\x06 pas un midi " * 4)
    # Le graveur delegue la validation au regisseur -> ValueError net.
    with pytest.raises(ValueError):
        graveur.engrave(corrupt, basename="corrompu", out_dir=tmp_path)
