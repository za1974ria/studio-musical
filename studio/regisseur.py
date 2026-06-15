"""regisseur.py — parse une partition (.mid/.midi/.musicxml/.mxl/.xml) en Partition.

Le regisseur lit la source, en extrait une representation interne deterministe
(une PrettyMIDI normalisee + metadata), valide, et REFUSE NET (ValueError) toute
source malformee ou vide. Aucune voix/chant n'est synthetise : on ne manipule que
des canaux instrumentaux MIDI ; les pistes percussives (canal 10) sont conservees
telles quelles comme instruments.
"""

from __future__ import annotations

import io
from dataclasses import dataclass, field
from pathlib import Path
from typing import List

import pretty_midi

MIDI_SUFFIXES = {".mid", ".midi"}
XML_SUFFIXES = {".musicxml", ".mxl", ".xml"}


@dataclass
class Voix:
    """Une voix instrumentale interne : programme GM + notes (en ticks/temps MIDI)."""

    program: int
    is_drum: bool
    name: str
    note_count: int


@dataclass
class Partition:
    """Representation interne deterministe d'une partition instrumentale.

    Contient l'objet PrettyMIDI normalise (source de verite pour le rendu) et des
    metadonnees honnetes derivees par parsing reel.
    """

    source_path: str
    source_format: str
    midi: pretty_midi.PrettyMIDI
    voices: List[Voix] = field(default_factory=list)
    duration_s: float = 0.0
    resolution: int = 220

    @property
    def n_voices(self) -> int:
        return len(self.voices)

    def total_notes(self) -> int:
        return sum(v.note_count for v in self.voices)


def _pretty_from_musicxml(path: Path) -> pretty_midi.PrettyMIDI:
    """Convertit une partition MusicXML en PrettyMIDI via music21, sans I/O disque."""
    from music21 import converter

    try:
        score = converter.parse(str(path))
    except Exception as exc:  # noqa: BLE001
        raise ValueError(f"MusicXML illisible: {path} ({exc!r})") from exc

    try:
        mf = score.write("midi")  # music21 ecrit un .mid temporaire et renvoie le chemin
    except Exception as exc:  # noqa: BLE001
        raise ValueError(f"Conversion MusicXML->MIDI impossible: {path} ({exc!r})") from exc

    data = Path(mf).read_bytes()
    return pretty_midi.PrettyMIDI(io.BytesIO(data))


def _pretty_from_midi(path: Path) -> pretty_midi.PrettyMIDI:
    try:
        return pretty_midi.PrettyMIDI(str(path))
    except Exception as exc:  # noqa: BLE001
        raise ValueError(f"Fichier MIDI malforme: {path} ({exc!r})") from exc


def parse(path: str | Path) -> Partition:
    """Parse une source de partition vers Partition, ou leve ValueError si invalide."""
    p = Path(path)
    if not p.exists():
        raise ValueError(f"Source introuvable: {p}")
    if p.stat().st_size == 0:
        raise ValueError(f"Source vide: {p}")

    suffix = p.suffix.lower()
    if suffix in MIDI_SUFFIXES:
        midi = _pretty_from_midi(p)
        source_format = "midi"
    elif suffix in XML_SUFFIXES:
        midi = _pretty_from_musicxml(p)
        source_format = "musicxml"
    else:
        raise ValueError(
            f"Format non supporte: {suffix!r} (attendu .mid/.midi/.musicxml/.mxl/.xml)"
        )

    voices: List[Voix] = []
    for inst in midi.instruments:
        if not inst.notes:
            continue
        voices.append(
            Voix(
                program=int(inst.program),
                is_drum=bool(inst.is_drum),
                name=inst.name or pretty_midi.program_to_instrument_name(inst.program),
                note_count=len(inst.notes),
            )
        )

    if not voices:
        raise ValueError(
            f"Partition sans aucune note instrumentale exploitable: {p}"
        )

    duration = float(midi.get_end_time())
    if duration <= 0.0:
        raise ValueError(f"Partition de duree nulle: {p}")

    return Partition(
        source_path=str(p.resolve()),
        source_format=source_format,
        midi=midi,
        voices=voices,
        duration_s=duration,
        resolution=int(midi.resolution),
    )
