"""traducteur (étage 2) : mots français libres -> paramètres EXPLICITES.

Vérifie la table de correspondance (humeur/tempo), le déterminisme au SHA256, le
listing HONNÊTE des mots ignorés (pas devinés), et que la pièce produite reste
jouable (relisible par le régisseur). Couvre aussi le vocabulaire ENRICHI :
nouvelles humeurs, modes anciens (gammes par formule), et formes temporelles —
le tout en garantissant la NON-RÉGRESSION de l'intention historique.
"""

import hashlib
from pathlib import Path

import pytest

from studio import regisseur
from studio.skills import compositeur, traducteur

# SHA256 de référence de l'intention historique (preuve de non-régression).
SHA_HISTORIQUE = "426ae89c97e9fa533b84eb82afdb5d52306e05b594ec72237709fdd774a51078"
INTENTION_HISTORIQUE = "mélancolique, lent, tension qui monte puis se résout"


def _sha256(path) -> str:
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def _nettoyer(*noms):
    for nom in noms:
        (compositeur.DEFAULT_INPUT / f"{nom}.mid").unlink(missing_ok=True)


def test_melancolique_lent_donne_mineur_60():
    p = traducteur.traduire("mélancolique lent")
    assert p["mode"] == "mineur"
    assert p["tempo"] == 60.0
    # la justification trace bien chaque mot -> son paramètre
    motifs = {mot for mot, _ in p["justifications"]}
    assert "mélancolique" in motifs
    assert "lent" in motifs


def test_joyeux_rapide_donne_majeur_132():
    p = traducteur.traduire("joyeux rapide")
    assert p["mode"] == "majeur"
    assert p["tempo"] == 132.0


def test_tonalite_nommee_prioritaire():
    # « en la mineur » fixe la tonique ET le mode, malgré l'humeur joyeuse.
    p = traducteur.traduire("joyeux, en la mineur")
    assert p["tonalite"] == "la mineur"
    assert p["mode"] == "mineur"


def test_mots_inconnus_listes_pas_inventes():
    p = traducteur.traduire("mélancolique avec une licorne zigzaguante")
    # mots reconnus absents des ignorés
    assert "mélancolique" not in p["mots_ignores"]
    # mots inconnus présents, listés tels quels (jamais devinés)
    assert "licorne" in p["mots_ignores"]
    assert "zigzaguante" in p["mots_ignores"]


def test_determinisme_sha256(tmp_path):
    intention = "mélancolique, lent, tension qui monte puis se résout"
    a = traducteur.composer_depuis_intention(intention, "det_a")
    b = traducteur.composer_depuis_intention(intention, "det_b")
    # mêmes paramètres extraits
    assert a["mode"] == b["mode"]
    assert a["tempo"] == b["tempo"]
    assert a["grille_noms"] == b["grille_noms"]
    # même MIDI au bit près
    assert a["sha256"] == b["sha256"]
    assert a["sha256"] == _sha256(a["chemin"])
    assert _sha256(a["chemin"]) == _sha256(b["chemin"])


def test_tension_monte_puis_resout():
    p = traducteur.traduire("tension qui monte puis se résout")
    assert p["tension_monte"] is True
    assert p["tension_resout"] is True
    # la grille s'achève sur la tonique (cadence) : dernier accord == premier accord
    assert p["grille_noms"][-1] == p["grille_noms"][0]


def test_piece_generee_jouable():
    res = traducteur.composer_depuis_intention(
        "mélancolique, lent, tension qui monte puis se résout", "jouable_test"
    )
    assert res["fautes_harmoniques"] == 0
    partition = regisseur.parse(res["chemin"])
    assert partition.source_format == "midi"
    assert partition.n_voices == 4
    assert partition.total_notes() > 0
    assert partition.duration_s > 0


# ───────────────────── NON-RÉGRESSION (vocabulaire enrichi) ────────────────────


def test_retro_compatibilite_sha_historique():
    """L'intention historique doit produire EXACTEMENT le même MIDI qu'avant."""
    try:
        r = traducteur.composer_depuis_intention(INTENTION_HISTORIQUE, "regcheck")
        assert r["grille_noms"] == ["Dm", "Dm", "Gm", "Bb", "Bb", "Bb", "A", "Dm"]
        assert r["tonalite"] == "ré mineur" and r["tempo"] == 60.0 and r["nb_mesures"] == 8
        assert r["sha256"] == SHA_HISTORIQUE
    finally:
        _nettoyer("regcheck")


# ──────────────────────────── MODES (gammes par formule) ───────────────────────

# (mode, intervalles depuis la tonique, couleur attendue (sous-chaîne))
_MODES = [
    ("dorien", [0, 2, 3, 5, 7, 9, 10], "sixte majeure"),
    ("phrygien", [0, 1, 3, 5, 7, 8, 10], "seconde mineure"),
    ("lydien", [0, 2, 4, 6, 7, 9, 11], "quarte augmentée"),
    ("mixolydien", [0, 2, 4, 5, 7, 9, 10], "septième mineure"),
]


@pytest.mark.parametrize("mode,intervalles,couleur", _MODES)
def test_mode_produit_la_bonne_gamme(mode, intervalles, couleur):
    p = traducteur.traduire(f"en {mode}")
    assert p["mode"] == mode
    # la gamme produite correspond à la formule d'intervalles depuis la tonique
    tonique = p["gamme"][0]
    attendu = [(tonique + i) % 12 for i in intervalles]
    assert p["gamme"] == attendu
    # la couleur du mode est affichée dans la traduction
    assert couleur in p["mode_couleur"]


@pytest.mark.parametrize("mode,intervalles,couleur", _MODES)
def test_mode_grille_harmoniquement_juste(mode, intervalles, couleur):
    """Chaque mode bâtit une grille jouable et SANS faute harmonique."""
    nom = f"mode_{mode}"
    try:
        r = traducteur.composer_depuis_intention(f"en {mode}", nom)
        assert r["fautes_harmoniques"] == 0
        # tous les accords de la grille n'utilisent que des notes de la gamme
        gamme = set(r["gamme"])
        for _nomacc, pcs in r["grille"]:
            assert set(pcs) <= gamme, f"accord hors gamme en {mode}"
    finally:
        _nettoyer(nom)


def test_mode_ionien_alias_majeur_et_eolien_alias_mineur():
    assert traducteur.traduire("en ionien")["mode"] == "majeur"
    assert traducteur.traduire("en éolien")["mode"] == "mineur"


def test_tonique_nommee_devant_le_mode():
    # « ré phrygien » : la note devant le mode fixe la tonique.
    p = traducteur.traduire("en ré phrygien")
    assert p["mode"] == "phrygien"
    assert p["gamme"][0] == 2  # ré


# ──────────────────────────── NOUVELLES HUMEURS ────────────────────────────────


def test_humeur_tendre_majeur_modere_lent_nuance_douce():
    p = traducteur.traduire("tendre")
    assert p["mode"] == "majeur"
    assert p["tempo"] == 76.0
    assert p["nuance"] == "douce"


def test_humeur_heroique_majeur_forte_ample():
    p = traducteur.traduire("héroïque")
    assert p["mode"] == "majeur"
    assert p["nuance"] == "forte"
    assert p["nb_mesures"] == traducteur.AMPLEUR_AMPLE_MESURES  # registre large


def test_humeur_solennel_mineur_lent_valeurs_longues():
    p = traducteur.traduire("solennel")
    assert p["mode"] == "mineur"
    assert p["tempo"] == 60.0
    assert p["valeurs"] == "longues"


def test_humeur_inquiet_grille_instable():
    p = traducteur.traduire("inquiet")
    assert p["mode"] == "mineur"
    assert p["instable"] is True
    # grille instable : la dominante revient souvent (≥ 1/3 des mesures)
    dominante = traducteur._vocabulaire("mineur", 2)[3][0]
    assert p["grille_noms"].count(dominante) >= p["nb_mesures"] // 3


# ──────────────────────────── FORMES TEMPORELLES ───────────────────────────────


def test_forme_suspension_sans_cadence_finale():
    p = traducteur.traduire("en suspension")
    assert p["formes"]["suspension"] is True
    # le dernier accord n'est PAS la tonique stable
    tonique = p["grille_noms"][0]
    assert p["grille_noms"][-1] != tonique


def test_forme_sans_resolution_equivaut_suspension():
    # « sans résolution » NE déclenche PAS une cadence (le mot résolution est
    # consommé par la forme), mais bien la suspension.
    p = traducteur.traduire("sans résolution")
    assert p["formes"]["suspension"] is True
    assert p["tension_resout"] is False


def test_forme_vagues_alternance():
    p = traducteur.traduire("par vagues")
    assert p["formes"]["vagues"] is True
    # alternance : au moins deux accords distincts se succèdent
    assert len(set(p["grille_noms"])) >= 2


def test_forme_crescendo_global_transmis():
    p = traducteur.traduire("commence doux puis explose")
    assert p["formes"]["crescendo_global"] is True
    # déclaré honnêtement comme transmis (exploitation partielle)
    textes = " ".join(c for _m, c in p["justifications"])
    assert "transmis" in textes


def test_demos_zero_faute():
    """Les 3 démos officielles : 0 faute harmonique."""
    demos = {
        "demo_a": "héroïque, ample, lumineux",
        "demo_b": "sombre et tendu en phrygien",
        "demo_c": "rêveur en lydien, en suspension",
    }
    try:
        for nom, intent in demos.items():
            r = traducteur.composer_depuis_intention(intent, nom)
            assert r["fautes_harmoniques"] == 0, f"{intent} -> faute"
    finally:
        _nettoyer(*demos.keys())


def test_determinisme_nouvelle_intention():
    intention = "sombre et tendu en phrygien"
    try:
        a = traducteur.composer_depuis_intention(intention, "det_phryg_a")
        b = traducteur.composer_depuis_intention(intention, "det_phryg_b")
        assert a["grille_noms"] == b["grille_noms"]
        assert a["sha256"] == b["sha256"]
        assert _sha256(a["chemin"]) == _sha256(b["chemin"])
    finally:
        _nettoyer("det_phryg_a", "det_phryg_b")
