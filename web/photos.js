"use strict";
/* Photo de l’avion exact (code hex et immatriculation) sur Planespotters.net, chargée à la demande
   par le navigateur, jamais stockée, avec auteur et lien. Pas de photo : la silhouette reste. */
const Photos = (() => {
  const connues = new Map();
  let file = Promise.resolve();
  async function demander(a) {
    const p = new URLSearchParams();
    if (a.immat) p.set("reg", a.immat);
    const r = await fetch(`https://api.planespotters.net/pub/photos/hex/${encodeURIComponent(a.hex.toUpperCase())}?${p}`, { signal: AbortSignal.timeout(8000) });
    if (!r.ok) throw new Error(r.status);
    const ph = (await r.json()).photos?.[0];
    const src = ph?.thumbnail_large?.src || ph?.thumbnail?.src;
    if (!src || !/^(https:|photos\/)/.test(src)) return null;
    return { src, auteur: ph.photographer || "Planespotters.net", lien: /^https:/.test(ph.link) ? ph.link : "https://www.planespotters.net/", note: ph.note || "" };
  }
  return {
    /* Une demande à la fois, une seule par avion. Un échec est retenté après une minute. */
    de(a) {
      if (a.hex.startsWith("~")) return Promise.resolve(null);
      if (!connues.has(a.hex)) {
        const p = file.then(() => demander(a)).catch(() => { setTimeout(() => connues.delete(a.hex), 60000); return null; });
        file = p;
        connues.set(a.hex, p);
      }
      return connues.get(a.hex);
    },
  };
})();
