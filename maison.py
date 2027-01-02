"""Ce que Home Assistant sait du ciel de la maison : vigilance, pluie, nuages, satellites et éclairs.

Le radar lit les capteurs avec l'accès déjà réglé pour les tableaux des vols. Il reconnaît lui-même ceux qui l'intéressent :
ce qui n'existe pas chez Home Assistant ne s'affiche pas.
"""
import re
import sys
import threading
import time
from datetime import datetime

import tableaux

RELEVE_S, PANNE_S = 300, 600
DECOUVERTE_S = 6 * 3600   # une intégration ajoutée plus tard finit par être trouvée
ECLAIRS_S = 60
DEMANDE_S = 150           # les éclairs ne sont lus que si un écran les affiche
PLUIE_VIEUX_S, NUAGES_VIEUX_S = 30 * 60, 6 * 3600
PASSAGES, PASSAGE_MIN_S = 5, 30
COULEURS = {"green": "vert", "yellow": "jaune", "orange": "orange", "red": "rouge"}
NUAGES = {"low": "bas", "medium": "moyens", "high": "hauts"}
INUTILES = ("unavailable", "unknown", None)


def instant(v):
    """Un instant ISO en secondes, ou None."""
    try:
        return int(datetime.fromisoformat(v.replace("Z", "+00:00")).timestamp())
    except (AttributeError, TypeError, ValueError):
        return None


def decimal(v, bas, haut):
    try:
        v = float(v)
    except (TypeError, ValueError):
        return None
    return v if bas <= v <= haut else None


def reconnaitre(brut):
    """Le rôle d'une entité d'après son texte brut, sans la décoder : il y en a des milliers."""
    m = re.match(rb'\{\s*"entity_id"\s*:\s*"(sensor\.[a-z0-9_]+)"', brut)
    if not m:
        return None
    nom = m[1].decode()
    if nom.endswith("_weather_alert") and b"Orages" in brut:
        return "vigilance", nom
    if b'"1_hour_forecast"' in brut:
        return "pluie", nom
    if b'"upcoming"' in brut and b'"peak_elevation"' in brut and b"CelesTrak" in brut:
        return "satellites", nom
    if b"blitzortung.org" in brut and b'"total_increasing"' in brut:
        return "foudre", nom
    if n := re.fullmatch(r"sensor\.astroweather_.*_clouds_area_(low|medium|high)", nom):
        return NUAGES[n[1]], nom
    return None


def lire_vigilance(e):
    niveau = COULEURS.get(e.get("state"))
    if not niveau:
        return None
    risques = [[n, c.lower()] for n, c in (e.get("attributes") or {}).items() if isinstance(c, str) and c.lower() in COULEURS.values() and c.lower() != "vert"]
    return {"niveau": niveau, "risques": sorted(risques, key=lambda r: -list(COULEURS.values()).index(r[1]))[:8]}


def lire_pluie(e, t):
    """Le temps prévu dans l'heure : [minutes après le relevé, texte]. None si la prévision est dépassée."""
    a = e.get("attributes") or {}
    debut, previsions = instant(a.get("forecast_time_ref")), a.get("1_hour_forecast")
    if debut is None or t - debut > PLUIE_VIEUX_S or not isinstance(previsions, dict):
        return None
    pas = [[int(m[1]), v[:60]] for c, v in previsions.items() if isinstance(v, str) and (m := re.fullmatch(r"(\d{1,2}) min", c))]
    return {"a": debut, "pas": sorted(pas)} if pas else None


def lire_passages(e, t):
    passages = []
    for p in (e.get("attributes") or {}).get("upcoming") or []:
        if not isinstance(p, dict):
            continue
        debut, fin, nom = instant(p.get("start")), instant(p.get("end")), tableaux.texte(p.get("satellite"))
        if None in (debut, fin, nom) or fin < t or fin - debut < PASSAGE_MIN_S:
            continue
        m = re.search(r" \+(\d{1,3})$", p.get("title") or "")
        passages.append({"nom": nom, "autres": int(m[1]) if m else 0, "debut": debut, "fin": fin, "iss": bool(re.match(r"ISS\b", nom)),
                         "hauteur": decimal(p.get("peak_elevation"), 0, 90), "direction": tableaux.texte(p.get("peak_direction")),
                         "eclat": decimal(p.get("magnitude"), -10, 10), "nuages": decimal(p.get("cloud_cover"), 0, 100)})
    passages.sort(key=lambda p: p["debut"])
    # Le prochain passage de l'ISS est toujours gardé, même loin dans la liste.
    iss = next((p for p in passages if p["iss"]), None)
    gardes = passages[:PASSAGES]
    return gardes if iss is None or iss in gardes else [*gardes[:-1], iss]


def lire_eclair(e):
    a = e.get("attributes") or {}
    lat, lon, t = decimal(a.get("latitude"), -90, 90), decimal(a.get("longitude"), -180, 180), instant(a.get("publication_date"))
    return None if None in (lat, lon, t) else [round(lat, 3), round(lon, 3), t]


class Maison:
    def __init__(self, horaires):
        self.horaires = horaires
        self._verrou, self._reveil = threading.Lock(), threading.Event()
        self._client, self._entites = None, {}
        self._cherche_a = self._releve_a = self._eclairs_a = 0
        self._vu, self._eclairs, self._demande = {}, None, 0

    def demarrer(self):
        threading.Thread(target=self._boucle, daemon=True).start()

    def _boucle(self):
        erreur = None
        while True:
            try:
                self.tourner(time.time())
                erreur = None
            except tableaux.Refus as e:
                self.horaires.refuser(str(e))
            except Exception as e:  # tout ceci est facultatif : le reste du radar continue
                if str(e) != erreur:
                    erreur = str(e)
                    print(f"maison : {type(e).__name__} {e}", file=sys.stderr, flush=True)
            self._reveil.wait(10)
            self._reveil.clear()

    def tourner(self, t):
        client = self.horaires.client()
        if client is not self._client:
            self._client, self._cherche_a = client, 0
            with self._verrou:
                self._entites, self._vu, self._eclairs = {}, {}, None
        if client is None:
            return
        if t - self._cherche_a >= DECOUVERTE_S:
            self._cherche_a = t - DECOUVERTE_S + PANNE_S  # un échec n'est retenté que plus tard
            trouves = {}
            for brut in client.parcourir():
                r = reconnaitre(brut)
                if r:
                    trouves.setdefault(*r)
            self._entites, self._cherche_a, self._releve_a = trouves, t, 0
        if t - self._releve_a >= RELEVE_S:
            self._releve_a = t
            vu = {role: e for role, nom in self._entites.items() if (e := client.etat(nom))}
            with self._verrou:
                self._vu = vu
        if "foudre" in self._entites and t - self._demande < DEMANDE_S and t - self._eclairs_a >= ECLAIRS_S:
            self._eclairs_a = t
            compteur = client.etat(self._entites["foudre"])
            eclairs = []
            # Le compteur à zéro dit qu'il n'y a pas d'orage : inutile de lire toutes les entités.
            if compteur and decimal(compteur.get("state"), 0, 1e9):
                for brut in client.parcourir():
                    if re.match(rb'\{\s*"entity_id"\s*:\s*"geo_location\.', brut) and b"blitzortung" in brut:
                        e = tableaux.decoder(brut)
                        if e and (x := lire_eclair(e)):
                            eclairs.append(x)
            with self._verrou:
                self._eclairs = {"a": int(t), "connecte": bool(compteur) and compteur.get("state") not in INUTILES, "eclairs": eclairs}

    def resume(self, t):
        with self._verrou:
            vu = dict(self._vu)
        r = {"vigilance": None, "pluie": None, "nuages": None, "satellites": None, "foudre": "foudre" in self._entites}
        if e := vu.get("vigilance"):
            r["vigilance"] = lire_vigilance(e)
        if e := vu.get("pluie"):
            r["pluie"] = lire_pluie(e, t)
        nuages = {c: decimal(vu[c].get("state"), 0, 100) for c in NUAGES.values() if c in vu
                  and t - (instant(vu[c].get("last_reported") or vu[c].get("last_updated")) or 0) < NUAGES_VIEUX_S}
        if len(nuages) == 3 and None not in nuages.values():
            r["nuages"] = nuages
        if (e := vu.get("satellites")) and e.get("state") != "unavailable":
            r["satellites"] = lire_passages(e, t)
        return r

    def eclairs(self, t):
        """Les éclairs de la dernière demi-heure. La première demande ne fait que lancer la lecture."""
        self._demande = t
        with self._verrou:
            e = self._eclairs if self._eclairs and t - self._eclairs["a"] < 2 * DEMANDE_S else None
        if e is None:
            self._reveil.set()
            return {"etat": "attente" if "foudre" in self._entites else "absent", "eclairs": []}
        return {"etat": "connecte" if e["connecte"] else "panne", "a": e["a"], "eclairs": e["eclairs"]}
