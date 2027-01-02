"use strict";
/* Fond de carte du monde, noms de lieux et pistes des aéroports, tout embarqué : aucun service extérieur. */
const Monde = (() => {
  const MONDE = [[-58, -180], [80, 180]];
  /* Zoom à partir duquel un aéroport est nommé, selon sa taille, et zoom où ses pistes sont dessinées. */
  const NOMS = [7.4, 8.8, 10.5], PISTES = 8.5, NUMEROS = 11.5;
  let pays = [], villes = [], aeroports = null, demande = false, pistes, seuils = [];
  const poses = new Map();

  /* Points en millièmes de degré, chacun en écart avec le précédent. */
  function decoder(l) {
    const s = [];
    for (let i = 0, la = 0, lo = 0; i < l.length; i += 2) s.push([(la += l[i]) / 1000, (lo += l[i + 1]) / 1000]);
    return s;
  }

  async function demarrer() {
    pistes = L.layerGroup().addTo(carte);
    carte.createPane("pistes").style.zIndex = 350;
    carte.setMaxBounds([[-85, -190], [85, 190]]);
    borner();
    carte.on("moveend", placer);
    charger();
  }
  async function charger() {
    let f;
    try { f = await lireJSON("/fond.json"); } catch { setTimeout(charger, 10000); return; }
    const trait = { interactive: false, pane: "tilePane" };
    L.polygon(f.terres.map((p) => p.map(decoder)), { ...trait, className: "terre", smoothFactor: .8 }).addTo(carte);
    L.polygon(f.lacs.map((p) => p.map(decoder)), { ...trait, className: "lac" }).addTo(carte);
    L.polyline(f.frontieres.map(decoder), { ...trait, className: "frontiere" }).addTo(carte);
    carte.attributionControl.addAttribution("Fond Natural Earth, pistes OurAirports");
    ({ pays, villes } = f);
    placer();
  }
  /* Les pistes du monde entier ne sont demandées qu'au premier zoom qui en a besoin. */
  function chargerPistes() {
    if (demande) return;
    demande = true;
    lireJSON("/pistes.json").then((l) => { aeroports = l; placer(); }).catch(() => setTimeout(() => { demande = false; placer(); }, 10000));
  }

  /* On peut dézoomer jusqu'à voir le monde entier, pas au-delà. */
  function borner() {
    carte.options.minZoom = 0;
    carte.setMinZoom(Math.max(0, carte.getBoundsZoom(MONDE)));
  }
  function voir() {
    cadree = false;
    suivi = false;
    carte.fitBounds(MONDE, { animate: false });
  }

  const mesure = document.createElement("canvas").getContext("2d");
  const largeurs = new Map();
  function largeur(texte) {
    if (!largeurs.has(texte)) { mesure.font = "12px system-ui, sans-serif"; largeurs.set(texte, mesure.measureText(texte).width); }
    return largeurs.get(texte);
  }
  /* Les noms qui se chevauchent sont masqués : les plus importants passent d'abord. Seuls les noms visibles sont dans la page. */
  function placer() {
    if (!carte || !pistes) return;
    const z = carte.getZoom(), vue = carte.getBounds(), taille = carte.getSize();
    if (!taille.x || !taille.y) return;
    $("carte").classList.toggle("loin", z < 6); // trop petits pour être lus, les km des cercles disparaissent
    if (z >= NOMS[0]) chargerPistes();
    const voulus = [];
    if (z < 6.5) for (const [n, la, lo, min] of pays) if (min <= z + 1.3 && vue.contains([la, lo])) voulus.push({ n, la, lo, rang: min - 1, classe: "pays" });
    for (const [n, la, lo, min] of villes) {
      if (min > z) break; // triées par importance
      if (vue.contains([la, lo])) voulus.push({ n, la, lo, rang: min, classe: "lieu" });
    }
    const proches = [];
    if (aeroports && z >= NOMS[0]) for (const a of aeroports) {
      const [code, nom, la, lo, genre, p] = a;
      if (z < Math.min(PISTES, NOMS[genre])) break; // triés par taille
      if (!vue.pad(.2).contains([la, lo])) continue;
      proches.push(a);
      if (z < NOMS[genre] || !vue.contains([la, lo])) continue;
      // De près, le nom passe sous les pistes.
      const bas = z >= 10 && p.length ? Math.min(...p.flatMap((r) => [r[2], r[4]])) / 1e5 : 0;
      voulus.push({ n: z >= 10 && nom ? [code, nom].filter(Boolean).join(" · ") : code || nom, la: la + Math.min(0, bas), lo, code, rang: NOMS[genre], classe: bas ? "lieu aeroport sous" : "lieu aeroport" });
    }
    voulus.sort((a, b) => a.rang - b.rang);
    const pris = [], gardes = new Set();
    for (const v of voulus) {
      const p = carte.latLngToContainerPoint([v.la, v.lo]), centre = v.classe !== "lieu" && v.classe !== "lieu aeroport";
      const l = largeur(v.n) + 12, x = centre ? p.x - l / 2 : p.x, y = v.classe.endsWith("sous") ? p.y + 27 : p.y - 7;
      if (pris.some((o) => x < o[0] + o[2] && x + l > o[0] && y < o[1] + 15 && y + 15 > o[1])) continue;
      pris.push([x, y, l]);
      const cle = [v.classe, v.n, v.la, v.lo].join("|");
      gardes.add(cle);
      if (!poses.has(cle)) poses.set(cle, texteCarte([v.la, v.lo], v.classe, v.n, centre ? [0, 0] : [2, 6], v.code && (() => Terrain.ouvrir(v.code))).addTo(carte));
    }
    for (const [cle, m] of poses) if (!gardes.has(cle)) { m.remove(); poses.delete(cle); }
    dessinerPistes(z, z >= PISTES ? proches : []);
  }

  function dessinerPistes(z, proches) {
    pistes.clearLayers();
    for (const m of seuils) m.remove();
    seuils = [];
    const groupes = new Map(), axes = [];
    for (const [, , la, lo, , liste] of proches) {
      const pixels = 2 ** z * 256 / (40075017 * Math.cos(la * RAD));
      for (const [un, deux, a, b, c, d, large, dur] of liste) {
        const A = [la + a / 1e5, lo + b / 1e5], B = [la + c / 1e5, lo + d / 1e5];
        const epais = Math.max(z < 10 ? 2 : 3, Math.round(large * pixels)), cle = `${dur ? "dure" : "herbe"} ${epais}`;
        if (!groupes.has(cle)) groupes.set(cle, []);
        groupes.get(cle).push([A, B]);
        if (dur && epais >= 7) axes.push([A, B]);
        const pa = carte.latLngToContainerPoint(A), pb = carte.latLngToContainerPoint(B), n = pa.distanceTo(pb);
        if (z < NUMEROS || n < 60) continue;
        // Chaque numéro est posé juste avant son seuil, dans l'axe de la piste.
        for (const [nom, p, o] of [[un, pa, pb], [deux, pb, pa]]) {
          if (!nom) continue;
          const t = p.add(p.subtract(o).multiplyBy(15 / n));
          if (carte.getSize().contains(t) && t.x > 0 && t.y > 0) seuils.push(texteCarte(carte.containerPointToLatLng(t), "seuil", nom, [0, 0]).addTo(carte));
        }
      }
    }
    for (const [cle, traits] of [...groupes].sort(([a], [b]) => b.localeCompare(a))) {
      const [genre, epais] = cle.split(" ");
      L.polyline(traits, { className: "bande " + genre, weight: +epais, lineCap: "butt", interactive: false, pane: "pistes", smoothFactor: 0 }).addTo(pistes);
    }
    if (axes.length) L.polyline(axes, { className: "bande-axe", interactive: false, pane: "pistes", smoothFactor: 0 }).addTo(pistes);
  }
  return { demarrer, placer, borner, voir, decoder };
})();
