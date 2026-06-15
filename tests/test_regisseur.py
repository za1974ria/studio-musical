"""regisseur : parse OK sur une vraie partition ; refus net si malforme."""

from pathlib import Path

import pytest

from studio import regisseur


def test_parse_k155_ok(k155_midi):
    partition = regisseur.parse(k155_midi)
    assert partition.source_format == "midi"
    assert partition.n_voices >= 2, "K155 doit exposer plusieurs voix instrumentales"
    assert partition.total_notes() > 0
    assert partition.duration_s > 10.0


def test_parse_missing_raises():
    with pytest.raises(ValueError):
        regisseur.parse("/inexistant/nowhere.mid")


def test_parse_empty_raises(tmp_path):
    empty = tmp_path / "vide.mid"
    empty.write_bytes(b"")
    with pytest.raises(ValueError):
        regisseur.parse(empty)


def test_parse_corrupt_midi_raises(tmp_path):
    corrupt = tmp_path / "corrompu.mid"
    corrupt.write_bytes(b"MThd\x00\x00\x00\x06 ceci n'est pas un MIDI valide " * 4)
    with pytest.raises(ValueError):
        regisseur.parse(corrupt)


def test_parse_unsupported_format_raises(tmp_path):
    bad = tmp_path / "fichier.txt"
    bad.write_text("pas une partition")
    with pytest.raises(ValueError):
        regisseur.parse(bad)
