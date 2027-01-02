"use strict";
const $ = (id) => document.getElementById(id);
const nf = (n, u = "", d = 0) => n === null || n === undefined ? "–" : n.toLocaleString("fr-FR", { maximumFractionDigits: d }) + u;
const RAD = Math.PI / 180;
/* Le premier du mois : « 1er janvier », jamais « 1 janvier ». */
const PREMIER = /(?<!\d)1 (?=\p{L})/u;
const URGENCES = { 7500: "intervention illicite", 7600: "panne radio", 7700: "urgence" };

/* Thème : automatique, clair, sombre */
const THEMES = { "": "Thème auto", light: "Thème clair", dark: "Thème sombre" };
function appliquerTheme(t) {
  if (t) document.documentElement.dataset.theme = t;
  else delete document.documentElement.dataset.theme;
  $("theme").textContent = THEMES[t];
}
$("theme").onclick = () => {
  const cles = Object.keys(THEMES);
  const t = cles[(cles.indexOf(document.documentElement.dataset.theme || "") + 1) % cles.length];
  appliquerTheme(t);
  try { t ? localStorage.setItem("theme", t) : localStorage.removeItem("theme"); } catch {}
};
appliquerTheme(document.documentElement.dataset.theme || "");

let tri = { cle: "km", sens: 1 }, suivi = false, page = "carte";
let auto = true;
/* `maison` : centre configuré, près de l'antenne. `centre` : le point d'où partent les distances, la maison ou moi. */
let carte, maison = null, centre = null, portee = 100, choisi = null, tous = [], anneaux, cercles = true, cadree = true;
const marqueurs = new Map();
let foule = 1;
const lignes = new Map();

/* Lecture d'un avion */
const nom = (a) => a.indicatif || a.immat || a.hex.toUpperCase();
const urgence = (a) => a.squawk in URGENCES;
/* L'avion émet une altitude calculée pour une pression standard. Sous 5 000 ft et près de Lesquin, elle est corrigée
   avec la pression du jour, comme dans le cockpit ; au-dessus, on parle en niveaux de vol (FL 350 = 35 000 ft). */
const TRANSITION_FT = 5000, QNH_KM = 150;
let qnh = null;
function corriger(a) {
  if (!qnh || !maison || a.au_sol || a.altitude_ft === null || !a.position_recente || carte.distance(maison, [a.lat, a.lon]) > QNH_KM * 1000) return null;
  const ft = a.altitude_ft + (qnh - 1013.25) * 27.3;
  return ft < TRANSITION_FT ? Math.round(ft / 25) * 25 : null;
}
const lue = (a) => a.corrigee ?? a.altitude_ft;
const enNiveau = (a) => !a.au_sol && (a.corrigee ?? null) === null && a.altitude_ft >= TRANSITION_FT;
const altitude = (a) => a.au_sol ? "Au sol" : enNiveau(a) ? "FL " + String(Math.round(a.altitude_ft / 100)).padStart(3, "0") : nf(lue(a), " ft");
function distance(a) {
  // Le récepteur donne la distance depuis la maison : elle ne vaut plus « Autour de moi ».
  if (centre === maison && a.distance_nm !== null) return a.distance_nm * 1.852;
  if (!centre || !a.position_recente) return null;
  return carte.distance(centre, [a.lat, a.lon]) / 1000;
}
/* Échelle de couleurs d'ADS-B Exchange (tar1090) : orange au sol, vert puis bleu, magenta en croisière. */
const ECHELLE = [[0, 20], [2000, 32.5], [4000, 43], [6000, 54], [8000, 72], [9000, 85], [11000, 140], [40000, 300], [45000, 328]];
function teinte(ft) {
  if (ft <= 0) return ECHELLE[0][1];
  for (let i = 1; i < ECHELLE.length; i++) {
    const [a1, h1] = ECHELLE[i - 1], [a2, h2] = ECHELLE[i];
    if (ft <= a2) return h1 + (h2 - h1) * (ft - a1) / (a2 - a1);
  }
  return 328;
}
const parAltitude = () => $("couleurs").value === "altitude";
function couleur(a) {
  if (urgence(a)) return "c-urgence";
  if (parAltitude()) return a.au_sol || a.altitude_ft === null ? "c-sol" : "c-alt";
  if (a.hex === choisi) return "c-choisi";
  if (a.au_sol) return "c-sol";
  if (a.source !== "locale") return "c-reseau";
  return a.altitude_ft !== null && a.altitude_ft < 5000 ? "c-bas" : "c-haut";
}
const duree = (s) => s < 1 ? "à l’instant" : s < 90 ? `il y a ${Math.round(s)} s` : `il y a ${Math.round(s / 60)} min`;

const FILTRES = {
  tous: () => true,
  proche: (a) => a.km !== null && a.km < 15,
  sol: (a) => a.au_sol,
  militaire: (a) => a.remarquable === "militaire",
  favori: (a) => Favoris.est(a),
  urgence,
};
/* La portée choisie masque ce qui est plus loin. Sans position, seul ce que l'antenne locale reçoit est gardé. */
const limite = () => $("portee").value === "tout" ? Infinity : portee;
/* Quand on part voir ailleurs, en dézoomant ou en s'éloignant de chez soi, la portée ne cache plus rien. */
const ailleurs = () => !cadree && (carte.getZoom() < 6 || (centre !== null && !carte.getBounds().pad(.5).contains(centre)));
const aPortee = (a) => a.km === null ? a.source === "locale" || limite() === Infinity : a.km <= limite() || ailleurs();
function garde(a) {
  if (a.hex !== choisi && !aPortee(a)) return false;
  const f = $("filtre").value;
  if (f.startsWith("source:")) { if (![a.source, ...(a.aussi || [])].includes(f.slice(7))) return false; }
  else if (!(FILTRES[f] ? FILTRES[f](a) : a.classe === f)) return false;
  if (!Recherche.garde(a)) return false;
  const min = +$("alt-min").value, max = +$("alt-max").value;
  if (min > 0 || max < 45000) {
    const ft = a.au_sol ? 0 : a.altitude_ft;
    if (ft === null || ft < min || (max < 45000 && ft > max)) return false;
  }
  const q = $("recherche").value.trim().toLowerCase();
  return !q || Recherche.correspond(a, q);
}

/* Carte */
function creerMarqueur(a) {
  const el = document.createElement("div");
  el.innerHTML = Avions.silhouette(a.classe, a.type) + Avions.insigne(a) + `<span class="etiquette">${Avions.drapeau(a.pays)}<b></b><small></small></span>`;
  const m = L.marker([a.lat, a.lon], { icon: L.divIcon({ className: "avion", html: el, iconSize: [0, 0] }), keyboard: true });
  m.el = el;
  m.vecteur = L.polyline([], { className: "vecteur", interactive: false }).addTo(carte);
  m.on("click", () => choisir(a.hex));
  m.addTo(carte);
  // La silhouette et l'étiquette sont posées directement dans le marqueur.
  const racine = m.getElement();
  racine.replaceChildren(...el.children);
  m.taille = Silhouettes.pixels(a.classe, a.type);
  racine.style.setProperty("--t0", m.taille + "px");
  racine.setAttribute("aria-label", nom(a));
  marqueurs.set(a.hex, m);
  return m;
}
function dessiner(a) {
  let m = marqueurs.get(a.hex);
  const allure = [a.classe, a.type, a.remarquable].join();
  if (m && m.allure !== allure) { retirer(a.hex); m = null; }
  if (!m) { m = creerMarqueur(a); m.allure = allure; }
  m.setLatLng(calme.matches ? [a.lat, a.lon] : avancer(a, Math.min(15, a.position_age_s + (performance.now() - recuA) / 1000)));
  const el = m.getElement(), c = couleur(a);
  for (const k of [...el.classList]) if (k.startsWith("c-")) el.classList.remove(k);
  el.classList.add(c);
  el.style.setProperty("--h", teinte(a.altitude_ft ?? 0));
  el.classList.toggle("choisi", a.hex === choisi);
  el.querySelector("svg").style.transform = a.au_sol ? "" : `rotate(${a.cap ?? 0}deg)`;
  const fleche = a.vario_ft_min > 300 ? " ↑" : a.vario_ft_min < -300 ? " ↓" : "";
  const niveau = a.au_sol ? "SOL" : a.altitude_ft === null ? "–" : String(Math.max(0, Math.round(lue(a) / 100))).padStart(3, "0");
  el.querySelector("b").textContent = `${nom(a)} · ${a.type || "?"}`;
  el.querySelector("small").textContent = `${niveau}${fleche} ${nf(a.vitesse_kt, " kt")}`;

  const minutes = +$("vecteurs").value;
  const trait = m.vecteur.getElement();
  if (trait) trait.setAttribute("class", `vecteur ${c} leaflet-zoom-animated`), trait.style.setProperty("--h", teinte(a.altitude_ft ?? 0));
  if (!minutes || a.au_sol || a.cap === null || a.vitesse_kt === null) { m.vecteur.setLatLngs([]); return; }
  const ici = m.getLatLng();
  m.vecteur.setLatLngs([ici, avancer({ ...a, lat: ici.lat, lon: ici.lng }, 60 * minutes)]);
}
function retirer(hex) {
  const m = marqueurs.get(hex);
  m.vecteur.remove(); m.remove(); marqueurs.delete(hex);
}

/* Quatre places possibles par étiquette ; celle qui n'en trouve aucune est masquée. */
function placerEtiquettes() {
  const taille = carte.getSize();
  const items = [];
  for (const a of tous) {
    const m = marqueurs.get(a.hex);
    if (!m) continue;
    const e = m.getElement().querySelector(".etiquette");
    e.style.visibility = "";
    items.push({ a, e, t: m.taille * foule / 2, p: carte.latLngToContainerPoint(m.getLatLng()) });
  }
  for (const i of items) { i.w = i.e.offsetWidth; i.h = i.e.offsetHeight; }
  const rang = (i) => (i.a.hex === choisi ? 2 : 0) + (urgence(i.a) ? 1 : 0);
  items.sort((x, y) => rang(y) - rang(x) || (x.a.km ?? 1e9) - (y.a.km ?? 1e9));
  const pris = items.map(({ a, p, t }) => { const r = t * .62; return [p.x - r, p.y - r, 2 * r + (a.remarquable ? 8 : 0), 2 * r + (a.remarquable ? 6 : 0)]; });
  const libre = (r, propre) => !pris.some((o, k) => o !== propre && r[0] < o[0] + o[2] + 3 && r[0] + r[2] > o[0] - 3 && r[1] < o[1] + o[3] + 3 && r[1] + r[3] > o[1] - 3);
  const dedans = (r) => r[0] > 2 && r[1] > 2 && r[0] + r[2] < taille.x - 2 && r[1] + r[3] < taille.y - 2;
  const silhouettes = pris.slice();
  // Les boutons et le compteur posés sur la carte sont aussi des obstacles.
  const cadre = $("carte").getBoundingClientRect();
  for (const o of document.querySelectorAll(".outils, #couverture, #legende-calques, #carte .leaflet-control-attribution")) {
    const b = o.getBoundingClientRect();
    if (b.width) pris.push([b.left - cadre.left, b.top - cadre.top, b.width, b.height]);
  }
  items.forEach((i, n) => {
    const g = i.t + 3, s = i.a.remarquable ? 9 : 0;
    const places = [[g + s, -i.h / 2], [-i.w - g, -i.h / 2], [-i.w / 2, -i.h - g], [-i.w / 2, g + s]];
    const rect = ([x, y]) => [i.p.x + x, i.p.y + y, i.w, i.h];
    let place = places.find((q) => dedans(rect(q)) && libre(rect(q), silhouettes[n]));
    // L'avion choisi et les urgences gardent toujours leur étiquette, ramenée dans le cadre si leur avion y est.
    if (!place && rang(i) && i.p.x >= 0 && i.p.y >= 0 && i.p.x <= taille.x && i.p.y <= taille.y) {
      const borne = (v, max) => Math.max(3, Math.min(max, v));
      place = places.find((q) => dedans(rect(q)))
        || [borne(i.p.x + places[0][0], taille.x - i.w - 3) - i.p.x, borne(i.p.y + places[2][1], taille.y - i.h - 3) - i.p.y];
    }
    if (!place) { i.e.style.visibility = "hidden"; return; }
    i.e.style.left = place[0] + "px";
    i.e.style.top = place[1] + "px";
    pris.push(rect(place));
  });
}

const PORTEES = [10, 20, 40, 75, 100, 150, 200, 300, 500];
function cadrer(km) {
  portee = km;
  if (centre) {
    // La portée est la distance entre le centre et le bord le plus proche.
    carte.fitBounds(L.latLng(centre).toBounds(km * 2000), { animate: false });
    cadree = true;
  }
  dessinerCercles();
  Monde.placer();
}
function choisirPortee(v) {
  cadrer(v === "tout" ? PORTEES.at(-1) : +v);
  const a = tous.find((x) => x.hex === choisi);
  if (a && !aPortee(a)) { choisi = null; auto = true; }
  afficher();
  actualiser(true);
}
function dessinerCercles() {
  anneaux.clearLayers();
  if (!centre) return;
  if (maison && centre !== maison) L.circleMarker(maison, { radius: 4, className: "centre", interactive: false }).addTo(anneaux);
  L.circleMarker(centre, { radius: centre === maison ? 5 : 7, className: centre === maison ? "centre" : "centre moi", interactive: false }).addTo(anneaux);
  if (!cercles) return;
  for (let i = 1; i <= 4; i++) {
    const km = portee * i / 4;
    L.circle(centre, { radius: km * 1000, className: "cercle", interactive: false }).addTo(anneaux);
    texteCarte([centre[0] + km / 111.195, centre[1]], "graduation", nf(km, " km", 1), [-6, -2]).addTo(anneaux);
  }
}
function texteCarte(ou, classe, texte, ancre = [2, 6], ouvrir_) {
  const s = document.createElement("span");
  s.textContent = texte;
  const m = L.marker(ou, { interactive: !!ouvrir_, keyboard: false, pane: "lieux", icon: L.divIcon({ className: classe + (ouvrir_ ? " ouvrable" : ""), html: s, iconSize: [0, 0], iconAnchor: ancre }) });
  return ouvrir_ ? m.on("click", ouvrir_) : m;
}

/* Panneaux */
function choisir(hex, main = true) {
  if (main) auto = false;
  if (hex !== choisi) suivi = false;
  choisi = hex;
  const a = tous.find((x) => x.hex === hex);
  if (a?.position_recente && !carte.getBounds().pad(-0.05).contains([a.lat, a.lon])) { cadree = false; carte.panTo([a.lat, a.lon]); }
  afficher();
  // Les mesures techniques du flux agrégé ne sont envoyées que pour l'avion choisi.
  if (a && a.source !== "locale") actualiser(true);
}
function ajouter(parent, balise, texte, classe) {
  const e = document.createElement(balise);
  if (texte !== undefined) e.textContent = texte;
  if (classe) e.className = classe;
  parent.append(e);
  return e;
}
function mesures(dl, valeurs) {
  dl.replaceChildren();
  for (const [t, v] of valeurs) { const d = ajouter(dl, "div"); ajouter(d, "dt", t); ajouter(d, "dd", v); }
}
function suivre() {
  const a = tous.find((x) => x.hex === choisi);
  if (suivi && a?.position_recente) carte.panTo([a.lat, a.lon]);
}
const fiches = new Map();
/* Compagnie, année et trajet : demandés une fois par avion sélectionné. */
function completerFiche(a) {
  const clef = a.hex + (a.indicatif || "");
  if (!fiches.has(clef)) {
    fiches.set(clef, null);
    lireJSON("/api/fiche/" + encodeURIComponent(a.hex)).then((f) => {
      fiches.set(clef, f); fiche();
      // Le trajet vient d'un service extérieur, parfois lent : il complète la fiche quand il arrive.
      if (!f.trajet && a.indicatif && page !== "replay") lireJSON("/api/trajet/" + encodeURIComponent(a.hex)).then((t) => { f.trajet = t.trajet; fiche(); }).catch(() => {});
    }).catch(() => setTimeout(() => fiches.delete(clef), 30000));
  }
  return fiches.get(clef) || {};
}
let heroClef, identiteClef;
function hero(a, plus) {
  const insigne = Avions.insigne({ hex: a.hex, remarquable: a.remarquable || plus.remarquable });
  const clef = [a.hex, nom(a), plus.compagnie, plus.modele, insigne].join();
  if (clef === heroClef) return;
  const meme = heroClef?.startsWith(a.hex);
  heroClef = clef;
  const h = document.createElement("div");
  h.className = "hero";
  const ancienne = meme && $("hero").querySelector("img");
  if (ancienne) h.append(...$("hero").querySelectorAll(".flou, img, .credit, .autre"));
  else h.innerHTML = Avions.silhouette(a.classe, a.type);
  const t = ajouter(h, "div", undefined, "texte");
  const n = ajouter(t, "h2");
  n.innerHTML = Avions.drapeau(a.pays) + insigne;
  ajouter(n, "span", nom(a));
  ajouter(t, "p", plus.compagnie || plus.proprietaire || Avions.noms[a.classe]);
  ajouter(t, "p", a.modele || plus.modele || a.type || "Modèle inconnu", "modele");
  $("hero").replaceChildren(h);
  if (!ancienne) poserPhoto(h, a, () => choisi === a.hex, () => $("hero").firstChild);
}
/* Met la photo dans une fiche, si elle montre encore le même avion à l'arrivée. */
function poserPhoto(h, a, encore, bloc = () => h) {
  Photos.de(a).then((p) => {
    if (!p || !encore()) return;
    const img = new Image();
    img.alt = `${a.modele || "Avion"} ${a.immat || ""}`;
    img.onload = () => {
      const cible = bloc();
      if (!encore() || cible.querySelector("img")) return;
      cible.querySelector(":scope > svg")?.remove();
      if (p.note) ajouter(cible, "span", p.note, "autre");
      Object.assign(ajouter(cible, "a", "© " + p.auteur, "credit"), { href: p.lien, target: "_blank", rel: "noreferrer" });
      const flou = document.createElement("div");
      flou.className = "flou";
      flou.style.backgroundImage = `url("${new URL(p.src, location.href).href}")`;
      cible.prepend(flou, img);
    };
    img.src = p.src;
  });
}
function identite(a, plus) {
  const clef = JSON.stringify([a.hex, a.type, plus]);
  if (clef === identiteClef) return;
  identiteClef = clef;
  const z = $("f-identite"), t = TypesAvion[a.type];
  z.replaceChildren();
  ajouter(z, "h3", "L’appareil");
  const v = [["Immatriculation", a.immat || plus.immat || "–"], ["Type OACI", a.type || "–"], ["Pays", a.pays?.nom || "–"]];
  if (plus.annee) v.push(["Construit en", plus.annee]);
  if (plus.proprietaire && plus.proprietaire !== plus.compagnie) v.push(["Propriétaire", plus.proprietaire]);
  if (plus.carnet) v.push(["Dans ton carnet", plus.carnet.passages > 1 ? `${plus.carnet.passages} passages` : "Première fois"]);
  if (plus.carnet?.jours?.length > 1) v.push(["Jours de passage", nf(plus.carnet.jours.length)]);
  if (plus.radio) v.push(["Nom radio", plus.radio]);
  if (t) v.push(["Motorisation", t.moteurs], ["Modèle depuis", t.vol]);
  mesures(ajouter(z, "dl", undefined, "mesures"), v);
  calendrier(z, plus.carnet?.jours);
  if (!t) return;
  // Silhouette à l'échelle, à côté d'un bus de 12 m.
  const m = 200 / Math.max(42, t.envergure), H = Math.max(t.longueur * m, 58) + 34, cx = 16 + t.envergure * m / 2, bx = 30 + t.envergure * m;
  const s = Silhouettes.dimensions(a.classe, a.type), d = document.createElement("div");
  d.innerHTML = `<svg class="echelle" viewBox="0 0 360 ${H}" role="img" aria-label="Taille comparée à un bus">
    <g transform="translate(${cx} ${4 + t.longueur * m / 2}) scale(${t.envergure * m / s.S} ${t.longueur * m / s.L})"><path d="${Silhouettes.trace(a.classe, a.type)}"/></g>
    <rect class="bus" x="${bx}" y="${H - 30 - 12 * m}" width="${2.55 * m}" height="${12 * m}" rx="1.500"/>
    <text x="${bx + 14}" y="${H - 34}">Bus, 12 m</text>
    <text x="${bx + 14}" y="16">Longueur ${nf(t.longueur, " m", 1)}</text><text x="${bx + 14}" y="34">Envergure ${nf(t.envergure, " m", 1)}</text>
    <path class="cote" d="M16 ${H - 22}v8M16 ${H - 18}H${16 + t.envergure * m}M${16 + t.envergure * m} ${H - 22}v8"/></svg>`;
  z.append(d.firstChild);
}
function fiche() {
  const a = tous.find((x) => x.hex === choisi);
  $("fiche").hidden = !a;
  if (!a) return;
  const plus = completerFiche(a);
  hero(a, plus);
  $("f-alerte").hidden = !urgence(a);
  if (urgence(a)) $("f-alerte").textContent = `Squawk ${a.squawk} : ${URGENCES[a.squawk]}`;
  const tr = $("f-trajet");
  tr.hidden = !plus.trajet;
  // Redessiné seulement s'il change : un bouton remplacé chaque seconde perdrait le toucher.
  const clefT = plus.trajet ? plus.trajet.map((p) => p.icao || p.code).join() : "";
  if (plus.trajet && tr.dataset.clef !== clefT) {
    tr.dataset.clef = clefT;
    tr.replaceChildren();
    const bout = (p) => Terrain.lien(tr, p.icao, (d) => { ajouter(d, "strong", p.code || "?"); ajouter(d, "span", p.ville || ""); });
    bout(plus.trajet[0]); ajouter(tr, "i"); bout(plus.trajet.at(-1));
  }
  $("f-ecran").innerHTML = Instruments.dessiner({ ...a, affichee: lue(a) });
  const ap = Approche.calculer(a);
  $("f-approche").hidden = !ap;
  if (ap) $("f-approche").textContent = Approche.phrase(ap);
  const zones = Calques.zonesDe(a);
  $("f-zones").hidden = !zones;
  if (zones && $("f-zones").textContent !== zones) $("f-zones").textContent = zones;
  const oeil = Ciel.voir(a);
  $("f-oeil").hidden = !oeil;
  if ($("f-oeil").textContent !== oeil) $("f-oeil").textContent = oeil;
  mesures($("f-mesures"), [
    [enNiveau(a) ? "Niveau de vol" : (a.corrigee ?? null) === null ? "Altitude" : "Altitude corrigée", altitude(a)], ["Vitesse sol", nf(a.vitesse_kt === null ? null : a.vitesse_kt * 1.852, " km/h")], ["Distance", nf(a.km, " km", 1)],
    ["Vertical (ft/min)", nf(a.vario_ft_min)], ["Cap", nf(a.cap, "°")], ["Squawk", a.squawk || "–"],
  ]);
  const act = $("f-actions"), clefA = [a.hex, a.indicatif, a.immat || plus.immat, a.position_recente].join();
  if (act.dataset.clef !== clefA) {
    act.dataset.clef = clefA;
    act.replaceChildren();
    if (a.position_recente) {
      const s = ajouter(act, "button", "Suivre");
      s.type = "button"; s.id = "suivre";
      s.onclick = () => { suivi = !suivi; suivre(); fiche(); };
    }
    const immat = a.immat || plus.immat;
    const sites = [["ADS-B Exchange", `https://globe.adsbexchange.com/?icao=${encodeURIComponent(a.hex)}`]];
    if (a.indicatif) sites.push(["Flightradar24", `https://www.flightradar24.com/${encodeURIComponent(a.indicatif)}`]);
    if (immat) sites.push(["Planespotters", `https://www.planespotters.net/search?q=${encodeURIComponent(immat)}`]);
    for (const [n, u] of sites) Object.assign(ajouter(act, "a", n), { href: u, target: "_blank", rel: "noreferrer" });
  }
  if ($("suivre")) { $("suivre").textContent = suivi ? "Suivi en cours" : "Suivre"; $("suivre").setAttribute("aria-pressed", suivi); }
  Favoris.boutons($("f-favoris"), a, plus.compagnie);
  identite(a, plus);
  const t = a.tech;
  const tech = [
    ["Altitude choisie", t.nav_altitude_mcp, " ft"], ["Cap choisi", t.nav_heading, "°"], ["QNH réglé", t.nav_qnh, " hPa"],
    ["Vitesse indiquée", t.ias, " kt"], ["Vitesse vraie", t.tas, " kt"], ["Mach", t.mach, "", 3],
    ["Vent de", t.wd, "°"], ["Force du vent", t.ws, " kt"], ["Température", t.oat, " °C"],
    ["Alt. GPS", t.alt_geom, " ft"], ["Inclinaison", t.roll, "°", 1], ["Cap vrai", t.true_heading, "°"],
    ["Signal", t.rssi, " dBFS", 1], ["Messages", t.messages, ""], ["Précision NACp", t.nac_p, ""],
  ].filter(([, v]) => v !== undefined);
  if (tech.length && a.altitude_ft !== null && !a.au_sol) tech.unshift(["Altitude émise", a.altitude_ft, " ft"]);
  if (tech.length && (a.corrigee ?? null) !== null) tech.splice(1, 0, ["QNH Lesquin", qnh, " hPa"]);
  $("f-tech").hidden = !tech.length;
  mesures($("f-technique"), tech.map(([n, v, u, dec]) => [n, nf(v, u, dec)]));
  $("f-source").textContent = `Source : ${[a.source, ...(a.aussi || [])].map(nomSource).join(" et ")}${a.position_source ? `, position fournie par ${a.position_source}` : ""}. Hex ${a.hex.toUpperCase()}. `
    + (a.position_age_s === null ? "Position jamais reçue." : page === "replay" ? "Position enregistrée." : `Position reçue ${duree(a.position_age_s)}${a.position_recente ? "" : ", trop ancienne pour la carte"}.`);
}

/* Bandeau : les dix avions positionnés les plus proches, en photo */
const cartes = new Map();
function bandeau() {
  const proches = tous.filter((a) => a.position_recente && aPortee(a)).slice(0, 10);
  const hexs = new Set(proches.map((a) => a.hex));
  for (const [hex, li] of cartes) if (!hexs.has(hex)) { li.remove(); cartes.delete(hex); }
  proches.forEach((a, i) => {
    let li = cartes.get(a.hex);
    if (!li) {
      li = document.createElement("li");
      li.innerHTML = `<button type="button">${Avions.silhouette(a.classe, a.type).replace("<svg", '<svg class="fond"')}<em></em><span class="bas"><b></b><small></small></span></button>`;
      const bouton = li.firstChild;
      bouton.onclick = () => { choisir(a.hex); if (innerWidth < 900) $("fiche").scrollIntoView({ behavior: calme.matches ? "auto" : "smooth" }); };
      Photos.de(a).then((p) => {
        if (!p) return;
        const img = new Image();
        img.alt = "";
        img.title = "© " + p.auteur;
        img.onload = () => { bouton.querySelector("svg.fond")?.remove(); bouton.prepend(img); };
        img.src = p.src;
      });
      cartes.set(a.hex, li);
    }
    li.querySelector("b").textContent = nom(a);
    li.querySelector("small").textContent = `${a.type || "?"} · ${altitude(a)}`;
    li.querySelector("em").textContent = nf(a.km, " km");
    li.firstChild.setAttribute("aria-pressed", a.hex === choisi);
    if ($("proches").children[i] !== li) $("proches").insertBefore(li, $("proches").children[i] || null);
  });
}

/* Depuis une autre page : ouvre la carte sur cet avion, s'il est encore reçu. */
async function voirSurCarte(hex) {
  let a = null;
  try { a = await Recherche.parHex(hex); } catch {}
  if (!a) return false;
  $("detail").close();
  if (page === "replay") ouvrir("carte");
  // Il entre dans la page avant la prochaine demande : le serveur continue alors de l'envoyer.
  if (!tous.some((x) => x.hex === hex)) { tous.push(a); ranger(); }
  auto = false; choisi = hex;
  if (page !== "carte") ouvrir("carte");
  choisir(hex);
  return true;
}
$("auto").onclick = () => { auto = !auto; if (auto) choisi = null; afficher(); };

/* Entre deux relevés, les avions avancent selon leur vitesse et leur cap. */
let recuA = 0;
const calme = matchMedia("(prefers-reduced-motion: reduce)");
function avancer(a, s) {
  if (a.au_sol || a.cap === null || a.vitesse_kt === null) return [a.lat, a.lon];
  const km = a.vitesse_kt * 1.852 / 3600 * s;
  return [a.lat + km / 111.195 * Math.cos(a.cap * RAD), a.lon + km / (111.195 * Math.cos(a.lat * RAD)) * Math.sin(a.cap * RAD)];
}
function mouvement() {
  if (!document.hidden && !Cockpit.ouvert && page === "carte" && carte && !carte._animatingZoom && !calme.matches) {
    // Jamais plus de 15 s d'avance sur le dernier relevé.
    const s = Math.min(15, (performance.now() - recuA) / 1000);
    for (const a of tous) {
      const m = marqueurs.get(a.hex);
      if (!m) continue;
      const age = Math.min(15, a.position_age_s + s);
      const p = avancer(a, age), t = m.vecteur.getLatLngs();
      m.setLatLng(p);
      if (t.length) m.vecteur.setLatLngs([p, avancer({ ...a, lat: p[0], lon: p[1] }, 60 * $("vecteurs").value)]);
      if (a.hex === choisi && a.vario_ft_min && a.altitude_ft !== null) $("f-ecran").innerHTML = Instruments.dessiner({ ...a, altitude_ft: a.altitude_ft + a.vario_ft_min / 60 * s, affichee: lue(a) + a.vario_ft_min / 60 * s });
    }
    Masse.avancer();
    Trace.avancer();
  }
  setTimeout(mouvement, marqueurs.size > 80 ? 1000 : 250);
}

const valeurTri = (a) => tri.cle === "nom" ? nom(a) : tri.cle === "altitude_ft" && a.au_sol ? 0 : a[tri.cle];
function trier(x, y) {
  const a = valeurTri(x), b = valeurTri(y);
  // Les valeurs inconnues restent en bas, quel que soit le sens.
  if (a === null || b === null) return (a === null) - (b === null);
  return (typeof a === "string" ? a.localeCompare(b) : a - b) * tri.sens;
}
function liste(visibles) {
  $("trafic-titre").textContent = `Liste des avions : ${visibles.length} sur ${page === "replay" ? tous.length : total}`;
  for (const b of document.querySelectorAll("[data-tri]")) {
    if (b.dataset.tri === tri.cle) b.parentElement.setAttribute("aria-sort", tri.sens > 0 ? "ascending" : "descending");
    else b.parentElement.removeAttribute("aria-sort");
  }
  const lignesVues = [...visibles].sort(trier).slice(0, 150);
  const presents = new Set(lignesVues.map((a) => a.hex));
  for (const [hex, tr] of lignes) if (!presents.has(hex)) { tr.remove(); lignes.delete(hex); }
  lignesVues.forEach((a, i) => {
    let tr = lignes.get(a.hex);
    if (!tr) {
      tr = document.createElement("tr");
      tr.innerHTML = `<td><button type="button">${Avions.drapeau(a.pays)}${Avions.insigne(a)}<span></span></button></td><td></td><td></td><td></td><td></td>`;
      tr.onclick = () => choisir(a.hex);
      lignes.set(a.hex, tr);
    }
    const c = tr.cells;
    c[0].querySelector("button > span").textContent = nom(a);
    c[1].textContent = a.type || "?";
    c[2].textContent = a.au_sol ? "sol" : nf(lue(a));
    c[3].textContent = nf(a.vitesse_kt);
    c[4].textContent = nf(a.km);
    tr.className = (a.hex === choisi ? "choisi" : "") + (a.position_recente ? "" : " vieux");
    c[0].firstChild.setAttribute("aria-pressed", a.hex === choisi);
    // On ne déplace une ligne que si son rang change, pour ne pas perdre le focus.
    if ($("avions").children[i] !== tr) $("avions").insertBefore(tr, $("avions").children[i] || null);
  });
}

/* Beaucoup d'avions sur une petite carte : les silhouettes rapetissent pour ne pas se recouvrir. */
function tailleSelonFoule(l) {
  const t = carte.getSize(), ici = l.filter((a) => carte.getBounds().contains([a.lat, a.lon])).length;
  const k = l.length > Masse.SEUIL || !ici ? 1 : Math.max(.6, Math.min(1, Math.sqrt(t.x * t.y / ici) / 60));
  if (Math.abs(k - foule) < .06 && k < 1) return;   // un avion de plus ou de moins ne change pas toutes les tailles
  foule = k;
  $("carte").style.setProperty("--k", k.toFixed(2));
}
/* Seuls les avions proches du cadre sont dessinés : le flux agrégé en compte des centaines. */
function dessinerCarte(poses = tous.filter((a) => a.position_recente && garde(a))) {
  const cadre = carte.getBounds().pad(.15);
  const dessines = poses.filter((a) => cadre.contains([a.lat, a.lon]));
  tailleSelonFoule(dessines);
  const seuls = Masse.trier(dessines);
  const hexs = new Set(seuls.map((a) => a.hex));
  for (const hex of [...marqueurs.keys()]) if (!hexs.has(hex)) retirer(hex);
  seuls.forEach(dessiner);
  placerEtiquettes();
}
/* Sur téléphone, les filtres sont repliés : le bouton dit combien sont actifs, pour ne pas chercher des avions masqués. */
function compterFiltres() {
  const n = ($("filtre").value !== "tous") + !$("alt-tout").hidden + Recherche.actifs();
  $("effacer").hidden = !n;
  $("replier").textContent = n ? `Filtres (${n})` : "Filtres";
  $("replier").classList.toggle("actif", n > 0);
}
function afficher() {
  Recherche.actualiserListes();
  compterFiltres();
  if (!Cockpit.ouvert && !tous.some((a) => a.hex === choisi)) { choisi = null; auto = true; }
  if (auto) {
    // La fiche montre l'avion qui passe au plus près. 1 km de marge évite les va-et-vient.
    const ici = tous.find((a) => a.hex === choisi), pres = tous.find((a) => a.position_recente && !a.au_sol) || tous[0];
    if (pres && (!ici || !ici.position_recente || pres.km < ici.km - 1)) { choisi = pres.hex; suivi = false; }
  }
  $("auto").setAttribute("aria-pressed", auto);
  const visibles = tous.filter(garde);
  const poses = visibles.filter((a) => a.position_recente);
  dessinerCarte(poses);
  $("s-total").textContent = page === "replay" ? tous.length : total;
  $("s-proche").textContent = nf(tous[0]?.km ?? null, " km", 1);
  $("s-15").textContent = tous.filter(FILTRES.proche).length;
  $("couverture").textContent = `${poses.length} positionnés, ${visibles.length - poses.length} sans position`;
  liste(visibles);
  fiche();
  bandeau();
  Trace.suivre(page === "carte" ? tous.find((a) => a.hex === choisi) : null);
  suivre();
}

function reglerAltitudes() {
  const min = $("alt-min"), max = $("alt-max");
  const pas = Array.from({ length: 31 }, (_, i) => i * 1500);
  const maj = (e) => {
    // Les deux curseurs gardent au moins un cran d'écart.
    if (+min.value > +max.value - 1000) e?.target === min ? min.value = +max.value - 1000 : max.value = +min.value + 1000;
    const libre = +min.value === 0 && +max.value === 45000;
    $("alt-texte").textContent = libre ? "Altitude : du sol à 45 000 ft" : `De ${nf(+min.value)} à ${nf(+max.value)} ft${+max.value === 45000 ? " et plus" : ""}`;
    $("alt-tout").hidden = libre;
    // Quand les curseurs se rejoignent à droite, celui du minimum doit rester saisissable.
    min.style.zIndex = +min.value > 22000 ? 2 : 1;
    max.style.zIndex = +min.value > 22000 ? 1 : 2;
    if (e) afficher();
  };
  document.documentElement.style.setProperty("--echelle", `linear-gradient(90deg, ${pas.map((ft) => `hsl(${teinte(ft)} 85% 52%) ${ft / 450}%`).join(", ")})`);
  min.oninput = max.oninput = maj;
  $("alt-tout").onclick = (e) => { min.value = 0; max.value = 45000; maj(e); };
  maj();
}

/* Page Station, inspirée de l'accueil d'adsb.im */
const PAGES = ["carte", "replay", "carnet", "aeroport", "journal", "station"];
function ouvrir(p) {
  const avant = page;
  page = p;
  document.body.dataset.page = p;
  for (const k of PAGES) $("o-" + k).setAttribute("aria-pressed", k === p);
  for (const k of ["carnet", "aeroport", "journal", "station"]) $("p-" + k).hidden = k !== p;
  const surCarte = p === "carte" || p === "replay";
  $("p-carte").hidden = !surCarte;
  $("replay").hidden = p !== "replay";
  if (p !== "journal") clearTimeout(suiteJournal);
  if (avant === "replay" || p === "replay") { tous = []; choisi = null; auto = true; Replay.fermer(); }
  if (avant !== p) scrollTo(0, 0);   // sur téléphone, toutes les pages partagent le même défilement
  // Le replay ne garde ni les codes d'urgence ni la source : ces filtres n'y trouveraient rien.
  for (const o of $("filtre").querySelectorAll('[value="urgence"], [value^="source:"]')) { o.disabled = p === "replay"; if (o.disabled && o.selected) $("filtre").value = "tous"; }
  if (surCarte) { carte.invalidateSize(); Calques.page(); }
  if (p === "replay") Replay.ouvrir();
  else if (p === "carnet") PageCarnet.ouvrir();
  else if (p === "aeroport") pageAeroport();
  else if (p === "journal") pageJournal();
  else if (p === "station") { station().catch(() => {}); Calques.station(); records(); versions().catch(() => {}); Sante.ouvrir(); Maj.ouvrir(); }
  else { afficher(); actualiser(true); }
}
const POINTS = ["Nord", "Nord-est", "Est", "Sud-est", "Sud", "Sud-ouest", "Ouest", "Nord-ouest"];
async function station() {
  const d = await lireJSON("/api/station");
  const src = $("st-sources");
  src.replaceChildren();
  const ligne = (n, etatTexte, classe, detail) => {
    const l = ajouter(src, "div", undefined, "source");
    ajouter(l, "span", n); ajouter(l, "span", etatTexte, classe); ajouter(l, "span", detail);
  };
  sauvegarde(d.sauvegarde);
  const s = d.sources[0];
  for (const x of d.sources) ligne(nomSource(x.nom), ETATS[x.etat], x.etat === "connectee" ? "ok" : x.etat === "coupee" ? "pan" : "att", `${x.avions} avions`);
  if (!s) ligne("Antenne locale", "À configurer", "att", "–");
  if (d.sources.length < 2) ligne("Flux agrégé", "Pas encore branché", "att", "–");
  if (!s) return;
  const km = s.secteurs_nm.map((v) => v * 1.852), max = Math.max(...km);
  mesures($("st-chiffres"), [
    ["Messages/s", nf(s.debit)], ["Avions captés", nf(s.avions)], ["Avec position", nf(s.positions)],
    ["Portée max", nf(max || null, " km")], ["Avions vus", nf(s.vus)], ["Pic simultané", nf(s.pic)],
  ]);
  $("st-note").textContent = s.etat === "demo" || s.etat === "simulation"
    ? "Calculé sur le fichier enregistré. Le débit de messages demande des données en direct."
    : `Portée, avions vus et pic : aujourd’hui depuis ${s.depuis}.`;
  const p = $("st-portee");
  p.replaceChildren();
  POINTS.forEach((n, i) => {
    const l = ajouter(p, "div", undefined, "secteur");
    ajouter(l, "span", n);
    ajouter(ajouter(l, "span"), "i").style.width = max ? `${km[i] / max * 100}%` : 0;
    ajouter(l, "span", km[i] ? nf(km[i], " km") : "–");
  });
  const h = Math.floor(d.marche_s / 3600), j = Math.floor(h / 24);
  mesures($("st-app"), [
    ["Mémoire", nf(d.memoire_mo, " Mo")],
    ["En marche", d.marche_s === null ? "–" : j ? `${j} j ${h % 24} h` : h ? `${h} h` : `${Math.floor(d.marche_s / 60)} min`],
  ]);
}

/* La liste vient du serveur à chaque ouverture : si la page chargée est plus ancienne, on propose de la recharger. */
let versionPage = null;
async function versions() {
  const liste = await lireJSON("/versions.json"), v = liste[0];
  const jour = (d) => new Date(d + "T12:00").toLocaleDateString("fr-FR", { day: "numeric", month: "long", year: "numeric" }).replace(PREMIER, "1er ");
  const ancienne = versionPage !== null && versionPage !== v.version;
  $("st-version").textContent = `Version ${v.version}`;
  $("st-date").textContent = ancienne ? `Installée sur la machine. Cette page affiche encore la version ${versionPage}.` : `Du ${jour(v.date)}`;
  $("st-recharger").hidden = !ancienne;
  $("st-recharger").firstElementChild.onclick = () => location.reload();
  const bloc = $("st-nouveautes");
  bloc.replaceChildren();
  for (const x of liste) {
    if (liste.length > 1) ajouter(bloc, "h3", `Version ${x.version}, ${jour(x.date)}`);
    const ul = ajouter(bloc, "ul");
    for (const n of x.nouveautes) ajouter(ul, "li", n);
  }
}

/* La sauvegarde passe chaque nuit : au-delà de 36 h sans réussite, il y a un problème. */
function sauvegarde(s) {
  const p = $("st-sauvegarde"), poser = (classe, texte) => { p.className = classe; p.textContent = texte; };
  const retard = s?.reussie && Date.now() / 1000 - s.reussie > 36 * 3600;
  if (!s) poser("att", "Pas encore réglée. Aucune copie automatique.");
  else if (s.erreur) poser("pan", `Le dernier essai, ${quand(s.essai)}, a échoué : ${s.erreur}.`);
  else if (retard) poser("pan", "En retard : aucune copie réussie depuis plus d’un jour et demi.");
  else poser("ok", "À jour. Une copie part chaque nuit.");
  mesures($("st-copie"), s?.reussie ? [
    ["Dernière réussie", quand(s.reussie)], ["Avions sauvegardés", nf(s.avions)],
    ["Taille", s.octets >= 1e6 ? nf(s.octets / 1e6, " Mo", 1) : nf(Math.max(1, Math.round(s.octets / 1e3)), " ko")], ["Copies gardées", nf(s.copies)],
  ] : []);
}

const ETATS = { connectee: "Direct", connexion: "Connexion", demo: "Données figées", simulation: "Simulation", figee: "Figé", coupee: "Injoignable", muette: "Aucun message" };
const nomSource = (n) => n === "locale" ? "Antenne locale" : n;
let sourcesVues = "";
function majSources(sources) {
  const noms = sources.length > 1 ? sources.map((s) => s.nom) : [];
  if (noms.join() === sourcesVues) return;
  sourcesVues = noms.join();
  $("filtre").querySelector("#par-source")?.remove();
  if (!noms.length) return;
  const g = ajouter($("filtre"), "optgroup");
  g.id = "par-source"; g.label = "Source";
  for (const n of noms) g.append(Object.assign(new Option(nomSource(n), "source:" + n), { disabled: page === "replay" }));
}
function detailSource(s, n) {
  if (s.etat === "simulation") return `${n} avions de ton fichier, mouvement simulé`;
  if (s.etat === "demo") return `Antenne locale : ${n} avions enregistrés`;
  if (s.etat === "figee") return `La source répond, données inchangées depuis ${Math.round(s.age_s)} s`;
  if (s.etat === "muette") return "La source répond mais ne reçoit plus aucun message";
  if (s.age_s === null) return "Nouvel essai en cours";
  return `Antenne locale : ${n} avions, ${duree(s.age_s)}`;
}
function etat(cle, texte, detail) {
  $("etat").dataset.etat = cle;
  if ($("etat").textContent !== texte) $("etat").textContent = texte;
  $("sources").textContent = detail;
}
async function lireJSON(url) {
  const r = await fetch(url, { signal: AbortSignal.timeout(8000) });
  if (!r.ok) throw new Error(`HTTP ${r.status}`);
  return r.json();
}
/* Seul le trafic utile à l'écran est demandé. 50 km au moins, pour les compteurs de proximité.
   Le serveur compte depuis la maison. « Autour de moi », on agrandit le rayon demandé pour englober ma zone,
   puis on trie ici : ma position ne quitte pas l'appareil. */
function adresseAvions() {
  const p = new URLSearchParams();
  const large = ailleurs() || limite() === Infinity, zone = Cockpit.zone();
  if (zone) p.set("vue", zone);
  else if (large) {
    // Loin de chez soi, seuls les avions de la vue sont demandés, arrondis au degré.
    const v = carte.getBounds().pad(.15);
    p.set("vue", [Math.floor(v.getSouth()), Math.floor(v.getWest()), Math.ceil(v.getNorth()), Math.ceil(v.getEast())].join());
  }
  if (maison) {
    const km = large ? 100 : Math.max(50, limite()) + 2;
    p.set("rayon", centre === maison ? km : Math.ceil((km + carte.distance(maison, centre) / 1000) / 50) * 50);
  }
  if (choisi) p.set("choisi", choisi);
  return "/api/avions" + (p.size ? "?" + p : "");
}
function ranger() {
  for (const a of tous) { a.km = distance(a); a.corrigee = corriger(a); }
  tous.sort((a, b) => b.position_recente - a.position_recente || (a.km ?? 1e9) - (b.km ?? 1e9) || a.hex.localeCompare(b.hex));
}
let total = 0;
async function actualiser(unique) {
  if (!document.hidden && page !== "replay") {
    let d = null;
    try { d = await lireJSON(adresseAvions()); }
    catch { etat("coupee", "Hors ligne", "Application injoignable, positions non actualisées"); }
    if (d && page !== "replay") {
      recuA = performance.now();
      qnh = d.qnh ?? null;
      total = d.total ?? d.avions.length;
      const premier = !tous.length && d.avions.length;
      tous = d.avions.map((a) => ({ ...a, classe: Avions.classe(a), pays: Avions.pays(a) }));
      ranger();
      Instruments.noter(tous.find((a) => a.hex === choisi), recuA / 1000);
      const s = d.sources[0];
      majSources(d.sources);
      const compte = (x) => x.avions ?? tous.filter((a) => [a.source, ...(a.aussi || [])].includes(x.nom)).length;
      // Une source secondaire en panne n'empêche pas l'autre : l'état principal le signale.
      const panne = d.sources.length > 1 && d.sources.some((x) => x.etat !== "connectee");
      if (s && d.sources.length > 1) etat(d.sources.every((x) => x.etat === "coupee") ? "coupee" : panne ? "partiel" : "connectee",
        panne ? "Source en panne" : "Direct", d.sources.map((x) => `${nomSource(x.nom)} ${x.etat === "connectee" ? compte(x) : ETATS[x.etat].toLowerCase()}`).join(" · "));
      else s ? etat(s.etat, ETATS[s.etat], detailSource(s, tous.length)) : etat("connexion", "À configurer", "Adresse du Pi non renseignée");
      // Sans centre configuré, on se cadre une fois sur les avions reçus.
      const poses = tous.filter((a) => a.position_recente);
      if (premier && !centre && poses.length) carte.fitBounds(poses.map((a) => [a.lat, a.lon]), { padding: [50, 50], maxZoom: 10 });
      if (page === "carte") afficher();
      else if (page === "station") await station().catch(() => {});
    }
  }
  // Une vue large porte des centaines d'avions, qui n'y bougent presque pas.
  if (unique !== true) setTimeout(actualiser, carte.getZoom() < 6 ? 5000 : 2000);
}

async function demarrer() {
  let c;
  try { c = await lireJSON("/api/config"); }
  catch { etat("coupee", "Hors ligne", "Application injoignable, nouvel essai…"); setTimeout(demarrer, 3000); return; }
  centre = maison = c.centre || null;
  versionPage = c.version;
  if (c.adresse_sure) { $("st-sure").hidden = false; $("st-adresse").href = c.adresse_sure; }
  portee = c.portee_km || 100;
  if (!PORTEES.includes(portee)) PORTEES.push(portee);
  for (const p of PORTEES.sort((a, b) => a - b)) $("portee").add(new Option(`${p} km`, p));
  $("portee").add(new Option("Sans limite", "tout"));
  $("portee").value = portee;
  for (const k in Avions.noms) $("types").append(new Option(Avions.noms[k], k));
  $("silhouettes").innerHTML = Object.entries(Avions.noms).map(([k, n]) => `<li>${Avions.silhouette(k)}${n}</li>`).join("");
  $("insignes").innerHTML = [[Avions.insigne({ hex: "3b7777", remarquable: "militaire" }), "Militaire, avec la cocarde de son pays"], [Avions.insigne({ remarquable: "rare" }), "Avion rare"], ['<i class="insigne cercle"></i>', "Code d’urgence"]].map(([i, n]) => `<li>${i}${n}</li>`).join("");
  // Sur grand écran la liste est ouverte, comme dans Flight Control.
  $("trafic").open = innerWidth >= 900;

  carte = L.map("carte", { zoomControl: false, zoomSnap: 0, zoomDelta: .5, minZoom: 0, maxZoom: 16, wheelPxPerZoomLevel: 120 });
  carte.attributionControl.setPrefix(false);
  carte.createPane("lieux").style.zIndex = 450;
  carte.getPane("lieux").style.pointerEvents = "none";
  carte.setView(centre || [50, 3], 7);
  anneaux = L.layerGroup().addTo(carte);
  Monde.demarrer();
  cadrer(portee);
  Approche.regler(c.aeroport);
  Terrain.regler(c.aeroport);
  Cockpit.demarrer();
  Repere.demarrer(c.adresse_sure);
  Recherche.demarrer();
  Favoris.charger();
  Calques.demarrer(c.espaces);
  Ciel.demarrer();
  let taille;
  new ResizeObserver(() => { clearTimeout(taille); taille = setTimeout(() => { if (!$("carte").offsetWidth) return; carte.invalidateSize(); Monde.borner(); if (cadree) cadrer(portee); placerEtiquettes(); }, 100); }).observe($("carte"));
  // Un zoom ou un déplacement à la main change la vue, pas la portée choisie.
  carte.on("zoomstart dragstart", () => { cadree = false; });
  let arret;
  carte.on("moveend", () => {
    dessinerCarte();
    clearTimeout(arret);
    if (page === "carte" && (ailleurs() || limite() === Infinity)) arret = setTimeout(() => actualiser(true), 250);
  });
  $("portee").onchange = (e) => choisirPortee(e.target.value);
  $("vecteurs").onchange = $("filtre").onchange = $("couleurs").onchange = afficher;
  $("effacer").onclick = () => { $("filtre").value = "tous"; Recherche.effacer(); $("alt-tout").click(); };
  $("plus").onclick = () => carte.zoomIn();
  $("moins").onclick = () => carte.zoomOut();
  $("centrer").onclick = () => { if (centre) { cadrer(portee); afficher(); } };
  $("monde").onclick = Monde.voir;
  $("cercles").onclick = (e) => { cercles = !cercles; e.currentTarget.setAttribute("aria-pressed", cercles); dessinerCercles(); };
  reglerAltitudes();
  $("replier").onclick = () => { const oui = document.querySelector(".cadre").classList.toggle("deplie"); $("replier").setAttribute("aria-expanded", oui); };
  carte.on("dragstart", () => { suivi = false; fiche(); });
  for (const b of document.querySelectorAll("[data-tri]")) b.onclick = () => {
    const cle = b.dataset.tri;
    tri = { cle, sens: tri.cle === cle ? -tri.sens : 1 };
    afficher();
  };
  for (const k of PAGES) $("o-" + k).onclick = () => ouvrir(k);
  actualiser();
  mouvement();
}
demarrer();
