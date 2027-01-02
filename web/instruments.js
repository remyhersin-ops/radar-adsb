"use strict";
/* Écran de vol façon cockpit, dessiné avec les seules données émises par l'avion.
   L'assiette n'est pas transmise : l'horizon montre la pente de la trajectoire.
   Trois présentations : Airbus, Boeing et cadrans ronds. */
const Instruments = (() => {
  const f = (n) => Math.round(n).toLocaleString("fr-FR");
  const ecart = (a, b) => ((a - b + 540) % 360 + 360) % 360 - 180;
  const borner = (v, m) => Math.max(-m, Math.min(m, v));
  const CY = 129;   // ligne de foi des écrans Airbus et Boeing

  /* Style : celui de l'avion, ou celui choisi dans le cockpit. */
  const STYLES = { auto: "Selon l’avion", airbus: "Airbus", boeing: "Boeing", ronds: "Cadrans ronds" };
  let choix = "auto";
  try { const c = localStorage.getItem("cockpit-style"); if (c in STYLES) choix = c; } catch {}
  function style(a) {
    if (choix !== "auto") return choix;
    if (["light", "glider", "heli"].includes(a.classe)) return "ronds";
    return /^(A3\d\d|A[123]\dN|A30B|A3ST|A35K|A400|BCS\d)$/.test(a.type || "") ? "airbus" : "boeing";
  }

  /* Tendance : ce que deviennent vitesse et altitude dans 10 s si rien ne change.
     L'accélération n'est pas émise : elle est tirée des relevés des 15 dernières secondes. */
  const PREVISION_S = 10;
  let suivi = { clef: null, points: [] };
  const vitesse = (a) => a.tech.ias ?? a.vitesse_kt;
  function noter(a, t) {
    if (!a) return;
    const clef = a.hex + (a.tech.ias !== undefined), v = vitesse(a);
    if (suivi.clef !== clef) suivi = { clef, points: [] };
    if (v === null || a.vu_s > 10) return;
    const l = suivi.points;
    if (l.length && t - l.at(-1)[0] < 1) return;
    l.push([t, v]);
    while (l[0][0] < t - 15) l.shift();
  }
  function tendances(a) {
    const l = suivi.clef === a.hex + (a.tech.ias !== undefined) ? suivi.points : [];
    let v = null;
    if (l.length >= 3 && l.at(-1)[0] - l[0][0] >= 5) {
      const mt = l.reduce((s, p) => s + p[0], 0) / l.length, mv = l.reduce((s, p) => s + p[1], 0) / l.length;
      v = PREVISION_S * l.reduce((s, p) => s + (p[0] - mt) * (p[1] - mv), 0) / l.reduce((s, p) => s + (p[0] - mt) ** 2, 0);
    }
    return { v, alt: a.au_sol || a.vario_ft_min === null ? null : a.vario_ft_min * PREVISION_S / 60 };
  }

  /* Le cap choisi est donné par rapport au nord magnétique, le reste de l'écran par rapport au nord vrai. */
  function capChoisi(t) {
    if (t.nav_heading === undefined || t.true_heading === undefined || t.mag_heading === undefined) return undefined;
    return (t.nav_heading + ecart(t.true_heading, t.mag_heading) + 360) % 360;
  }
  const altitudeChoisie = (t) => { const v = t.nav_altitude_mcp ?? t.nav_altitude_fms; return v === undefined ? undefined : Math.round(v / 100) * 100; };
  /* 1013 est le calage standard, utilisé en niveau de vol. */
  const calage = (t) => t.nav_qnh === undefined ? "" : Math.abs(t.nav_qnh - 1013.25) < .5 ? "STD" : "QNH " + Math.round(t.nav_qnh);

  const MODES = [["autopilot", "PA"], ["althold", "ALT"], ["vnav", "VNAV"], ["lnav", "LNAV"], ["approach", "APP"], ["tcas", "TCAS"]];
  function modes(t) {
    if (!t.nav_modes) return `<text x="180" y="17" text-anchor="middle" class="sourd">Modes du pilote automatique non transmis</text>`;
    return MODES.map(([cle, nom], i) => {
      const oui = t.nav_modes.includes(cle), x = 11 + i * 57;
      return `<rect x="${x}" y="3" width="53" height="20" rx="4" class="mode${oui ? " actif" : ""}"/><text x="${x + 26.5}" y="17" text-anchor="middle" class="nom-mode${oui ? " actif" : ""}">${nom}</text>`;
    }).join("");
  }

  function ruban({ x, l, v, pas, echelle, droite, cible, prevu }) {
    if (v === null) return `<rect x="${x}" y="44" width="${l}" height="170" class="bande"/><text x="${x + l / 2}" y="${CY + 4}" text-anchor="middle" class="sourd">–</text>`;
    let s = `<rect x="${x}" y="44" width="${l}" height="170" class="bande"/><g clip-path="url(#ID-c${droite ? "d" : "g"})">`;
    const bas = Math.floor((v - 90 / echelle) / pas) * pas;
    for (let t = droite ? bas : Math.max(0, bas); t <= v + 90 / echelle; t += pas) {
      const y = CY - (t - v) * echelle;
      s += droite
        ? `<path d="M${x} ${y}h7" class="trait"/><text x="${x + 11}" y="${y + 4}">${f(t)}</text>`
        : `<path d="M${x + l - 7} ${y}h7" class="trait"/><text x="${x + l - 11}" y="${y + 4}" text-anchor="end">${f(t)}</text>`;
    }
    if (cible !== undefined) {
      const y = Math.min(210, Math.max(48, CY - (cible - v) * echelle));
      s += `<path d="M${x} ${y - 8}h9v5l-5 3 5 3v5h-9z" class="cible"/>`;
    }
    s += `</g><rect x="${x - 1}" y="${CY - 13}" width="${l + 2}" height="26" rx="4" class="valeur"/><text x="${x + l / 2}" y="${CY + 5.5}" text-anchor="middle" class="gros"${droite ? ' style="font-size:14.5px"' : ""}>${f(v)}</text>`;
    const d = prevu === null ? 0 : borner(prevu * echelle, 80);
    if (Math.abs(d) >= 4) {
      const xt = droite ? x - 5 : x + l + 5, sens = Math.sign(d);
      s += `<path d="M${xt} ${CY}V${CY - d + sens * 4}" class="tendance"/><path d="M${xt} ${CY - d - sens * 2}l-4 ${sens * 7}h8z" class="tete-tendance"/>`;
    }
    return s;
  }
  const point = (d) => ({ 0: "N", 90: "E", 180: "S", 270: "O" })[(d + 360) % 360];
  function capAirbus(v, cible) {
    let s = '<rect x="82" y="224" width="196" height="34" class="bande"/><g clip-path="url(#ID-cb)">';
    for (let d = Math.ceil((v - 40) / 5) * 5; d <= v + 40; d += 5) {
      const x = 180 + (d - v) * 2.7, n = (d + 360) % 360, nom = point(d);
      s += `<path d="M${x} 224v${d % 10 ? 4 : 8}" class="trait"/>`;
      if (d % 30 === 0) s += `<text x="${x}" y="249" text-anchor="middle"${nom ? ' class="cardinal"' : ""}>${nom || n / 10}</text>`;
    }
    if (cible !== undefined) s += `<path d="M${180 + borner(ecart(cible, v), 34) * 2.7} 224l-6 9h12z" class="cible"/>`;
    return s + `</g><path d="M180 216v14" class="foi"/>`;
  }
  function capBoeing(v, cible) {
    const R = 120, cy = 224 + R, ou = (d, r) => { const g = d * RAD; return `${180 + r * Math.sin(g)} ${cy - r * Math.cos(g)}`; };
    let s = `<g clip-path="url(#ID-cb)"><circle cx="180" cy="${cy}" r="${R}" class="bande"/>`;
    for (let d = Math.ceil((v - 55) / 10) * 10; d <= v + 55; d += 10) {
      const e = d - v, nom = point(d);
      s += `<path d="M${ou(e, R)}L${ou(e, R - (d % 30 ? 5 : 9))}" class="trait"/>`;
      if (d % 30 === 0) s += `<text transform="translate(${ou(e, R - 21)}) rotate(${e})" text-anchor="middle"${nom ? ' class="cardinal"' : ""}>${nom || ((d + 360) % 360) / 10}</text>`;
    }
    if (cible !== undefined) { const e = borner(ecart(cible, v), 50); s += `<path transform="translate(${ou(e, R)}) rotate(${e})" d="M-8 0h16v7h-4l-4-5-4 5h-4z" class="cible"/>`; }
    return s + `</g><path d="M180 226l-6-9h12z" class="repere"/>`;
  }
  /* Écarts façon ILS : deux points de chaque côté, le losange montre où est l'axe ou le plan. */
  function ecarts(ap, cx, cy, bas, droite, pas) {
    if (!ap) return "";
    const losange = (x, y) => `<path d="M${x} ${y - 5.5}l5.5 5.5-5.5 5.5-5.5-5.5z" class="ils"/>`;
    const points = [-2, -1, 1, 2];
    let s = points.map((i) => `<circle cx="${cx + i * pas}" cy="${bas}" r="2.5" class="point"/>`).join("") + `<path d="M${cx} ${bas - 6}v12" class="foi"/>` + losange(cx - borner(ap.pointsAxe, 2.3) * pas, bas);
    if (ap.pointsPlan !== null) s += points.map((i) => `<circle cx="${droite}" cy="${cy + i * pas}" r="2.5" class="point"/>`).join("") + `<path d="M${droite - 6} ${cy}h12" class="foi"/>` + losange(droite, cy + borner(ap.pointsPlan, 2.3) * pas);
    return s;
  }
  const penteDe = (a) => a.vario_ft_min !== null && a.vitesse_kt > 50 ? Math.atan(a.vario_ft_min / (a.vitesse_kt * 101.27)) / RAD : 0;
  const DEFS = `<linearGradient id="ID-ciel" x1="0" y1="0" x2="0" y2="1"><stop offset="0" stop-color="#0d3f8a"/><stop offset="1" stop-color="#4d9be6"/></linearGradient>
    <linearGradient id="ID-sol" x1="0" y1="0" x2="0" y2="1"><stop offset="0" stop-color="#9a6234"/><stop offset="1" stop-color="#4a2c14"/></linearGradient>`;
  function horizon(a, cx, cy, parDegre, graduations, large = 26) {
    let g = "";
    for (const d of graduations) {
      const l = d % 10 ? 14 : large;
      g += `<path d="M${cx - l} ${cy - d * parDegre}h${2 * l}" class="trait"/>` + (d % 10 ? "" : `<text x="${cx + l + 5}" y="${cy + 4 - d * parDegre}" class="petit">${Math.abs(d)}</text>`);
    }
    return `<g transform="rotate(${-(a.tech.roll ?? 0)} ${cx} ${cy}) translate(0 ${borner(penteDe(a) * parDegre, 60)})">
      <rect x="${cx - 240}" y="${cy - 320}" width="480" height="320" fill="url(#ID-ciel)"/><rect x="${cx - 240}" y="${cy}" width="480" height="320" fill="url(#ID-sol)"/>
      <path d="M${cx - 240} ${cy}h480" class="horizon"/>${g}</g>`;
  }

  function ecranPlat(a, s, ap) {
    const t = a.tech, alt = a.au_sol ? 0 : a.affichee ?? a.altitude_ft, vs = a.vario_ft_min, prevu = tendances(a), choisie = altitudeChoisie(t);
    const cap = t.true_heading ?? a.cap, yv = vs === null ? CY : CY - borner(vs / 4000, 1) * 76;
    return `<defs><clipPath id="ID-ch"><rect x="82" y="44" width="196" height="170" rx="${s === "airbus" ? 48 : 10}"/></clipPath>
      <clipPath id="ID-cg"><rect x="10" y="44" width="62" height="170"/></clipPath><clipPath id="ID-cd"><rect x="288" y="44" width="52" height="170"/></clipPath>
      <clipPath id="ID-cb"><rect x="82" y="216" width="196" height="42"/></clipPath>${DEFS}</defs>${modes(t)}
      <text x="41" y="38" text-anchor="middle" class="titre">${t.ias !== undefined ? "IAS kt" : "SOL kt"}</text>
      <text x="180" y="38" text-anchor="middle" class="texte-cible">${t.nav_heading === undefined ? "" : `CAP CHOISI ${String(Math.round(t.nav_heading) % 360).padStart(3, "0")}°`}</text>
      <text x="314" y="38" text-anchor="middle" class="${choisie === undefined ? "titre" : "texte-cible"}">${choisie === undefined ? "ALT ft" : f(choisie)}</text>
      <g clip-path="url(#ID-ch)">${horizon(a, 180, CY, 6, [-20, -10, -5, 5, 10, 20])}
        <path d="M118 ${CY}h36l8 9M242 ${CY}h-36l-8 9" class="maquette"/><circle cx="180" cy="${CY}" r="3" class="repere"/>
        <path d="M180 52l-6-8h12z" class="repere"/>${ecarts(ap, 180, CY, 203, 267, 26)}</g>
      ${ruban({ x: 10, l: 62, v: vitesse(a), pas: 20, echelle: 1.1, droite: false, prevu: prevu.v })}
      ${ruban({ x: 288, l: 52, v: alt, pas: 500, echelle: .055, droite: true, cible: choisie, prevu: prevu.alt })}
      <path d="M346 53v152M343 ${CY}h7" class="trait"/>
      ${vs === null ? "" : `<path d="M346 ${CY}V${yv}" class="vario"/><circle cx="346" cy="${yv}" r="4" class="vplein"/>`}
      <text x="41" y="232" text-anchor="middle" class="mach">${t.mach !== undefined ? "M " + t.mach.toFixed(2).replace(".", ",") : ""}</text>
      <text x="314" y="232" text-anchor="middle" class="texte-cible">${calage(t)}</text>
      ${cap === null ? "" : s === "airbus" ? capAirbus(cap, capChoisi(t)) : capBoeing(cap, capChoisi(t))}`;
  }

  /* Six cadrans, comme dans un avion léger. */
  const R = 54;
  function ou(cx, cy, d, r) { const g = d * RAD; return `${(cx + r * Math.sin(g)).toFixed(1)} ${(cy - r * Math.cos(g)).toFixed(1)}`; }
  function arc(cx, cy, d1, d2, r) {
    if (Math.abs(d2 - d1) < 4) return "";
    return `<path d="M${ou(cx, cy, d1, r)}A${r} ${r} 0 ${Math.abs(d2 - d1) > 180 ? 1 : 0} ${d2 > d1 ? 1 : 0} ${ou(cx, cy, d2, r)}" class="tendance"/>`;
  }
  function cadran(cx, cy, titre, marques, valeur, dessus = "") {
    return `<circle cx="${cx}" cy="${cy}" r="${R}" class="bande"/>` + marques.map(([d, nom]) => `<path d="M${ou(cx, cy, d, R)}L${ou(cx, cy, d, R - (nom === undefined ? 5 : 8))}" class="trait"/>`
      + (nom === undefined ? "" : `<text transform="translate(${ou(cx, cy, d, R - 17)})" y="4" text-anchor="middle" class="petit">${nom}</text>`)).join("")
      + `<text x="${cx}" y="${cy - 14}" text-anchor="middle" class="titre-cadran">${titre}</text>${dessus}<text x="${cx}" y="${cy + 27}" text-anchor="middle" class="lecture">${valeur}</text>`;
  }
  const aiguille = (cx, cy, d, l, large = 2.4) => `<path transform="rotate(${d} ${cx} ${cy})" d="M${cx - large} ${cy + 8}L${cx - .8} ${cy - l}h1.6L${cx + large} ${cy + 8}z" class="aiguille"/>`;
  const moyeu = (cx, cy) => `<circle cx="${cx}" cy="${cy}" r="4.5" class="moyeu"/>`;
  function cadrans(a, ap) {
    const t = a.tech, [x1, x2, x3, y1, y2] = [62, 180, 298, 86, 206], prevu = tendances(a);
    const v = vitesse(a), max = v > 360 ? 600 : v > 180 ? 400 : 200, angleV = (k) => Math.max(0, Math.min(1, k / max)) * 320;
    const alt = a.au_sol ? 0 : a.affichee ?? a.altitude_ft, choisie = altitudeChoisie(t), cap = t.true_heading ?? a.cap, vs = a.vario_ft_min;
    const maxVs = Math.abs(vs ?? 0) > 2000 ? 6000 : 2000, angleVs = (k) => 270 + borner(k / maxVs, 1) * 160;
    const virage = t.track_rate ?? null, choisi = capChoisi(t);
    let s = `<defs><clipPath id="ID-ch"><circle cx="${x2}" cy="${y1}" r="${R}"/></clipPath>${DEFS}</defs>${modes(t)}`;
    s += cadran(x1, y1, t.ias !== undefined ? "IAS kt" : "SOL kt", Array.from({ length: 11 }, (_, i) => [angleV(max * i / 10), i % 2 ? undefined : max * i / 10]), v === null ? "–" : f(v),
      v === null ? "" : (prevu.v === null ? "" : arc(x1, y1, angleV(v), angleV(v + prevu.v), R - 3)) + aiguille(x1, y1, angleV(v), 42) + moyeu(x1, y1));
    s += `<g clip-path="url(#ID-ch)">${horizon(a, x2, y1, 3, [-10, 10], 15)}<path d="M${x2 - 32} ${y1}h20l5 5M${x2 + 32} ${y1}h-20l-5 5" class="maquette fine"/><circle cx="${x2}" cy="${y1}" r="2.5" class="repere"/>${ecarts(ap, x2, y1, y1 + 43, x2 + 43, 13)}</g><circle cx="${x2}" cy="${y1}" r="${R}" class="bord"/>`;
    const a100 = alt === null ? 0 : alt % 1000 * .36;
    s += cadran(x3, y1, calage(t) || "ALT ft", Array.from({ length: 10 }, (_, i) => [i * 36, i]), alt === null ? "–" : f(alt),
      alt === null ? "" : (prevu.alt === null ? "" : arc(x3, y1, a100, a100 + borner(prevu.alt * .36, 300), R - 3)) + aiguille(x3, y1, alt * .036, 26, 4) + aiguille(x3, y1, a100, 42) + moyeu(x3, y1));
    const tilt = borner((virage ?? 0) / 3 * 20, 40);
    s += cadran(x1, y2, "VIRAGE °/s", [[250], [270], [90], [110]], virage === null ? "–" : virage.toLocaleString("fr-FR", { maximumFractionDigits: 1 }),
      virage === null ? "" : `<path transform="rotate(${tilt} ${x1} ${y2})" d="M${x1 - 38} ${y2}H${x1 + 38}M${x1} ${y2}v-9" class="maquette fine"/>${moyeu(x1, y2)}`);
    s += `<circle cx="${x2}" cy="${y2}" r="${R}" class="bande"/>`;
    if (cap !== null) {
      for (let d = 0; d < 360; d += 10) {
        s += `<path d="M${ou(x2, y2, d - cap, R)}L${ou(x2, y2, d - cap, R - (d % 30 ? 4 : 8))}" class="trait"/>`;
        if (d % 30 === 0) s += `<text transform="translate(${ou(x2, y2, d - cap, R - 15)}) rotate(${d - cap})" y="4" text-anchor="middle" class="${point(d) ? "cardinal" : "petit"}">${point(d) || d / 10}</text>`;
      }
      if (choisi !== undefined) s += `<path transform="rotate(${choisi - cap} ${x2} ${y2})" d="M${x2 - 6} ${y2 - R}h12v7h-3l-3-4-3 4h-3z" class="cible"/>`;
      s += `<path d="M${x2} ${y2 - R + 9}l-5-10h10z" class="repere"/><path d="M${x2} ${y2 - 20}v34M${x2 - 15} ${y2 - 4}h30M${x2 - 6} ${y2 + 13}h12" class="maquette fine"/>`;
    }
    const pas = maxVs / 4, nomVs = (k) => String(Math.abs(k) / 1000).replace(".", ",");
    s += cadran(x3, y2, "VARIO", [-4, -3, -2, -1, 0, 1, 2, 3, 4].map((i) => [angleVs(i * pas), i % 2 ? undefined : nomVs(i * pas)]), vs === null ? "–" : f(vs),
      vs === null ? "" : aiguille(x3, y2, angleVs(vs), 42) + moyeu(x3, y2));
    if (choisie !== undefined) s += `<text x="355" y="145" text-anchor="end" class="texte-cible">▸ ${f(choisie)}</text>`;
    return s;
  }

  /* `ecran` distingue les identifiants internes quand deux écrans sont dans la page. */
  function dessiner(a, ecran = "f") {
    const s = style(a), ap = Approche.calculer(a);
    return `<svg viewBox="0 0 360 268" class="pfd ${s}" role="img" aria-label="Instruments de vol">${s === "ronds" ? cadrans(a, ap) : ecranPlat(a, s, ap)}</svg>`.replaceAll("ID-", ecran + "-");
  }
  return {
    dessiner, noter, capChoisi, ecart, STYLES, style,
    get choix() { return choix; },
    choisir(c) { choix = c; try { localStorage.setItem("cockpit-style", c); } catch {} },
  };
})();
