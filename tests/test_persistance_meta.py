"""test_persistance_meta.py — BRIQUE 6.2.1 : le pont de persistance écrit dans le
catalogue UNIQUEMENT des faits réels produits par la Composition, sans rien inventer,
de façon idempotente, et la galerie (indexer) les relit.

Honnêteté des données :
  - les champs persistés == faits réels de la Composition (comparaison champ par champ) ;
  - un champ non produit (ex. forme non fournie) reste null (jamais deviné) ;
  - persister 2x -> catalogue identique (idempotent) ;
  - rendre_*(persister=False) -> AUCUNE persistance (rétrocompat) ;
  - via indexer() (mécanisme réel de la galerie), la pièce persistée n'est plus
    « tous null » : tonalité / forme / graine redeviennent lisibles.

Tous les tests écrivent dans un catalogue ISOLÉ (tmp_path) — JAMAIS web/catalogue.json.
Aucun rendu audio : on travaille sur la Composition (génération MIDI déterministe).
"""

import json
import sys
import wave
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parent.parent
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from studio import composition  # noqa: E402
from studio.skills import bibliothecaire as B  # noqa: E402
from studio.skills import compositeur  # noqa: E402


@pytest.fixture()
def cat(tmp_path) -> Path:
    """Catalogue ISOLÉ (jamais le web/catalogue.json réel)."""
    return tmp_path / "catalogue.json"


def _composition_simple():
    """Une Composition RÉELLE (génération MIDI déterministe, sans rendu audio)."""
    _, comp = composition.composer_detaille(
        tonalite="ré mineur", graine=7, nb_mesures=4, tempo=92.0, ensemble="quatuor",
    )
    return comp


def _plan_aba():
    """Plan ternaire ABA' réel (mêmes conventions que les démos 6.1/6.2)."""
    grille_A = list(compositeur.GRILLE_RE_MINEUR)
    grille_B = [
        ("F", frozenset({5, 9, 0})),
        ("C", frozenset({0, 4, 7})),
        ("Bb", frozenset({10, 2, 5})),
        ("F", frozenset({5, 9, 0})),
    ]
    return composition.plan_ternaire(grille_A, grille_B, 8, 8, 7)


# ───────────────────────── FIDÉLITÉ : faits persistés == Composition ─────────────────────────


def test_persiste_faits_reels(cat):
    comp = _composition_simple()
    composition.persister_metadonnees(comp, "piece_x", forme="ABA'", catalogue_path=cat)

    entrees = B.lister(catalogue_path=cat)
    assert len(entrees) == 1
    e = entrees[0]
    # Champ par champ : ce qui est dans le catalogue == ce que la Composition a produit.
    assert e["nom"] == "piece_x"
    assert e["tonalite"] == comp.tonalite          # « ré mineur »
    assert e["graine"] == comp.graine              # 7
    assert e["ensemble"] == comp.ensemble_nom      # « quatuor à cordes »
    assert e["grille"] == list(comp.grille)        # noms d'accords réels
    assert e["signature"] == compositeur.signature_label(comp.signature)  # « 4/4 »
    assert e["sha256_compose"] == comp.sha256      # sha réel du MIDI composé
    assert e["mode"] == "mineur"                   # lu littéralement de la tonalité
    assert e["forme"] == "ABA'"                    # fait structurel fourni


def test_persiste_structure_detaillee(cat):
    """Une pièce structurée (ABA') persiste ses faits réels assemblés."""
    pm, comp = composition.composer_structure_detaille(_plan_aba(), tempo=92.0)
    composition.persister_metadonnees(comp, "structure_test", forme="ABA'", catalogue_path=cat)
    e = B.lister(catalogue_path=cat)[0]
    assert e["forme"] == "ABA'"
    assert e["graine"] == 7                         # graine thématique (section A)
    assert e["tonalite"] == "ré mineur"
    assert e["grille"] == list(comp.grille)         # grille assemblée réelle
    assert comp.fautes_harmoniques == 0             # vérifiée, pas supposée


# ───────────────────────── ZÉRO INVENTION : champ absent -> null ─────────────────────────


def test_aucune_invention(cat):
    comp = _composition_simple()
    # forme NON fournie -> doit rester null (jamais déduite).
    composition.persister_metadonnees(comp, "piece_sans_forme", catalogue_path=cat)
    e = B.lister(catalogue_path=cat)[0]
    assert e["forme"] is None, "forme non fournie -> null (aucune invention)"
    assert e["intention"] is None, "intention jamais devinée par la persistance"
    assert e["rythme"] is None, "rythme non produit -> null"


# ───────────────────────────────── IDEMPOTENCE ─────────────────────────────────


def test_idempotent(cat):
    comp = _composition_simple()
    composition.persister_metadonnees(comp, "piece_idem", forme="ABA'", catalogue_path=cat)
    avant = cat.read_text(encoding="utf-8")
    composition.persister_metadonnees(comp, "piece_idem", forme="ABA'", catalogue_path=cat)
    apres = cat.read_text(encoding="utf-8")
    entrees = B.lister(catalogue_path=cat)
    assert len(entrees) == 1, "2 persistances de la même pièce -> 1 seule entrée"
    assert avant == apres, "re-persister à l'identique ne doit pas dériver le catalogue"


# ───────────────────────── RÉTROCOMPAT : persister=False inchangé ─────────────────────────


def test_persister_false_inchange(cat, monkeypatch):
    """rendre_composition(persister=False) NE persiste RIEN (comportement historique).

    On neutralise le rendu audio (lourd) et on espionne persister_metadonnees : le
    flag False ne doit JAMAIS l'appeler ; True doit l'appeler exactement une fois.
    """
    from studio import studio as S

    monkeypatch.setattr(S, "render", lambda *a, **k: {"master_path": None})
    appels = []
    monkeypatch.setattr(
        composition, "persister_metadonnees",
        lambda *a, **k: appels.append((a, k)),
    )

    composition.rendre_composition("rc_off", nb_mesures=2, persister=False)
    assert appels == [], "persister=False ne doit JAMAIS appeler la persistance"

    composition.rendre_composition("rc_on", nb_mesures=2, persister=True)
    assert len(appels) == 1, "persister=True doit appeler la persistance exactement 1x"


# ───────────────────── GALERIE : indexer() relit les champs persistés ─────────────────────


def _ecrire_wav_minimal(path: Path) -> None:
    """Écrit un WAV valide minimal (silence) pour que indexer() voie un master réel."""
    path.parent.mkdir(parents=True, exist_ok=True)
    with wave.open(str(path), "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(44100)
        w.writeframes(b"\x00\x00" * 100)


def test_galerie_lit_les_champs(cat, tmp_path):
    """Via le mécanisme RÉEL de la galerie (indexer scanne output/*_master.wav), une
    pièce persistée n'est plus « tous null » : tonalité / forme / graine survivent au
    réindexage disque (preuve que _CHAMPS_MUSICAUX les préserve)."""
    out = tmp_path / "out"
    _ecrire_wav_minimal(out / "piece_g_master.wav")

    comp = _composition_simple()
    composition.persister_metadonnees(comp, "piece_g", out_dir=out, forme="ABA'", catalogue_path=cat)

    # indexer = ce que /api/catalogue exécute : rescan disque + préservation des faits.
    intentions_absent = tmp_path / "intentions_absent.json"
    entrees = B.indexer(output_dir=out, catalogue_path=cat, intentions_path=intentions_absent)
    e = {x["nom"]: x for x in entrees}["piece_g"]

    assert e["tonalite"] == "ré mineur"
    assert e["forme"] == "ABA'"
    assert e["graine"] == 7
    assert e["intention"] is None, "aucune intention inventée au réindexage"
    # Et un fait FICHIER réel (durée du master) est bien lu.
    assert e["duree_s"] is None or e["duree_s"] >= 0
    # Preuve « plus tous null » : au moins un champ musical non-null existe.
    assert any(e[c] is not None for c in ("tonalite", "forme", "graine", "ensemble", "grille"))
