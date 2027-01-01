"use strict";
/* Cocardes des forces aériennes, redessinées et simplifiées pour rester lisibles à 16 pixels.
   Un pays sans cocarde ici montre son drapeau en rond ; un pays inconnu, une étoile neutre. */
const Cocardes = (() => {
  const c = (r, k, x = 10, y = 10) => `<circle cx="${x}" cy="${y}" r="${r}" fill="${k}"/>`;
  const anneaux = (...k) => k.map((v, i) => c(10 * (1 - i / k.length), v)).join("");
  const p = (d, k) => `<path d="${d}" fill="${k}"/>`;
  const etoile = (r, k, x = 10, y = 10, n = 5, creux = .382) => p("M" + Array.from({ length: 2 * n }, (_, i) => {
    const a = Math.PI * i / n, e = i % 2 ? r * creux : r;
    return (x + e * Math.sin(a)).toFixed(2) + " " + (y - e * Math.cos(a)).toFixed(2);
  }).join("L") + "Z", k);
  // Secteur de disque entre deux angles, en degrés depuis le haut, dans le sens horaire.
  const secteur = (a, b, k, r = 10) => { const q = (t) => (10 + r * Math.sin(t * Math.PI / 180)).toFixed(2) + " " + (10 - r * Math.cos(t * Math.PI / 180)).toFixed(2); return p(`M10 10L${q(a)}A${r} ${r} 0 0 1 ${q(b)}Z`, k); };
  const couronne = "M3 8.2L5 10L6.2 7L7.4 10L9.4 8.2L8.6 12.6H3.8Z";
  const feuille = "M10 3.2L11.4 6L13 5.3L12.5 8.8L14.3 7.2L14.8 8.4L17 8.2L16 10.4L16.9 11.2L13.2 13.7L13.5 14.9L10.4 14.5V17H9.6V14.5L6.5 14.9L6.8 13.7L3.1 11.2L4 10.4L3 8.2L5.2 8.4L5.7 7.2L7.5 8.8L7 5.3L8.6 6Z";
  const barres = (fond, bande, astre) => `<path d="M-6 6H26V14H-6Z" fill="${fond}"/><path d="M-5 7H25V13H-5Z" fill="#fff"/><path d="M-5 9H25V11H-5Z" fill="${bande}"/>` + c(8, fond) + astre;
  const D = {
    FR: anneaux("#d0202e", "#fff", "#1e55a5"),
    GB: anneaux("#12296b", "#fff", "#c8102e"),
    BE: anneaux("#d8232f", "#fdd116", "#151515"),
    IT: anneaux("#008c45", "#fff", "#cd212a"),
    ES: anneaux("#c60b1e", "#ffc400", "#c60b1e"),
    NL: secteur(0, 120, "#c8102e") + secteur(120, 240, "#fff") + secteur(240, 360, "#1f4699") + c(3, "#f58220"),
    DE: p("M6.5 0H13.5V6.5H20V13.5H13.5V20H6.5V13.5H0V6.5H6.5Z", "#fff") + p("M8 0H12V8H20V12H12V20H8V12H0V8H8Z", "#111"),
    PL: p("M0 0H20V20H0Z", "#fff") + p("M1 1H19V19H1Z", "#d4213d") + p("M2.6 2.6H10V10H2.6Z", "#fff") + p("M10 10H17.4V17.4H10Z", "#fff") + p("M10 1H19V10H10Z", "#fff") + p("M1 10H10V19H1Z", "#fff") + p("M10 2.6H17.4V10H10ZM2.6 10H10V17.4H2.6Z", "#d4213d"),
    US: barres("#0a2a66", "#bf0a30", etoile(7.6, "#fff")),
    AT: c(10, "#d8232f") + p("M10 17.5L3.2 5.8H16.8Z", "#fff"),
    CH: c(10, "#d52b1e") + p("M8 4H12V8H16V12H12V16H8V12H4V8H8Z", "#fff"),
    PT: c(10, "#fff") + p("M7 1.5H13L11.8 8.2L18.5 7V13L11.8 11.8L13 18.5H7L8.2 11.8L1.5 13V7L8.2 8.2Z", "#d8232f") + p("M9.4 4H10.6V9.4H16V10.6H10.6V16H9.4V10.6H4V9.4H9.4Z", "#fff"),
    SE: c(10, "#fecc02") + c(8.6, "#00529b") + `<g fill="#fecc02"><path transform="translate(1.1 -3)" d="${couronne}"/><path transform="translate(7.1 -3)" d="${couronne}"/><path transform="translate(4 3)" d="${couronne}"/></g>`,
    FI: anneaux("#fff", "#003580", "#fff"),
    DK: c(10, "#c8102e") + c(5, "#fff"),
    GR: anneaux("#0d5eaf", "#fff", "#0d5eaf"),
    TR: anneaux("#e30a17", "#fff", "#e30a17"),
    RO: anneaux("#0a3a9c", "#fcd116", "#ce1126"),
    HU: p("M0 1H20L10 19Z", "#477050") + p("M3 2.7H17L10 15.4Z", "#fff") + p("M6 4.4H14L10 11.7Z", "#ce2939"),
    CZ: c(10, "#11457e") + secteur(210, 330, "#11457e", 9) + secteur(-30, 90, "#fff", 9) + secteur(90, 210, "#d7141a", 9),
    CA: c(10, "#12296b") + c(8, "#fff") + p(feuille, "#d8232f"),
    JP: c(10, "#fff") + c(8.4, "#bc002d"),
    IN: anneaux("#ff9933", "#fff", "#138808"),
    AR: anneaux("#6cace4", "#fff", "#6cace4"),
    BR: etoile(10.4, "#009b3a", 10, 10.6, 5, .5) + etoile(7.4, "#fedf00", 10, 10.6, 5, .5) + c(3.6, "#002776", 10, 10.4),
    IL: c(10, "#fff") + p("M10 2.4L16.6 13.8H3.4ZM10 17.6L3.4 6.2H16.6Z", "#0038b8"),
    RU: etoile(10.6, "#0039a6", 10, 10.8) + etoile(9, "#fff", 10, 10.8) + etoile(7.3, "#d52b1e", 10, 10.8),
    CN: `<path d="M-4 7H24V13H-4Z" fill="#fedf00"/><path d="M-4 8H24V12H-4Z" fill="#de2910"/>` + etoile(9.8, "#fedf00", 10, 10.8) + etoile(8, "#de2910", 10, 10.8),
    // Norvège, Irlande et autres : motif trop fin ou non vérifié, le drapeau en rond le remplace.
    OTAN: c(10, "#fff") + c(9, "#004990") + etoile(8.4, "#fff", 10, 10, 4, .2),
  };
  const svg = (d, boite = "0 0 20 20") => `<svg viewBox="${boite}" aria-hidden="true">${d}</svg>`;
  const fond = '<circle cx="10" cy="10" r="11.2" class="lisere"/>';
  let rond = 0;
  return {
    pays: Object.keys(D),
    svg(cc, drapeau) {
      if (D[cc]) return svg(/^(DE|PL|HU|RU|BR|US|CN)$/.test(cc) ? `<g class="lisere-forme">${D[cc]}</g>` : fond + D[cc]);
      const id = "rond" + ++rond;
      if (drapeau) return svg(`${fond}<clipPath id="${id}"><circle cx="10" cy="10" r="10"/></clipPath><g clip-path="url(#${id})"><g transform="translate(-5)">${drapeau}</g></g>`);
      return svg(fond + c(10, "#5d6b7e") + etoile(7, "#fff"));
    },
    rare: svg(`<path d="M10 -.5L13 6.5L20.5 7.1L14.8 12L16.6 19.4L10 15.4L3.4 19.4L5.2 12L-.5 7.1L7 6.5Z" fill="#ffc21a" stroke="#5a3d00" stroke-width="1.4" stroke-linejoin="round"/>`),
  };
})();
