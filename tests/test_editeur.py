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
