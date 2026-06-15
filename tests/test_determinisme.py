"""Determinisme : deux rendus de K155 -> SHA256 du master identique."""

import hashlib
from pathlib import Path

from studio import studio


def _sha256(path: str) -> str:
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def test_two_renders_same_master_hash(k155_midi, tmp_path):
    out1 = tmp_path / "run1"
    out2 = tmp_path / "run2"

    r1 = studio.render(k155_midi, basename="k155", out_dir=out1)
    r2 = studio.render(k155_midi, basename="k155", out_dir=out2)

    h1 = _sha256(r1["master_path"])
    h2 = _sha256(r2["master_path"])

    assert h1 == r1["master_sha256"]
    assert h2 == r2["master_sha256"]
    assert h1 == h2, f"rendus non deterministes: {h1} != {h2}"
