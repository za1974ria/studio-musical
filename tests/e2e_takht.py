#!/usr/bin/env python3
"""e2e_takht.py — preuve bout-en-bout, par rendu REEL, qu'une partition takht
4 voix (oud/ney/kanun/darbuka) traverse studio.render() et produit 4 stems NON
silencieux avec les bons timbres ArabTurk, sans regression GM.

REGLE ABSOLUE : zero chiffre fabrique. Toute valeur affichee (pic, RMS, samples,
sha256) provient d'une mesure fluidsynth/soundfile reelle effectuee dans ce script.
Aucun statut simule : si une etape echoue, on declare l'echec avec le message reel.

Le script :
  1. construit un .mid takht via mido (ticks_per_beat=480, tempo 120, 4 voix
     nommees EXACTEMENT oud/ney/kanun/darbuka ; darbuka is_drum) ;
  2. verifie le round-trip pretty_midi (noms + is_drum) AVANT rendu ;
  3. appelle studio.studio.render() SANS profil_expressif ;
  4. lit le metadata exporte (n_voices==4, total_notes coherent) ;
  5. mesure pic/RMS/samples de chaque stem WAV, ASSERT pic>0 ;
  6. controle negatif GM : meme .mid mais voix anonymes (name="") -> pas de
     mapping maghrebin -> compare chaque stem nomme a son homologue GM (sha256) ;
  7. sonde fluidsynth en direct (stderr) pour signaler tout "No preset found" ;
  8. affiche un VERDICT honnete OK/FAIL avec la raison exacte.

Ne modifie ni dispatcher.py ni pupitre.py ni studio.py. Ne committe rien.
"""

from __future__ import annotations

import hashlib
import subprocess
import sys
import tempfile
from pathlib import Path

# --- chemin du repo : ce script est dans tests/, le package studio est a la racine.
REPO_ROOT = Path(__file__).resolve().parent.parent
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

import mido  # noqa: E402
import numpy as np  # noqa: E402
import pretty_midi  # noqa: E402
import soundfile as sf  # noqa: E402

from studio import dispatcher, studio, technicien  # noqa: E402

TPB = 480           # ticks_per_beat impose
TEMPO_BPM = 120     # tempo impose
VELOCITY = 100

# Ordre stable des voix takht (== ordre des pistes en sortie du dispatcher).
# Chaque voix : nom exact, canal MIDI, programme GM de base, is_drum.
# Les programmes GM ci-dessous ne servent qu'au controle negatif (voix anonyme) :
# pour la voix NOMMEE, le dispatcher ecrase program/banque par le preset ArabTurk.
VOICES = [
    {"name": "oud",     "channel": 0, "gm_program": 40, "is_drum": False},
    {"name": "ney",     "channel": 1, "gm_program": 73, "is_drum": False},
    {"name": "kanun",   "channel": 2, "gm_program": 46, "is_drum": False},
    {"name": "darbuka", "channel": 9, "gm_program": 0,  "is_drum": True},
]

# Phrases courtes par voix : (pitch, start_beat, dur_beat). Durees reelles
# variees, presence de silences (gaps) -> pas toutes time=0, rien de contigu.
PHRASES = {
    "oud":     [(62, 0.00, 0.50), (64, 0.50, 0.50), (65, 1.00, 1.00),
                (64, 2.00, 0.50), (62, 2.75, 0.75)],                      # 5 notes
    "ney":     [(69, 0.00, 1.00), (71, 1.00, 0.50), (72, 1.75, 0.75),
                (71, 3.00, 1.00)],                                        # 4 notes
    "kanun":   [(60, 0.00, 0.25), (64, 0.25, 0.25), (67, 0.50, 0.50),
                (72, 1.00, 0.50), (67, 1.75, 0.75)],                      # 5 notes
    "darbuka": [(60, 0.00, 0.25), (62, 0.50, 0.25), (60, 1.00, 0.25),
                (64, 1.50, 0.25), (60, 2.00, 0.25), (62, 2.50, 0.50)],    # 6 notes
}

EXPECTED_TOTAL_NOTES = sum(len(p) for p in PHRASES.values())  # 20, derive (non code en dur)


def _beat_to_tick(beat: float) -> int:
    return int(round(beat * TPB))


def _emit_track(name: str, channel: int, gm_program: int, named: bool) -> mido.MidiTrack:
    """Construit une MidiTrack mono pour une voix.

    named=True  -> track_name = nom maghrebin (declenche le mapping ArabTurk).
    named=False -> aucun track_name (pretty_midi laisse inst.name="" -> GM pur).
    """
    tr = mido.MidiTrack()
    if named:
        tr.append(mido.MetaMessage("track_name", name=name, time=0))
    tr.append(mido.Message("program_change", channel=channel, program=gm_program, time=0))

    # Evenements en temps absolu, puis conversion en delta. A tick egal, le
    # note_off passe AVANT le note_on (priorite 0 < 1) -> pas de chevauchement.
    events = []  # (abs_tick, priorite, message)
    for pitch, start_beat, dur_beat in PHRASES[name]:
        on = _beat_to_tick(start_beat)
        off = _beat_to_tick(start_beat + dur_beat)
        events.append((on, 1, mido.Message("note_on", channel=channel,
                                            note=pitch, velocity=VELOCITY)))
        events.append((off, 0, mido.Message("note_off", channel=channel,
                                             note=pitch, velocity=0)))
    events.sort(key=lambda e: (e[0], e[1]))

    prev = 0
    for abs_tick, _prio, msg in events:
        msg.time = abs_tick - prev
        prev = abs_tick
        tr.append(msg)
    return tr


def build_takht_midi(path: Path, named: bool) -> None:
    """Ecrit un .mid takht 4 voix via mido. Track 0 = conducteur (tempo seul)."""
    mid = mido.MidiFile(ticks_per_beat=TPB)

    conductor = mido.MidiTrack()
    conductor.append(mido.MetaMessage("set_tempo",
                                      tempo=mido.bpm2tempo(TEMPO_BPM), time=0))
    mid.tracks.append(conductor)

    for v in VOICES:
        mid.tracks.append(_emit_track(v["name"], v["channel"], v["gm_program"], named))

    mid.save(str(path))


def assert_roundtrip(path: Path, expect_named: bool) -> list:
    """Verifie que pretty_midi relit 4 instruments avec les bons noms/is_drum.

    Retourne la liste des instruments non-vides (ordre source). Leve AssertionError
    avec un message exact si le round-trip casse (sinon le mapping serait illusoire).
    """
    pm = pretty_midi.PrettyMIDI(str(path))
    insts = [i for i in pm.instruments if i.notes]
    if len(insts) != 4:
        raise AssertionError(
            f"round-trip pretty_midi: {len(insts)} instruments non-vides, attendu 4"
        )
    for inst, v in zip(insts, VOICES):
        if bool(inst.is_drum) != v["is_drum"]:
            raise AssertionError(
                f"round-trip is_drum: voix '{v['name']}' is_drum={inst.is_drum}, "
                f"attendu {v['is_drum']}"
            )
        got = (inst.name or "").strip().lower()
        want = v["name"] if expect_named else ""
        if got != want:
            raise AssertionError(
                f"round-trip nom: voix attendue '{want}' mais pretty_midi lit "
                f"'{inst.name}' (is_drum={inst.is_drum})"
            )
    return insts


def measure_wav(path: str) -> dict:
    """Mesure REELLE d'un stem : pic, RMS, samples, sha256 du fichier."""
    audio, sr = sf.read(path, dtype="float64", always_2d=False)
    mono = audio.mean(axis=1) if audio.ndim == 2 else audio
    peak = float(np.max(np.abs(mono))) if mono.size else 0.0
    rms = float(np.sqrt(np.mean(np.square(mono)))) if mono.size else 0.0
    sha = hashlib.sha256(Path(path).read_bytes()).hexdigest()
    return {
        "path": path,
        "name": Path(path).name,
        "samples": int(mono.shape[0]),
        "sample_rate": int(sr),
        "peak": peak,
        "rms": rms,
        "sha256": sha,
    }


def probe_preset(fluidsynth_bin: str, sf2_path: str, voice: dict, work: Path) -> dict:
    """Sonde fluidsynth EN DIRECT pour la voix maghrebine : reproduit la recette
    du dispatcher (CC0=banque puis program_change, sur le bon canal) sur une note,
    et CAPTURE stderr pour detecter un 'No preset found'.

    Mesure independante et honnete (le pipeline avale stderr en succes).
    """
    sf_name, bank, prog = dispatcher.INSTRUMENTS_MAGHREBINS[voice["name"]]
    # Le dispatcher force is_drum=False pour TOUTE voix maghrebine (les presets
    # 020-xxx sont melodiques, joues par hauteur, pas des kits canal-10). pupitre
    # ecrit donc ces voix sur un canal MELODIQUE. La sonde doit reproduire CE
    # comportement reel post-dispatch : on rend sur le canal 0 (melodique), jamais
    # le canal 9 — sinon fluidsynth forcerait la banque 128 et la sonde testerait
    # un scenario que le pipeline ne produit plus.
    ch = 0
    mid_path = work / f"probe_{voice['name']}.mid"
    wav_path = work / f"probe_{voice['name']}.wav"

    mid = mido.MidiFile(ticks_per_beat=TPB)
    tr = mido.MidiTrack()
    mid.tracks.append(tr)
    tr.append(mido.MetaMessage("set_tempo", tempo=mido.bpm2tempo(TEMPO_BPM), time=0))
    tr.append(mido.Message("control_change", channel=ch, control=0, value=bank, time=0))
    tr.append(mido.Message("program_change", channel=ch, program=prog, time=0))
    tr.append(mido.Message("note_on", channel=ch, note=60, velocity=VELOCITY, time=0))
    tr.append(mido.Message("note_off", channel=ch, note=60, velocity=0, time=TPB))
    mid.save(str(mid_path))

    cmd = [fluidsynth_bin, "-ni", "-F", str(wav_path), "-r",
           str(technicien.SAMPLE_RATE), "-g", "0.8", "-R", "0", "-C", "0",
           sf2_path, str(mid_path)]
    proc = subprocess.run(cmd, capture_output=True, text=True, timeout=600)
    blob = (proc.stdout + proc.stderr)
    # Detection PRECISE : on ne retient que les "No preset found" qui referencent
    # le PROGRAMME REELLEMENT joue par cette voix (prog=<prog>). On ignore ainsi le
    # bruit d'init de fluidsynth (warnings bank=0 prog=0 sur les 16 canaux au load,
    # propres a une SF2 specialisee sans preset GM bank-0) qui ne concerne aucune
    # de nos notes. Cela evite tout FAUX positif sur les voix qui sonnent vraiment.
    no_preset_lines = [ln.strip() for ln in blob.splitlines()
                       if "no preset" in ln.lower() and f"prog={prog}]" in ln]
    peak = 0.0
    if wav_path.exists():
        a, _sr = sf.read(str(wav_path), dtype="float64", always_2d=False)
        m = a.mean(axis=1) if a.ndim == 2 else a
        peak = float(np.max(np.abs(m))) if m.size else 0.0
    return {
        "voice": voice["name"],
        "bank": bank,
        "program": prog,
        "channel": ch,
        "soundfont": sf_name,
        "rc": proc.returncode,
        "probe_peak": peak,
        "no_preset_lines": no_preset_lines,
        "stderr_tail": proc.stderr.strip().splitlines()[-3:] if proc.stderr.strip() else [],
    }


def render_variant(named: bool, tmp: Path, tag: str) -> dict:
    """Construit le .mid (named/anonyme), verifie le round-trip, rend via
    studio.render(), retourne {result, stems_mesures, mid_path}."""
    mid_path = tmp / f"takht_{tag}.mid"
    build_takht_midi(mid_path, named=named)
    assert_roundtrip(mid_path, expect_named=named)

    out_dir = tmp / f"out_{tag}"
    result = studio.render(mid_path, out_dir=out_dir)
    stems = [measure_wav(p) for p in result["stem_paths"]]
    return {"result": result, "stems": stems, "mid_path": str(mid_path)}


def main() -> int:
    print("=" * 78)
    print("E2E TAKHT — preuve par rendu fluidsynth REEL (zero chiffre fabrique)")
    print("=" * 78)

    deps = technicien.check_dependencies()
    fs = deps["fluidsynth"]
    sfdep = deps["soundfont"]
    print(f"[deps] fluidsynth: present={fs['present']} path={fs['path']}")
    print(f"[deps]            version={fs['version']}")
    print(f"[deps] soundfont GM: present={sfdep['present']} path={sfdep['path']}")
    arabturk = REPO_ROOT / "soundfonts" / "ArabTurk.sf2"
    print(f"[deps] ArabTurk.sf2: present={arabturk.is_file()} path={arabturk}")
    print(f"[plan] phrases: " + ", ".join(
        f"{n}={len(p)}n" for n, p in PHRASES.items()) +
        f" | total attendu={EXPECTED_TOTAL_NOTES}")
    print()

    failures = []  # raisons exactes d'echec

    with tempfile.TemporaryDirectory(prefix="e2e_takht_") as td:
        tmp = Path(td)

        # ---------------------------------------------------------------- NOMME
        print("-" * 78)
        print("[1] RENDU TAKHT NOMME (oud/ney/kanun/darbuka -> mapping ArabTurk)")
        print("-" * 78)
        try:
            named = render_variant(True, tmp, "named")
        except Exception as exc:  # noqa: BLE001 — on rapporte l'echec reel
            print(f"  ECHEC rendu nomme: {exc!r}")
            print("\nVERDICT: FAIL — le rendu takht nomme a leve une exception (ci-dessus).")
            return 1

        src = named["result"]["source"]
        print(f"  metadata n_voices = {src['n_voices']} (attendu 4)")
        print(f"  metadata total_notes = {src['total_notes']} (attendu {EXPECTED_TOTAL_NOTES})")
        if src["n_voices"] != 4:
            failures.append(f"n_voices={src['n_voices']} != 4")
        if src["total_notes"] != EXPECTED_TOTAL_NOTES:
            failures.append(
                f"total_notes={src['total_notes']} != {EXPECTED_TOTAL_NOTES}")

        print("  stems (mesures soundfile reelles) :")
        for s in named["stems"]:
            print(f"    - {s['name']}")
            print(f"        pic={s['peak']:.6f}  RMS={s['rms']:.6f}  "
                  f"samples={s['samples']}  sr={s['sample_rate']}")
            print(f"        sha256={s['sha256']}")
            if s["peak"] <= 0.0:
                failures.append(
                    f"stem NOMME silencieux (pic<=0): {s['name']} "
                    f"-> echec de mapping/preset")

        # --------------------------------------------------- CONTROLE NEGATIF GM
        print()
        print("-" * 78)
        print("[2] CONTROLE NEGATIF GM (memes notes, voix anonymes name='' -> GM pur)")
        print("-" * 78)
        try:
            anon = render_variant(False, tmp, "gm")
        except Exception as exc:  # noqa: BLE001
            print(f"  ECHEC rendu GM: {exc!r}")
            failures.append(f"rendu GM anonyme a echoue: {exc!r}")
            anon = None

        if anon is not None:
            print("  stems GM (mesures soundfile reelles) :")
            for s in anon["stems"]:
                print(f"    - {s['name']}: pic={s['peak']:.6f}  RMS={s['rms']:.6f}  "
                      f"samples={s['samples']}")

            print()
            print("  comparaison par voix (stem NOMME vs stem GM, meme ordre) :")
            n = min(len(named["stems"]), len(anon["stems"]))
            for i in range(n):
                a = named["stems"][i]
                b = anon["stems"][i]
                voice = VOICES[i]["name"] if i < len(VOICES) else f"idx{i}"
                differ = a["sha256"] != b["sha256"]
                print(f"    - {voice}: nomme.pic={a['peak']:.6f} gm.pic={b['peak']:.6f} "
                      f"| sha256 {'DIFFERENT' if differ else 'IDENTIQUE'}")
                if not differ:
                    failures.append(
                        f"voix '{voice}': stem nomme IDENTIQUE au stem GM "
                        f"(sha256 egal) -> le mapping ArabTurk n'agit pas")

        # --------------------------------------------------------- SONDE PRESET
        print()
        print("-" * 78)
        print("[3] SONDE FLUIDSYNTH DIRECTE (detection 'No preset found' par voix)")
        print("-" * 78)
        fs_bin = fs["path"]
        if not fs_bin:
            failures.append("fluidsynth introuvable pour la sonde preset")
        else:
            for v in VOICES:
                pr = probe_preset(fs_bin, str(arabturk), v, tmp)
                warn = " <-- 'No preset found' !" if pr["no_preset_lines"] else ""
                print(f"    - {pr['voice']}: {pr['soundfont']} bank={pr['bank']} "
                      f"prog={pr['program']} ch={pr['channel']} rc={pr['rc']} "
                      f"probe_pic={pr['probe_peak']:.6f}{warn}")
                if pr["no_preset_lines"]:
                    for ln in pr["no_preset_lines"]:
                        print(f"        fluidsynth: {ln}")
                    failures.append(
                        f"voix '{pr['voice']}': fluidsynth signale 'No preset found' "
                        f"(bank={pr['bank']} prog={pr['program']})")

        # ------------------------------------------------------------- VERDICT
        print()
        print("=" * 78)
        if not failures:
            print("VERDICT: OK")
            print("  - 4 voix takht traversent studio.render() ;")
            print("  - les 4 stems NOMMES sont NON silencieux (pic>0, mesure reelle) ;")
            print("  - chaque stem nomme DIFFERE de son homologue GM (sha256) : le")
            print("    mapping ArabTurk agit reellement ;")
            print("  - aucune voix ne declenche 'No preset found'.")
            return 0
        print(f"VERDICT: FAIL — {len(failures)} probleme(s) :")
        for r in failures:
            print(f"  - {r}")
        return 1


if __name__ == "__main__":
    sys.exit(main())
