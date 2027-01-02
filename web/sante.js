"use strict";
/* Santé de l'antenne, statistiques du trafic et mise à jour. */

/* Des colonnes : [étiquette dessous, valeur ou null, texte complet, signalée]. Une valeur absente laisse un vide. */
function colonnes(z, l, { format = nf, bas = 0, etiquettes = l.length } = {}) {
  z.replaceChildren();
  const vs = l.map(([, v]) => v).filter((v) => v !== null), max = Math.max(...vs, bas + 1e-9), pas = Math.ceil(l.length / etiquettes);
  const c = ajouter(z, "div", undefined, "colonnes"), dit = ajouter(z, "p", "", "lecture"), haut = vs.length ? l.reduce((m, x) => x[1] !== null && (m === null || x[1] > m[1]) ? x : m, null) : null;
  const dire = (x) => { dit.textContent = x ? `${x[2]} : ${x[1] === null ? "pas de mesure" : format(x[1])}${x[3] ? `, ${x[3]}` : ""}` : ""; };
  l.forEach((x, i) => {
    const b = ajouter(c, "button", undefined, x[3] ? "signalee" : undefined);
    b.type = "button";
    b.setAttribute("aria-label", `${x[2]} : ${x[1] === null ? "pas de mesure" : format(x[1])}${x[3] ? `, ${x[3]}` : ""}`);
    ajouter(b, "i").style.height = x[1] === null ? 0 : `${Math.max(2, (x[1] - bas) / (max - bas) * 100)}%`;
    ajouter(c, "small", i % pas === 0 ? x[0] : "").style.gridColumn = `${i + 1}`;
    b.style.gridColumn = `${i + 1}`;
    b.onclick = b.onpointerenter = () => dire(x);
  });
  dire(haut);
}
const duree_ = (s) => s < 90 ? `${Math.round(s)} s` : s < 5400 ? `${Math.round(s / 60)} min` : s < 172800 ? `${Math.floor(Math.round(s / 60) / 60)} h${Math.round(s / 60) % 60 ? ` ${Math.round(s / 60) % 60} min` : ""}` : `${Math.round(s / 86400)} jours`;

const Sante = (() => {
  let d = null, vue = "jours";
  const RAISONS = { coupee: "récepteur injoignable", figee: "données figées", muette: "aucun message reçu" };
  function dessiner() {
    for (const b of document.querySelectorAll("[data-sante]")) b.setAttribute("aria-pressed", b.dataset.sante === vue);
    const m = $("st-sante-mesure").value, parDate = new Map((d?.[vue] || []).map((x) => [vue === "jours" ? x.jour : x.t, x])), l = [];
    if (!parDate.size) { $("st-sante").replaceChildren(); return; }
    if (vue === "jours") {
      const j = new Date(); j.setHours(12, 0, 0, 0); j.setDate(j.getDate() - 29);
      for (let i = 0; i < 30; i++, j.setDate(j.getDate() + 1)) {
        const cle = `${j.getFullYear()}-${String(j.getMonth() + 1).padStart(2, "0")}-${String(j.getDate()).padStart(2, "0")}`, x = parDate.get(cle);
        l.push([String(j.getDate()), x?.[m] ?? null, j.toLocaleDateString("fr-FR", { weekday: "long", day: "numeric", month: "long" }), x?.coupe_s >= 60 ? `coupée ${duree_(x.coupe_s)}` : ""]);
      }
    } else {
      const fin = Math.floor(Date.now() / 3600000) * 3600;
      for (let t = fin - 47 * 3600; t <= fin; t += 3600) { const x = parDate.get(t); l.push([`${new Date(t * 1000).getHours()} h`, x?.[m] ?? null, `${jourDe(t)}, ${heureDe(t)}`, x?.coupe_s >= 60 ? `coupée ${duree_(x.coupe_s)}` : ""]); }
    }
    const signal = m === "signal";
    colonnes($("st-sante"), l, { format: signal ? (v) => nf(v, " dBFS", 1) : (v) => nf(v, " messages/s", 1), bas: signal ? Math.min(-30, ...l.map((x) => x[1] ?? 0)) - 1 : 0, etiquettes: innerWidth < 700 ? 6 : 12 });
  }
  async function ouvrir_() {
    try { d = await lireJSON("/api/sante"); } catch { d = null; }
    const e = $("st-sante-etat"), dire = (classe, t) => { e.className = classe; e.textContent = t; };
    if (!d) dire("att", "Mesures indisponibles.");
    else if (!d.depuis) dire("", "Les premières mesures arrivent dans quelques minutes.");
    else if (d.tendance === null) dire("", "Mesures en cours. Il faut environ neuf jours pour savoir si la réception baisse.");
    else if (d.tendance <= -30) dire("pan", `Réception en baisse de ${-d.tendance} % hier, à trafic égal. Vérifie l’antenne, son câble et ses connecteurs.`);
    else dire("ok", "Réception stable par rapport à tes habitudes.");
    const c = d?.coupures || [];
    $("st-sante-note").textContent = d?.depuis ? `${c.length ? `${c.length} coupure${c.length > 1 ? "s" : ""} d’au moins une minute en 30 jours, ${duree_(c.reduce((s, x) => s + x.fin - x.debut, 0))} au total. ` : "Aucune coupure d’au moins une minute en 30 jours. "}Mesuré depuis le ${new Date(d.depuis * 1000).toLocaleDateString("fr-FR", { day: "numeric", month: "long" }).replace(/^1 /, "1er ")}. Le signal est une moyenne : plus il est proche de 0, plus il est fort. Un jour vide : l’application ne mesurait pas.` : "";
    $("st-coupures").replaceChildren(...c.slice(0, 6).map((x) => { const li = document.createElement("li"); ajouter(li, "span", quand(x.debut)); ajouter(li, "span", duree_(x.fin - x.debut)); ajouter(li, "small", RAISONS[x.etat] || x.etat); return li; }));
    dessiner();
  }
  for (const b of document.querySelectorAll("[data-sante]")) b.onclick = () => { vue = b.dataset.sante; dessiner(); };
  $("st-sante-mesure").onchange = dessiner;
  return { ouvrir: ouvrir_ };
})();

const Statistiques = (() => {
  let genre = 0;
  async function afficher(z) {
    let d;
    try { d = await lireJSON("/api/statistiques"); } catch { z.replaceChildren(); ajouter(z, "p", "Statistiques indisponibles.", "vide"); return; }
    z.replaceChildren();
    const deux = ajouter(z, "div", undefined, "tableaux"), panneau = (titre, note) => { const s = ajouter(deux, "section", undefined, "panneau"); ajouter(s, "h2", titre); const g = ajouter(s, "div"); return [s, g, ajouter(s, "p", note, "doux")]; };
    const [s, g, note] = panneau("Heures de pointe", ""), choix = document.createElement("div");
    choix.className = "segments";
    s.insertBefore(choix, g);
    const heures = () => {
      const l = d.heures.map((x, h) => [`${h} h`, x[genre], `De ${h} h à ${h + 1} h`]), connus = l.filter((x) => x[1] !== null).sort((a, b) => b[1] - a[1]);
      [...choix.children].forEach((b, i) => b.setAttribute("aria-pressed", i === genre));
      if (connus.length) colonnes(g, l, { format: (v) => nf(v, " avions en moyenne"), etiquettes: 8 }); else g.replaceChildren();
      note.textContent = connus.length ? "Avions différents captés par heure, sur 30 jours au plus." : "Pas encore de mesure : le calcul part du replay et se remplit en quelques minutes.";
    };
    ["En semaine", "Le week-end"].forEach((t, i) => { const b = ajouter(choix, "button", t); b.type = "button"; b.onclick = () => { genre = i; heures(); }; });
    heures();
    const J = ["Lundi", "Mardi", "Mercredi", "Jeudi", "Vendredi", "Samedi", "Dimanche"], [, gj, nj] = panneau("Jours de la semaine", "");
    if (d.semaine.some((v) => v !== null)) { colonnes(gj, d.semaine.map((v, i) => [J[i].slice(0, 3), v, J[i]]), { format: (v) => nf(v, " avions en moyenne") }); nj.textContent = `Moyenne sur ${d.jours} jour${d.jours > 1 ? "s" : ""} complet${d.jours > 1 ? "s" : ""}.`; }
    else nj.textContent = "Il faut au moins un jour complet.";
    const nom = (m, o) => new Date(m + "-15T12:00").toLocaleDateString("fr-FR", o), [, gm, nm] = panneau("Mois par mois", "");
    if (d.mois.length) {
      colonnes(gm, d.mois.map((m) => [nom(m.mois, { month: "short" }), m.par_jour, nom(m.mois, { month: "long", year: "numeric" }), `${nf(m.avions)} avions différents en ${m.jours} jour${m.jours > 1 ? "s" : ""}`]), { format: (v) => nf(v, " avions par jour") });
      for (const b of gm.querySelectorAll(".signalee")) b.classList.remove("signalee");
      nm.textContent = "Avions par jour en moyenne. Un mois incomplet se compare quand même.";
    } else nm.textContent = "Les mois s’ajouteront avec le temps.";
    for (const [titre, l] of [["Compagnies", d.compagnies], ["Modèles", d.modeles]]) {
      if (!l.length) continue;
      const [x, gp, np] = panneau(titre, l[0][3] === null ? "Part des avions captés sur 30 jours. L’évolution s’affichera quand il y aura assez de jours à comparer." : "Part des avions captés sur 30 jours, et écart en points avec les 30 jours d’avant.");
      x.classList.add("parts"); np.before(gp);
      barres(gp, l.map(([n, , p, e]) => [n, p, `${nf(p, " %", 1)}${e === null ? "" : ` (${e > 0 ? "+" : e < 0 ? "−" : ""}${nf(Math.abs(e), "", 1)})`}`]));
    }
  }
  return { afficher };
})();

/* Mise à jour : la page demande, la machine n'installe que la dernière version officielle. */
const Maj = (() => {
  let minuterie, cible = null;
  const z = () => $("st-maj");
  const phrase = (texte, classe) => ajouter(z(), "p", texte, classe);
  function suivre() { clearTimeout(minuterie); minuterie = setTimeout(() => { if (page === "station") ouvrir_(); else suivre(); }, 4000); }
  async function ouvrir_(verifier) {
    clearTimeout(minuterie);
    let d;
    try { d = await lireJSON("/api/maj" + (verifier === true ? "?verifier" : "")); }
    catch {
      if (cible) { z().hidden = false; z().replaceChildren(); phrase("L’application redémarre…"); suivre(); } else z().hidden = true;
      return;
    }
    z().hidden = false;
    const e = d.etat, enCours = d.demandee || e?.etat === "en_cours";
    if (cible && !enCours && e?.etat === "reussie" && d.installee !== versionPage) { location.reload(); return; }
    // Le code en cours de saisie n'est pas effacé par un rafraîchissement.
    if (!enCours && z().contains(document.activeElement) && document.activeElement.tagName === "INPUT") return;
    z().replaceChildren();
    if (enCours) {
      cible = e?.version || cible || "?";
      phrase(`Mise à jour en cours${e?.etat === "en_cours" ? `, étape ${e.etape}` : ""}. Elle dure quelques minutes, tu peux fermer la page.`, "att");
      suivre();
      return;
    }
    if (e?.etat === "echec" && Date.now() / 1000 - e.fin < 7 * 86400) phrase(`La mise à jour du ${jourDe(e.fin)} a échoué : ${e.message}`, "pan");
    cible = null;
    if (!d.nouvelle) {
      const a = ajouter(z(), "div", undefined, "actions");
      const b = ajouter(a, "button", d.erreur ? "Réessayer" : "Chercher une mise à jour");
      b.type = "button"; b.onclick = () => { b.disabled = true; ouvrir_(true); };
      phrase(d.erreur ? "Impossible de vérifier s’il existe une nouvelle version." : "Tu as la dernière version.", d.erreur ? "att" : "ok");
      return;
    }
    phrase(`La version ${d.nouvelle.version} est disponible.`, "ok");
    const u = ajouter(z(), "ul");
    for (const n of d.nouvelle.nouveautes) ajouter(u, "li", n);
    const f = ajouter(z(), "form", undefined, "code-maj"), l = ajouter(f, "label", "Code à 6 chiffres"), i = ajouter(l, "input"), b = ajouter(f, "button", `Installer la ${d.nouvelle.version}`), err = ajouter(z(), "p", "", "pan");
    Object.assign(i, { type: "text", inputMode: "numeric", autocomplete: "off", maxLength: 6, required: true, pattern: "[0-9]{6}" });
    err.setAttribute("role", "alert");
    phrase("Le code s’affiche à la fin de l’installation. Pour le revoir, sur la machine : sudo radar-maj code. Tes réglages et ton carnet sont conservés.");
    f.onsubmit = async (ev) => {
      ev.preventDefault();
      b.disabled = true; err.textContent = "";
      try {
        const r = await fetch("/api/maj", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ code: i.value }) });
        if (!r.ok) throw new Error(r.status === 403 || r.status === 503 ? await r.text() : "Demande refusée.");
        cible = d.nouvelle.version;
        i.blur();
        ouvrir_();
      } catch (x) { err.textContent = x instanceof TypeError ? "L’application ne répond pas." : x.message; b.disabled = false; }
    };
  }
  return { ouvrir: ouvrir_ };
})();
