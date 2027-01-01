"use strict";
/* Types courants : longueur (m), envergure (m), moteurs, premier vol du modèle. Valeurs types des constructeurs. */
const TypesAvion = Object.fromEntries(`
A306 54.1 44.8 2R 1983|A318 31.4 34.1 2R 2002|A319 33.8 35.8 2R 1995|A320 37.6 35.8 2R 1987|A321 44.5 35.8 2R 1993
A20N 37.6 35.8 2R 2014|A21N 44.5 35.8 2R 2016|A332 58.8 60.3 2R 1997|A333 63.7 60.3 2R 1992|A339 63.7 64 2R 2017
A359 66.8 64.8 2R 2013|A35K 73.8 64.8 2R 2016|A388 72.7 79.8 4R 2005|A400 45.1 42.4 4T 2009
B737 33.6 35.8 2R 1997|B738 39.5 35.8 2R 1997|B739 42.1 35.8 2R 2000|B38M 39.5 35.9 2R 2016|B39M 42.2 35.9 2R 2017
B744 70.7 64.4 4R 1988|B748 76.3 68.4 4R 2010|B752 47.3 38.1 2R 1982|B753 54.4 38.1 2R 1998
B762 48.5 47.6 2R 1981|B763 54.9 47.6 2R 1986|B764 61.4 51.9 2R 1999|B772 63.7 60.9 2R 1994|B77L 63.7 64.8 2R 2005|B77W 73.9 64.8 2R 2003
B788 56.7 60.1 2R 2009|B789 62.8 60.1 2R 2013|B78X 68.3 60.1 2R 2017|BCS1 35 35.1 2R 2013|BCS3 38.7 35.1 2R 2015
E170 29.9 26 2R 2002|E75L 31.7 28.7 2R 2003|E190 36.2 28.7 2R 2004|E195 38.7 28.7 2R 2004|E290 36.2 33.7 2R 2016|E295 41.5 35.1 2R 2017
CRJ9 36.4 24.9 2R 2001|AT45 22.7 24.6 2T 1984|AT75 27.2 27.1 2T 1988|AT76 27.2 27.1 2T 1988|DH8D 32.8 28.4 2T 1998|C130 29.8 40.4 4T 1954
CL60 20.9 19.6 2R 1978|GLEX 30.3 28.7 2R 1996|C172 8.3 11 1P 1955`.trim().split(/[|\n]/).map((l) => {
  const [t, lon, env, mot, vol] = l.trim().split(" ");
  const nature = { R: ["réacteur", "s"], T: ["turbopropulseur", "s"], P: ["moteur à piston", ""] }[mot[1]];
  return [t, { longueur: +lon, envergure: +env, moteurs: `${mot[0]} ${nature[0]}${mot[0] > 1 ? nature[1] : ""}`, vol: +vol }];
}));
