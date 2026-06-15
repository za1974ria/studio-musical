"""test_web.py — l'interface web reflète le RÉEL et reste honnête.

Vérifie : auth obligatoire (401 sans, 200 avec), le HTML porte le thème + le champ
d'intention, /api/pieces reflète le disque, POST /api/composer exécute la VRAIE
chaîne (wav + pdf vérifiés sur disque), et la sécurité « .. » est rejetée.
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
AUTH = (webapp.USERNAME, webapp.MOT_DE_PASSE)


@pytest.fixture(scope="module")
def client() -> TestClient:
    return TestClient(webapp.app)


# ─────────────────────────────── AUTHENTIFICATION ────────────────────────────
def test_accueil_sans_auth_401(client):
    r = client.get("/")
    assert r.status_code == 401


def test_accueil_avec_auth_200_et_theme(client):
    r = client.get("/", auth=AUTH)
    assert r.status_code == 200
    html = r.text
    # Marqueur du thème + présence du champ d'intention.
    assert "STUDIO" in html
    assert 'id="intention"' in html
    assert "Atelier Nocturne" in html


def test_pieces_sans_auth_401(client):
    assert client.get("/api/pieces").status_code == 401


# ─────────────────────────── /api/pieces REFLÈTE LE DISQUE ───────────────────
def test_pieces_reflete_le_disque(client):
    r = client.get("/api/pieces", auth=AUTH)
    assert r.status_code == 200
    pieces = r.json()["pieces"]
    # Autant d'entrées que de *_master.wav réellement présents.
    masters = sorted(OUTPUT.glob("*_master.wav"))
    assert len(pieces) == len(masters)
    noms_disque = {w.name[: -len("_master.wav")] for w in masters}
    assert {p["nom"] for p in pieces} == noms_disque
    for p in pieces:
        assert p["taille"] > 0
        assert "intention" in p  # présent (peut être None : jamais inventée)


# ──────────────────────── POST /api/composer CRÉE RÉELLEMENT ─────────────────
def test_composer_cree_wav_et_pdf(client):
    nom = "test_web_tendre"
    # Nettoyage des artefacts d'un run précédent pour prouver une création réelle.
    for suf in ("_interprete_master.wav", "_interprete_partition.pdf"):
        f = OUTPUT / f"{nom}{suf}"
        if f.exists():
            f.unlink()

    r = client.post("/api/composer", auth=AUTH,
                    json={"intention": "tendre et lumineux", "nom": nom})
    assert r.status_code == 200, r.text
    data = r.json()

    master_nom = data["master_nom"]
    assert master_nom == f"{nom}_interprete"
    wav = OUTPUT / f"{master_nom}_master.wav"
    pdf = OUTPUT / f"{master_nom}_partition.pdf"
    assert wav.exists() and wav.stat().st_size > 0, "le WAV master doit exister sur disque"
    assert pdf.exists() and pdf.stat().st_size > 0, "le PDF de partition doit exister sur disque"
    assert pdf.read_bytes()[:4] == b"%PDF"

    # Honnêteté du rapport : 0 faute harmonique, 0 hauteur changée par le chef.
    assert data["composition"]["fautes_harmoniques"] == 0
    assert data["interpretation"]["n_pitch_changes"] == 0
    assert data["traduction"]["mode"] == "majeur"  # « lumineux » -> majeur

    # La pièce apparaît dans le catalogue avec son intention réelle enregistrée.
    pieces = client.get("/api/pieces", auth=AUTH).json()["pieces"]
    entree = next(p for p in pieces if p["nom"] == master_nom)
    assert entree["intention"] == "tendre et lumineux"

    # L'audio et le PDF se servent et sont du bon type.
    ra = client.get(f"/api/audio/{master_nom}", auth=AUTH)
    assert ra.status_code == 200 and ra.headers["content-type"] == "audio/wav"
    rp = client.get(f"/api/pdf/{master_nom}", auth=AUTH)
    assert rp.status_code == 200 and rp.headers["content-type"] == "application/pdf"


# ────────────────────────────── SÉCURITÉ CHEMINS ─────────────────────────────
def test_nom_traversee_rejete(client):
    # POST avec un nom « ../ » : refusé (400), aucune exécution.
    r = client.post("/api/composer", auth=AUTH,
                    json={"intention": "tendre", "nom": "../evil"})
    assert r.status_code == 400

    # GET audio/pdf avec « .. » dans le segment : rejeté (400/404, jamais 200).
    assert client.get("/api/audio/..%2F..%2Fetc%2Fpasswd", auth=AUTH).status_code in (400, 404)
    assert client.get("/api/pdf/..%2F..%2Fweb%2F.studio_auth", auth=AUTH).status_code in (400, 404)


def test_audio_nom_inconnu_404(client):
    assert client.get("/api/audio/piece_inexistante_xyz", auth=AUTH).status_code == 404
