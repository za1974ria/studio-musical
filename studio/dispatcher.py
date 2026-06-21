"""dispatcher.py — separe une Partition en pistes mono-instrument et mappe
le programme MIDI General MIDI vers un "pupitre" (famille d'orchestre).

Chaque instrument non-vide de la partition devient une Piste autonome qui sera
rendue separement par pupitre.py. Le mapping program->pupitre suit les familles
General MIDI (0-127). Le canal de percussion devient le pupitre "percussions".
"""

from __future__ import annotations

import copy
from dataclasses import dataclass
from typing import List, Optional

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


# Registre des timbres maghrebins nommables : {nom_minuscule: (soundfont, banque, program)}.
# CHAQUE entree est un preset REEL verifie live dans ArabTurk.sf2 (fluidsynth `inst 1`,
# format banque-programme). AUCUN nom GM standard n'est utilise comme cle (pas de
# violin/piano/flute...) : seuls des noms maghrebins explicites, pour ne jamais
# detourner une voix GM. Une voix dont inst.name matche une cle devient ce timbre.
INSTRUMENTS_MAGHREBINS = {
    "oud": ("ArabTurk", 20, 25),       # 020-025 Oud (Bright)
    "tanbur": ("ArabTurk", 20, 26),    # 020-026 Tanbur
    "kanun": ("ArabTurk", 20, 44),     # 020-044 Kanun (Original)
    "qanun": ("ArabTurk", 20, 44),     # alias orthographique du Kanun
    "ney": ("ArabTurk", 20, 73),       # 020-073 Ney
    "duduk": ("ArabTurk", 20, 74),     # 020-074 Duduk
    "darbuka": ("ArabTurk", 20, 113),  # 020-113 Darbuka
    "doumbek": ("ArabTurk", 20, 114),  # 020-114 Doumbek
    "bendir": ("ArabTurk", 20, 115),   # 020-115 Bendir
    "derbake": ("ArabTurk", 20, 118),  # 020-118 Derbake
}

# Cordes orchestrales par PROGRAMME GM -> MuseScore_General banque 0.
# Presets reels verifies (inst 1): 000-040 Violin 041 Viola 042 Cello 043 Contrabass.
# MuseScore General plus realiste que FluidR3 a volume egal (test A/B normalise).
INSTRUMENTS_CORDES = {40: ("MuseScore_General", 0, 40), 41: ("MuseScore_General", 0, 41), 42: ("MuseScore_General", 0, 42), 43: ("MuseScore_General", 0, 43)}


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
    soundfont: Optional[str] = None  # None = GM par defaut
    banque: int = 0  # 0 = banque GM par defaut (MSB de banque, convention Option A)

    @property
    def stem_id(self) -> str:
        """Identifiant de fichier deterministe et unique pour le stem."""
        return f"{self.index:02d}_{self.pupitre}_b{self.banque:03d}_prog{self.program:03d}"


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
        # Mapping par nom : une voix nommee "oud"/"ney"/... devient un timbre
        # maghrebin reel (preset verifie d'ArabTurk). Sinon comportement GM
        # STRICTEMENT inchange (soundfont=None, banque=0, program=inst.program).
        cle = (inst.name or "").strip().lower()
        sf_voice, bank_voice, prog_voice = None, 0, int(inst.program)
        # Les presets percussifs maghrebins (darbuka 020-113, doumbek 020-114...)
        # sont des timbres MELODIQUES de la banque 20, joues par hauteur de note,
        # PAS des kits batterie GM du canal 10. Une voix mappee doit donc sortir du
        # canal drum (is_drum=False) pour que le Bank Select CC0=20 agisse, comme
        # l'oud. Sinon fluidsynth force le canal 9 sur la banque 128 et le preset
        # 020-xxx reste introuvable -> stem silencieux.
        drum_voice = False if cle in INSTRUMENTS_MAGHREBINS else bool(inst.is_drum)
        if cle in INSTRUMENTS_MAGHREBINS:
            sf_voice, bank_voice, prog_voice = INSTRUMENTS_MAGHREBINS[cle]
            inst_copy.program = prog_voice  # _write_mono_midi lit inst.program
        # Cordes orchestrales: voix non-maghrebine dont le programme GM (40/41/42/43)
        # est mappe -> MuseScore_General banque 0 (timbre plus realiste que FluidR3).
        if sf_voice is None and prog_voice in INSTRUMENTS_CORDES:
            sf_voice, bank_voice, prog_voice = INSTRUMENTS_CORDES[prog_voice]
            inst_copy.program = prog_voice
            inst_copy.is_drum = drum_voice  # quitte le canal drum -> CC0=20 agit
        pistes.append(
            Piste(
                index=idx,
                pupitre=pupitre,
                program=prog_voice,
                is_drum=drum_voice,
                instrument_name=inst.name
                or pretty_midi.program_to_instrument_name(inst.program),
                instrument=inst_copy,
                note_count=len(inst.notes),
                soundfont=sf_voice,
                banque=bank_voice,
            )
        )
        idx += 1

    if not pistes:
        raise ValueError("Aucune piste instrumentale a dispatcher.")
    return pistes
