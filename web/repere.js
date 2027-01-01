"use strict";
/* « Autour de moi » ou « Autour de la maison » : d'où partent les distances, les cercles et la portée.
   La position reste dans cet appareil : elle n'est jamais envoyée au serveur. */
const Repere = (() => {
  let moi = false, manuel = null, adresseSure = null, veille = null, pose = false, souci = null, precision = null;
  const lire = (k) => { try { return localStorage.getItem(k); } catch { return null; } };
  const garder = (k, v) => { try { v === null ? localStorage.removeItem(k) : localStorage.setItem(k, v); } catch {} };

  /* Un nouveau point de départ : tout ce qui dépend des distances est refait. */
  function partirDe(point, recadrer) {
    centre = point;
    if (centre && (recadrer || (cadree && !suivi))) cadrer(portee);
    else dessinerCercles();
    ranger();
    if (page === "carte" || page === "replay") afficher();
    if (recadrer) actualiser(true);
  }
  function arreter() {
    if (veille !== null) navigator.geolocation.clearWatch(veille);
    veille = null;
  }
  function ecouter() {
    arreter();
    if (!moi || manuel) return;
    if (!isSecureContext || !navigator.geolocation) { souci = "adresse"; return; }
    veille = navigator.geolocation.watchPosition((p) => {
      const ici = [p.coords.latitude, p.coords.longitude], premier = centre === maison;
      souci = null;
      precision = p.coords.accuracy;
      // En dessous de 100 m, rien ne change à l'écran.
      if (premier || carte.distance(centre, ici) > 100) partirDe(ici, premier);
      dire();
    }, (e) => {
      souci = e.code === e.PERMISSION_DENIED ? "refus" : "absente";
      // Un trou de réception garde la dernière position ; un refus ramène à la maison.
      if (souci === "refus" && centre !== maison) partirDe(maison, true);
      dire();
    }, { enableHighAccuracy: false, maximumAge: 30000, timeout: 20000 });
  }
  function choisir(oui) {
    moi = oui; pose = false; souci = null; precision = null;
    garder("repere", oui ? "moi" : null);
    partirDe(oui && manuel ? manuel : maison, true);
    ecouter();
    dire();
  }
  function placer(oui) { pose = oui; dire(); }
  function oublier() { manuel = null; garder("position", null); choisir(true); }

  function dire() {
    for (const b of document.querySelectorAll("[data-repere]")) b.setAttribute("aria-pressed", (b.dataset.repere === "moi") === moi);
    document.body.classList.toggle("pose", pose);
    const z = $("lieu"), boutons = [], attente = centre === maison && maison ? " En attendant, les distances partent de la maison." : "";
    let texte;
    z.hidden = !moi;
    if (!moi) return;
    const main = ["Placer à la main", () => placer(true)];
    if (pose) { texte = "Touche la carte à l’endroit où tu es."; boutons.push(["Annuler", () => placer(false)]); }
    else if (manuel) { texte = "Position placée à la main."; boutons.push(["Déplacer", () => placer(true)], ["Position de l’appareil", oublier]); }
    else if (souci === "adresse") {
      texte = "Cette adresse ne permet pas de lire la position de l’appareil." + attente;
      if (adresseSure && !isSecureContext) boutons.push(["Adresse sécurisée", adresseSure]);
      boutons.push(main);
    }
    else if (souci === "refus") { texte = "La position est refusée à cette page. Autorise-la dans les réglages de l’appareil, ou essaie dans Safari." + attente; boutons.push(["Réessayer", () => choisir(true)], main); }
    else if (souci) { texte = centre === maison ? "Position introuvable pour le moment." + attente : "Position perdue, la dernière connue est gardée."; boutons.push(main); }
    else if (centre === maison) { texte = "Recherche de ta position…"; boutons.push(main); }
    else { texte = `Position de l’appareil${precision > 1000 ? `, à ${nf(precision / 1000, " km")} près` : ""}.`; boutons.push(main); }
    // Rien n'est refait si le message n'a pas changé : le lecteur d'écran ne le relit pas.
    const clef = texte + boutons.map(([n]) => n);
    if (z.dataset.clef === clef) return;
    z.dataset.clef = clef;
    z.firstElementChild.textContent = texte;
    z.lastElementChild.replaceChildren();
    for (const [n, f] of boutons) {
      const b = ajouter(z.lastElementChild, typeof f === "string" ? "a" : "button", n);
      if (typeof f === "string") b.href = f; else { b.type = "button"; b.onclick = f; }
    }
  }

  function demarrer(adresse) {
    adresseSure = adresse || null;
    const p = (lire("position") || "").split(",").map(Number);
    if (p.length === 2 && p.every(Number.isFinite) && Math.abs(p[0]) <= 90 && Math.abs(p[1]) <= 180) manuel = p;
    for (const b of document.querySelectorAll("[data-repere]")) b.onclick = () => choisir(b.dataset.repere === "moi");
    carte.on("click", (e) => {
      if (!pose) return;
      const { lat, lng } = e.latlng.wrap();
      manuel = [lat, lng];
      garder("position", manuel.map((v) => v.toFixed(4)).join());
      choisir(true);
    });
    // iOS coupe le suivi quand la page passe en arrière-plan : on le relance au retour.
    document.addEventListener("visibilitychange", () => { if (!document.hidden) { ecouter(); dire(); } });
    if (lire("repere") === "moi") choisir(true);
  }
  return { demarrer };
})();
