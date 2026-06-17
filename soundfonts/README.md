# soundfonts/ — soundfonts custom du studio

Déposez ici vos fichiers SoundFont `.sf2` personnalisés (par exemple un kit de
timbres maghrébins). Le système les détecte **automatiquement**, sans aucune
modification de code.

## Règles

- **Un fichier = une soundfont nommée.** Le nom de fichier *sans extension* devient
  le nom de la soundfont dans le registre.
  Exemple : `soundfonts/maghreb.sf2` → soundfont nommée `maghreb`.
- La détection est **réelle** : une soundfont n'apparaît au registre que si le
  fichier `.sf2` existe vraiment sur le disque (`present` testé par `is_file()`).
  Aucun « vert supposé », aucune entrée fantôme.
- Le nom réservé **`gm`** désigne toujours la soundfont General MIDI système
  (FluidR3_GM.sf2 ou TimGM6mb.sf2), résolue par `technicien.find_soundfont()` et
  référencée *par chemin*. FluidR3 (148 Mo) n'est **jamais** copié ici. Un fichier
  local nommé `gm.sf2` n'écrase pas ce GM système.

## Côté code

- `technicien.registre_soundfonts()` → registre nommé `{nom: {nom, chemin, present, origine}}`.
- `technicien.resoudre_soundfont(nom)` → chemin SF2 réel ; repli honnête sur le GM
  par défaut si `nom` vaut `None`, `"gm"`, ou est inconnu (jamais d'exception).
- `GET /api/soundfonts` (lecture seule) expose le registre + le nombre de presets
  réellement lus de chaque SF2.

Aujourd'hui, aucun `.sf2` custom n'est fourni : seul `gm` figure au registre.
Ce dossier est versionné vide (via `.gitkeep`) pour accueillir vos dépôts futurs.
