"use strict";
/* Pages alimentées par la mémoire de l'application : replay, carnet, records, aéroport. */
const heureDe = (t) => new Date(t * 1000).toLocaleTimeString("fr-FR", { hour: "2-digit", minute: "2-digit" });
const jourDe = (t) => new Date(t * 1000).toLocaleDateString("fr-FR", { weekday: "short", day: "numeric", month: "short" }).replace(PREMIER, "1er ");
const minuit = (t) => { const d = new Date(t * 1000); d.setHours(0, 0, 0, 0); return d.getTime() / 1000; };
const quand = (t) => minuit(t) === minuit(Date.now() / 1000) ? `aujourd’hui à ${heureDe(t)}` : `${jourDe(t)} à ${heureDe(t)}`;
const cleJour = (d) => `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, "0")}-${String(d.getDate()).padStart(2, "0")}`;
const vide = (el, texte) => el.replaceChildren(Object.assign(document.createElement("li"), { className: "vide", textContent: texte }));

/* Une carte photo. La photo n'est demandée que lorsque la carte devient visible. */
const visibles = new IntersectionObserver((l) => {
  for (const e of l) if (e.isIntersecting) { visibles.unobserve(e.target); e.target.charger(); }
}, { rootMargin: "150px" });
function cartePhoto(a, titre, detail, badge, coin) {
  const li = document.createElement("li"), b = ajouter(li, "button");
  b.type = "button";
  const classe = Avions.classe(a), pays = Avions.pays(a);
  b.innerHTML = Avions.silhouette(classe, a.type).replace("<svg", '<svg class="fond"');
  if (badge) ajouter(b, "span", badge, "badge");
  if (coin) ajouter(b, "em", coin);
  const bas = ajouter(b, "span", undefined, "bas"), n = ajouter(bas, "b");
  n.innerHTML = Avions.drapeau(pays) + Avions.insigne({ hex: a.hex, remarquable: a.militaire && "militaire" });
  ajouter(n, "span", titre);
  ajouter(bas, "small", detail);
  b.onclick = () => detail_(a.hex);
  li.charger = () => Photos.de(a).then((p) => {
    if (!p) return;
    const img = new Image();
    img.alt = "";
    img.title = "© " + p.auteur;
    img.onload = () => { b.querySelector("svg.fond")?.remove(); b.prepend(img); };
    img.src = p.src;
  });
  visibles.observe(li);
  return li;
}

/* Les jours où un avion est passé, une case par jour sur 18 semaines. */
function calendrier(z, jours) {
  if (!jours?.length) return;
  const vus = new Set(jours), cle = cleJour;
  const SEMAINES = 18, fin = new Date(), d = new Date();
  d.setHours(12, 0, 0, 0);
  d.setDate(d.getDate() - (d.getDay() + 6) % 7 - 7 * (SEMAINES - 1));
  let cases = "", moisTexte = "", mois = -1;
  for (let s = 0; s < SEMAINES; s++) {
    const suite = new Date(d); suite.setDate(suite.getDate() + 7);
    // Un mois qui ne commence qu'à la colonne suivante garde la place pour son nom.
    if (d.getMonth() !== mois && s < SEMAINES - 1 && (s || suite.getMonth() === d.getMonth())) { mois = d.getMonth(); moisTexte += `<text x="${26 + s * 18}" y="10">${d.toLocaleDateString("fr-FR", { month: "short" })}</text>`; }
    for (let j = 0; j < 7; j++, d.setDate(d.getDate() + 1)) if (d <= fin || cle(d) === cle(fin)) {
      const vu = vus.has(cle(d));
      cases += `<rect x="${26 + s * 18}" y="${16 + j * 15}" width="15" height="12" rx="3"${vu ? ' class="vu"' : ""}><title>${d.toLocaleDateString("fr-FR", { day: "numeric", month: "long" }).replace(PREMIER, "1er ")}${vu ? " : passé" : ""}</title></rect>`;
    }
  }
  const b = ajouter(z, "div", undefined, "calendrier"), depuis = new Date(jours[0] + "T12:00").toLocaleDateString("fr-FR", { day: "numeric", month: "long", year: "numeric" }).replace(PREMIER, "1er ");
  b.innerHTML = `<h3>Ses passages</h3><svg viewBox="0 0 352 120" role="img" aria-label="Passé ${jours.length} jour${jours.length > 1 ? "s" : ""} depuis le ${depuis}">${moisTexte}<text x="0" y="26">lun.</text><text x="0" y="116">dim.</text>${cases}</svg>`;
  ajouter(b, "p", jours.length > 1 ? `Passé ${nf(jours.length)} jours différents depuis le ${depuis}.` : `Passé un seul jour, le ${depuis}.`);
}

/* Replay */
const Replay = (() => {
  const heures = new Map(), traces = new Map();
  let quarts = [], jour = 0, T = 0, lecture = false, image = 0, avant = 0, dessine = 0, panneaux = 0, session = 0;
  const debutHeure = (t) => Math.floor(t / 3600) * 3600;
  function charger(h) {
    if (heures.has(h)) return heures.get(h).attente;
    const e = { images: [] };
    e.attente = lireJSON("/api/replay/" + h).then((d) => { e.images = d.images; e.genres = d.remarquables || {}; e.pret = true; }).catch(() => heures.delete(h));
    heures.set(h, e);
    while (heures.size > 5) heures.delete(heures.keys().next().value);
    return e.attente;
  }
  const images = (t) => [...(heures.get(debutHeure(t) - 3600)?.images || []), ...(heures.get(debutHeure(t))?.images || []), ...(heures.get(debutHeure(t) + 3600)?.images || [])];
  function construire() {
    const l = images(T);
    let i = l.length - 1;
    while (i >= 0 && l[i][0] > T) i--;
    if (i < 0 || T - l[i][0] > 40) return [];
    const [t0, a0] = l[i], suite = l[i + 1], ok = suite && suite[0] - t0 <= 40;
    const f = ok ? (T - t0) / (suite[0] - t0) : 0, apres = new Map(ok ? suite[1].map((x) => [x[0], x]) : []);
    // Sillage : les dix dernières minutes de chaque avion.
    const pistes = new Map();
    for (let k = i; k >= 0 && t0 - l[k][0] <= 600; k--) for (const x of l[k][1]) { if (!pistes.has(x[0])) pistes.set(x[0], []); pistes.get(x[0]).push([x[3], x[4]]); }
    const genres = heures.get(debutHeure(t0))?.genres || {};
    return a0.map((x) => {
      const y = apres.get(x[0]) || x, m = (n) => x[n] + (y[n] - x[n]) * f, sol = x[5] === "sol";
      const a = { hex: x[0], source: "locale", indicatif: x[1] || null, immat: null, type: x[2] || null, modele: null, au_sol: sol,
        altitude_ft: sol || x[5] === null ? null : Math.round(typeof y[5] === "number" ? m(5) : x[5]), vitesse_kt: x[7],
        cap: x[6] === null || y[6] === null ? x[6] : (x[6] + (((y[6] - x[6] + 540) % 360) - 180) * f + 360) % 360, vario_ft_min: x[8],
        squawk: null, remarquable: genres[x[0]] || null, distance_nm: null, tech: {}, vu_s: 0, lat: m(3), lon: m(4), position_age_s: 0, position_recente: true };
      return { ...a, classe: Avions.classe(a), pays: Avions.pays(a), km: carte.distance(centre || carte.getCenter(), [a.lat, a.lon]) / 1000, sillage: pistes.get(a.hex) || [] };
    }).sort((a, b) => a.km - b.km);
  }
  /* Application arrêtée ou antenne coupée : on passe directement à la suite. */
  function sauter() {
    const l = images(T);
    if (l.some(([t]) => t <= T && T - t <= 40)) return;
    const suite = l.find(([t]) => t > T) || quarts.find(([t]) => t > T && minuit(t) === jour);
    if (suite) T = suite[0];
  }
  function peindre(tout) {
    tous = construire();
    recuA = performance.now();
    if (tout) afficher(); else dessinerCarte();
    const vus = new Set();
    for (const a of tous) {
      if (!marqueurs.has(a.hex)) continue;
      vus.add(a.hex);
      let p = traces.get(a.hex);
      if (!p) traces.set(a.hex, p = L.polyline([], { className: "sillage", interactive: false }).addTo(carte));
      p.setLatLngs([[a.lat, a.lon], ...a.sillage]);
      p.getElement()?.style.setProperty("--h", teinte(a.altitude_ft ?? 0));
    }
    for (const [h, p] of traces) if (!vus.has(h)) { p.remove(); traces.delete(h); }
    $("r-heure").textContent = heureDe(T);
    $("r-temps").value = T - jour;
    $("r-temps").setAttribute("aria-valuetext", heureDe(T));
  }
  function borner() {
    const du = quarts.filter(([t]) => minuit(t) === jour);
    return du.length ? [du[0][0], du.at(-1)[0] + 900] : [jour, jour];
  }
  function tourner(maintenant) {
    if (page !== "replay") return;
    if (lecture && !document.hidden) {
      const h = debutHeure(T);
      charger(h); charger(h + 3600);
      // On attend l'heure suivante plutôt que de sauter dans le vide.
      if (heures.get(h)?.pret) { T += Math.min(.5, (maintenant - avant) / 1000) * $("r-vitesse").value; sauter(); }
      const [, fin] = borner();
      if (T >= fin) { T = fin; jouer(false); }
      if (!carte._animatingZoom && maintenant - dessine > (marqueurs.size > 80 ? 250 : 80)) {
        dessine = maintenant;
        const tout = maintenant - panneaux > 1000;
        if (tout) panneaux = maintenant;
        peindre(tout);
      }
    }
    avant = maintenant;
    image = requestAnimationFrame(tourner);
  }
  function jouer(oui) {
    if (oui && T >= borner()[1]) T = borner()[0];
    lecture = oui;
    $("r-jouer").textContent = oui ? "❚❚" : "▶";
    $("r-jouer").setAttribute("aria-label", oui ? "Pause" : "Lecture");
  }
  function aller(t) { T = t; const s = session; charger(debutHeure(t) - 3600); charger(debutHeure(t)).then(() => { if (s === session && page === "replay") { sauter(); peindre(true); } }); }
  function choisirJour(j) {
    jour = j;
    const du = quarts.filter(([t]) => minuit(t) === j), max = Math.max(1, ...du.map(([, n]) => n));
    $("r-frise").innerHTML = du.map(([t, n]) => `<i style="left:${(t - j) / 864}%;height:${Math.max(6, n / max * 100)}%"></i>`).join("");
    const pic = du.reduce((m, q) => q[1] > m[1] ? q : m, [0, 0]);
    $("r-note").textContent = pic[1] ? `Pointe : ${pic[1]} avions vers ${heureDe(pic[0])}` : "";
    etat("replay", "Replay", `${new Date(j * 1000).toLocaleDateString("fr-FR", { weekday: "long", day: "numeric", month: "long" }).replace(PREMIER, "1er ")}, trafic enregistré`);
    aller((du.find(([t]) => t >= j + 6 * 3600) || du[0] || [j])[0]);
  }
  $("r-jouer").onclick = () => jouer(!lecture);
  $("r-jour").onchange = (e) => choisirJour(+e.target.value);
  $("r-temps").oninput = (e) => { const [d, f] = borner(); aller(Math.min(f, Math.max(d, jour + +e.target.value))); };
  return {
    async ouvrir() {
      const s = ++session;
      afficher();
      etat("replay", "Replay", "Chargement…");
      let d = null;
      try { d = await lireJSON("/api/replay"); } catch {}
      if (s !== session || page !== "replay") return;
      quarts = d?.quarts || [];
      const jours = [...new Set(quarts.map(([t]) => minuit(t)))].reverse();
      $("r-jour").replaceChildren(...jours.map((j) => new Option(jourDe(j), j)));
      if (!jours.length) { etat("replay", "Replay", d ? "Rien d’enregistré pour l’instant" : "Replay indisponible"); $("r-note").textContent = "Le replay se remplit dès que l’antenne locale reçoit des avions."; return; }
      choisirJour(jours[0]);
      jouer(true);
      avant = performance.now();
      cancelAnimationFrame(image);
      image = requestAnimationFrame(tourner);
    },
    fermer() { session++; lecture = false; cancelAnimationFrame(image); heures.clear(); for (const p of traces.values()) p.remove(); traces.clear(); },
  };
})();

/* Barres horizontales : [nom, valeur, texte]. */
function barres(z, l) {
  const max = Math.max(1, ...l.map(([, v]) => v));
  for (const [n, v, texte] of l) {
    const d = ajouter(z, "div", undefined, "secteur");
    ajouter(d, "span", n);
    ajouter(ajouter(d, "span"), "i").style.width = `${v / max * 100}%`;
    ajouter(d, "span", texte);
  }
}

/* Carnet de spotter */
const PageCarnet = (() => {
  let avions = [], vue = "avions", filtre = null, limite = 60;
  const aujourdhui = () => minuit(Date.now() / 1000);
  /* Bilan du mois */
  let moisChoisi = null;
  const nomMois = (m) => new Date(m + "-15T12:00").toLocaleDateString("fr-FR", { month: "long", year: "numeric" });
  async function afficherBilan() {
    const z = $("c-bilan");
    let d;
    try { d = await lireJSON("/api/bilan" + (moisChoisi ? "?mois=" + moisChoisi : "")); } catch { z.replaceChildren(); ajouter(z, "p", "Bilan indisponible.", "vide"); return; }
    if (vue !== "bilan") return;
    z.replaceChildren();
    if (!d.choisi) { ajouter(z, "p", "Le bilan arrive avec les premiers avions reçus.", "vide"); return; }
    const tete = ajouter(z, "div", undefined, "tete"), choix = ajouter(tete, "select");
    choix.setAttribute("aria-label", "Mois");
    for (const m of d.mois) choix.add(new Option(nomMois(m), m));
    choix.value = d.choisi;
    choix.onchange = () => { moisChoisi = choix.value; afficherBilan(); };
    const jour = (j, o = { weekday: "long", day: "numeric", month: "long" }) => new Date(j + "T12:00").toLocaleDateString("fr-FR", o).replace(PREMIER, "1er ");
    const meilleur = d.jours.reduce((m, x) => x[1] > m[1] ? x : m), j = d.journal;
    ajouter(tete, "p", `${d.jours.length} jour${d.jours.length > 1 ? "s" : ""} d’écoute, ${nf(Math.round(d.jours.reduce((s, x) => s + x[1], 0) / d.jours.length))} avions par jour en moyenne. Meilleure journée : ${jour(meilleur[0])}, ${nf(meilleur[1])} avions.`);
    const t = ajouter(z, "div", undefined, "tuiles");
    for (const [n, v] of [["Avions différents", d.avions], ["Nouveaux dans le carnet", d.nouveaux], ["Passages militaires", j.militaire || 0], ["Avions rares", j.rare || 0], ["Codes d’urgence", j.urgence || 0], ["Passages de favoris", j.favori || 0], ["Vols inhabituels", j.inhabituel || 0], ["Croisements de près", j.croisement || 0]]) { const e = ajouter(t, "div"); ajouter(e, "strong", nf(v)); ajouter(e, "span", n); }
    const cartes = (titre, l, detail, badge) => {
      if (!l.length) return;
      ajouter(z, "h2", titre);
      ajouter(z, "ul", undefined, "grille").append(...l.map((a) => cartePhoto(a, a.immat || a.hex.toUpperCase(), [a.type, a.compagnie].filter(Boolean).join(" · ") || "Appareil inconnu", badge(a), detail(a))));
    };
    cartes("Les plus fidèles", d.fideles, (a) => `${a.jours} jours`, () => "");
    cartes("Types vus pour la première fois", d.types, () => "", (a) => a.type);
    const deux = ajouter(z, "div", undefined, "tableaux");
    for (const [titre, l] of [["Compagnies les plus vues", d.compagnies], ["Types les plus vus", d.modeles]]) {
      if (!l.length) continue;
      const s = ajouter(deux, "section", undefined, "panneau");
      ajouter(s, "h2", titre);
      barres(s, l.map(([n, v]) => [n, v, nf(v, v > 1 ? " avions" : " avion")]));
    }
  }
  const valeur = (a, cle) => cle === "pays" ? Avions.pays(a)?.nom || "Pays inconnu" : a[cle] || (cle === "type" ? "Type inconnu" : "Sans compagnie");
  const groupes = (cle) => {
    const g = new Map();
    for (const a of avions) { const v = valeur(a, cle); if (!g.has(v)) g.set(v, []); g.get(v).push(a); }
    return [...g].sort((x, y) => y[1].length - x[1].length || x[0].localeCompare(y[0]));
  };
  const nouveau = (l) => Math.min(...l.map((a) => a.premiere)) >= aujourdhui();
  function afficherCarnet() {
    const q = $("c-recherche").value.trim().toLowerCase(), neufs = $("c-nouveaux").getAttribute("aria-pressed") === "true", tri = $("c-tri").value;
    for (const b of document.querySelectorAll("[data-vue]")) b.setAttribute("aria-pressed", b.dataset.vue === vue);
    const bilan = vue === "bilan" || vue === "stats";
    for (const k of ["c-chiffres", "c-grille", "c-recherche", "c-nouveaux", "c-tri"]) $(k).hidden = bilan;
    $("c-bilan").hidden = vue !== "bilan";
    $("c-stats").hidden = vue !== "stats";
    $("c-filtre").hidden = !filtre;
    if (bilan) { $("c-plus").hidden = true; if (vue === "stats") Statistiques.afficher($("c-stats")); else afficherBilan(); return; }
    if (filtre) $("c-filtre").firstChild.textContent = filtre[1];
    const g = $("c-grille");
    g.classList.toggle("collection", vue !== "avions");
    if (vue !== "avions") {
      const l = groupes(vue).filter(([n, x]) => (!q || (n + " " + (x[0].modele || "")).toLowerCase().includes(q)) && (!neufs || nouveau(x)));
      g.replaceChildren(...l.map(([n, x]) => {
        const li = document.createElement("li"), b = ajouter(li, "button");
        b.type = "button";
        const im = ajouter(b, "span", undefined, "icone");
        im.innerHTML = vue === "pays" ? Avions.drapeau(Avions.pays(x[0])) || "?" : vue === "type" ? Avions.silhouette(Avions.classe(x[0]), x[0].type) : "";
        if (vue === "compagnie") im.textContent = n.split(/\s+/).map((m) => m[0]).join("").slice(0, 2).toUpperCase();
        const t = ajouter(b, "span");
        ajouter(t, "b", n);
        ajouter(t, "small", vue === "type" ? x[0].modele || "" : [...new Set(x.map((a) => a.type).filter(Boolean))].slice(0, 4).join(", "));
        ajouter(b, "strong", nf(x.length));
        if (nouveau(x)) ajouter(b, "span", "Nouveau", "badge");
        b.onclick = () => { filtre = [vue, n]; vue = "avions"; limite = 60; afficherCarnet(); };
        return li;
      }));
      $("c-plus").hidden = true;
      if (!l.length) vide(g, avions.length ? "Aucun résultat." : "Le carnet se remplit dès que l’antenne locale reçoit des avions.");
      return;
    }
    const l = avions.filter((a) => (!filtre || valeur(a, filtre[0]) === filtre[1]) && (!neufs || a.premiere >= aujourdhui())
      && (!q || [a.immat, a.type, a.modele, a.compagnie, a.indicatif, a.hex].join(" ").toLowerCase().includes(q)));
    l.sort((a, b) => tri === "km_min" ? (a.km_min ?? 1e9) - (b.km_min ?? 1e9) : b[tri] - a[tri]);
    g.replaceChildren(...l.slice(0, limite).map((a) => cartePhoto(a, a.immat || a.hex.toUpperCase(), [a.type, a.compagnie].filter(Boolean).join(" · ") || "Appareil inconnu",
      a.premiere >= aujourdhui() ? "Nouveau" : "", a.passages > 1 ? `vu ${nf(a.passages)} fois` : "")));
    $("c-plus").hidden = l.length <= limite;
    if (!l.length) vide(g, avions.length ? "Aucun avion ne correspond." : "Le carnet se remplit dès que l’antenne locale reçoit des avions.");
  }
  for (const b of document.querySelectorAll("[data-vue]")) b.onclick = () => { vue = b.dataset.vue; filtre = null; limite = 60; afficherCarnet(); };
  $("c-recherche").oninput = $("c-tri").onchange = () => { limite = 60; afficherCarnet(); };
  $("c-nouveaux").onclick = (e) => { e.currentTarget.setAttribute("aria-pressed", e.currentTarget.getAttribute("aria-pressed") !== "true"); limite = 60; afficherCarnet(); };
  $("c-plus").onclick = () => { limite += 60; afficherCarnet(); };
  $("c-filtre").lastChild.onclick = () => { filtre = null; afficherCarnet(); };
  return {
    trouver: (hex) => avions.find((a) => a.hex === hex),
    async ouvrir() {
      try { avions = (await lireJSON("/api/carnet")).avions; }
      catch { vide($("c-grille"), "Carnet indisponible."); return; }
      const c = $("c-chiffres");
      c.replaceChildren();
      const sans = (cle, v) => groupes(cle).filter(([n]) => n !== v).length;
      for (const [n, v, neuf] of [["Avions captés", avions.length], ["Premières fois aujourd’hui", avions.filter((a) => a.premiere >= aujourdhui()).length, true], ["Types", sans("type", "Type inconnu")], ["Compagnies", sans("compagnie", "Sans compagnie")], ["Pays", sans("pays", "Pays inconnu")]]) {
        const d = ajouter(c, "div", undefined, neuf ? "neuf" : undefined);
        ajouter(d, "strong", nf(v)); ajouter(d, "span", n);
      }
      afficherCarnet();
    },
  };
})();

/* Ce que l'on sait du trajet d'un mouvement. Rien n'est deviné : sans réponse sûre, on le dit. */
const PROVENANCE = { arrivee: ["Provenance", "de"], depart: ["Destination", "vers"] };
const INTERROMPUE = { remise: "Remise de gaz", toucher: "Toucher, puis redécollage" };
const SANS_TRAJET = {
  attente: "Recherche du trajet en cours.",
  indisponible: "Le service de trajets ne répond pas, nouvel essai automatique.",
  sans_indicatif: "L’avion n’a pas donné son indicatif de vol : trajet introuvable.",
  inconnu: "Aucun trajet publié pour cet indicatif.",
  ecarte: "Le trajet publié pour cet indicatif ne passe pas par cet aéroport dans ce sens : il n’est pas affiché.",
};
function ligneTrajet(x) {
  const [nom, mot] = PROVENANCE[x.sens] || PROVENANCE.arrivee;
  if (x.trajet === "connu") return [`${/^[AEIOUYÉÈÎ]/i.test(x.ville || x.code) && mot === "de" ? "d’" : mot + " "}${x.ville || x.code}`, "ville"];
  return [x.trajet === "attente" ? "Recherche du trajet…" : `${nom} inconnue`, "sansville"];
}

/* Fiche d'un avion du carnet, ou d'un vol de Lesquin, dans une fenêtre */
async function detail_(hex, vol) {
  const d = $("detail");
  let f;
  try { f = await lireJSON("/api/fiche/" + encodeURIComponent(hex)); } catch { if (!vol) return; f = {}; }
  const c = f.carnet || PageCarnet.trouver(hex) || {}, connus = (o) => Object.fromEntries(Object.entries(o).filter(([, v]) => v !== null)), a = { ...f, ...connus(c), ...connus(vol || {}), hex };
  d.innerHTML = '<div class="hero"></div><div class="corps"><dl class="mesures"></dl><div class="actions"></div></div><button type="button" class="fermer" aria-label="Fermer" autofocus>✕</button>';
  calendrier(d.querySelector(".corps"), f.carnet?.jours);
  const h = d.firstChild, t = ajouter(h, "div", undefined, "texte"), n = ajouter(t, "h2");
  h.insertAdjacentHTML("afterbegin", Avions.silhouette(Avions.classe(a), a.type));
  n.innerHTML = Avions.drapeau(Avions.pays(a));
  ajouter(n, "span", vol?.indicatif || a.immat || hex.toUpperCase());
  ajouter(t, "p", (vol && !vol.indicatif ? "" : a.compagnie) || f.proprietaire || "Compagnie inconnue");
  ajouter(t, "p", a.modele || a.type || "Modèle inconnu", "modele");
  if (vol) ficheVol(d.querySelector(".corps"), vol);
  const v = [];
  if (vol) v.push(["Immatriculation", a.immat || "–"], ["Pays", Avions.pays(a)?.nom || "–"]);
  if (c.premiere) v.push(["Première capture", quand(c.premiere)], ["Dernier passage", quand(c.derniere)], ["Passages", nf(c.passages)], ["Passé au plus près", nf(c.km_min, " km", 1)], ["Altitude max", nf(c.alt_max, " ft")]);
  if (c.indicatif && !vol) v.push(["Dernier vol", c.indicatif]);
  if (f.annee) v.push(["Construit en", f.annee]);
  v.push(["Type OACI", a.type || "–"], ["Hex", hex.toUpperCase()]);
  mesures(d.querySelector(".corps > dl"), v);
  if (f.direct) {
    const b = ajouter(d.querySelector(".corps > .actions"), "button", "Voir sur la carte");
    b.type = "button"; b.onclick = async () => { b.disabled = true; if (!await voirSurCarte(hex)) b.textContent = "N’est plus reçu"; };
  }
  for (const [nomSite, u] of [["ADS-B Exchange", `https://globe.adsbexchange.com/?icao=${encodeURIComponent(hex)}`]].concat(a.immat ? [["Planespotters", `https://www.planespotters.net/search?q=${encodeURIComponent(a.immat)}`]].concat(vol ? [FR24(a.immat)] : []) : [], vol?.indicatif ? [siteDuVol(vol)] : []))
    Object.assign(ajouter(d.querySelector(".corps > .actions"), "a", nomSite), { href: u, target: "_blank", rel: "noreferrer" });
  d.querySelector(".fermer").onclick = () => d.close();
  d.onclick = (e) => { if (e.target === d) d.close(); };
  if (!d.open) d.showModal();
  poserPhoto(h, a, () => h.isConnected);
  Favoris.boutons(ajouter(d.querySelector(".corps"), "div", undefined, "actions favoris"), { hex, immat: a.immat, indicatif: vol?.indicatif || c.indicatif || a.indicatif }, a.compagnie);
}

/* La page du vol chez FlightAware, ou l'historique de l'avion chez Flightradar24 quand l'indicatif manque. */
const FR24 = (immat) => ["Flightradar24", `https://www.flightradar24.com/data/aircraft/${encodeURIComponent(immat.toLowerCase())}`];
const siteDuVol = (x) => x.indicatif ? ["FlightAware", `https://www.flightaware.com/live/flight/${encodeURIComponent(x.indicatif)}`] : x.immat ? FR24(x.immat) : null;
function ficheVol(corps, x) {
  const z = document.createElement("section"), arrivee = x.sens !== "depart";
  z.className = "vol";
  if (x.trajet === "connu") {
    const tr = ajouter(z, "div", undefined, "trajet"), bout = (code, ville, oaci) => Terrain.lien(tr, oaci, (e) => { ajouter(e, "strong", code || "?"); ajouter(e, "span", ville || ""); });
    const ici = [x.ici, $("a-nom").textContent.replace(/ \(.*/, ""), $("a-nom").dataset.oaci], la = [x.code, x.ville, x.escale];
    bout(...(arrivee ? la : ici)); ajouter(tr, "i"); bout(...(arrivee ? ici : la));
  } else {
    ajouter(z, "p", SANS_TRAJET[x.trajet], "sansville");
    const site = siteDuVol(x);
    if (site) Object.assign(ajouter(ajouter(z, "div", undefined, "actions"), "a", `Chercher ${arrivee ? "la provenance" : "la destination"} sur ${site[0]}`, "principal"), { href: site[1], target: "_blank", rel: "noreferrer" });
  }
  mesures(ajouter(z, "dl", undefined, "mesures"), [[INTERROMPUE[x.sens] || (arrivee ? "Atterrissage" : "Décollage"), quand(x.t)], ["Piste", x.piste], ["Indicatif", x.indicatif || "Non reçu"], ...(x.numero ? [["Numéro de vol", x.numero]] : [])]);
  ajouter(z, "h3", "L’appareil");
  corps.prepend(z);
}

/* Records et activité, en tête de la page Station */
async function records() {
  let d;
  try { d = await lireJSON("/api/records"); } catch { vide($("st-records"), "Records indisponibles."); return; }
  const r = d.records, g = $("st-records"), cartesR = [];
  for (const [cle, titre, unite, dec] of [["loin", "Le plus loin", " km", 0], ["haut", "Le plus haut", " ft", 0], ["rapide", "Le plus rapide", " km/h", 0]])
    if (r[cle]) cartesR.push(cartePhoto(r[cle], nf(r[cle].valeur, unite, dec), `${[r[cle].indicatif || r[cle].immat, r[cle].type].filter(Boolean).join(" · ")}, ${jourDe(r[cle].t)}`, titre));
  const dateDe = (j) => new Date(j + "T12:00").toLocaleDateString("fr-FR", { weekday: "long", day: "numeric", month: "long" }).replace(PREMIER, "1er ");
  if (d.meilleur_jour) {
    const li = document.createElement("li"), b = ajouter(li, "div", undefined, "carte-jour");
    ajouter(b, "span", "Meilleure journée", "badge");
    const s = ajouter(b, "span", undefined, "bas");
    ajouter(s, "b", nf(d.meilleur_jour[1], " avions")); ajouter(s, "small", dateDe(d.meilleur_jour[0]));
    cartesR.push(li);
  }
  g.replaceChildren(...cartesR);
  if (!cartesR.length) vide(g, "Les records arrivent avec les premiers avions reçus.");
  // Les mêmes colonnes que la santé de l'antenne : 30 jours, et la valeur au toucher.
  const par = new Map(d.jours), l = [], j = new Date();
  j.setHours(12, 0, 0, 0); j.setDate(j.getDate() - 29);
  for (let i = 0; i < 30; i++, j.setDate(j.getDate() + 1)) { const cle = cleJour(j); l.push([String(j.getDate()), par.get(cle) ?? null, dateDe(cle), i === 29 && par.has(cle) ? "journée en cours" : ""]); }
  if (d.jours.length) colonnes($("st-jours"), l, { format: (v) => nf(v, v > 1 ? " avions" : " avion"), etiquettes: innerWidth < 700 ? 6 : 12, signaler: false });
  else vide($("st-jours"), "Les premiers jours arrivent avec les premiers avions reçus.");
}

/* Lille-Lesquin */
const TEMPS = { DZ: "bruine", RA: "pluie", SN: "neige", SG: "neige en grains", PL: "granules de glace", GR: "grêle", GS: "grésil", BR: "brume", FG: "brouillard", HZ: "brume sèche", FU: "fumée", SQ: "grains", TS: "orage" };
const ROSE = ["nord", "nord-est", "est", "sud-est", "sud", "sud-ouest", "ouest", "nord-ouest"];
function ciel(m) {
  const l = m.temps.map((c) => [/^\+/.test(c) ? "forte" : "", /SH/.test(c) ? "averses de" : "", ...(c.replace(/^[+-]?(VC)?(SH|FZ|DR|BL|MI|BC|PR)?/, "").match(/../g) || []).map((x) => TEMPS[x]), /^-/.test(c) ? "faible" : "", /FZ/.test(c) ? "verglaçante" : ""].filter(Boolean).join(" "));
  if (l.length) return l.join(", ");
  const o = m.nuages.map(([n]) => n);
  return o.includes("OVC") ? "couvert" : o.includes("BKN") ? "très nuageux" : o.includes("SCT") ? "nuageux" : o.includes("FEW") ? "peu nuageux" : "dégagé";
}
function rose(pistes, m, active) {
  const R = 100, [x0, y0] = [0, 0], ref = pistes[0].seuil, k = Math.PI / 180;
  const pt = ([la, lo]) => [(lo - ref[1]) * 111.195 * Math.cos(ref[0] * k), -(la - ref[0]) * 111.195];
  const p = pistes.map((q) => ({ ...q, p: pt(q.seuil) }));
  const xs = p.map((q) => q.p[0]), ys = p.map((q) => q.p[1]), mx = (Math.min(...xs) + Math.max(...xs)) / 2, my = (Math.min(...ys) + Math.max(...ys)) / 2;
  const e = 120 / Math.max(Math.max(...xs) - Math.min(...xs), Math.max(...ys) - Math.min(...ys));
  const pos = (q) => [(q.p[0] - mx) * e, (q.p[1] - my) * e];
  let s = `<circle r="${R}" class="fondrose"/>`;
  for (let d = 0; d < 360; d += 30) s += `<path d="M0 ${-R}v${d % 90 ? 6 : 10}" transform="rotate(${d})" class="grad"/>`;
  s += [["N", 0, -80], ["E", 82, 4], ["S", 0, 88], ["O", -82, 4]].map(([t, x, y]) => `<text x="${x}" y="${y}">${t}</text>`).join("");
  for (let i = 0; i < p.length; i += 2) { const [a, b] = [pos(p[i]), pos(p[i + 1])]; s += `<path d="M${a}L${b}" class="piste"/><path d="M${a}L${b}" class="axe"/>`; }
  for (const q of p) {
    const [x, y] = pos(q), c = q.cap * k, dx = -Math.sin(c) * 14, dy = Math.cos(c) * 14, on = q.nom === active;
    s += `<text x="${x + dx}" y="${y + dy + 4}" class="seuil${on ? " active" : ""}">${q.nom}</text>`;
    if (on) s += `<path d="M0 -9l7 16-7-4-7 4z" class="sens" transform="translate(${x + Math.sin(c) * 16} ${y - Math.cos(c) * 16}) rotate(${q.cap})"/>`;
  }
  if (m && m.vent_de !== null && m.vent_kt) s += `<g transform="rotate(${m.vent_de})"><path d="M0 -118v26m-7 -9l7 10 7-10" class="vent"/></g>`;
  return `<svg viewBox="-122 -122 244 244" role="img" aria-label="Pistes et vent">${s}</svg>`;
}
/* Bulletin environnemental de l'aéroport de Lille, 3e trimestre 2025 : part des mouvements par piste, en %. */
const BULLETIN = { LFQQ: { 26: 69.5, "08": 30.5 } };
function tour(d, pistes, oaci) {
  const total = Object.values(d.parts).reduce((s, n) => s + n, 0), p = $("a-parts");
  p.replaceChildren();
  barres(p, Object.entries(d.parts).sort((a, b) => b[1] - a[1]).map(([n, v]) => ["Piste " + n, v, nf(v / total * 100, " %")]));
  const b = BULLETIN[oaci];
  $("a-parts-note").textContent = total ? `${nf(total)} mouvement${total > 1 ? "s" : ""} capté${total > 1 ? "s" : ""} depuis le ${new Date(d.depuis * 1000).toLocaleDateString("fr-FR", { day: "numeric", month: "long" }).replace(PREMIER, "1er ")}.${b ? " Pour comparer, l’aéroport comptait au 3e trimestre 2025 : " + Object.entries(b).sort((x, y) => y[1] - x[1]).map(([n, v]) => `${nf(v, " %", 1)} en piste ${n}`).join(" et ") + "." : ""}` : "Aucun mouvement capté pour l’instant.";
  $("a-remises").replaceChildren(...d.remises.map((x) => {
    const li = document.createElement("li"), e = ajouter(li, "button");
    e.type = "button";
    ajouter(e, "time", heureDe(x.t));
    const c = ajouter(e, "span"), t = ajouter(c, "b");
    t.innerHTML = Avions.drapeau(Avions.pays(x));
    ajouter(t, "span", x.indicatif || x.immat || x.hex.toUpperCase());
    ajouter(c, "small", `${INTERROMPUE[x.sens]}, ${jourDe(x.t)}`);
    ajouter(c, "small", [x.compagnie, x.type].filter(Boolean).join(" · "));
    ajouter(e, "em", x.piste).title = "Piste " + x.piste;
    e.onclick = () => detail_(x.hex, x);
    return li;
  }));
  if (!d.remises.length) vide($("a-remises"), "Aucune pour l’instant. Un avion qui remonte juste après son approche s’inscrira ici.");
  const c = $("a-changements");
  c.replaceChildren();
  for (const x of d.changements.slice(0, 8)) { const li = ajouter(c, "li"); ajouter(li, "span", `${x.de} → ${x.vers}`); ajouter(li, "small", quand(x.t)); }
  if (!d.changements.length) vide(c, "Aucun pour l’instant.");
}
let suiteAeroport;
async function pageAeroport() {
  clearTimeout(suiteAeroport);
  if (page !== "aeroport") return;
  suiteAeroport = setTimeout(pageAeroport, 30000);
  let d;
  try { d = await lireJSON("/api/aeroport"); } catch { $("a-piste").textContent = "Données indisponibles."; return; }
  if (!d.aeroport) { $("a-piste").textContent = "Aucun aéroport configuré."; return; }
  Tableau.poser($("a-horaires"), d.aeroport.oaci);
  Ponctualite.poser($("a-ponctualite"), d.aeroport.oaci);
  const m = d.meteo, { nom: n, oaci, pistes } = d.aeroport, dernier = d.mouvements.find((x) => !(x.sens in INTERROMPUE));
  if ($("a-nom").dataset.oaci !== oaci) {
    $("a-nom").dataset.oaci = oaci;
    $("a-nom").replaceChildren();
    const b = ajouter($("a-nom"), "button", `${n} (${oaci})`);
    b.type = "button"; b.title = "Fiche de l’aéroport"; b.onclick = () => Terrain.ouvrir(oaci);
  }
  let active = null, texte = "Piste en service inconnue pour l’instant.";
  if (dernier && Date.now() / 1000 - dernier.t < 7200) { active = dernier.piste; texte = `Piste ${active} en service, d’après ${dernier.sens === "arrivee" ? "l’atterrissage" : "le décollage"} de ${heureDe(dernier.t)}.`; }
  else if (m && m.vent_de !== null && m.vent_kt >= 3) {
    // Sans mouvement récent : la piste principale la mieux face au vent.
    const long = Math.max(...pistes.map((p) => p.km)), face = (p) => Math.cos((p.cap - m.vent_de) * Math.PI / 180);
    active = pistes.filter((p) => p.km === long).sort((a, b) => face(b) - face(a))[0].nom;
    texte = `Piste ${active} probable, d’après le vent.`;
  }
  $("a-piste").textContent = texte;
  $("a-rose").innerHTML = rose(pistes, m, active);
  mesures($("a-meteo"), m ? [
    ["Ciel", ciel(m)], ["Température", nf(m.temp, " °C")],
    ["Vent", m.vent_kt === null ? "–" : m.vent_kt === 0 ? "Calme" : `${nf(m.vent_kt * 1.852)}${m.rafales_kt ? ` à ${nf(m.rafales_kt * 1.852)}` : ""} km/h${m.vent_de === null ? "" : `, ${ROSE[Math.round(m.vent_de / 45) % 8]}`}`],
    ["Visibilité", m.visibilite_m === null ? "–" : m.visibilite_m >= 9999 ? "10 km et plus" : m.visibilite_m >= 5000 ? nf(m.visibilite_m / 1000, " km") : nf(m.visibilite_m, " m")],
    ["Pression", nf(m.qnh, " hPa")], ["Nuages les plus bas", m.nuages.length ? nf(Math.min(...m.nuages.map((x) => x[1])), " ft") : "–"],
  ] : [["Météo", "Indisponible"]]);
  $("a-metar").textContent = m ? `${m.brut}. Source : MET Norway.` : "";
  tour(d, pistes, oaci);
  for (const [sens, compteur] of [["arrivee", "a-nba"], ["depart", "a-nbd"]]) {
    const l = d.mouvements.filter((x) => x.sens === sens), z = $("a-" + sens);
    $(compteur).textContent = `${l.length} en 24 h`;
    z.replaceChildren(...l.map((x) => {
      const li = document.createElement("li"), b = ajouter(li, "button");
      b.type = "button";
      ajouter(b, "time", heureDe(x.t));
      const c = ajouter(b, "span"), t = ajouter(c, "b");
      t.innerHTML = Avions.drapeau(Avions.pays(x));
      ajouter(t, "span", x.indicatif || x.immat || x.hex.toUpperCase());
      ajouter(c, "small", ...ligneTrajet(x));
      ajouter(c, "small", [x.compagnie, x.type].filter(Boolean).join(" · "));
      ajouter(b, "em", x.piste).title = "Piste " + x.piste;
      b.onclick = () => detail_(x.hex, x);
      return li;
    }));
    if (!l.length) vide(z, "Aucun mouvement capté sur 24 h.");
  }
}

/* Journal : avions rares, militaires et codes d'urgence. Une trace, sans notification. */
const CATEGORIES = {
  "Flying Doctors": "Ambulance aérienne", "Police Forces": "Police", "UK National Police Air Service": "Police britannique", Historic: "Avion historique",
  Coastguard: "Garde-côtes", "Aerial Firefighter": "Bombardier d’eau", "Fire Fighting": "Bombardier d’eau", Governments: "Avion gouvernemental",
  "Dictator Alert": "Avion gouvernemental", "Head of State": "Chef d’État", "Royal Aircraft": "Avion royal", "Aerobatic Teams": "Patrouille acrobatique",
  "Jump Johnny Jump": "Parachutisme", "Perfectly Serviceable Aircraft": "Parachutisme", "Ptolemy would be proud": "Cartographie aérienne",
  "Hired Gun": "Prestataire de défense", UAV: "Drone", Oxcart: "Surveillance", Quango: "Organisation internationale", "Gas Bags": "Ballon ou dirigeable",
  Bizjets: "Jet d’affaires", "Special Forces": "Forces spéciales", USAF: "US Air Force", "Other Air Forces": "Armée de l’air", "Toy Soldiers": "Armée de terre",
  "United States Navy": "US Navy", "United States Marine Corps": "US Marines", RAF: "Royal Air Force", "Army Air Corps": "Armée britannique",
  "Royal Navy Fleet Air Arm": "Royal Navy", "Other Navies": "Marine", Gunship: "Hélicoptère ou avion d’attaque",
};
let suiteJournal, genreJournal = "", evenements = [];
const INHABITUELS = { cercles: "Tourne en rond", quadrillage: "Allers-retours parallèles" };
/* Deux avions passés près l'un de l'autre : chacun ouvre sa fiche. */
function ligneCroisement(ul, e) {
  let b;
  try { b = JSON.parse(e.categorie); } catch { return; }
  const li = ajouter(ul, "li", undefined, "croisement"), nomDe = (x) => x.indicatif || x.immat || x.hex.toUpperCase();
  ajouter(li, "time", heureDe(e.debut));
  const c = ajouter(li, "div"), deux = ajouter(c, "div", undefined, "deux");
  for (const x of [e, b]) { const k = ajouter(deux, "button", [nomDe(x), x.type].filter(Boolean).join(" · ")); k.type = "button"; k.onclick = () => detail_(x.hex); }
  ajouter(c, "small", `À ${nf(b.km, " km", 1)} l’un de l’autre, ${b.pieds ? `${nf(b.pieds)} ft d’écart de hauteur` : "à la même altitude"}${e.altitude === null ? "" : `, vers ${nf(e.altitude, " ft")}`}`);
  ajouter(li, "em", "Croisement", "inhabituel");
}
const urgent = (e) => e.genre in URGENCES;
function afficherJournal() {
  for (const b of document.querySelectorAll("[data-genre]")) b.setAttribute("aria-pressed", b.dataset.genre === genreJournal);
  const l = evenements.filter((e) => !genreJournal || (genreJournal === "urgence" ? urgent(e) : genreJournal === "inhabituel" ? e.genre in INHABITUELS : e.genre === genreJournal));
  const jours = new Map();
  for (const e of l) { const j = minuit(e.debut); if (!jours.has(j)) jours.set(j, []); jours.get(j).push(e); }
  $("j-jours").replaceChildren(...[...jours].map(([j, x]) => {
    const s = document.createElement("section");
    s.className = "panneau vols";
    const h = ajouter(s, "h2", new Date(j * 1000).toLocaleDateString("fr-FR", { weekday: "long", day: "numeric", month: "long" }).replace(PREMIER, "1er ") + " ");
    ajouter(h, "span", String(x.length));
    const ul = ajouter(s, "ul");
    for (const e of x) {
      if (e.genre === "croisement") { ligneCroisement(ul, e); continue; }
      const b = ajouter(ajouter(ul, "li"), "button");
      b.type = "button";
      ajouter(b, "time", heureDe(e.debut));
      const c = ajouter(b, "span"), t = ajouter(c, "b");
      t.innerHTML = Avions.drapeau(Avions.pays(e)) + Avions.insigne({ hex: e.hex, remarquable: e.genre === "militaire" && "militaire" });
      ajouter(t, "span", e.indicatif || e.immat || e.hex.toUpperCase());
      ajouter(c, "small", [e.modele || e.type, e.exploitant, urgent(e) ? URGENCES[e.genre] : INHABITUELS[e.genre] || CATEGORIES[e.categorie]].filter(Boolean).join(" · ") || "Appareil inconnu");
      ajouter(c, "small", [e.km_min === null ? "" : `au plus près ${nf(e.km_min, " km")}`, e.altitude === null ? "" : nf(e.altitude, " ft"), e.fin - e.debut >= 60 ? `suivi ${Math.round((e.fin - e.debut) / 60)} min` : "", e.source === "locale" ? "" : `via ${e.source}`].filter(Boolean).join(" · "));
      ajouter(b, "em", urgent(e) ? e.genre : { rare: "Rare", militaire: "Militaire", favori: "Favori" }[e.genre] || "Inhabituel", urgent(e) ? "urgence" : e.genre in INHABITUELS ? "inhabituel" : e.genre);
      b.onclick = () => detail_(e.hex);
    }
    return s;
  }));
  if (!l.length) ajouter($("j-jours"), "p", evenements.length ? "Rien de ce genre pour l’instant." : "Rien à signaler pour l’instant. Les avions rares, les militaires, tes favoris, les vols inhabituels, les croisements et les codes d’urgence s’inscriront ici.", "vide");
}
for (const b of document.querySelectorAll("[data-genre]")) b.onclick = () => { genreJournal = b.dataset.genre; afficherJournal(); };
async function pageJournal() {
  clearTimeout(suiteJournal);
  if (page !== "journal") return;
  suiteJournal = setTimeout(pageJournal, 30000);
  if (document.hidden) return;
  let d;
  try { d = await lireJSON("/api/journal"); } catch { $("j-note").textContent = "Journal indisponible."; return; }
  evenements = d.evenements;
  $("j-note").textContent = "Militaires, avions rares, favoris et vols inhabituels captés par ton antenne, codes 7500, 7600 et 7700 de toutes les sources. Inhabituel : deux tours complets en 20 minutes, ou cinq lignes parallèles, au-dessus de 1 500 ft et hors planeurs. Croisement : deux avions à moins de 5 km et 1 000 ft l’un de l’autre, d’après les positions reçues ; ce n’est pas forcément un incident. Conservé un an. Liste des avions rares : plane-alert-db.";
  afficherJournal();
}
