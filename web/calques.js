"use strict";
/* Calques posés sous les avions : pluie, couloirs, espaces aériens, brouillage GPS et portée de l'antenne. */
const Calques = (() => {
  const PI = Math.PI;
  const lire = (k) => { try { return localStorage.getItem(k); } catch { return null; } };
  const garder = (k, v) => { try { localStorage.setItem(k, v); } catch {} };
  const inverse = (x, y) => [Math.atan(Math.sinh(PI * (1 - 2 * y))) / RAD, x * 360 - 180];
  const mercator = (lat, lon) => { const s = Math.sin(lat * RAD); return [(lon + 180) / 360, .5 - Math.log((1 + s) / (1 - s)) / (4 * PI)]; };
  const sombre = () => getComputedStyle(document.documentElement).colorScheme.includes("dark");
  const heure = (t) => new Date(t * 1000).toLocaleTimeString("fr-FR", { hour: "2-digit", minute: "2-digit" });
  const couches = {}, donnees = {}, minuteries = {}, legendes = {};

  const LISTE = {
    pluie: { nom: "Pluie en direct", detail: "Radar météo, toutes les 10 minutes", pas: 300 },
    eclairs: { nom: "Éclairs en direct", detail: "Sur 300 km, pour le plaisir : ce n’est pas un service d’alerte", pas: 60 },
    couloirs: { nom: "Couloirs aériens", detail: "Où passent les avions captés par ton antenne", pas: 600,
      choix: [["tous", "Toutes altitudes"], ["0", "Sous 10 000 ft"], ["1", "10 000 à 25 000 ft"], ["2", "Au-dessus de 25 000 ft"]] },
    espaces: { nom: "Espaces aériens", detail: "Zones de contrôle, touche la carte pour les lire",
      choix: [["controle", "Contrôlés (CTR et TMA)"], ["ctr", "Aéroports seuls (CTR)"], ["interdit", "Interdits, réglementés, dangereux"], ["tous", "Tous les types"]],
      choix2: [["tout", "Toutes altitudes"], ["bas", "Sous 5 000 ft"], ["moyen", "De 5 000 ft au FL 195"], ["haut", "Au-dessus du FL 195"]] },
    brouillage: { nom: "Brouillage GPS", detail: "Avions à la position imprécise, sur 24 heures", pas: 300 },
    portee: { nom: "Portée de l’antenne", detail: "Ce que tu captes, et ce que le relief permet", pas: 600,
      choix: [["35000", "Vers 35 000 ft"], ["20000", "Vers 20 000 ft"], ["10000", "Vers 10 000 ft"]] },
  };
  const actif = (k) => $("q-" + k)?.checked;
  const choix = (k) => $("q-" + k + "-choix").value;

  /* --- Pluie (RainViewer) --- */
  async function pluie() {
    const d = await lireJSON("https://api.rainviewer.com/public/weather-maps.json");
    const image = d.radar.past.at(-1);
    if (!image) throw new Error("aucune image");
    if (!couches.pluie || donnees.pluie !== image.path) {
      donnees.pluie = image.path;
      // Le service s'arrête au zoom 7 : au-delà, l'image est agrandie. Dalles de 512 pour quatre fois moins de demandes.
      const c = L.tileLayer(`${d.host}${image.path}/512/{z}/{x}/{y}/2/1_1.png`, { pane: "pluie", tileSize: 512, zoomOffset: -1, minZoom: 1, maxNativeZoom: 8, maxZoom: 16, opacity: .6, attribution: "Pluie RainViewer" });
      couches.pluie?.remove();
      couches.pluie = c.addTo(carte);
    }
    const age = Date.now() / 1000 - image.time;
    return { texte: `Pluie à ${heure(image.time)}${age > 2400 ? ", image ancienne" : ""}`, echelle: ["#dccfa8", "#88ddee", "#0099cc", "#005588", "#ffee00", "#ff7700"], bouts: ["faible", "forte"] };
  }

  /* --- Éclairs (Blitzortung, par Home Assistant) --- */
  const ECLAIR = '<svg viewBox="0 0 12 18" aria-hidden="true"><path d="M7 0L1 10h4l-2 8 8-11H7l2-7z"/></svg>';
  async function eclairs() {
    const d = await lireJSON("/api/eclairs");
    if (d.etat === "absent") return { texte: "Éclairs : pas encore reçus de ton Home Assistant" };
    if (d.etat === "panne") throw new Error("capteur indisponible");
    if (d.etat === "attente") { setTimeout(() => poser("eclairs", true), 4000); return { texte: "Éclairs : lecture en cours…" }; }
    const t = Date.now() / 1000;
    couches.eclairs?.remove();
    couches.eclairs = L.layerGroup(d.eclairs.map(([lat, lon, quand]) => L.marker([lat, lon], { pane: "eclairs", interactive: false, keyboard: false,
      icon: L.divIcon({ className: "eclair-ici " + (t - quand < 300 ? "neuf" : t - quand < 900 ? "recent" : "passe"), html: ECLAIR, iconSize: [12, 18], iconAnchor: [3, 18] }) })),
      { attribution: "Éclairs Blitzortung.org et contributeurs, CC BY-SA 4.0" }).addTo(carte);
    return d.eclairs.length ? { texte: `${nf(d.eclairs.length)} éclair${d.eclairs.length > 1 ? "s" : ""} en 30 min`, cles: [["e-neuf", "moins de 5 min"], ["e-recent", "5 à 15 min"], ["e-passe", "plus ancien"]] } : { texte: "Aucun éclair à moins de 300 km" };
  }

  /* --- Couloirs --- */
  const RAMPES = { clair: [[250, 190, 110, .12], [235, 110, 50, .5], [150, 15, 60, .88]], sombre: [[120, 80, 190, .14], [235, 95, 90, .55], [255, 232, 150, .92]] };
  function teinter(f) {
    const r = RAMPES[sombre() ? "sombre" : "clair"], i = Math.min(1, Math.floor(f * 2)), g = f * 2 - i;
    return r[i].map((v, k) => v + (r[i + 1][k] - v) * g);
  }
  async function couloirs(relire) {
    if (relire || !donnees.couloirs) donnees.couloirs = await lireJSON("/api/couloirs");
    const d = donnees.couloirs, e = choix("couloirs"), l = d.cases.map((c) => [c[0], c[1], e === "tous" ? c[2] + c[3] + c[4] : c[2 + +e]]).filter((c) => c[2]);
    couches.couloirs?.remove();
    couches.couloirs = null;
    if (!l.length) return { texte: "Couloirs : rien d’enregistré à cette altitude pour l’instant" };
    // Les cases les plus chargées fixent le haut de l'échelle, sans se laisser écraser par une seule.
    const tri = l.map((c) => c[2]).sort((a, b) => a - b), max = Math.max(2, tri[Math.floor(tri.length * .995)]);
    let x0 = Infinity, y0 = Infinity, x1 = 0, y1 = 0;
    for (const [x, y] of l) { x0 = Math.min(x0, x); y0 = Math.min(y0, y); x1 = Math.max(x1, x); y1 = Math.max(y1, y); }
    const t = document.createElement("canvas"), L_ = t.width = x1 - x0 + 1, H = t.height = y1 - y0 + 1;
    const g = t.getContext("2d"), im = g.createImageData(L_, H);
    for (const [x, y, n] of l) {
      const [r, v, b, a] = teinter(Math.min(1, Math.log(n) / Math.log(max)));
      im.data.set([r, v, b, a * 255], 4 * ((y - y0) * L_ + x - x0));
    }
    g.putImageData(im, 0, 0);
    couches.couloirs = L.imageOverlay(t.toDataURL(), [inverse(x0 / d.cote, (y1 + 1) / d.cote), inverse((x1 + 1) / d.cote, y0 / d.cote)], { pane: "couloirs", interactive: false }).addTo(carte);
    const css = (f) => { const [r, v, b, a] = teinter(f); return `rgb(${r} ${v} ${b} / ${a})`; };
    const mois = new Date(d.depuis + "-15T12:00").toLocaleDateString("fr-FR", { month: "long", year: "numeric" });
    return { texte: `Couloirs depuis ${mois}`, echelle: [css(0), css(.5), css(1)], bouts: ["1 passage", nf(max) + " et plus"] };
  }

  /* --- Brouillage GPS --- */
  async function brouillage(relire) {
    if (relire || !donnees.brouillage) donnees.brouillage = await lireJSON("/api/brouillage");
    const d = donnees.brouillage, r = d.largeur / Math.sqrt(3);
    couches.brouillage?.remove();
    couches.brouillage = L.layerGroup(d.zones.map(([lat, lon, part]) => {
      const [x, y] = mercator(lat, lon);
      const coins = Array.from({ length: 6 }, (_, i) => inverse(x + r * Math.sin(i * PI / 3), y - r * Math.cos(i * PI / 3)));
      return L.polygon(coins, { pane: "brouillage", interactive: false, className: "hexa " + (part > 10 ? "fort" : "moyen") });
    })).addTo(carte);
    if (!d.controles) return { texte: "Brouillage GPS : aucune mesure pour l’instant" };
    const debut = Math.max(d.depuis, Date.now() / 1000 - 86400);
    return { texte: d.zones.length ? "GPS, position imprécise" : `GPS : rien d’anormal depuis ${heure(debut)}`, cles: d.zones.length ? [["hexa-moyen", "2 à 10 % des avions"], ["hexa-fort", "plus de 10 %"]] : [] };
  }

  /* --- Portée réelle et théorique --- */
  const TERRE = 6371;
  function destination([la, lo], cap, km) {
    const a = la * RAD, d = km / TERRE, c = cap * RAD, b = Math.asin(Math.sin(a) * Math.cos(d) + Math.cos(a) * Math.sin(d) * Math.cos(c));
    return [b / RAD, lo + Math.atan2(Math.sin(c) * Math.sin(d) * Math.cos(a), Math.cos(d) - Math.sin(a) * Math.sin(b)) / RAD];
  }
  const hauteur = () => Math.min(200, Math.max(1, +lire("antenne") || 10));
  const lirePortee = async (relire) => { if (relire || !donnees.portee || donnees.portee.hauteur_m !== hauteur()) donnees.portee = await lireJSON("/api/portee?hauteur=" + hauteur()); return donnees.portee; };
  async function portee(relire) {
    const d = await lirePortee(relire), n = d.niveaux.find((x) => x.ft === +choix("portee"));
    couches.portee?.remove();
    couches.portee = null;
    if (!d.centre) return { texte: "Portée : le centre de la carte n’est pas réglé" };
    const g = couches.portee = L.layerGroup().addTo(carte), o = { pane: "portee", interactive: false };
    if (n.reel.some(Boolean)) L.polygon(n.reel.map((km, i) => destination(d.centre, (i + .5) * d.pas, km || 0)), { ...o, className: "portee-reelle" }).addTo(g);
    if (n.theorique) L.polygon(n.theorique.map((km, i) => destination(d.centre, i, km)), { ...o, className: "portee-theorique" }).addTo(g);
    return { texte: `Portée vers ${nf(n.ft)} ft`, cles: [["trait-reel", "captée"], ...(n.theorique ? [["trait-theorique", "possible selon le relief"]] : [])] };
  }

  /* --- Espaces aériens --- */
  const GENRES = { ctr: "Zone de contrôle d’aéroport (CTR)", tma: "Région de contrôle (TMA)", p: "Zone interdite", r: "Zone réglementée", d: "Zone dangereuse" };
  const pieds = (b) => (b[1] === "FL" ? b[0] === 999 ? "sans limite de hauteur" : "FL " + String(b[0]).padStart(3, "0") : !b[0] ? "sol" : `${nf(b[0])} ft${b[1] === "SOL" ? " au-dessus du sol" : ""}`) + (b[2] ? ` ou ${nf(b[2])} ft au-dessus du sol` : "");
  const enFt = (b) => b[1] === "FL" ? b[0] * 100 : b[0];
  const TYPES = { controle: ["ctr", "tma"], ctr: ["ctr"], interdit: ["p", "r", "d"], tous: ["ctr", "tma", "p", "r", "d"] }, TRANCHES = { tout: [0, 1e6], bas: [0, 5000], moyen: [5000, 19500], haut: [19500, 1e6] };
  function retenue() {
    const types = TYPES[choix("espaces")], [bas, haut] = TRANCHES[$("q-espaces-choix2").value];
    return (z) => types.includes(z.g) && enFt(z.b) < haut && enFt(z.h) > bas;
  }
  let chargement;
  async function chargerEspaces() {
    if (!donnees.espaces) {
      const d = await (chargement ||= lireJSON("/espaces.json").finally(() => { chargement = null; }));
      if (donnees.espaces) return;
      d.zones = d.zones.map((z) => ({ ...z, points: Monde.decoder(z.p) })).map((z) => ({ ...z, cadre: L.latLngBounds(z.points) }));
      donnees.espaces = d;
    }
  }
  /* Les zones où vole l'avion choisi. Une limite comptée depuis le sol n'est citée que si elle est sûre : le relief n'est pas connu ici. */
  const FRANCE = [41, 51.7, -9, 11];
  let attente = 0, calculees = ["", ""];
  function zonesDe(a) {
    if (!LISTE.espaces || a.au_sol || !a.position_recente || a.altitude_ft === null || a.lat < FRANCE[0] || a.lat > FRANCE[1] || a.lon < FRANCE[2] || a.lon > FRANCE[3]) return "";
    if (!donnees.espaces) {
      if (Date.now() > attente) { attente = Date.now() + 30000; chargerEspaces().then(() => { attente = 0; fiche(); }).catch(() => {}); }
      return "";
    }
    const cle = [a.lat, a.lon, a.altitude_ft, a.corrigee].join();
    if (cle === calculees[0]) return calculees[1];
    const mer = a.corrigee ?? a.altitude_ft;
    const dessus = (b) => b[1] === "FL" ? a.altitude_ft >= b[0] * 100 : b[1] === "FT" ? mer >= b[0] : !b[0];
    const dessous = (h) => h[1] === "FL" ? h[0] === 999 || a.altitude_ft <= h[0] * 100 : mer <= h[0];
    const l = donnees.espaces.zones.filter((z) => dessus(z.b) && dessous(z.h) && z.cadre.contains([a.lat, a.lon]) && dedans(z.points, a.lat, a.lon));
    const noms = (f) => [...new Set(l.filter(f).map((z) => `${z.n}${z.c ? `, classe ${z.c}` : ""}${z.t ? " (à certaines heures)" : ""}`))];
    const sures = noms((z) => z.g === "ctr" || z.g === "tma"), autres = noms((z) => z.g !== "ctr" && z.g !== "tma");
    const suite = autres.length > 3 ? `${autres.slice(0, 3).join(" ; ")} et ${autres.length - 3} autre${autres.length > 4 ? "s" : ""}` : autres.join(" ; ");
    calculees = [cle, [sures.length && `Espace contrôlé : ${sures.join(" ; ")}.`, suite && `${autres.length > 1 ? "Zones particulières" : "Zone particulière"} : ${suite}.`].filter(Boolean).join(" ")];
    return calculees[1];
  }
  async function espaces() {
    await chargerEspaces();
    const d = donnees.espaces, cle = choix("espaces") + $("q-espaces-choix2").value;
    if (donnees.filtre !== cle) { couches.espaces?.remove(); couches.espaces = null; donnees.filtre = cle; }
    if (!couches.espaces) {
      const garder_ = retenue();
      const ordre = ["tma", "ctr", "d", "r", "p"];
      couches.espaces = L.layerGroup(ordre.map((g) => L.polygon(d.zones.filter((z) => z.g === g && garder_(z)).map((z) => [z.points]), { pane: "espaces", interactive: false, className: "espace " + g, smoothFactor: 1 })), { attribution: "Espaces aériens " + d.source }).addTo(carte);
    }
    return { texte: `Espaces aériens du ${new Date(d.date + "T12:00").toLocaleDateString("fr-FR", { day: "numeric", month: "long", year: "numeric" }).replace(PREMIER, "1er ")}`, cles: [["ctr", "e-ctr", "aéroport (CTR)"], ["tma", "e-tma", "approche (TMA)"], ["r", "e-r", "interdite, réglementée ou dangereuse"]].filter(([g]) => TYPES[choix("espaces")].includes(g)).map((x) => x.slice(1)) };
  }
  function dedans(l, la, lo) {
    let oui = false;
    for (let i = 0, j = l.length - 1; i < l.length; j = i++) {
      const [a, b] = l[i], [c, d] = l[j];
      if ((a > la) !== (c > la) && lo < (d - b) * (la - a) / (c - a) + b) oui = !oui;
    }
    return oui;
  }

  /* Toucher la carte dit ce que les calques contiennent à cet endroit. */
  function lireIci(e) {
    if (document.body.classList.contains("pose") || Masse.pres(e.containerPoint)) return;
    const { lat, lng } = e.latlng.wrap(), z = document.createElement("div");
    z.className = "ici";
    if (actif("espaces") && donnees.espaces) {
      const garder_ = retenue(), l = donnees.espaces.zones.filter((x) => garder_(x) && x.cadre.contains([lat, lng]) && dedans(x.points, lat, lng)).sort((a, b) => enFt(a.b) - enFt(b.b) || enFt(a.h) - enFt(b.h));
      if (l.length) ajouter(z, "h3", "Espaces aériens ici");
      for (const x of l) {
        const d = ajouter(z, "div");
        ajouter(d, "b", x.n);
        ajouter(d, "span", `${GENRES[x.g]}${x.c ? `, classe ${x.c}` : ""}`);
        ajouter(d, "span", `${x.b[0] ? "De " + pieds(x.b) : "Du sol"}${x.h[0] === 999 ? ", " : " à "}${pieds(x.h)}`);
        if (x.t) ajouter(d, "span", "Active à certaines heures seulement");
      }
    }
    if (actif("brouillage") && donnees.brouillage) {
      const [x, y] = mercator(lat, lng), l = donnees.brouillage.largeur;
      const pres = donnees.brouillage.zones.map((v) => { const [a, b] = mercator(v[0], v[1]); return [Math.hypot(a - x, b - y), v]; }).sort((a, b) => a[0] - b[0])[0];
      if (pres && pres[0] < l * .55) {
        ajouter(z, "h3", "Position GPS imprécise");
        ajouter(z, "span", `${nf(pres[1][3])} passages sur ${nf(pres[1][4])} en 24 heures. Un brouillage est probable, pas certain.`);
      }
    }
    if (z.childElementCount) L.popup({ maxWidth: Math.min(280, carte.getSize().x - 120), maxHeight: 220, autoPanPaddingTopLeft: [10, 20], autoPanPaddingBottomRight: [64, 20] }).setLatLng(e.latlng).setContent(z).openOn(carte);
  }

  /* --- Mise en route --- */
  const FAIRE = { pluie, eclairs, couloirs, espaces, brouillage, portee };
  async function poser(k, relire = false) {
    clearTimeout(minuteries[k]);
    // La météo d'aujourd'hui n'a pas de sens sous le trafic d'hier.
    if (!actif(k) || ((k === "pluie" || k === "eclairs") && page === "replay")) {
      couches[k]?.remove();
      couches[k] = null;
      delete legendes[k];
      legende();
      return;
    }
    if (!legendes[k]) { legendes[k] = { texte: `${LISTE[k].nom} : chargement…` }; legende(); }
    let l;
    try { l = await FAIRE[k](relire); } catch { l = { texte: `${LISTE[k].nom} : indisponible`, panne: true }; }
    if (!actif(k)) { poser(k); return; }
    legendes[k] = l;
    legende();
    clearTimeout(minuteries[k]);
    const suivre = () => { if (document.hidden || (page !== "carte" && page !== "replay")) minuteries[k] = setTimeout(suivre, 15000); else poser(k, true); };
    if (l.panne || LISTE[k].pas) minuteries[k] = setTimeout(suivre, (l.panne ? 60 : LISTE[k].pas) * 1000);
  }
  function legende() {
    const z = $("legende-calques"), l = Object.keys(LISTE).filter((k) => legendes[k]).map((k) => legendes[k]);
    z.hidden = !l.length;
    z.replaceChildren(...l.map((x) => {
      const d = document.createElement("div");
      ajouter(d, "b", x.texte);
      if (x.echelle) { const e = ajouter(d, "span", undefined, "echelle-calque"); ajouter(e, "small", x.bouts[0]); ajouter(e, "i").style.background = `linear-gradient(90deg, ${x.echelle.join(", ")})`; ajouter(e, "small", x.bouts[1]); }
      for (const [c, t] of x.cles || []) { const s = ajouter(d, "small"); ajouter(s, "i", undefined, "cle " + c); s.append(t); }
      return d;
    }));
    const n = Object.keys(LISTE).filter(actif).length;
    $("calques").setAttribute("aria-label", n ? `Calques, ${n} affiché${n > 1 ? "s" : ""}` : "Calques");
    $("calques").classList.toggle("actif", n > 0);
  }
  function ouvrir(oui) { $("choix-calques").hidden = !oui; $("calques").setAttribute("aria-expanded", oui); }
  function demarrer(avecEspaces) {
    if (!avecEspaces) delete LISTE.espaces; // le fichier embarqué est vide
    ["pluie", "couloirs", "espaces", "brouillage", "portee", "eclairs"].forEach((k, i) => { const p = carte.createPane(k); p.style.zIndex = 300 + 10 * i; p.style.pointerEvents = "none"; });
    const gardes = (lire("calques") || "").split(","), u = $("choix-calques-liste");
    for (const [k, { nom: n, detail, choix: c, choix2 }] of Object.entries(LISTE)) {
      const li = ajouter(u, "li"); li.id = "l-" + k; li.hidden = k === "eclairs" && !gardes.includes(k);
      const l = ajouter(li, "label"), b = ajouter(l, "input");
      b.type = "checkbox"; b.id = "q-" + k; b.checked = gardes.includes(k);
      const t = ajouter(l, "span");
      ajouter(t, "b", n); ajouter(t, "small", detail);
      const menus = [[c, `q-${k}-choix`, choix2 ? "type" : "altitude"], [choix2, `q-${k}-choix2`, "altitude"]].filter(([l]) => l).map(([l, id, quoi]) => {
        const s = ajouter(li, "select"); s.id = id; s.setAttribute("aria-label", `${n} : ${quoi}`); s.hidden = !b.checked;
        for (const [v, texte] of l) s.add(new Option(texte, v));
        const avant = choix2 && lire(id);
        if (avant && l.some(([v]) => v === avant)) s.value = avant;
        s.onchange = () => { if (choix2) garder(id, s.value); poser(k); };
        return s;
      });
      b.onchange = () => { for (const s of menus) s.hidden = !b.checked; garder("calques", Object.keys(LISTE).filter(actif).join()); poser(k); };
    }
    $("calques").onclick = () => ouvrir($("choix-calques").hidden);
    $("fermer-calques").onclick = () => { ouvrir(false); $("calques").focus(); };
    $("choix-calques").onkeydown = (e) => { if (e.key === "Escape") { ouvrir(false); $("calques").focus(); } };
    carte.on("click", lireIci);
    // Les couloirs ont leurs propres couleurs en clair et en sombre.
    const recolorer = () => { if (actif("couloirs")) poser("couloirs"); };
    new MutationObserver(recolorer).observe(document.documentElement, { attributeFilter: ["data-theme"] });
    matchMedia("(prefers-color-scheme: dark)").addEventListener("change", recolorer);
    for (const k in LISTE) if (actif(k)) poser(k);
    legende();
  }

  /* --- Page Station : la même comparaison, en rose des vents --- */
  async function station(relire = true) {
    const z = $("st-rose"), note = $("st-rose-note"), h = $("st-hauteur");
    if (!h.options.length) {
      for (const m of [...new Set([3, 5, 10, 15, 20, 30, 50, hauteur()])].sort((a, b) => a - b)) h.add(new Option(`${m} m`, m));
      h.value = hauteur();
      for (const [v, t] of LISTE.portee.choix) $("st-niveau").add(new Option(t, v));
      h.onchange = () => { garder("antenne", h.value); station(); if (actif("portee")) poser("portee"); };
      $("st-niveau").onchange = () => station(false);
    }
    let d;
    try { d = await lirePortee(relire); } catch { z.replaceChildren(); note.textContent = "Comparaison indisponible."; return; }
    const n = d.niveaux.find((x) => x.ft === +$("st-niveau").value), max = Math.max(100, ...n.reel.map((v) => v || 0), ...(n.theorique || []));
    const pas = max > 300 ? 100 : 50, R = 128, k = R / (Math.ceil(max / pas) * pas);
    const pt = (cap, km) => `${(150 + Math.sin(cap * RAD) * km * k).toFixed(1)} ${(150 - Math.cos(cap * RAD) * km * k).toFixed(1)}`;
    let cercles_ = "";
    for (let c = pas; c * k <= R + .1; c += pas) cercles_ += `<circle cx="150" cy="150" r="${c * k}"/><text x="153" y="${150 - c * k + 11}">${c}</text>`;
    z.innerHTML = `<svg viewBox="0 0 300 300" role="img" aria-label="Portée par direction, captée et possible">${cercles_}
      ${n.reel.some(Boolean) ? `<path class="portee-reelle" d="M${n.reel.map((v, i) => pt((i + .5) * d.pas, v || 0)).join("L")}z"/>` : ""}
      ${n.theorique ? `<path class="portee-theorique" d="M${n.theorique.map((v, i) => pt(i, v)).join("L")}z"/>` : ""}
      ${[["N", 150, 14], ["E", 291, 154], ["S", 150, 295], ["O", 9, 154]].map(([t, x, y]) => `<text class="cardinal" x="${x}" y="${y}">${t}</text>`).join("")}</svg>`;
    const phrases = [];
    if (!n.reel.some(Boolean)) phrases.push("Aucun avion capté à cette altitude pour l’instant.");
    else if (n.theorique) {
      const parts = n.reel.map((v, i) => (v || 0) / n.theorique[Math.round((i + .5) * d.pas) % 360]), moyenne = (l) => l.reduce((a, b) => a + b, 0) / l.length;
      const secteurs = POINTS.map((p, i) => [p, moyenne(parts.filter((_, j) => Math.round((j + .5) * d.pas / 45) % 8 === i))]).sort((a, b) => a[1] - b[1]);
      const pc = (v) => nf(Math.min(100, v * 100), " %");
      phrases.push(`Ton antenne atteint ${pc(moyenne(parts))} de la portée possible en moyenne. Le mieux : ${secteurs.at(-1)[0].toLowerCase()} (${pc(secteurs.at(-1)[1])}). Le moins bien : ${secteurs[0][0].toLowerCase()} (${pc(secteurs[0][1])}).`);
    }
    if (d.relief === "calcul") phrases.push("Le calcul du relief est en cours, il prend quelques minutes la première fois.");
    if (d.relief === "indisponible") phrases.push("Le relief n’a pas pu être téléchargé, nouvel essai dans une heure.");
    if (d.depuis) phrases.push(`Captée depuis le ${new Date(d.depuis + "T12:00").toLocaleDateString("fr-FR", { day: "numeric", month: "long" }).replace(PREMIER, "1er ")}, sur ${d.jours} jours au plus.`);
    phrases.push("Les immeubles et les arbres proches ne sont pas comptés. Règle la hauteur de l’antenne au-dessus du sol pour un calcul juste.");
    note.textContent = phrases.join(" ");
  }
  /* Le calque des éclairs n'est proposé que si Home Assistant les reçoit. */
  const proposer = (oui) => { if (oui) $("l-eclairs").hidden = false; };
  return { demarrer, zonesDe, station, eclairs: proposer, page: () => { ouvrir(false); for (const k of ["pluie", "eclairs"]) if (actif(k)) poser(k); } };
})();
