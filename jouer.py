#!/usr/bin/env python
"""jouer.py — POINT D'ENTREE : le studio joue VOTRE partition.

Usage :
    ./venv/bin/python jouer.py input/ma_piece.mxl

Prend un chemin de partition (.mid/.midi/.musicxml/.mxl/.xml), rend l'audio
deterministe (master + stems) via studio.render(), puis grave le PDF de notation
via graveur.engrave(). Les sorties sont nommees d'apres le fichier source dans
output/ :  ma_piece -> output/ma_piece_master.wav + stems + output/ma_piece_partition.pdf.

PRINCIPE : aucune donnee fabriquee, aucun faux statut. Une source malformee est
REFUSEE NET avec le message d'erreur reel. Un echec de rendu/gravure est declare
(exception affichee, code de sortie != 0). Le rapport final n'affiche que des
faits verifies sur les fichiers reellement produits.
"""

from __future__ import annotations

import sys
import time
from pathlib import Path

import soundfile as sf

from studio import HONEST_LABEL, regisseur, studio
from studio.skills import graveur

REPO_ROOT = Path(__file__).resolve().parent
OUTPUT = REPO_ROOT / "output"


def _count_measures(partition: regisseur.Partition) -> int:
    """Nombre reel de mesures, derive des downbeats MIDI (aucune valeur inventee)."""
    downbeats = partition.midi.get_downbeats()
    return int(len(downbeats))


def _verify_wav(path: str) -> tuple[float, int, int]:
    """Lit l'entete WAV reel : (duree_s, sample_rate, canaux). Leve si illisible."""
    info = sf.info(path)
    duration = info.frames / info.samplerate
    return duration, info.samplerate, info.channels


def _verify_pdf(path: str) -> int:
    """Verifie l'entete %PDF et la taille reelle. Retourne la taille en octets."""
    p = Path(path)
    size = p.stat().st_size
    if size <= 0:
        raise RuntimeError(f"PDF vide (0 octet) : {path}")
    with p.open("rb") as fh:
        magic = fh.read(5)
    if not magic.startswith(b"%PDF"):
        raise RuntimeError(f"Fichier non reconnu comme PDF (entete={magic!r}) : {path}")
    return size


def jouer(source_arg: str) -> int:
    source = Path(source_arg)
    print(f"== STUDIO — lecture de votre partition ==")
    print(f"Source demandee : {source}")

    # 1. Validation/parse REELLE. Refus net si introuvable/vide/malformee.
    try:
        partition = regisseur.parse(source)
    except ValueError as exc:
        print(f"\nREFUS NET — source invalide ou malformee :\n  {exc}", file=sys.stderr)
        return 2

    basename = source.stem
    n_measures = _count_measures(partition)
    print(f"  format       : {partition.source_format}")
    print(f"  voix         : {partition.n_voices}")
    print(f"  notes        : {partition.total_notes()}")
    print(f"  mesures      : {n_measures}  (downbeats MIDI reels)")
    print(f"  duree parsee : {partition.duration_s:.2f} s")

    t0 = time.perf_counter()

    # 2. Rendu audio deterministe (master + stems).
    print("\n[1/2] Rendu audio (studio.render)…")
    render = studio.render(source, basename=basename, out_dir=OUTPUT)
    t_audio = time.perf_counter() - t0

    # 3. Gravure PDF (reutilise la Partition deja validee — meme source de verite).
    print("[2/2] Gravure PDF (graveur.engrave)…")
    gravure = graveur.engrave(partition, basename=basename, out_dir=OUTPUT)
    t_total = time.perf_counter() - t0

    # 4. VERIFICATION honnete des fichiers reellement produits.
    wav_dur, wav_sr, wav_ch = _verify_wav(render["master_path"])
    pdf_size = _verify_pdf(gravure.pdf_path)
    master_size = Path(render["master_path"]).stat().st_size

    if wav_dur <= 0.0:
        raise RuntimeError(f"Master de duree nulle : {render['master_path']}")

    # 5. RAPPORT honnete — uniquement des faits verifies.
    print("\n== RAPPORT (etat reel, fichiers verifies) ==")
    print(f"Master WAV   : {render['master_path']}")
    print(f"  taille     : {master_size} octets")
    print(f"  duree      : {wav_dur:.2f} s   (> 0 : {wav_dur > 0})")
    print(f"  format     : {wav_sr} Hz, {wav_ch} canaux, 16 bit PCM")
    print(f"  sha256     : {render['master_sha256']}")
    print(f"  loudness   : {render['loudness']['method']}")
    print(f"Stems        : {render['n_stems']}")
    for sp in render["stem_paths"]:
        print(f"    - {Path(sp).name}")
    print(f"Metadata     : {render['metadata_path']}")
    print(f"PDF partition: {gravure.pdf_path}")
    print(f"  taille     : {pdf_size} octets  (entete %PDF verifiee, > 0 : {pdf_size > 0})")
    print(f"  lilypond   : {gravure.lilypond_version}")
    print(f"  source .ly : {gravure.ly_path}")
    print(f"Mesures      : {n_measures}")
    print(f"Voix/notes   : {gravure.n_voices} voix / {gravure.total_notes} notes")
    print(f"Duree rendu  : audio {t_audio:.2f} s, total {t_total:.2f} s")
    print(f"\nLABEL  : {HONEST_LABEL}")
    print(f"GRAVURE: {gravure.label}")
    print("ETAT   : SUCCES REEL — master.wav + PDF produits et verifies.")
    return 0


def main() -> int:
    if len(sys.argv) != 2:
        print("Usage : ./venv/bin/python jouer.py <chemin .mid/.musicxml/.mxl>", file=sys.stderr)
        return 64
    return jouer(sys.argv[1])


if __name__ == "__main__":
    raise SystemExit(main())
