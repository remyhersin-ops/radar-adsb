"use strict";
/* Approche de l'aéroport suivi : écart avec l'axe de piste et le plan de descente à 3°.
   L'ILS de l'avion n'est pas transmis : tout est calculé d'après sa position et son altitude. */
const Approche = (() => {
  const PLAN = Math.tan(3 * Math.PI / 180), PASSAGE_KM = .0152;   // le plan passe 50 ft au-dessus du seuil
  let pistes = [], oaci = "", altitude_ft = 0;
  /* Écart en km vers l'est et le nord entre deux points proches. */
  const vers = (a, b) => [(b[1] - a[1]) * 111.195 * Math.cos(a[0] * RAD), (b[0] - a[0]) * 111.195];

  function regler(c) {
    if (!c) return;
    oaci = c.oaci; altitude_ft = c.altitude_ft;
    pistes = c.pistes.flatMap(([a, b]) => [[a, b], [b, a]]).map(([p, autre]) => {
      const [x, y] = vers(p.seuil, autre.seuil), km = Math.hypot(x, y);
      return { nom: p.nom, seuil: p.seuil, fin: autre.seuil, ux: x / km, uy: y / km, km, cap: (Math.atan2(x, y) / RAD + 360) % 360 };
    });
  }
  /* null si l'avion n'est pas en approche : il doit être aligné, assez bas, et ne pas monter. */
  function calculer(a) {
    if (!pistes.length || a.au_sol || !a.position_recente || a.cap === null || a.altitude_ft === null || a.vario_ft_min > 500) return null;
    const hauteur = a.altitude_ft + ((qnh ?? 1013.25) - 1013.25) * 27.3 - altitude_ft;
    let mieux = null;
    for (const p of pistes) {
      if (Math.abs(Instruments.ecart(a.cap, p.cap)) > 40) continue;
      const [x, y] = vers(p.seuil, [a.lat, a.lon]), km = -(x * p.ux + y * p.uy), travers = x * p.uy - y * p.ux;  // à droite de l'axe : positif
      if (km < 0 || km > 28) continue;
      // Comme un vrai ILS : l'angle de l'axe part du bout opposé de la piste, celui du plan d'un point proche du seuil.
      const axe = Math.atan(travers / (km + p.km + .3)) / RAD, plan_ft = (km * PLAN + PASSAGE_KM) * 3280.84;
      if (Math.abs(axe) > 8 || hauteur > plan_ft + 2500) continue;
      const pente = Math.atan(hauteur / 3280.84 / (km + PASSAGE_KM / PLAN)) / RAD;
      if (!mieux || Math.abs(axe) < Math.abs(mieux.axe)) mieux = {
        piste: p.nom, oaci, km, axe, travers_m: travers * 1000,
        ecart_ft: qnh ? hauteur - plan_ft : null,
        // Deux points de chaque côté : 2,5° pour l'axe, 0,7° pour le plan.
        pointsAxe: axe / 1.25, pointsPlan: qnh ? (pente - 3) / .35 : null,
      };
    }
    return mieux;
  }
  function phrase(ap) {
    const m = Math.round(Math.abs(ap.travers_m) / 10) * 10, ft = ap.ecart_ft === null ? null : Math.round(Math.abs(ap.ecart_ft) / 10) * 10;
    return `Approche piste ${ap.piste}, seuil à ${nf(ap.km, " km", 1)} : ` + (m < 30 ? "sur l’axe" : `${nf(m, " m")} à ${ap.travers_m > 0 ? "droite" : "gauche"} de l’axe`)
      + (ft === null ? ". Plan de descente non calculé, sans pression du jour." : ft < 50 ? ", sur le plan de 3° (estimation)." : `, ${nf(ft, " ft")} ${ap.ecart_ft > 0 ? "au-dessus" : "en dessous"} du plan de 3° (estimation).`);
  }
  return { regler, calculer, phrase, get pistes() { return pistes; }, get oaci() { return oaci; } };
})();

/* Écran de navigation : rose des caps, trace, vent et avions proches, l'avion au centre et son cap en haut. */
const Navigation = (() => {
  const NM = 1.852, VOISINS = 30;
  /* `voisins` : { lat, lon, altitude_ft, vario_ft_min, position_age_s }, `chemin` : points [lat, lon] déjà parcourus. */
  function dessiner(a, { voisins, chemin, portee, haut = 268, ecran = "n" }) {
    const t = a.tech, cap = t.true_heading ?? a.cap, cx = 180, cy = haut / 2 + 8, R = Math.min(haut / 2 - 26, 146), e = R / portee;
    const tete = [`<text x="8" y="16" class="sourd">SOL</text><text x="34" y="16" class="mach">${nf(a.vitesse_kt)}</text>`];
    if (t.tas !== undefined) tete.push(`<text x="8" y="32" class="sourd">TAS</text><text x="34" y="32" class="mach">${nf(t.tas)}</text>`);
    const tourne = cap ?? 0, k = Math.cos((a.lat ?? 0) * RAD) * 60, co = Math.cos(tourne * RAD), si = Math.sin(tourne * RAD);
    const ou = (d, r) => `${(cx + r * Math.sin((d - tourne) * RAD)).toFixed(1)} ${(cy - r * Math.cos((d - tourne) * RAD)).toFixed(1)}`;
    const placer = (lat, lon) => { const x = (((lon - a.lon) % 360 + 540) % 360 - 180) * k, y = (lat - a.lat) * 60; return [cx + (x * co - y * si) * e, cy - (x * si + y * co) * e]; };
    const txt = (p) => `${p[0].toFixed(1)} ${p[1].toFixed(1)}`;
    if (t.wd !== undefined && t.ws !== undefined) {
      tete.push(`<text x="8" y="50" class="vent-texte">${String(Math.round(t.wd)).padStart(3, "0")}° / ${Math.round(t.ws)} kt</text>`);
      if (cap !== null && t.ws >= 1) tete.push(`<path transform="translate(24 72) rotate(${t.wd + 180 - tourne})" d="M0 13V-13M-5-6L0-13L5-6" class="vent-fleche"/>`);
    }
    let s = `<circle cx="${cx}" cy="${cy}" r="${R}" class="fond-nav"/><circle cx="${cx}" cy="${cy}" r="${R / 2}" class="anneau"/>`, lies = 0;
    if (cap !== null) for (let d = 0; d < 360; d += 5) {
      s += `<path d="M${ou(d, R)}L${ou(d, R + (d % 10 ? 3 : 6))}" class="trait"/>`;
      const nom = { 0: "N", 90: "E", 180: "S", 270: "O" }[d];
      if (d % 30 === 0) s += `<text transform="translate(${ou(d, R + 11)}) rotate(${d - tourne})" text-anchor="middle" class="${nom ? "cardinal" : "petit"}">${nom || d / 10}</text>`;
    }
    if (a.lat !== null) {
      let dedans = "", dessus = "";
      for (const p of Approche.pistes) {
        const A = placer(...p.seuil), B = placer(...p.fin);
        // Axe de chaque piste, prolongé de 18 km avant le seuil.
        const loin = [p.seuil[0] - p.uy * 18 / 111.195, p.seuil[1] - p.ux * 18 / (111.195 * Math.cos(p.seuil[0] * RAD))];
        dedans += `<path d="M${txt(A)}L${txt(placer(...loin))}" class="prolonge"/><path d="M${txt(A)}L${txt(B)}" class="piste-nav"/>`;
      }
      if (Approche.pistes.length) { const p = placer(...Approche.pistes[0].seuil); if (Math.hypot(p[0] - cx, p[1] - cy) < R - 12) dedans += `<text x="${p[0].toFixed(1)}" y="${(p[1] + 20).toFixed(1)}" text-anchor="middle" class="nom-piste">${Approche.oaci}</text>`; }
      if (chemin.length) dedans += `<path d="M${chemin.map((p) => txt(placer(p[0], p[1]))).join("L")}L${cx} ${cy}" class="chemin"/>`;
      if (a.cap !== null && a.vitesse_kt !== null && !a.au_sol) dedans += `<path d="M${cx} ${cy}L${ou(a.cap, Math.min(R, a.vitesse_kt / 60 * e))}" class="route-nav"/>`;
      const proches = voisins.map((b) => ({ b, p: placer(b.lat, b.lon) })).map((v) => ({ ...v, d: Math.hypot(v.p[0] - cx, v.p[1] - cy) }))
        .filter((v) => v.d < R - 4).sort((x, y) => x.d - y.d).slice(0, VOISINS);
      // Le plus proche est dessiné en dernier, par-dessus les autres.
      for (const { b, p, d } of proches.reverse()) {
        const dz = b.altitude_ft !== null && a.altitude_ft !== null && !a.au_sol ? Math.round((b.altitude_ft - a.altitude_ft) / 100) : null;
        const pres = dz !== null && Math.abs(dz) < 12 && d / e < 6, c = pres ? "voisin pres" : "voisin";
        const x = p[0].toFixed(1), y = p[1].toFixed(1), fleche = b.vario_ft_min > 500 ? "↑" : b.vario_ft_min < -500 ? "↓" : "";
        dedans += `<path d="M${x} ${(p[1] - 6).toFixed(1)}l5 6-5 6-5-6z" class="${c}"/>`;
        if (dz !== null) dessus += `<text x="${x}" y="${(p[1] + (dz >= 0 ? -9 : 17)).toFixed(1)}" text-anchor="middle" class="ecart">${dz > 0 ? "+" : dz < 0 ? "−" : ""}${String(Math.abs(dz)).padStart(2, "0")}${fleche}</text>`;
      }
      lies = proches.length;
      s += `<g clip-path="url(#ID-rose)">${dedans}</g>${dessus}`;
    }
    const choisi = Instruments.capChoisi(t);
    if (choisi !== undefined) s += `<path d="M${cx} ${cy}L${ou(choisi, R)}" class="cap-choisi"/><path transform="translate(${ou(choisi, R)}) rotate(${choisi - tourne})" d="M-7 0h14v-6h-4l-3 4-3-4h-4z" class="cible"/>`;
    if (a.cap !== null && cap !== null) s += `<path transform="translate(${ou(a.cap, R - 5)}) rotate(${a.cap - tourne})" d="M0-5l4 5-4 5-4-5z" class="losange-route"/>`;
    s += `<path d="M${cx} ${cy - R + 1}l-6-10h12z" class="repere"/><path d="M${cx} ${cy - 11}v22M${cx - 10} ${cy - 2}h20M${cx - 5} ${cy + 9}h10" class="maquette fine"/>`;
    return `<svg viewBox="0 0 360 ${haut}" class="nd" role="img" aria-label="Écran de navigation, ${lies} avions proches, portée ${portee} milles nautiques"><defs><clipPath id="ID-rose"><circle cx="${cx}" cy="${cy}" r="${R}"/></clipPath></defs>${s}${tete.join("")}
      <text x="352" y="16" text-anchor="end" class="mach">${cap === null ? "–" : String(Math.round(cap) % 360).padStart(3, "0") + "°"}</text>
      <text x="352" y="${haut - 22}" text-anchor="end" class="sourd">${portee} NM</text><text x="352" y="${haut - 8}" text-anchor="end" class="sourd">${nf(portee * NM)} km</text>
      <text x="8" y="${haut - 8}" class="sourd">${lies} avion${lies > 1 ? "s" : ""}</text></svg>`.replaceAll("ID-", ecran + "-");
  }
  return { dessiner };
})();
