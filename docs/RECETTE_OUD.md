# RECETTE OUD (ArabTurk.sf2)

Recette figee et validee par rendu reel le 2026-06-20.
Toutes les valeurs ci-dessous proviennent de rendus fluidsynth mesures dans ce passage (aucun chiffre fabrique).

## Cible

- SF2 : `/home/studio/studio-musical/soundfonts/ArabTurk.sf2`
- fluidsynth : `/usr/bin/fluidsynth` version 2.3.4
- Preset Oud REEL : banque 20, programme 25 (`020-025 Oud (Bright)`).
- ATTENTION : la banque 20 ne contient PAS de programme 0. Le programme Oud est 25, pas 0.

## Convention Bank Select (Option A : MSB)

Pour cibler la banque N de ArabTurk avec fluidsynth 2.3.4 en mode bank-select par defaut (`gs`) :

- Ecrire `control_change` **CC0 = N** (MSB de banque).
- Le LSB **CC32 est IGNORE** par fluidsynth en mode `gs`. Ne pas compter dessus.
- Puis `program_change` program = numero de preset (25 pour Oud).

Ordre exact sur le canal 0 : `control_change CC0=20` puis `program_change program=25` puis les notes.

Piege mesure : la combinaison `CC0=0, CC32=20` (LSB seul) produit un SILENCE total (pic 0.0),
car en mode `gs` la banque reste 0 et le programme 25 ny existe pas. Voir warning fluidsynth
`No preset found on channel 0 [bank=0 prog=25]`.

## Flags fluidsynth (offline, identiques au pipeline)

```
/usr/bin/fluidsynth -ni -F out.wav -r 44100 -g 0.8 -R 0 -C 0 <sf2> <mid>
```

## Preuve de rendu Oud (mesuree le 2026-06-20)

MIDI mono via mido : tempo 120, `control_change CC0=20`, `program_change program=25`,
phrase de 5 notes (60, 62, 64, 65, 67), 240 ticks par note, ticks_per_beat=480.

- WAV : 165440 frames, 2 canaux, sr 44100, duree 3.7515 s, 661804 octets.
- Pic absolu : **0.705780029296875** (strictement > 0 -> NON silencieux).
- RMS : **0.0684091046998093**.
- Warning preset : aucun pour prog 25 (preset trouve sur la banque 20).

## Preuve de non-regression GM (mesuree le 2026-06-20)

But : prouver quajouter `CC0=0` sur du GM (banque 0, programme 0) ne change RIEN au rendu,
donc aucun risque de regression sur la suite de tests verte existante.

- SF2 GM : `/usr/share/sounds/sf2/FluidR3_GM.sf2` (via `technicien.resoudre_soundfont(None)`).
- Meme phrase, program 0, deux rendus : (a) SANS control_change, (b) AVEC `CC0=0`.
- sha256 (a) SANS CC0 : `b1fc0040c9b7ad2439dcee471b8167aff8609b5f5c123bb7cdeb41ab0ac76024`
- sha256 (b) AVEC CC0=0 : `b1fc0040c9b7ad2439dcee471b8167aff8609b5f5c123bb7cdeb41ab0ac76024`
- Verdict : **IDENTIQUE** (les deux WAV ont le meme hash, 732972 octets chacun).

## Reproduire

- Oud : `venv/bin/python3 verify_recette_oud.py` (a la racine du repo).
- Non-regression GM : `venv/bin/python3 /tmp/verify_gm_noregress.py`.

Note : ce passage NE MODIFIE PAS le pipeline (dispatcher.py, pupitre.py, studio.py).
