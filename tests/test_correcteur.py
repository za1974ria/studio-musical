"""correcteur : filet de sécurité harmonique.

Fabrique un MIDI avec des fautes DÉLIBÉRÉES sur une grille connue, corrige, et
vérifie INDÉPENDAMMENT 0 faute + corrections rapportées = fautes injectées.
Couvre aussi : pièce déjà juste -> 0 correction, déterminisme SHA256, fichier
d'origine intact, corrigé jouable par le régisseur.
"""

import bisect
import hashlib
from pathlib import Path

import pretty_midi
import pytest

from studio import regisseur
from studio.skills import compositeur, correcteur


def _sha256(path) -> str:
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def _verif_independante(midi_path, grille) -> int:
    """Vérif harmonique indépendante (reconstruit les frontières via le tempo réel)."""
    pm = pretty_midi.PrettyMIDI(str(midi_path))
    _, tempi = pm.get_tempo_changes()
    mesure_s = compositeur.BEATS_PAR_MESURE * 60.0 / float(tempi[0])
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


def _fabriquer_faux(tmp_path, n_fautes=4):
    """Pièce juste du compositeur + n fautes délibérées hors accord. Retourne
    (chemin_faux, grille, liste des fautes injectées)."""
    propre = tmp_path / "propre.mid"
    compositeur.composer(nb_mesures=8, sortie=propre)
    grille = compositeur.GRILLE_RE_MINEUR

    pm = pretty_midi.PrettyMIDI(str(propre))
    downbeats = list(pm.get_downbeats())
    injectees = []
    # On répartit les fautes sur des mesures DISTINCTES : Violon I joue 4 noires
    # par mesure, donc la note d'indice m*4 ouvre la mesure m.
    cibles = [pm.instruments[0].notes[m * compositeur.BEATS_PAR_MESURE]
              for m in range(n_fautes)]
    for note in cibles:
        m = compositeur._index_mesure(note.start, downbeats)
        _, pcs = compositeur._accord_de_mesure(grille, m)
        # cherche une pitch-class absente de l'accord, proche de la note
        for delta in (1, -1, 2, -2):
            cand = note.pitch + delta
            if (cand % 12) not in pcs and 0 <= cand <= 127:
                injectees.append((m, note.pitch, cand))
                note.pitch = cand
                break
    faux = tmp_path / "faux.mid"
    pm.write(str(faux))
    return faux, grille, injectees


def test_fautes_injectees_toutes_corrigees(tmp_path):
    faux, grille, injectees = _fabriquer_faux(tmp_path, n_fautes=4)
    assert len(injectees) == 4
    # le fichier fauté contient bien des fautes
    assert _verif_independante(faux, grille) == 4

    res = correcteur.corriger(faux, grille_accords=grille, sortie=tmp_path / "corrige.mid")
    assert res["source_grille"] == "fournie"
    assert res["n_corrigees"] == 4
    # vérif INDÉPENDANTE : 0 faute après correction
    assert _verif_independante(res["chemin_corrige"], grille) == 0
    assert res["fautes_apres"] == 0
    # chaque correction rapporte mesure, voix, avant/après, accord
    for c in res["corrections"]:
        assert "mesure" in c and c["voix"] and c["accord"]
        assert c["pitch_avant"] != c["pitch_apres"]
    # les mesures corrigées correspondent aux mesures fautées injectées
    mesures_injectees = sorted(m for m, _, _ in injectees)
    mesures_corrigees = sorted(c["mesure"] for c in res["corrections"])
    assert mesures_corrigees == mesures_injectees


def test_grille_deduite_corrige_aussi(tmp_path):
    faux, grille, _ = _fabriquer_faux(tmp_path, n_fautes=3)
    # sans grille fournie -> déduction, et correction quand même
    res = correcteur.corriger(faux, sortie=tmp_path / "corrige_deduit.mid")
    assert res["source_grille"] == "déduite"
    assert len(res["grille_noms"]) == 8
    # vérifié contre la grille déduite ET contre la vraie grille
    assert res["fautes_apres"] == 0
    assert _verif_independante(res["chemin_corrige"], grille) == 0


def test_piece_deja_juste_zero_correction(tmp_path):
    propre = tmp_path / "propre.mid"
    compositeur.composer(nb_mesures=8, sortie=propre)
    res = correcteur.corriger(
        propre, grille_accords=compositeur.GRILLE_RE_MINEUR, sortie=tmp_path / "out.mid"
    )
    assert res["n_corrigees"] == 0
    assert res["deja_juste"] is True


def test_determinisme_sha256(tmp_path):
    faux, grille, _ = _fabriquer_faux(tmp_path, n_fautes=4)
    a = correcteur.corriger(faux, grille_accords=grille, sortie=tmp_path / "a.mid")
    b = correcteur.corriger(faux, grille_accords=grille, sortie=tmp_path / "b.mid")
    assert a["sha256_corrige"] == b["sha256_corrige"]
    assert _sha256(a["chemin_corrige"]) == _sha256(b["chemin_corrige"])


def test_fichier_origine_inchange(tmp_path):
    faux, grille, _ = _fabriquer_faux(tmp_path, n_fautes=4)
    avant = _sha256(faux)
    correcteur.corriger(faux, grille_accords=grille, sortie=tmp_path / "out.mid")
    assert _sha256(faux) == avant, "le fichier d'origine ne doit JAMAIS être modifié"


def test_corrige_jouable_par_regisseur(tmp_path):
    faux, grille, _ = _fabriquer_faux(tmp_path, n_fautes=4)
    res = correcteur.corriger(faux, grille_accords=grille, sortie=tmp_path / "out.mid")
    partition = regisseur.parse(res["chemin_corrige"])
    assert partition.source_format == "midi"
    assert partition.n_voices == 4
    assert partition.total_notes() > 0
    assert partition.duration_s > 0
