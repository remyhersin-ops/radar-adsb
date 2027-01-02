#!/usr/bin/env python3
"""Radar ADS-B : lit aircraft.json sur le Pi et sert la carte.

Bibliothèque standard uniquement : rien à compiler sur ARM64.
"""
import argparse
import csv
import gzip
import hashlib
import json
import math
import re
import signal
import sqlite3
import ssl
import sys
import tempfile
import threading
import time
import urllib.error
import urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, quote

import aeroports
import certificat
import maison
import maj
import ponctualite
import sauvegarde
import tableaux
from carnet import Carnet

RACINE = Path(__file__).resolve().parent
TAILLE_MAX = 16 * 1024 * 1024
DELAI_RESEAU_S = 5
ATTENTE_MAX_S = 30
# Au-delà, une position n'est plus dessinée et un avion muet disparaît.
POSITION_MAX_S = 60
AVION_MAX_S = 60
# Le Pi peut continuer à servir un fichier que son décodeur n'écrit plus.
FIGE_APRES_S = 15
# readsb écrit son fichier même quand il ne reçoit plus rien : on surveille aussi les messages.
MUET_APRES_S = 60
# Une autre source remplace une position locale quand elle est plus récente d'au moins ce délai.
PLUS_FRAIS_S = 10

FICHIERS = {
    "/": ("web/index.html", "text/html; charset=utf-8"),
    "/app.js": ("web/app.js", "text/javascript; charset=utf-8"),
    "/silhouettes.js": ("web/silhouettes.js", "text/javascript; charset=utf-8"),
    "/cocardes.js": ("web/cocardes.js", "text/javascript; charset=utf-8"),
    "/avions.js": ("web/avions.js", "text/javascript; charset=utf-8"),
    "/photos.js": ("web/photos.js", "text/javascript; charset=utf-8"),
    "/pages.js": ("web/pages.js", "text/javascript; charset=utf-8"),
    "/trace.js": ("web/trace.js", "text/javascript; charset=utf-8"),
    "/repere.js": ("web/repere.js", "text/javascript; charset=utf-8"),
    "/types.js": ("web/types.js", "text/javascript; charset=utf-8"),
    "/instruments.js": ("web/instruments.js", "text/javascript; charset=utf-8"),
    "/navigation.js": ("web/navigation.js", "text/javascript; charset=utf-8"),
    "/calques.js": ("web/calques.js", "text/javascript; charset=utf-8"),
    "/tableau.js": ("web/tableau.js", "text/javascript; charset=utf-8"),
    "/ciel.js": ("web/ciel.js", "text/javascript; charset=utf-8"),
    "/aeroport.js": ("web/aeroport.js", "text/javascript; charset=utf-8"),
    "/sante.js": ("web/sante.js", "text/javascript; charset=utf-8"),
    "/recherche.js": ("web/recherche.js", "text/javascript; charset=utf-8"),
    "/favoris.js": ("web/favoris.js", "text/javascript; charset=utf-8"),
    "/espaces.json": ("web/espaces.json", "application/json; charset=utf-8"),
    "/cockpit.js": ("web/cockpit.js", "text/javascript; charset=utf-8"),
    "/masse.js": ("web/masse.js", "text/javascript; charset=utf-8"),
    "/monde.js": ("web/monde.js", "text/javascript; charset=utf-8"),
    "/pistes.json": ("web/pistes.json", "application/json; charset=utf-8"),
    "/fond.json": ("web/fond.json", "application/json; charset=utf-8"),
    "/versions.json": ("web/versions.json", "application/json; charset=utf-8"),
    "/icone.png": ("web/icone.png", "image/png"),
    "/app.webmanifest": ("web/app.webmanifest", "application/manifest+json"),
    "/style.css": ("web/style.css", "text/css; charset=utf-8"),
    "/vendor/leaflet.js": ("web/vendor/leaflet.js", "text/javascript; charset=utf-8"),
    "/vendor/leaflet.css": ("web/vendor/leaflet.css", "text/css; charset=utf-8"),
}

# La version la plus récente est en tête de la liste.
VERSION = json.loads((RACINE / "web/versions.json").read_text(encoding="utf-8"))[0]["version"]

ESPACES = (RACINE / "web/espaces.json").stat().st_size > 1000  # vide : le calque n'est pas proposé

# Mesures techniques recopiées telles quelles quand l'avion les émet.
TECHNIQUE = ("ias", "tas", "mach", "roll", "true_heading", "wd", "ws", "oat", "nav_altitude_mcp",
             "nav_altitude_fms", "nav_heading", "mag_heading", "track_rate", "nav_qnh", "alt_geom", "geom_rate", "rssi", "messages", "nac_p")
MODES = ("autopilot", "vnav", "althold", "approach", "lnav", "tcas")

# Noms donnés en anglais par les services de trajets.
VILLES = {"Geneva": "Genève", "London": "Londres", "Barcelona": "Barcelone", "Seville": "Séville", "Lisbon": "Lisbonne",
          "Venice": "Venise", "Brussels": "Bruxelles", "Copenhagen": "Copenhague", "Vienna": "Vienne", "Warsaw": "Varsovie",
          "Athens": "Athènes", "Algiers": "Alger", "Marrakesh": "Marrakech", "Edinburgh": "Édimbourg", "Krakow": "Cracovie",
          "Kraków": "Cracovie", "Bucharest": "Bucarest", "Lille/Lesquin": "Lille", "Tangier": "Tanger", "Valencia": "Valence",
          "Palma De Mallorca": "Palma", "Palma de Mallorca": "Palma"}

HEX_VALIDE = re.compile(r"^~?[0-9a-f]{6}$")


def nombre(valeur):
    if isinstance(valeur, bool) or not isinstance(valeur, (int, float)):
        return None
    return valeur if math.isfinite(valeur) else None


def texte(valeur):
    return (valeur.strip() or None) if isinstance(valeur, str) else None


def position(objet):
    """(lat, lon, âge) si l'objet contient une position valable, sinon None."""
    if not isinstance(objet, dict):
        return None
    lat, lon = nombre(objet.get("lat")), nombre(objet.get("lon"))
    if lat is None or lon is None or abs(lat) > 90 or abs(lon) > 180:
        return None
    return lat, lon, nombre(objet.get("seen_pos")) or 0


def normaliser(brut, source, retard=0):
    """Convertit un avion du format readsb. `retard` : âge du relevé en secondes."""
    if not isinstance(brut, dict):
        return None
    code = (texte(brut.get("hex")) or "").lower()
    if not HEX_VALIDE.match(code):
        return None
    vu = (nombre(brut.get("seen")) or 0) + retard
    if vu > AVION_MAX_S:
        return None
    pos = position(brut) or position(brut.get("lastPosition"))
    alt = brut.get("alt_baro")
    avion = {
        "hex": code,
        "source": source,
        "indicatif": texte(brut.get("flight")),
        "immat": texte(brut.get("r")),
        "type": texte(brut.get("t")),
        "modele": texte(brut.get("desc")),
        "au_sol": alt == "ground",
        "altitude_ft": nombre(alt),
        "vitesse_kt": nombre(brut.get("gs")),
        "cap": nombre(brut.get("track", brut.get("calc_track"))),
        "vario_ft_min": nombre(brut.get("baro_rate")),
        "squawk": texte(brut.get("squawk")),
        "distance_nm": nombre(brut.get("r_dst")),
        "tech": {c: brut[c] for c in TECHNIQUE if nombre(brut.get(c)) is not None},
        "vu_s": round(vu, 1),
        "lat": None,
        "lon": None,
        "position_age_s": None,
        "position_recente": False,
    }
    # Absent : modes non transmis. Liste vide : transmis, aucun engagé.
    if isinstance(brut.get("nav_modes"), list):
        avion["tech"]["nav_modes"] = [m for m in MODES if m in brut["nav_modes"]]
    if pos:
        age = pos[2] + retard
        avion.update(lat=pos[0], lon=pos[1], position_age_s=round(age, 1),
                     position_recente=age <= POSITION_MAX_S)
    return avion


class Station:
    """Statistiques de réception d'une source, remises à zéro à minuit."""

    def __init__(self):
        self.jour, self.depuis = None, None
        self.vus, self.pic, self.secteurs = set(), 0, [0] * 8
        self.debit, self._messages, self._instant = None, None, None
        self.total = 0  # messages reçus depuis le démarrage, même si le compteur du récepteur repart de zéro

    def noter(self, bruts, messages=None, now=None):
        jour = time.strftime("%Y-%m-%d")
        if jour != self.jour:
            self.jour, self.depuis = jour, time.strftime("%H:%M")
            self.vus, self.pic, self.secteurs = set(), 0, [0] * 8
        recus = [b for b in bruts if isinstance(b, dict) and isinstance(b.get("hex"), str)]
        self.vus.update(b["hex"] for b in recus)
        self.pic = max(self.pic, len(recus))
        for b in recus:
            dist, cap = nombre(b.get("r_dst")), nombre(b.get("r_dir"))
            if dist is not None and cap is not None:
                s = round(cap / 45) % 8
                self.secteurs[s] = max(self.secteurs[s], dist)
        if messages is not None and now is not None:
            if self._instant is not None and now > self._instant and messages >= self._messages:
                self.debit = round((messages - self._messages) / (now - self._instant), 1)
            if self._messages is not None:
                self.total += messages - self._messages if messages >= self._messages else messages
            self._messages, self._instant = messages, now

    def resume(self):
        return {"depuis": self.depuis, "vus": len(self.vus), "pic": self.pic,
                "debit": self.debit, "secteurs_nm": [round(s, 1) for s in self.secteurs]}


def analyser(octets):
    """Lit un aircraft.json et renvoie (now, avions bruts, total de messages)."""
    donnees = json.loads(octets, parse_constant=lambda _: None)
    if not isinstance(donnees, dict) or not isinstance(donnees.get("aircraft"), list):
        raise ValueError("ce n'est pas un aircraft.json (liste « aircraft » absente)")
    return nombre(donnees.get("now")), donnees["aircraft"], nombre(donnees.get("messages"))


class SourceHTTP:
    """Interroge un aircraft.json en boucle et se reconnecte seule."""

    def __init__(self, nom, url, intervalle):
        self.nom, self.url, self.intervalle = nom, url, intervalle
        self._verrou = threading.Lock()
        self._bruts, self._now, self._change_a = [], None, None
        self._messages, self._recu_a = None, None
        self._erreur = None
        self.station = Station()
        # Réseau local : on ignore un éventuel proxy du système.
        self._ouvrir = urllib.request.build_opener(urllib.request.ProxyHandler({})).open

    def demarrer(self):
        threading.Thread(target=self._boucle, daemon=True).start()

    def relever(self):
        with self._ouvrir(self.url, timeout=DELAI_RESEAU_S) as reponse:
            octets = reponse.read(TAILLE_MAX + 1)
        if len(octets) > TAILLE_MAX:
            raise ValueError("réponse trop volumineuse")
        now, bruts, messages = analyser(octets)
        with self._verrou:
            # On compare « now » à sa valeur précédente, jamais à notre horloge :
            # celles du Pi et de la VM peuvent être décalées.
            if self._change_a is None or now is None or now != self._now:
                self._change_a = time.monotonic()
            if self._recu_a is None or messages is None or messages != self._messages:
                self._recu_a = time.monotonic()
            self._messages = messages
            self._now, self._bruts, self._erreur = now, bruts, None
            self.station.noter(bruts, messages, now)

    def _boucle(self):
        echecs = 0
        while True:
            try:
                self.relever()
                if echecs:
                    print(f"source {self.nom} : reconnectée", flush=True)
                echecs = 0
            except Exception as e:  # une source en panne ne doit jamais arrêter la boucle
                echecs += 1
                with self._verrou:
                    self._erreur = str(e) or type(e).__name__
                if echecs == 1:
                    print(f"source {self.nom} : {self._erreur}", file=sys.stderr, flush=True)
            time.sleep(min(self.intervalle * 2 ** min(echecs, 6), max(ATTENTE_MAX_S, self.intervalle))
                       if echecs else self.intervalle)

    def lire(self):
        with self._verrou:
            bruts, erreur, change_a = self._bruts, self._erreur, self._change_a
            aucun = self._messages == 0
            silence = time.monotonic() - self._recu_a if self._recu_a is not None else 0
        retard = time.monotonic() - change_a if change_a is not None else None
        if erreur:
            etat = "coupee"
        elif change_a is None:
            etat = "connexion"
        elif retard > FIGE_APRES_S:
            etat, erreur = "figee", "la source répond mais ses données ne changent plus"
        elif silence > MUET_APRES_S:
            etat, erreur = "muette", "aucun message reçu"
        elif aucun:  # le décodeur tourne, mais n'a encore rien reçu de sa source
            etat = "connexion"
        else:
            etat = "connectee"
        avions = [a for a in (normaliser(b, self.nom, retard or 0) for b in bruts) if a]
        return {"nom": self.nom, "etat": etat, "erreur": erreur,
                "age_s": None if retard is None else round(retard, 1)}, avions


class SourceDemo:
    """Rejoue un fichier enregistré : les âges restent ceux du fichier."""

    nom = "locale"

    def __init__(self, chemin):
        _, self._bruts, _ = analyser(Path(chemin).read_bytes())
        self.station = Station()
        self.station.noter(self._bruts)

    def demarrer(self):
        pass

    def lire(self):
        avions = [a for a in (normaliser(b, self.nom) for b in self._bruts) if a]
        return {"nom": self.nom, "etat": "demo", "erreur": None, "age_s": None}, avions


def completer(avion, autre):
    """Garde les données prioritaires, et ne prend dans l'autre source que ce qui manque."""
    avion["aussi"] = avion.get("aussi", []) + [autre["source"]]
    if autre["position_recente"] and (not avion["position_recente"]
                                      or avion["position_age_s"] - autre["position_age_s"] > PLUS_FRAIS_S):
        for cle in ("lat", "lon", "position_age_s", "position_recente", "distance_nm"):
            avion[cle] = autre[cle]
        avion["position_source"] = autre["source"]
    if avion["vu_s"] - autre["vu_s"] > PLUS_FRAIS_S:
        # L'antenne n'entend plus l'avion : ses dernières mesures ne valent plus celles de l'autre source.
        if autre["au_sol"] or autre["altitude_ft"] is not None:
            avion["au_sol"], avion["altitude_ft"] = autre["au_sol"], autre["altitude_ft"]
        for cle in ("vitesse_kt", "cap", "vario_ft_min", "squawk"):
            if autre[cle] is not None:
                avion[cle] = autre[cle]
        avion["tech"] = {**{c: v for c, v in avion["tech"].items() if c in ("rssi", "messages")},
                         **{c: v for c, v in autre["tech"].items() if c not in ("rssi", "messages")}}
        avion["vu_s"] = autre["vu_s"]
    for cle in ("indicatif", "immat", "type", "modele", "altitude_ft", "vitesse_kt", "cap",
                "vario_ft_min", "squawk"):
        if avion[cle] is None and not (cle == "altitude_ft" and avion["au_sol"]):
            avion[cle] = autre[cle]


def fusionner(sources):
    """Un avion par code hex ; les sources sont données par priorité décroissante."""
    etats, avions = [], {}
    for source in sources:
        etat, liste = source.lire()
        etats.append(etat)
        for avion in liste:
            connu = avions.get(avion["hex"])
            if connu is None:
                avions[avion["hex"]] = avion
            else:
                completer(connu, avion)
    return {"sources": etats, "avions": list(avions.values())}


def eloignement_km(avion, centre):
    if avion["distance_nm"] is not None:
        return avion["distance_nm"] * 1.852
    if not centre or not avion["position_recente"]:
        return None
    la, lb = math.radians(centre[0]), math.radians(avion["lat"])
    h = (math.sin((lb - la) / 2) ** 2
         + math.cos(la) * math.cos(lb) * math.sin(math.radians(avion["lon"] - centre[1]) / 2) ** 2)
    return 12742 * math.asin(min(1, math.sqrt(h)))


def sur_la_route(route, lat, lon):
    """Faux si l'avion est loin de toutes les étapes : le trajet connu n'est pas celui de ce vol."""
    def km(a, b):
        return eloignement_km({"distance_nm": None, "position_recente": True, "lat": b[0], "lon": b[1]}, a)
    points = [(a["lat"], a["lon"]) for a in route]
    if any(None in p for p in points):
        return True
    return any(km(a, (lat, lon)) + km((lat, lon), b) <= 1.15 * km(a, b) + 100 for a, b in zip(points, points[1:]))


def lire_vue(saisie):
    """(sud, ouest, nord, est) en degrés, ou None."""
    try:
        vue = [float(v) for v in saisie.split(",")]
    except ValueError:
        return None
    return vue if len(vue) == 4 and all(map(math.isfinite, vue)) else None


def alleger(trafic, centre, rayon, choisi, fiches=None, vue=None):
    """N'envoie que ce que l'écran montre : l'antenne locale, et les autres sources dans la portée choisie
    ou dans la vue (sud, ouest, nord, est) quand on regarde ailleurs.

    Les mesures techniques d'un avion du flux agrégé ne partent que s'il est sélectionné.
    """
    tous = trafic["avions"]
    gardes = []
    for a in tous:
        if a["source"] != "locale" and a["hex"] != choisi:
            km = eloignement_km(a, centre)
            dans_vue = vue and a["position_recente"] and vue[0] <= a["lat"] <= vue[2] and vue[1] <= a["lon"] <= vue[3]
            if not dans_vue and (rayon is not None or vue) and (km is None or rayon is None or km > rayon):
                continue
            a["tech"] = {}
        a["remarquable"] = fiches.genre(a["hex"]) if fiches else None
        gardes.append(a)
    compte = {s["nom"]: 0 for s in trafic["sources"]}
    for a in tous:
        for nom in (a["source"], *a.get("aussi", ())):
            compte[nom] = compte.get(nom, 0) + 1
    return {"sources": [{**s, "avions": compte[s["nom"]]} for s in trafic["sources"]],
            "total": len(tous), "avions": gardes}


class Fiches:
    """Compagnie, année, propriétaire et trajet d'un avion, cherchés seulement à la demande.

    La base (650 000 avions, triée par code hex) reste sur le disque : on y cherche par dichotomie.
    """

    def __init__(self, dossier, url_trajets=None, url_vols=None, url_routes=None):
        self.base = Path(dossier) / "aircraft.csv"
        self.url_trajets, self.url_vols, self.url_routes = url_trajets, url_vols, url_routes
        try:
            octets = (Path(dossier) / "operators.js").read_bytes()
            self.compagnies = json.loads(gzip.decompress(octets) if octets[:2] == b"\x1f\x8b" else octets)
        except (OSError, ValueError):
            self.compagnies = {}
        for c in self.compagnies.values():
            if isinstance(c, dict) and isinstance(c.get("n"), str):
                c["n"] = re.sub(r"\b(Uk|Us|Usa)\b", lambda m: m[0].upper(), c["n"])
        self._noms = {k: c["n"] for k, c in self.compagnies.items() if re.fullmatch("[A-Z]{3}", k) and isinstance(c, dict) and isinstance(c.get("n"), str)}
        self.rares = self._lire_rares(Path(dossier) / "rares.csv")
        self._trajets = {}
        self._genres = {}

    def noms_compagnies(self):
        """{"AFR": "Air France"}, d'après les trois premières lettres de l'indicatif."""
        return self._noms

    @staticmethod
    def _lire_rares(chemin):
        """{hex: (militaire, catégorie)} de la liste communautaire plane-alert-db. Facultative."""
        rares = {}
        try:
            with open(chemin, encoding="utf-8-sig", errors="replace", newline="") as f:
                for x in csv.reader(f):
                    # PIA : adresses volontairement anonymes, on ne les relie à personne.
                    if len(x) >= 10 and HEX_VALIDE.match(x[0].lower()) and x[9] != "PIA":
                        rares[x[0].lower()] = (x[5] == "Mil", sys.intern(x[9]))
        except (OSError, csv.Error):
            pass
        return rares

    def remarquable(self, code):
        """("militaire" ou "rare", catégorie), ou None pour un avion ordinaire."""
        militaire, categorie = self.rares.get(code, (False, None))
        f = self.chercher(code)
        if militaire or f.get("militaire"):
            return "militaire", categorie
        return ("rare", categorie) if categorie else None

    def genre(self, code):
        """"militaire", "rare" ou None, gardé en mémoire : demandé à chaque relevé pour tous les avions affichés."""
        if code not in self._genres:
            if len(self._genres) >= 20000:
                self._genres.clear()
            self._genres[code] = (self.remarquable(code) or (None,))[0]
        return self._genres[code]

    def chercher(self, code):
        code = code.upper().encode()
        try:
            with open(self.base, "rb") as f:
                bas, haut = 0, f.seek(0, 2)
                while bas < haut:
                    milieu = (bas + haut) // 2
                    f.seek(milieu)
                    if milieu:
                        f.readline()
                    ligne = f.readline()
                    if not ligne or ligne[:6] >= code:
                        haut = milieu
                    else:
                        bas = milieu + 1
                f.seek(bas)
                if bas:
                    f.readline()
                ligne = f.readline()
        except OSError:
            return {}
        if ligne[:6] != code:
            return {}
        c = (ligne.decode("utf-8", "replace").rstrip("\r\n").split(";") + [""] * 7)[:7]
        # « Miscode » : codes hex mal programmés, que la base marque à tort comme militaires.
        return {"immat": c[1] or None, "type": c[2] or None, "militaire": c[3][:1] == "1" and not c[6].startswith("Miscode"),
                "modele": c[4] or None, "annee": c[5] or None, "proprietaire": c[6] or None}

    @staticmethod
    def _escale(code, icao, ville, lat, lon):
        icao, ville = texte(icao), texte(ville)
        return {"code": texte(code) or icao, "icao": icao, "ville": VILLES.get(ville, ville), "lat": nombre(lat), "lon": nombre(lon)}

    @staticmethod
    def _demander_indicatif(url, indicatif):
        """La réponse d'un service qui ne reçoit que l'indicatif, ou None s'il ne le connaît pas."""
        requete = urllib.request.Request(f"{url.rstrip('/')}/{quote(indicatif, safe='')}", headers={"User-Agent": "radar-adsb"})
        try:
            with urllib.request.urlopen(requete, timeout=DELAI_RESEAU_S) as r:
                return json.loads(r.read(200_000))
        except urllib.error.HTTPError as e:
            if e.code == 404:
                return None
            raise

    def _demander_route(self, indicatif):
        """Étapes d'après hexdb.io, qui donne le nom de l'aéroport mais pas la ville."""
        reponse = self._demander_indicatif(self.url_routes, indicatif)
        return reponse and [self._escale(a.get("iata"), a.get("icao"), self._lieu(a.get("name")), a.get("latitude"), a.get("longitude"))
                            for a in reponse["airports"]]

    @staticmethod
    def _lieu(nom):
        """« Bordeaux-Merignac Airport » devient « Bordeaux-Merignac »."""
        return re.sub(r"\s*\(.*|\s+(International\s+)?Airport\b.*", "", nom) if isinstance(nom, str) else None

    def _demander_vol(self, indicatif):
        """Étapes d'après adsbdb.com, qui ne reçoit que l'indicatif. None s'il ne le connaît pas."""
        reponse = self._demander_indicatif(self.url_vols, indicatif)
        if reponse is None:
            return None
        vol = reponse["response"]["flightroute"]
        return [self._escale(a.get("iata_code"), a.get("icao_code"), a.get("municipality"), a.get("latitude"), a.get("longitude"))
                for a in (vol.get("origin"), vol.get("midpoint"), vol.get("destination")) if a]

    def _demander_trajet(self, indicatif, lat, lon):
        """Étapes d'après adsb.im, qui demande aussi la position."""
        corps = json.dumps({"planes": [{"callsign": indicatif, "lat": lat, "lng": lon}]}).encode()
        requete = urllib.request.Request(self.url_trajets, corps, {
            "Content-Type": "application/json; charset=utf-8", "User-Agent": "radar-adsb"})
        with urllib.request.urlopen(requete, timeout=DELAI_RESEAU_S) as r:
            reponse = json.loads(r.read(200_000))
        if not reponse or reponse[0].get("plausible") is False:
            return None
        return [self._escale(a.get("iata"), a.get("icao"), a.get("location"), a.get("lat"), a.get("lon"))
                for a in reponse[0].get("_airports") or []]

    def _services(self, indicatif=None, lat=None, lon=None):
        """Les services configurés, dans l'ordre où les interroger."""
        return ([lambda: self._demander_vol(indicatif)] if self.url_vols else []) \
            + ([lambda: self._demander_route(indicatif)] if self.url_routes else []) \
            + ([lambda: self._demander_trajet(indicatif, lat, lon)] if self.url_trajets else [])

    def chercher_route(self, indicatif, lat, lon, convient):
        """La première route publiée qui convient au vol. Interroge les services tant qu'aucune ne convient.

        Un indicatif peut avoir changé de ligne : chaque service n'a parfois que l'ancienne.
        """
        route, a_jour = self.route_connue(indicatif, convient)
        if a_jour:
            return route
        services = self._services(indicatif, lat, lon)
        connu = self._trajets.get(indicatif)
        if not connu or connu["fin"] <= time.monotonic():
            connu = {"demandes": 0, "routes": [], "repondu": False, "echec": False}
        connu = {**connu, "routes": list(connu["routes"])}
        while route is None and connu["demandes"] < len(services):  # on reprend après le dernier service interrogé
            demander = services[connu["demandes"]]
            connu["demandes"] += 1
            try:
                trouvee = demander()
                connu["repondu"] = True
            except Exception:  # service extérieur facultatif : la fiche s'affiche sans lui
                connu["echec"] = True
                continue
            if trouvee and len(trouvee) >= 2:
                connu["routes"].append(trouvee)
                route = trouvee if convient(trouvee) else None
        # Un service muet est rappelé vite si aucun autre n'a répondu, sinon au bout d'une heure.
        duree = 86400 if route else 6 * 3600 if not connu["echec"] else 3600 if connu["repondu"] else 300
        if len(self._trajets) > 2000:
            self._trajets.clear()
        self._trajets[indicatif] = {**connu, "fin": time.monotonic() + duree}
        return route

    def route_connue(self, indicatif, convient):
        """(route qui convient ou None, inutile de redemander), sans attendre les services extérieurs."""
        connu = self._trajets.get(indicatif)
        if not connu or connu["fin"] <= time.monotonic():
            return None, False
        route = next((r for r in connu["routes"] if convient(r)), None)
        return route, route is not None or connu["demandes"] >= len(self._services())

    def trajet(self, indicatif, lat, lon, attendre=True):
        if not indicatif or lat is None:
            return None
        def convient(route):
            return sur_la_route(route, lat, lon)
        return self.chercher_route(indicatif, lat, lon, convient) if attendre else self.route_connue(indicatif, convient)[0]

    @staticmethod
    def etapes(route, sens, oaci):
        """(cet aéroport, celui d'où l'avion vient ou vers lequel il part), ou None s'il n'y est pas dans ce sens."""
        pas = -1 if sens == "arrivee" else 1
        for i, ici in enumerate(route):
            if ici["icao"] == oaci and 0 <= i + pas < len(route) and route[i + pas]["icao"] != oaci:
                return ici, route[i + pas]
        return None

    def trajet_aeroport(self, indicatif, sens, oaci):
        """État du trajet d'un mouvement, et ses étapes si un trajet publié passe bien par l'aéroport dans ce sens."""
        if not indicatif:
            return "sans_indicatif", None
        route, a_jour = self.route_connue(indicatif, lambda r: self.etapes(r, sens, oaci))
        if route:
            return "connu", self.etapes(route, sens, oaci)
        if not a_jour:
            return "attente", None
        connu = self._trajets[indicatif]
        return "ecarte" if connu["routes"] else "inconnu" if connu["repondu"] else "indisponible", None

    def identite(self, avion):
        indicatif = avion["indicatif"] or ""
        compagnie = self.compagnies.get(indicatif[:3]) if re.match(r"^[A-Z]{3}\d", indicatif) else None
        return {**self.chercher(avion["hex"]),
                "compagnie": compagnie["n"] if compagnie else None,
                "radio": (compagnie.get("r") or None) if compagnie else None}


def rechercher(avions, saisie, centre, fiches=None, maximum=12):
    """Les avions en vol, partout, dont le vol, l'immatriculation, le type ou la compagnie correspond."""
    q = saisie.strip().lower()
    if len(q) < 2:
        return {"total": 0, "avions": []}
    compagnies = {c for c, n in fiches.noms_compagnies().items() if q in n.lower()} if fiches else set()
    trouves = []
    for a in avions:
        vol, immat = (a["indicatif"] or "").lower(), (a["immat"] or "").lower()
        exact = q in (vol, immat, immat.replace("-", ""), a["hex"], (a["type"] or "").lower())
        compagnie = vol[:3].upper() in compagnies and vol[3:4].isdigit()
        if exact or compagnie or any(q in x for x in (vol, immat, immat.replace("-", ""), (a["type"] or "").lower(), (a["modele"] or "").lower())) or a["hex"].startswith(q):
            km = eloignement_km(a, centre)
            trouves.append((not exact, not a["position_recente"], km is None, km or 0, a["hex"], a))
    trouves.sort(key=lambda x: x[:5])
    gardes = [x[5] for x in trouves[:maximum]]
    for a in gardes:
        a["tech"] = {}
        a["remarquable"] = fiches.genre(a["hex"]) if fiches else None
    return {"total": len(trouves), "avions": gardes}


def memoire_mo():
    try:
        lignes = Path("/proc/self/status").read_text().splitlines()
        return round(next(int(x.split()[1]) for x in lignes if x.startswith("VmRSS")) / 1024)
    except (OSError, StopIteration, ValueError):
        return None


DEMARRAGE = time.monotonic()


def etat_station(sources, carnet=None):
    lignes = []
    for source in sources:
        etat, avions = source.lire()
        lignes.append({**etat, **source.station.resume(), "avions": len(avions),
                       "positions": sum(a["position_recente"] for a in avions)})
    return {"sources": lignes, "memoire_mo": memoire_mo(), "marche_s": round(time.monotonic() - DEMARRAGE),
            "sauvegarde": sauvegarde.lire_etat(Path(carnet.chemin).parent) if carnet else None}


class Serveur(ThreadingHTTPServer):
    daemon_threads = True

    def handle_error(self, request, client_address):
        # Un navigateur qui coupe la connexion n'est pas une erreur : rien dans le journal.
        if not isinstance(sys.exc_info()[1], (ConnectionError, TimeoutError, ssl.SSLError)):
            super().handle_error(request, client_address)


def securiser(serveur, dossier):
    """Passe un serveur en https. Le certificat suivant est chargé tout seul quand son tour vient."""
    contexte = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)

    def charger():
        fichier = certificat.actuel(dossier)
        if not fichier:
            raise OSError("certificat absent")
        contexte.load_cert_chain(fichier, Path(dossier) / "serveur.key")

    def veiller():
        while True:
            time.sleep(86400)
            try:
                charger()
            except OSError as e:
                print(f"adresse sécurisée : {e}", file=sys.stderr, flush=True)

    charger()
    # La négociation se fait dans le fil de chaque client : un client lent ne bloque pas les autres.
    serveur.socket = contexte.wrap_socket(serveur.socket, server_side=True, do_handshake_on_connect=False)
    threading.Thread(target=veiller, daemon=True).start()


def creer_serveur(adresse, port, sources, carte, fiches=None, carnet=None, racine=None, guichet=None, horaires=None, chez=None, ponctuels=None):
    contenus = {url: ((RACINE / chemin).read_bytes(), mime)
                for url, (chemin, mime) in FICHIERS.items()}
    if racine:  # certificat public à installer sur le téléphone ; la clé, elle, n'est jamais servie
        contenus["/radar-adsb.cer"] = (racine, "application/x-x509-ca-cert")
    # Fichiers fixes : compressés une fois pour toutes, et renvoyés au navigateur seulement s'ils ont changé.
    marques = {url: '"%s"' % hashlib.sha256(corps).hexdigest()[:20] for url, (corps, _) in contenus.items()}
    contenus = {url: (corps if mime.startswith("image/") else gzip.compress(corps, 6), corps if len(corps) < 200_000 else None, mime)
                for url, (corps, mime) in contenus.items()}
    copie_en_cours = threading.Lock()
    terrains = aeroports.Aeroports(RACINE / "aeroports.csv.gz")

    class Requete(BaseHTTPRequestHandler):
        protocol_version = "HTTP/1.1"
        timeout = 20

        def do_GET(self):
            chemin, _, suite = self.path.partition("?")
            if chemin == "/api/avions":
                demande = parse_qs(suite)
                try:
                    rayon = float(demande["rayon"][0])
                except (KeyError, ValueError):
                    rayon = None
                self._json({**alleger(fusionner(sources), carte.get("centre"), rayon, demande.get("choisi", [""])[0], fiches,
                                      lire_vue(demande.get("vue", [""])[0])),
                            "qnh": carnet.qnh(time.time()) if carnet else None})
            elif chemin == "/api/recherche":
                self._json(rechercher(fusionner(sources)["avions"], parse_qs(suite).get("q", [""])[0][:40], carte.get("centre"), fiches))
            elif fiches and chemin == "/api/compagnies":
                self._json(fiches.noms_compagnies())
            elif carnet and chemin == "/api/couloirs":
                self._json(carnet.couloirs())
            elif carnet and chemin == "/api/brouillage":
                self._json(carnet.brouillage.resume(time.time()))
            elif carnet and chemin == "/api/favoris":
                self._json({"favoris": list(carnet.favoris.values())})
            elif carnet and chemin == "/api/portee":
                try:
                    hauteur = int(parse_qs(suite)["hauteur"][0])
                except (KeyError, ValueError):
                    hauteur = 10
                self._json(carnet.comparer_portee(min(200, max(1, hauteur))))
            elif m := re.fullmatch(r"/api/terrain/([A-Z]{4})(/meteo|/tableau|/ponctualite)?", chemin):
                a = terrains.fiche(m[1])
                if a is None:
                    self._introuvable()
                elif m[2] == "/tableau":
                    self._json({"fuseau": a["fuseau"], "ici": {"code": a["iata"] or a["oaci"], "ville": VILLES.get(a["ville"], a["ville"]), "oaci": a["oaci"]}, **horaires.tableau((a["iata"], a["oaci"]), time.time(), fusionner(sources)["avions"], bool(parse_qs(suite).get("passe")))}
                               if horaires else {"etat": "absent"})
                elif m[2] == "/ponctualite":
                    self._json(ponctuels.resume((a["iata"], a["oaci"]), time.time()) if ponctuels else {"depuis": None})
                elif m[2]:
                    self._json(terrains.meteo(m[1], time.time()))
                else:
                    if carnet and carnet.aeroport and carnet.aeroport.oaci == m[1]:
                        a["nom"] = carnet.aeroport.nom  # le même nom que dans sa page
                    a["ville"] = VILLES.get(a["ville"], a["ville"])
                    self._json({"aeroport": a, "autour": aeroports.autour(a, fusionner(sources)["avions"])})
            elif chemin == "/api/ciel":
                t = time.time()
                self._json({**(chez.resume(t) if chez else {}), "metar": carnet.nuages(t) if carnet else None})
            elif chez and chemin == "/api/eclairs":
                self._json(chez.eclairs(time.time()))
            elif chemin == "/api/station":
                self._json(etat_station(sources, carnet))
            elif chemin.startswith(("/api/fiche/", "/api/trajet/")):
                genre, code = chemin[5:].lower().split("/", 1)
                avion = next((a for a in fusionner(sources)["avions"] if a["hex"] == code), None)
                note = carnet.avion(code) if carnet and HEX_VALIDE.match(code) else None
                if avion is None and fiches and (note or (HEX_VALIDE.match(code) and fiches.chercher(code))):
                    # Avion déjà parti, consulté depuis le carnet, le journal ou le replay.
                    avion = {"hex": code, "indicatif": note and note["indicatif"], "lat": None, "lon": None}
                if avion and fiches and genre == "trajet":
                    self._json({"trajet": fiches.trajet(avion["indicatif"], avion["lat"], avion["lon"])})
                elif avion and fiches:
                    # Le trajet vient d'un service extérieur parfois lent : la fiche ne l'attend pas.
                    self._json({**fiches.identite(avion), "trajet": fiches.trajet(avion["indicatif"], avion["lat"], avion["lon"], False), "carnet": note and {**note, "jours": carnet.jours_de(code)},
                                "remarquable": fiches.genre(code), "direct": "source" in avion})
                else:
                    self._introuvable()
            elif carnet and chemin == "/api/carnet":
                self._json(carnet.avions())
            elif carnet and chemin == "/api/bilan":
                self._json(carnet.bilan(parse_qs(suite).get("mois", [None])[0]))
            elif carnet and re.fullmatch(r"/api/trace/[0-9a-f]{6}", chemin):
                self._json(carnet.trace(chemin[11:], time.time()))
            elif carnet and chemin == "/api/sauvegarde":
                self._telecharger()
            elif carnet and chemin == "/api/journal":
                self._json(carnet.journal())
            elif carnet and chemin == "/api/sante":
                self._json(carnet.sante(time.time()))
            elif carnet and chemin == "/api/statistiques":
                self._json(carnet.statistiques(time.time()))
            elif guichet and chemin == "/api/maj":
                self._json(guichet.resume(suite == "verifier"))
            elif carnet and chemin == "/api/records":
                self._json(carnet.tableau())
            elif carnet and chemin == "/api/replay":
                self._json(carnet.resume_replay())
            elif carnet and re.fullmatch(r"/api/replay/\d{9,11}", chemin):
                self._repondre(200, carnet.heure_replay(int(chemin[12:])), "application/json; charset=utf-8")
            elif carnet and chemin == "/api/aeroport":
                self._json(carnet.mouvements(time.time()))
            elif chemin == "/api/config":
                self._json({**carte, "version": VERSION, "espaces": ESPACES})
            elif chemin in contenus:
                self._fichier(chemin)
            else:
                self._introuvable()

        def do_POST(self):
            # Le type JSON est exigé : un autre site ouvert dans le navigateur ne peut pas l'envoyer à notre place.
            try:
                taille = int(self.headers.get("Content-Length", ""))
            except ValueError:
                taille = -1
            self.close_connection = True
            if not (carnet and self.path == "/api/favoris" or guichet and self.path == "/api/maj"):
                self._introuvable()
            elif self.headers.get_content_type() != "application/json" or not 0 < taille <= 2000:
                self._repondre(400, b"Demande refus\xc3\xa9e", "text/plain; charset=utf-8")
            elif self.path == "/api/maj":
                try:
                    guichet.demander(json.loads(self.rfile.read(taille))["code"])
                except PermissionError as e:
                    self._repondre(403, str(e).encode(), "text/plain; charset=utf-8")
                except (ValueError, KeyError, TypeError):
                    self._repondre(400, "Demande refusée".encode(), "text/plain; charset=utf-8")
                except OSError:
                    self._repondre(503, "La demande n'a pas pu être enregistrée.".encode(), "text/plain; charset=utf-8")
                else:
                    self._json({"demandee": True})
            else:
                try:
                    d = json.loads(self.rfile.read(taille))
                    carnet.choisir_favori(d["genre"], d["cle"], d.get("nom"), d["oui"], time.time())
                except (ValueError, KeyError, TypeError, AttributeError) as e:
                    self._repondre(400, (str(e) if type(e) is ValueError else "favori non reconnu").encode(), "text/plain; charset=utf-8")
                except sqlite3.Error:
                    self._repondre(503, "Le carnet ne répond pas".encode(), "text/plain; charset=utf-8")
                else:
                    self._json({"favoris": list(carnet.favoris.values())})

        def _fichier(self, chemin):
            compact, corps, mime = contenus[chemin]
            image = mime.startswith("image/")
            if self.headers.get("If-None-Match", "").removeprefix("W/") == marques[chemin]:
                self.send_response(304)
                self.send_header("ETag", marques[chemin])
                self.send_header("Cache-Control", "no-cache")
                self.end_headers()
                return
            gz = not image and "gzip" in self.headers.get("Accept-Encoding", "")
            if gz or image:
                corps = compact
            elif corps is None:  # les gros fichiers ne restent en mémoire que compressés
                corps = gzip.decompress(compact)
            self.send_response(200)
            if gz:
                self.send_header("Content-Encoding", "gzip")
            self.send_header("Vary", "Accept-Encoding")
            self.send_header("ETag", marques[chemin])
            self.send_header("Content-Type", mime)
            self.send_header("Content-Length", str(len(corps)))
            self.send_header("Cache-Control", "no-cache")
            self.send_header("X-Content-Type-Options", "nosniff")
            self.end_headers()
            self.wfile.write(corps)

        def _telecharger(self):
            """Une copie du carnet à garder sur son téléphone ou son PC. Une seule à la fois."""
            with copie_en_cours, tempfile.TemporaryDirectory() as d:
                copie = Path(d) / sauvegarde.nom_copie()
                sauvegarde.copier(carnet.chemin, copie)
                corps = copie.read_bytes()
            self._repondre(200, corps, "application/octet-stream", copie.name)

        def _introuvable(self):
            self._repondre(404, b"Introuvable", "text/plain; charset=utf-8")

        def _json(self, objet):
            corps = json.dumps(objet, ensure_ascii=False, separators=(",", ":")).encode()
            self._repondre(200, corps, "application/json; charset=utf-8")

        def _repondre(self, code, corps, mime, fichier=None):
            compresse = not fichier and len(corps) > 2000 and "gzip" in self.headers.get("Accept-Encoding", "")
            if compresse:
                corps = gzip.compress(corps, 1)
            self.send_response(code)
            if compresse:
                self.send_header("Content-Encoding", "gzip")
            if fichier:
                self.send_header("Content-Disposition", f'attachment; filename="{fichier}"')
            self.send_header("Content-Type", mime)
            self.send_header("Content-Length", str(len(corps)))
            self.send_header("Cache-Control", "no-cache")
            self.send_header("X-Content-Type-Options", "nosniff")
            self.end_headers()
            self.wfile.write(corps)

        def log_message(self, *_):
            pass

    return Serveur((adresse, port), Requete)


def lire_config(chemin):
    config = json.loads(Path(chemin).read_text(encoding="utf-8"))
    port = config.get("ecoute_port")
    if not config.get("ecoute_adresse"):
        raise ValueError("« ecoute_adresse » n'est pas renseignée")
    if isinstance(port, bool) or not isinstance(port, int) or not 0 < port < 65536:
        raise ValueError("« ecoute_port » doit être un nombre entre 1 et 65535")
    sur = config.get("https_port")
    if sur is not None and (isinstance(sur, bool) or not isinstance(sur, int) or not 0 < sur < 65536):
        raise ValueError("« https_port » doit être un nombre entre 1 et 65535, ou null")
    centre = config.get("carte", {}).get("centre")
    if centre is not None and position(dict(zip(("lat", "lon"), centre))) is None:
        raise ValueError("« carte.centre » doit être de la forme [latitude, longitude]")
    for cle in ("source_locale", "source_agregee"):
        source = config.get(cle) or {}
        if (nombre(source.get("intervalle_s", 2)) or 0) < 0.5:
            raise ValueError(f"« {cle}.intervalle_s » doit valoir au moins 0.5")
        url = source.get("url")
        if url and not str(url).startswith(("http://", "https://", "file:///")):
            raise ValueError(f"« {cle}.url » doit commencer par http:// ou file:///")
    return config


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--config", required=True)
    p.add_argument("--demo", metavar="FICHIER", help="rejoue un aircraft.json enregistré, sans le Pi")
    args = p.parse_args()
    try:
        config = lire_config(args.config)
        locale = config.get("source_locale") or {}
        if args.demo:
            sources = [SourceDemo(args.demo)]
        else:
            # L'ordre donne la priorité : le local d'abord.
            agregee = config.get("source_agregee") or {}
            sources = [SourceHTTP(nom, s["url"], s.get("intervalle_s", 2))
                       for nom, s in (("locale", locale), (agregee.get("nom") or "agrégée", agregee))
                       if s.get("url")]
        fiches = Fiches(config.get("dossier_bases") or RACINE, config.get("trajets_url"), config.get("vols_url"), config.get("routes_url"))
        carnet = None
        if config.get("dossier_donnees") and locale.get("url") and not args.demo:
            carnet = Carnet(Path(config["dossier_donnees"]) / "carnet.db", sources, fusionner, fiches,
                            config.get("aeroport"), config.get("replay_jours", 7), config.get("carte", {}).get("centre"))
        # Les tableaux apparaissent quand « radar-homeassistant configurer » a été lancé.
        horaires = chez = ponctuels = None
        if carnet:
            ponctuels = ponctualite.Ponctualite(carnet._base)
            ici = aeroports.Aeroports(RACINE / "aeroports.csv.gz").fiche(carnet.aeroport.oaci) if carnet.aeroport else None
            horaires = tableaux.Tableaux(Path(args.config).with_name(tableaux.ACCES.name), VILLES, [c for c in (ici["iata"], ici["oaci"]) if c] if ici else (), carnet.entendus, carnet.passes,
                                         Path(config["dossier_donnees"]) / "annonces.json", ponctuels.noter)
            chez = maison.Maison(horaires)
            carnet.horaires, carnet.code_ici = horaires, ici and ici["iata"]
        # Le bouton de mise à jour n'existe que si l'installateur a préparé le code et la tâche root.
        code = Path(args.config).parent / "code-maj"
        guichet = maj.Guichet(VERSION, code) if carnet and code.exists() and Path(carnet.chemin).parent == maj.DEMANDE.parent else None
        carte, racine = config.get("carte", {}), None
        if config.get("aeroport"):
            carte["aeroport"] = {c: config["aeroport"][c] for c in ("oaci", "altitude_ft", "pistes")}
        sur, dossier = config.get("https_port"), Path(args.config).parent / "certificat"
        serveur_sur = None
        if sur and certificat.adresse(dossier):
            try:  # sans adresse sécurisée, l'application marche quand même
                racine = (dossier / "racine.cer").read_bytes()
                serveur_sur = creer_serveur(config["ecoute_adresse"], sur, sources, carte, fiches, carnet, racine, guichet, horaires, chez, ponctuels)
                securiser(serveur_sur, dossier)
                carte["adresse_sure"] = f"https://{certificat.adresse(dossier)}:{sur}/"
            except OSError as e:
                print(f"Adresse sécurisée indisponible : {e}", file=sys.stderr, flush=True)
                if serveur_sur:
                    serveur_sur.server_close()
                serveur_sur = racine = None
        serveur = creer_serveur(config["ecoute_adresse"], config["ecoute_port"], sources, carte, fiches, carnet, racine, guichet, horaires, chez, ponctuels)
    except (OSError, ValueError, KeyError, sqlite3.Error) as e:
        sys.exit(f"Démarrage impossible : {e}")
    for source in sources:
        source.demarrer()
    if carnet:
        carnet.demarrer()
        horaires.demarrer()
        chez.demarrer()
    signal.signal(signal.SIGTERM, lambda *_: sys.exit(0))
    print(f"Radar ADS-B {VERSION} à l'écoute sur {config['ecoute_adresse']}:{config['ecoute_port']}", flush=True)
    if serveur_sur:
        threading.Thread(target=serveur_sur.serve_forever, daemon=True).start()
        print(f"Adresse sécurisée : {carte['adresse_sure']}", flush=True)
    try:
        serveur.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        if carnet:
            carnet.ecrire(time.time(), fermer=True)


if __name__ == "__main__":
    main()
