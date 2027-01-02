"use strict";
/* Tableau des vols d'un aéroport, lu par le radar dans Home Assistant. Sans tableau, rien ne s'affiche. */
const Tableau = (() => {
  const COURT = 8, RETARD_S = 15 * 60;
  const SENS = { arrivee: "Arrivées", depart: "Départs" };
  const heure = (t, tz) => new Date(t * 1000).toLocaleTimeString("fr-FR", { hour: "2-digit", minute: "2-digit", timeZone: tz });
  const jour = (t, tz) => new Date(t * 1000).toLocaleDateString("fr-FR", { weekday: "long", day: "numeric", month: "long", timeZone: tz });
  const duree = (s) => { const m = Math.round(s / 60); return m < 60 ? `${m} min` : `${Math.floor(m / 60)} h ${String(m % 60).padStart(2, "0")}`; };

  /* [texte, classe] de l'étiquette d'un vol. */
  function etat(v) {
    const t = v.reel || v.estime, retard = t && v.prevu ? t - v.prevu : 0;
    if (v.situation === "annule") return ["Annulé", "panne"];
    if (v.situation === "deroute") return ["Dérouté", "panne"];
    if (v.situation === "pose") return ["Atterri", "fini"];
    if (v.situation === "parti") return ["Parti", "fini"];
    if (retard >= RETARD_S) return [`${v.situation === "en_vol" ? "En vol, retard" : "Retard"} ${duree(retard)}`, "retard"];
    if (v.situation === "en_vol") return ["En vol", "envol"];
    return v.retard_origine ? ["Départ retardé", "retard"] : ["Prévu", "prevu"];
  }

  function ligne(v, tz) {
    const li = document.createElement("li"), b = ajouter(li, v.hex ? "button" : "div", undefined, "ligne");
    const t = v.reel || v.estime || v.prevu, h = ajouter(b, "time", heure(t, tz));
    if (v.prevu && Math.abs(t - v.prevu) >= 300) { const s = ajouter(h, "s", heure(v.prevu, tz)); s.title = "Heure prévue"; }
    const c = ajouter(b, "span");
    ajouter(c, "small", v.ville || v.code || "Ville inconnue", "ville");
    ajouter(c, "small", [v.numero || v.indicatif, v.compagnie].filter(Boolean).join(" · "));
    ajouter(c, "small", [v.type, v.immat].filter(Boolean).join(" · "));
    if (v.retard_origine) ajouter(c, "small", `${duree(v.retard_origine * 60)} de retard au départ`);
    const [texte, classe] = etat(v);
    ajouter(b, "em", texte, classe);
    if (v.hex) {
      b.type = "button";
      ajouter(c, "small", "Voir l’avion en direct", "direct");
      b.onclick = () => detail_(v.hex);
    }
    return li;
  }

  function dessiner(z, d) {
    const tz = d.fuseau || "UTC", choix = z._choix ||= { sens: "arrivee", tout: false };
    if (!d[choix.sens]) choix.sens = Object.keys(SENS).find((s) => d[s]);
    const s = d[choix.sens];
    z.replaceChildren();
    ajouter(z, z.dataset.titre || "h2", "Tableau des vols");
    const g = ajouter(z, "div", undefined, "segments");
    g.setAttribute("role", "group"); g.setAttribute("aria-label", "Sens");
    for (const [cle, nom] of Object.entries(SENS)) if (d[cle]) {
      const b = ajouter(g, "button", `${nom} (${d[cle].vols.length})`);
      b.type = "button"; b.dataset.sens = cle; b.setAttribute("aria-pressed", cle === choix.sens);
      b.onclick = () => { choix.sens = cle; choix.tout = false; dessiner(z, d); z.querySelector(`[data-sens="${cle}"]`).focus(); };
    }
    const u = ajouter(z, "ul"), vols = choix.tout ? s.vols : s.vols.slice(0, COURT);
    let avant = jour(Date.now() / 1000, tz);
    for (const v of vols) {
      const j = jour(v.prevu || v.estime || v.reel, tz);
      if (j !== avant) ajouter(u, "li", j, "jour");
      avant = j;
      u.append(ligne(v, tz));
    }
    if (!s.vols.length) vide(u, "Aucun vol annoncé pour l’instant.");
    if (s.vols.length > COURT) {
      const b = ajouter(z, "button", choix.tout ? "Réduire" : `Voir les ${s.vols.length} vols`, "suite");
      b.type = "button";
      b.onclick = () => { choix.tout = !choix.tout; dessiner(z, d); z.querySelector(".suite").focus(); };
    }
    const note = [d.etat === "panne" ? `${d.erreur}.` : "", s.a ? `${s.ancien || d.etat === "panne" ? "Dernier relevé, peut-être dépassé" : "Relevé"} : ${jourDe(s.a) === jourDe(Date.now() / 1000) ? "" : jourDe(s.a) + " "}${heureDe(s.a)}.` : "", "Données Flightradar24, lues dans ton Home Assistant."];
    ajouter(z, "p", note.filter(Boolean).join(" "), s.ancien || d.etat === "panne" ? "note alerte" : "note");
  }

  /* Remplit la zone et renvoie vrai si un tableau existe pour cet aéroport. */
  async function poser(z, oaci) {
    let d;
    try { d = await lireJSON(`/api/terrain/${encodeURIComponent(oaci)}/tableau`); } catch { return !z.hidden; }
    const utile = !!(d.arrivee || d.depart), panne = d.etat === "panne";
    z.hidden = !utile && !(panne && z.dataset.panne);
    if (utile) dessiner(z, d);
    else if (!z.hidden) {
      z.replaceChildren();
      ajouter(z, "h2", "Tableau des vols");
      ajouter(z, "p", `${d.erreur}. ${/jeton/.test(d.erreur) ? "Sur la VM, relance : sudo radar-homeassistant configurer" : "Nouvel essai automatique toutes les 5 minutes."}`, "note alerte");
    }
    return utile;
  }
  return { poser };
})();
