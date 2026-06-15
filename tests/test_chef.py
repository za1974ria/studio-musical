"""chef : interprétation déterministe et vivante (vélocité + durée SEULEMENT).

Garantit que l'interprétation ne change AUCUNE hauteur, que les nuances suivent
la tension harmonique, que l'articulation dérive de la durée notée, le tout
déterministe au SHA256, l'original intact, et le résultat jouable.
"""

import hashlib
from pathlib import Path

import pretty_midi
import pytest

from studio import regisseur
from studio.skills import chef, compositeur


def _sha256(path) -> str:
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def _pitches(path):
    pm = pretty_midi.PrettyMIDI(str(path))
    return [n.pitch for inst in pm.instruments for n in inst.notes]


def _piece_juste(tmp_path):
    out = tmp_path / "piece.mid"
    compositeur.composer(nb_mesures=8, sortie=out)
    return out, compositeur.GRILLE_RE_MINEUR


def test_aucune_hauteur_changee(tmp_path):
    src, grille = _piece_juste(tmp_path)
    avant = _pitches(src)
    res = chef.interpreter(src, grille_accords=grille, sortie=tmp_path / "i.mid")
    apres = _pitches(res["chemin_interprete"])
    assert res["n_pitch_changes"] == 0
    assert avant == apres, "l'interprétation ne doit toucher QUE vélocité et durée"


def test_nuances_suivent_la_tension(tmp_path):
    src, grille = _piece_juste(tmp_path)
    res = chef.interpreter(src, grille_accords=grille, sortie=tmp_path / "i.mid")
    plan = res["plan_nuances"]
    # grille Dm Gm A Dm Bb Gm A Dm : mesure 0 = tonique (Dm), mesure 2 = dominante (A)
    tonique_depart = plan[0]
    dominante = plan[2]
    assert tonique_depart["fonction"].startswith("tonique")
    assert dominante["fonction"].startswith("dominante")
    # la vélocité de la dominante dépasse celle de la tonique de départ
    assert dominante["velocite_base"] > tonique_depart["velocite_base"]
    # les vélocités interprétées vivent davantage que l'origine (compositeur plat)
    assert res["velocites_interprete"]["max"] > res["velocites_interprete"]["min"]


def test_articulation_longue_plus_legato_que_courte(tmp_path):
    src, grille = _piece_juste(tmp_path)
    res = chef.interpreter(src, grille_accords=grille, sortie=tmp_path / "i.mid")
    # Le quatuor a des rondes (violoncelle, longues -> legato) et des noires
    # (violons, courtes -> détaché) : les deux familles sont présentes.
    assert res["articulations"]["legato"] > 0
    assert res["articulations"]["detache"] > 0

    # Vérification fine sur le fichier : ratio durée jouée / durée notée.
    pm_src = pretty_midi.PrettyMIDI(str(src))
    pm_int = pretty_midi.PrettyMIDI(str(res["chemin_interprete"]))
    seuil = res["articulations"]["seuil_s"]
    ratios_longues, ratios_courtes = [], []
    for is_, ii in zip(pm_src.instruments, pm_int.instruments):
        for ns, ni in zip(is_.notes, ii.notes):
            duree_notee = ns.end - ns.start
            ratio = (ni.end - ni.start) / duree_notee
            if duree_notee >= seuil - 1e-9:
                ratios_longues.append(ratio)
            else:
                ratios_courtes.append(ratio)
    # une note longue est jouée plus liée (ratio plus haut) qu'une note courte
    assert min(ratios_longues) > max(ratios_courtes)


def test_determinisme_sha256(tmp_path):
    src, grille = _piece_juste(tmp_path)
    a = chef.interpreter(src, grille_accords=grille, sortie=tmp_path / "a.mid")
    b = chef.interpreter(src, grille_accords=grille, sortie=tmp_path / "b.mid")
    assert a["sha256_interprete"] == b["sha256_interprete"]
    assert _sha256(a["chemin_interprete"]) == _sha256(b["chemin_interprete"])


def test_fichier_origine_inchange(tmp_path):
    src, grille = _piece_juste(tmp_path)
    avant = _sha256(src)
    chef.interpreter(src, grille_accords=grille, sortie=tmp_path / "i.mid")
    assert _sha256(src) == avant, "le fichier d'origine ne doit JAMAIS être modifié"


def test_interprete_jouable_par_regisseur(tmp_path):
    src, grille = _piece_juste(tmp_path)
    res = chef.interpreter(src, grille_accords=grille, sortie=tmp_path / "i.mid")
    partition = regisseur.parse(res["chemin_interprete"])
    assert partition.source_format == "midi"
    assert partition.n_voices == 4
    assert partition.total_notes() > 0
    assert partition.duration_s > 0
