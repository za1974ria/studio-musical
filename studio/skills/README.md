# skills/ — contrat des skills perfectionneurs (Phase 0 : contrat seul, AUCUNE implementation)

Un **skill** est un module optionnel, branchable, qui *perfectionne* un rendu sans
jamais casser le socle deterministe. En phase 0 ce dossier est **vide de code** :
seul le contrat ci-dessous fait foi. Rien ici n'est appele par le pipeline.

## Contrat d'un skill

Un skill DOIT respecter ces invariants :

1. **Entree / sortie de meme type.** Un skill prend soit une `Partition`
   (`studio.regisseur.Partition`), soit une liste de `Stem`
   (`studio.pupitre.Stem`), et retourne **le meme type**. Il ne change jamais la
   nature de l'objet qui traverse le pipeline.

2. **Opt-in.** Aucun skill ne s'active par defaut. Le rendu de base
   (`studio.studio.render`) doit produire exactement le meme resultat qu'un skill
   soit installe ou non, tant qu'il n'est pas explicitement demande.

3. **Desactivable.** Tout skill expose un interrupteur (`enabled: bool`) et, une
   fois desactive, est strictement equivalent a l'identite : `skill(x) == x`.

4. **Honnetete.** Un skill ne fabrique jamais de donnee non ecrite dans la
   partition. Il ne simule pas un statut. S'il echoue, il leve une exception ;
   il ne renvoie jamais un resultat partiel deguise en succes.

5. **Determinisme preserve.** Un skill activé doit rester reproductible au hash :
   meme entree + meme configuration => meme sortie. Aucun aleatoire non graine.

6. **Instrumental pur.** Aucun skill n'introduit de voix ni de chant. Le studio
   reste un orchestre instrumental.

### Interface de reference (cible, non implementee en phase 0)

```python
class Skill(Protocol):
    name: str
    enabled: bool
    def applies_to(self) -> str: ...        # "partition" | "stems"
    def process(self, obj): ...             # meme type en entree et en sortie
```

## Etat des skills

> **🎻 maestro — orchestrateur de bout en bout** (`tools/maestro.py`). Enchaîne
> TOUTE la chaîne du studio à partir d'UNE intention en français libre, en UNE
> commande, en rapportant chaque étape :
> `intention → [1/4] traducteur → [2/4] compositeur → [3/4] correcteur →
> [4/4] chef → RENDU (jouer.py : audio master + stems + PDF)`. Il **réutilise** les
> skills et `jouer.jouer()` (aucune duplication de la logique de rendu). Rapport
> unifié étape par étape ; toute étape qui échoue **arrête la chaîne** avec un
> message clair (code de sortie ≠ 0). **Déterministe** : même intention ⇒ mêmes
> SHA256 (composé + interprété). Preuve intégrée : la version finale a 0 faute
> harmonique et le chef ne change **0 hauteur** entre composé et interprété.
> Usage : `./venv/bin/python tools/maestro.py --nom ma_piece "mélancolique, lent,
> tension qui monte puis se résout"`. Sorties : `input/<nom>.mid`,
> `input/<nom>_interprete.mid`, `output/<nom>_interprete_master.wav` + stems +
> `output/<nom>_interprete_partition.pdf`. API testable :
> `maestro.executer(intention, nom, rendu=True) -> dict`.

- **graveur** — ✅ **IMPLÉMENTÉ** (`graveur.py`). Grave une partition
  (`.mid`/`.musicxml`/`.mxl` ou `Partition` déjà parsée) en **PDF de notation** :
  music21 → LilyPond (`.ly` conservé) → PDF via `/usr/bin/lilypond`. Opt-in,
  désactivable (`enabled=False`), lève une `RuntimeError` explicite si lilypond
  est absent — sans jamais toucher au moteur de rendu audio Phase 0.
  `graveur.check_available() -> (bool, detail)`. Label honnête apposé (tagline
  visible sur le PDF) : *« GRAVURE NOTATIONNELLE — LilyPond 2.24.3 — FIDÈLE À LA
  PARTITION SOURCE »*. Sortie : `output/<nom>_partition.pdf` + `<nom>_partition.ly`.

- **compositeur** — ✅ **IMPLÉMENTÉ** (`compositeur.py`). Skill **générateur**
  (opt-in, isolé sous `skills/`, n'importe rien du socle audio) : compose une pièce
  algorithmique multi-voix HARMONIQUEMENT JUSTE pour un **ENSEMBLE paramétrable**
  et l'écrit en MIDI dans `input/`, prête pour `jouer.py`. Une suite déterministe
  (Fibonacci par défaut, graine paramétrable) pilote le MOUVEMENT mélodique, mais
  chaque note est CONTRAINTE à une pitch-class de l'accord de sa mesure (zéro
  frottement) ; les pupitres de rôle **basse** tiennent la fondamentale et la
  cadence finale des pupitres **mélodie** retombe sur la fondamentale de l'accord
  conclusif. **Ensembles** : un ensemble est une donnée lisible —
  liste de **pupitres** `(nom, programme GM, rôle ∈ {mélodie, intérieure, basse},
  registre (lo,hi), rythme)`. La même logique (Fibonacci contraint, basse =
  fondamentale, cadence, vérif 0 faute) s'applique à CHAQUE pupitre, quel que soit
  leur nombre. Ensembles fournis : `QUATUOR_CORDES` (**défaut**, Violon I/II GM40,
  Alto GM41, Violoncelle GM42 — **rétro-compatible au bit près**), `TRIO_CORDES`
  (Violon, Alto, Violoncelle), `QUINTETTE_CORDES` (2 Violons, Alto, Violoncelle,
  Contrebasse GM43), `PIANO` (clavier GM0 en 3 voix main droite/médium/gauche),
  `CORDES_ET_FLUTE` (quatuor + Flûte GM73 en mélodie aiguë), `BOIS` (Flûte GM73,
  Hautbois GM68, Clarinette GM71, Basson GM70). `composer(..., ensemble=…)` ;
  `decrire_ensemble(ens)` et le registre `ENSEMBLES` (clé -> ensemble) exposent la
  liste des pupitres. Grille
  d'accords claire `[(nom, {pitch_classes}), …]`, défaut ré mineur :
  `Dm Gm A Dm Bb Gm A Dm`.

  **SIGNATURES RYTHMIQUES** — `composer(..., signature=(num, den), rythme=None)`.
  La signature (défaut `(4, 4)`) est **encodée dans le MIDI**
  (`pretty_midi.TimeSignature`) : `get_downbeats()` rend alors les **vraies**
  frontières de mesure, et TOUTE assignation note→mesure (compositeur, correcteur,
  chef) lit ces downbeats réels — jamais un calcul figé sur 4 temps. Chaque rôle a
  un **pattern d'évènements `(offset, durée)` en temps qui remplit exactement la
  mesure** (somme = `num × 4 / den` noires). Signatures supportées :
  `(4,4)` (noires/blanches/ronde — **inchangé, rétro-compat au bit près**),
  `(3,4)` valse oum-pa-pa (basse temps 1, accords légers temps 2-3),
  `(6,8)` deux temps pointés (mélodie en six croches, basse noire-pointée),
  `(2,4)` marche à deux temps. Une signature inconnue lève `ValueError`.

  **RYTHMES VIVANTS** — `rythme="syncopé"` ou `"balancé"` : remplacent les noires
  plates des voix non-basse par des motifs **animés mais alignés sur des positions
  nettes** (demi-temps, aucune dérive flottante), toujours **contraints à
  l'accord**. Définis comme fonctions du nombre de temps → s'adaptent à toute
  signature. `(4,4)` + `rythme=None` reste l'**octet historique**. La consommation
  de Fibonacci reste déterministe (ordre fixe pupitres × évènements, `n_pas`
  recompté sur les patterns réels). La `Composition` rapporte `signature` et
  `rythme_vivant`. **Honnêteté vérifiée** : après écriture, le module RELIT
  le MIDI et contrôle que 100 % des notes tombent dans l'accord de leur mesure
  (index de mesure réel via les downbeats du fichier, jamais un calcul de temps
  flottant) ; une seule faute lève une `RuntimeError` explicite — jamais de faux
  « 0 frottement ». **Déterministe au bit près** : même
  `(tonalite, grille, graine, nb_mesures, tempo)` ⇒ MIDI identique au SHA256.
  Sortie : `input/<nom>.mid` + dict honnête `(chemin, voix, notes, mesures,
  fautes_harmoniques=0, sha256)`. CLI : `tools/composer_cli.py`. Ce skill *génère*
  une source (Partition d'entrée du pipeline) plutôt que de perfectionner un objet
  qui le traverse ; il respecte les invariants d'honnêteté, de déterminisme et
  d'instrumental pur du contrat.

- **traducteur** — ✅ **IMPLÉMENTÉ** (`traducteur.py`). **Étage 2 du compositeur** :
  un TRADUCTEUR D'INTENTION transparent posé AU-DESSUS du moteur déterministe.
  L'utilisateur décrit son intention en **français libre**
  (« mélancolique, lent, tension qui monte puis se résout ») ; le module EXTRAIT
  des paramètres musicaux EXPLICITES via une **TABLE DE CORRESPONDANCE lisible et
  modifiable** (mots-clés -> paramètres), puis appelle `compositeur.composer()`.
  **AUCUNE boîte noire.** Correspondances : humeur
  (`mélancolique/triste/sombre` -> mode mineur ; `joyeux/lumineux/radieux` ->
  majeur), tempo (`lent/calme/contemplatif` -> 60 ; `modéré` -> 92 ;
  `rapide/énergique/vif` -> 132 BPM), tonalité (détecte une tonalité nommée comme
  « en la mineur » — transpose la grille en conséquence — sinon défaut ré mineur /
  do majeur selon le mode), dynamique de tension (`tension/monte/crescendo` ->
  grille qui s'éloigne de la tonique vers la dominante ; `résout/apaise/retombe`
  -> cadence finale sur la tonique), ampleur (`ample/majestueux` -> 16 mesures ;
  `intime/court` -> 6), **ensemble** (`quatuor`/`cordes` -> quatuor à cordes ;
  `trio` -> trio ; `quintette` -> quintette ; `piano`/`clavier` -> piano ;
  `flûte`/`avec flûte` -> cordes et flûte ; `bois`/`vents` -> quatuor de bois ;
  défaut = quatuor à cordes). L'ensemble choisi et ses pupitres sont AFFICHÉS dans
  la traduction (`ensemble -> trio à cordes : Violon, Alto, Violoncelle`).
  **TRANSPARENCE TOTALE** : chaque mot-clé reconnu produit
  une ligne de justification (`mélancolique -> mode mineur`) ; les mots non
  reconnus sont listés HONNÊTEMENT comme « ignorés » (jamais devinés).
  **Déterministe** : même intention -> mêmes paramètres -> même grille -> même
  SHA256 (graine fixe, aucun aléatoire). API : `traduire(intention) -> dict`
  (paramètres + justifications + mots_ignores) et
  `composer_depuis_intention(intention, nom) -> dict` (paramètres + `Composition`
  honnête). CLI : `tools/intention_cli.py` — affiche la traduction puis génère
  `input/<nom>.mid`. Ce skill ne fait que CHOISIR les paramètres du quatuor du
  compositeur : il hérite de ses invariants (honnêteté vérifiée, déterminisme,
  instrumental pur).

  **VOCABULAIRE ENRICHI** (extensions de la table, rétro-compatibles au bit près —
  l'intention historique donne le même SHA256) :

  - **Humeurs supplémentaires** (chacune = une entrée de table avec ses effets) :
    `tendre`/`doux` → majeur, tempo modéré-lent (76 BPM), *nuance douce* ;
    `héroïque`/`triomphal` → majeur, registre large (16 mesures), *nuance forte* ;
    `inquiet`/`tendu`/`anxieux` → mineur, **grille instable** (dominante récurrente,
    retour à la tonique différé) ; `solennel`/`grave` → mineur, tempo lent,
    *valeurs longues*.

  - **Modes anciens** — bâtis par **formule d'intervalles depuis la tonique** ; les
    accords de la grille sont construits **sur les degrés du mode** (triades
    diatoniques I/IV/VI/V), pas plaqués depuis majeur/mineur. `ionien`=majeur,
    `éolien`=mineur naturel (alias), `dorien` (mineur à sixte majeure, lumineux),
    `phrygien` (mineur à seconde mineure, sombre/espagnol), `lydien` (majeur à
    quarte augmentée, rêveur), `mixolydien` (majeur à septième mineure, folk).
    Le mode et **sa couleur** sont affichés ; la **gamme produite** l'est aussi.
    Une note devant le mode fixe la tonique (« ré phrygien »).

  - **Formes temporelles** : `par vagues` → grille en **alternance tension/détente**
    (appliqué) ; `en suspension`/`sans résolution` → **pas de cadence finale
    franche** (dernier accord = dominante, appliqué) ; `commence doux puis
    explose`/`crescendo global` → courbe de nuances globalement croissante,
    **transmise au chef et déclarée « exploitation partielle »** (jamais simulée).

  - **Signatures rythmiques** (changent la mesure, encodée dans le MIDI) :
    `valse`/`en valse`/`à trois temps` → **3/4** (basse oum-pa-pa) ;
    `6/8`/`six-huit`/`berceuse`/`barcarolle` → **6/8** ;
    `2/4`/`marche vive` → **2/4** ; défaut **4/4** (comportement historique
    strict). La forme numérique (`6/8`) est lue sur le texte brut ; les mots
    corroborants (`berceuse` avec `6/8`) sont marqués reconnus.

  - **Rythmes vivants** (changent les motifs DANS la mesure, pas la signature) :
    `syncopé`/`syncope` → rythme **syncopé** ; `dansant`/`balancé`/`swing` →
    rythme **balancé/croches**. La signature ET le caractère rythmique sont
    **affichés** dans la traduction (`valse → signature 3/4 ; basse oum-pa-pa`) ;
    `signature`, `signature_str`, `signature_caractere`, `rythme`,
    `rythme_caractere` sont exposés dans le dict et transmis à `composer()`.

  Les effets pas encore exploités par le moteur/chef (nuance, valeurs longues,
  crescendo global) sont **transmis et affichés honnêtement**, jamais simulés.

- **correcteur** — ✅ **IMPLÉMENTÉ** (`correcteur.py`). Skill **gardien de la
  justesse harmonique** (opt-in, isolé sous `skills/`, n'importe rien du socle
  audio) : prend une partition MIDI de N'IMPORTE quelle origine (compositeur,
  import, saisie main, source externe), détecte les notes hors de l'accord de leur
  mesure et les CORRIGE en les déplaçant vers la note juste LA PLUS PROCHE (en
  demi-tons, même registre ; égalité tranchée vers la note la plus grave). Filet
  de sécurité général, pas réservé aux pièces du compositeur. **RÉFÉRENCE
  HARMONIQUE** : soit une grille FOURNIE (`source: "fournie"`), soit DÉDUITE des
  notes (basses + temps forts -> accord le plus probable parmi un dictionnaire de
  24 triades majeures/mineures ; `source: "déduite"`, grille affichée pour
  validation — aucune fausse certitude). **RAPPORT transparent** : chaque
  correction listée (`mesure 4, Alto: Do#4(61) -> Do4(60), hors accord Gm`),
  compteurs corrigées/inchangées, et déclaration explicite « déjà harmoniquement
  juste » si 0 correction. **Assignation des mesures via les downbeats RÉELS** du
  fichier relu (jamais un temps flottant accumulé). **Honnêteté vérifiée** : après
  écriture, le module RELIT le MIDI corrigé et contrôle 0 faute (sinon
  `RuntimeError`). Le **fichier d'origine n'est JAMAIS modifié** ; le corrigé est
  écrit dans `<nom>_corrige.mid`. **Déterministe** : même entrée + même grille =>
  même SHA256. API : `corriger(midi_path, grille_accords=None, sortie=None) ->
  dict` et `parser_grille(noms)`. CLI : `tools/correcteur_cli.py` (option
  `--grille`). Respecte les invariants d'honnêteté, de déterminisme et
  d'instrumental pur du contrat.

- **chef** — ✅ **IMPLÉMENTÉ** (`chef.py`). Skill **chef d'orchestre** (opt-in,
  isolé sous `skills/`, n'importe rien du socle audio) : prend une partition MIDI
  harmoniquement juste et règle son EXÉCUTION de façon DÉTERMINISTE et JUSTIFIÉE.
  Là où le compositeur écrit les notes et le correcteur les nettoie, le chef
  décide COMMENT on les joue. **Réglages, tous dérivés de la partition (aucun
  random)** : (1) **NUANCES** — vélocité liée à la TENSION harmonique : chaque
  mesure reçoit une « distance à la tonique » (tonique=0, sous-dominante≈moyen,
  dominante=max via une table fonction-par-intervalle), la vélocité monte avec la
  tension (crescendo) et la résolution finale redescend (decrescendo doux), bornée
  `[40,112]`, chaque mesure rapportant sa nuance ET sa raison ; (2) **ÉQUILIBRE
  DES VOIX** — offset de vélocité fixe par rôle (mélodie +8, intérieures −4, basse
  +0) ; (3) **ARTICULATION** — dérivée de la durée NOTÉE (seuil = noire pointée) :
  notes longues legato (~98 %), courtes détaché (~85 %) ; (4) **RESPIRATION** —
  micro-silence (~30 ms) sur la dernière note de chaque phrase de 4 mesures,
  jamais sur la toute dernière note. **Assignation des mesures via les downbeats
  RÉELS** du fichier relu. **NE CHANGE AUCUNE HAUTEUR** : seules vélocité et durée
  bougent ; après écriture le module RELIT le MIDI et VÉRIFIE que toutes les
  hauteurs sont identiques à l'origine (sinon `RuntimeError`) — aucune fausse note
  introduite. Le **fichier d'origine n'est JAMAIS modifié** (sortie
  `<nom>_interprete.mid`). **Déterministe** : même entrée => même SHA256. API :
  `interpreter(midi_path, grille_accords=None, sortie=None) -> dict` (plan de
  nuances + raisons, résumé articulations, points de respiration, stats vélocité
  origine vs interprété). CLI : `tools/chef_cli.py` (option `--grille`). Avec le
  compositeur (+ traducteur) et le correcteur, la **trilogie est complète** :
  écrire les notes → garantir leur justesse → décider de leur interprétation.

- **bibliothecaire** — ✅ **IMPLÉMENTÉ** (`bibliothecaire.py`). Skill **catalogue**
  (opt-in, isolé sous `skills/`, n'importe rien du socle audio) : tient un index
  JSON persistant (`web/catalogue.json`) des pièces RÉELLES du studio et permet de
  les **rechercher**. Là où le compositeur écrit, le correcteur nettoie et le chef
  interprète, le bibliothécaire **range**. **Entrée** = faits vérifiés :
  `{nom, intention, date_iso, ensemble, signature, rythme, mode, tonalite, grille,
  duree_s, sha256_compose, sha256_interprete, a_pdf, chemins}`. **CLÉ canonique** =
  nom de base du master (`demo_valse_interprete`), sur laquelle `indexer` (scan
  disque) et `enregistrer` (rapport maestro) **convergent** sans doublon. API :
  - `indexer(...)` — SCANNE `output/*_master.wav`, croise avec
    `output/<nom>_metadata.json` et le registre d'intentions, **préserve** les
    faits musicaux déjà enregistrés et rafraîchit les faits fichier (durée réelle,
    `a_pdf`, date, SHA lisibles). **N'invente RIEN** : un champ inconnu reste
    `null` ; une pièce sans métadonnée garde au moins `{nom, durée réelle, a_pdf,
    date}`.
  - `enregistrer(rapport_maestro)` — ajoute/MAJ une entrée à partir du dict de
    `maestro.executer` (intention, ensemble, signature, rythme, mode, grille,
    SHA…). **Idempotent** (clé = nom) : deux appels → une entrée.
  - `rechercher(requete)` — filtre par mots-clés sur
    intention/ensemble/mode/signature/tonalité/rythme/nom/grille, **insensible
    casse/accents**, sémantique ET, tri **déterministe** (date décroissante puis
    nom). Requête vide → tout le catalogue.
  - `lister(tri="date")` — tout le catalogue trié (`"date"` ou `"nom"`).

  **Intégration** : `maestro.executer` appelle `enregistrer(rapport)` en **fin de
  chaîne** (n'altère ni la musique ni les SHA) ; le web indexe au démarrage et
  expose `GET /api/catalogue?q=…` (recherche live, reflète le réel). Le front
  enrichit chaque carte (intention en dédicace italique, puces dorées
  ensemble/signature/mode/tonalité, durée, lecteur, partition) ; les champs
  inconnus sont affichés sobrement (« intention inconnue ») — honnête, jamais
  inventé. Respecte les invariants d'honnêteté, de déterminisme et d'instrumental
  pur du contrat. **La roadmap des skills est complète.**

## Roadmap des skills (contrat seul)

- **interprete** — articulation mecanique reproductible (durations legato/staccato
  derivees de la notation), toujours non humanisee, sans aleatoire.
- **mixeur** — equilibrage avance des `Stem` (gains/pan par pupitre affinés,
  egalisation deterministe) en amont du chef.
