"use strict";
/* Recherche d'un avion en vol, partout dans le monde, et filtres par modèle et par compagnie. */
const Recherche = (() => {
  let compagnies = {}, demande = 0, attente = 0, trouves = [], actif = -1;
  /* Un vol de compagnie : trois lettres puis un chiffre. « N123AB » ou « FGXYZ » n'en sont pas. */
  const code = (a) => /^[A-Z]{3}\d/.test(a.indicatif || "") ? a.indicatif.slice(0, 3) : null;
  const compagnie = (a) => compagnies[code(a)] || null;
  function correspond(a, q) {
    return [a.indicatif, a.immat, a.immat?.replace("-", ""), a.hex, a.type, a.modele, compagnie(a)].join(" ").toLowerCase().includes(q);
  }

  /* Les listes suivent le trafic reçu. Une liste ouverte n'est pas touchée : l'iPhone la refermerait. */
  function remplir(id, tout, valeur, libelle) {
    const s = $(id), choix = s.value;
    if (document.activeElement === s) return;
    const n = new Map();
    for (const a of tous) { const v = valeur(a); if (v && aPortee(a)) n.set(v, (n.get(v) || 0) + 1); }
    if (choix && !n.has(choix)) n.set(choix, 0);
    const l = [...n].map(([v, k]) => [v, `${libelle(v)} (${k})`]).sort((a, b) => a[1].localeCompare(b[1]));
    const clef = l.join("|");
    if (s.dataset.clef === clef) return;
    s.dataset.clef = clef;
    s.replaceChildren(new Option(tout, ""), ...l.map(([v, t]) => new Option(t, v)));
    s.value = choix;
  }
  function actualiserListes() {
    remplir("f-modele", "Tous", (a) => a.type, (v) => v);
    remplir("f-compagnie", "Toutes", code, (v) => compagnies[v] || v);
  }
  const garde = (a) => (!$("f-modele").value || a.type === $("f-modele").value) && (!$("f-compagnie").value || code(a) === $("f-compagnie").value);
  const actifs = () => !!$("f-modele").value + !!$("f-compagnie").value;
  function effacer() { $("f-modele").value = $("f-compagnie").value = ""; }

  function fermer() { trouves = []; actif = -1; $("trouves").hidden = true; $("recherche").setAttribute("aria-expanded", "false"); $("recherche").removeAttribute("aria-activedescendant"); }
  function prendre(a) {
    fermer();
    $("recherche").value = "";
    $("recherche").blur();
    // Un avion hors de la portée n'est pas encore dans la page : il y entre, puis le serveur continue de l'envoyer.
    if (!tous.some((x) => x.hex === a.hex)) { tous.push(a); ranger(); }
    choisir(a.hex);
  }
  function montrer(l, total, q) {
    const u = $("trouves");
    trouves = l;
    actif = -1;
    u.replaceChildren(...l.map((a, i) => {
      const li = document.createElement("li");
      li.id = "trouve-" + i;
      li.setAttribute("role", "option");
      li.innerHTML = Avions.drapeau(a.pays) + Avions.insigne(a);
      const t = ajouter(li, "span");
      ajouter(t, "b", nom(a));
      ajouter(t, "small", [a.type, compagnie(a) || (a.indicatif && a.immat)].filter(Boolean).join(" · ") || "Appareil inconnu");
      ajouter(li, "small", a.position_recente ? [altitude(a), nf(a.km, " km")].join(" · ") : "sans position");
      // Avant la perte de focus du champ, qui referme la liste.
      li.onpointerdown = (e) => e.preventDefault();
      li.onclick = () => prendre(a);
      return li;
    }));
    if (!l.length) ajouter(u, "li", `Aucun avion en vol ne correspond à « ${q} ».`, "vide");
    else if (total > l.length) ajouter(u, "li", `${nf(total)} avions correspondent. Précise ta recherche.`, "vide");
    u.hidden = false;
    $("recherche").setAttribute("aria-expanded", "true");
  }
  function preparer(a) { const x = { ...a, classe: Avions.classe(a), pays: Avions.pays(a) }; x.km = distance(x); x.corrigee = corriger(x); return x; }
  /* L'avion de ce code hex, s'il est reçu en ce moment. */
  async function parHex(hex) { const a = (await lireJSON("/api/recherche?q=" + encodeURIComponent(hex))).avions.find((x) => x.hex === hex); return a && preparer(a); }
  async function chercher() {
    const q = $("recherche").value.trim(), moi = ++demande;
    if (q.length < 2) { fermer(); return; }
    if (page === "replay") { const l = tous.filter((a) => correspond(a, q.toLowerCase())); montrer(l.slice(0, 12), l.length, q); return; }
    let d;
    try { d = await lireJSON("/api/recherche?q=" + encodeURIComponent(q)); } catch { return; }
    if (moi !== demande || document.activeElement !== $("recherche")) return;
    montrer(d.avions.map(preparer), d.total, q);
  }
  function demarrer() {
    const c = $("recherche");
    lireJSON("/api/compagnies").then((l) => { compagnies = l; Favoris.dire(); }).catch(() => {});
    c.oninput = () => { afficher(); clearTimeout(attente); attente = setTimeout(chercher, 250); };
    c.onfocus = () => { if (c.value.trim().length > 1) chercher(); };
    c.onblur = fermer;
    c.onkeydown = (e) => {
      if (e.key === "Escape") { if ($("trouves").hidden) { c.value = ""; afficher(); } fermer(); e.preventDefault(); }
      else if (e.key === "Enter" && trouves.length) { prendre(trouves[Math.max(0, actif)]); e.preventDefault(); }
      else if ((e.key === "ArrowDown" || e.key === "ArrowUp") && trouves.length) {
        actif = (actif + (e.key === "ArrowDown" ? 1 : -1) + trouves.length) % trouves.length;
        [...$("trouves").children].forEach((li, i) => li.setAttribute("aria-selected", i === actif));
        $("trouves").children[actif].scrollIntoView({ block: "nearest" });
        c.setAttribute("aria-activedescendant", "trouve-" + actif);
        e.preventDefault();
      }
    };
    $("f-modele").onchange = $("f-compagnie").onchange = afficher;
  }
  return { demarrer, parHex, actualiserListes, garde, actifs, effacer, correspond, code, nom: (c) => compagnies[c] || null };
})();
