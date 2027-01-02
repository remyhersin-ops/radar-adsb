"""Avions qui passent près l'un de l'autre, d'après ce que capte l'antenne. Une trace au Journal, pas une alerte."""
import math

KM, PIEDS = 5, 950        # les altitudes sont arrondies à 25 ft : deux avions à 1 000 ft d'écart n'y entrent pas
ALTITUDE_MIN = 2000
AGE_S = 6                 # à 850 km/h, un avion fait déjà 1,4 km en 6 secondes
APPROCHE_FT, PARALLELE_DEG = 10000, 20


class Croisements:
    def __init__(self):
        self._avant = set()

    def noter(self, avions, t):
        """[(a, b, km, pieds)] des paires proches à deux relevés de suite."""
        l = []
        for a in avions:
            if a["hex"].startswith("~") or a["au_sol"] or not a["position_recente"] or a["position_age_s"] > AGE_S \
                    or None in (a["altitude_ft"], a["cap"], a["vitesse_kt"]) or a["altitude_ft"] < ALTITUDE_MIN:
                continue
            # Les deux positions sont ramenées au même instant.
            km, c = a["vitesse_kt"] * 1.852 / 3600 * a["position_age_s"], math.radians(a["cap"])
            lat = a["lat"] + km * math.cos(c) / 111.195
            l.append((a["altitude_ft"], lat, a["lon"] + km * math.sin(c) / (111.195 * math.cos(math.radians(lat))), a))
        l.sort(key=lambda x: x[0])
        proches, trouves = set(), []
        for i, (ft, lat, lon, a) in enumerate(l):
            k = 111.195 * math.cos(math.radians(lat))
            for ft2, lat2, lon2, b in l[i + 1:]:
                if ft2 - ft >= PIEDS:
                    break
                dy = (lat2 - lat) * 111.195
                if abs(dy) >= KM:
                    continue
                km = math.hypot(dy, (lon2 - lon) * k)
                if km >= KM or (a["indicatif"] and a["indicatif"] == b["indicatif"]):
                    continue
                # Deux avions côte à côte vers des pistes parallèles (Bruxelles, Roissy) : c'est normal.
                if ft < APPROCHE_FT and abs((a["cap"] - b["cap"] + 180) % 360 - 180) < PARALLELE_DEG:
                    continue
                paire = tuple(sorted((a["hex"], b["hex"])))
                proches.add(paire)
                if paire in self._avant:
                    trouves.append((*sorted((a, b), key=lambda x: x["hex"]), km, abs(ft2 - ft)))
        self._avant = proches
        return trouves
