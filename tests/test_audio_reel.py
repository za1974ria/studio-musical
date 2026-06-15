"""test_audio_reel.py — PREUVE que le rendu est du signal, pas du silence.

Rend reellement la partition K155 (corpus music21) via le pipeline complet, puis
mesure RMS/peak dBFS reels sur le master et chaque stem avec studio.audio_verite.
Un fichier silencieux echoue le test (assert rms_dbfs > -50) au lieu d'etre
declare "ok" par defaut. Verifie aussi que le nombre de stems egale le nombre de
voix de la partition source.
"""

from pathlib import Path

import pytest

from studio import audio_verite, studio

# Seuil : au-dessus de -50 dBFS = signal audible reel ; en-dessous = silence -> echec.
SEUIL_SIGNAL_DBFS = -50.0


@pytest.fixture(scope="module")
def rendu_k155(k155_midi, tmp_path_factory) -> dict:
    """Rend K155 une seule fois pour le module. Retourne le dict de studio.render."""
    out_dir = tmp_path_factory.mktemp("audio_reel")
    return studio.render(k155_midi, basename="k155_audio_reel", out_dir=out_dir)


def test_master_est_du_signal(rendu_k155):
    """Le master.wav doit etre du signal reel : RMS > -50 dBFS, sinon silence."""
    mes = audio_verite.niveau(rendu_k155["master_path"])
    assert mes["n_frames"] > 0, "master vide (0 frame)"
    assert mes["duree_s"] > 10.0, f"master trop court : {mes['duree_s']}s"
    assert mes["rms_dbfs"] > SEUIL_SIGNAL_DBFS, (
        f"MASTER SILENCIEUX : rms_dbfs={mes['rms_dbfs']:.2f} <= {SEUIL_SIGNAL_DBFS} dBFS"
    )
    assert mes["peak_dbfs"] > SEUIL_SIGNAL_DBFS


def test_chaque_stem_est_du_signal(rendu_k155):
    """Chaque stem rendu doit etre du signal reel (non-silence)."""
    assert rendu_k155["stem_paths"], "aucun stem produit"
    for sp in rendu_k155["stem_paths"]:
        mes = audio_verite.niveau(sp)
        assert mes["n_frames"] > 0, f"stem vide : {sp}"
        assert mes["rms_dbfs"] > SEUIL_SIGNAL_DBFS, (
            f"STEM SILENCIEUX {Path(sp).name} : rms_dbfs={mes['rms_dbfs']:.2f} dBFS"
        )


def test_nombre_stems_egale_nombre_voix(rendu_k155):
    """Le nombre de stems doit egaler le nombre de voix de la partition source."""
    n_voices = rendu_k155["source"]["n_voices"]
    assert rendu_k155["n_stems"] == n_voices, (
        f"stems={rendu_k155['n_stems']} != voix source={n_voices}"
    )


def test_niveau_retourne_inf_sur_silence(tmp_path):
    """Garde-fou : un WAV de zeros purs doit donner rms_dbfs == -inf (pas une valeur fausse)."""
    import numpy as np
    import soundfile as sf

    silence = tmp_path / "silence.wav"
    sf.write(str(silence), np.zeros(44100, dtype="float64"), 44100, subtype="PCM_16")
    mes = audio_verite.niveau(silence)
    assert mes["rms_dbfs"] == float("-inf")
    assert audio_verite.est_silence(silence) is True
