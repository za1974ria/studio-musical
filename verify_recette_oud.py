import sys, os, subprocess
import mido
import numpy as np
import soundfile as sf

SF2 = "soundfonts/ArabTurk.sf2"
SR = 44100
OUD_BANK = 20
OUD_PROG = 25
TPB = 480
NOTES = [60, 62, 64, 65, 67]
NOTE_TICKS = 240

def build_midi(path):
    mid = mido.MidiFile(ticks_per_beat=TPB)
    tr = mido.MidiTrack()
    mid.tracks.append(tr)
    tr.append(mido.MetaMessage("set_tempo", tempo=mido.bpm2tempo(120), time=0))
    tr.append(mido.Message("control_change", channel=0, control=0, value=OUD_BANK, time=0))
    tr.append(mido.Message("program_change", channel=0, program=OUD_PROG, time=0))
    for n in NOTES:
        tr.append(mido.Message("note_on", channel=0, note=n, velocity=100, time=0))
        tr.append(mido.Message("note_off", channel=0, note=n, velocity=0, time=NOTE_TICKS))
    tr.append(mido.MetaMessage("end_of_track", time=480))
    mid.save(path)

def render(mid_path, wav_path):
    cmd = ["/usr/bin/fluidsynth", "-ni", "-F", wav_path, "-r", str(SR), "-g", "0.8", "-R", "0", "-C", "0", SF2, mid_path]
    res = subprocess.run(cmd, capture_output=True, text=True)
    return cmd, res

def analyze(wav_path):
    audio, sr = sf.read(wav_path)
    mono = audio.mean(axis=1) if audio.ndim > 1 else audio
    peak = float(np.max(np.abs(mono)))
    rms = float(np.sqrt(np.mean(np.square(mono))))
    dur = len(mono) / float(sr)
    return peak, rms, dur, sr, audio.shape

def main():
    print("=== VERIFICATION RECETTE OUD - Option A (CC0=banque, MSB) ===")
    print("SF2:", SF2, "| SR:", SR)
    print("Convention: control_change CC0 =", OUD_BANK, "puis program_change program =", OUD_PROG)
    mid_path = "/tmp/oud_optionA.mid"
    wav_path = "/tmp/oud_optionA.wav"
    build_midi(mid_path)
    cmd, res = render(mid_path, wav_path)
    if res.returncode != 0:
        print("ECHEC: fluidsynth rc=" + str(res.returncode))
        print("CMD:", " ".join(cmd))
        print(res.stderr)
        sys.exit(1)
    if not os.path.exists(wav_path) or os.path.getsize(wav_path) == 0:
        print("ECHEC: WAV absent ou vide -> " + wav_path)
        sys.exit(1)
    peak, rms, dur, sr, shape = analyze(wav_path)
    warns = [l for l in res.stderr.splitlines() if "prog=" + str(OUD_PROG) in l]
    print("")
    print("--- RESULTAT ---")
    print("  preset    : banque " + str(OUD_BANK) + ", programme " + str(OUD_PROG) + " (Oud Bright)")
    print("  MIDI      :", mid_path)
    print("  WAV       :", wav_path, "(" + str(os.path.getsize(wav_path)) + " octets, shape=" + str(shape) + ", sr=" + str(sr) + ")")
    print("  duree (s) :", round(dur, 4))
    print("  PIC abs   :", peak)
    print("  RMS       :", rms)
    if warns:
        print("  WARN prog25:", warns[0].strip())
    else:
        print("  WARN prog25: (aucun -> preset trouve sur la banque ciblee)")
    print("")
    if peak > 0.0:
        print("VERDICT: NON SILENCIEUX (pic > 0) -> Option A valide pour la banque 20")
    else:
        print("VERDICT: SILENCE (pic = 0) -> ECHEC reel, STOP")
        sys.exit(2)

if __name__ == "__main__":
    main()
