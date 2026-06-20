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


def pytest_configure(config):
    """Isolation TEST du catalogue galerie : rediriger TOUT acces au
    web/catalogue.json REEL vers un tmp de session.

    web/app.py appelle bibliothecaire.indexer() au niveau module (a l'import),
    donc des la collecte pytest -> AVANT toute fixture. On installe la redirection
    ici (pytest_configure s'execute avant l'import des modules de test). On patche
    les deux fonctions bas-niveau (_charger_catalogue / _ecrire_catalogue) par
    lesquelles passent toutes les lectures/ecritures : resolues au call-time
    (lookup global), donc actives pour indexer/enregistrer/lister/rechercher,
    sans toucher au code de prod. Les acces a un chemin tmp explicite (tests
    unitaires) ne sont PAS rediriges.
    """
    import tempfile
    from studio.skills import bibliothecaire

    tmp = Path(tempfile.mkdtemp(prefix="catalogue_iso_")) / "catalogue.json"
    prod = Path(bibliothecaire.CATALOGUE_PATH)
    vrai_ecrire = bibliothecaire._ecrire_catalogue
    vrai_charger = bibliothecaire._charger_catalogue

    def _ecrire_isole(catalogue_path, entrees):
        cible = Path(catalogue_path)
        return vrai_ecrire(tmp if cible == prod else cible, entrees)

    def _charger_isole(catalogue_path):
        cible = Path(catalogue_path)
        return vrai_charger(tmp if cible == prod else cible)

    bibliothecaire._ecrire_catalogue = _ecrire_isole
    bibliothecaire._charger_catalogue = _charger_isole
    bibliothecaire.CATALOGUE_PATH = tmp
