/* editeur.js — éditeur clavier : 1 voix (Brique 1/2) OU 2 à 4 voix simultanées (Brique 3).
 *
 * Palette de durées + toggle pointée + bouton silence -> chaque clic clavier pose
 * un élément {note, duree} dans la VOIX ACTIVE. Le clavier unique est réutilisé :
 * on choisit la voix à éditer dans la barre « les voix ». La portée VexFlow
 * (self-hostée) affiche CHAQUE voix sur sa propre portée, empilées. POST
 * /api/editeur/composer -> audio réel mixé par la chaîne du studio.
 *
 * Routage HONNÊTE : 1 seule voix -> on envoie `notes` (rétrocompat Brique 1/2,
 * comportement identique) ; 2 à 4 voix -> on envoie `voix`. Aucune génération
 * simulée ; une erreur backend est affichée telle quelle (jamais masquée).
 */
(() => {
  "use strict";

  // Vocabulaire FERMÉ des durées — DOIT correspondre à DUREES côté backend.
  const FIGURES = {
    "ronde":    { vf: "w",  ql: 4.0 },
    "blanche":  { vf: "h",  ql: 2.0,  dotBase: "blanche." },
    "blanche.": { vf: "h",  ql: 3.0,  dot: true },
    "noire":    { vf: "q",  ql: 1.0,  dotBase: "noire." },
    "noire.":   { vf: "q",  ql: 1.5,  dot: true },
    "croche":   { vf: "8",  ql: 0.5,  dotBase: "croche." },
    "croche.":  { vf: "8",  ql: 0.75, dot: true },
    "double":   { vf: "16", ql: 0.25 },
  };

  const VOIX_MIN = 2;   // bornes polyphonie — alignées sur le backend
  const VOIX_MAX = 4;
  const INSTRUMENT_DEFAUT = "piano"; // program 0 — aligné sur le backend

  // État : liste de voix. Voix mélodique = {elements:[{note,duree}], instrument, batterie:false}.
  // Voix batterie (Brique 5) = {elements:[{pitch_percu,duree}], batterie:true} -> canal 10.
  // On démarre à UNE voix mélodique : tant qu'il n'y en a qu'une (non batterie), on reste
  // en mode mono (envoi `notes` + `instrument`, rétrocompat Brique 1/2). Ajouter une voix
  // -> polyphonie ; une seule voix peut passer en batterie (canal 10 unique en GM).
  const voix = [{ elements: [], instrument: INSTRUMENT_DEFAUT, batterie: false }];
  let voixActive = 0;
  let dureeBase = "noire"; // base sélectionnée dans la palette
  let pointee = false;     // toggle pointée
  // Catalogue d'instruments RÉEL chargé depuis l'API (clé -> {nom_fr, famille,
  // gm_program, disponible}). Vide tant que le fetch n'a pas répondu.
  let instruments = [];
  const instrumentParCle = {};
  // Brique 5 — pièces de batterie RÉELLES (canal 10) chargées depuis l'API.
  let percussions = [];          // [{nom, pitch, disponible}]
  let percussionsSource = "";    // source DÉCLARÉE par l'API (jamais supposée)
  let percussionsKitOk = false;  // un kit est-il réellement présent dans la soundfont ?
  const percussionParPitch = {};

  const $ = (id) => document.getElementById(id);
  const porteeDiv = $("portee");
  const porteeErreur = $("portee-erreur");
  const sequenceTexte = $("sequence-texte");
  const clavier = $("clavier");
  const erreur = $("editeur-erreur");
  const progres = $("editeur-progres");
  const resultat = $("editeur-resultat");
  const voixOnglets = $("voix-onglets");

  // La séquence d'éléments de la voix active (le clavier/les durées agissent ici).
  const seqActive = () => voix[voixActive].elements;
  const estBatterie = (i) => !!voix[i].batterie;
  const nomInstrument = (cle) =>
    (instrumentParCle[cle] && instrumentParCle[cle].nom_fr) || cle;
  // Étiquette d'une voix (mélodique -> nom d'instrument ; batterie -> canal 10).
  const etiquetteVoix = (v) =>
    v.batterie ? "Batterie (canal 10)" : nomInstrument(v.instrument);
  const nomPercussion = (pitch) =>
    (percussionParPitch[pitch] && percussionParPitch[pitch].nom) || `pièce ${pitch}`;

  // Durée effective = base (+ « . » si pointée applicable).
  function dureeActive() {
    const base = FIGURES[dureeBase];
    if (pointee && base.dotBase) return base.dotBase;
    return dureeBase;
  }

  function pointeApplicable() {
    return !!FIGURES[dureeBase].dotBase;
  }

  // ── Clavier : 2 octaves C4–B5 ───────────────────────────────────────────────
  const BLANCHES = ["C", "D", "E", "F", "G", "A", "B"];
  const DIESE_APRES = { C: "C#", D: "D#", F: "F#", G: "G#", A: "A#" };

  function construireClavier() {
    for (const octave of [4, 5]) {
      for (const lettre of BLANCHES) {
        const note = `${lettre}${octave}`;
        const touche = document.createElement("button");
        touche.type = "button";
        touche.className = "touche touche--blanche";
        touche.dataset.note = note;
        touche.setAttribute("aria-label", note);
        touche.innerHTML = `<span class="touche__nom">${note}</span>`;
        touche.addEventListener("click", () => ajouter(note));

        const wrap = document.createElement("span");
        wrap.className = "touche-wrap";
        wrap.appendChild(touche);

        const diese = DIESE_APRES[lettre];
        if (diese) {
          const noteN = `${diese}${octave}`;
          const tn = document.createElement("button");
          tn.type = "button";
          tn.className = "touche touche--noire";
          tn.dataset.note = noteN;
          tn.setAttribute("aria-label", noteN);
          tn.addEventListener("click", (e) => {
            e.stopPropagation();
            ajouter(noteN);
          });
          wrap.appendChild(tn);
        }
        clavier.appendChild(wrap);
      }
    }
  }

  function ajouter(note) {
    if (estBatterie(voixActive)) return; // le clavier mélodique n'agit pas en batterie
    seqActive().push({ note, duree: dureeActive() });
    rafraichir();
  }

  // Brique 5 : pose une frappe de batterie (pièce de kit au pitch GM) dans la voix active.
  function ajouterPercussion(pitch) {
    if (!estBatterie(voixActive)) return;
    seqActive().push({ pitch_percu: pitch, duree: dureeActive() });
    rafraichir();
  }

  function ajouterSilence() {
    if (estBatterie(voixActive)) {
      seqActive().push({ pitch_percu: "rest", duree: dureeActive() });
    } else {
      seqActive().push({ note: "rest", duree: dureeActive() });
    }
    rafraichir();
  }

  function effacerDerniere() {
    seqActive().pop();
    rafraichir();
  }

  function toutEffacer() {
    seqActive().length = 0; // n'efface QUE la voix active
    rafraichir();
  }

  // ── Gestion des voix (Brique 3) ──────────────────────────────────────────────
  function ajouterVoix() {
    if (voix.length >= VOIX_MAX) return;
    voix.push({ elements: [], instrument: INSTRUMENT_DEFAUT, batterie: false });
    voixActive = voix.length - 1; // on bascule sur la nouvelle voix
    rafraichir();
  }

  // Brique 5 : bascule la voix active en mode batterie (canal 10) ou la repasse en
  // mélodique. Garde-fou front : une SEULE voix batterie (le canal 10 est unique en GM).
  function basculerBatterie() {
    const v = voix[voixActive];
    if (!v.batterie) {
      const dejaBatterie = voix.findIndex((x, i) => i !== voixActive && x.batterie);
      if (dejaBatterie !== -1) {
        afficherErreur(
          `Une seule voix batterie possible (canal 10 unique) — la voix ${dejaBatterie + 1} l'occupe déjà.`
        );
        return;
      }
      if (!percussionsKitOk) {
        afficherErreur(
          "Batterie indisponible : aucun kit de percussion détecté dans la soundfont active."
        );
        return;
      }
    }
    erreur.hidden = true;
    v.batterie = !v.batterie;
    v.elements.length = 0; // la sémantique des éléments change -> on repart propre
    rafraichir();
  }

  function supprimerVoix(i) {
    if (voix.length <= 1) return; // on garde toujours au moins 1 voix
    voix.splice(i, 1);
    if (voixActive >= voix.length) voixActive = voix.length - 1;
    rafraichir();
  }

  function selectVoix(i) {
    voixActive = i;
    rafraichir();
  }

  function majOnglets() {
    voixOnglets.innerHTML = "";
    voix.forEach((seq, i) => {
      const chip = document.createElement("div");
      chip.className = "voix-onglet" + (i === voixActive ? " voix-onglet--actif" : "");

      const btn = document.createElement("button");
      btn.type = "button";
      btn.className = "voix-onglet__sel";
      // L'onglet montre le timbre RÉEL de la voix (ou « batterie ») + nb d'éléments.
      btn.innerHTML =
        `<span class="voix-onglet__titre">Voix ${i + 1}</span>` +
        `<span class="voix-onglet__instr">${etiquetteVoix(seq)} · ${seq.elements.length}</span>`;
      btn.setAttribute("aria-pressed", String(i === voixActive));
      btn.addEventListener("click", () => selectVoix(i));
      chip.appendChild(btn);

      // Bouton supprimer : visible seulement s'il reste plus d'une voix.
      if (voix.length > 1) {
        const x = document.createElement("button");
        x.type = "button";
        x.className = "voix-onglet__x";
        x.textContent = "×";
        x.setAttribute("aria-label", `supprimer la voix ${i + 1}`);
        x.addEventListener("click", (e) => {
          e.stopPropagation();
          supprimerVoix(i);
        });
        chip.appendChild(x);
      }
      voixOnglets.appendChild(chip);
    });

    const btnAjout = $("btn-ajouter-voix");
    btnAjout.disabled = voix.length >= VOIX_MAX;
    btnAjout.textContent =
      voix.length >= VOIX_MAX ? `maximum ${VOIX_MAX} voix` : "+ ajouter une voix";
  }

  // ── Instruments (Brique 4) ────────────────────────────────────────────────────
  async function chargerInstruments() {
    const select = $("instrument-actif");
    const err = $("instrument-erreur");
    try {
      const rep = await fetch("/api/editeur/instruments");
      if (!rep.ok) throw new Error(`HTTP ${rep.status}`);
      const data = await rep.json();
      instruments = data.instruments || [];
    } catch (e) {
      // On NE simule pas un catalogue : on le déclare indisponible honnêtement.
      err.hidden = false;
      err.textContent = `Catalogue d'instruments indisponible (${e}). Le piano reste utilisé.`;
      select.disabled = true;
      return;
    }
    instruments.forEach((i) => (instrumentParCle[i.cle] = i));
    peuplerSelectInstrument(select);
    select.disabled = false;
    majOnglets();          // les onglets affichent désormais les noms d'instruments
    majSelectInstrument(); // refléter la voix active
  }

  function peuplerSelectInstrument(select) {
    // Regroupé par famille (optgroup) ; les indisponibles sont grisés + raison.
    select.innerHTML = "";
    const familles = [];
    const parFamille = {};
    for (const i of instruments) {
      if (!parFamille[i.famille]) {
        parFamille[i.famille] = [];
        familles.push(i.famille);
      }
      parFamille[i.famille].push(i);
    }
    for (const fam of familles) {
      const og = document.createElement("optgroup");
      og.label = fam;
      for (const i of parFamille[fam]) {
        const opt = document.createElement("option");
        opt.value = i.cle;
        opt.textContent = i.disponible
          ? i.nom_fr
          : `${i.nom_fr} (indisponible${i.raison ? " — " + i.raison : ""})`;
        opt.disabled = !i.disponible;
        og.appendChild(opt);
      }
      select.appendChild(og);
    }
  }

  function majSelectInstrument() {
    const select = $("instrument-actif");
    if (!instruments.length) return;
    select.value = voix[voixActive].instrument;
  }

  // ── Percussions (Brique 5 — canal 10) ─────────────────────────────────────────
  async function chargerPercussions() {
    const err = $("percussions-erreur");
    try {
      const rep = await fetch("/api/editeur/percussions");
      if (!rep.ok) throw new Error(`HTTP ${rep.status}`);
      const data = await rep.json();
      percussions = data.pieces || [];
      percussionsSource = data.source || "";
      percussionsKitOk = !!data.kit_sf2_detecte;
    } catch (e) {
      // On NE simule pas un kit : on le déclare indisponible honnêtement.
      err.hidden = false;
      err.textContent = `Catalogue de batterie indisponible (${e}). Le mode batterie reste désactivé.`;
      percussionsKitOk = false;
      majBoutonBatterie();
      return;
    }
    percussions.forEach((p) => (percussionParPitch[p.pitch] = p));
    construirePicker();
    // Source DÉCLARÉE telle quelle (lue du SF2 vs table GM standard) — jamais masquée.
    const src = $("percussions-source");
    if (src) src.textContent = percussionsSource ? `pièces : ${percussionsSource}` : "";
    majBoutonBatterie();
    rafraichir();
  }

  function construirePicker() {
    const picker = $("percussions-picker");
    if (!picker) return;
    picker.innerHTML = "";
    for (const p of percussions) {
      const b = document.createElement("button");
      b.type = "button";
      b.className = "percu";
      b.dataset.pitch = String(p.pitch);
      b.disabled = !p.disponible; // indisponible -> grisé (jamais « vert supposé »)
      b.title = p.disponible ? `pitch GM ${p.pitch}` : "indisponible dans la soundfont active";
      b.innerHTML =
        `<span class="percu__nom">${p.nom}</span>` +
        `<span class="percu__pitch">${p.pitch}</span>`;
      b.addEventListener("click", () => ajouterPercussion(p.pitch));
      picker.appendChild(b);
    }
  }

  // Le bouton bascule est désactivé tant qu'aucun kit n'est réellement disponible.
  function majBoutonBatterie() {
    const btn = $("btn-batterie");
    if (!btn) return;
    const v = voix[voixActive];
    const actif = !!v.batterie;
    btn.classList.toggle("bouton-discret--actif", actif);
    btn.setAttribute("aria-pressed", String(actif));
    btn.disabled = !actif && !percussionsKitOk;
    btn.textContent = actif ? "batterie : activée (canal 10)" : "passer en batterie (canal 10)";
  }

  // Affiche le clavier OU le sélecteur de percussions selon le mode de la voix active.
  function majModeSaisie() {
    const v = voix[voixActive];
    const batt = !!v.batterie;
    const blocClavier = $("bloc-clavier");
    const blocPercu = $("bloc-percussions");
    const blocInstr = $("voix-instrument");
    if (blocClavier) blocClavier.hidden = batt;
    if (blocPercu) blocPercu.hidden = !batt;
    if (blocInstr) blocInstr.hidden = batt; // timbre GM inutile en batterie
    majBoutonBatterie();
  }

  // ── Palette de durées ───────────────────────────────────────────────────────
  function majPalette() {
    for (const b of document.querySelectorAll(".duree")) {
      b.classList.toggle("duree--active", b.dataset.base === dureeBase);
    }
    const btnP = $("btn-pointee");
    btnP.classList.toggle("bouton-discret--actif", pointee && pointeApplicable());
    btnP.setAttribute("aria-pressed", String(pointee && pointeApplicable()));
    btnP.disabled = !pointeApplicable();
    $("duree-active").textContent = `durée active : ${dureeActive()}`;
  }

  // Aperçu textuel d'un élément (mélodique : note/durée ; batterie : pièce/durée).
  function apercuElement(el) {
    if (el && el.pitch_percu !== undefined) {
      return el.pitch_percu === "rest" ? `⌿${el.duree}` : `${nomPercussion(el.pitch_percu)}/${el.duree}`;
    }
    return el.note === "rest" ? `⌿${el.duree}` : `${el.note}/${el.duree}`;
  }

  function rafraichir() {
    const seq = seqActive();
    const n = seq.length;
    const prefixe = voix.length > 1 ? `voix ${voixActive + 1} — ` : "";
    const cible = estBatterie(voixActive) ? "cliquez une pièce de batterie" : "cliquez le clavier";
    if (n === 0) {
      sequenceTexte.textContent = `${prefixe}aucun élément — choisissez une durée puis ${cible}.`;
    } else {
      const apercu = seq.map(apercuElement).join("  ");
      sequenceTexte.textContent = `${prefixe}${n} élément${n > 1 ? "s" : ""} : ${apercu}`;
    }
    majOnglets();
    majSelectInstrument();
    majModeSaisie();
    majPalette();
    dessinerPortee();
  }

  // ── Portée VexFlow (self-hostée) ────────────────────────────────────────────
  function elementVersStaveNote(VF, el, actif) {
    const fig = FIGURES[el.duree];
    const codeDot = fig.dot ? "d" : "";
    const couleur = actif ? "#ece6d8" : "#9c958475"; // voix inactive : estompée
    const estRest = el.note === "rest" || el.pitch_percu === "rest";
    if (estRest) {
      const sn = new VF.StaveNote({ keys: ["b/4"], duration: `${fig.vf}${codeDot}r` });
      if (fig.dot) VF.Dot.buildAndAttach([sn], { all: true });
      sn.setStyle({ fillStyle: actif ? "#b8b0a0" : "#9c958475", strokeStyle: actif ? "#b8b0a0" : "#9c958475" });
      return sn;
    }
    // Brique 5 — frappe de batterie : tête de note sur une ligne fixe, annotée du
    // pitch GM de la pièce (le nom complet figure dans le sélecteur et l'aperçu).
    if (el.pitch_percu !== undefined) {
      const sn = new VF.StaveNote({ keys: ["b/4"], duration: `${fig.vf}${codeDot}`, clef: "treble" });
      if (fig.dot) VF.Dot.buildAndAttach([sn], { all: true });
      try {
        const ann = new VF.Annotation(String(el.pitch_percu));
        if (VF.Annotation.VerticalJustify) {
          ann.setVerticalJustification(VF.Annotation.VerticalJustify.BOTTOM);
        }
        sn.addModifier(ann, 0);
      } catch (_) { /* annotation indisponible : on garde la tête de note seule */ }
      sn.setStyle({ fillStyle: couleur, strokeStyle: couleur });
      return sn;
    }
    const m = /^([A-G])(#|b)?([2-6])$/.exec(el.note);
    const key = `${m[1].toLowerCase()}${m[2] || ""}/${m[3]}`;
    const sn = new VF.StaveNote({ keys: [key], duration: `${fig.vf}${codeDot}`, clef: "treble" });
    if (m[2]) sn.addModifier(new VF.Accidental(m[2]), 0);
    if (fig.dot) VF.Dot.buildAndAttach([sn], { all: true });
    sn.setStyle({ fillStyle: couleur, strokeStyle: couleur });
    return sn;
  }

  // Dessine UNE voix (potentiellement multi-rangées) dans un conteneur dédié.
  function dessinerUneVoix(cible, sequenceVoix, actif) {
    const VF = Vex.Flow;
    const largeur = Math.max(360, cible.clientWidth || porteeDiv.clientWidth || 760);
    const PAR_RANGEE = 8;
    const rangees = [];
    for (let i = 0; i < sequenceVoix.length; i += PAR_RANGEE) {
      rangees.push(sequenceVoix.slice(i, i + PAR_RANGEE));
    }
    if (rangees.length === 0) rangees.push([]); // portée vide, mais réelle

    const H = 116;
    const renderer = new VF.Renderer(cible, VF.Renderer.Backends.SVG);
    renderer.resize(largeur, H * rangees.length + 16);
    const ctx = renderer.getContext();
    ctx.setFillStyle("#b8b0a0");
    ctx.setStrokeStyle("#7d7768");

    rangees.forEach((rangee, idx) => {
      const stave = new VF.Stave(8, idx * H + 8, largeur - 24);
      stave.addClef("treble");
      if (idx === 0) stave.addTimeSignature("4/4");
      stave.setContext(ctx).draw();
      if (rangee.length === 0) return;
      const notes = rangee.map((el) => elementVersStaveNote(VF, el, actif));
      const totalQl = rangee.reduce((s, el) => s + FIGURES[el.duree].ql, 0);
      const v = new VF.Voice({
        num_beats: Math.max(1, Math.ceil(totalQl)),
        beat_value: 4,
      }).setMode(VF.Voice.Mode.SOFT);
      v.addTickables(notes);
      new VF.Formatter().joinVoices([v]).format([v], largeur - 110);
      v.draw(ctx, stave);
    });
  }

  function dessinerPortee() {
    porteeErreur.hidden = true;
    porteeDiv.innerHTML = "";
    if (typeof Vex === "undefined" || !Vex.Flow) {
      // VexFlow self-hosté absent : on le DÉCLARE, on ne simule pas la portée.
      porteeErreur.hidden = false;
      porteeErreur.textContent =
        "VexFlow (portée) n'a pas pu être chargé depuis /static/lib/vexflow/. " +
        "Vérifiez que le fichier est bien présent côté serveur.";
      return;
    }
    // Une portée PAR voix, empilées (la voix active est mise en avant).
    voix.forEach((seq, i) => {
      const bloc = document.createElement("div");
      bloc.className = "voix-portee" + (i === voixActive ? " voix-portee--actif" : "");
      // L'étiquette montre l'instrument de la voix (toujours utile, même en mono).
      const etiq = document.createElement("span");
      etiq.className = "voix-portee__etiquette";
      const tag = voix.length > 1 ? `Voix ${i + 1} — ` : "";
      etiq.textContent = `${tag}${nomInstrument(seq.instrument)}`;
      bloc.appendChild(etiq);
      const cible = document.createElement("div");
      bloc.appendChild(cible);
      porteeDiv.appendChild(bloc);
      dessinerUneVoix(cible, seq.elements, i === voixActive);
    });
  }

  // ── Phases honnêtes pendant le rendu ────────────────────────────────────────
  function montrerProgres(actif) {
    progres.hidden = !actif;
    for (const li of progres.querySelectorAll(".etape")) {
      li.classList.toggle("etape--active", actif);
    }
  }

  function afficherErreur(msg) {
    erreur.hidden = false;
    erreur.textContent = msg;
  }

  // Décode le détail backend, y compris la forme enveloppée multi-voix
  // {message, voix, detail:{...}} (Brique 3) en plus des formes Brique 1/2.
  function detailErreur(data, status) {
    const d = data && data.detail;
    return decoderDetail(d, status);
  }

  function decoderDetail(d, status) {
    if (d && typeof d === "object") {
      if (typeof d.voix === "number" && d.detail) {
        // Erreur d'une voix précise : on préfixe « Voix N : » + détail interne.
        return `Voix ${d.voix} : ${decoderDetail(d.detail, status)}`;
      }
      if (typeof d.voix === "number" && d.message) {
        return `Voix ${d.voix} : ${d.message}`;
      }
      if (Array.isArray(d.instruments_refuses)) {
        return `${d.message} Refusés : ${d.instruments_refuses.join(", ")}`;
      }
      if (Array.isArray(d.elements_refuses)) {
        const liste = d.elements_refuses.map((e) => `${e.note}/${e.duree}`).join(", ");
        return `${d.message} Refusés : ${liste}`;
      }
      if (Array.isArray(d.notes_refusees)) {
        return `${d.message} Refusées : ${d.notes_refusees.join(", ")}`;
      }
      if (Array.isArray(d.percussions_refusees)) {
        const liste = d.percussions_refusees
          .map((e) => `${(e && (e.pitch_percu ?? e.note)) ?? "?"}/${(e && e.duree) || "?"}`)
          .join(", ");
        return `${d.message} Refusées : ${liste}`;
      }
      if (typeof d.message === "string") return d.message;
    }
    if (typeof d === "string") return d;
    return `Erreur serveur (HTTP ${status}).`;
  }

  // Sérialise une voix pour l'API : batterie -> {batterie, elements} (canal 10) ;
  // mélodique -> {elements, instrument}.
  function voixVersPayload(v) {
    return v.batterie
      ? { batterie: true, elements: v.elements }
      : { elements: v.elements, instrument: v.instrument };
  }

  // Construit le corps de requête selon le nombre de voix (routage honnête).
  function corpsRequete(nom) {
    if (voix.length === 1 && !voix[0].batterie) {
      // Mode mono mélodique : champ `notes` + `instrument` (rétrocompat Brique 1/2).
      return { notes: voix[0].elements, instrument: voix[0].instrument, nom };
    }
    // Polyphonie et/ou batterie (Brique 5) : on passe par `voix` (une seule batterie).
    return { voix: voix.map(voixVersPayload), nom };
  }

  function totalElements() {
    return voix.reduce((s, v) => s + v.elements.length, 0);
  }

  async function jouerAuStudio(ev) {
    ev.preventDefault();
    erreur.hidden = true;
    resultat.hidden = true;

    if (totalElements() === 0) {
      afficherErreur("Tout est vide — posez au moins une note avant de jouer.");
      return;
    }
    // En polyphonie, une voix vide sera refusée par le backend ; on prévient tôt.
    if (voix.length > 1) {
      const vide = voix.findIndex((v) => v.elements.length === 0);
      if (vide !== -1) {
        afficherErreur(`La voix ${vide + 1} est vide — ajoutez-y au moins une note ou supprimez-la.`);
        return;
      }
    }
    const nom = ($("editeur-nom").value || "").trim();

    $("btn-jouer").disabled = true;
    montrerProgres(true);
    try {
      const rep = await fetch("/api/editeur/composer", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(corpsRequete(nom)),
      });
      let data = null;
      try {
        data = await rep.json();
      } catch (_) {
        /* corps non-JSON : signalé via le status */
      }
      if (!rep.ok) {
        afficherErreur(detailErreur(data, rep.status));
        return;
      }
      afficherResultat(data);
    } catch (e) {
      afficherErreur(`Impossible de contacter le studio : ${e}`);
    } finally {
      montrerProgres(false);
      $("btn-jouer").disabled = false;
    }
  }

  function afficherResultat(data) {
    const resume = $("resultat-resume");
    const liens = $("resultat-liens");
    const lecteur = $("lecteur");

    const duree = data.duree_s != null ? `${data.duree_s} s` : "durée inconnue";
    let partieVoix = "";
    if (data.n_voix != null) {
      // Timbres RÉELLEMENT appliqués par voix (clé + nom français renvoyés par l'API).
      const lignes = (data.instruments_par_voix || [])
        .map((it, k) => `voix ${k + 1} : ${it.nom_fr}`);
      if (data.batterie) {
        // Faits réels de la batterie (canal 10 + nb de frappes), jamais supposés.
        lignes.push(`batterie : ${data.batterie.n_frappes} frappe(s) sur canal ${data.batterie.canal_gm}`);
      }
      const timbres = lignes.join(", ");
      partieVoix =
        `${data.n_voix} voix mixées (${data.elements_par_voix.join(" + ")} éléments` +
        (timbres ? ` — ${timbres}` : "") +
        "), ";
    } else if (data.instrument && data.instrument.nom_fr) {
      partieVoix = `timbre ${data.instrument.nom_fr}, `;
    }
    resume.textContent =
      `« ${data.nom} » — ${partieVoix}${data.n_notes} éléments au total, ${duree}. ` +
      `Vous entendez exactement ce qui a été posé (version brute).`;

    lecteur.src = `/api/audio/${encodeURIComponent(data.master_nom)}`;
    lecteur.hidden = false;

    liens.innerHTML = "";
    if (data.a_pdf) {
      const a = document.createElement("a");
      a.className = "bouton-discret";
      a.href = `/api/pdf/${encodeURIComponent(data.master_nom)}`;
      a.target = "_blank";
      a.rel = "noopener";
      a.textContent = "Partition PDF";
      liens.appendChild(a);
    }
    const itp = data.versions && data.versions.interpretee;
    if (itp && itp.nom) {
      const a = document.createElement("a");
      a.className = "bouton-discret";
      a.href = `/api/audio/${encodeURIComponent(itp.nom)}`;
      a.target = "_blank";
      a.rel = "noopener";
      a.textContent = "Version interprétée (audio)";
      liens.appendChild(a);
    }
    resultat.hidden = false;
    resultat.scrollIntoView({ behavior: "smooth", block: "nearest" });
  }

  // ── Démarrage ───────────────────────────────────────────────────────────────
  window.addEventListener("DOMContentLoaded", () => {
    construireClavier();

    for (const b of document.querySelectorAll(".duree")) {
      b.addEventListener("click", () => {
        dureeBase = b.dataset.base;
        rafraichir();
      });
    }
    $("btn-pointee").addEventListener("click", () => {
      pointee = !pointee;
      rafraichir();
    });
    $("btn-silence").addEventListener("click", ajouterSilence);
    $("btn-effacer-derniere").addEventListener("click", effacerDerniere);
    $("btn-tout-effacer").addEventListener("click", toutEffacer);
    $("btn-ajouter-voix").addEventListener("click", ajouterVoix);
    $("btn-batterie").addEventListener("click", basculerBatterie);
    $("instrument-actif").addEventListener("change", (e) => {
      voix[voixActive].instrument = e.target.value; // timbre de la voix active
      rafraichir();
    });
    $("form-editeur").addEventListener("submit", jouerAuStudio);
    window.addEventListener("resize", dessinerPortee);

    chargerInstruments();  // catalogue RÉEL (async) ; le piano reste le défaut
    chargerPercussions();  // pièces de batterie RÉELLES (canal 10), source déclarée
    rafraichir();
  });
})();
