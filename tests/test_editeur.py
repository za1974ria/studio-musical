"""test_editeur.py — mini-éditeur clavier (Brique 1), 100 % honnête.

Vérifie :
  - le builder MIDI monophonique produit un flux music21 correct (bon nombre de
    notes, toutes des noires, une seule voix) + un MIDI relisible ;
  - une note invalide ("H9", "C") est REJETÉE en 422, sans aucune compo créée ;
  - end-to-end : POST /api/editeur/composer avec 4 notes -> un .wav RÉEL dans
    output/ (existence + taille > 0) ;
  - la page /editeur est protégée par le MÊME HTTP Basic que le reste.
"""

import sys
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

REPO_ROOT = Path(__file__).resolve().parent.parent
WEB_DIR = REPO_ROOT / "web"
for p in (str(REPO_ROOT), str(WEB_DIR)):
    if p not in sys.path:
        sys.path.insert(0, p)

import app as webapp  # noqa: E402  (web/app.py)

OUTPUT = REPO_ROOT / "output"
INPUT = REPO_ROOT / "input"
AUTH = (webapp.USERNAME, webapp.MOT_DE_PASSE)


@pytest.fixture(scope="module")
def client() -> TestClient:
    return TestClient(webapp.app)


# ─────────────────────────── BUILDER MIDI MONOPHONIQUE ───────────────────────
def test_builder_flux_monophonique_correct(tmp_path):
    """4 notes -> 4 notes dans le MIDI, toutes des noires, une seule voix."""
    from music21 import converter

    notes = ["C4", "E4", "G4", "Bb4"]
    dest = tmp_path / "essai.mid"
    n = webapp._construire_midi_monophonique(notes, dest)
    assert n == len(notes)
    assert dest.exists() and dest.stat().st_size > 0

    relu = converter.parse(str(dest))
    notes_relues = list(relu.recurse().notes)
    # Bon nombre de notes, et AUCUN accord (monophonie stricte).
    assert len(notes_relues) == len(notes)
    assert all(nn.isNote and not nn.isChord for nn in notes_relues)
    # Toutes des noires (quarterLength == 1.0).
    assert all(abs(nn.quarterLength - 1.0) < 1e-6 for nn in notes_relues)
    # Hauteurs exactes (b -> bémol music21), aucune inventée ni déplacée.
    assert [nn.nameWithOctave for nn in notes_relues] == ["C4", "E4", "G4", "B-4"]


# ─────────────────────────── VALIDATION DES NOTES ────────────────────────────
def test_note_invalide_rejetee_422_aucune_compo(client):
    """"H9" et "C" (sans octave) -> 422 + liste des refusées, RIEN n'est produit."""
    nom = "test_editeur_invalide_xyz"
    wav = OUTPUT / f"{nom}_master.wav"
    midi = INPUT / f"{nom}.mid"
    for f in (wav, midi):
        if f.exists():
            f.unlink()

    r = client.post("/api/editeur/composer", auth=AUTH,
                    json={"notes": ["C4", "H9", "C", "G4"], "nom": nom})
    assert r.status_code == 422, r.text
    detail = r.json()["detail"]
    assert set(detail["notes_refusees"]) == {"H9", "C"}

    # AUCUNE compo lancée : ni MIDI ni WAV créés.
    assert not wav.exists(), "aucun WAV ne doit être produit pour une note invalide"
    assert not midi.exists(), "aucun MIDI ne doit être produit pour une note invalide"


def test_melodie_vide_rejetee_422(client):
    r = client.post("/api/editeur/composer", auth=AUTH,
                    json={"notes": [], "nom": "test_editeur_vide"})
    assert r.status_code == 422


# ─────────────────────────────── SÉCURITÉ ────────────────────────────────────
def test_editeur_page_sans_auth_401(client):
    assert client.get("/editeur").status_code == 401


def test_editeur_page_avec_auth_200(client):
    r = client.get("/editeur", auth=AUTH)
    assert r.status_code == 200
    assert "ÉDITEUR" in r.text
    assert "/static/lib/vexflow/vexflow.js" in r.text  # VexFlow self-hosté


def test_editeur_nom_traversee_rejete(client):
    r = client.post("/api/editeur/composer", auth=AUTH,
                    json={"notes": ["C4"], "nom": "../evil"})
    assert r.status_code == 400


# ───────────────────────────── END-TO-END RÉEL ───────────────────────────────
def test_editeur_composer_cree_wav_reel(client):
    """4 notes -> un .wav RÉEL dans output/ (existence + taille > 0)."""
    nom = "test_editeur_e2e"
    # Nettoyage des artefacts d'un run précédent : prouve une création réelle.
    for suf in ("_master.wav", "_interprete_master.wav", "_corrige_master.wav"):
        f = OUTPUT / f"{nom}{suf}"
        if f.exists():
            f.unlink()

    r = client.post("/api/editeur/composer", auth=AUTH,
                    json={"notes": ["C4", "E4", "G4", "C5"], "nom": nom})
    assert r.status_code == 200, r.text
    data = r.json()
    assert data["n_notes"] == 4
    assert data["master_nom"] == nom

    wav = OUTPUT / f"{nom}_master.wav"
    assert wav.exists() and wav.stat().st_size > 0, "le WAV brut doit exister sur disque"

    # L'audio se sert réellement via la route existante.
    ra = client.get(f"/api/audio/{nom}", auth=AUTH)
    assert ra.status_code == 200 and ra.headers["content-type"] == "audio/wav"


# ═══════════════════════ BRIQUE 2 — DURÉES VARIÉES + SILENCES ════════════════
def test_builder_rythme_quarterlengths_exacts(tmp_path):
    """[ronde, blanche, noire, croche, double] -> quarterLengths [4,2,1,0.5,0.25]."""
    from music21 import converter

    elements = [
        {"note": "C4", "duree": "ronde"},
        {"note": "D4", "duree": "blanche"},
        {"note": "E4", "duree": "noire"},
        {"note": "F4", "duree": "croche"},
        {"note": "G4", "duree": "double"},
    ]
    dest = tmp_path / "rythme.mid"
    n = webapp._construire_midi_rythme(elements, dest)
    assert n == 5
    relu = converter.parse(str(dest))
    # Préfixe = nos 5 événements ; un éventuel silence de fin de mesure incomplète
    # est un artefact de NOTATION (music21 complète la dernière mesure), pas nos données.
    evenements = list(relu.recurse().notesAndRests)[:5]
    assert [float(e.quarterLength) for e in evenements] == [4.0, 2.0, 1.0, 0.5, 0.25]
    assert [e.nameWithOctave for e in evenements] == ["C4", "D4", "E4", "F4", "G4"]


def test_builder_silence_produit_un_rest(tmp_path):
    """Un "rest" produit bien un Rest dans le flux (pas une note)."""
    from music21 import converter

    elements = [
        {"note": "C4", "duree": "noire"},
        {"note": "rest", "duree": "noire"},
        {"note": "E4", "duree": "noire"},
    ]
    dest = tmp_path / "silence.mid"
    webapp._construire_midi_rythme(elements, dest)
    # Nos 3 événements (le bourrage éventuel de fin de mesure est ignoré).
    evenements = list(converter.parse(str(dest)).recurse().notesAndRests)[:3]
    assert [e.isRest for e in evenements] == [False, True, False]


def test_builder_duree_pointee(tmp_path):
    """"noire." -> 1.5 quarterLength (pointée)."""
    from music21 import converter

    dest = tmp_path / "pointee.mid"
    webapp._construire_midi_rythme([{"note": "C4", "duree": "noire."}], dest)
    e = list(converter.parse(str(dest)).recurse().notesAndRests)[0]
    assert float(e.quarterLength) == 1.5


def test_retrocompat_brique1_ancien_format(client):
    """Ancien format (liste de chaînes) -> toujours 200, toutes des noires."""
    nom = "test_editeur_retrocompat"
    for suf in ("_master.wav", "_interprete_master.wav", "_corrige_master.wav"):
        f = OUTPUT / f"{nom}{suf}"
        if f.exists():
            f.unlink()

    r = client.post("/api/editeur/composer", auth=AUTH,
                    json={"notes": ["C4", "E4"], "nom": nom})
    assert r.status_code == 200, r.text
    data = r.json()
    assert data["format"] == "brique1"
    assert data["n_notes"] == 2
    # Le MIDI produit ne contient que des noires.
    from music21 import converter
    midi = INPUT / f"{nom}.mid"
    qls = [float(e.quarterLength) for e in converter.parse(str(midi)).recurse().notes]
    assert qls == [1.0, 1.0]
    wav = OUTPUT / f"{nom}_master.wav"
    assert wav.exists() and wav.stat().st_size > 0


def test_duree_inexistante_rejetee_422(client):
    """Durée "triple" hors vocabulaire -> 422, aucune compo créée."""
    nom = "test_editeur_duree_ko"
    wav = OUTPUT / f"{nom}_master.wav"
    midi = INPUT / f"{nom}.mid"
    for f in (wav, midi):
        if f.exists():
            f.unlink()

    r = client.post("/api/editeur/composer", auth=AUTH,
                    json={"notes": [{"note": "C4", "duree": "triple"}], "nom": nom})
    assert r.status_code == 422, r.text
    refuses = r.json()["detail"]["elements_refuses"]
    assert refuses == [{"note": "C4", "duree": "triple"}]
    assert not wav.exists() and not midi.exists()


def test_note_invalide_format_objet_rejetee_422(client):
    """Note "H9" en format objet -> 422, aucune compo."""
    nom = "test_editeur_obj_noteko"
    midi = INPUT / f"{nom}.mid"
    if midi.exists():
        midi.unlink()
    r = client.post("/api/editeur/composer", auth=AUTH,
                    json={"notes": [{"note": "H9", "duree": "noire"}], "nom": nom})
    assert r.status_code == 422, r.text
    assert {"note": "H9", "duree": "noire"} in r.json()["detail"]["elements_refuses"]
    assert not midi.exists()


def test_e2e_melodie_rythmee_wav_reel(client):
    """POST mélodie rythmée (4 éléments mélangés, dont silence) -> .wav réel > 0."""
    nom = "test_editeur_rythme_e2e"
    for suf in ("_master.wav", "_interprete_master.wav", "_corrige_master.wav"):
        f = OUTPUT / f"{nom}{suf}"
        if f.exists():
            f.unlink()

    r = client.post("/api/editeur/composer", auth=AUTH, json={
        "nom": nom,
        "notes": [
            {"note": "C4", "duree": "blanche"},
            {"note": "rest", "duree": "noire"},
            {"note": "E4", "duree": "croche."},
            {"note": "G4", "duree": "double"},
        ],
    })
    assert r.status_code == 200, r.text
    data = r.json()
    assert data["format"] == "brique2"
    assert data["n_notes"] == 4
    assert data["master_nom"] == nom

    wav = OUTPUT / f"{nom}_master.wav"
    assert wav.exists() and wav.stat().st_size > 0, "le WAV rythmé doit exister sur disque"
    ra = client.get(f"/api/audio/{nom}", auth=AUTH)
    assert ra.status_code == 200 and ra.headers["content-type"] == "audio/wav"


# ═══════════════════════ BRIQUE 3 — POLYPHONIE (2 à 4 voix) ═══════════════════
def test_builder_polyphonique_deux_parts(tmp_path):
    """2 voix [[C4,E4],[G3,C4]] -> MIDI à 2 Parts, 2 notes chacune, hauteurs exactes."""
    from music21 import converter

    voix = [
        webapp._valider_et_normaliser_elements(["C4", "E4"]),
        webapp._valider_et_normaliser_elements(["G3", "C4"]),
    ]
    dest = tmp_path / "poly.mid"
    infos = webapp._construire_midi_polyphonique(voix, dest)
    assert infos == {"n_voix": 2, "elements_par_voix": [2, 2]}
    assert dest.exists() and dest.stat().st_size > 0

    score = converter.parse(str(dest))
    parts = list(score.parts)
    assert len(parts) == 2, "un MIDI à 2 Parts (une par voix)"
    notes_v1 = [n.nameWithOctave for n in parts[0].recurse().notes]
    notes_v2 = [n.nameWithOctave for n in parts[1].recurse().notes]
    assert notes_v1 == ["C4", "E4"]
    assert notes_v2 == ["G3", "C4"]


def test_builder_polyphonique_voix_brique2_durees(tmp_path):
    """Une voix peut être au format Brique 2 (durées variées + silence)."""
    from music21 import converter

    voix = [
        webapp._valider_et_normaliser_elements([
            {"note": "C4", "duree": "blanche"},
            {"note": "rest", "duree": "noire"},
        ]),
        webapp._valider_et_normaliser_elements(["G3", "C4"]),
    ]
    dest = tmp_path / "poly2.mid"
    infos = webapp._construire_midi_polyphonique(voix, dest)
    assert infos["n_voix"] == 2 and infos["elements_par_voix"] == [2, 2]
    parts = list(converter.parse(str(dest)).parts)
    assert len(parts) == 2
    # Voix 1 : blanche (2.0) puis un silence (rest).
    ev1 = list(parts[0].recurse().notesAndRests)[:2]
    assert float(ev1[0].quarterLength) == 2.0 and not ev1[0].isRest
    assert ev1[1].isRest


def test_polyphonie_une_seule_voix_422(client):
    """Format multi avec UNE seule voix -> 422 (utiliser `notes`)."""
    r = client.post("/api/editeur/composer", auth=AUTH,
                    json={"voix": [["C4", "E4"]], "nom": "test_poly_1voix"})
    assert r.status_code == 422, r.text
    assert "2" in str(r.json()["detail"]) and "4" in str(r.json()["detail"])


def test_polyphonie_cinq_voix_422(client):
    """5 voix -> 422 (max 4)."""
    cinq = [["C4"], ["E4"], ["G4"], ["B4"], ["D5"]]
    r = client.post("/api/editeur/composer", auth=AUTH,
                    json={"voix": cinq, "nom": "test_poly_5voix"})
    assert r.status_code == 422, r.text


def test_polyphonie_voix_vide_422(client):
    """Une voix vide -> 422 en précisant QUELLE voix (2e ici)."""
    r = client.post("/api/editeur/composer", auth=AUTH,
                    json={"voix": [["C4", "E4"], []], "nom": "test_poly_vide"})
    assert r.status_code == 422, r.text
    detail = r.json()["detail"]
    assert detail["voix"] == 2  # 1-indexée


def test_polyphonie_element_invalide_indique_la_voix_422(client):
    """Un élément invalide dans la voix 2 -> 422 + numéro de voix + détail Brique 2."""
    nom = "test_poly_invalide"
    wav = OUTPUT / f"{nom}_master.wav"
    midi = INPUT / f"{nom}.mid"
    for f in (wav, midi):
        if f.exists():
            f.unlink()

    r = client.post("/api/editeur/composer", auth=AUTH, json={
        "voix": [["C4", "E4"], ["G3", "H9"]],  # "H9" invalide dans la voix 2
        "nom": nom,
    })
    assert r.status_code == 422, r.text
    detail = r.json()["detail"]
    assert detail["voix"] == 2
    # Le détail Brique 2 EXACT (note refusée) est remonté tel quel.
    assert detail["detail"]["notes_refusees"] == ["H9"]
    # AUCUNE compo lancée.
    assert not wav.exists() and not midi.exists()


def test_polyphonie_notes_et_voix_exclusifs_422(client):
    """Fournir `notes` ET `voix` -> 422 (jamais deviné)."""
    r = client.post("/api/editeur/composer", auth=AUTH, json={
        "notes": ["C4"], "voix": [["C4"], ["E4"]], "nom": "test_poly_exclu",
    })
    assert r.status_code == 422, r.text


def test_retrocompat_brique1_et_2_restent_une_voix(client):
    """Les formats Brique 1 ET Brique 2 (`notes`) restent acceptés = 1 voix."""
    # Brique 1 (chaînes).
    r1 = client.post("/api/editeur/composer", auth=AUTH,
                     json={"notes": ["C4", "E4"], "nom": "test_retro_b1"})
    assert r1.status_code == 200, r1.text
    assert r1.json()["format"] == "brique1"
    assert "n_voix" not in r1.json()  # mono : pas de champ polyphonie

    # Brique 2 (objets).
    r2 = client.post("/api/editeur/composer", auth=AUTH, json={
        "notes": [{"note": "C4", "duree": "blanche"}], "nom": "test_retro_b2"})
    assert r2.status_code == 200, r2.text
    assert r2.json()["format"] == "brique2"
    assert "n_voix" not in r2.json()


def test_e2e_polyphonie_wav_reel_mixe(client):
    """POST 2 voix -> un master.wav RÉEL (taille > 0) mixant les 2 voix.

    Le rendu passe par la chaîne EXISTANTE (importateur -> studio.render) qui
    dispatche chaque Part en stem puis les MIXE dans un seul master. On vérifie
    le fait réel : master présent + non vide + servi en audio/wav, et que
    l'inspection a bien LU 2 voix dans le MIDI produit.
    """
    nom = "test_poly_e2e"
    for suf in ("_master.wav", "_interprete_master.wav", "_corrige_master.wav"):
        f = OUTPUT / f"{nom}{suf}"
        if f.exists():
            f.unlink()

    r = client.post("/api/editeur/composer", auth=AUTH, json={
        "nom": nom,
        "voix": [
            [{"note": "C4", "duree": "blanche"}, {"note": "E4", "duree": "blanche"}],
            [{"note": "G3", "duree": "ronde"}],
        ],
    })
    assert r.status_code == 200, r.text
    data = r.json()
    assert data["format"] == "brique3"
    assert data["n_voix"] == 2
    assert data["elements_par_voix"] == [2, 1]
    assert data["n_notes"] == 3
    assert data["master_nom"] == nom
    # L'inspection RELIT le MIDI produit : 2 voix réellement présentes.
    assert data["inspection"]["voix"] == 2

    wav = OUTPUT / f"{nom}_master.wav"
    assert wav.exists() and wav.stat().st_size > 0, "le master polyphonique doit exister"
    ra = client.get(f"/api/audio/{nom}", auth=AUTH)
    assert ra.status_code == 200 and ra.headers["content-type"] == "audio/wav"


# ═══════════════════ BRIQUE 4 — INSTRUMENTS (timbres GM réels) ════════════════
def _programme_midi(part):
    """Programme GM réellement encodé dans une Part music21 (lu du flux, exact)."""
    from music21 import instrument as m21instr
    instrs = list(part.recurse().getElementsByClass(m21instr.Instrument))
    assert instrs, "la Part devrait porter un Instrument (programme GM)"
    return instrs[0].midiProgram


def test_api_instruments_catalogue_reel(client):
    """GET /api/editeur/instruments -> 200, liste non vide ; gm_program int +
    disponible bool ; au moins le piano est disponible (banque GM 0 réelle)."""
    r = client.get("/api/editeur/instruments", auth=AUTH)
    assert r.status_code == 200, r.text
    data = r.json()
    assert data["n"] >= 1 and len(data["instruments"]) == data["n"]
    for e in data["instruments"]:
        assert isinstance(e["gm_program"], int)
        assert isinstance(e["disponible"], bool)
        assert e["cle"] and e["nom_fr"] and e["famille"]
    piano = next(e for e in data["instruments"] if e["cle"] == "piano")
    assert piano["gm_program"] == 0 and piano["disponible"] is True


def test_builder_polyphonique_programmes_distincts(tmp_path):
    """2 voix [accordéon(21), flûte(73)] -> Part0.program != Part1.program (exacts)."""
    from music21 import converter, instrument as m21instr

    voix = [webapp._valider_et_normaliser_elements(["C4"]),
            webapp._valider_et_normaliser_elements(["G3"])]
    dest = tmp_path / "instr.mid"
    webapp._construire_midi_polyphonique(voix, dest, [21, 73])  # accordéon, flûte

    parts = list(converter.parse(str(dest)).parts)
    assert len(parts) == 2
    progs = [_programme_midi(p) for p in parts]
    assert progs == [21, 73], f"programmes GM exacts attendus, lus {progs}"
    assert progs[0] != progs[1]


def test_builder_mono_applique_le_programme(tmp_path):
    """Le builder mono encode aussi le programme GM choisi (ici flûte = 73)."""
    from music21 import converter

    dest = tmp_path / "mono_flute.mid"
    webapp._construire_midi_rythme([{"note": "C4", "duree": "ronde"}], dest, programme=73)
    part = list(converter.parse(str(dest)).parts)[0]
    assert _programme_midi(part) == 73


def test_instrument_inconnu_rejete_422(client):
    """Instrument "trombone_magique" inconnu -> 422, aucune compo lancée."""
    nom = "test_instr_inconnu"
    wav = OUTPUT / f"{nom}_master.wav"
    midi = INPUT / f"{nom}.mid"
    for f in (wav, midi):
        if f.exists():
            f.unlink()

    r = client.post("/api/editeur/composer", auth=AUTH, json={
        "voix": [{"elements": ["C4"], "instrument": "trombone_magique"},
                 {"elements": ["G3"], "instrument": "flute"}],
        "nom": nom,
    })
    assert r.status_code == 422, r.text
    assert "trombone_magique" in r.json()["detail"]["instruments_refuses"]
    assert not wav.exists() and not midi.exists()


def test_instrument_mono_inconnu_rejete_422(client):
    """Instrument racine inconnu (voix unique) -> 422, aucune compo."""
    r = client.post("/api/editeur/composer", auth=AUTH, json={
        "notes": ["C4"], "instrument": "kazoo_cosmique", "nom": "test_mono_inconnu"})
    assert r.status_code == 422, r.text
    assert "kazoo_cosmique" in r.json()["detail"]["instruments_refuses"]


def test_retrocompat_sans_instrument_program_0(client, tmp_path):
    """Brique 1/2/3 SANS instrument -> 200 + program 0 (piano) par défaut.

    On vérifie à la fois la réponse (instrument=piano/0) ET le MIDI réellement
    produit par les builders (program 0) — rétrocompat exacte des briques 1–3.
    """
    from music21 import converter

    # Réponse API (mono Brique 2 sans instrument).
    r = client.post("/api/editeur/composer", auth=AUTH, json={
        "notes": [{"note": "C4", "duree": "noire"}], "nom": "test_retro_instr"})
    assert r.status_code == 200, r.text
    assert r.json()["instrument"]["gm_program"] == 0
    assert r.json()["instrument"]["cle"] == "piano"

    # Builders : program 0 par défaut (signature rétrocompatible).
    d1 = tmp_path / "m1.mid"
    webapp._construire_midi_monophonique(["C4"], d1)
    assert _programme_midi(list(converter.parse(str(d1)).parts)[0]) == 0
    d3 = tmp_path / "m3.mid"
    voix = [webapp._valider_et_normaliser_elements(["C4"]),
            webapp._valider_et_normaliser_elements(["G3"])]
    webapp._construire_midi_polyphonique(voix, d3)  # sans programmes -> tout piano
    for p in converter.parse(str(d3)).parts:
        assert _programme_midi(p) == 0


def _sha256_fichier(path):
    import hashlib
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def test_preuve_audio_timbre_reel_piano_vs_flute(client):
    """⭐ PREUVE AUDIO : la MÊME note "C4" (ronde) rendue en piano puis en flûte
    produit deux master.wav au sha256 DIFFÉRENT. Si identiques, la soundfont ne
    distinguerait pas ces patches -> le test ÉCHOUE (on ne masque pas)."""
    resultats = {}
    for cle in ("piano", "flute"):
        nom = f"test_timbre_{cle}"
        wav = OUTPUT / f"{nom}_master.wav"
        if wav.exists():
            wav.unlink()
        r = client.post("/api/editeur/composer", auth=AUTH, json={
            "notes": [{"note": "C4", "duree": "ronde"}], "instrument": cle, "nom": nom})
        assert r.status_code == 200, r.text
        assert r.json()["instrument"]["cle"] == cle
        assert wav.exists() and wav.stat().st_size > 0
        resultats[cle] = _sha256_fichier(wav)

    assert resultats["piano"] != resultats["flute"], (
        "ÉCHEC : piano et flûte produisent un WAV IDENTIQUE — la soundfont ne "
        "distingue pas ces deux timbres (à déclarer, pas à masquer).")
