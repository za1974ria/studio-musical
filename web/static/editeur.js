/* editeur.js — mini-éditeur monophonique (Brique 1).
 *
 * Clavier piano cliquable (C4–B5) -> séquence de notes -> portée VexFlow
 * (self-hostée) -> POST /api/editeur/composer -> lecteur audio réel.
 *
 * HONNÊTETÉ : aucune génération simulée. L'indicateur reflète les phases réelles
 * de la chaîne ; une erreur backend est affichée telle quelle (jamais masquée).
 */
(() => {
  "use strict";

  // Séquence de notes saisies (ex. ["C4", "E4", "G4"]). Une seule voix, noires.
  const sequence = [];

  const $ = (id) => document.getElementById(id);
  const porteeDiv = $("portee");
  const porteeErreur = $("portee-erreur");
  const sequenceTexte = $("sequence-texte");
  const clavier = $("clavier");
  const erreur = $("editeur-erreur");
  const progres = $("editeur-progres");
  const resultat = $("editeur-resultat");

  // ── Clavier : 2 octaves C4–B5 ───────────────────────────────────────────────
  const BLANCHES = ["C", "D", "E", "F", "G", "A", "B"];
  // Dièse posé APRÈS la blanche nommée (clé) ; null = pas de dièse (E, B).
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
    sequence.push(note);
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

  function rafraichir() {
    sequenceTexte.textContent = sequence.length
      ? `${sequence.length} note${sequence.length > 1 ? "s" : ""} : ${sequence.join("  ")}`
      : "aucune note — cliquez le clavier ci-dessous.";
    dessinerPortee();
  }

  // ── Portée VexFlow (self-hostée) ────────────────────────────────────────────
  function noteVersStaveNote(VF, note) {
    // "C4" -> {key:"c/4"} ; "F#3" -> "f#/3" + altération ; "Bb5" -> "bb/5" + bémol.
    const m = /^([A-G])(#|b)?([2-6])$/.exec(note);
    const lettre = m[1].toLowerCase();
    const alt = m[2] || "";
    const octave = m[3];
    const key = `${lettre}${alt}/${octave}`;
    const sn = new VF.StaveNote({ keys: [key], duration: "q", clef: "treble" });
    if (alt) sn.addModifier(new VF.Accidental(alt), 0);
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
      const notes = rangee.map((n) => noteVersStaveNote(VF, n));
      const voix = new VF.Voice({ num_beats: rangee.length, beat_value: 4 }).setMode(
        VF.Voice.Mode.SOFT
      );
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
    if (d && typeof d === "object" && Array.isArray(d.notes_refusees)) {
      return `${d.message} Refusées : ${d.notes_refusees.join(", ")}`;
    }
    if (typeof d === "string") return d;
    return `Erreur serveur (HTTP ${status}).`;
  }

  async function jouerAuStudio(ev) {
    ev.preventDefault();
    erreur.hidden = true;
    resultat.hidden = true;

    if (sequence.length === 0) {
      afficherErreur("Mélodie vide — cliquez au moins une note avant de jouer.");
      return;
    }
    const nom = ($("editeur-nom").value || "").trim();

    $("btn-jouer").disabled = true;
    montrerProgres(true);
    try {
      const rep = await fetch("/api/editeur/composer", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ notes: sequence, nom }),
      });
      let data = null;
      try {
        data = await rep.json();
      } catch (_) {
        /* corps non-JSON : on le signalera via le status */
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

    const duree = data.duree_s != null ? `${data.duree_s} s` : "durée inconnue";
    resume.textContent =
      `« ${data.nom} » — ${data.n_notes} notes, ${duree}. ` +
      `Vous entendez exactement les notes cliquées (version brute).`;

    // Lecteur audio RÉEL servi par la route existante /api/audio/{nom}.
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
    rafraichir();
    $("btn-effacer-derniere").addEventListener("click", effacerDerniere);
    $("btn-tout-effacer").addEventListener("click", toutEffacer);
    $("form-editeur").addEventListener("submit", jouerAuStudio);
    window.addEventListener("resize", dessinerPortee);
  });
})();
