"use strict";
/* Écran de vol façon cockpit, dessiné avec les seules données émises par l'avion.
   L'assiette n'est pas transmise : l'horizon montre la pente de la trajectoire. */
const Instruments = (() => {
  const f = (n) => Math.round(n).toLocaleString("fr-FR");
  function ruban({ x, l, v, pas, echelle, droite, cible }) {
    if (v === null) return `<rect x="${x}" y="30" width="${l}" height="170" class="bande"/><text x="${x + l / 2}" y="119" text-anchor="middle" class="sourd">–</text>`;
    let s = `<rect x="${x}" y="30" width="${l}" height="170" class="bande"/><g clip-path="url(#c${droite ? "d" : "g"})">`;
    const bas = Math.floor((v - 90 / echelle) / pas) * pas;
    for (let t = Math.max(0, bas); t <= v + 90 / echelle; t += pas) {
      const y = 115 - (t - v) * echelle;
      s += droite
        ? `<path d="M${x} ${y}h7" class="trait"/><text x="${x + 11}" y="${y + 4}">${f(t)}</text>`
        : `<path d="M${x + l - 7} ${y}h7" class="trait"/><text x="${x + l - 11}" y="${y + 4}" text-anchor="end">${f(t)}</text>`;
    }
    if (cible !== undefined) {
      const y = Math.min(196, Math.max(34, 115 - (cible - v) * echelle));
      s += `<path d="M${x} ${y - 8}h9v5l-5 3 5 3v5h-9z" class="cible"/>`;
    }
    s += `</g><rect x="${x - 1}" y="102" width="${l + 2}" height="26" rx="4" class="valeur"/><text x="${x + l / 2}" y="120.500" text-anchor="middle" class="gros"${droite ? ' style="font-size:14.5px"' : ""}>${f(v)}</text>`;
    return s;
  }
  function cap(v, cible) {
    if (v === null) return "";
    let s = '<g clip-path="url(#cb)">';
    for (let d = Math.ceil((v - 50) / 10) * 10; d <= v + 50; d += 10) {
      const x = 180 + (d - v) * 2.7, n = (d + 360) % 360;
      const nom = { 0: "N", 90: "E", 180: "S", 270: "O" }[n];
      s += `<path d="M${x} 212v${d % 30 ? 5 : 8}" class="trait"/>`;
      if (d % 30 === 0) s += `<text x="${x}" y="233" text-anchor="middle"${nom ? ' class="cardinal"' : ""}>${nom || n / 10}</text>`;
    }
    if (cible !== undefined) {
      const e = ((cible - v + 540) % 360) - 180;
      if (Math.abs(e) < 50) s += `<path d="M${180 + e * 2.7 - 6} 212h12v5h-3l-3 4-3-4h-3z" class="cible"/>`;
    }
    return s + `</g><path d="M180 212l-6-8h12z" class="repere"/>`;
  }
  function dessiner(a) {
    const t = a.tech, vitesse = t.ias ?? a.vitesse_kt, alt = a.au_sol ? 0 : a.altitude_ft;
    const pente = a.vario_ft_min !== null && a.vitesse_kt > 50 ? Math.atan(a.vario_ft_min / (a.vitesse_kt * 101.27)) * 180 / Math.PI : 0;
    const roulis = t.roll ?? 0, dy = Math.max(-60, Math.min(60, pente * 6));
    let echelle = "";
    for (const d of [-20, -10, -5, 5, 10, 20]) {
      const l = d % 10 ? 14 : 26;
      echelle += `<path d="M${180 - l} ${115 - d * 6}h${2 * l}" class="trait"/>` + (d % 10 ? "" : `<text x="${180 + l + 5}" y="${119 - d * 6}" class="petit">${Math.abs(d)}</text>`);
    }
    const vs = a.vario_ft_min;
    const yv = vs === null ? 115 : 115 - Math.max(-1, Math.min(1, vs / 4000)) * 76;
    return `<svg viewBox="0 0 360 244" role="img" aria-label="Instruments de vol">
      <defs><clipPath id="ch"><rect x="82" y="30" width="196" height="170" rx="14"/></clipPath>
      <clipPath id="cg"><rect x="10" y="30" width="62" height="170"/></clipPath><clipPath id="cd"><rect x="288" y="30" width="52" height="170"/></clipPath>
      <clipPath id="cb"><rect x="46" y="204" width="268" height="36"/></clipPath>
      <linearGradient id="ciel" x1="0" y1="0" x2="0" y2="1"><stop offset="0" stop-color="#0d3f8a"/><stop offset="1" stop-color="#4d9be6"/></linearGradient>
      <linearGradient id="sol" x1="0" y1="0" x2="0" y2="1"><stop offset="0" stop-color="#9a6234"/><stop offset="1" stop-color="#4a2c14"/></linearGradient></defs>
      <text x="41" y="20" text-anchor="middle" class="titre">${t.ias !== undefined ? "IAS kt" : "SOL kt"}</text>
      <text x="180" y="20" text-anchor="middle" class="titre">${t.mach !== undefined ? "MACH " + t.mach.toFixed(3).replace(".", ",") : ""}</text>
      <text x="314" y="20" text-anchor="middle" class="titre">ALT ft</text>
      <g clip-path="url(#ch)"><g transform="rotate(${-roulis} 180 115) translate(0 ${dy})">
        <rect x="-60" y="-205" width="480" height="320" fill="url(#ciel)"/><rect x="-60" y="115" width="480" height="320" fill="url(#sol)"/>
        <path d="M-60 115h480" class="horizon"/>${echelle}</g>
        <path d="M118 115h36l8 9M242 115h-36l-8 9" class="maquette"/><circle cx="180" cy="115" r="3" class="repere"/>
        <path d="M180 38l-6-8h12z" class="repere"/></g>
      ${ruban({ x: 10, l: 62, v: vitesse, pas: 20, echelle: 1.1, droite: false })}
      ${ruban({ x: 288, l: 52, v: alt, pas: 500, echelle: .055, droite: true, cible: t.nav_altitude_mcp })}
      <path d="M346 39v152" class="trait"/><path d="M343 115h7" class="trait"/>
      ${vs === null ? "" : `<path d="M346 115V${yv}" class="vario"/><circle cx="346" cy="${yv}" r="4" class="vplein"/>`}
      ${cap(t.true_heading ?? a.cap, undefined)}
    </svg>`;
  }
  return { dessiner };
})();
