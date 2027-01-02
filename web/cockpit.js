"use strict";
/* Cockpit plein écran : instruments et navigation de l'avion choisi, animés entre deux relevés. */
const Cockpit = (() => {
  const PORTEES_NM = [5, 10, 20, 40, 80];
  const ALTITUDE_VOISINS = 9900;
  let ouvert = false, a = null, vue = null, image = 0, avant = 0, nav = 0, portee = 20, rendre = null, vuA = 0;
  try { const p = +localStorage.getItem("cockpit-portee"); if (PORTEES_NM.includes(p)) portee = p; } catch {}

  const ecoule = () => page === "replay" ? 0 : Math.min(15, (performance.now() - recuA) / 1000);
  /* L'avion à cet instant : sa position et son altitude avancent depuis le dernier relevé. */
  function maintenant() {
    const s = ecoule(), b = { ...a };
    if (page !== "replay" && a.position_recente) [b.lat, b.lon] = avancer(a, Math.min(15, a.position_age_s + s));
    b.brute = a.altitude_ft === null ? null : a.altitude_ft + (a.vario_ft_min ?? 0) / 60 * s;
    b.decalage = a.altitude_ft === null ? 0 : lue(a) - a.altitude_ft;
    return b;
  }
  /* Chaque aiguille rejoint sa valeur en douceur. */
  function adoucir(b, dt) {
    const k = calme.matches || !vue || vue.hex !== b.hex ? 1 : 1 - Math.exp(-dt / .5);
    const v = { hex: b.hex };
    const vers = (cle, cible, saut) => {
      const de = vue?.[cle];
      v[cle] = cible === null || cible === undefined ? cible : de === null || de === undefined || Math.abs(cible - de) > saut ? cible : de + (cible - de) * k;
    };
    const tourner = (cle, cible) => {
      const de = vue?.[cle];
      v[cle] = cible === null || cible === undefined ? cible : de === null || de === undefined ? cible : (de + Instruments.ecart(cible, de) * k + 360) % 360;
    };
    vers("vitesse_kt", b.vitesse_kt, 150); vers("ias", b.tech.ias, 150); vers("altitude_ft", b.brute, 2000); vers("decalage", b.decalage, 2000);
    vers("vario_ft_min", b.vario_ft_min, 9000); vers("roll", b.tech.roll, 90); vers("track_rate", b.tech.track_rate, 20);
    tourner("cap", b.cap); tourner("true_heading", b.tech.true_heading); tourner("mag_heading", b.tech.mag_heading);
    vue = v;
    const tech = { ...b.tech };
    for (const c of ["ias", "roll", "track_rate", "true_heading", "mag_heading"]) if (v[c] !== undefined) tech[c] = v[c];
    return { ...b, tech, vitesse_kt: v.vitesse_kt, altitude_ft: v.altitude_ft, vario_ft_min: v.vario_ft_min, cap: v.cap };
  }
  function voisins(b) {
    const s = ecoule();
    return tous.filter((x) => x.hex !== b.hex && x.position_recente && !x.au_sol && (x.altitude_ft === null || b.altitude_ft === null || Math.abs(x.altitude_ft - b.altitude_ft) <= ALTITUDE_VOISINS))
      .map((x) => { const [lat, lon] = page === "replay" ? [x.lat, x.lon] : avancer(x, Math.min(15, x.position_age_s + s)); return { ...x, lat, lon }; });
  }
  function peindre(t) {
    const trouve = tous.find((x) => x.hex === choisi);
    if (trouve) { a = trouve; vuA = t; }
    if (!a) return;
    const perdu = !trouve, b = adoucir(maintenant(), (t - avant) / 1000);
    $("cockpit").classList.toggle("perdu", perdu);
    if (perdu && vuA) { textes(perdu, null); return; }
    // L'écran de vol lit l'altitude corrigée ; l'approche part de l'altitude brute.
    $("k-vol").innerHTML = Instruments.dessiner({ ...b, affichee: b.altitude_ft === null ? null : b.altitude_ft + (vue.decalage ?? 0) }, "k");
    if (t - nav > 90) {
      nav = t;
      const z = $("k-nav"), haut = Math.round(Math.max(268, Math.min(350, 360 * z.clientHeight / (z.clientWidth || 1)))), sillage = page === "replay" ? [...(a.sillage || [])].reverse() : Trace.points(a.hex);
      $("k-nav").innerHTML = Navigation.dessiner(b, { voisins: voisins(b), chemin: sillage, portee, haut });
      textes(perdu, Approche.calculer(b));
    }
  }
  function ecrire(id, texte) { if ($(id).textContent !== texte) $(id).textContent = texte; }
  function textes(perdu, ap) {
    ecrire("k-nom", nom(a));
    ecrire("k-detail", [a.modele || a.type, page === "replay" ? "replay" : perdu ? null : a.vu_s < 2 ? null : `relevé ${duree(a.vu_s)}`].filter(Boolean).join(" · "));
    const notes = [];
    if (a.tech.roll === undefined) notes.push("inclinaison non transmise");
    if (!a.tech.nav_modes) notes.push("modes non transmis");
    ecrire("k-note", perdu ? `Signal perdu. Dernières valeurs reçues ${duree((performance.now() - vuA) / 1000)}.` : ap ? Approche.phrase(ap)
      : `L’horizon montre la pente de la trajectoire, l’assiette n’est pas transmise.${notes.length ? ` Cet avion : ${notes.join(", ")}.` : ""}`);
    $("k-note").classList.toggle("approche", !!ap && !perdu);
  }
  function tourner(t) {
    if (!ouvert) return;
    // 30 images par seconde suffisent ; une seule par seconde si les animations sont réduites.
    if (!document.hidden && t - avant >= (calme.matches ? 1000 : 32)) { peindre(t); avant = t; }
    image = requestAnimationFrame(tourner);
  }
  function inerte(oui) { for (const e of document.querySelectorAll("body > header, body > main")) e.inert = oui; }
  function ouvrir() {
    a = tous.find((x) => x.hex === choisi);
    if (!a || ouvert) return;
    auto = false;   // l'avion reste le même tant que le cockpit est ouvert
    ouvert = true; vue = null; nav = 0; avant = 0; rendre = document.activeElement;
    $("cockpit").hidden = false;
    document.body.classList.add("en-cockpit");
    inerte(true);
    $("k-fermer").focus();
    // L'iPhone n'a pas de vrai plein écran pour une page : le cockpit occupe alors toute la fenêtre.
    $("cockpit").requestFullscreen?.().catch(() => {});
    history.pushState({ cockpit: true }, "");
    if (page === "carte") actualiser(true);
    image = requestAnimationFrame(tourner);
  }
  function fermer(retour) {
    if (!ouvert) return;
    ouvert = false;
    cancelAnimationFrame(image);
    $("cockpit").hidden = true;
    document.body.classList.remove("en-cockpit");
    inerte(false);
    if (document.fullscreenElement) document.exitFullscreen().catch(() => {});
    if (retour !== true && history.state?.cockpit) history.back();
    $("k-vol").replaceChildren(); $("k-nav").replaceChildren();
    a = vue = null;
    carte.invalidateSize();
    afficher();
    if (page === "carte") actualiser(true);
    rendre?.focus?.({ preventScroll: true });
  }
  function demarrer() {
    for (const k in Instruments.STYLES) $("k-style").add(new Option(Instruments.STYLES[k], k));
    for (const p of PORTEES_NM) $("k-portee").add(new Option(`${p} NM`, p));
    $("k-style").value = Instruments.choix;
    $("k-portee").value = portee;
    $("k-style").onchange = (e) => Instruments.choisir(e.target.value);
    $("k-portee").onchange = (e) => { portee = +e.target.value; nav = 0; try { localStorage.setItem("cockpit-portee", portee); } catch {} if (page === "carte") actualiser(true); };
    $("k-fermer").onclick = fermer;
    $("f-cockpit").onclick = ouvrir;
    $("f-ecran").onclick = ouvrir;
    addEventListener("popstate", () => fermer(true));
    addEventListener("keydown", (e) => { if (ouvert && e.key === "Escape") fermer(); });
    // La touche Échap quitte d'abord le plein écran du navigateur : le cockpit se ferme avec lui sur ordinateur.
    document.addEventListener("fullscreenchange", () => { if (ouvert && !document.fullscreenElement && matchMedia("(pointer: fine)").matches) fermer(); });
  }
  return {
    demarrer,
    get ouvert() { return ouvert; },
    /* Zone à demander au serveur pour voir les avions autour de celui du cockpit, arrondie au degré. */
    zone() {
      if (!ouvert || !a?.position_recente) return null;
      const d = portee / 60 * 1.3, l = d / Math.max(.2, Math.cos(a.lat * RAD));
      return [Math.floor(a.lat - d), Math.floor(a.lon - l), Math.ceil(a.lat + d), Math.ceil(a.lon + l)].join();
    },
  };
})();
