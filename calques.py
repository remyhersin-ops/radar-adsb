"""Calques de la carte et vols inhabituels : couloirs, portée par direction, brouillage GPS, avions qui tournent.

Des compteurs seulement : aucune position exacte n'est gardée ici.
"""
import math
import zlib
from array import array
from collections import deque

COTE = 12288          # cases de Mercator sur un tour de Terre : environ 2 km de côté en France
ETAGES = (10000, 25000)   # limites en ft des trois étages des couloirs
PAS_AZIMUT = 5
NIVEAUX = {10000: (8000, 12000), 20000: (17000, 23000), 35000: (32000, 38000)}  # autour de chaque altitude comparée
# Précision annoncée par l'avion (NACp) : sous 7, sa position est incertaine à plus de 185 m.
NACP_BON = 7
HEXAS = 400           # hexagones sur un tour de Terre : environ 65 km de large en France
RANGS = 462
BLOC_S = 3 * 3600
BLOCS = 8             # 24 heures
ALTITUDE_MIN = 1500   # en dessous : tours de piste et travail au sol
PLANEURS = frozenset("GLID GLIM ASW2 ASW4 ASW5 ASW7 ASW8 DG10 DG40 DG50 DG60 DG80 DISC DUOD LS4 LS6 LS8 ULAC BALL".split())


def mercator(lat, lon):
    """(x, y) entre 0 et 1, y vers le sud."""
    s = math.sin(math.radians(max(-85, min(85, lat))))
    return (lon + 180) / 360 % 1, .5 - math.log((1 + s) / (1 - s)) / (4 * math.pi)


def inverse(x, y):
    return math.degrees(math.atan(math.sinh(math.pi * (1 - 2 * y)))), x * 360 - 180


def case(lat, lon):
    x, y = mercator(lat, lon)
    return int(x * COTE), int(y * COTE)


def etage(ft):
    return sum(ft >= e for e in ETAGES)


def azimut(centre, lat, lon):
    a, b, d = math.radians(centre[0]), math.radians(lat), math.radians(lon - centre[1])
    return math.degrees(math.atan2(math.sin(d) * math.cos(b), math.cos(a) * math.sin(b) - math.sin(a) * math.cos(b) * math.cos(d))) % 360


def niveau(ft):
    return next((n for n, (bas, haut) in NIVEAUX.items() if bas <= ft <= haut), None)


class Brouillage:
    """Part des avions qui annoncent une position peu précise, par hexagone, sur 24 heures glissantes.

    Même principe que gpsjam.org. Un avion compte une fois par hexagone et par tranche de trois heures, et un
    avion imprécis est retiré de chaque tranche : un appareil mal réglé ne doit pas passer pour un brouillage.
    """

    def __init__(self, blocs=()):
        self._blocs, self._avions, self.modifies = {}, {}, set()
        for bloc, d in blocs:
            a = array("H")
            try:
                a.frombytes(zlib.decompress(d))
            except (zlib.error, ValueError):
                continue
            if len(a) == 2 * HEXAS * RANGS:
                self._blocs[bloc] = a

    @staticmethod
    def hexagone(lat, lon):
        """Le centre le plus proche, dans une grille aux rangées décalées d'un demi-pas."""
        x, y = mercator(lat, lon)
        x, v = x * HEXAS, y * HEXAS / (math.sqrt(3) / 2)
        mieux = None
        for r in (math.floor(v), math.floor(v) + 1):
            c = round(x - (r % 2) / 2)
            d = (x - c - (r % 2) / 2) ** 2 + ((v - r) * math.sqrt(3) / 2) ** 2
            if mieux is None or d < mieux[0]:
                mieux = d, max(0, min(RANGS - 1, r)) * HEXAS + c % HEXAS
        return mieux[1]

    def noter(self, avions, t):
        bloc, suite = int(t) // BLOC_S, {}
        a = self._blocs.get(bloc)
        if a is None:
            a = self._blocs[bloc] = array("H", bytes(4 * HEXAS * RANGS))
        for b in [b for b in self._blocs if b <= bloc - BLOCS]:
            del self._blocs[b]
        for x in avions:
            n = x["tech"].get("nac_p")
            if n is None or x["au_sol"] or not x["position_recente"] or x["position_age_s"] > 30 or x["hex"][0] == "~":
                continue
            h, mauvais = self.hexagone(x["lat"], x["lon"]), n < NACP_BON
            avant = self._avions.get(x["hex"])
            if avant and avant[:2] == (h, bloc):
                if mauvais and not avant[2]:  # devenu imprécis dans la même zone
                    a[2 * h] = max(0, a[2 * h] - 1)
                    a[2 * h + 1] = min(65535, a[2 * h + 1] + 1)
                mauvais = mauvais or avant[2]
            else:
                a[2 * h + mauvais] = min(65535, a[2 * h + mauvais] + 1)
            suite[x["hex"]] = h, bloc, mauvais
        self._avions = suite
        self.modifies.add(bloc)

    def a_ecrire(self):
        """[(tranche, octets)] des tranches changées depuis le dernier appel."""
        sales, self.modifies = self.modifies, set()
        return [(b, zlib.compress(self._blocs[b].tobytes(), 1)) for b in sales if b in self._blocs]

    def resume(self, t):
        bloc = int(t) // BLOC_S
        utiles = {b: a for b, a in list(self._blocs.items()) if bloc - BLOCS < b <= bloc}
        zones, total = [], sum(sum(a) for a in utiles.values())
        for r in range(RANGS):
            ou = slice(2 * r * HEXAS, 2 * (r + 1) * HEXAS)
            rangs = [a[ou] for a in utiles.values()]
            if not any(max(x[1::2]) > 1 for x in rangs):  # la plupart des rangées n'ont rien à montrer
                continue
            for c in range(HEXAS):
                bons, mauvais = sum(x[2 * c] for x in rangs), sum(x[2 * c + 1] for x in rangs)
                surs = sum(max(0, x[2 * c + 1] - 1) for x in rangs)
                if surs and 100 * surs >= 2 * (bons + mauvais):
                    lat, lon = inverse((c + (r % 2) / 2) / HEXAS, r * math.sqrt(3) / 2 / HEXAS)
                    zones.append([round(lat, 3), round(lon, 3), round(100 * surs / (bons + mauvais), 1), mauvais, bons + mauvais])
        return {"zones": zones, "controles": total, "depuis": min(utiles) * BLOC_S if utiles else None, "largeur": 1 / HEXAS}


class Maneges:
    """Reconnaît les avions qui tournent en rond et ceux qui font des allers-retours parallèles."""

    FENETRE_S, TOURS_DEG, RAYON_KM = 20 * 60, 720, 12
    LIGNES, LIGNE_S, LIGNES_S = 5, 60, 75 * 60

    def __init__(self):
        self._avions = {}

    def noter(self, a, t):
        """"cercles", "quadrillage" ou None."""
        if a["cap"] is None or not a["position_recente"] or a["position_age_s"] > 15 or a["altitude_ft"] is None \
                or a["altitude_ft"] < ALTITUDE_MIN or a["type"] in PLANEURS:
            return None
        s = self._avions.get(a["hex"])
        if s is None or t - s["t"] > 30:  # après un trou, on ne sait plus dans quel sens il a tourné
            s = self._avions[a["hex"]] = {"cap": a["cap"], "cumul": 0.0, "points": deque(), "ligne": None, "lignes": deque()}
        ecart = (a["cap"] - s["cap"] + 180) % 360 - 180
        s["t"], s["cap"], s["cumul"] = t, a["cap"], s["cumul"] + ecart
        p = s["points"]
        if not p or t - p[-1][0] >= 10:
            p.append((t, s["cumul"], a["lat"], a["lon"]))
        while p[0][0] < t - self.FENETRE_S:
            p.popleft()
        self._ligne(s, a["cap"], t)
        if self._quadrille(s, t):
            return "quadrillage"
        return "cercles" if self._tourne(s, a) else None

    def _tourne(self, s, a):
        if max(abs(s["cumul"] - x[1]) for x in s["points"]) < self.TOURS_DEG:
            return False
        k = 111.2 * math.cos(math.radians(a["lat"]))
        largeur = 0
        for _, cumul, lat, lon in reversed(s["points"]):  # du plus récent au moment où les deux tours ont commencé
            largeur = max(largeur, math.hypot((lat - a["lat"]) * 111.2, (lon - a["lon"]) * k))
            if largeur > 2 * self.RAYON_KM:
                return False
            if abs(s["cumul"] - cumul) >= self.TOURS_DEG:
                break
        # Encore en train de tourner : au moins un quart de tour dans les trois dernières minutes.
        recent = [x[1] for x in s["points"] if s["t"] - x[0] <= 180]
        return max(recent) - min(recent) >= 90

    def _ligne(self, s, cap, t):
        """Découpe le vol en lignes droites d'au moins une minute."""
        ligne = s["ligne"]
        if ligne and abs((cap - ligne[0] + 180) % 360 - 180) <= 12:
            ligne[2] = t
            return
        if ligne and ligne[2] - ligne[1] >= self.LIGNE_S:
            s["lignes"].append(tuple(ligne))
        s["ligne"] = [cap, t, t]
        while s["lignes"] and (len(s["lignes"]) > 12 or s["lignes"][0][2] < t - self.LIGNES_S):
            s["lignes"].popleft()

    def _quadrille(self, s, t):
        l = [x[0] for x in s["lignes"]][-self.LIGNES:]
        if len(l) < self.LIGNES or t - s["lignes"][-1][2] > 15 * 60:
            return False
        # Chaque ligne repart à l'opposé de la précédente, et toutes sont parallèles à la première.
        return all(abs(abs((b - a + 180) % 360 - 180) - 180) <= 15 for a, b in zip(l, l[1:])) \
            and all(min(d := abs((x - l[0] + 180) % 360 - 180), 180 - d) <= 15 for x in l)

    def oublier(self, t):
        self._avions = {c: s for c, s in self._avions.items() if t - s["t"] <= 30}
