"""test_importateur.py — IMPORT DE PARTITION (skill `importateur` + /api/importer).

Vérifie, sans rien fabriquer :
  - importer un .mid simple produit 3 versions RÉELLES (wav + pdf sur disque),
    un rapport cohérent, 0 hauteur changée sur l'interprétée, source intacte ;
  - un format non supporté (.txt) est REJETÉ proprement (déclaré, pas de crash) ;
  - une grille FOURNIE est respectée (source « fournie » vs « déduite ») ;
  - POST /api/importer (multipart) -> 200 + structure ; mauvais format -> 4xx ;
    un nom « ../ » est rejeté (400, aucune exécution).
La non-régression des autres tests est assurée par l'exécution de la suite complète.
"""

import hashlib
import sys
from pathlib import Path

import pretty_midi
import pytest
from fastapi.testclient import TestClient

REPO_ROOT = Path(__file__).resolve().parent.parent
WEB_DIR = REPO_ROOT / "web"
for p in (str(REPO_ROOT), str(WEB_DIR)):
    if p not in sys.path:
        sys.path.insert(0, p)

from studio.skills import importateur  # noqa: E402
import app as webapp  # noqa: E402  (web/app.py)

OUTPUT = REPO_ROOT / "output"
INPUT = REPO_ROOT / "input"
AUTH = (webapp.USERNAME, webapp.MOT_DE_PASSE)


def _construire_midi(path: Path) -> None:
    """Écrit un petit MIDI 4/4 @120 BPM, 2 mesures, avec des notes hors-accord.

    Mesure 0 : Do-Mi-Sol-Si (Si hors de Do majeur) ; mesure 1 : Do-Ré-Mi-Fa
    (Ré et Fa hors de Do majeur). Garantit des corrections RÉELLES à vérifier.
    """
    pm = pretty_midi.PrettyMIDI(initial_tempo=120.0)
    pm.time_signature_changes.append(pretty_midi.TimeSignature(4, 4, 0))
    inst = pretty_midi.Instrument(program=0, name="Piano")
    # 120 BPM => noire = 0.5 s, mesure 4/4 = 2 s.
    plan = [
        (60, 0.0), (64, 0.5), (67, 1.0), (71, 1.5),   # mesure 0
        (60, 2.0), (62, 2.5), (64, 3.0), (65, 3.5),   # mesure 1
    ]
    for pitch, start in plan:
        inst.notes.append(pretty_midi.Note(velocity=90, pitch=pitch,
                                            start=start, end=start + 0.5))
    pm.instruments.append(inst)
    pm.write(str(path))


@pytest.fixture(scope="module")
def midi_source(tmp_path_factory) -> Path:
    src = tmp_path_factory.mktemp("import_src") / "manuscrit.mid"
    _construire_midi(src)
    assert src.is_file() and src.stat().st_size > 0
    return src


@pytest.fixture(scope="module")
def client() -> TestClient:
    return TestClient(webapp.app)


# ─────────────────── 1) IMPORT .mid -> 3 VERSIONS RÉELLES ────────────────────
def test_importer_mid_produit_3_versions(midi_source):
    nom = "test_import_unit"
    sha_avant = hashlib.sha256(midi_source.read_bytes()).hexdigest()

    rap = importateur.importer(str(midi_source), nom)  # grille déduite

    # Structure du rapport.
    assert rap["nom"] == nom
    assert rap["intention"] == "partition importée (MuseScore)"
    assert rap["inspection"]["notes"] == 8
    assert rap["inspection"]["mesures"] == 2
    assert rap["inspection"]["tessiture"]["grave"]["midi"] == 60

    # Les 3 versions existent RÉELLEMENT sur disque (wav non vide + PDF « %PDF »).
    attendus = {
        "brute": nom,
        "corrigee": f"{nom}_corrige",
        "interpretee": f"{nom}_interprete",
    }
    for cle, base in attendus.items():
        v = rap["versions"][cle]
        assert v["nom"] == base
        wav = OUTPUT / f"{base}_master.wav"
        pdf = OUTPUT / f"{base}_partition.pdf"
        assert wav.is_file() and wav.stat().st_size > 0, f"{cle}: WAV manquant"
        assert pdf.is_file() and pdf.stat().st_size > 0, f"{cle}: PDF manquant"
        assert pdf.read_bytes()[:4] == b"%PDF"
        assert v["duree_s"] > 0

    # Correction cohérente : des notes hors-accord ont été déplacées.
    corr = rap["versions"]["corrigee"]
    assert corr["n_notes"] == 8
    assert corr["n_corrigees"] >= 1
    assert corr["fautes_apres"] == 0

    # Interprétation : 0 hauteur changée (garantie du chef).
    assert rap["versions"]["interpretee"]["n_pitch_changes"] == 0

    # Source d'origine INTACTE (jamais modifiée).
    assert rap["source"]["intacte"] is True
    assert hashlib.sha256(midi_source.read_bytes()).hexdigest() == sha_avant

    # Enregistrée au catalogue avec la bonne intention.
    assert rap["catalogue"]["intention"] == "partition importée (MuseScore)"


# ─────────────────────── 2) FORMAT NON SUPPORTÉ : REJET ──────────────────────
def test_format_non_supporte_rejete(tmp_path):
    faux = tmp_path / "notes.txt"
    faux.write_text("ceci n'est pas une partition", encoding="utf-8")
    with pytest.raises(ValueError) as exc:
        importateur.importer(str(faux), "test_import_txt")
    assert "format non supporté" in str(exc.value).lower()


# ───────────────── 3) GRILLE FOURNIE RESPECTÉE (vs DÉDUITE) ──────────────────
def test_grille_fournie_vs_deduite(midi_source):
    # Déduite : la source n'est pas « fournie ».
    rap_d = importateur.importer(str(midi_source), "test_import_deduite")
    assert rap_d["grille"]["source"] == "déduite"
    assert rap_d["grille"]["fournie"] is False

    # Fournie : on impose « C C » -> respectée à l'identique, marquée « fournie ».
    rap_f = importateur.importer(str(midi_source), "test_import_fournie", grille="C C")
    assert rap_f["grille"]["source"] == "fournie"
    assert rap_f["grille"]["fournie"] is True
    assert rap_f["grille"]["noms"] == ["C", "C"]


# ───────────────────── 4) API /api/importer (multipart) ─────────────────────
def test_api_importer_sans_auth_401(client, midi_source):
    files = {"fichier": ("p.mid", midi_source.read_bytes(), "audio/midi")}
    assert client.post("/api/importer", files=files).status_code == 401


def test_api_importer_ok(client, midi_source):
    files = {"fichier": ("p.mid", midi_source.read_bytes(), "audio/midi")}
    r = client.post("/api/importer", auth=AUTH,
                    files=files, data={"nom": "test_import_api", "grille": ""})
    assert r.status_code == 200, r.text
    data = r.json()
    assert set(data["versions"]) == {"brute", "corrigee", "interpretee"}
    assert data["versions"]["interpretee"]["n_pitch_changes"] == 0
    assert data["source"]["intacte"] is True

    # Les 3 masters se servent réellement via /api/audio et /api/pdf.
    for cle in ("brute", "corrigee", "interpretee"):
        master_nom = data["versions"][cle]["nom"]
        ra = client.get(f"/api/audio/{master_nom}", auth=AUTH)
        assert ra.status_code == 200 and ra.headers["content-type"] == "audio/wav"
        rp = client.get(f"/api/pdf/{master_nom}", auth=AUTH)
        assert rp.status_code == 200 and rp.headers["content-type"] == "application/pdf"


def test_api_importer_mauvais_format_4xx(client):
    files = {"fichier": ("notes.txt", b"pas une partition", "text/plain")}
    r = client.post("/api/importer", auth=AUTH,
                    files=files, data={"nom": "test_import_bad"})
    assert 400 <= r.status_code < 500


def test_api_importer_nom_traversee_rejete(client, midi_source):
    files = {"fichier": ("p.mid", midi_source.read_bytes(), "audio/midi")}
    r = client.post("/api/importer", auth=AUTH,
                    files=files, data={"nom": "../evil"})
    assert r.status_code == 400


# ──────── 5) RÉGRESSION : un vrai .mxl s'importe en 200 (jamais 500) ─────────
@pytest.fixture(scope="module")
def mxl_source(tmp_path_factory) -> Path:
    """Génère un vrai .mxl (ZIP MusicXML compressé) via music21, comme MuseScore."""
    from music21 import meter, note, stream, tempo

    s = stream.Stream()
    s.append(tempo.MetronomeMark(number=120))
    s.append(meter.TimeSignature("4/4"))
    for p in ("C5", "E5", "G5", "B4", "C5", "D5", "E5", "F5"):
        s.append(note.Note(p, quarterLength=1))
    out = tmp_path_factory.mktemp("import_mxl") / "manuscrit.mxl"
    s.write("mxl", fp=str(out))
    assert out.is_file() and out.read_bytes()[:2] == b"PK", "le .mxl doit être un ZIP"
    return out


def test_api_importer_mxl_pas_de_500(client, mxl_source):
    """Le bug d'origine : POST d'un .mxl -> 500 non-JSON (PermissionError sur un
    fichier input/ préexistant non inscriptible). On exige 200 + JSON + 3 versions.
    Le DOUBLE POST couvre aussi l'écrasement d'un fichier déjà présent (os.replace).
    """
    data = mxl_source.read_bytes()
    for tour in range(2):  # 2e POST : le fichier input/<nom>.mxl existe déjà
        files = {"fichier": ("manuscrit.mxl", data, "application/octet-stream")}
        r = client.post("/api/importer", auth=AUTH,
                        files=files, data={"nom": "test_import_mxl", "grille": ""})
        assert r.status_code == 200, f"tour {tour}: attendu 200, reçu {r.status_code} — {r.text}"
        assert r.headers["content-type"].startswith("application/json")
        d = r.json()
        assert set(d["versions"]) == {"brute", "corrigee", "interpretee"}
        assert d["conversion"]["effectuee"] is True            # .mxl -> MIDI déclaré
        assert d["versions"]["interpretee"]["n_pitch_changes"] == 0
        # Les 3 masters se servent réellement.
        for cle in ("brute", "corrigee", "interpretee"):
            nom = d["versions"][cle]["nom"]
            assert client.get(f"/api/audio/{nom}", auth=AUTH).status_code == 200
