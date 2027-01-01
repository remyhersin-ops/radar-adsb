"use strict";
/* Silhouettes vues de dessus, calculées à partir des dimensions de chaque appareil (en mètres).
   Dessins originaux : aucune image reprise d'un autre projet. Une ligne par famille :
   codes OACI | longueur | envergure (ou rotor) | gabarit | classe | réglages éventuels. */
const Silhouettes = (() => {
  const f = (v) => String(Math.round(v * 100) / 100);
  const poly = (p) => "M" + p.map(([x, y]) => f(x) + " " + f(y)).join("L") + "Z";
  // Les deux côtés tournent dans le même sens, sinon leurs recouvrements feraient des trous.
  const paire = (p) => poly(p) + poly(p.map(([x, y]) => [-x, y]).reverse());
  const rond = (x, y, r) => `M${f(x - r)} ${f(y)}a${f(r)} ${f(r)} 0 1 1 ${f(2 * r)} 0a${f(r)} ${f(r)} 0 1 1 ${f(-2 * r)} 0Z`;
  const barre = (x, y, l, h) => poly([[x - l / 2, y - h / 2], [x + l / 2, y - h / 2], [x + l / 2, y + h / 2], [x - l / 2, y + h / 2]]);
  const nacelle = (x, y, l, e) => poly([[x - e * .4, y], [x + e * .4, y], [x + e / 2, y + l * .2], [x + e / 2, y + l * .6], [x + e * .3, y + l], [x - e * .3, y + l], [x - e / 2, y + l * .6], [x - e / 2, y + l * .2]]);
  const tan = (deg) => Math.tan(deg * Math.PI / 180);

  /* Gabarits : d largeur du fuselage, nez et q longueurs du nez et du cône arrière, xa place de l'aile, cr et ct cordes,
     fl flèche, k cassure du bord de fuite, hs hc ht hf hx empennage, mot moteurs sous l'aile [place, longueur, diamètre],
     arr moteurs à l'arrière, h diamètre des hélices, helice à l'avant. Longueurs en fraction de L, cordes de S. */
  const G = {
    ligne: { d: .115, nez: .1, q: .3, xa: .33, cr: .225, ct: .05, fl: 27, k: .36, hs: .36, hc: .125, ht: .045, hf: 32, hx: .86, mot: [[.33, .115, .062]] },
    gros: { d: .098, nez: .085, q: .28, xa: .305, cr: .225, ct: .042, fl: 32, k: .36, hs: .325, hc: .115, ht: .04, hf: 36, hx: .865, mot: [[.32, .1, .062]] },
    quadri: { d: .1, nez: .09, q: .28, xa: .285, cr: .235, ct: .05, fl: 37, k: .4, hs: .345, hc: .125, ht: .04, hf: 38, hx: .86, mot: [[.38, .085, .05], [.68, .085, .05]] },
    regional: { d: .1, nez: .1, q: .25, xa: .37, cr: .225, ct: .06, fl: 27, k: .3, hs: .4, hc: .14, ht: .065, hf: 30, hx: .9, T: 1, arr: [.68, .13, .07] },
    jet: { d: .125, nez: .17, q: .32, xa: .4, cr: .22, ct: .07, fl: 29, k: .3, hs: .41, hc: .14, ht: .065, hf: 30, hx: .895, T: 1, arr: [.66, .16, .085] },
    turbo: { d: .115, nez: .12, q: .34, xa: .37, cr: .12, ct: .06, fl: 4, k: .4, hs: .3, hc: .09, ht: .055, hf: 12, hx: .9, T: 1, mot: [[.3, .24, .05]], h: .145 },
    cargo: { d: .15, nez: .13, q: .36, xa: .33, cr: .14, ct: .07, fl: 3, k: .45, hs: .4, hc: .125, ht: .07, hf: 14, hx: .86, mot: [[.25, .2, .04], [.5, .2, .04]], h: .1 },
    monot: { d: .125, nez: .22, q: .5, xa: .33, cr: .135, ct: .08, fl: 3, k: .5, hs: .34, hc: .1, ht: .07, hf: 8, hx: .87, helice: .22 },
    leger: { d: .145, nez: .16, q: .56, xa: .25, cr: .165, ct: .125, fl: 1.5, k: .5, hs: .33, hc: .125, ht: .09, hf: 7, hx: .84, helice: .2 },
    bimot: { d: .125, nez: .18, q: .5, xa: .28, cr: .15, ct: .09, fl: 4, k: .45, hs: .36, hc: .115, ht: .075, hf: 9, hx: .85, mot: [[.3, .27, .065]], h: .17 },
    planeur: { d: .1, nez: .14, q: .6, xa: .3, cr: .062, ct: .028, fl: 1, k: .6, hs: .155, hc: .04, ht: .028, hf: 5, hx: .92, T: 1 },
    ecole: { d: .135, nez: .3, q: .25, xa: .4, cr: .3, ct: .11, fl: 32, k: .15, hs: .47, hc: .17, ht: .08, hf: 35, hx: .8 },
    drone: { d: .09, nez: .1, q: .3, xa: .42, cr: .075, ct: .045, fl: 2, k: .5, hs: .28, hc: .07, ht: .04, hf: 25, hx: .84 },
  };

  function avion(L, S, g) {
    const o = -L / 2, r = g.d * L / 2, s = S / 2, cr = g.cr * S, ct = g.ct * S, t = tan(g.fl);
    const nz = g.nez * L, q = g.q * L, bout = r * (g.cul ?? .22);
    let p = `M0 ${f(o)}C${f(r * .55)} ${f(o)} ${f(r)} ${f(o + nz * .5)} ${f(r)} ${f(o + nz)}V${f(-o - q)}C${f(r)} ${f(-o - q * .45)} ${f(bout)} ${f(-o - q * .2)} ${f(bout)} ${f(-o)}H${f(-bout)}C${f(-bout)} ${f(-o - q * .2)} ${f(-r)} ${f(-o - q * .45)} ${f(-r)} ${f(-o - q)}V${f(o + nz)}C${f(-r)} ${f(o + nz * .5)} ${f(-r * .55)} ${f(o)} 0 ${f(o)}Z`;
    const a = o + g.xa * L, bf = a + cr, bt = a + t * s + ct;
    // Bord de fuite droit jusqu'à la cassure, puis jusqu'au saumon, légèrement arrondi.
    const bk = Math.max(bf, bf + (bt - bf) * g.k * .35);
    p += paire([[0, a], [s * .965, a + t * s * .965], [s, a + t * s + ct * .35], [s, bt - ct * .08], [s * g.k, Math.abs(g.fl) < 15 ? bf + (bt - bf) * g.k * .4 : bk], [0, bf]]);
    const hs = g.hs * S / 2, hy = o + g.hx * L, hc = g.hc * S, ht = g.ht * S;
    p += paire([[0, hy], [hs * .95, hy + tan(g.hf) * hs * .95], [hs, hy + tan(g.hf) * hs + ht * .35], [hs, hy + tan(g.hf) * hs + ht], [0, hy + hc]]);
    for (const [x, l, e] of g.mot || []) {
      const X = x * s, lg = l * L, y = a + t * X - lg * (g.h ? .6 : .68);
      p += nacelle(X, y, lg, e * S) + nacelle(-X, y, lg, e * S);
      if (g.h) p += barre(X, y, g.h * S, S * .016) + barre(-X, y, g.h * S, S * .016);
    }
    if (g.arr) { const [y, l, e] = g.arr, X = r + e * L * .42; p += nacelle(X, o + y * L, l * L, e * L) + nacelle(-X, o + y * L, l * L, e * L) + barre(0, o + (y + l * .45) * L, X * 2, l * L * .3); }
    if (g.trois) p += nacelle(0, o + .84 * L, .15 * L, .055 * L);
    if (g.helice) p += barre(0, o, g.helice * S, S * .022);
    if (g.pousse) p += barre(0, -o, g.pousse * S, S * .016);
    if (g.canard) { const c = g.canard * S / 2, y = o + .07 * L; p += paire([[0, y], [c, y + c * .15], [c, y + c * .15 + S * .04], [0, y + S * .06]]); }
    if (g.disque) p += rond(0, o + .62 * L, g.disque);
    return p;
  }
  /* Hélicoptères : S est le diamètre du rotor, l'origine est le mât. */
  function helico(L, S, g) {
    const R = S / 2, l = S * .17 * (g.large || 1), av = -S * .36, ar = S * .2, queue = S * .64;
    let p = `M0 ${f(av)}C${f(l * .5)} ${f(av)} ${f(l / 2)} ${f(av * .55)} ${f(l / 2)} ${f(av * .3)}V${f(ar * .5)}L${f(S * .028)} ${f(ar * 1.5)}V${f(queue)}H${f(-S * .028)}V${f(ar * 1.5)}L${f(-l / 2)} ${f(ar * .5)}V${f(av * .3)}C${f(-l / 2)} ${f(av * .55)} ${f(-l * .5)} ${f(av)} 0 ${f(av)}Z`;
    p += barre(0, queue * .84, S * .24, S * .045);
    p += g.fenestron ? rond(0, queue, S * .05) : barre(S * .05, queue, S * .035, S * .2);
    if (g.ailettes) p += barre(0, -S * .04, S * .34, S * .07);
    return p + pales(0, 0, R, g.n || 4, g.a ?? 22);
  }
  const pales = (x, y, R, n, a) => Array.from({ length: n }, (_, i) => {
    const t = (a + 360 * i / n) * Math.PI / 180, c = Math.cos(t), s = Math.sin(t), e = R * .058;
    return poly([[x + e * s, y - e * c], [x + R * c + e * s, y + R * s - e * c], [x + R * c - e * s, y + R * s + e * c], [x - e * s, y + e * c]]);
  }).join("") + rond(x, y, R * .09);
  const tandem = (L, S) => { const l = S * .24, d = L * .34; return `M0 ${f(-L / 2)}C${f(l * .7)} ${f(-L / 2)} ${f(l / 2)} ${f(-L * .4)} ${f(l / 2)} ${f(-L * .34)}V${f(L * .42)}L${f(l * .3)} ${f(L / 2)}H${f(-l * .3)}L${f(-l / 2)} ${f(L * .42)}V${f(-L * .34)}C${f(-l / 2)} ${f(-L * .4)} ${f(-l * .7)} ${f(-L / 2)} 0 ${f(-L / 2)}Z` + pales(0, -d, S / 2, 3, 30) + pales(0, d, S / 2, 3, 90); };
  const autogire = (L, S) => poly([[-.4, -L / 2], [.4, -L / 2], [.6, 0], [.15, L / 2], [-.15, L / 2], [-.6, 0]]) + barre(0, L * .46, L * .45, L * .1) + pales(0, 0, S / 2, 2, 60);

  /* Chasseurs et ailes particulières : demi-contours relevés en fractions (x de la demi-envergure, y de la longueur). */
  const F = {
    rafale: [[[0, 0], [.07, .1], [.13, .2], [.16, .33], [.2, .36], [1, .79], [1, .87], [.3, .9], [.17, .96], [.15, 1], [0, 1]], [[.1, .25], [.5, .37], [.5, .42], [.12, .36]]],
    eufi: [[[0, 0], [.07, .1], [.13, .25], [.15, .36], [1, .82], [1, .88], [.24, .9], [.16, .98], [0, 1]], [[.05, .13], [.4, .23], [.4, .27], [.1, .22]]],
    mirage: [[[0, 0], [.08, .14], [.15, .3], [.18, .38], [1, .82], [1, .87], [.2, .89], [.14, 1], [0, 1]]],
    gripen: [[[0, 0], [.08, .12], [.15, .28], [.18, .42], [1, .8], [1, .88], [.2, .88], [.14, 1], [0, 1]], [[.12, .24], [.55, .37], [.52, .43], [.14, .37]]],
    f16: [[[0, 0], [.07, .12], [.1, .25], [.2, .42], [1, .63], [1, .71], [.2, .72], [.17, .8], [.58, .9], [.58, .96], [.18, .95], [.11, 1], [0, 1]]],
    f15: [[[0, 0], [.06, .1], [.1, .24], [.24, .33], [.26, .4], [.85, .6], [1, .66], [.95, .7], [.28, .71], [.28, .77], [.62, .88], [.66, .97], [.3, .93], [.22, 1], [0, .97]]],
    f18: [[[0, 0], [.06, .1], [.1, .2], [.25, .4], [1, .54], [1, .65], [.24, .66], [.24, .76], [.58, .9], [.58, .97], [.24, .92], [.18, .98], [0, .97]]],
    f35: [[[0, 0], [.1, .1], [.16, .22], [.26, .32], [.3, .4], [1, .66], [1, .74], [.32, .78], [.64, .88], [.64, .96], [.4, 1], [.2, .93], [.14, .98], [0, .98]]],
    tornado: [[[0, 0], [.07, .12], [.14, .28], [.3, .42], [1, .58], [1, .65], [.3, .6], [.22, .74], [.48, .9], [.48, .98], [.2, .96], [0, .98]]],
    b2: [[[0, 0], [1, .78], [.9, .97], [.62, .72], [.34, 1], [.13, .8], [0, .93]]],
    v22: [[[0, 0], [.13, .1], [.13, .62], [.06, .84], [.38, .84], [.38, 1], [0, 1]], [[0, .28], [1, .25], [1, .43], [0, .43]], [[.9, .12], [1.1, .12], [1.1, .52], [.9, .52]]],
  };
  const forme = (L, S, k) => F[k].map((c) => paire(c.map(([x, y]) => [x * S / 2, (y - .5) * L]))).join("");
  const chasseur = Object.fromEntries(Object.keys(F).map((k) => [k, (L, S) => forme(L, S, k) + (k === "v22" ? pales(S / 2, -.38 * L, S * .25, 3, 30) + pales(-S / 2, -.38 * L, S * .25, 3, 30) : "")]));
  const divers = {
    ballon: (L, S) => rond(0, 0, S / 2) + barre(0, S * .62, S * .2, S * .16),
    vehicule: (L) => poly([[-L * .28, -L / 2], [L * .28, -L / 2], [L * .32, -L * .4], [L * .32, L / 2], [-L * .32, L / 2], [-L * .32, -L * .4]]),
    balise: (L, S) => poly([[0, -L / 2], [S / 2, L / 2], [-S / 2, L / 2]]),
    voile: (L, S) => `M${f(-S / 2)} ${f(L * .2)}Q0 ${f(-L * .9)} ${f(S / 2)} ${f(L * .2)}L${f(S * .36)} ${f(L * .32)}Q0 ${f(-L * .25)} ${f(-S * .36)} ${f(L * .32)}Z` + rond(0, L * .42, L * .1),
    autre: () => "M0 -8L7 6L0 3L-7 6Z",
    inconnu: () => "M0 -6L6 0L0 6L-6 0Z",
  };

  const LIGNES = `
A318|31.4|34.1|ligne|airliner|d:.14
A319|33.8|35.8|ligne|airliner|d:.13
A320|37.6|35.8|ligne|airliner|
A321|44.5|35.8|ligne|airliner|d:.1;xa:.36
A19N|33.8|35.8|ligne|airliner|d:.13;mot:[[.33,.13,.075]]
A20N|37.6|35.8|ligne|airliner|mot:[[.33,.12,.075]]
A21N|44.5|35.8|ligne|airliner|d:.1;xa:.36;mot:[[.33,.1,.075]]
B731 B732 B733 B734 B735|33.4|28.9|ligne|airliner|nez:.13;fl:28;hs:.44;mot:[[.34,.12,.07]]
B736 B737 E737|33.6|35.8|ligne|airliner|nez:.13;hs:.4;hc:.14;fl:28;mot:[[.27,.12,.06]]
B738 P8|39.5|35.8|ligne|airliner|nez:.12;hs:.4;hc:.14;fl:28;mot:[[.27,.105,.06]];xa:.345
B739|42.1|35.8|ligne|airliner|nez:.11;d:.105;hs:.4;hc:.14;fl:28;mot:[[.27,.1,.06]];xa:.355
B37M B38M|39.5|35.9|ligne|airliner|nez:.12;hs:.4;hc:.14;fl:28;mot:[[.27,.125,.072]];xa:.345
B39M B3XM|43|35.9|ligne|airliner|nez:.11;d:.1;hs:.4;hc:.14;fl:28;mot:[[.27,.115,.072]];xa:.355
B752|47.3|38.1|ligne|airliner|d:.088;nez:.08;xa:.355;hs:.4
B753|54.4|38.1|ligne|airliner|d:.077;nez:.07;xa:.38;hs:.4
BCS1|35|35.1|ligne|airliner|d:.115;ct:.04;hs:.34
BCS3|38.7|35.1|ligne|airliner|d:.105;ct:.04;hs:.34
E170 E75S|29.9|26|ligne|airliner|d:.12;nez:.13;hs:.385;fl:26
E75L E175|31.7|28.7|ligne|airliner|d:.115;nez:.12;hs:.36;fl:26
E190 E290|36.2|28.7|ligne|airliner|d:.1;nez:.11;hs:.42;fl:26
E195 E295|38.7|28.7|ligne|airliner|d:.095;nez:.1;hs:.42;fl:26
SU95|29.9|27.8|ligne|airliner|d:.135;nez:.13
A306 A30B A3ST|54.1|44.8|gros|airliner|d:.115;cr:.24
A310|46.7|43.9|gros|airliner|d:.13;cr:.24
A332|58.8|60.3|gros|airliner|d:.108
A333|63.7|60.3|gros|airliner|
A338|58.8|64|gros|airliner|d:.108
A337|63.1|60.3|gros|airliner|d:.15
A339|63.7|64|gros|airliner|
A359|66.8|64.8|gros|airliner|ct:.03;fl:33
A35K|73.8|64.8|gros|airliner|ct:.03;fl:33;d:.09
B762|48.5|47.6|gros|airliner|d:.115
B763|54.9|47.6|gros|airliner|d:.102
B764|61.4|51.9|gros|airliner|d:.092
B772|63.7|60.9|gros|airliner|d:.108;mot:[[.315,.12,.075]]
B77L|63.7|64.8|gros|airliner|d:.108;ct:.025;mot:[[.3,.12,.072]]
B773 B77W|73.9|64.8|gros|airliner|d:.093;ct:.025;mot:[[.3,.105,.072]];xa:.325
B778 B779|76.7|71.8|gros|airliner|d:.09;ct:.03;mot:[[.29,.1,.075]];xa:.32
B788|56.7|60.1|gros|airliner|d:.112;ct:.022;fl:34
B789|62.8|60.1|gros|airliner|d:.102;ct:.022;fl:34
B78X|68.3|60.1|gros|airliner|d:.094;ct:.022;fl:34;xa:.32
IL96|55.3|60.1|quadri|airliner|fl:33
A342 A343|63.7|60.3|quadri|airliner|fl:32;cr:.21;mot:[[.34,.085,.05],[.66,.085,.05]];hs:.325;d:.1
A345 A346|75.3|63.4|quadri|airliner|fl:33;cr:.215;d:.085;mot:[[.31,.08,.055],[.63,.08,.055]];hs:.34
A388|72.7|79.8|quadri|airliner|d:.118;cr:.26;ct:.05;fl:36;hs:.38;hc:.15;mot:[[.37,.09,.05],[.65,.09,.05]]
B741 B742 B743 B74S B74R B744 BLCF|70.7|64.4|quadri|airliner|fl:40;ct:.065
B748|76.3|68.4|quadri|airliner|fl:39;d:.095;ct:.05;mot:[[.36,.085,.055],[.66,.085,.055]]
B703 K35R K35E R135 C135 B712Q|41.5|39.9|quadri|airliner|fl:37;cr:.19;ct:.07;d:.1;mot:[[.38,.11,.05],[.64,.11,.05]]
E3TF E3CF E6|46.6|44.4|quadri|airliner|fl:37;cr:.19;ct:.065;d:.09;mot:[[.38,.1,.045],[.64,.1,.045]];disque:4.9
DC86 DC87|57.1|45.2|quadri|airliner|fl:33;d:.075
IL62|53.1|43.2|regional|airliner|d:.08;fl:35;cr:.25
B461 B462 B463 RJ70 RJ85 RJ1H|28.6|26.2|quadri|airliner|fl:17;cr:.19;ct:.07;d:.14;hs:.42;hx:.9;hf:20;mot:[[.34,.1,.06],[.58,.1,.06]];xa:.33
MD11 DC10|61.2|51.7|gros|airliner|fl:37;trois:1;d:.1;hs:.35
L101|54.2|47.3|gros|airliner|fl:37;trois:1;d:.115
T154 T204 YK42 B721 B722|47|37.5|regional|airliner|fl:36;cr:.25;trois:1;d:.085
CRJ1 CRJ2|26.8|21.2|regional|airliner|d:.105
CRJ7|32.5|23.2|regional|airliner|d:.09
CRJ9|36.4|24.9|regional|airliner|d:.08
CRJX|39.1|26.2|regional|airliner|d:.075
E135 E35L|26.3|20|regional|airliner|d:.09;nez:.15
E140 E145|29.9|20|regional|airliner|d:.08;nez:.14
F70 F100|35.5|28.1|regional|airliner|d:.1;fl:20
DC9 DC91 DC93 B712|37.8|28.5|regional|airliner|d:.092;fl:27
MD81 MD82 MD83 MD87 MD88 MD90|45.1|32.9|regional|airliner|d:.077;fl:27;xa:.42
C17|53|51.8|quadri|airliner|fl:28;cr:.2;ct:.07;d:.14;cul:.4;hs:.38;hx:.9;mot:[[.34,.11,.055],[.57,.11,.055]];xa:.27
C5 C5M|75.3|67.9|quadri|airliner|fl:28;cr:.19;d:.105;hs:.31;hx:.9;mot:[[.37,.1,.05],[.62,.1,.05]]
A124|69.1|73.3|quadri|airliner|fl:33;d:.11;cr:.2;mot:[[.34,.09,.045],[.58,.09,.045]]
A225|84|88.4|quadri|airliner|fl:33;d:.09;mot:[[.3,.07,.035],[.47,.07,.035],[.65,.07,.035]]
IL76 Y20|46.6|50.5|quadri|airliner|fl:26;cr:.18;d:.11;hs:.34;hx:.89;mot:[[.27,.12,.045],[.45,.12,.045]]
C2 KC2 E390|38|40|gros|airliner|fl:25;d:.125;hx:.88
AN72 AN74 A148 A158|28.1|31.9|ligne|airliner|fl:17;xa:.28
P1|38|35.4|quadri|airliner|fl:25;cr:.19
B52|48.5|56.4|quadri|airliner|fl:37;cr:.17;ct:.06;d:.07;nez:.05;xa:.28;hs:.3;mot:[[.34,.12,.055],[.61,.12,.055]]
B1|44.5|41.8|regional|fighter|d:.085;nez:.2;fl:22;cr:.28;xa:.36;arr:[.6,.2,.06];hx:.84
TU95|46.2|50.1|cargo|turbo|fl:35;d:.07;hx:.86;h:.11
A10|16.3|17.5|jet|fighter|fl:1;cr:.17;ct:.11;d:.1;xa:.4;arr:[.56,.2,.1];hs:.33;hf:0;hc:.12;ht:.1;hx:.88
U2|19.2|31.4|planeur|fighter|d:.1;cr:.14;ct:.04;fl:6;hs:.2;hc:.08;xa:.38
GLEX GL5T GL6T|30.3|28.7|jet|biz|d:.1;fl:33;ct:.045
GL7T|33.9|31.7|jet|biz|d:.09;fl:34;ct:.04
GLF6 GA7C GA8C|30.4|30.4|jet|biz|d:.1;fl:34;ct:.05
GLF5 G550|29.4|28.5|jet|biz|d:.095;fl:30
GLF2 GLF3 GLF4 GA5C GA6C|26.9|23.7|jet|biz|d:.1;fl:30
GALX G280 G150 ASTR|20.3|19.2|jet|biz|fl:33
CL60 CL64|20.9|19.6|jet|biz|d:.15;fl:27
CL30 CL35|20.9|19.5|jet|biz|d:.12
FA7X FA8X|23.4|26.2|jet|biz|trois:1;fl:34;d:.115
F900 FA50|20.2|20.9|jet|biz|trois:1;fl:32
F2TH FA10 FA20 FA6X|20.2|21.4|jet|biz|fl:32;d:.13
E545 E550|20.7|21.5|jet|biz|fl:28
E55P|15.9|16.2|jet|biz|fl:24
E50P SF50 HDJT EA50|12.8|12.3|jet|biz|fl:6;ct:.09;d:.14
C700 C750 C68A C680|19.4|21.3|jet|biz|fl:18
C560 C56X C550 C551 C55B C500 C501 C650|16|16.3|jet|biz|fl:3;cr:.17;ct:.07
C510 C525 C25A C25B C25C C25M C526|14.5|15.1|jet|biz|fl:3;cr:.16;ct:.07
PC24|16.8|17|jet|biz|fl:8;cr:.17
LJ23 LJ24 LJ25 LJ28 LJ31 LJ35 LJ40 LJ45 LJ55 LJ60 LJ70 LJ75|17.7|14.6|jet|biz|fl:14;d:.1;cr:.19
BE40 PRM1 H25A H25B H25C HA4T MU30|15.6|14.3|jet|biz|fl:20
AT43 AT44 AT45 AT46|22.7|24.6|turbo|turbo|d:.125
AT72 AT73 AT75 AT76|27.2|27.1|turbo|turbo|d:.105;xa:.4
DH8A DH8B DH8C|22.3|26|turbo|turbo|d:.12
DH8D|32.8|28.4|turbo|turbo|d:.085;xa:.4;mot:[[.31,.24,.05]]
SF34 SB20 JS31 JS32 JS41 E120 E110 D328 B190 SW3 SW4 F27 F50 L410 A748 MA60|20|21.2|turbo|turbo|T:0;hx:.87;hs:.38;hc:.11
DHC6 D228 C212 M28 SC7 BN2P PZ3T|15.8|19.8|turbo|turbo|hx:.87;hs:.34;cr:.1;ct:.095;mot:[[.29,.2,.045]]
BE20 BE30 B350 BE9L BE9T BE10 C425 C441 SW2 AC90 MU2 PAY1 PAY2 PAY3 PAY4|13.3|16.6|turbo|turbo|fl:5;hs:.34;mot:[[.3,.3,.06]];h:.15;xa:.34
P180|14.4|14|turbo|turbo|canard:.24;xa:.55;cr:.11;ct:.045;h:.15;mot:[[.3,.22,.06]];hs:.3
C130 C30J C160|29.8|40.4|cargo|turbo|
C160 C27J G222|32.4|40|cargo|turbo|mot:[[.28,.24,.05]];h:.14
CN35 C295 AN24 AN26 AN32 AN30|24.5|25.8|cargo|turbo|d:.125;mot:[[.27,.24,.055]];h:.15
A400|45.1|42.4|cargo|turbo|fl:16;cr:.15;d:.14;hs:.43;hx:.9;hf:30;h:.125;mot:[[.25,.17,.04],[.5,.17,.04]];xa:.31
AN12 IL18 P3 L188|33.1|38|cargo|turbo|d:.11
AN22|57.9|64.4|cargo|turbo|d:.11
ATLA ATL|31.7|37.4|cargo|turbo|d:.1;mot:[[.25,.24,.05]];h:.13
E2 C2A|17.6|24.6|cargo|turbo|mot:[[.27,.28,.06]];h:.17;disque:3.7
PC12|14.4|16.3|monot|turbo|T:1;hx:.92
TBM7 TBM8 TBM9 P46T M600 EPIC|10.7|12.8|monot|turbo|
C208 KODI PC6T P750 AN2 AT5T AT8T AT6T|12.7|15.9|monot|turbo|
PC7 PC9 PC21 TEX2 T6 TUCA TUCR E314 KT1 G12T SF26 T34T|10.7|10.1|monot|turbo|cr:.2;ct:.1;hs:.37;hc:.14
C172 C72R C150 C152 C162 C170 C175 C140 C177 C77R|8.3|11|leger|light|
C180 C182 C82R C82S C82T C185 C188 C205 C206 T206 C207 C210 T210 P210 C77R|8.9|11|leger|light|d:.155
P28A P28B P28R P28T P28U P28S PA32 P32R P32T PA38 PA18 PA22 PA24 PA25 PA28 PA46 PA11 PA12|8.3|10.7|leger|light|cr:.15
SR20 SR22 S22T DA40 DA50 DV20 DIMO P208 P06T BR23 CRUZ VL3 WT9 FDCT CT4 TL20 TL30 AT3 SIRA EV97 SVNH NG5 PNR2 PNR3 C42 ECHO FK9 FK14 EFOX SKRA A210 AP22 AP32 ULAC JAB2 JAB4 JABI PIVI EUPA G3 MCR1 MCR4 G115 G120|7.5|10.4|leger|light|cr:.12;ct:.075;fl:3
M20P M20T AA5 AA1 AC11 BE23 BE33 BE35 BE36 BE24 T28 TB20 TB30 TAMP TOBA TRIN RALL DR40 DR30 DR10 D140 D11 D250 D253 HR20 CP10 Z42 Z43 Z26 RV4 RV6 RV7 RV8 RV9 RV10 RV12 RV14 J3 J4 J5 HUSK LNC2 SLG2 PC6 E300 DHC1 DH82 SV4 YK52 F260 BDOG SPIT GA8 GC1|8.2|9.6|leger|light|ct:.1
LGEZ VARI VELO|5.1|8|leger|light|canard:.45;fl:22;xa:.45;cr:.17;ct:.07;hs:.05;helice:0;pousse:.2
DA42 DA62 P06 PA44 PA30 PA34 PA23 PA27 PA31 BE55 BE56 BE58 BE60 BE76 BE95 C303 C310 C320 C335 C337 C340 C402 C404 C414 C421 P68 AC50 AEST BN2A|9.4|12.2|bimot|light|
GLID ASW2 ASW4 ASW5 ASW7 ASW8 DG10 DG40 DG50 DG60 DG80 DISC DUOD LS4 LS6 LS8 G103 AS02 NIMB VENT JANU TWEN|7.5|18|planeur|glider|
GLIM SF25 RF5 RF6 G109 S10S S12S DG1T ASK1|8|17|planeur|glider|helice:.09;cr:.075
Q1 Q9 HRON TB2 BTB2 ANKA Q4|10|17.5|drone|other|pousse:.16
RFAL|15.3|10.9|rafale|fighter|
EUFI|16|10.9|eufi|fighter|
MIR2 MIRA M200 M2K MF1 MIR4|14.4|9.1|mirage|fighter|
SB39 SB37|14.1|8.4|gripen|fighter|
F16 JF17 F2|15|10|f16|fighter|
F15 F14 MG29 MG31 MG25 SU27 SU30 SU33 SU34 SU35 SU57 J10 J16 J11|19.4|13|f15|fighter|
F18 F18H F18S|18.3|13.6|f18|fighter|
F35 F22 VF35 J20|15.7|11|f35|fighter|
TOR TORN SU24|16.7|11|tornado|fighter|
HAWK AJET M339 M345 M346 L39 L159 T38 F5 F4 MT2 C101 AMX HUNT JAGU T33 S211 CL41 K8 IA63 F8 F86 F104 MG21 MG23 HAR HRR|12.2|9.8|ecole|fighter|
B2|21|52.4|b2|fighter|
V22 B609 BA609|17.5|14|v22|heli|
EC35 EC45 B105 BK17 H135 H145 UH72|12.2|10.6|helico|heli|n:4;fenestron:1
EC20 EC30 GAZL CAB2 H120 EC55 AS65 SA65|12|10.7|helico|heli|n:3;fenestron:1
AS50 AS55 B06 B06T B407 B427 B429 B505 A109 A119 MD52 MD60 H500 H269 EXPL EN28 EN48 AW09 R66 LAMA ALO2 ALO3|12.9|11|helico|heli|n:3
R22 R44 UH1 UH1Y B205 B212 B214 B222 B230 B412 B47G AH1 H2|12|11.5|helico|heli|n:2;a:60
EC25 AS32 AS3B PUMA EC75 EC22 H175 H160 A139 A149 A169 A189 S76 SK76 S92 S61 S55 S58 EH10 NH90 W3 LYNX WESX WESW|19|16|helico|heli|n:5;large:1.15
H60 S70 UH60|19.8|16.4|helico|heli|n:4;large:1.1
H64 TIGR A129 MI28 KA50 KA52 MI24 WZ10 H65|15|14|helico|heli|n:4;large:.75;ailettes:1
H53 H53S S65 MI8 MI17 MI26 MI38 KA26 KA27 KA32 S64|27|24|helico|heli|n:6;large:1.2
H47 H46|30.1|18.3|tandem|heli|
GYRO MM24 CLON MAGN|5|8.5|autogire|heli|
BALL SHIP|20|18|ballon|other|
PARA CHUT|8|12|voile|other|
GND EMER SERV GRND|8|5|vehicule|other|
TWR NAVI|10|9|balise|other|
`;
  // Forme employée quand le type est inconnu, d'après la classe.
  const DEFAUT = { airliner: "A320", heli: "EC35", fighter: "F16", glider: "GLID", turbo: "AT76", biz: "CL60", light: "C172", other: "*autre", unknown: "*inconnu" };
  const types = new Map([["*autre", { L: 16, S: 14, g: "autre" }], ["*inconnu", { L: 12, S: 12, g: "inconnu" }]]);
  for (const l of LIGNES.trim().split("\n")) {
    const [codes, L, S, g, classe, plus] = l.split("|");
    const r = {};
    for (const p of plus.split(";").filter(Boolean)) { const i = p.indexOf(":"); r[p.slice(0, i)] = JSON.parse(p.slice(i + 1).replace(/(^|[[,-])\./g, "$10.")); }
    const t = { L: +L, S: +S, g, classe, r };
    for (const c of codes.split(" ")) types.set(c, t);
  }
  const code = (type) => String(type ?? "").trim().toUpperCase();
  const trouver = (classe, type) => types.get(code(type)) || types.get(DEFAUT[classe]) || types.get("*inconnu");
  function trace(t) {
    if (t.p) return t.p;
    const { L, S, g } = t;
    return t.p = G[g] ? avion(L, S, { ...G[g], ...t.r }) : g === "helico" ? helico(L, S, t.r) : g === "tandem" ? tandem(L, S) : g === "autogire" ? autogire(L, S)
      : (chasseur[g] || divers[g])(L, S);
  }
  // Un hélicoptère tourne autour de son mât : son cadre doit contenir la queue.
  const envergure = (t) => t.g === "helico" ? t.S * 1.3 : t.g === "tandem" ? t.L * 1.25 : t.g === "v22" ? t.S * 1.9 : Math.max(t.L, t.S);
  return {
    classe: (type) => types.get(code(type))?.classe || null,
    connu: (type) => types.has(code(type)),
    svg(classe, type) {
      const t = trouver(classe, type), c = Math.round(envergure(t) * 52) / 100;
      return `<svg viewBox="${-c} ${-c} ${2 * c} ${2 * c}" aria-hidden="true"><path d="${trace(t)}"/></svg>`;
    },
    trace: (classe, type) => trace(trouver(classe, type)),
    dimensions(classe, type) { const t = trouver(classe, type); return { L: t.L, S: t.S }; },
    /* Taille à l'écran : elle suit la vraie taille, en l'adoucissant pour qu'un Cessna reste visible à côté d'un A380. */
    pixels(classe, type) {
      const t = trouver(classe, type);
      return t.g === "autre" || t.g === "inconnu" ? 18 : Math.round(Math.min(52, Math.max(/^(heli|fighter)$/.test(t.classe) ? 28 : 21, 32 * (envergure(t) / 37.6) ** .62)));
    },
  };
})();
