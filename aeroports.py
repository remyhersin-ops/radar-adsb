"""Fiche d'un aéroport du monde : identité, météo du jour et avions captés autour."""
import csv
import gzip
import io
import math
import re
import threading
import time
import urllib.request
from datetime import datetime, timedelta, timezone
from pathlib import Path

from carnet import lire_metar

CHAMPS = ("oaci", "iata", "nom", "ville", "pays", "lat", "lon", "altitude_ft", "fuseau")
CODE = re.compile(r"[A-Z]{4}")
URL = "https://api.met.no/weatherapi/tafmetar/1.0/{}.txt?icao={}"
METEO_S, PANNE_S, MEMOIRE = 10 * 60, 60, 60
AUTOUR_KM, AUTOUR_FT, SOL_KM = 40, 8000, 6


def dater(m, maintenant):
    """L'instant d'un METAR, qui ne donne que le jour du mois et l'heure UTC."""
    if m.get("heure") is None:
        return None
    ici = datetime.fromtimestamp(maintenant, timezone.utc)
    for recul in (0, 1, -1, 2):
        j = ici - timedelta(days=recul)
        if j.day == m["jour"]:
            h, mn = map(int, m["heure"].split(":"))
            if h > 23 or mn > 59:
                return None
            return int(j.replace(hour=h, minute=mn, second=0, microsecond=0).timestamp())
    return None


class Aeroports:
    def __init__(self, chemin):
        self.chemin = Path(chemin)
        self._meteo, self._verrou = {}, threading.Lock()

    def fiche(self, code):
        """Cherchée dans le fichier à chaque demande : rien ne reste en mémoire."""
        if not CODE.fullmatch(code):
            return None
        marque = code + ","
        try:
            with gzip.open(self.chemin, "rt", encoding="utf-8", newline="") as f:
                ligne = next((l for l in f if l.startswith(marque)), None)
        except OSError:
            return None
        if ligne is None:
            return None
        a = dict(zip(CHAMPS, (x or None for x in next(csv.reader(io.StringIO(ligne))))))
        return {**a, "lat": float(a["lat"]), "lon": float(a["lon"]), "altitude_ft": int(a["altitude_ft"]) if a["altitude_ft"] else None}

    @staticmethod
    def _demander(genre, code):
        requete = urllib.request.Request(URL.format(genre, code), headers={"User-Agent": "radar-adsb/1.0"})
        with urllib.request.urlopen(requete, timeout=8) as r:
            return [x.strip(" =") for x in r.read(200_000).decode("ascii", "replace").splitlines() if x.strip()]

    def meteo(self, code, t):
        """Les bulletins des dernières heures. Le code doit avoir été reconnu par fiche()."""
        with self._verrou:
            connue = self._meteo.get(code)
        if connue and t < connue["fin"]:
            return connue["d"]
        try:
            lignes, panne = self._demander("metar", code), False
        except OSError:
            lignes, panne = [], True
        releves = []
        for ligne in lignes:
            m = lire_metar(ligne)
            m["t"] = dater(m, t)
            if m["t"] and -1800 < t - m["t"] < 26 * 3600:
                releves.append(m)
        releves.sort(key=lambda m: m["t"])
        taf = None
        if releves:
            try:
                taf = (self._demander("taf", code) or [None])[-1]
            except OSError:
                pass
        heures = {}
        for m in releves:
            if m["temp"] is not None and t - m["t"] < 8 * 3600:
                heures[m["t"] // 3600] = {c: m[c] for c in ("t", "temp", "nuages", "temps")}
        actuel = releves[-1] if releves and t - releves[-1]["t"] < 3 * 3600 else None
        d = {"panne": panne, "actuel": actuel, "bruts": [m["brut"] for m in releves[-2:]] if actuel else [], "taf": taf if actuel else None, "heures": list(heures.values())[-7:]}
        with self._verrou:
            if len(self._meteo) >= MEMOIRE:
                self._meteo.clear()
            self._meteo[code] = {"fin": t + (PANNE_S if panne else METEO_S), "d": d}
        return d


def autour(a, avions, maximum=12):
    """Les avions au sol, en descente ou en montée près de l'aéroport. Rien ne dit qu'ils s'y posent."""
    trouves = []
    for x in avions:
        if not x["position_recente"]:
            continue
        km = 111.195 * math.hypot(x["lat"] - a["lat"], ((x["lon"] - a["lon"] + 180) % 360 - 180) * math.cos(math.radians(a["lat"])))
        if km > AUTOUR_KM:
            continue
        if x["au_sol"]:
            sens = "sol" if km <= SOL_KM else None
        elif x["altitude_ft"] is None or x["altitude_ft"] - (a["altitude_ft"] or 0) > AUTOUR_FT:
            sens = None
        else:
            v = x["vario_ft_min"] or 0
            sens = "descend" if v < -250 else "monte" if v > 250 else None
        if sens:
            trouves.append({**{c: x[c] for c in ("hex", "indicatif", "immat", "type", "altitude_ft")}, "sens": sens, "km": round(km, 1)})
    trouves.sort(key=lambda x: (x["sens"] == "sol", x["km"]))
    return trouves[:maximum]
