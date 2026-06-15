"""test_ensembles.py — le compositeur compose pour DIFFÉRENTS ensembles, sans
jamais casser la rétro-compatibilité ni l'honnêteté harmonique.

Couvre : rétro-compat SHA256 (quatuor historique inchangé), chaque ensemble
(bon nombre de pupitres, bons programmes GM, 0 faute, déterminisme), et le
correcteur + le chef opérant sur un ensemble NON-quatuor (trio, bois).
"""

import sys
from pathlib import Path

import pretty_midi
import pytest

REPO_ROOT = Path(__file__).resolve().parent.parent
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from studio.skills import chef, compositeur, correcteur, traducteur

# ── Empreintes de référence capturées AVANT la généralisation (rétro-compat) ──
SHA_HISTORIQUE_INTENTION = (
    "426ae89c97e9fa533b84eb82afdb5d52306e05b594ec72237709fdd774a51078"
)
SHA_DEFAUT_COMPOSER = (
    "c7cb22f2a53151b9d94eb64f1f4f92a197dcf0b2116fb127a16b827cd22b1292"
)

# Programmes GM attendus par ensemble (ordre des pupitres).
PROGRAMMES_ATTENDUS = {
    "quatuor": [40, 40, 41, 42],
    "trio": [40, 41, 42],
    "quintette": [40, 40, 41, 42, 43],
    "piano": [0, 0, 0],
    "cordes_et_flute": [73, 40, 40, 41, 42],
    "bois": [73, 68, 71, 70],
}


# ───────────────────────────── RÉTRO-COMPATIBILITÉ ──────────────────────────
def test_retrocompat_defaut_composer(tmp_path):
    """compositeur.composer() par défaut (quatuor) => SHA256 historique inchangé."""
    c = compositeur.composer(sortie=tmp_path / "defaut.mid")
    assert c.sha256 == SHA_DEFAUT_COMPOSER, (
        f"SHA défaut changé : {c.sha256} != {SHA_DEFAUT_COMPOSER}"
    )
    assert c.ensemble_nom == "quatuor à cordes"
    assert c.voix == 4


def test_retrocompat_intention_historique(tmp_path):
    """L'intention historique produit EXACTEMENT le même MIDI (même SHA256)."""
    tc = traducteur.composer_depuis_intention(
        "mélancolique, lent, tension qui monte puis se résout",
        "_test_rc_hist",
    )
    try:
        assert tc["ensemble_nom"] == "quatuor à cordes"  # défaut conservé
        assert tc["sha256"] == SHA_HISTORIQUE_INTENTION, (
            f"SHA historique changé : {tc['sha256']} != {SHA_HISTORIQUE_INTENTION}"
        )
        assert tc["composition"].fautes_harmoniques == 0
    finally:
        Path(tc["chemin"]).unlink(missing_ok=True)


# ──────────────────────── CHAQUE ENSEMBLE : faits vérifiés ───────────────────
@pytest.mark.parametrize("cle", list(PROGRAMMES_ATTENDUS))
def test_ensemble_pupitres_programmes_et_0_faute(cle, tmp_path):
    ens = compositeur.ENSEMBLES[cle]
    out = tmp_path / f"{cle}.mid"
    comp = compositeur.composer(ensemble=ens, sortie=out)

    # Bon nombre de pupitres.
    assert comp.voix == len(ens.pupitres) == len(PROGRAMMES_ATTENDUS[cle])
    # 0 faute harmonique (vérif indépendante, relue du fichier réel).
    total, fautes, _ = compositeur.verifier_harmonie(out, compositeur.GRILLE_RE_MINEUR)
    assert fautes == 0 and comp.fautes_harmoniques == 0
    # Bons programmes GM, lus directement dans le MIDI écrit.
    pm = pretty_midi.PrettyMIDI(str(out))
    assert [inst.program for inst in pm.instruments] == PROGRAMMES_ATTENDUS[cle]
    # Un stem par pupitre (chaque instrument porte des notes).
    assert all(inst.notes for inst in pm.instruments)


@pytest.mark.parametrize("cle", list(PROGRAMMES_ATTENDUS))
def test_ensemble_determinisme(cle, tmp_path):
    ens = compositeur.ENSEMBLES[cle]
    a = compositeur.composer(ensemble=ens, sortie=tmp_path / f"{cle}_a.mid")
    b = compositeur.composer(ensemble=ens, sortie=tmp_path / f"{cle}_b.mid")
    assert a.sha256 == b.sha256, f"{cle} non déterministe"


# ──────────── CORRECTEUR + CHEF sur un ensemble NON-quatuor (trio, bois) ─────
@pytest.mark.parametrize("cle", ["trio", "bois"])
def test_correcteur_et_chef_ensemble_non_quatuor(cle, tmp_path):
    ens = compositeur.ENSEMBLES[cle]
    grille = compositeur.GRILLE_RE_MINEUR
    compose = tmp_path / f"{cle}.mid"
    comp = compositeur.composer(ensemble=ens, grille_accords=grille, sortie=compose)

    # Le correcteur itère sur les voix existantes : déjà juste, 0 faute après.
    corrige = tmp_path / f"{cle}_corrige.mid"
    corr = correcteur.corriger(compose, grille_accords=grille, sortie=corrige)
    assert corr["fautes_apres"] == 0
    assert corr["deja_juste"] is True

    # Le chef interprète les N voix sans rien casser : 0 hauteur changée.
    interprete = tmp_path / f"{cle}_interprete.mid"
    itp = chef.interpreter(corrige, grille_accords=grille, sortie=interprete)
    assert itp["n_pitch_changes"] == 0

    # Le nombre de voix est préservé de bout en bout = nb de pupitres.
    pm = pretty_midi.PrettyMIDI(str(interprete))
    assert len(pm.instruments) == len(ens.pupitres)
