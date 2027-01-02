"use strict";
/* Chemin et profil vertical de l'avion choisi, en direct : la dernière heure captée par l'antenne, puis chaque relevé. */
const Trace = (() => {
  const PAS_S = 8, TROU_S = 600, DUREE_S = 3600;
  let hex = null, points = [], couche = null, tete = null, pret = false, profilClef = "";

  function vider() {
    hex = null; points = []; pret = false; profilClef = "";
    couche?.clearLayers(); tete = null;
    $("f-profil").hidden = true;
  }
  function charger(a) {
    vider();
    hex = a.hex;
    lireJSON("/api/trace/" + encodeURIComponent(a.hex)).then((d) => {
      if (hex !== a.hex) return;
      const ecart = Date.now() / 1000 - d.t, debut = points[0]?.[0] ?? Infinity;  // horloge de l'appareil et de la VM
      const avant = d.points.map(([t, ...p]) => [t + ecart, ...p]).filter(([t]) => t < debut - 2);
      points = (avant.length && debut !== Infinity && debut - avant.at(-1)[0] > TROU_S ? [] : avant).concat(points);
    }).catch(() => {}).finally(() => { if (hex === a.hex) { pret = true; dessiner(); profil(); } });
  }
  function noter(a) {
    if (!a.position_recente || a.position_age_s > 15) return;
    const t = Date.now() / 1000 - a.position_age_s, dernier = points.at(-1);
    if (dernier && t - dernier[0] < PAS_S) return;
    if (dernier && t - dernier[0] > TROU_S) points = [];
    points.push([t, a.lat, a.lon, a.au_sol ? "sol" : a.altitude_ft]);
    while (points[0][0] < t - DUREE_S) points.shift();
  }
  const ft = (p) => p[3] === "sol" ? 0 : p[3] ?? null;
  function dessiner() {
    couche ??= L.layerGroup().addTo(carte);
    couche.clearLayers(); tete = null;
    if (!points.length) return;
    // Un trait par tranche de couleur : l'altitude se lit sur le chemin.
    let ligne = [], tranche = null;
    const poser = () => { if (ligne.length > 1) trait(ligne, tranche); };
    for (const p of points) {
      const ici = Math.round(teinte(ft(p) ?? 0) / 8) * 8;
      if (ici !== tranche && ligne.length) { ligne.push([p[1], p[2]]); poser(); ligne = []; }
      tranche = ici;
      ligne.push([p[1], p[2]]);
    }
    poser();
    tete = trait([], tranche);
    avancer_();
  }
  function trait(ou, h) {
    const l = L.polyline(ou, { className: "sillage trace", interactive: false }).addTo(couche);
    l.getElement()?.style.setProperty("--h", h);
    return l;
  }
  /* Relie le dernier point reçu à l'avion, qui avance entre deux relevés. */
  function avancer_() {
    const m = marqueurs.get(hex), p = points.at(-1);
    if (tete) tete.setLatLngs(m && p ? [[p[1], p[2]], m.getLatLng()] : []);
  }
  function profil() {
    const z = $("f-profil"), l = points.filter((p) => ft(p) !== null);
    z.hidden = l.length < 4 || l.at(-1)[0] - l[0][0] < 60;
    if (z.hidden) return;
    const clef = l.length + "/" + l[0][0] + "/" + l.at(-1)[0];
    if (clef === profilClef) return;
    profilClef = clef;
    const t0 = l[0][0], t1 = l.at(-1)[0], haut = Math.max(2000, ...l.map(ft)) * 1.08;
    const x = (t) => (8 + (t - t0) / (t1 - t0) * 344).toFixed(1), y = (v) => (96 - Math.max(0, v) / haut * 74).toFixed(1);
    const chemin = l.map((p) => `${x(p[0])} ${y(ft(p))}`).join("L"), sommet = l.reduce((m, p) => ft(p) > ft(m) ? p : m);
    const arrets = l.filter((_, i) => i % Math.ceil(l.length / 24) === 0 || i === l.length - 1).map((p) => `<stop offset="${((p[0] - t0) / (t1 - t0)).toFixed(3)}" stop-color="hsl(${teinte(ft(p))} 85% 55%)"/>`).join("");
    const min = Math.max(1, Math.round((t1 - t0) / 60)), xs = Math.min(300, Math.max(60, +x(sommet[0])));
    z.innerHTML = `<h3>Profil du vol</h3><svg viewBox="0 0 360 116" role="img" aria-label="Altitude sur ${min} min, ${nf(ft(l[0]))} ft au début, ${nf(ft(l.at(-1)))} ft maintenant, ${nf(ft(sommet))} ft au plus haut">
      <defs><linearGradient id="g-profil">${arrets}</linearGradient></defs>
      <path d="M8 96L${chemin}L352 96z" fill="url(#g-profil)" opacity=".28"/><path d="M${chemin}" fill="none" stroke="url(#g-profil)" stroke-width="2.5" stroke-linejoin="round"/>
      <path d="M8 96H352" class="base"/><text x="${xs}" y="${y(ft(sommet)) - 6}" text-anchor="middle">${nf(ft(sommet), " ft")}</text>
      <text x="8" y="111" class="doux">il y a ${min} min</text><text x="352" y="111" text-anchor="end" class="doux">maintenant</text></svg>`;
  }
  return {
    vider,
    points: (h) => h === hex ? points.map((p) => [p[1], p[2]]) : [],
    avancer: avancer_,
    /* `releve` : de nouvelles positions viennent d'arriver. */
    suivre(a) {
      if (!a) { if (hex) vider(); return; }
      if (a.hex !== hex) charger(a);
      const avant = points.at(-1);
      noter(a);
      if (pret && points.at(-1) !== avant) { dessiner(); profil(); }
    },
  };
})();
