"use strict";
/* Avions et compagnies favoris. La liste est sur la machine : elle est la même sur tous les appareils.
   Chaque passage capté par l'antenne est noté au Journal, sans notification. */
const Favoris = (() => {
  let liste = [], pret = false;
  const a_ = (genre, cle) => liste.some((f) => f.genre === genre && f.cle === cle);
  const est = (a) => a_("avion", a.hex) || a_("compagnie", Recherche.code(a));
  async function changer(genre, cle, nomF, oui) {
    const r = await fetch("/api/favoris", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ genre, cle, nom: nomF, oui }), signal: AbortSignal.timeout(8000) });
    if (!r.ok) throw new Error(r.status === 400 ? await r.text() : "non enregistré");
    liste = (await r.json()).favoris;
    dire();
  }
  /* Deux boutons : cet avion, et sa compagnie s'il fait un vol commercial. */
  function boutons(z, a, nomCompagnie) {
    if (!pret) { z.replaceChildren(); return; }
    const c = Recherche.code(a), l = [["avion", a.hex, a.immat || a.hex.toUpperCase(), "Cet avion"]];
    if (c) l.push(["compagnie", c, nomCompagnie || Recherche.nom(c) || c, nomCompagnie || Recherche.nom(c) || c]);
    const clef = JSON.stringify(l.map((x) => [...x, a_(x[0], x[1])]));
    if (z.dataset.clef === clef) return;
    z.dataset.clef = clef;
    z.replaceChildren(...l.map(([genre, cle, nomF, texte]) => {
      const oui = a_(genre, cle), b = document.createElement("button");
      b.type = "button";
      b.textContent = `${oui ? "♥\uFE0E" : "♡"} ${texte}`;
      b.setAttribute("aria-pressed", oui);
      b.setAttribute("aria-label", `${nomF} : ${oui ? "retirer des favoris" : "ajouter aux favoris"}`);
      b.onclick = () => {
        b.disabled = true;
        changer(genre, cle, nomF, !oui).then(() => { if (z.isConnected) boutons(z, a, nomCompagnie); })
          .catch((e) => { b.disabled = false; b.textContent = `Échec : ${e.message}`; });
      };
      return b;
    }));
  }
  function dire() {
    const z = $("j-favoris");
    z.hidden = !pret;
    $("j-favoris-titre").textContent = liste.length ? `Tes favoris (${liste.length})` : "Tes favoris";
    $("j-favoris-aide").textContent = liste.length ? "Chaque passage capté par ton antenne est noté ici. Touche un favori pour le retirer."
      : "Aucun pour l’instant. Sur la fiche d’un avion, touche le cœur de l’avion ou de sa compagnie : leurs passages seront notés ici.";
    $("j-favoris-liste").replaceChildren(...[...liste].sort((a, b) => a.genre.localeCompare(b.genre) || a.nom.localeCompare(b.nom)).map((f) => {
      const li = document.createElement("li"), b = ajouter(li, "button", `♥\uFE0E ${f.nom}`);
      b.type = "button";
      ajouter(b, "small", f.genre === "compagnie" ? "compagnie" : "avion");
      b.setAttribute("aria-label", `Retirer ${f.nom} des favoris`);
      b.onclick = () => { b.disabled = true; changer(f.genre, f.cle, f.nom, false).catch(() => { b.disabled = false; }); };
      return li;
    }));
    if (carte && (page === "carte" || page === "replay")) afficher();
  }
  async function charger() {
    try { liste = (await lireJSON("/api/favoris")).favoris; pret = true; dire(); } catch { pret = false; }
  }
  return { charger, boutons, est, dire };
})();
