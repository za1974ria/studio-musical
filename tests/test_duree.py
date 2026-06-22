"""test_duree.py — DURÉE CIBLE : extraction depuis l'intention + conversion en mesures.

Referme le trou de couverture sur le chemin durée ajouté au traducteur :
  - `extraire_duree_cible` : tous les formats acceptés, refus des faux positifs
    (« mineur », « diminué », texte sans durée) et clamp de sécurité 10..600 s.
  - intégration `traduire` : une durée nommée PRIME sur l'ampleur et produit un
    nombre de mesures cohérent avec la cible AU TEMPO/SIGNATURE réellement choisis.
    On vérifie le CALCUL (rapide, aucun rendu audio), pas le WAV.
"""

import pytest

from studio.skills import compositeur as c
from studio.skills import traducteur as t


# ───────────────────────── extraire_duree_cible — formats ─────────────────────
@pytest.mark.parametrize("texte, attendu", [
    ("3 min", 180),
    ("3min", 180),
    ("3 minutes", 180),
    ("2 min 30", 150),
    ("2min30", 150),
    ("90 sec", 90),
    ("90 secondes", 90),
    ("90s", 90),
    ("une minute", 60),
    ("deux minutes", 120),
    ("dix secondes", 10),          # borne basse incluse
    ("600 secondes", 600),         # borne haute incluse
    ("compose une piece de 3 minutes pleine de joie", 180),
    ("MORCEAU DE 2 MINUTES", 120),  # insensible à la casse
])
def test_extraction_formats_valides(texte, attendu):
    assert t.extraire_duree_cible(texte) == attendu


# ───────────────────────── extraire_duree_cible — None ────────────────────────
@pytest.mark.parametrize("texte", [
    "do mineur",                 # « min » dans « mineur » : pas une durée
    "une melodie diminuee",      # « min » dans « diminuee »
    "un mineur triste",          # « un » est un nombre, mais « mineur » reste exclu
    "une belle melodie joyeuse",  # aucune unité de durée
    "",                          # vide
    "joue trois sons",           # « s » dans « sons » : pas une durée
])
def test_aucune_duree_renvoie_none(texte):
    assert t.extraire_duree_cible(texte) is None


# ───────────────────────── extraire_duree_cible — clamp ───────────────────────
@pytest.mark.parametrize("texte", [
    "5s",            # < 10 s
    "9 secondes",    # < 10 s
    "999 secondes",  # > 600 s
    "601 secondes",  # juste au-dessus de la borne
    "11 minutes",    # 660 s > 600 s
])
def test_clamp_hors_bornes_renvoie_none(texte):
    assert t.extraire_duree_cible(texte) is None


def test_borne_basse_et_haute_incluses():
    assert t.extraire_duree_cible("10 secondes") == 10
    assert t.extraire_duree_cible("10 minutes") == 600


# ───────────────────────── intégration traduire ──────────────────────────────
def test_duree_prime_sur_ampleur_et_calcul_coherent():
    """« 3 minutes » -> nb_mesures cohérent avec ~180 s au tempo/signature réels."""
    r = t.traduire("une musique joyeuse de 3 minutes")
    spb = 60.0 / r["tempo"]
    beats = c._beats_mesure(r["signature"])
    attendu = max(2, round(180 / (beats * spb)))
    # Le calcul doit être EXACT (même formule des deux côtés), tolérance ±1 mesure.
    assert abs(r["nb_mesures"] - attendu) <= 1
    # La durée musicale reconstruite tombe à ~180 s (hors traîne de reverb).
    duree_musicale = r["nb_mesures"] * beats * spb
    assert abs(duree_musicale - 180) <= beats * spb  # < 1 mesure d'écart


def test_duree_prime_meme_avec_mot_ampleur():
    """Une durée nommée l'emporte sur un mot d'ampleur (« ample ») présent."""
    r = t.traduire("une musique ample et joyeuse de 3 minutes")
    # AMPLEUR_AMPLE_MESURES (16) serait choisi sans durée ; la durée impose bien plus.
    assert r["nb_mesures"] > t.AMPLEUR_AMPLE_MESURES


def test_mots_duree_reconnus_pas_ignores():
    """Les mots de durée ne doivent pas atterrir dans mots_ignores (honnêteté)."""
    r = t.traduire("une musique joyeuse de 3 minutes")
    assert "minutes" not in r["mots_ignores"]
    # Une justification de durée est tracée.
    assert any("durée demandée" in raison for _, raison in r["justifications"])


def test_sans_duree_comportement_ampleur_inchange():
    """Aucune durée -> on retombe EXACTEMENT sur les paliers d'ampleur historiques."""
    assert t.traduire("une musique joyeuse")["nb_mesures"] == t.AMPLEUR_DEFAUT_MESURES
    assert t.traduire("une musique ample et joyeuse")["nb_mesures"] == t.AMPLEUR_AMPLE_MESURES
    assert t.traduire("une musique intime")["nb_mesures"] == t.AMPLEUR_INTIME_MESURES


def test_duree_respecte_tempo_rapide():
    """À tempo rapide, la même durée cible -> plus de mesures (mesures plus courtes)."""
    lent = t.traduire("lent pendant 2 minutes")
    rapide = t.traduire("rapide pendant 2 minutes")
    assert rapide["nb_mesures"] > lent["nb_mesures"]
    for r in (lent, rapide):
        spb = 60.0 / r["tempo"]
        beats = c._beats_mesure(r["signature"])
        assert abs(r["nb_mesures"] * beats * spb - 120) <= beats * spb
