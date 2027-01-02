"use strict";
/* Le ciel de la maison : vigilance, pluie dans l'heure, satellites, et ce qu'on a des chances de voir à l'œil nu. */
const Ciel = (() => {
  const PAS_S = 300, NUIT = -6;
  const DIRECTIONS = { N: "nord", E: "est", S: "sud", W: "ouest" };
  const NOMS = [[/^ISS\b/, "Station spatiale internationale"], [/^(CSS|TIANHE)\b/, "Station chinoise Tiangong"], [/^HST\b/, "Télescope Hubble"], [/^STARLINK/, "Satellites Starlink"]];
  let donnees = null, lueA = 0, ouvert = null;

  /* Hauteur du soleil en degrés, à un degré près. */
  function soleil(t, lat, lon) {
    const d = t / 86400 + 2440587.5 - 2451545, g = (357.529 + .98560028 * d) * RAD, l = (280.459 + .98564736 * d + 1.915 * Math.sin(g) + .02 * Math.sin(2 * g)) * RAD, e = 23.439 * RAD;
    const dec = Math.asin(Math.sin(e) * Math.sin(l)), h = ((18.697374558 + 24.06570982441908 * d) * 15 + lon) * RAD - Math.atan2(Math.cos(e) * Math.sin(l), Math.cos(l));
    return Math.asin(Math.sin(lat * RAD) * Math.sin(dec) + Math.cos(lat * RAD) * Math.cos(dec) * Math.cos(h)) / RAD;
  }
  const vers = (cap) => ["au nord", "au nord-est", "à l’est", "au sud-est", "au sud", "au sud-ouest", "à l’ouest", "au nord-ouest"][Math.round(cap / 45) % 8];

  /* Ce qui cache l'avion : [0 rien, 1 par moments, 2 caché, pourquoi], ou null si les nuages ne sont pas connus. */
  function ecran(ft) {
    const m = donnees?.metar, n = donnees?.nuages;
    if (!m && !n) return null;
    let pire = [0, ""];
    const noter = (force, texte) => { if (force > pire[0]) pire = [force, texte]; };
    if (m) for (const [c, h] of m.nuages) if (ft > h + m.sol_ft) noter({ FEW: 0, SCT: 1 }[c] ?? 2, `une couche de nuages vers ${nf(Math.round((h + m.sol_ft) / 100) * 100)} ft`);
    if (n) {
      const part = (v, texte) => noter(v >= 80 ? 2 : v >= 40 ? 1 : 0, texte);
      if (!m && ft > 6500) part(n.bas, "les nuages bas");
      if (ft > 15000) part(n.moyens, "les nuages moyens");
      if (ft > 32000 && n.hauts >= 80) noter(1, "un voile de nuages élevés");
    }
    return pire;
  }
  /* Une phrase pour la fiche. Une estimation : rien ne mesure les nuages entre la maison et l'avion. */
  function voir(a) {
    const ici = centre, ft = a.corrigee ?? a.altitude_ft;
    if (page !== "carte" || !ici || a.au_sol || !a.position_recente || ft === null || a.km === null) return "";
    const nuages = ecran(ft);
    if (!nuages) return "";
    const h = ft * .0003048, loin = Math.hypot(a.km, h), angle = Math.atan2(h, a.km) / RAD;
    const taille = TypesAvion[a.type]?.envergure, max = Math.min(45, Math.max(6, (taille || 22) * .9)), debut = "À l’œil nu (estimation) : ";
    if (loin > max || angle < 5) return debut + (loin > max ? "trop loin." : "trop bas sur l’horizon.");
    const brume = donnees.metar?.visibilite_m;
    if (brume && brume < 5000 && loin * 1000 > brume) return `${debut}caché par la brume (visibilité ${nf(brume)} m à ${donnees.metar.lieu}).`;
    if (nuages[0] === 2) return `${debut}probablement caché par ${nuages[1]}.`;
    const dx = (a.lon - ici[1]) * Math.cos(ici[0] * RAD), dy = a.lat - ici[0], cap = (Math.atan2(dx, dy) / RAD + 360) % 360;
    const ou = angle > 75 ? "Regarde presque au-dessus de toi" : `Regarde ${vers(cap)}, à ${Math.round(angle)}° de hauteur`;
    const nuit = soleil(Date.now() / 1000, ...ici) < NUIT ? ". Il fait nuit, cherche ses feux" : "";
    return `${debut}${nuages[0] ? `visible par moments, malgré ${nuages[1]}` : "visible"}. ${ou}${nuit}.`;
  }

  function pluie(p) {
    const ecoule = (Date.now() / 1000 - p.a) / 60, pas = p.pas.map(([m, t], i) => ({ de: m - ecoule, a: (p.pas[i + 1]?.[0] ?? m + 10) - ecoule, t, force: /forte/i.test(t) ? 3 : /mod/i.test(t) ? 2 : /sec/i.test(t) ? 0 : 1 })).filter((x) => x.a > 0);
    const mouille = pas.find((x) => x.force), sec = pas.find((x) => !x.force), dans = (x) => `dans ${Math.max(1, Math.round(x.de / 5) * 5)} min`;
    if (!pas.length) return null;
    return [pas, !mouille ? "pas de pluie dans l’heure" : pas[0].force ? (sec ? `pluie, fin ${dans(sec)}` : "pluie pendant l’heure") : `pluie ${dans(mouille)}`];
  }
  const majuscule = (t) => t[0].toUpperCase() + t.slice(1);
  const direction = (c) => c ? [...c].map((x) => DIRECTIONS[x]).join("-") : "";

  function dessiner() {
    const z = $("chez"), d = donnees, p = d?.pluie && pluie(d.pluie), resume = [d?.vigilance && `vigilance ${d.vigilance.niveau}`, p?.[1]].filter(Boolean);
    z.hidden = !d || !(d.vigilance || p || d.satellites);
    if (z.hidden) return;
    z.querySelector("summary").textContent = `Chez toi${resume.length ? ` : ${resume.join(", ")}` : ""}`;
    const c = $("chez-corps");
    c.replaceChildren();
    if (d.vigilance) {
      ajouter(c, "h3", "Vigilance de ton département");
      const l = ajouter(c, "p", undefined, "vigilance");
      ajouter(l, "i", undefined, "v-" + d.vigilance.niveau);
      ajouter(l, "span", majuscule(d.vigilance.niveau) + (d.vigilance.risques.length ? ` : ${d.vigilance.risques.map(([n, k]) => n.toLowerCase() + (k === d.vigilance.niveau ? "" : ` (${k})`)).join(", ")}` : ", rien à signaler"));
    }
    if (p) {
      ajouter(c, "h3", "Pluie dans l’heure");
      ajouter(c, "p", majuscule(p[1]) + ".");
      if (p[0].some((x) => x.force)) {
        const f = ajouter(c, "div", undefined, "averse");
        f.setAttribute("aria-hidden", "true");
        for (const x of p[0]) { const i = ajouter(f, "i", undefined, "p" + x.force); i.style.flexGrow = x.a - Math.max(0, x.de); i.title = x.t; }
        const b = ajouter(c, "p", undefined, "averse-bouts"); ajouter(b, "small", "maintenant"); ajouter(b, "small", "dans 1 h");
      }
    }
    if (d.satellites) {
      ajouter(c, "h3", "Satellites visibles à l’œil nu");
      const l = d.satellites.filter((x) => x.fin > Date.now() / 1000);
      if (!l.some((x) => x.iss)) ajouter(c, "p", "Station spatiale (ISS) : aucun passage visible annoncé pour les prochains jours.");
      const u = ajouter(c, "ul", undefined, "passages");
      for (const x of l) {
        const li = ajouter(u, "li", undefined, x.iss ? "iss" : undefined), q = ajouter(li, "span");
        ajouter(li, "time", heureDe(x.debut));
        ajouter(q, "b", (NOMS.find(([r]) => r.test(x.nom))?.[1] || x.nom) + (x.autres ? ` et ${x.autres} autre${x.autres > 1 ? "s" : ""}` : ""));
        ajouter(q, "small", [minuit(x.debut) === minuit(Date.now() / 1000) ? "aujourd’hui" : jourDe(x.debut), x.direction && `vers ${/^[EW]/.test(x.direction) ? "l’" : "le "}${direction(x.direction)}`, x.hauteur !== null && `${nf(x.hauteur)}° de hauteur`, duree(x.fin - x.debut).replace(" ", "\u00a0"), x.nuages === null ? "" : x.nuages >= 80 ? "ciel couvert prévu" : x.nuages >= 40 ? "quelques nuages prévus" : "ciel dégagé prévu"].filter(Boolean).join(" · "));
        li.prepend(li.lastChild);
      }
      if (!l.length) ajouter(c, "p", "Aucun autre passage annoncé.");
    }
    ajouter(c, "p", `Lu dans ton Home Assistant. Sources : ${[(d.vigilance || p) && "Météo-France", d.satellites && "CelesTrak, calculé par Satellite Spotter"].filter(Boolean).join(" ; ")}.`, "doux");
  }
  const duree = (s) => s < 90 ? `${s} s` : `${Math.round(s / 60)} min`;

  async function suivre() {
    if (!document.hidden && page === "carte" && Date.now() / 1000 - lueA >= PAS_S) {
      lueA = Date.now() / 1000 - PAS_S + 60; // en cas d'échec, nouvel essai dans une minute
      try { donnees = await lireJSON("/api/ciel"); lueA = Date.now() / 1000; } catch { if (donnees) donnees.metar = donnees.nuages = null; }
      if (donnees && donnees.vigilance === null && !donnees.pluie && !donnees.satellites) lueA -= PAS_S - 60; // Home Assistant vient peut-être de démarrer
      Calques.eclairs(!!donnees?.foudre);
    }
    if (page === "carte") dessiner();
  }
  function demarrer() {
    $("chez").open = innerWidth >= 900;
    suivre();
    setInterval(suivre, 30000);
  }
  return { demarrer, voir };
})();
