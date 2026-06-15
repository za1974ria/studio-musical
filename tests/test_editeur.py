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
