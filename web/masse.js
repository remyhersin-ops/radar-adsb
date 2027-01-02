"use strict";
/* Vue large : plus de cent avions dessinés d'un trait sur une seule image, au lieu d'un élément de page chacun.
   L'avion choisi et les urgences gardent leur vrai marqueur. */
const Masse = (() => {
  const SEUIL = 120;
  let toile = null, avions = [], places = [], dernier = 0;
  const formes = new Map();
  const forme = (a) => {
    const cle = a.classe + "|" + a.type;
    if (!formes.has(cle)) {
      const { L: l, S: s } = Silhouettes.dimensions(a.classe, a.type);
      formes.set(cle, { trait: new Path2D(Silhouettes.trace(a.classe, a.type)), echelle: Silhouettes.pixels(a.classe, a.type) / Math.max(l, s) });
    }
    return formes.get(cle);
  };
  function creer() {
    const volet = carte.createPane("masse");
    volet.style.zIndex = 590;
    volet.style.pointerEvents = "none";
    toile = volet.appendChild(document.createElement("canvas"));
    toile.style.position = "absolute";
    carte.on("zoomstart", () => { toile.style.visibility = "hidden"; });
    carte.on("zoomend", () => { toile.style.visibility = ""; dessiner(); });
    carte.on("click", (e) => {
      if (document.body.classList.contains("pose")) return;
      const a = pres(e.containerPoint);
      if (a) choisir(a.hex);
    });
  }
  /* L'avion dessiné à cet endroit de la carte, ou null. */
  function pres(p) {
    let trouve = null, mieux = 22;
    for (const [a, x, y] of places) {
      const d = Math.hypot(x - p.x, y - p.y);
      if (d < mieux) { mieux = d; trouve = a; }
    }
    return trouve;
  }
  /* Sépare les avions à dessiner en masse de ceux qui gardent un marqueur, et renvoie ces derniers. */
  function trier(liste) {
    if (liste.length <= SEUIL) { avions = []; if (toile) dessiner(); return liste; }
    if (!toile) creer();
    const seuls = [];
    avions = [];
    for (const a of liste) (a.hex === choisi || urgence(a) ? seuls : avions).push(a);
    dessiner();
    return seuls;
  }
  function dessiner() {
    places = [];
    toile.hidden = !avions.length;
    if (!avions.length) return;
    dernier = performance.now();
    const t = carte.getSize(), d = Math.min(2, devicePixelRatio || 1), z = carte.getZoom();
    if (toile.width !== Math.round(t.x * d) || toile.height !== Math.round(t.y * d)) {
      toile.width = Math.round(t.x * d); toile.height = Math.round(t.y * d);
      toile.style.width = t.x + "px"; toile.style.height = t.y + "px";
    }
    L.DomUtil.setPosition(toile, carte.containerPointToLayerPoint([0, 0]));
    const g = toile.getContext("2d"), css = getComputedStyle(document.documentElement), v = (n) => css.getPropertyValue(n).trim();
    const clarte = v("--l"), contour = v("--contour"), couleurs = {};
    // Plus la vue est large, plus les avions sont petits.
    const taille = Math.max(.34, Math.min(.85, .34 + (z - 2) * .1));
    g.setTransform(1, 0, 0, 1, 0, 0);
    g.clearRect(0, 0, toile.width, toile.height);
    const s = (dernier - recuA) / 1000;
    for (const a of avions) {
      const p = carte.latLngToContainerPoint(calme.matches ? [a.lat, a.lon] : avancer(a, Math.min(15, a.position_age_s + s)));
      if (p.x < -20 || p.y < -20 || p.x > t.x + 20 || p.y > t.y + 20) continue;
      places.push([a, p.x, p.y]);
      const c = couleur(a), f = forme(a), e = f.echelle * taille, r = a.au_sol ? 0 : (a.cap ?? 0) * RAD, cos = Math.cos(r) * e * d, sin = Math.sin(r) * e * d;
      g.setTransform(cos, sin, -sin, cos, p.x * d, p.y * d);
      g.lineWidth = 1.6 / e;
      g.strokeStyle = contour;
      if (z >= 3.5) g.stroke(f.trait);
      g.fillStyle = c === "c-alt" ? `hsl(${teinte(a.altitude_ft ?? 0)} 85% ${clarte})` : couleurs[c] ??= v("--" + c.slice(2));
      g.fill(f.trait);
    }
  }
  /* Appelé à chaque pas d'animation : une fois par seconde suffit, et rien à faire de très loin. */
  function avancerTous() {
    if (avions.length && carte.getZoom() > 5 && performance.now() - dernier > 950) dessiner();
  }
  return { SEUIL, trier, pres, avancer: avancerTous };
})();
