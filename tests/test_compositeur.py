"""compositeur : harmonie juste (vérif indépendante), déterminisme SHA256,
et MIDI relisible par le régisseur (intégration jouer.py)."""

import bisect
import hashlib
from pathlib import Path

import pretty_midi
import pytest

from studio import regisseur
from studio.skills import compositeur


def _sha256(path) -> str:
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def _verif_independante(midi_path, grille) -> int:
    """Vérification harmonique indépendante du module compositeur.

    Mécanisme DISTINCT de verifier_harmonie() (qui s'appuie sur get_downbeats) :
    on reconstruit les frontières de mesure à partir du tempo RÉEL encodé dans le
    fichier (pas du tempo idéal demandé — il est arrondi en µs/noire à l'écriture,
    d'où une dérive si on prend la valeur idéale), puis on assigne chaque note par
    bisect avec tolérance. Compte les notes hors accord de leur mesure."""
    pm = pretty_midi.PrettyMIDI(str(midi_path))
    _, tempi = pm.get_tempo_changes()
    tempo_reel = float(tempi[0])
    mesure_s = compositeur.BEATS_PAR_MESURE * 60.0 / tempo_reel
    n_mes = len(pm.get_downbeats())
    frontieres = [m * mesure_s for m in range(n_mes + 1)]
    fautes = 0
    for inst in pm.instruments:
        for note in inst.notes:
            m = bisect.bisect_right(frontieres, note.start + 1e-3) - 1
            _, pcs = grille[m % len(grille)]
            if (note.pitch % 12) not in pcs:
                fautes += 1
    return fautes


def test_zero_faute_harmonique(tmp_path):
    out = tmp_path / "piece.mid"
    comp = compositeur.composer(nb_mesures=8, sortie=out)
    # Le module déclare 0 faute…
    assert comp.fautes_harmoniques == 0
    assert comp.voix == 4
    assert comp.notes > 0
    # …et une vérif indépendante le confirme sur le fichier réel.
    fautes = _verif_independante(out, compositeur.GRILLE_RE_MINEUR)
    assert fautes == 0, f"{fautes} note(s) hors accord détectée(s) indépendamment"


def test_determinisme_sha256(tmp_path):
    a = tmp_path / "a.mid"
    b = tmp_path / "b.mid"
    ca = compositeur.composer(nb_mesures=8, sortie=a)
    cb = compositeur.composer(nb_mesures=8, sortie=b)
    assert ca.sha256 == cb.sha256, "deux générations identiques -> SHA256 différents"
    assert ca.sha256 == _sha256(a)
    assert _sha256(a) == _sha256(b)


def test_graine_change_le_resultat(tmp_path):
    c0 = compositeur.composer(nb_mesures=8, graine_algorithme=0, sortie=tmp_path / "g0.mid")
    c3 = compositeur.composer(nb_mesures=8, graine_algorithme=3, sortie=tmp_path / "g3.mid")
    assert c0.sha256 != c3.sha256, "une graine différente doit changer le MIDI"


def test_lisible_par_regisseur(tmp_path):
    out = tmp_path / "piece.mid"
    compositeur.composer(nb_mesures=8, sortie=out)
    partition = regisseur.parse(out)
    assert partition.source_format == "midi"
    assert partition.n_voices == 4
    assert partition.total_notes() > 0
    assert partition.duration_s > 0
    # Quatuor à cordes : programmes GM 40/41/42 présents.
    programmes = {v.program for v in partition.voices}
    assert {compositeur.GM_VIOLON, compositeur.GM_ALTO, compositeur.GM_VIOLONCELLE} <= programmes


def test_grille_incoherente_refusee(tmp_path):
    # Fondamentale "C" absente de l'accord -> refus net (honnêteté).
    grille_fausse = [("C", frozenset({2, 5, 9}))]
    with pytest.raises(ValueError):
        compositeur.composer(grille_accords=grille_fausse, nb_mesures=2, sortie=tmp_path / "x.mid")
