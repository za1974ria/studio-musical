"""test_rythmes.py — SIGNATURES RYTHMIQUES (3/4, 6/8, 2/4) et RYTHMES VIVANTS.

Couvre :
  - RÉTRO-COMPAT : composer() défaut + intention historique -> SHA256 INCHANGÉS
    (le 4/4 ne bouge pas d'un octet).
  - 3/4 et 6/8 : TimeSignature réellement encodée, downbeats espacés du bon nombre
    de temps, 0 faute (vérif INDÉPENDANTE de verifier_harmonie), déterminisme.
  - rythme vivant (syncopé/balancé) : 0 faute, déterminisme, et notes différentes
    du rythme plat (preuve que ça change vraiment).
  - correcteur + chef OK sur une pièce 3/4 (0 faute après, 0 hauteur changée), la
    TimeSignature survivant aux relectures/réécritures.
"""

import bisect
import hashlib
from pathlib import Path

import pretty_midi
import pytest

from studio.skills import chef, compositeur, correcteur, traducteur

# Baselines historiques (mêmes valeurs que test_ensembles / test_traducteur).
SHA_DEFAUT_COMPOSER = "c7cb22f2a53151b9d94eb64f1f4f92a197dcf0b2116fb127a16b827cd22b1292"
SHA_HISTORIQUE_INTENTION = "426ae89c97e9fa533b84eb82afdb5d52306e05b594ec72237709fdd774a51078"


def _sha256(path) -> str:
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def _fautes_independantes(midi_path, grille, signature) -> int:
    """Vérif harmonique INDÉPENDANTE de compositeur.verifier_harmonie.

    Mécanisme distinct : on reconstruit les frontières de mesure à partir du tempo
    RÉEL encodé et du nombre de noires par mesure de la signature (num*4/den), puis
    on assigne chaque note par bisect avec tolérance. Compte les notes hors accord.
    """
    pm = pretty_midi.PrettyMIDI(str(midi_path))
    _, tempi = pm.get_tempo_changes()
    tempo_reel = float(tempi[0])
    beats_mesure = signature[0] * 4.0 / signature[1]
    mesure_s = beats_mesure * 60.0 / tempo_reel
    n_mes = len(pm.get_downbeats())
    frontieres = [m * mesure_s for m in range(n_mes + 2)]
    fautes = 0
    for inst in pm.instruments:
        for note in inst.notes:
            m = bisect.bisect_right(frontieres, note.start + 1e-3) - 1
            _, pcs = grille[m % len(grille)]
            if (note.pitch % 12) not in pcs:
                fautes += 1
    return fautes


def _downbeat_steps(midi_path) -> set:
    pm = pretty_midi.PrettyMIDI(str(midi_path))
    db = list(pm.get_downbeats())
    return {round(db[i + 1] - db[i], 4) for i in range(len(db) - 1)}


def _timesignature(midi_path):
    pm = pretty_midi.PrettyMIDI(str(midi_path))
    ts = pm.time_signature_changes[0]
    return (ts.numerator, ts.denominator)


# ─────────────────────────────── RÉTRO-COMPAT ──────────────────────────────────


def test_retrocompat_composer_defaut_sha(tmp_path):
    """composer() par défaut (4/4, rythme plat) -> SHA256 historique au bit près."""
    c = compositeur.composer(nb_mesures=8, sortie=tmp_path / "def.mid")
    assert c.signature == (4, 4) and c.rythme_vivant is None
    assert c.sha256 == SHA_DEFAUT_COMPOSER, (
        f"SHA défaut changé : {c.sha256} != {SHA_DEFAUT_COMPOSER}")


def test_retrocompat_signature_explicite_44(tmp_path):
    """Passer explicitement signature=(4,4), rythme=None == défaut implicite."""
    c = compositeur.composer(nb_mesures=8, signature=(4, 4), rythme=None,
                             sortie=tmp_path / "exp.mid")
    assert c.sha256 == SHA_DEFAUT_COMPOSER


def test_retrocompat_intention_historique(tmp_path):
    """Intention historique (sans signature/rythme) -> SHA256 inchangé."""
    r = traducteur.composer_depuis_intention(
        "mélancolique, lent, tension qui monte puis se résout", "rythme_hist")
    assert r["signature"] == (4, 4) and r["rythme"] is None
    assert r["sha256"] == SHA_HISTORIQUE_INTENTION, (
        f"SHA historique changé : {r['sha256']} != {SHA_HISTORIQUE_INTENTION}")


# ─────────────────────────────── 3/4 et 6/8 ────────────────────────────────────


@pytest.mark.parametrize("signature,beats", [((3, 4), 3.0), ((6, 8), 3.0), ((2, 4), 2.0)])
def test_signature_encodee_et_downbeats(tmp_path, signature, beats):
    """TimeSignature réellement encodée + downbeats espacés du bon nb de temps."""
    out = tmp_path / f"sig_{signature[0]}_{signature[1]}.mid"
    c = compositeur.composer(nb_mesures=6, tempo=120.0, signature=signature, sortie=out)
    assert c.signature == signature
    assert _timesignature(out) == signature, "TimeSignature non encodée dans le MIDI"
    # À 120 BPM, une noire = 0,5 s ; une mesure = beats * 0,5 s.
    attendu = round(beats * 0.5, 4)
    assert _downbeat_steps(out) == {attendu}, (
        f"downbeats incohérents pour {signature} : {_downbeat_steps(out)} != {attendu}")
    # 0 faute : déclaré par le module ET confirmé indépendamment.
    assert c.fautes_harmoniques == 0
    fautes = _fautes_independantes(out, compositeur.GRILLE_RE_MINEUR, signature)
    assert fautes == 0, f"{fautes} note(s) hors accord en {signature} (vérif indépendante)"


@pytest.mark.parametrize("signature", [(3, 4), (6, 8), (2, 4)])
def test_signature_determinisme(tmp_path, signature):
    a = compositeur.composer(nb_mesures=6, signature=signature, sortie=tmp_path / "a.mid")
    b = compositeur.composer(nb_mesures=6, signature=signature, sortie=tmp_path / "b.mid")
    assert a.sha256 == b.sha256, f"{signature} non déterministe"
    assert a.sha256 == _sha256(tmp_path / "a.mid")


def test_signature_non_supportee_refusee(tmp_path):
    with pytest.raises(ValueError):
        compositeur.composer(nb_mesures=2, signature=(5, 4), sortie=tmp_path / "x.mid")


# ───────────────────────────── RYTHMES VIVANTS ─────────────────────────────────


def _starts(midi_path):
    pm = pretty_midi.PrettyMIDI(str(midi_path))
    return sorted(round(n.start, 4) for inst in pm.instruments for n in inst.notes)


@pytest.mark.parametrize("style", ["syncopé", "balancé"])
def test_rythme_vivant_change_les_notes(tmp_path, style):
    """Un rythme vivant change RÉELLEMENT le nombre/positions de notes vs plat,
    tout en restant à 0 faute et déterministe."""
    plat = compositeur.composer(nb_mesures=6, signature=(4, 4), rythme=None,
                                sortie=tmp_path / "plat.mid")
    vivant = compositeur.composer(nb_mesures=6, signature=(4, 4), rythme=style,
                                  sortie=tmp_path / f"{style}.mid")
    assert vivant.rythme_vivant == style
    # Preuve : ça change vraiment (notes en plus / positions différentes).
    assert vivant.notes != plat.notes or _starts(tmp_path / f"{style}.mid") != _starts(tmp_path / "plat.mid")
    assert vivant.sha256 != plat.sha256
    # Toujours 0 faute (déclaré + indépendant).
    assert vivant.fautes_harmoniques == 0
    assert _fautes_independantes(tmp_path / f"{style}.mid", compositeur.GRILLE_RE_MINEUR, (4, 4)) == 0
    # Déterministe.
    again = compositeur.composer(nb_mesures=6, signature=(4, 4), rythme=style,
                                 sortie=tmp_path / f"{style}_2.mid")
    assert again.sha256 == vivant.sha256


def test_rythme_inconnu_refuse(tmp_path):
    with pytest.raises(ValueError):
        compositeur.composer(nb_mesures=2, rythme="zigzag", sortie=tmp_path / "x.mid")


# ──────────────────── CORRECTEUR + CHEF sur une pièce 3/4 ──────────────────────


def test_correcteur_et_chef_en_3_4(tmp_path):
    """La chaîne aval (correcteur, chef) reste correcte en 3/4 : 0 faute après
    correction, 0 hauteur changée par le chef, et la TimeSignature 3/4 survit."""
    grille = compositeur.GRILLE_RE_MINEUR
    src = tmp_path / "valse.mid"
    compositeur.composer(nb_mesures=6, tempo=120.0, signature=(3, 4),
                         grille_accords=grille, sortie=src)
    assert _timesignature(src) == (3, 4)

    # Correcteur : pièce déjà juste -> 0 correction, 0 faute après.
    corr = correcteur.corriger(src, grille_accords=grille, sortie=tmp_path / "valse_corr.mid")
    assert corr["deja_juste"] is True
    assert corr["fautes_apres"] == 0
    assert _timesignature(tmp_path / "valse_corr.mid") == (3, 4)

    # Chef : interprète sans changer aucune hauteur, downbeats 3 temps préservés.
    itp = chef.interpreter(tmp_path / "valse_corr.mid", grille_accords=grille,
                           sortie=tmp_path / "valse_itp.mid")
    assert itp["n_pitch_changes"] == 0
    assert _timesignature(tmp_path / "valse_itp.mid") == (3, 4)
    assert _downbeat_steps(tmp_path / "valse_itp.mid") == {round(3 * 0.5, 4)}
    # Vérif harmonique indépendante sur la pièce interprétée.
    assert _fautes_independantes(tmp_path / "valse_itp.mid", grille, (3, 4)) == 0


# ─────────────────────────── TRADUCTEUR (mots -> signature) ────────────────────


@pytest.mark.parametrize("texte,signature", [
    ("joyeuse valse lumineuse", (3, 4)),
    ("doux en à trois temps", (3, 4)),
    ("berceuse douce en 6/8", (6, 8)),
    ("rêveur barcarolle", (6, 8)),
    ("marche vive joyeuse", (2, 4)),
    ("mélancolique, lent", (4, 4)),
])
def test_traducteur_detecte_signature(texte, signature):
    p = traducteur.traduire(texte)
    assert p["signature"] == signature
    assert p["signature_str"] == f"{signature[0]}/{signature[1]}"


@pytest.mark.parametrize("texte,style", [
    ("mélancolique syncopé", "syncopé"),
    ("joyeux dansant", "balancé"),
    ("lumineux swing", "balancé"),
    ("triste lent", None),
])
def test_traducteur_detecte_rythme(texte, style):
    assert traducteur.traduire(texte)["rythme"] == style


def test_traducteur_valse_zero_faute(tmp_path):
    """Intention « valse » -> 3/4 réellement encodée, 0 faute via la chaîne."""
    r = traducteur.composer_depuis_intention("joyeuse valse lumineuse", "rythme_valse")
    assert r["signature"] == (3, 4)
    assert r["fautes_harmoniques"] == 0
    assert _timesignature(r["chemin"]) == (3, 4)
