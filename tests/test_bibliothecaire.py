"""test_bibliothecaire.py — le CATALOGUE reflète le réel, n'invente rien, et la
recherche est honnête et déterministe.

Couvre :
  - indexer() sur output/ RÉEL -> catalogue non vide, durées réelles, intentions
    JAMAIS inventées (null si la pièce n'est pas dans le registre d'intentions).
  - enregistrer(rapport) -> entrée idempotente (2 appels -> 1 entrée), faits réels.
  - rechercher() -> ne renvoie que les pièces correspondantes, insensible
    casse/accents, déterministe ; requête vide -> tout le catalogue.
"""

import sys
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parent.parent
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from studio.skills import bibliothecaire as B  # noqa: E402

OUTPUT = REPO_ROOT / "output"
INTENTIONS = OUTPUT / "_intentions.json"

# Clés attendues d'une entrée (schéma complet, honnête).
# 6.2.1 : ajout additif des faits structurels « forme » et « graine » (null par défaut).
_SCHEMA = {"nom", "intention", "date_iso", "ensemble", "signature", "rythme",
           "mode", "tonalite", "grille", "forme", "graine", "duree_s",
           "sha256_compose", "sha256_interprete", "a_pdf", "chemins"}


@pytest.fixture()
def cat(tmp_path) -> Path:
    """Chemin de catalogue ISOLÉ (jamais le web/catalogue.json réel)."""
    return tmp_path / "catalogue.json"


def _rapport(nom, intention="une pièce", ensemble="quatuor à cordes",
             signature="4/4", rythme=None, mode="mineur", tonalite="ré mineur",
             grille=("Dm", "Gm", "A", "Dm")) -> dict:
    """Construit un faux rapport maestro minimal (sans fichiers sur disque)."""
    return {
        "nom": nom,
        "intention": intention,
        "ensemble_nom": ensemble,
        "signature_str": signature,
        "rythme": rythme,
        "grille_noms": list(grille),
        "composed_sha": "a" * 64,
        "interprete_sha": "b" * 64,
        "composed_path": None,
        "interprete_path": None,
        "master_path": None,
        "pdf_path": None,
        "traduction": {"mode": mode, "tonalite": tonalite},
    }


# ─────────────────────────────────── INDEXER ───────────────────────────────────


def test_indexer_reflete_le_disque(cat):
    entrees = B.indexer(output_dir=OUTPUT, catalogue_path=cat, intentions_path=INTENTIONS)
    masters = sorted(OUTPUT.glob("*_master.wav"))
    assert len(entrees) == len(masters) > 0, "le catalogue doit refléter output/*_master.wav"
    noms = {e["nom"] for e in entrees}
    assert noms == {m.name[: -len("_master.wav")] for m in masters}
    # Schéma complet + au moins durée réelle / a_pdf / date pour chaque pièce.
    for e in entrees:
        assert set(e.keys()) == _SCHEMA
        assert e["duree_s"] is None or e["duree_s"] > 0
        assert isinstance(e["a_pdf"], bool)
    # Le fichier catalogue a bien été écrit (liste persistante).
    assert cat.is_file()


def test_indexer_n_invente_jamais_l_intention(cat):
    """Une pièce ABSENTE du registre d'intentions -> intention null (jamais devinée)."""
    entrees = {e["nom"]: e for e in
               B.indexer(output_dir=OUTPUT, catalogue_path=cat, intentions_path=INTENTIONS)}
    # « demo_valse_interprete » n'est pas dans output/_intentions.json.
    if "demo_valse_interprete" in entrees:
        e = entrees["demo_valse_interprete"]
        assert e["intention"] is None, "intention fabriquée pour une pièce sans registre"
        # indexer seul ne connaît pas les faits musicaux -> null, pas inventés.
        assert e["mode"] is None and e["signature"] is None


def test_indexer_preserve_les_faits_enregistres(cat):
    """Un fait musical posé par enregistrer() survit à un réindexage disque."""
    # Prend un nom de master réel pour que indexer le retrouve.
    masters = sorted(OUTPUT.glob("*_master.wav"))
    nom = masters[0].name[: -len("_master.wav")]
    B.enregistrer(_rapport(nom, intention="dédicace test", ensemble="trio à cordes",
                           signature="3/4", mode="dorien"), catalogue_path=cat)
    entrees = {e["nom"]: e for e in
               B.indexer(output_dir=OUTPUT, catalogue_path=cat, intentions_path=INTENTIONS)}
    e = entrees[nom]
    assert e["ensemble"] == "trio à cordes"
    assert e["signature"] == "3/4"
    assert e["mode"] == "dorien"
    assert e["intention"] == "dédicace test"
    # Et les faits FICHIER sont rafraîchis (durée réelle du master présent).
    assert e["duree_s"] is None or e["duree_s"] > 0


# ───────────────────────────────── ENREGISTRER ─────────────────────────────────


def test_enregistrer_idempotent(cat):
    rap = _rapport("ma_valse", intention="joyeuse valse", ensemble="quatuor à cordes",
                   signature="3/4")
    B.enregistrer(rap, catalogue_path=cat)
    B.enregistrer(rap, catalogue_path=cat)  # 2e appel : même clé -> pas de doublon
    entrees = B.lister(catalogue_path=cat)
    assert len(entrees) == 1, "2 enregistrements de la même pièce -> 1 seule entrée"
    e = entrees[0]
    assert e["nom"] == "ma_valse"
    assert e["intention"] == "joyeuse valse"
    assert e["signature"] == "3/4"
    assert e["sha256_compose"] == "a" * 64 and e["sha256_interprete"] == "b" * 64


def test_enregistrer_n_ecrase_pas_les_autres(cat):
    B.enregistrer(_rapport("piece_a"), catalogue_path=cat)
    B.enregistrer(_rapport("piece_b"), catalogue_path=cat)
    noms = {e["nom"] for e in B.lister(catalogue_path=cat)}
    assert noms == {"piece_a", "piece_b"}


# ──────────────────────────────────── RECHERCHE ────────────────────────────────


def _peupler(cat):
    B.enregistrer(_rapport("valse_piano", intention="valse rêveuse", ensemble="piano",
                           signature="3/4", mode="majeur", tonalite="do majeur"),
                  catalogue_path=cat)
    B.enregistrer(_rapport("nocturne_quatuor", intention="Mélancolique nocturne",
                           ensemble="quatuor à cordes", signature="4/4", mode="mineur",
                           tonalite="ré mineur"), catalogue_path=cat)
    B.enregistrer(_rapport("berceuse_piano", intention="berceuse douce", ensemble="piano",
                           signature="6/8", mode="majeur", tonalite="do majeur"),
                  catalogue_path=cat)


def test_rechercher_filtre_par_ensemble(cat):
    _peupler(cat)
    res = B.rechercher("piano", catalogue_path=cat)
    noms = {e["nom"] for e in res}
    assert noms == {"valse_piano", "berceuse_piano"}, "ne doit renvoyer que les pièces piano"
    assert all(e["ensemble"] == "piano" for e in res)


def test_rechercher_insensible_casse_et_accents(cat):
    _peupler(cat)
    # « melancolique » (sans accent, majuscule) doit retrouver « Mélancolique ».
    res = B.rechercher("MELANCOLIQUE", catalogue_path=cat)
    assert [e["nom"] for e in res] == ["nocturne_quatuor"]
    # Un mot ACCENTUÉ dans l'intention se retrouve via la forme sans accent.
    assert {e["nom"] for e in B.rechercher("reveuse", catalogue_path=cat)} == {"valse_piano"}
    assert {e["nom"] for e in B.rechercher("rêveuse", catalogue_path=cat)} == {"valse_piano"}
    # Filtre par mode.
    assert {e["nom"] for e in B.rechercher("mineur", catalogue_path=cat)} == {"nocturne_quatuor"}


def test_rechercher_multi_mots_et(cat):
    _peupler(cat)
    # ET : « piano » + « 6/8 » -> seulement la berceuse piano.
    res = B.rechercher("piano 6/8", catalogue_path=cat)
    assert [e["nom"] for e in res] == ["berceuse_piano"]


def test_rechercher_vide_renvoie_tout(cat):
    _peupler(cat)
    tout = B.lister(catalogue_path=cat)
    assert B.rechercher("", catalogue_path=cat) == tout
    assert len(tout) == 3


def test_rechercher_deterministe(cat):
    _peupler(cat)
    a = [e["nom"] for e in B.rechercher("piano", catalogue_path=cat)]
    b = [e["nom"] for e in B.rechercher("piano", catalogue_path=cat)]
    assert a == b, "la recherche doit être déterministe (tri stable)"


def test_lister_tris(cat):
    _peupler(cat)
    par_nom = [e["nom"] for e in B.lister(tri="nom", catalogue_path=cat)]
    assert par_nom == sorted(par_nom), "tri par nom croissant"
