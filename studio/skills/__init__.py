"""skills/ — perfectionneurs optionnels du studio (opt-in, isoles du socle).

ETAT REEL DU CODE (7 skills implementes, chacun avec son test dedie vert) :

  - bibliothecaire (bibliothecaire.py) : opt-in / isole.
  - chef           (chef.py)           : opt-in / isole.
  - compositeur    (compositeur.py)    : opt-in / isole.
  - correcteur     (correcteur.py)     : opt-in / isole.
  - graveur        (graveur.py)        : opt-in / isole ; appele avec
                                         enabled=False -> leve RuntimeError
                                         (rien grave sans demande explicite).
  - importateur    (importateur.py)    : opt-in / isole (pont MuseScore).
  - traducteur     (traducteur.py)     : opt-in / isole.

"opt-in / isole" = rien dans le socle de rendu audio (studio.studio) n'importe
ni n'appelle ces modules. Importer ce package ne modifie jamais le comportement
deterministe du moteur. Voir README.md pour le detail de chaque contrat.
"""
