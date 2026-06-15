"""dispatcher.py — separe une Partition en pistes mono-instrument et mappe
le programme MIDI General MIDI vers un "pupitre" (famille d'orchestre).

Chaque instrument non-vide de la partition devient une Piste autonome qui sera
rendue separement par pupitre.py. Le mapping program->pupitre suit les familles
General MIDI (0-127). Le canal de percussion devient le pupitre "percussions".
"""

from __future__ import annotations

import copy
from dataclasses import dataclass
from typing import List

import pretty_midi

from .regisseur import Partition

# Familles General MIDI : (borne_haute_incluse, nom_pupitre).
# Reference standard GM1. Les bornes sont 0-indexees sur le numero de programme.
_GM_FAMILIES = (
    (7, "claviers"),        # 0-7   Piano
    (15, "claviers"),       # 8-15  Chromatic Percussion -> claviers
    (23, "orgues"),         # 16-23 Organ
    (31, "guitares"),       # 24-31 Guitar
    (39, "basses"),         # 32-39 Bass
    (47, "cordes"),         # 40-47 Strings
    (55, "ensemble_cordes"),# 48-55 Ensemble
    (63, "cuivres"),        # 56-63 Brass
    (71, "anches"),         # 64-71 Reed
    (79, "vents"),          # 72-79 Pipe
    (87, "synth_lead"),     # 80-87 Synth Lead
    (95, "synth_pad"),      # 88-95 Synth Pad
    (103, "synth_effets"),  # 96-103 Synth Effects
    (111, "ethniques"),     # 104-111 Ethnic
    (119, "percussions_melodiques"),  # 112-119 Percussive
    (127, "effets_sonores"),# 120-127 Sound Effects
)


def program_to_pupitre(program: int, is_drum: bool) -> str:
    """Mappe un programme GM (0-127) vers un nom de pupitre deterministe."""
    if is_drum:
        return "percussions"
    program = max(0, min(127, int(program)))
    for high, name in _GM_FAMILIES:
        if program <= high:
            return name
    return "divers"


@dataclass
class Piste:
    """Une piste mono-instrument prete a etre rendue en stem."""

    index: int
    pupitre: str
    program: int
    is_drum: bool
    instrument_name: str
    instrument: pretty_midi.Instrument  # copie isolee, une seule par stem
    note_count: int

    @property
    def stem_id(self) -> str:
        """Identifiant de fichier deterministe et unique pour le stem."""
        return f"{self.index:02d}_{self.pupitre}_prog{self.program:03d}"


def split(partition: Partition) -> List[Piste]:
    """Separe la partition en pistes mono-instrument, une par instrument non-vide.

    L'ordre est stable (ordre des instruments dans la source) -> deterministe.
    """
    pistes: List[Piste] = []
    idx = 0
    for inst in partition.midi.instruments:
        if not inst.notes:
            continue
        pupitre = program_to_pupitre(inst.program, inst.is_drum)
        # Copie isolee : un instrument seul dans son propre flux MIDI.
        inst_copy = copy.deepcopy(inst)
        pistes.append(
            Piste(
                index=idx,
                pupitre=pupitre,
                program=int(inst.program),
                is_drum=bool(inst.is_drum),
                instrument_name=inst.name
                or pretty_midi.program_to_instrument_name(inst.program),
                instrument=inst_copy,
                note_count=len(inst.notes),
            )
        )
        idx += 1

    if not pistes:
        raise ValueError("Aucune piste instrumentale a dispatcher.")
    return pistes
