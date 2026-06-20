"""pupitre.py — rend UNE piste mono-instrument en stem WAV.

Procede : ecrit un .mid mono (l'instrument seul), puis invoque fluidsynth en mode
OFFLINE (rendu fichier, jamais temps reel) :

    fluidsynth -ni -F stem.wav -r 44100 <sf2> <mid>

Le rendu offline de fluidsynth est bit-a-bit deterministe pour un meme
(binaire, soundfont, midi), ce qui garantit la reproductibilite au hash.
"""

from __future__ import annotations

import subprocess
from dataclasses import dataclass
from pathlib import Path

import mido
import numpy as np
import pretty_midi
import soundfile as sf

from .dispatcher import Piste
from .technicien import SAMPLE_RATE


@dataclass
class Stem:
    """Resultat du rendu d'une piste : audio mono + provenance."""

    piste: Piste
    wav_path: str
    audio: np.ndarray  # float64, mono, shape (n,)
    sample_rate: int


def _write_mono_midi(piste: Piste, out_mid: Path) -> None:
    """Ecrit un fichier MIDI ne contenant que l'instrument de la piste."""
    pm = pretty_midi.PrettyMIDI()
    # On reattribue le canal drum proprement : pretty_midi gere is_drum a l'ecriture.
    inst = pretty_midi.Instrument(
        program=piste.instrument.program,
        is_drum=piste.instrument.is_drum,
        name=piste.instrument_name,
    )
    inst.notes = list(piste.instrument.notes)
    inst.control_changes = list(piste.instrument.control_changes)
    inst.pitch_bends = list(piste.instrument.pitch_bends)
    pm.instruments.append(inst)
    pm.write(str(out_mid))
    _inject_bank_select(piste, out_mid)


def _inject_bank_select(piste: Piste, out_mid: Path) -> None:
    """Post-traite le .mid (ecrit par pretty_midi) pour injecter le Bank Select.

    Option A : control_change CC0 = piste.banque, insere en TETE de la track
    instrumentale, AVANT le premier program_change, en delta 0 (n'altere pas le
    timing). Le canal et la track sont LUS dans le MIDI reel, jamais supposes.
    Pour banque 0 (GM), CC0=0 est neutre au rendu (prouve par non-regression).
    """
    banque = max(0, min(127, int(piste.banque)))
    mid = mido.MidiFile(str(out_mid))
    # Localiser la track instrumentale : la premiere qui porte un message a canal.
    target = None
    channel = None
    _channelled = ("note_on", "note_off", "program_change", "control_change",
                   "pitch_wheel", "polytouch", "aftertouch")
    for track in mid.tracks:
        for msg in track:
            if msg.type in _channelled and hasattr(msg, "channel"):
                target = track
                channel = msg.channel
                break
        if target is not None:
            break
    if target is None:
        # Aucune track a canal (piste sans evenements canalises) : rien a injecter.
        return
    cc = mido.Message("control_change", control=0, value=banque,
                      channel=channel, time=0)
    target.insert(0, cc)
    mid.save(str(out_mid))


def render(
    piste: Piste,
    sf2_path: str,
    fluidsynth_bin: str,
    work_dir: str | Path,
    sample_rate: int = SAMPLE_RATE,
) -> Stem:
    """Rend la piste en stem WAV mono via fluidsynth offline. Retourne le Stem.

    Leve RuntimeError si fluidsynth echoue ou ne produit pas d'audio.
    """
    work = Path(work_dir)
    work.mkdir(parents=True, exist_ok=True)
    mid_path = work / f"{piste.stem_id}.mid"
    wav_path = work / f"{piste.stem_id}.wav"

    _write_mono_midi(piste, mid_path)

    cmd = [
        fluidsynth_bin,
        "-ni",                       # no shell, no MIDI input temps reel
        "-F", str(wav_path),         # rendu OFFLINE vers fichier
        "-r", str(sample_rate),      # sample rate fixe -> deterministe
        "-g", "0.8",                 # gain de synthese fixe
        # MIX-2 : rendu SEC, aucune reverb/chorus non declares -> fidelite au
        # signal MIDI. Sans ces flags, FluidSynth 2.3.4 active reverb+chorus par
        # defaut et ajoute 2-3,6 s de queue. -R 0 = reverb off, -C 0 = chorus off.
        "-R", "0",
        "-C", "0",
        sf2_path,
        str(mid_path),
    ]
    proc = subprocess.run(cmd, capture_output=True, text=True, timeout=600)
    if proc.returncode != 0 or not wav_path.exists():
        raise RuntimeError(
            f"Echec rendu fluidsynth (piste {piste.stem_id}): "
            f"rc={proc.returncode}\nstdout={proc.stdout}\nstderr={proc.stderr}"
        )

    audio, sr = sf.read(str(wav_path), dtype="float64", always_2d=False)
    if audio.size == 0:
        raise RuntimeError(f"Stem vide produit pour la piste {piste.stem_id}")

    # Down-mix mono si fluidsynth a sorti du stereo (somme/2 deterministe).
    if audio.ndim == 2:
        audio = audio.mean(axis=1)

    return Stem(piste=piste, wav_path=str(wav_path), audio=audio, sample_rate=int(sr))
