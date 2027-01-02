"use strict";
/* Fiche d'un aéroport, ouverte en touchant son nom sur la carte ou dans un trajet. */
const Terrain = (() => {
  let suivi_ = null, demande = 0;
  const regler = (a) => { suivi_ = a?.oaci || null; };
  const pays = (cc) => { if (!cc) return null; let n = cc; try { n = new Intl.DisplayNames(["fr"], { type: "region" }).of(cc); } catch {} return { cc, nom: n }; };

  /* Hauteur du soleil, à un degré près : elle choisit entre soleil et lune. */
  function jour(t, lat, lon) {
    const d = t / 86400 + 2440587.5 - 2451545, g = (357.529 + .98560028 * d) * RAD, q = 280.459 + .98564736 * d;
    const l = (q + 1.915 * Math.sin(g) + .02 * Math.sin(2 * g)) * RAD, e = 23.439 * RAD;
    const dec = Math.asin(Math.sin(e) * Math.sin(l)), ad = Math.atan2(Math.cos(e) * Math.sin(l), Math.cos(l));
    const h = ((18.697374558 + 24.06570982441908 * d) * 15 + lon) * RAD - ad;
    return Math.sin(lat * RAD) * Math.sin(dec) + Math.cos(lat * RAD) * Math.cos(dec) * Math.cos(h) > -.0145;
  }
  /* Un dessin par temps : soleil ou lune, nuage, et ce qui tombe. */
  function icone(m, deJour) {
    const codes = m.temps.join(" "), n = m.nuages.map(([c]) => c), couvert = n.includes("OVC") || n.includes("BKN") || n.includes("VV"), peu = n.includes("FEW") || n.includes("SCT");
    const orage = /TS/.test(codes), neige = /SN|SG|PL/.test(codes), pluie = /RA|DZ|GR|GS/.test(codes), brume = /FG|BR|HZ/.test(codes), nuage = couvert || peu || orage || neige || pluie;
    const astre = deJour ? '<circle class="soleil" cx="0" cy="0" r="6"/>' : '<path class="lune" d="M3 -6a6.5 6.5 0 1 0 4 9a5.5 5.5 0 0 1 -4 -9z"/>';
    let s = "";
    if (!nuage) s += `<g transform="translate(16 ${brume ? 11 : 16}) scale(1.35)">${astre}</g>`;
    else if (!(n.includes("OVC") || n.includes("VV"))) s += `<g transform="translate(21 9)">${astre}</g>`;
    if (nuage) s += '<path class="nuage" d="M9 22a5.5 5.5 0 0 1 .6-11A7.5 7.5 0 0 1 24 13a4.6 4.6 0 0 1-.5 9z"/>';
    if (orage) s += '<path class="eclair" d="M16 20l-4 6h3l-1 5 5-7h-3l2-4z"/>';
    else if (neige) s += '<path class="flocons" d="M11 25v.1M16 27v.1M21 25v.1M13 30v.1M19 30v.1"/>';
    else if (pluie) s += '<path class="gouttes" d="M11 24l-1.5 4M16.500 24l-1.500 4M22 24l-1.500 4"/>';
    else if (brume) s += '<path class="brume" d="M6 25h20M9 29h14"/>';
    return `<svg width="32" height="32" viewBox="0 0 32 32" aria-hidden="true">${s}</svg>`;
  }
  const heureA = (t, fuseau) => new Date(t * 1000).toLocaleTimeString("fr-FR", { hour: "2-digit", minute: "2-digit", timeZone: fuseau || "UTC" });

  function courbe(z, l, a) {
    if (l.length < 2) return;
    const L_ = 46, H = 118, ts = l.map((m) => m.temp), bas = Math.min(...ts), haut = Math.max(...ts), y = (v) => haut === bas ? 30 : 10 + (haut - v) / (haut - bas) * 42;
    const heures = l.map((m, i) => `<g transform="translate(${i * L_} 0)"><text x="${L_ / 2}" y="12">${i === l.length - 1 ? "Dernier" : heureA(Math.round(m.t / 3600) * 3600, a.fuseau).slice(0, 2) + " h"}</text>
      <g transform="translate(${L_ / 2 - 14} ${16 + y(m.temp)}) scale(.875)">${icone(m, jour(m.t, a.lat, a.lon))}</g><text class="temp" x="${L_ / 2}" y="${58 + y(m.temp)}">${m.temp}°</text></g>`).join("");
    const d = ajouter(z, "div", undefined, "temps-heures");
    d.innerHTML = `<svg viewBox="0 0 ${l.length * L_} ${H}" role="img" aria-label="Températures : ${l.map((m) => `${heureA(m.t, a.fuseau)}, ${m.temp} degrés`).join(" ; ")}">${heures}</svg>`;
  }

  function meteo(z, d, a) {
    z.replaceChildren();
    const m = d?.actuel;
    ajouter(z, "h3", "Météo");
    if (!m) { ajouter(z, "p", !d || d.panne ? "Le service météo ne répond pas pour l’instant." : "Cet aéroport ne publie pas de bulletin météo en ce moment.", "doux"); return; }
    const tete = ajouter(z, "div", undefined, "temps-tete");
    tete.innerHTML = icone(m, jour(m.t, a.lat, a.lon));
    const c = ciel(m), t = ajouter(tete, "div");
    ajouter(t, "strong", `${c[0].toUpperCase()}${c.slice(1)}${m.temp === null ? "" : `, ${nf(m.temp, " °C")}`}`);
    const min = Math.max(0, Math.round((Date.now() / 1000 - m.t) / 60));
    ajouter(t, "small", `Relevé de ${heureA(m.t, a.fuseau)}, il y a ${min < 60 ? `${min} min` : `${Math.floor(min / 60)} h ${min % 60} min`}`);
    courbe(z, d.heures, a);
    mesures(ajouter(z, "dl", undefined, "mesures"), [
      ["Vent", m.vent_kt === null ? "–" : m.vent_kt === 0 ? "Calme" : `${nf(m.vent_kt * 1.852)} km/h`], ["Rafales", m.rafales_kt ? nf(m.rafales_kt * 1.852, " km/h") : "–"],
      ["Vent de", m.vent_de === null || !m.vent_kt ? "–" : `${String(m.vent_de).padStart(3, "0")}°, ${ROSE[Math.round(m.vent_de / 45) % 8]}`],
      ["Visibilité", m.visibilite_m === null ? "–" : m.visibilite_m >= 9999 ? "10 km et plus" : m.visibilite_m >= 5000 ? nf(m.visibilite_m / 1000, " km") : nf(m.visibilite_m, " m")],
      ["Pression", nf(m.qnh, " hPa")], ["Point de rosée", nf(m.rosee, " °C")],
    ]);
    const b = ajouter(z, "details");
    ajouter(b, "summary", "Bulletins METAR et TAF");
    for (const x of d.bruts) ajouter(b, "p", "METAR " + x, "brut");
    if (d.taf) ajouter(b, "p", "TAF " + d.taf, "brut");
    ajouter(b, "p", "Le TAF est la prévision, en heure UTC. Source : MET Norway.", "doux");
  }

  function trafic(z, l) {
    z.replaceChildren();
    ajouter(z, "h3", "Autour, en ce moment");
    if (!l.length) { ajouter(z, "p", "Aucun avion capté au sol, en descente ou en montée à moins de 40 km.", "doux"); return; }
    const u = ajouter(z, "ul", undefined, "autour");
    for (const x of l) {
      const b = ajouter(ajouter(u, "li"), "button");
      b.type = "button";
      const n = ajouter(b, "b");
      n.innerHTML = Avions.drapeau(Avions.pays(x));
      ajouter(n, "span", x.indicatif || x.immat || x.hex.toUpperCase());
      ajouter(b, "small", [x.type, { sol: "au sol", descend: "descend", monte: "monte" }[x.sens], x.sens === "sol" ? "" : nf(x.altitude_ft, " ft"), nf(x.km, " km")].filter(Boolean).join(" · "));
      b.onclick = () => detail_(x.hex);
    }
    ajouter(z, "p", "D’après les avions reçus. Certains peuvent aller vers un aérodrome voisin.", "doux");
  }

  async function ouvrirFiche(oaci) {
    const moi = ++demande, d = $("detail");
    let r;
    try { r = await lireJSON("/api/terrain/" + encodeURIComponent(oaci)); } catch { return; }
    if (moi !== demande) return;
    const a = r.aeroport, p = pays(a.pays);
    d.innerHTML = '<div class="corps terrain"></div><button type="button" class="fermer" aria-label="Fermer" autofocus>✕</button>';
    const z = d.firstChild, ici = () => d.open && z.isConnected;
    ajouter(z, "h2", a.nom);
    const lieu = ajouter(z, "p", undefined, "ou");
    lieu.innerHTML = Avions.drapeau(p);
    ajouter(lieu, "span", [a.ville, p?.nom].filter(Boolean).join(", "));
    ajouter(z, "p", [a.oaci, a.iata, a.altitude_ft === null ? "" : `altitude ${nf(a.altitude_ft)} ft (${nf(a.altitude_ft * .3048)} m)`].filter(Boolean).join(" · "), "doux");
    const h = ajouter(z, "div", undefined, "heure-locale"), fort = ajouter(h, "strong"), det = ajouter(h, "span");
    const heure = () => {
      const t = new Date(), o = { timeZone: a.fuseau || "UTC" };
      fort.textContent = t.toLocaleTimeString("fr-FR", { ...o, hour: "2-digit", minute: "2-digit" });
      const utc = a.fuseau ? new Intl.DateTimeFormat("fr-FR", { ...o, timeZoneName: "shortOffset" }).formatToParts(t).find((x) => x.type === "timeZoneName")?.value.replace("−", "-") : "UTC";
      det.textContent = `${t.toLocaleDateString("fr-FR", { ...o, weekday: "long", day: "numeric", month: "long" }).replace(PREMIER, "1er ")} (${utc})`;
    };
    heure();
    const act = ajouter(z, "div", undefined, "actions"), bouton = (texte, f) => { const b = ajouter(act, "button", texte); b.type = "button"; b.onclick = () => { d.close(); f(); }; };
    bouton("Voir la carte", () => { ouvrir("carte"); cadree = false; suivi = false; carte.setView([a.lat, a.lon], 11.5, { animate: false }); });
    if (a.oaci === suivi_) bouton("Arrivées et départs captés", () => ouvrir("aeroport"));
    const liens = [];
    if (a.iata) for (const [n, c] of [["Tableau des arrivées", "arrivals"], ["Tableau des départs", "departures"]])
      liens.push(Object.assign(ajouter(act, "a", n), { href: `https://www.flightradar24.com/data/airports/${encodeURIComponent(a.iata.toLowerCase())}/${c}`, target: "_blank", rel: "noreferrer" }));
    if (a.iata) liens.push(ajouter(z, "p", "Les tableaux s’ouvrent sur Flightradar24.", "doux"));
    const zm = ajouter(z, "section"), zh = ajouter(z, "section", undefined, "vols"), zp = ajouter(z, "section", undefined, "ponctualite"), zt = ajouter(z, "section");
    ajouter(zm, "h3", "Météo"); ajouter(zm, "p", "Chargement…", "doux");
    trafic(zt, r.autour);
    zh.dataset.titre = zp.dataset.titre = "h3"; zh.hidden = zp.hidden = true;
    Ponctualite.poser(zp, a.oaci);
    const horaires = async () => { if (await Tableau.poser(zh, a.oaci)) for (const l of liens.splice(0)) l.remove(); };
    horaires();
    let tours = 0;
    d.querySelector(".fermer").onclick = () => d.close();
    d.onclick = (e) => { if (e.target === d) d.close(); };
    if (!d.open) d.showModal();
    d.scrollTop = 0;
    const suite = setInterval(async () => {
      if (!ici()) { clearInterval(suite); return; }
      heure();
      if (!document.hidden) try { const n = await lireJSON("/api/terrain/" + a.oaci); if (ici()) trafic(zt, n.autour); if (++tours % 4 === 0) horaires(); } catch {}
    }, 15000);
    let m = null;
    try { m = await lireJSON(`/api/terrain/${a.oaci}/meteo`); } catch {}
    if (ici()) meteo(zm, m, a);
  }
  /* Rend un nom d'aéroport cliquable ; sans code OACI, il reste du texte. */
  function lien(parent, oaci, remplir) {
    const ok = /^[A-Z]{4}$/.test(oaci || ""), e = ajouter(parent, ok ? "button" : "div", undefined, ok ? "escale" : undefined);
    if (ok) { e.type = "button"; e.onclick = () => ouvrirFiche(oaci); }
    remplir(e);
    if (ok) e.setAttribute("aria-label", `Aéroport ${e.textContent}`);
    return e;
  }
  return { ouvrir: ouvrirFiche, lien, regler };
})();
