/* editeur.js — mini-éditeur monophonique à DURÉES VARIÉES + silences (Brique 2).
 *
 * Palette de durées + toggle pointée + bouton silence -> chaque clic clavier pose
 * un élément {note, duree}. La portée VexFlow (self-hostée) affiche la BONNE
 * figure rythmique (durées + silences). POST /api/editeur/composer -> audio réel.
 *
 * HONNÊTETÉ : aucune génération simulée. L'indicateur reflète les phases réelles
 * de la chaîne ; une erreur backend est affichée telle quelle (jamais masquée).
 */
(() => {
  "use strict";

  // Vocabulaire FERMÉ des durées — DOIT correspondre à DUREES côté backend.
  // vf = code VexFlow ; ql = quarterLength ; dot = note pointée ; dotBase = base
  // pointable (les variantes pointées valides sont blanche./noire./croche.).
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

  // Séquence d'éléments {note, duree} ; note = "C4"… ou "rest" (silence).
  const sequence = [];
  let dureeBase = "noire"; // base sélectionnée dans la palette
  let pointee = false;     // toggle pointée

  const $ = (id) => document.getElementById(id);
  const porteeDiv = $("portee");
  const porteeErreur = $("portee-erreur");
  const sequenceTexte = $("sequence-texte");
  const clavier = $("clavier");
  const erreur = $("editeur-erreur");
  const progres = $("editeur-progres");
  const resultat = $("editeur-resultat");

  // Durée effective = base (+ « . » si pointée applicable). ronde/double ne sont
  // PAS pointables (pas de variante dans le vocabulaire) -> pointée ignorée.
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
    sequence.push({ note, duree: dureeActive() });
    rafraichir();
  }

  function ajouterSilence() {
    sequence.push({ note: "rest", duree: dureeActive() });
    rafraichir();
  }

  function effacerDerniere() {
    sequence.pop();
    rafraichir();
  }

  function toutEffacer() {
    sequence.length = 0;
    rafraichir();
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

  function rafraichir() {
    const n = sequence.length;
    if (n === 0) {
      sequenceTexte.textContent = "aucun élément — choisissez une durée puis cliquez le clavier.";
    } else {
      const apercu = sequence
        .map((el) => (el.note === "rest" ? `⌿${el.duree}` : `${el.note}/${el.duree}`))
        .join("  ");
      sequenceTexte.textContent = `${n} élément${n > 1 ? "s" : ""} : ${apercu}`;
    }
    majPalette();
    dessinerPortee();
  }

  // ── Portée VexFlow (self-hostée) ────────────────────────────────────────────
  function elementVersStaveNote(VF, el) {
    const fig = FIGURES[el.duree];
    const codeDot = fig.dot ? "d" : "";
    if (el.note === "rest") {
      const sn = new VF.StaveNote({ keys: ["b/4"], duration: `${fig.vf}${codeDot}r` });
      if (fig.dot) VF.Dot.buildAndAttach([sn], { all: true });
      sn.setStyle({ fillStyle: "#b8b0a0", strokeStyle: "#b8b0a0" });
      return sn;
    }
    const m = /^([A-G])(#|b)?([2-6])$/.exec(el.note);
    const key = `${m[1].toLowerCase()}${m[2] || ""}/${m[3]}`;
    const sn = new VF.StaveNote({ keys: [key], duration: `${fig.vf}${codeDot}`, clef: "treble" });
    if (m[2]) sn.addModifier(new VF.Accidental(m[2]), 0);
    if (fig.dot) VF.Dot.buildAndAttach([sn], { all: true });
    sn.setStyle({ fillStyle: "#ece6d8", strokeStyle: "#ece6d8" });
    return sn;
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
    const VF = Vex.Flow;
    const largeur = Math.max(360, porteeDiv.clientWidth || 760);
    const PAR_RANGEE = 8;
    const rangees = [];
    for (let i = 0; i < sequence.length; i += PAR_RANGEE) {
      rangees.push(sequence.slice(i, i + PAR_RANGEE));
    }
    if (rangees.length === 0) rangees.push([]); // portée vide, mais réelle

    const H = 116;
    const renderer = new VF.Renderer(porteeDiv, VF.Renderer.Backends.SVG);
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
      const notes = rangee.map((el) => elementVersStaveNote(VF, el));
      const totalQl = rangee.reduce((s, el) => s + FIGURES[el.duree].ql, 0);
      const voix = new VF.Voice({
        num_beats: Math.max(1, Math.ceil(totalQl)),
        beat_value: 4,
      }).setMode(VF.Voice.Mode.SOFT);
      voix.addTickables(notes);
      new VF.Formatter().joinVoices([voix]).format([voix], largeur - 110);
      voix.draw(ctx, stave);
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

  function detailErreur(data, status) {
    const d = data && data.detail;
    if (d && typeof d === "object") {
      if (Array.isArray(d.elements_refuses)) {
        const liste = d.elements_refuses
          .map((e) => `${e.note}/${e.duree}`)
          .join(", ");
        return `${d.message} Refusés : ${liste}`;
      }
      if (Array.isArray(d.notes_refusees)) {
        return `${d.message} Refusées : ${d.notes_refusees.join(", ")}`;
      }
    }
    if (typeof d === "string") return d;
    return `Erreur serveur (HTTP ${status}).`;
  }

  async function jouerAuStudio(ev) {
    ev.preventDefault();
    erreur.hidden = true;
    resultat.hidden = true;

    if (sequence.length === 0) {
      afficherErreur("Mélodie vide — posez au moins une note avant de jouer.");
      return;
    }
    const nom = ($("editeur-nom").value || "").trim();

    $("btn-jouer").disabled = true;
    montrerProgres(true);
    try {
      const rep = await fetch("/api/editeur/composer", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        // Format Brique 2 : liste d'objets {note, duree}.
        body: JSON.stringify({ notes: sequence, nom }),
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
    resume.textContent =
      `« ${data.nom} » — ${data.n_notes} éléments, ${duree}. ` +
      `Vous entendez exactement le rythme posé (version brute).`;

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
    $("form-editeur").addEventListener("submit", jouerAuStudio);
    window.addEventListener("resize", dessinerPortee);

    rafraichir();
  });
})();
