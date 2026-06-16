"""ingenieur.py — normalisation, export master + stems, metadata honnete.

Normalise le bus stereo a -14 LUFS si la lib pyloudnorm est disponible, SINON
repli sur une normalisation peak a -1 dBFS (annoncee honnetement dans la
metadata). Exporte master.wav (44100 Hz / 16 bit PCM) + chaque stem, et un
fichier de metadonnees portant le LABEL HONNETE. La conversion 16 bit de
libsndfile est sans dithering -> deterministe.
"""

from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass
from pathlib import Path
from typing import List

import numpy as np
import soundfile as sf

from . import HONEST_LABEL
from .pupitre import Stem

TARGET_LUFS = -14.0
TARGET_PEAK_DBFS = -1.0

# MIX-2 : trim de la queue. FluidSynth fast-render ajoute ~2,6 s de quasi-silence
# (flush) apres la derniere note. On coupe ce flush en gardant la traine NATURELLE
# des notes (tout signal au-dessus du plancher) + une marge de securite.
TAIL_FLOOR_DBFS = -60.0   # plancher mesure : en-dessous = queue a couper
TAIL_MARGIN_S = 0.1       # marge apres le dernier signal utile (ne tronque jamais)


def _trim_tail_index(mono: np.ndarray, sample_rate: int,
                     floor_dbfs: float = TAIL_FLOOR_DBFS,
                     margin_s: float = TAIL_MARGIN_S) -> int:
    """Index de coupe = (dernier echantillon > plancher) + marge. DETERMINISTE.

    Ne coupe JAMAIS dans le signal utile : conserve la traine naturelle des notes
    plus une marge. Si tout le signal est sous le plancher (silence), retourne la
    longueur complete (aucun trim destructeur).
    """
    if mono.size == 0:
        return 0
    floor = 10.0 ** (floor_dbfs / 20.0)
    idx = np.nonzero(np.abs(mono) > floor)[0]
    if idx.size == 0:
        return mono.shape[0]
    end = int(idx[-1]) + 1 + int(round(margin_s * sample_rate))
    return min(mono.shape[0], end)


def _peak_normalize(audio: np.ndarray, target_dbfs: float) -> "tuple[np.ndarray, float]":
    peak = float(np.max(np.abs(audio))) if audio.size else 0.0
    if peak <= 0.0:
        return audio, 1.0
    target_lin = 10.0 ** (target_dbfs / 20.0)
    gain = target_lin / peak
    return audio * gain, gain


def _lufs_normalize(audio: np.ndarray, sample_rate: int):
    """Normalise a TARGET_LUFS via pyloudnorm. Retourne (audio, info) ou None si lib absente."""
    try:
        import pyloudnorm as pyln
    except Exception:  # noqa: BLE001 - lib optionnelle
        return None

    meter = pyln.Meter(sample_rate)
    loudness = float(meter.integrated_loudness(audio))
    if not np.isfinite(loudness):
        return None
    gain_db = TARGET_LUFS - loudness
    gain = 10.0 ** (gain_db / 20.0)
    out = audio * gain
    # Garde anti-clip : si le pic depasse -1 dBFS apres gain LUFS, on rabaisse.
    peak = float(np.max(np.abs(out))) if out.size else 0.0
    ceiling = 10.0 ** (TARGET_PEAK_DBFS / 20.0)
    limited = False
    if peak > ceiling:
        out = out * (ceiling / peak)
        limited = True
    return out, {
        "method": "lufs",
        "input_lufs": loudness,
        "target_lufs": TARGET_LUFS,
        "gain_linear": gain,
        "peak_limited": limited,
    }


def normalize(audio: np.ndarray, sample_rate: int):
    """Normalise le bus ; LUFS si possible, sinon peak -1 dBFS. Retourne (audio, info)."""
    lufs = _lufs_normalize(audio, sample_rate)
    if lufs is not None:
        return lufs
    out, gain = _peak_normalize(audio, TARGET_PEAK_DBFS)
    return out, {
        "method": "peak",
        "target_peak_dbfs": TARGET_PEAK_DBFS,
        "gain_linear": gain,
        "reason": "pyloudnorm indisponible — repli peak honnete",
    }


@dataclass
class MasterResult:
    master_path: str
    stem_paths: List[str]
    metadata_path: str
    duration_s: float
    sample_rate: int
    master_sha256: str
    loudness: dict


def _sha256(path: Path) -> str:
    h = hashlib.sha256()
    h.update(path.read_bytes())
    return h.hexdigest()


def export(
    bus: np.ndarray,
    sample_rate: int,
    stems: List[Stem],
    out_dir: str | Path,
    basename: str,
    source_info: dict | None = None,
) -> MasterResult:
    """Normalise, exporte master + stems en 16 bit PCM, ecrit la metadata honnete."""
    out = Path(out_dir)
    out.mkdir(parents=True, exist_ok=True)

    normalized, loudness = normalize(bus, sample_rate)

    # MIX-2 : trim de la queue (flush fast-render). Coupe master ET stems au MEME
    # point pour rester coherents -> duree WAV = duree MIDI + traine naturelle bornee.
    mono = normalized.mean(axis=1) if normalized.ndim == 2 else normalized
    cut = _trim_tail_index(mono, sample_rate)
    normalized = normalized[:cut]

    master_path = out / f"{basename}_master.wav"
    sf.write(str(master_path), normalized, sample_rate, subtype="PCM_16")

    stem_paths: List[str] = []
    stems_meta = []
    for s in stems:
        sp = out / f"{basename}_stem_{s.piste.stem_id}.wav"
        sf.write(str(sp), s.audio[:cut].astype(np.float64, copy=False), sample_rate, subtype="PCM_16")
        stem_paths.append(str(sp))
        stems_meta.append(
            {
                "stem_id": s.piste.stem_id,
                "pupitre": s.piste.pupitre,
                "program": s.piste.program,
                "is_drum": s.piste.is_drum,
                "instrument_name": s.piste.instrument_name,
                "note_count": s.piste.note_count,
                "path": str(sp),
            }
        )

    duration_s = float(normalized.shape[0] / sample_rate)
    master_sha = _sha256(master_path)

    metadata = {
        "label": HONEST_LABEL,
        "nature": "rendu mecanique deterministe, instrumental pur — aucune partie vocale",
        "master": str(master_path),
        "master_sha256": master_sha,
        "duration_s": duration_s,
        "sample_rate": sample_rate,
        "bit_depth": 16,
        "channels": int(normalized.shape[1]) if normalized.ndim == 2 else 1,
        "n_stems": len(stem_paths),
        "loudness": loudness,
        "stems": stems_meta,
        "source": source_info or {},
    }
    metadata_path = out / f"{basename}_metadata.json"
    metadata_path.write_text(json.dumps(metadata, indent=2, ensure_ascii=False))

    return MasterResult(
        master_path=str(master_path),
        stem_paths=stem_paths,
        metadata_path=str(metadata_path),
        duration_s=duration_s,
        sample_rate=sample_rate,
        master_sha256=master_sha,
        loudness=loudness,
    )
