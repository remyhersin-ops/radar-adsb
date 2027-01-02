"use strict";
/* Photo de l’avion exact (code hex et immatriculation) sur Planespotters.net, chargée à la demande
   par le navigateur, jamais stockée, avec auteur et lien. Pas de photo : la silhouette reste. */
const Photos = (() => {
  const connues = new Map();
  let file = Promise.resolve();
  async function demander(a) {
    const p = new URLSearchParams();
    if (a.hex && a.immat) p.set("reg", a.immat);
    const r = await fetch(`https://api.planespotters.net/pub/photos/${a.hex ? `hex/${encodeURIComponent(a.hex.toUpperCase())}` : `reg/${encodeURIComponent(a.immat)}`}?${p}`, { signal: AbortSignal.timeout(8000) });
    if (!r.ok) throw new Error(r.status);
    const ph = (await r.json()).photos?.[0];
    const src = ph?.thumbnail_large?.src || ph?.thumbnail?.src;
    if (!src || !/^(https:|photos\/)/.test(src)) return null;
    return { src, auteur: ph.photographer || "Planespotters.net", lien: /^https:/.test(ph.link) ? ph.link : "https://www.planespotters.net/", note: ph.note || "" };
  }
  return {
    /* Une demande à la fois, une seule par avion. Un échec est retenté après une minute. */
    de(a) {
      const cle = a.hex || a.immat;  // un vol annoncé n'a parfois que son immatriculation
      if (!cle || cle.startsWith("~")) return Promise.resolve(null);
      if (!connues.has(cle)) {
        const p = file.then(() => demander(a)).catch(() => { setTimeout(() => connues.delete(cle), 60000); return null; });
        file = p;
        connues.set(cle, p);
      }
      return connues.get(cle);
    },
  };
})();
