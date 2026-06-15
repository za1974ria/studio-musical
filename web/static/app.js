/* ════════════════════════════════════════════════════════════════════════════
   STUDIO — Atelier Nocturne — logique de scène (vanilla JS, WebAudio natif)
   Honnêteté : l'animation d'accordage ILLUSTRE les 4 phases ; l'état final affiché
   provient TOUJOURS du rapport réel renvoyé par le serveur. Le visualiseur utilise
   un vrai AnalyserNode (spectre réel) ; en repli, il est libellé « décoratif ».
   ════════════════════════════════════════════════════════════════════════════ */
'use strict';

const $ = (sel, root = document) => root.querySelector(sel);
const $$ = (sel, root = document) => Array.from(root.querySelectorAll(sel));

/* ─── Couleur indicative par mode (pour la pastille du rapport) ─────────────── */
const COULEUR_MODE = {
  majeur: '#e8c878', mineur: '#7f9cc0', dorien: '#9bbf8a',
  phrygien: '#c07f7f', lydien: '#b79bd6', mixolydien: '#d6b079',
};

/* ════════════════════════ ACCORDAGE DE L'ORCHESTRE ════════════════════════ */
const accordage = $('#accordage');
const etapes = $$('.etape', accordage);
let accordageTimer = null;

function demarrerAccordage() {
  accordage.hidden = false;
  etapes.forEach((e) => e.classList.remove('actif', 'fait'));
  let i = 0;
  const allumer = () => {
    if (i > 0) etapes[i - 1].classList.remove('actif');
    if (i < etapes.length) {
      etapes[i].classList.add('actif');
      i += 1;
      // Cadence douce ; tourne en boucle tant que le POST n'est pas revenu.
      accordageTimer = setTimeout(allumer, 900);
    } else {
      i = 0; // reboucle : on continue d'animer jusqu'au retour réel
      etapes.forEach((e) => e.classList.add('actif'));
      accordageTimer = setTimeout(() => {
        etapes.forEach((e) => e.classList.remove('actif'));
        allumer();
      }, 700);
    }
  };
  allumer();
}

/* Fige l'état RÉEL : les 4 étapes ont réellement été franchies (rapport reçu). */
function figerAccordageReussite() {
  clearTimeout(accordageTimer);
  etapes.forEach((e) => { e.classList.remove('actif'); e.classList.add('fait'); });
}
function arreterAccordageEchec() {
  clearTimeout(accordageTimer);
  etapes.forEach((e) => e.classList.remove('actif', 'fait'));
  accordage.hidden = true;
}

/* ═══════════════════════════ COMPOSER (POST) ══════════════════════════════ */
const form = $('#form-composer');
const btn = $('#btn-composer');
const champErreur = $('#form-erreur');

form.addEventListener('submit', async (ev) => {
  ev.preventDefault();
  const intention = $('#intention').value.trim();
  const nom = $('#nom').value.trim();
  champErreur.hidden = true;

  if (!intention) { return montrerErreur('Décrivez votre musique avant de composer.'); }
  if (!/^[A-Za-z0-9_-]+$/.test(nom)) {
    return montrerErreur('Nom invalide — lettres, chiffres, tiret et underscore uniquement.');
  }

  btn.disabled = true;
  btn.querySelector('.bouton-or__label').textContent = 'Accordage…';
  demarrerAccordage();

  try {
    const reponse = await fetch('/api/composer', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ intention, nom }),
    });
    const data = await reponse.json();
    if (!reponse.ok) {
      arreterAccordageEchec();
      // Message d'erreur RÉEL renvoyé par le serveur (aucune fausse réussite).
      montrerErreur(data.detail || `Échec (HTTP ${reponse.status}).`);
      return;
    }
    figerAccordageReussite();
    afficherRapport(data);
    await chargerCatalogue();      // la nouvelle pièce apparaît dans la collection
    $('#rapport').scrollIntoView({ behavior: 'smooth', block: 'start' });
  } catch (err) {
    arreterAccordageEchec();
    montrerErreur(`Erreur réseau : ${err.message}`);
  } finally {
    btn.disabled = false;
    btn.querySelector('.bouton-or__label').textContent = 'Composer';
  }
});

function montrerErreur(msg) {
  champErreur.textContent = msg;
  champErreur.hidden = false;
}

/* ═══════════════════════════ RAPPORT RÉVÉLÉ ═══════════════════════════════ */
function afficherRapport(d) {
  const rapport = $('#rapport');
  const t = d.traduction;

  // Frise d'accords : pastilles dorées, sommet de tension mis en valeur.
  const sommet = d.interpretation.sommet;
  const frise = $('#frise');
  frise.innerHTML = '';
  t.grille_noms.forEach((nom, idx) => {
    const el = document.createElement('div');
    el.className = 'accord';
    el.style.animationDelay = `${idx * 70}ms`;
    if (sommet && (idx + 1) === sommet.mesure) {
      el.classList.add('sommet');
      el.innerHTML = `<span class="accord__tag">sommet · ${pourcent(sommet.tension)}</span>${nom}`;
    } else {
      el.textContent = nom;
    }
    frise.appendChild(el);
  });

  // Carte ensemble : nom + pupitres (programme GM + rôle).
  if (d.ensemble) {
    const pup = d.ensemble.pupitres
      .map((p) => `${escape(p.nom)} <span style="opacity:.6">GM${p.programme_gm} · ${escape(p.role)}</span>`)
      .join(' · ');
    $('#info-ensemble').innerHTML = `
      <h4>ensemble</h4>
      <div class="valeur" style="font-size:1.3rem">${escape(d.ensemble.nom)}</div>
      <div class="detail">${d.ensemble.instruments.length} pupitres&nbsp;— ${pup}</div>`;
  } else {
    $('#info-ensemble').innerHTML = '';
  }

  // Cartes d'info : mode+couleur, gamme, sommet, justesse.
  const couleur = COULEUR_MODE[t.mode] || '#c9a24b';
  $('#info-mode').innerHTML = `
    <h4>mode &amp; couleur</h4>
    <div class="valeur"><span class="pastille-couleur" style="color:${couleur}"></span>${cap(t.mode)}</div>
    <div class="detail">${escape(t.mode_couleur)} — tonalité ${escape(t.tonalite)}</div>`;

  $('#info-gamme').innerHTML = `
    <h4>gamme</h4>
    <div class="valeur" style="font-size:1.25rem">${t.gamme_noms.map(escape).join(' · ')}</div>
    <div class="detail">${t.tempo}&nbsp;BPM · ${t.nb_mesures} mesures</div>`;

  if (sommet) {
    $('#info-sommet').innerHTML = `
      <h4>sommet de tension</h4>
      <div class="valeur">mesure ${sommet.mesure} — ${escape(sommet.accord)}</div>
      <div class="detail">${escape(sommet.fonction)} · tension ${pourcent(sommet.tension)} · vélocité ${sommet.velocite_base}</div>`;
  } else {
    $('#info-sommet').innerHTML = `<h4>sommet de tension</h4><div class="detail">—</div>`;
  }

  const c = d.composition, corr = d.correction, itp = d.interpretation;
  const justesse = corr.deja_juste
    ? `déjà juste — 0 correction sur ${corr.n_notes} notes`
    : `${corr.n_corrigees} corrigée(s) / ${corr.n_notes}`;
  $('#info-justesse').innerHTML = `
    <h4>justesse vérifiée</h4>
    <div class="valeur">${c.fautes_harmoniques} faute · ${itp.n_pitch_changes} hauteur changée</div>
    <div class="detail">${escape(justesse)} · fautes après : ${corr.fautes_apres} · ${c.voix} voix / ${c.notes} notes</div>`;

  // Traduction mot -> paramètre (chaque ligne du traducteur réel).
  const ul = $('#justifications');
  ul.innerHTML = '';
  t.justifications.forEach(([mot, conseq]) => {
    const li = document.createElement('li');
    li.innerHTML = `<span class="mot">${escape(mot)}</span><span class="conseq">${escape(conseq)}</span>`;
    ul.appendChild(li);
  });

  const mi = $('#mots-ignores');
  if (t.mots_ignores.length) {
    mi.innerHTML = `<strong>mots ignorés (non devinés)&nbsp;:</strong> ${t.mots_ignores.map(escape).join(', ')}`;
  } else {
    mi.innerHTML = `<strong>mots ignorés&nbsp;:</strong> aucun — chaque mot reconnu a produit un paramètre.`;
  }

  // Actions : écouter + partition de la pièce produite.
  const actions = $('#rapport-actions');
  actions.innerHTML = '';
  if (d.master_nom) {
    const a = lienBouton(`/api/audio/${d.master_nom}`, '↓ télécharger l\'audio', false);
    actions.appendChild(a);
  }
  if (d.a_pdf && d.master_nom) {
    actions.appendChild(lienBouton(`/api/pdf/${d.master_nom}`, '♪ voir la partition (PDF)', false));
  }

  rapport.hidden = false;
  rapport.classList.remove('reveler');
  void rapport.offsetWidth; // relance l'animation
  rapport.classList.add('reveler');
}

function lienBouton(href, texte, absent) {
  const a = document.createElement('a');
  a.className = 'lien-or' + (absent ? ' absent' : '');
  a.href = href; a.target = '_blank'; a.rel = 'noopener';
  a.textContent = texte;
  return a;
}

/* ═══════════════════════════ CATALOGUE (cartes) ═══════════════════════════ */
/* La collection reflète le catalogue RÉEL du bibliothécaire (/api/catalogue).
   La recherche filtre en direct via ?q= ; les champs inconnus restent sobres
   ("intention inconnue", "ensemble ?") — honnête, jamais inventé. */
async function chargerCatalogue(q = '') {
  const cont = $('#catalogue');
  const compte = $('#recherche-compte');
  try {
    const url = q ? `/api/catalogue?q=${encodeURIComponent(q)}` : '/api/catalogue';
    const rep = await fetch(url);
    if (!rep.ok) throw new Error(`HTTP ${rep.status}`);
    const { entrees, n } = await rep.json();
    cont.innerHTML = '';
    if (compte) {
      compte.textContent = q
        ? `${n} pièce${n > 1 ? 's' : ''} pour « ${q} »`
        : `${n} pièce${n > 1 ? 's' : ''} au catalogue`;
    }
    if (!entrees.length) {
      cont.innerHTML = q
        ? `<p class="catalogue__vide">aucune pièce ne correspond à « ${escape(q)} ».</p>`
        : '<p class="catalogue__vide">aucune pièce dans output/ pour l\'instant — composez la première.</p>';
      return;
    }
    entrees.forEach((p) => cont.appendChild(cartepiece(p)));
  } catch (err) {
    cont.innerHTML = `<p class="catalogue__vide">catalogue indisponible : ${escape(err.message)}</p>`;
  }
}

function puce(valeur, classe) {
  // Puce dorée pour un fait connu ; sobre et grisée si inconnu (jamais inventé).
  return valeur
    ? `<span class="puce ${classe}">${escape(valeur)}</span>`
    : '';
}

function cartepiece(p) {
  const carte = document.createElement('article');
  carte.className = 'piece';

  const dedicace = p.intention
    ? `<p class="piece__dedicace">« ${escape(p.intention)} »</p>`
    : `<p class="piece__dedicace muet">intention inconnue</p>`;

  const duree = p.duree_s != null ? `${p.duree_s.toFixed(1)} s` : 'durée ?';
  // Puces de faits musicaux RÉELS (omises si null — pas de remplissage fabriqué).
  const puces = [
    puce(p.ensemble, 'puce--ensemble'),
    puce(p.signature ? `signature ${p.signature}` : null, 'puce--signature'),
    puce(p.mode ? cap(p.mode) : null, 'puce--mode'),
    puce(p.tonalite, 'puce--tonalite'),
    puce(p.rythme ? `rythme ${p.rythme}` : null, 'puce--rythme'),
  ].join('');
  const pucesBloc = puces
    ? `<div class="piece__puces">${puces}</div>`
    : '<div class="piece__puces muet">métadonnées musicales non enregistrées</div>';

  carte.innerHTML = `
    <h3 class="piece__nom">${escape(joliNom(p.nom))}</h3>
    ${dedicace}
    ${pucesBloc}
    <div class="piece__meta"><span>${duree}</span><span>WAV 44,1 kHz</span></div>
    <div class="lecteur">
      <button class="lecteur__play" aria-label="lecture">▶</button>
      <div class="viz repos">${'<span class="viz__barre"></span>'.repeat(28)}</div>
      <span class="lecteur__libelle"></span>
    </div>
    <div class="piece__liens">
      <a class="lien-or" href="/api/audio/${p.nom}" target="_blank" rel="noopener">audio</a>
      <a class="lien-or ${p.a_pdf ? '' : 'absent'}" href="/api/pdf/${p.nom}" target="_blank" rel="noopener">voir la partition</a>
    </div>`;

  brancherLecteur(carte, p.nom);
  return carte;
}

/* ─── Recherche en direct (debounce léger, déterministe côté serveur) ──────── */
const champRecherche = $('#recherche');
if (champRecherche) {
  let rechercheTimer = null;
  champRecherche.addEventListener('input', () => {
    clearTimeout(rechercheTimer);
    const q = champRecherche.value.trim();
    rechercheTimer = setTimeout(() => chargerCatalogue(q), 180);
  });
}

/* ═══════════════ LECTEUR + VISUALISEUR (vrai spectre WebAudio) ════════════ */
let audioCtxPartage = null;
let lectureCourante = null; // { audio, stop } — une seule lecture à la fois

function brancherLecteur(carte, nom) {
  const bouton = $('.lecteur__play', carte);
  const viz = $('.viz', carte);
  const barres = $$('.viz__barre', viz);
  const libelle = $('.lecteur__libelle', carte);
  const audio = new Audio(`/api/audio/${nom}`);
  audio.preload = 'none';
  audio.crossOrigin = 'anonymous';

  let analyser = null;
  let rafId = null;
  let dataArray = null;
  let modeReel = false; // true si AnalyserNode branché (spectre réel)

  function essayerAnalyser() {
    if (analyser) return true;
    try {
      audioCtxPartage = audioCtxPartage || new (window.AudioContext || window.webkitAudioContext)();
      const src = audioCtxPartage.createMediaElementSource(audio);
      analyser = audioCtxPartage.createAnalyser();
      analyser.fftSize = 64;
      src.connect(analyser);
      analyser.connect(audioCtxPartage.destination);
      dataArray = new Uint8Array(analyser.frequencyBinCount);
      modeReel = true;
      return true;
    } catch (e) {
      modeReel = false; // repli : animation décorative honnêtement libellée
      return false;
    }
  }

  function animer() {
    if (modeReel && analyser) {
      analyser.getByteFrequencyData(dataArray);
      barres.forEach((b, i) => {
        const v = dataArray[i % dataArray.length] / 255;
        b.style.height = `${Math.max(8, v * 100)}%`;
      });
    } else {
      // Animation décorative déterministe au rythme (NON liée au spectre).
      const tt = audio.currentTime;
      barres.forEach((b, i) => {
        const v = 0.5 + 0.5 * Math.sin(tt * 6 + i * 0.5) * Math.cos(tt * 2.3 + i);
        b.style.height = `${Math.max(8, Math.abs(v) * 90)}%`;
      });
    }
    rafId = requestAnimationFrame(animer);
  }

  bouton.addEventListener('click', async () => {
    if (!audio.paused) { audio.pause(); return; }
    // Stoppe toute autre lecture en cours (une scène à la fois).
    if (lectureCourante && lectureCourante.audio !== audio) lectureCourante.stop();
    essayerAnalyser();
    if (audioCtxPartage && audioCtxPartage.state === 'suspended') await audioCtxPartage.resume();
    libelle.textContent = modeReel ? 'spectre réel' : 'animation décorative';
    try { await audio.play(); } catch (e) { libelle.textContent = `lecture impossible : ${e.message}`; }
  });

  audio.addEventListener('play', () => {
    bouton.textContent = '❚❚'; bouton.classList.add('joue');
    viz.classList.remove('repos');
    lectureCourante = { audio, stop: () => audio.pause() };
    cancelAnimationFrame(rafId); animer();
  });
  const auRepos = () => {
    bouton.textContent = '▶'; bouton.classList.remove('joue');
    viz.classList.add('repos');
    cancelAnimationFrame(rafId);
    barres.forEach((b) => (b.style.height = '10%'));
  };
  audio.addEventListener('pause', auRepos);
  audio.addEventListener('ended', auRepos);
}

/* ───────────────────────────────── OUTILS ───────────────────────────────── */
function escape(s) {
  return String(s == null ? '' : s).replace(/[&<>"']/g, (c) => (
    { '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]
  ));
}
function cap(s) { return s ? s.charAt(0).toUpperCase() + s.slice(1) : s; }
function pourcent(x) { return `${Math.round((x || 0) * 100)}%`; }
function joliNom(nom) {
  return nom.replace(/_interprete$/, '').replace(/_corrige$/, '').replace(/_/g, ' ');
}

/* ─────────────────────────────── DÉMARRAGE ──────────────────────────────── */
chargerCatalogue();

/* ════════════════════════════════════════════════════════════════════════════
   VOTRE PARTITION — import (drag & drop) -> 3 versions (brute/corrigée/interprétée)
   Honnêteté : la progression ILLUSTRE les 5 phases réelles ; l'état final affiché
   (inspection, grille, nb corrigées, 0 hauteur changée) provient TOUJOURS du
   rapport réel renvoyé par /api/importer. Les lecteurs jouent les vrais masters.
   ════════════════════════════════════════════════════════════════════════════ */
const formImport = $('#form-importer');
if (formImport) {
  const depot = $('#depot');
  const champFichier = $('#depot-fichier');
  const choisi = $('#depot-choisi');
  const btnImport = $('#btn-importer');
  const erreurImport = $('#import-erreur');
  const progres = $('#import-progres');
  const etapesImport = $$('.etape', progres);
  let progresTimer = null;

  function montrerErreurImport(msg) {
    erreurImport.textContent = msg;
    erreurImport.hidden = false;
  }
  function afficherChoisi(file) {
    if (file) {
      choisi.textContent = `✓ ${file.name} (${(file.size / 1024).toFixed(1)} Ko)`;
      choisi.hidden = false;
    } else {
      choisi.hidden = true;
    }
  }

  /* Drag & drop : surbrillance de la zone + dépôt du fichier. */
  ['dragenter', 'dragover'].forEach((ev) =>
    depot.addEventListener(ev, (e) => { e.preventDefault(); depot.classList.add('survol'); }));
  ['dragleave', 'drop'].forEach((ev) =>
    depot.addEventListener(ev, (e) => { e.preventDefault(); depot.classList.remove('survol'); }));
  depot.addEventListener('drop', (e) => {
    const f = e.dataTransfer.files && e.dataTransfer.files[0];
    if (f) { champFichier.files = e.dataTransfer.files; afficherChoisi(f); }
  });
  champFichier.addEventListener('change', () => afficherChoisi(champFichier.files[0]));

  /* Progression : allume les 5 phases en boucle tant que le POST n'est pas revenu. */
  function demarrerProgres() {
    progres.hidden = false;
    etapesImport.forEach((e) => e.classList.remove('actif', 'fait'));
    let i = 0;
    const allumer = () => {
      etapesImport.forEach((e, k) => e.classList.toggle('actif', k === i));
      i = (i + 1) % etapesImport.length;
      progresTimer = setTimeout(allumer, 800);
    };
    allumer();
  }
  function figerProgres() {
    clearTimeout(progresTimer);
    etapesImport.forEach((e) => { e.classList.remove('actif'); e.classList.add('fait'); });
  }
  function arreterProgres() {
    clearTimeout(progresTimer);
    etapesImport.forEach((e) => e.classList.remove('actif', 'fait'));
    progres.hidden = true;
  }

  formImport.addEventListener('submit', async (ev) => {
    ev.preventDefault();
    erreurImport.hidden = true;
    const file = champFichier.files[0];
    if (!file) return montrerErreurImport('Choisissez ou déposez une partition (.mxl ou .mid).');
    const nom = $('#import-nom').value.trim();
    if (nom && !/^[A-Za-z0-9_-]+$/.test(nom)) {
      return montrerErreurImport('Nom invalide — lettres, chiffres, tiret et underscore uniquement.');
    }
    const grille = $('#import-grille').value.trim();

    const fd = new FormData();
    fd.append('fichier', file);
    fd.append('nom', nom);
    fd.append('grille', grille);

    btnImport.disabled = true;
    btnImport.querySelector('.bouton-or__label').textContent = 'Import en cours…';
    demarrerProgres();
    try {
      const rep = await fetch('/api/importer', { method: 'POST', body: fd });
      const data = await rep.json();
      if (!rep.ok) {
        arreterProgres();
        return montrerErreurImport(data.detail || `Échec (HTTP ${rep.status}).`);
      }
      figerProgres();
      afficherResultatImport(data);
      await chargerCatalogue();      // les 3 nouvelles pièces apparaissent dans la collection
      $('#import-resultat').scrollIntoView({ behavior: 'smooth', block: 'start' });
    } catch (err) {
      arreterProgres();
      montrerErreurImport(`Erreur réseau : ${err.message}`);
    } finally {
      btnImport.disabled = false;
      btnImport.querySelector('.bouton-or__label').textContent = 'Importer et jouer';
    }
  });

  /* RÉSULTAT : inspection réelle + 3 cartes côte à côte (faits du rapport). */
  function afficherResultatImport(d) {
    const res = $('#import-resultat');
    const ins = d.inspection;
    const tess = ins.tessiture ? `${ins.tessiture.grave.nom} → ${ins.tessiture.aigu.nom}` : '—';
    const instr = ins.instruments.length ? ins.instruments[0].instrument_gm : '—';
    const conv = d.conversion && d.conversion.effectuee
      ? ' · converti MusicXML → MIDI (music21)' : '';
    $('#import-inspection').innerHTML =
      `<strong style="color:var(--or-clair)">${escape(joliNom(d.nom))}</strong> — `
      + `${ins.notes} notes · ${ins.mesures} mesures · tessiture ${escape(tess)} · `
      + `instrument ${escape(instr)}${conv}`;

    const v = d.versions;
    const corr = v.corrigee;
    const grilleTxt = `${(d.grille.noms || []).join(' ')} (${escape(d.grille.source)})`;
    const rapBrute = `partition telle quelle — ${v.brute.duree_s} s`;
    const rapCorr = corr.deja_juste
      ? `grille <strong>${escape(grilleTxt)}</strong> — déjà juste, 0 correction sur ${corr.n_notes} notes`
      : `grille <strong>${escape(grilleTxt)}</strong> — <strong>${corr.n_corrigees}</strong> note(s) corrigée(s) / ${corr.n_notes}`;
    const rapInterp = `<strong>${v.interpretee.n_pitch_changes} hauteur changée</strong> — nuances liées à la tension`;

    const cartes = $('#import-cartes');
    cartes.innerHTML = '';
    cartes.appendChild(carteVersion('BRUTE', v.brute, rapBrute, false));
    cartes.appendChild(carteVersion('CORRIGÉE', corr, rapCorr, false));
    cartes.appendChild(carteVersion('INTERPRÉTÉE', v.interpretee, rapInterp, true));

    res.hidden = false;
    res.classList.remove('reveler'); void res.offsetWidth; res.classList.add('reveler');
  }

  function carteVersion(titre, v, rapportHtml, ok) {
    const carte = document.createElement('article');
    carte.className = 'vcarte';
    carte.innerHTML = `
      <h3 class="vcarte__titre">${titre}</h3>
      <p class="vcarte__rapport ${ok ? 'ok' : ''}">${rapportHtml}</p>
      <div class="lecteur">
        <button class="lecteur__play" aria-label="lecture">▶</button>
        <div class="viz repos">${'<span class="viz__barre"></span>'.repeat(28)}</div>
        <span class="lecteur__libelle"></span>
      </div>
      <div class="vcarte__meta">${v.duree_s} s · WAV 44,1 kHz</div>
      <div class="vcarte__liens">
        <a class="lien-or" href="/api/audio/${v.nom}" target="_blank" rel="noopener">audio</a>
        <a class="lien-or" href="/api/pdf/${v.nom}" target="_blank" rel="noopener">voir la partition</a>
      </div>`;
    brancherLecteur(carte, v.nom);
    return carte;
  }
}
