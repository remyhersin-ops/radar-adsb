"use strict";
/* Tableau des vols d'un aéroport, lu par le radar dans Home Assistant. Sans tableau, rien ne s'affiche. */
const Tableau = (() => {
  const RETARD_S = 15 * 60;
  const SENS = { arrivee: "Arrivées", depart: "Départs" };
  const heure = (t, tz) => new Date(t * 1000).toLocaleTimeString("fr-FR", { hour: "2-digit", minute: "2-digit", timeZone: tz });
  const jour = (t, tz) => new Date(t * 1000).toLocaleDateString("fr-FR", { weekday: "long", day: "numeric", month: "long", timeZone: tz }).replace(PREMIER, "1er ");
  const duree = (s) => { const m = Math.round(s / 60); return m < 60 ? `${m} min` : `${Math.floor(m / 60)} h ${String(m % 60).padStart(2, "0")}`; };

  /* [texte, classe] de l'étiquette d'un vol. */
  function etat(v) {
    const t = v.reel || v.estime, retard = t && v.prevu ? t - v.prevu : 0;
    if (v.situation === "annule") return ["Annulé", "panne"];
    if (v.situation === "deroute") return ["Dérouté", "panne"];
    if (v.situation === "pose") return ["Atterri", "fini"];
    if (v.situation === "parti") return ["Décollé", "fini"];
    if (v.situation === "en_cours") return [`${v.sens === "depart" ? "Départ" : "Arrivée"} en cours`, "envol"];
    if (v.situation === "non_confirme") return [v.sens === "depart" ? "Départ non confirmé" : "Arrivée non confirmée", "fini"];
    if (retard >= RETARD_S) return [`${v.situation === "en_vol" ? "En vol, retard" : "Retard"} ${duree(retard)}`, "retard"];
    if (v.situation === "en_vol") return ["En vol", "envol"];
    return v.retard_origine ? ["Départ retardé", "retard"] : ["Prévu", "prevu"];
  }

  /* La fiche d'un vol annoncé, ouverte en touchant sa ligne. */
  async function ficheVolAnnonce(v, d) {
    const z = $("detail"), depart = v.sens === "depart", tz = d.fuseau || "UTC";
    z.innerHTML = '<div class="hero"></div><div class="corps vol"></div><button type="button" class="fermer" aria-label="Fermer" autofocus>✕</button>';
    const h = z.firstChild, c = z.children[1], a = { hex: v.hex || "", immat: v.immat, type: v.type }, t = ajouter(h, "div", undefined, "texte");
    h.insertAdjacentHTML("afterbegin", Avions.silhouette(Avions.classe(a), a.type));
    ajouter(t, "h2", v.numero || v.indicatif || "Vol");
    ajouter(t, "p", v.compagnie || "Compagnie inconnue");
    ajouter(t, "p", v.modele || v.type || "Avion pas encore connu", "modele");
    if (a.hex || a.immat) poserPhoto(h, { ...a, modele: v.modele }, () => h.isConnected);
    const tr = ajouter(c, "div", undefined, "trajet"), bout = (code, ville, oaci) => Terrain.lien(tr, oaci, (e) => { ajouter(e, "strong", code || "?"); ajouter(e, "span", ville || ""); });
    const ici = [d.ici.code, d.ici.ville, d.ici.oaci], la = [v.code, v.ville, v.escale];
    bout(...(depart ? ici : la)); ajouter(tr, "i"); bout(...(depart ? la : ici));
    const [texte, classe] = etat(v), s = ajouter(c, "p", undefined, "statut");
    ajouter(s, "em", texte, classe);
    const estime = v.estime && !v.reel && !["annule", "deroute"].includes(v.situation) ? `${depart ? "Départ" : "Arrivée"} estimé${depart ? "" : "e"} à ${heure(v.estime, tz)}` : v.capte ? `Capté par ton antenne à ${heure(v.capte, tz)}` : "";
    if (estime) ajouter(s, "span", estime);
    const dl = ajouter(c, "dl", undefined, "mesures"), note = ajouter(c, "p", undefined, "doux");
    const remplir = (tzLa) => {
      const moi = [v.prevu, v.estime, v.reel, tz], autre = [...(v.la_bas || [null, null, null]), tzLa || tz], [dep, arr] = depart ? [moi, autre] : [autre, moi];
      const jourIci = (q, zone) => q ? heure(q, zone) + (jour(q, zone) === jour(v.prevu || v.reel, tz) ? "" : ` (${new Date(q * 1000).toLocaleDateString("fr-FR", { day: "numeric", month: "short", timeZone: zone })})`) : "–";
      const vol = dep[2] && arr[2] ? [duree(arr[2] - dep[2]), "Temps de vol"] : dep[0] && arr[0] ? [duree(arr[0] - dep[0]), "Durée prévue"] : ["–", "Temps de vol"];
      mesures(dl, [["Départ prévu", jourIci(dep[0], dep[3])], ["Départ réel", jourIci(dep[2], dep[3])], [vol[1], vol[0]],
        ["Arrivée prévue", jourIci(arr[0], arr[3])], ["Arrivée réelle", jourIci(arr[2], arr[3])], ...(!arr[2] && arr[1] ? [["Arrivée estimée", jourIci(arr[1], arr[3])]] : []),
        ["Indicatif radio", v.indicatif || "–"], ["Immatriculation", v.immat || "–"], ["Type", v.type || "–"],
        ...(v.terminal ? [["Terminal", v.terminal]] : []), ...(v.porte ? [["Porte", v.porte]] : [])]);
      note.textContent = `${tzLa ? "Heures locales de chaque aéroport." : `Toutes les heures sont celles de ${d.ici.ville}.`} Un tiret : pas encore annoncé. Données Flightradar24, lues dans ton Home Assistant.`;
    };
    remplir();
    if (v.hex) {
      const act = ajouter(c, "div", undefined, "actions"), bouton = (nom, f) => { const b = ajouter(act, "button", nom); b.type = "button"; b.onclick = () => f(b); };
      if (v.direct) bouton("Voir sur la carte", async (b) => { b.disabled = true; if (!await voirSurCarte(v.hex)) b.textContent = "N’est plus reçu"; });
      bouton("Fiche de l’avion", () => detail_(v.hex));
    }
    z.querySelector(".fermer").onclick = () => z.close();
    z.onclick = (e) => { if (e.target === z) z.close(); };
    if (!z.open) z.showModal();
    z.scrollTop = 0;
    if (/^[A-Z]{4}$/.test(v.escale || "")) try { const r = await lireJSON("/api/terrain/" + v.escale); if (r.aeroport.fuseau) remplir(r.aeroport.fuseau); } catch {}
  }

  function ligne(v, d) {
    const tz = d.fuseau || "UTC", li = document.createElement("li"), b = ajouter(li, "button", undefined, "ligne");
    if (v.hors) b.classList.add("hors");
    const t = v.reel || v.estime || v.prevu, h = ajouter(b, "time", heure(t, tz));
    if (v.prevu && Math.abs(t - v.prevu) >= 300) { const s = ajouter(h, "s", heure(v.prevu, tz)); s.title = "Heure prévue"; }
    const c = ajouter(b, "span");
    ajouter(c, "small", v.ville || v.code || (v.sens === "depart" ? "Destination inconnue" : "Provenance inconnue"), "ville");
    ajouter(c, "small", [v.numero || v.indicatif || (v.capte ? "Sans indicatif" : ""), v.compagnie].filter(Boolean).join(" · "), "vol");
    ajouter(c, "small", [v.type, v.immat].filter(Boolean).join(" · "));
    if (v.retard_origine) ajouter(c, "small", `${duree(v.retard_origine * 60)} de retard au départ`);
    if (v.decolle && v.sens === "arrivee") ajouter(c, "small", `Décollé à ${heure(v.decolle, tz)}`);
    if (v.capte) ajouter(c, "small", v.direct && Date.now() / 1000 - v.capte < 90 ? "✓ Capté en ce moment" : `✓ Capté à ${heure(v.capte, tz)}`, "capte");
    const [texte, classe] = etat(v);
    ajouter(b, "em", texte, classe);
    b.type = "button";
    if (v.direct) ajouter(c, "small", "Avion reçu en direct", "direct");
    // Un avion seulement capté n'a pas d'horaire : sa fiche d'avion en dit plus.
    b.onclick = () => "hors" in v ? detail_(v.hex) : ficheVolAnnonce(v, d);
    return li;
  }

  function dessiner(z, d) {
    const tz = d.fuseau || "UTC", choix = z._choix ||= { sens: "arrivee", ecart: 0, touche: 0 };
    if (!d[choix.sens]) choix.sens = Object.keys(SENS).find((s) => d[s]);
    const s = d[choix.sens];
    z.replaceChildren();
    ajouter(z, z.dataset.titre || "h2", "Tableau des vols");
    const g = ajouter(z, "div", undefined, "segments");
    g.setAttribute("role", "group"); g.setAttribute("aria-label", "Sens");
    for (const [cle, nom] of Object.entries(SENS)) if (d[cle]) {
      const b = ajouter(g, "button", `${nom} (${d[cle].vols.length})`);
      b.type = "button"; b.dataset.sens = cle; b.setAttribute("aria-pressed", cle === choix.sens);
      b.onclick = () => { choix.sens = cle; choix.ecart = 0; dessiner(z, d); z.querySelector(`[data-sens="${cle}"]`).focus(); };
    }
    const t = Date.now() / 1000, u = document.createElement("ul"), repere = document.createElement("li"), bm = ajouter(repere, "button");
    ajouter(z, "p", d.depuis ? "Remonte pour les 2 derniers jours, descends pour la suite." : "Remonte pour les vols passés, descends pour la suite.", "note");
    z.append(u);
    u.className = "fil"; u.tabIndex = 0; u.setAttribute("aria-label", SENS[choix.sens]);
    repere.className = "maintenant"; bm.type = "button"; bm.title = "Revenir à maintenant";
    ajouter(bm, "span", `Maintenant, ${heure(t, tz)}`);
    if (d.depuis > t - 2 * 86400) ajouter(u, "li", `Vols annoncés suivis depuis le ${jour(d.depuis, tz)} à ${heure(d.depuis, tz)}. Avant, seuls ceux captés par ton antenne sont connus.`, "debut");
    let avant, place = false;
    for (const v of s.vols) {
      const q = v.reel || v.estime || v.prevu, j = jour(q, tz);
      if (!place && q > t) place = u.append(repere) || true;
      if (j !== avant) ajouter(u, "li", j === jour(t, tz) ? "Aujourd’hui" : j, "jour");
      avant = j;
      u.append(ligne(v, d));
    }
    if (!place) u.append(repere);
    if (!s.vols.length) vide(u, "Aucun vol annoncé pour l’instant.");
    // La liste s'ouvre sur maintenant, avec le dernier vol passé juste au-dessus. Le repère étant collant, on mesure son voisin.
    const ici = () => { const p = repere.previousElementSibling; return p ? p.offsetTop : 0; };
    bm.onclick = () => u.scrollTo({ top: ici(), behavior: matchMedia("(prefers-reduced-motion: reduce)").matches ? "auto" : "smooth" });
    u.scrollTop = ici() + (choix.ecart || 0);
    u.onscroll = () => { choix.ecart = u.scrollTop - ici(); choix.touche = Date.now(); };
    if (s.vols.some((v) => v.hors)) ajouter(z, "p", "En violet : capté par ton antenne, mais absent du tableau.", "note hors");
    const note = [d.etat === "panne" ? `${d.erreur}.` : "", s.a ? `${s.ancien || d.etat === "panne" ? "Dernier relevé, peut-être dépassé" : "Relevé"} : ${jourDe(s.a) === jourDe(Date.now() / 1000) ? "" : jourDe(s.a) + " "}${heureDe(s.a)}.` : "", "Données Flightradar24, lues dans ton Home Assistant."];
    ajouter(z, "p", note.filter(Boolean).join(" "), s.ancien || d.etat === "panne" ? "note alerte" : "note");
  }

  /* Remplit la zone et renvoie vrai si un tableau existe pour cet aéroport. */
  async function poser(z, oaci) {
    let d;
    try { d = await lireJSON(`/api/terrain/${encodeURIComponent(oaci)}/tableau`); } catch { return !z.hidden; }
    const utile = !!(d.arrivee || d.depart), panne = d.etat === "panne";
    z.hidden = !utile && !(panne && z.dataset.panne);
    // Redessiner arrêterait la liste sous le doigt : ce relevé attendra le suivant.
    if (utile && Date.now() - (z._choix?.touche || 0) < 4000 && z.querySelector(".fil")) return true;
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

/* Ponctualité d'un aéroport, comptée par le radar à partir des tableaux. */
const Ponctualite = (() => {
  const SENS = { arrivee: "Arrivées", depart: "Départs" };
  const minutes = (m) => m === null ? "–" : m < 60 ? `${m} min` : `${Math.floor(m / 60)} h ${String(m % 60).padStart(2, "0")}`;
  function lignes(z, titre, l) {
    if (!l.length) return;
    ajouter(z, "h3", titre);
    for (const x of l) {
      const d = ajouter(z, "div", undefined, "exact");
      ajouter(d, "b", x.nom); ajouter(d, "strong", x.vols ? nf(x.a_l_heure, " %") : "–");
      ajouter(ajouter(d, "span", undefined, "jauge"), "i").style.width = `${x.a_l_heure ?? 0}%`;
      ajouter(d, "small", [x.vols && `Retard moyen ${minutes(x.retard_min)}`, `${nf(x.vols + x.annules + x.deroutes)} vols`, x.annules && `${nf(x.annules)} annulé${x.annules > 1 ? "s" : ""}`].filter(Boolean).join(", "));
    }
  }
  function dessiner(z, d) {
    const choix = z._choix ||= { sens: "arrivee" }, s = d[choix.sens], titre = z.dataset.titre || "h2";
    z.replaceChildren();
    const h = ajouter(z, titre, "Ponctualité ");
    ajouter(h, "span", `depuis le ${new Date(d.depuis * 1000).toLocaleDateString("fr-FR", { day: "numeric", month: "long" }).replace(PREMIER, "1er ")}`);
    const g = ajouter(z, "div", undefined, "segments");
    g.setAttribute("role", "group"); g.setAttribute("aria-label", "Sens de la ponctualité");
    for (const [cle, nom] of Object.entries(SENS)) {
      const b = ajouter(g, "button", nom);
      b.type = "button"; b.dataset.sens = cle; b.setAttribute("aria-pressed", cle === choix.sens);
      b.onclick = () => { choix.sens = cle; dessiner(z, d); z.querySelector(`[data-sens="${cle}"]`).focus(); };
    }
    mesures(ajouter(z, "dl", undefined, "mesures"), [["À l’heure", s.vols ? nf(s.a_l_heure, " %") : "–"], ["Retard moyen", minutes(s.retard_min)], ["Annulés", nf(s.annules)], ["Vols terminés", nf(s.vols)]]);
    lignes(z, "Par compagnie", s.compagnies);
    lignes(z, s === d.depart ? "Par destination" : "Par provenance", s.villes);
    if (!s.compagnies.length && !s.villes.length) ajouter(z, "p", "Le détail par compagnie et par ville arrive après 5 vols.", "doux");
    ajouter(z, "p", `À l’heure : moins de ${d.a_l_heure} minutes de retard ${s === d.depart ? "au décollage" : "à l’atterrissage"}. Une avance compte pour zéro. Compté par le radar sur ${d.jours} jours au plus, avec les données Flightradar24 de ton Home Assistant.`, "doux");
  }
  async function poser(z, oaci) {
    let d;
    try { d = await lireJSON(`/api/terrain/${encodeURIComponent(oaci)}/ponctualite`); } catch { return; }
    z.hidden = !d.depuis;
    if (d.depuis) dessiner(z, d);
  }
  return { poser };
})();
