"""Pipeline complet : render() -> master.wav non vide + N stems distincts."""

from pathlib import Path

import soundfile as sf

from studio import HONEST_LABEL, studio


def test_render_produces_master_and_stems(k155_midi, tmp_path):
    result = studio.render(k155_midi, basename="k155", out_dir=tmp_path)

    # Master existe, non vide, duree > 10s.
    master = Path(result["master_path"])
    assert master.exists()
    assert master.stat().st_size > 0
    info = sf.info(str(master))
    assert info.samplerate == 44100
    assert info.frames / info.samplerate > 10.0

    # Au moins 2 stems distincts.
    assert result["n_stems"] >= 2
    assert len(set(result["stem_paths"])) == result["n_stems"]
    for sp in result["stem_paths"]:
        assert Path(sp).stat().st_size > 0

    # Label honnete present et nature instrumentale.
    assert result["label"] == HONEST_LABEL
    assert "INSTRUMENTAL" in result["label"]
    assert "voix" not in result["label"].lower()


def test_metadata_is_honest(k155_midi, tmp_path):
    import json

    result = studio.render(k155_midi, basename="k155", out_dir=tmp_path)
    meta = json.loads(Path(result["metadata_path"]).read_text())
    assert meta["label"] == HONEST_LABEL
    assert meta["bit_depth"] == 16
    assert meta["sample_rate"] == 44100
    assert meta["n_stems"] >= 2
    assert meta["loudness"]["method"] in ("lufs", "peak")
