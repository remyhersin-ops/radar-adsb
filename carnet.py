"""Mémoire du radar : avions captés, records, traces pour le replay, mouvements de l'aéroport.

Une base SQLite, écrite une fois par minute pour ménager le disque.
"""
import json
import math
import re
import sqlite3
import statistics
import sys
import threading
import time
import urllib.request
import zlib
from datetime import datetime, timedelta, timezone
from pathlib import Path

import calques
import croisements
import relief

PAS_S = 5             # rythme d'observation
IMAGE_S = 10          # une image du trafic pour le replay
ECRITURE_S = 60
PASSAGE_S = 30 * 60   # au-delà de cette absence, c'est un nouveau passage
METEO_S = 15 * 60
KM = 1.852
IMAGES_MAX = 360      # une heure de replay gardée en mémoire si le disque refuse l'écriture
URGENCES = ("7500", "7600", "7700")
JOURNAL_JOURS = 365
COMPLETER_S = 15 * 60  # un indicatif entendu dans ce délai appartient encore au même décollage ou atterrissage
TOUCHER_KM = 0.35      # les roues touchent environ 350 m après le seuil
FINALE_S = 4 * 60      # une remontée dans ce délai après une approche est une remise de gaz, pas un nouveau vol
TRACE_S = 3600
CHALEUR_MOIS = 3       # mois de couloirs gardés, mois en cours compris
PORTEE_JOURS = 30
BROUILLAGE_S = 30
FAVORIS_MAX = 200
SANTE_JOURS = 400
COUPURE_S = 60         # plus court, ce n'est qu'un hoquet du réseau
VOL = re.compile(r"^[A-Z]{3}\d")

SCHEMA = """
CREATE TABLE IF NOT EXISTS avions(hex TEXT PRIMARY KEY, immat TEXT, type TEXT, modele TEXT, compagnie TEXT,
  indicatif TEXT, militaire INT, premiere INT, derniere INT, passages INT, km_min REAL, alt_max INT);
CREATE TABLE IF NOT EXISTS vus(jour TEXT, hex TEXT, PRIMARY KEY(jour, hex)) WITHOUT ROWID;
CREATE INDEX IF NOT EXISTS vus_hex ON vus(hex);
CREATE TABLE IF NOT EXISTS jours(jour TEXT PRIMARY KEY, avions INT);
CREATE TABLE IF NOT EXISTS records(nom TEXT PRIMARY KEY, valeur REAL, hex TEXT, indicatif TEXT, type TEXT, t INT);
CREATE TABLE IF NOT EXISTS images(t INTEGER PRIMARY KEY, n INT, d BLOB);
CREATE TABLE IF NOT EXISTS mouvements(t INT, sens TEXT, hex TEXT, indicatif TEXT, immat TEXT, type TEXT,
  compagnie TEXT, piste TEXT, code TEXT, ville TEXT);
CREATE INDEX IF NOT EXISTS mouvements_t ON mouvements(t);
CREATE TABLE IF NOT EXISTS journal(hex TEXT, genre TEXT, debut INT, fin INT, indicatif TEXT, immat TEXT, type TEXT,
  modele TEXT, exploitant TEXT, categorie TEXT, source TEXT, km_min REAL, altitude INT, PRIMARY KEY(hex, genre, debut));
CREATE INDEX IF NOT EXISTS journal_debut ON journal(debut);
CREATE TABLE IF NOT EXISTS favoris(genre TEXT, cle TEXT, nom TEXT, depuis INT, PRIMARY KEY(genre, cle));
CREATE TABLE IF NOT EXISTS chaleur(mois TEXT, etage INT, x INT, y INT, n INT, PRIMARY KEY(mois, etage, x, y)) WITHOUT ROWID;
CREATE TABLE IF NOT EXISTS portee(jour TEXT, niveau INT, azimut INT, km REAL, PRIMARY KEY(jour, niveau, azimut)) WITHOUT ROWID;
CREATE TABLE IF NOT EXISTS sante(heure INTEGER PRIMARY KEY, messages INT, actif REAL, coupe REAL, avions REAL, signal REAL, mesures INT);
CREATE TABLE IF NOT EXISTS coupures(debut INTEGER PRIMARY KEY, fin INT, etat TEXT);
CREATE TABLE IF NOT EXISTS heures(heure INTEGER PRIMARY KEY, avions INT);
CREATE TABLE IF NOT EXISTS brouillage(bloc INTEGER PRIMARY KEY, d BLOB);
"""
CHAMPS = ("hex", "immat", "type", "modele", "compagnie", "indicatif", "militaire", "premiere", "derniere",
          "passages", "km_min", "alt_max")
EVENEMENT = ("hex", "genre", "debut", "fin", "indicatif", "immat", "type", "modele", "exploitant", "categorie",
             "source", "km_min", "altitude")
# Au-delà de ces valeurs, c'est un message mal décodé et non un record.
PLAFONDS = {"loin": 600, "haut": 60000, "rapide": 1300}


def jour_de(t):
    return time.strftime("%Y-%m-%d", time.localtime(t))


def ecart(a, b):
    return (a - b + 180) % 360 - 180


def plan(lat, lon, lat0, lon0):
    """Coordonnées locales en km (est, nord) : suffisant à moins de 50 km."""
    return (lon - lon0) * 111.195 * math.cos(math.radians(lat0)), (lat - lat0) * 111.195


def lire_metar(ligne):
    """Extrait d'un METAR ce que la page affiche ; tout le reste est ignoré."""
    m = {"brut": ligne.strip(" =\r\n"), "vent_de": None, "vent_kt": None, "rafales_kt": None,
         "visibilite_m": None, "temp": None, "rosee": None, "qnh": None, "nuages": [], "temps": [], "t": None}
    corps = re.split(r"\s(?:RMK|TEMPO|BECMG|NOSIG)\b", m["brut"])[0]
    if h := re.search(r"\b(\d{2})(\d{2})(\d{2})Z\b", corps):
        m["heure"] = f"{h[2]}:{h[3]}"
        m["jour"] = int(h[1])
    if v := re.search(r"\b(\d{3}|VRB)(\d{2,3})(?:G(\d{2,3}))?(KT|MPS)\b", corps):
        k = 1.944 if v[4] == "MPS" else 1
        m["vent_de"] = None if v[1] == "VRB" else int(v[1])
        m["vent_kt"] = round(int(v[2]) * k)
        m["rafales_kt"] = round(int(v[3]) * k) if v[3] else None
    if "CAVOK" in corps:
        m["visibilite_m"] = 10000
    elif v := re.search(r"\s(\d{4})(?:NDV)?(?=\s)", corps):
        m["visibilite_m"] = min(10000, int(v[1]))
    elif v := re.search(r"\s(?:(\d+) )?[MP]?(\d+)(?:/(\d+))?SM\b", corps):  # États-Unis et Canada : en milles
        m["visibilite_m"] = min(10000, round(1609 * (int(v[1] or 0) + int(v[2]) / max(1, int(v[3] or 1)))))
    if v := re.search(r"\s(M?\d{2})/(M?\d{2})?(?=\s|$)", corps):
        lire = lambda s: int(s.replace("M", "-")) if s else None
        m["temp"], m["rosee"] = lire(v[1]), lire(v[2])
    if v := re.search(r"\bQ(\d{4})\b", corps):
        m["qnh"] = int(v[1])
    elif v := re.search(r"\bA(\d{4})\b", corps):  # en centièmes de pouce de mercure
        m["qnh"] = round(int(v[1]) * .338639)
    m["nuages"] = [[a, int(b) * 100] for a, b in re.findall(r"\b(FEW|SCT|BKN|OVC|VV)(\d{3})", corps)]
    m["temps"] = re.findall(r"(?<=\s)([+-]?(?:VC)?(?:TS|SH|FZ|DR|BL|MI|BC|PR)?(?:DZ|RA|SN|SG|PL|GR|GS|BR|FG|HZ|FU|DU|SA|SQ|TS)+)(?=\s)", corps)
    return m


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


class Aeroport:
    """Reconnaît atterrissages et décollages : avion bas, dans l'axe d'une piste, en descente ou en montée."""

    def __init__(self, conf):
        self.nom, self.oaci, self.altitude = conf["nom"], conf["oaci"], conf["altitude_ft"]
        self.pistes = []
        for p in conf["pistes"]:
            (na, a), (nb, b) = ((e["nom"], e["seuil"]) for e in p)
            for nom, de, vers in ((na, a, b), (nb, b, a)):
                x, y = plan(*vers, *de)
                self.pistes.append({"nom": nom, "seuil": de, "cap": math.degrees(math.atan2(x, y)) % 360,
                                    "km": math.hypot(x, y)})

    def reconnaitre(self, a, qnh):
        if a["lat"] is None or a["position_age_s"] > 15 or None in (a["altitude_ft"], a["cap"], a["vario_ft_min"]):
            return None
        hauteur = a["altitude_ft"] + ((qnh or 1013) - 1013) * 27 - self.altitude
        if not -300 < hauteur < 5000:
            return None
        for p in self.pistes:
            if abs(ecart(a["cap"], p["cap"])) > 15:
                continue
            x, y = plan(a["lat"], a["lon"], *p["seuil"])
            c = math.radians(p["cap"])
            le_long, travers = x * math.sin(c) + y * math.cos(c), abs(x * math.cos(c) - y * math.sin(c))
            # Pente normale : 170 ft par km avant le seuil.
            if a["vario_ft_min"] < -200 and -14 < le_long < 0.5 and travers < 0.4 + 0.05 * abs(le_long) \
                    and hauteur < 400 + 270 * max(0, -le_long):
                return "arrivee", p["nom"]
            if a["vario_ft_min"] > 400 and 0.5 < le_long < p["km"] + 9 and travers < 0.8:
                return "depart", p["nom"]
        return None

    def toucher_dans(self, a, piste):
        """Secondes entre la position de l'avion et le toucher des roues, à sa vitesse actuelle."""
        p = next(p for p in self.pistes if p["nom"] == piste)
        x, y = plan(a["lat"], a["lon"], *p["seuil"])
        c = math.radians(p["cap"])
        vitesse = a["vitesse_kt"] if a["vitesse_kt"] and a["vitesse_kt"] > 40 else 130
        return max(0, TOUCHER_KM - x * math.sin(c) - y * math.cos(c)) / (vitesse * KM / 3600)


class Carnet:
    def __init__(self, chemin, sources, fusionner, fiches, aeroport=None, jours=7, centre=None):
        self.chemin, self.sources, self.fusionner, self.fiches = str(chemin), sources, fusionner, fiches
        self.jours, self.centre = jours, centre
        self.relief = relief.Relief(centre, Path(chemin).parent)
        self.aeroport = Aeroport(aeroport) if aeroport else None
        self.meteo, self._meteo_a = None, None
        self.horaires, self.code_ici = None, None  # tableaux de Home Assistant, facultatifs
        self._verrou = threading.Lock()
        self._en_vue, self._precedent, self._approches, self._derniers = {}, {}, {}, {}
        self._images, self._mouvements, self._vus, self._sales = [], [], set(), {}
        self._image_a = self._ecrit_a = 0
        self._purge = None
        Path(self.chemin).parent.mkdir(parents=True, exist_ok=True)
        with self._base() as db:
            db.execute("PRAGMA journal_mode=WAL")
            db.executescript(SCHEMA)
            self.records = {n: {"valeur": v, "hex": h, "indicatif": i, "type": ty, "t": t}
                            for n, v, h, i, ty, t in db.execute("SELECT * FROM records")}
            # Un redémarrage ne commence pas un nouveau passage pour les avions encore là.
            self._en_vue = {h: {"t": t} for h, t in db.execute(
                "SELECT hex, derniere FROM avions WHERE derniere > (SELECT MAX(derniere) FROM avions) - ?", (PASSAGE_S,))}
            self._evenements = {(x[0], x[1]): dict(zip(EVENEMENT, x)) for x in db.execute(
                f"SELECT {','.join(EVENEMENT)} FROM journal WHERE fin > (SELECT MAX(fin) FROM journal) - ? ORDER BY debut",
                (PASSAGE_S,))}
            self.favoris = {(g, c): {"genre": g, "cle": c, "nom": n, "depuis": d} for g, c, n, d in db.execute("SELECT * FROM favoris")}
            self.brouillage = calques.Brouillage(db.execute("SELECT bloc, d FROM brouillage"))
            # Première fois : les couloirs et la portée partent du replay déjà enregistré.
            self._a_reprendre = not db.execute("SELECT 1 FROM portee LIMIT 1").fetchone()
        db.close()
        self._chaleur, self._portee, self._cases = {}, {}, {}
        self._sante, self._sante_a, self._coupure, self._coupures = {}, None, None, {}
        self._croisements = croisements.Croisements()
        self._maneges, self._brouillage_a, self._brouillage_ecrit_a = calques.Maneges(), 0, 0
        self._records_sales = set()
        self._evenements_sales, self._codes_urgence = set(), {}
        self._sans_indicatif, self._complements = {}, []
        self._finales, self._requalifies = {}, []

    def _base(self):
        db = sqlite3.connect(self.chemin, timeout=20)
        db.execute("PRAGMA synchronous=NORMAL")
        return db

    # --- Observation -----------------------------------------------------------------------------
    def demarrer(self):
        threading.Thread(target=self._boucle, daemon=True).start()
        if self.aeroport:
            threading.Thread(target=self._boucle_meteo, daemon=True).start()
            threading.Thread(target=self._boucle_trajets, daemon=True).start()
        threading.Thread(target=self.relief.boucle, daemon=True).start()
        threading.Thread(target=self._boucle_heures, daemon=True).start()

    def reprendre_jours(self):
        """Une seule fois : retrouve les jours de passage d'avant leur conservation, d'après le carnet et le replay."""
        if self._lire("PRAGMA user_version")[0][0] >= 1:
            return
        jours = {(jour_de(t), code) for code, a, b in self._lire("SELECT hex, premiere, derniere FROM avions") for t in (a, b)}
        connus = {code for _, code in jours}
        # Une image toutes les deux minutes suffit : un avion reste en vue plus longtemps.
        for (t,) in self._lire("SELECT MIN(t) FROM images GROUP BY t/120"):
            for (d,) in self._lire("SELECT d FROM images WHERE t=?", t):
                jours |= {(jour_de(t), a[0]) for a in json.loads(zlib.decompress(d)) if a[0] in connus}
            time.sleep(0.002)
        db = self._base()
        try:
            with db:
                db.executemany("INSERT OR IGNORE INTO vus VALUES(?,?)", jours)
                db.execute("PRAGMA user_version=1")
        finally:
            db.close()

    def _boucle(self):
        erreur = None
        try:
            self.reprendre_jours()
        except Exception as e:  # nouvel essai au prochain démarrage
            print(f"jours de passage : {type(e).__name__} {e}", file=sys.stderr, flush=True)
        if self._a_reprendre and self.centre:
            threading.Thread(target=self._reprendre_calques, args=(time.time(),), daemon=True).start()
        while True:
            try:
                self.observer(time.time())
                erreur = None
            except Exception as e:  # un disque plein ne doit pas arrêter la carte
                if str(e) != erreur:
                    erreur = str(e)
                    print(f"carnet : {type(e).__name__} {e}", file=sys.stderr, flush=True)
            time.sleep(PAS_S)

    def _reprendre_calques(self, fin):
        try:
            self.reprendre_calques(fin, .01)
        except Exception as e:  # les calques se rempliront avec les prochains avions
            print(f"calques : {type(e).__name__} {e}", file=sys.stderr, flush=True)

    def reprendre_calques(self, fin, pause=0):
        """Couloirs et portée d'après le replay, pour ne pas partir d'une carte vide."""
        chaleur, portee, cases, avant = {}, {}, {}, {}
        for (t,) in self._lire("SELECT t FROM images WHERE t<? ORDER BY t", int(fin)):
            for (d,) in self._lire("SELECT d FROM images WHERE t=?", t):
                cases = {c: x for c, x in cases.items() if t - x[1] < 600}
                precedent, avant = avant, {}
                for code, _, _, lat, lon, alt, *_ in json.loads(zlib.decompress(d)):
                    if code[0] == "~" or not isinstance(alt, (int, float)):
                        continue
                    km = relief.TERRE_KM * math.radians(1) * math.hypot(lat - self.centre[0], (lon - self.centre[1]) * math.cos(math.radians((lat + self.centre[0]) / 2)))
                    avant[code] = km
                    if code in precedent:
                        self._situer(code, lat, lon, alt, min(km, precedent[code]), t, chaleur, portee, cases)
            time.sleep(pause)
        with self._verrou:
            self._ajouter_calques(chaleur, portee)

    def _situer(self, code, lat, lon, alt, km, t, chaleur, portee, cases):
        """Compte l'avion dans sa case s'il vient d'y entrer, et retient la plus grande distance dans sa direction."""
        if km > PLAFONDS["loin"]:
            return
        jour, ici = jour_de(t), calques.case(lat, lon)
        if cases.get(code, (None,))[0] != ici:
            cle = jour[:7], calques.etage(alt), *ici
            chaleur[cle] = chaleur.get(cle, 0) + 1
        cases[code] = ici, t
        n = calques.niveau(alt)
        if n and self.centre:
            cle = jour, n, int(calques.azimut(self.centre, lat, lon) // calques.PAS_AZIMUT) * calques.PAS_AZIMUT
            portee[cle] = max(portee.get(cle, 0), round(km, 1))

    def _ajouter_calques(self, chaleur, portee):
        for c, n in chaleur.items():
            self._chaleur[c] = self._chaleur.get(c, 0) + n
        for c, km in portee.items():
            self._portee[c] = max(self._portee.get(c, 0), km)

    def _boucle_meteo(self):
        while True:
            try:
                requete = urllib.request.Request(
                    f"https://api.met.no/weatherapi/tafmetar/1.0/metar.txt?icao={self.aeroport.oaci}",
                    headers={"User-Agent": "radar-adsb/1.0"})
                with urllib.request.urlopen(requete, timeout=10) as r:
                    lignes = [x for x in r.read(100_000).decode("ascii", "replace").splitlines() if x.strip()]
                if lignes:
                    self.meteo, self._meteo_a = lire_metar(lignes[-1]), time.time()
            except Exception as e:  # la météo est facultative
                print(f"météo : {e}", file=sys.stderr, flush=True)
            time.sleep(METEO_S)

    def _boucle_trajets(self):
        """Cherche les trajets à part : un service lent ne retarde pas l'observation."""
        try:
            self.retrouver_indicatifs()
        except Exception as e:  # les lignes restent alors comme elles étaient
            print(f"indicatifs : {type(e).__name__} {e}", file=sys.stderr, flush=True)
        while True:
            try:
                self.chercher_trajets(time.time(), 2)
            except Exception as e:
                print(f"trajets : {type(e).__name__} {e}", file=sys.stderr, flush=True)
            time.sleep(30)

    def chercher_trajets(self, t, pause=0):
        lat, lon = self.aeroport.pistes[0]["seuil"]
        oaci = self.aeroport.oaci
        for indicatif, sens in self._lire("SELECT indicatif, sens FROM mouvements WHERE (t>=? OR (t>=? AND sens IN ('remise','toucher'))) AND indicatif IS NOT NULL GROUP BY 1, 2 ORDER BY MAX(t) DESC",
                                          int(t) - 86400, int(t) - 30 * 86400):
            def convient(route, sens="depart" if sens == "depart" else "arrivee"):
                return self.fiches.etapes(route, sens, oaci)
            if not self.fiches.route_connue(indicatif, convient)[1]:
                self.fiches.chercher_route(indicatif, lat, lon, convient)
                time.sleep(pause)

    def retrouver_indicatifs(self):
        """Complète les mouvements déjà enregistrés sans indicatif, d'après le replay."""
        complements = []
        for t, sens, code in self._lire("SELECT t, sens, hex FROM mouvements WHERE indicatif IS NULL AND t>=(SELECT MIN(t) FROM images)"):
            # Une arrivée a pu être entendue avant ; un départ ne l'est qu'après.
            debut = t if sens == "depart" else t - COMPLETER_S
            for (d,) in self._lire("SELECT d FROM images WHERE t>=? AND t<=? ORDER BY ABS(t-?)", debut, t + COMPLETER_S, t):
                nom = next((a[1] for a in json.loads(zlib.decompress(d)) if a[0] == code), "")
                if VOL.match(nom):
                    complements.append((nom, self._compagnie(code, nom), code, t))
                    break
        with self._verrou:
            self._complements += complements

    def _compagnie(self, code, indicatif):
        return self.fiches.identite({"hex": code, "indicatif": indicatif}).get("compagnie")

    def observer(self, t):
        etat, avions = self.sources[0].lire()
        tous = self.fusionner(self.sources)["avions"]
        with self._verrou:
            self._ausculter(etat["etat"], avions, t)
            if etat["etat"] == "connectee":
                self._noter(avions, t)
                if t - self._image_a >= IMAGE_S:
                    self._image_a = t
                    self._photographier(avions, t)
            self._consigner(avions if etat["etat"] == "connectee" else [], tous, t)
        if self.aeroport:
            self._surveiller(tous, t)
        if t - self._brouillage_a >= BROUILLAGE_S:
            self._brouillage_a = t
            self.brouillage.noter(tous, t)
        if t - self._ecrit_a >= ECRITURE_S:
            self.ecrire(t)

    def _ausculter(self, etat, avions, t):
        """Santé de l'antenne, heure par heure : messages, avions entendus, force du signal et coupures."""
        total = getattr(getattr(self.sources[0], "station", None), "total", 0)
        avant, self._sante_a = self._sante_a, (t, total)
        if avant is None or not 0 < t - avant[0] <= 60:  # démarrage, machine endormie ou horloge remise à l'heure
            return
        pas = t - avant[0]
        h = self._sante.setdefault(int(t) // 3600 * 3600, [0, 0, 0, 0, 0, 0])
        h[0] += max(0, total - avant[1])
        if etat == "connectee":
            entendus = [a for a in avions if a["vu_s"] <= 20]
            h[1] += pas
            h[3] += len(entendus) * pas
            forces = [s for a in entendus if (s := a["tech"].get("rssi")) is not None and -49 < s < 0]  # -49,5 : pas de mesure
            h[4] += sum(forces)
            h[5] += len(forces)
            self._coupure = None
        elif etat in ("coupee", "figee", "muette"):
            h[2] += pas
            if self._coupure is None:
                self._coupure = [int(avant[0]), int(t), etat]
            self._coupure[1] = int(t)
            if self._coupure[1] - self._coupure[0] >= COUPURE_S:
                self._coupures[self._coupure[0]] = tuple(self._coupure)

    def _ajouter_sante(self, sante, coupures):
        for heure, l in sante.items():
            self._sante[heure] = [a + b for a, b in zip(self._sante.get(heure, [0] * 6), l)]
        self._coupures = {**coupures, **self._coupures}

    def _boucle_heures(self):
        while True:
            try:
                self.compter_heures(time.time(), .005)
            except Exception as e:  # nouvel essai au prochain passage
                print(f"heures : {type(e).__name__} {e}", file=sys.stderr, flush=True)
            time.sleep(900)

    def compter_heures(self, t, pause=0):
        """Avions différents de chaque heure terminée, d'après le replay : il remplit aussi la première semaine."""
        for (h,) in self._lire("SELECT DISTINCT t/3600*3600 FROM images WHERE t<? AND t/3600*3600 NOT IN (SELECT heure FROM heures)",
                               int(t - 2 * ECRITURE_S) // 3600 * 3600):
            codes = set()
            # Une image toutes les 30 secondes suffit : un avion reste en vue plus longtemps.
            for (quand,) in self._lire("SELECT MIN(t) FROM images WHERE t>=? AND t<? GROUP BY t/30", h, h + 3600):
                for (d,) in self._lire("SELECT d FROM images WHERE t=?", quand):
                    codes.update(re.findall(rb'\["([0-9a-f]{6})"', zlib.decompress(d)))
                time.sleep(pause)
            db = self._base()
            try:
                with db:
                    db.execute("INSERT OR REPLACE INTO heures VALUES(?,?)", (h, len(codes)))
            finally:
                db.close()

    def _noter(self, avions, t):
        precedent, self._precedent = self._precedent, {}
        for a in avions:
            code = a["hex"]
            if code.startswith("~") or a["vu_s"] > 20:
                continue
            km = a["distance_nm"] * KM if a["distance_nm"] is not None and a["position_recente"] else None
            valeurs = {"loin": km, "haut": a["altitude_ft"], "rapide": a["vitesse_kt"] and a["vitesse_kt"] * KM}
            self._precedent[code] = valeurs
            avant = precedent.get(code)
            if avant is None:  # un code vu une seule fois peut être une erreur de décodage
                continue
            vue = self._en_vue.get(code)
            if vue is None or t - vue["t"] > PASSAGE_S:
                vue = self._en_vue[code] = {"nouveau": True}
            vue["t"] = t
            self._vus.add((jour_de(t), code))
            s = self._sales.setdefault(code, {"debut": t, "passages": 0, "km": None, "alt": None})
            s["passages"] += vue.pop("nouveau", False)
            s["t"], s["avion"] = t, a
            if km is not None:
                s["km"] = km if s["km"] is None else min(s["km"], km)
            if a["altitude_ft"] is not None:
                s["alt"] = max(s["alt"] or 0, a["altitude_ft"])
                if km is not None and avant["loin"] is not None and not a["au_sol"]:
                    self._situer(code, a["lat"], a["lon"], a["altitude_ft"], min(km, avant["loin"]), t, self._chaleur, self._portee, self._cases)
            for nom, v in valeurs.items():
                # Deux relevés de suite sont nécessaires : on garde le plus modeste des deux.
                if v is None or avant[nom] is None:
                    continue
                v = min(v, avant[nom])
                if v <= PLAFONDS[nom] and v > self.records.get(nom, {"valeur": 0})["valeur"]:
                    self.records[nom] = {"valeur": v, "hex": code, "indicatif": a["indicatif"], "type": a["type"], "t": int(t)}
                    self._records_sales.add(nom)
        for code in [c for c, v in self._en_vue.items() if t - v["t"] > PASSAGE_S]:
            del self._en_vue[code]
            self._cases.pop(code, None)

    def _consigner(self, locaux, tous, t):
        """Journal : ce que capte l'antenne (militaires, rares, favoris, vols inhabituels), et les codes d'urgence de toutes les sources."""
        for a in locaux:
            vue = self._en_vue.get(a["hex"])
            if vue is None or vue["t"] != t:  # pas entendu à l'instant, ou pas encore confirmé
                continue
            if "remarquable" not in vue:
                vue["remarquable"] = self.fiches.remarquable(a["hex"])
            if vue["remarquable"]:
                self._tracer(a, *vue["remarquable"], t)
            if self.favori(a):
                self._tracer(a, "favori", None, t)
            if manege := self._maneges.noter(a, t):
                self._tracer(a, manege, None, t)
        self._maneges.oublier(t)
        for a, b, km, pieds in self._croisements.noter([a for a in locaux if self._en_vue.get(a["hex"], {}).get("t") == t], t):
            self._croiser(a, b, km, pieds, t)
        codes = {}
        for a in tous:
            if a["squawk"] in URGENCES and a["vu_s"] <= 20 and not a["hex"].startswith("~"):
                avant, n = self._codes_urgence.get(a["hex"], (None, 0))
                n = n + 1 if avant == a["squawk"] else 1
                codes[a["hex"]] = (a["squawk"], n)
                if n >= 3:  # trois relevés de suite : un code mal décodé ne suffit pas
                    self._tracer(a, a["squawk"], None, t)
        self._codes_urgence = codes
        for cle in [c for c, e in self._evenements.items() if t - e["fin"] > PASSAGE_S and c not in self._evenements_sales]:
            del self._evenements[cle]

    def favori(self, a):
        return ("avion", a["hex"]) in self.favoris or bool(
            a["indicatif"] and VOL.match(a["indicatif"]) and ("compagnie", a["indicatif"][:3]) in self.favoris)

    def choisir_favori(self, genre, cle, nom, oui, t):
        """Ajoute ou retire un favori. Écrit tout de suite : c'est un choix de l'utilisateur, pas une mesure."""
        valable = {"avion": r"[0-9a-f]{6}", "compagnie": r"[A-Z]{3}"}.get(genre)
        if not valable or not isinstance(cle, str) or not re.fullmatch(valable, cle) or not isinstance(oui, bool):
            raise ValueError("favori non reconnu")
        nom = " ".join(nom.split())[:60] if isinstance(nom, str) else ""
        with self._verrou:
            if oui and (genre, cle) not in self.favoris and len(self.favoris) >= FAVORIS_MAX:
                raise ValueError(f"{FAVORIS_MAX} favoris au plus")
            db = self._base()
            try:
                with db:
                    if oui:
                        db.execute("INSERT OR IGNORE INTO favoris VALUES(?,?,?,?)", (genre, cle, nom or cle, int(t)))
                    else:
                        db.execute("DELETE FROM favoris WHERE genre=? AND cle=?", (genre, cle))
                favoris = {(g, c): {"genre": g, "cle": c, "nom": n, "depuis": d} for g, c, n, d in db.execute("SELECT * FROM favoris")}
            finally:
                db.close()
            self.favoris = favoris

    def _tracer(self, a, genre, categorie, t):
        cle, km = (a["hex"], genre), a["distance_nm"] * KM if a["distance_nm"] is not None and a["position_recente"] else None
        e = self._evenements.get(cle)
        if e is None or t - e["fin"] > PASSAGE_S:
            f = self.fiches.identite(a)
            e = self._evenements[cle] = {
                "hex": a["hex"], "genre": genre, "debut": int(t), "fin": int(t), "indicatif": None,
                "immat": a["immat"] or f.get("immat"), "type": a["type"] or f.get("type"), "modele": a["modele"] or f.get("modele"),
                "exploitant": f.get("compagnie") or f.get("proprietaire"), "categorie": categorie,
                "source": a["source"], "km_min": None, "altitude": a["altitude_ft"]}
            self._ecrit_a = 0  # un événement est écrit tout de suite
        e["fin"], e["indicatif"] = int(t), a["indicatif"] or e["indicatif"]
        if km is not None and (e["km_min"] is None or km < e["km_min"]):
            e["km_min"], e["altitude"] = km, a["altitude_ft"]
        self._evenements_sales.add(cle)

    def _croiser(self, a, b, km, pieds, t):
        """Une ligne par paire, avec l'écart au moment où les deux avions étaient le plus près."""
        cle = a["hex"], b["hex"]
        e = self._evenements.get(cle)
        if e is None or t - e["fin"] > PASSAGE_S:
            pris = {(x["hex"], x["debut"]) for x in self._evenements.values() if x["genre"] == "croisement"}
            debut = next(d for d in range(int(t), int(t) + 100) if (a["hex"], d) not in pris)
            f = self.fiches.identite(a)
            e = self._evenements[cle] = {
                "hex": a["hex"], "genre": "croisement", "debut": debut, "fin": debut, "indicatif": a["indicatif"], "immat": a["immat"] or f.get("immat"),
                "type": a["type"] or f.get("type"), "modele": a["modele"] or f.get("modele"), "exploitant": f.get("compagnie") or f.get("proprietaire"),
                "categorie": None, "source": "locale", "km_min": None, "altitude": None}
            e["_ecart"] = math.inf
            self._ecrit_a = 0
        e["fin"] = max(e["fin"], int(t))
        if km < e["_ecart"]:
            g = self.fiches.identite(b)
            e["_ecart"], e["altitude"] = km, a["altitude_ft"]
            e["km_min"] = a["distance_nm"] * KM if a["distance_nm"] is not None else None
            e["categorie"] = json.dumps({"hex": b["hex"], "indicatif": b["indicatif"], "immat": b["immat"] or g.get("immat"), "type": b["type"] or g.get("type"),
                                         "km": round(km, 1), "pieds": pieds}, ensure_ascii=False, separators=(",", ":"))
        self._evenements_sales.add(cle)

    def _photographier(self, avions, t):
        image = [[a["hex"], a["indicatif"] or a["immat"] or "", a["type"] or "", round(a["lat"], 4), round(a["lon"], 4),
                  "sol" if a["au_sol"] else a["altitude_ft"], None if a["cap"] is None else round(a["cap"]),
                  None if a["vitesse_kt"] is None else round(a["vitesse_kt"]), a["vario_ft_min"]]
                 for a in avions if a["position_recente"] and a["position_age_s"] <= 20]
        self._images.append((int(t), len(image),
                             zlib.compress(json.dumps(image, ensure_ascii=False, separators=(",", ":")).encode(), 6)))

    def _surveiller(self, avions, t):
        qnh = self.meteo["qnh"] if self.meteo else None
        approches = {}
        for a in avions:
            depuis = self._sans_indicatif.get(a["hex"])
            if depuis and a["indicatif"] and t - depuis < COMPLETER_S:  # l'indicatif arrive souvent après le décollage
                del self._sans_indicatif[a["hex"]]
                with self._verrou:
                    self._complements.append((a["indicatif"], self._compagnie(a["hex"], a["indicatif"]), a["hex"], depuis))
            r = self.aeroport.reconnaitre(a, qnh)
            if self._remise(a, r, t) or not r:
                continue
            approches[a["hex"]] = r
            if self._approches.get(a["hex"]) != r or t - self._derniers.get((a["hex"], r[0]), 0) < 15 * 60:
                continue
            self._derniers[(a["hex"], r[0])] = t
            if r[0] == "arrivee":  # inscrite seulement quand les roues touchent
                self._finales[a["hex"]] = {"debut": int(t), "t": t, "bas": a["altitude_ft"], "sol": False, "monte": 0, "attente": True,
                                           "avion": a, "piste": r[1], "pose": t - a["position_age_s"] + self.aeroport.toucher_dans(a, r[1])}
            else:
                self._inscrire(int(t), r[0], a, r[1])
        self._approches = approches
        self._poser(t)
        self._finales = {c: f for c, f in self._finales.items() if f["attente"] or t - max(f["t"], f["pose"]) < FINALE_S}
        self._sans_indicatif = {c: x for c, x in self._sans_indicatif.items() if t - x < COMPLETER_S}
        self._derniers = {c: x for c, x in self._derniers.items() if t - x < 15 * 60}

    def _inscrire(self, t, sens, a, piste):
        if not a["indicatif"]:
            self._sans_indicatif[a["hex"]] = t
        f = self.fiches.identite(a)
        with self._verrou:
            self._mouvements.append((t, sens, a["hex"], a["indicatif"], a["immat"] or f.get("immat"),
                                     a["type"] or f.get("type"), f.get("compagnie"), piste, None, None))

    def _poser(self, t):
        """Inscrit les arrivées dont les roues ont touché la piste à l'instant t."""
        for f in list(self._finales.values()):
            if f["attente"] and t >= f["pose"]:
                f["attente"], f["debut"] = False, int(f["pose"])
                self._inscrire(f["debut"], "arrivee", f["avion"], f["piste"])

    def _remise(self, a, r, t):
        """Vrai si l'avion remonte juste après une approche : elle devient une remise de gaz, ou un toucher s'il a été vu au sol.

        L'approche est peut-être déjà inscrite comme une arrivée. Ce qui suit n'est pas un départ.
        """
        f = self._finales.get(a["hex"])
        if f is None:
            return False
        if a["au_sol"]:
            f["sol"] = True
            if f["attente"]:
                f["pose"] = min(f["pose"], t - a["vu_s"])
        if f["attente"]:
            f["avion"] = {**a, "indicatif": a["indicatif"] or f["avion"]["indicatif"]}
        if a["altitude_ft"] is None or a["vario_ft_min"] is None:
            return False
        if r and r[0] == "arrivee":
            f["t"], f["monte"] = t, 0
            if f["attente"]:  # plus l'avion est près, plus l'heure est juste
                f["piste"], f["pose"] = r[1], t - a["position_age_s"] + self.aeroport.toucher_dans(a, r[1])
        f["bas"] = min(f["bas"], a["altitude_ft"])
        monte = a["vario_ft_min"] > 300 and ((r and r[0] == "depart") or a["altitude_ft"] > f["bas"] + 500)
        f["monte"] = f["monte"] + 1 if monte else 0
        if f["monte"] >= 2:  # deux relevés de suite, comme pour les autres mouvements
            del self._finales[a["hex"]]
            self._derniers.pop((a["hex"], "arrivee"), None)  # la prochaine approche compte
            self._derniers[(a["hex"], "depart")] = t
            sens = "toucher" if f["sol"] else "remise"
            if f["attente"]:
                self._inscrire(f["debut"], sens, f["avion"], f["piste"])
            else:
                with self._verrou:
                    self._requalifies.append((sens, a["hex"], f["debut"]))
            return True
        return monte

    def ecrire(self, t, fermer=False):
        if fermer:
            self._poser(math.inf)  # un arrêt pendant une approche ne perd pas l'arrivée
        with self._verrou:
            sales, self._sales = self._sales, {}
            images, self._images = self._images, []
            mouvements, self._mouvements = self._mouvements, []
            complements, self._complements = self._complements, []
            requalifies, self._requalifies = self._requalifies, []
            vus, self._vus = self._vus, set()
            records, self._records_sales = self._records_sales, set()
            evenements = {c: dict(self._evenements[c]) for c in self._evenements_sales}
            self._evenements_sales = set()
            chaleur, self._chaleur = self._chaleur, {}
            portee, self._portee = self._portee, {}
            sante, self._sante = self._sante, {}
            coupures, self._coupures = self._coupures, {}
            self._ecrit_a = t
        try:
            self._enregistrer(t, sales, images, mouvements, complements, requalifies, vus, records, evenements, chaleur, portee, sante, coupures, fermer)
        except Exception:
            with self._verrou:
                self._ajouter_calques(chaleur, portee)
                self._ajouter_sante(sante, coupures)
            self._reprendre(sales, images, mouvements, complements, requalifies, vus, records, evenements)
            raise

    def _reprendre(self, sales, images, mouvements, complements, requalifies, vus, records, evenements):
        """L'écriture a échoué : tout est gardé en mémoire pour l'essai suivant."""
        with self._verrou:
            for code, s in sales.items():
                n = self._sales.get(code)
                if n:
                    n["debut"], n["passages"] = s["debut"], n["passages"] + s["passages"]
                    n["km"] = min((k for k in (n["km"], s["km"]) if k is not None), default=None)
                    n["alt"] = max((k for k in (n["alt"], s["alt"]) if k is not None), default=None)
                else:
                    self._sales[code] = s
            self._images = (images + self._images)[-IMAGES_MAX:]
            self._mouvements = mouvements + self._mouvements
            self._complements = complements + self._complements
            self._requalifies = requalifies + self._requalifies
            self._vus |= vus
            self._records_sales |= records
            self._evenements_sales |= {c for c in evenements if c in self._evenements}

    def _enregistrer(self, t, sales, images, mouvements, complements, requalifies, vus, records, evenements, chaleur, portee, sante, coupures, fermer):
        db = self._base()
        try:
            with db:
                for code, s in sales.items():
                    a, f = s["avion"], self.fiches.identite(s["avion"])
                    db.execute("""INSERT INTO avions VALUES(?,?,?,?,?,?,?,?,?,?,?,?) ON CONFLICT(hex) DO UPDATE SET
                        immat=COALESCE(excluded.immat, immat), type=COALESCE(excluded.type, type),
                        modele=COALESCE(excluded.modele, modele), compagnie=COALESCE(excluded.compagnie, compagnie),
                        indicatif=COALESCE(excluded.indicatif, indicatif), derniere=excluded.derniere,
                        passages=passages+excluded.passages,
                        km_min=MIN(COALESCE(km_min, excluded.km_min), COALESCE(excluded.km_min, km_min)),
                        alt_max=MAX(COALESCE(alt_max, excluded.alt_max), COALESCE(excluded.alt_max, alt_max))""",
                               (code, a["immat"] or f.get("immat"), a["type"] or f.get("type"), a["modele"] or f.get("modele"),
                                f.get("compagnie"), a["indicatif"], int(bool(f.get("militaire"))), int(s["debut"]), int(s["t"]),
                                s["passages"], s["km"], s["alt"]))
                db.executemany("INSERT OR IGNORE INTO vus VALUES(?,?)", vus)
                for jour in {j for j, _ in vus}:
                    db.execute("INSERT OR REPLACE INTO jours SELECT ?, COUNT(*) FROM vus WHERE jour=?", (jour, jour))
                db.executemany("INSERT OR REPLACE INTO images VALUES(?,?,?)", images)
                db.executemany("INSERT INTO mouvements VALUES(?,?,?,?,?,?,?,?,?,?)", mouvements)
                db.executemany("UPDATE mouvements SET indicatif=?, compagnie=COALESCE(?, compagnie) WHERE hex=? AND t=? AND indicatif IS NULL",
                               complements)
                db.executemany("UPDATE mouvements SET sens=? WHERE hex=? AND t=? AND sens='arrivee'", requalifies)
                for n in records:
                    r = self.records[n]
                    db.execute("INSERT OR REPLACE INTO records VALUES(?,?,?,?,?,?)",
                               (n, r["valeur"], r["hex"], r["indicatif"], r["type"], r["t"]))
                db.executemany(f"INSERT OR REPLACE INTO journal({','.join(EVENEMENT)}) VALUES({','.join('?' * len(EVENEMENT))})",
                               [[e[c] for c in EVENEMENT] for e in evenements.values()])
                db.executemany("INSERT INTO chaleur VALUES(?,?,?,?,?) ON CONFLICT DO UPDATE SET n=n+excluded.n",
                               [(*c, n) for c, n in chaleur.items()])
                db.executemany("INSERT INTO portee VALUES(?,?,?,?) ON CONFLICT DO UPDATE SET km=MAX(km, excluded.km)",
                               [(*c, km) for c, km in portee.items()])
                db.executemany("INSERT INTO sante VALUES(?,?,?,?,?,?,?) ON CONFLICT DO UPDATE SET messages=messages+excluded.messages, "
                               "actif=actif+excluded.actif, coupe=coupe+excluded.coupe, avions=avions+excluded.avions, "
                               "signal=signal+excluded.signal, mesures=mesures+excluded.mesures", [(h, *l) for h, l in sante.items()])
                db.executemany("INSERT OR REPLACE INTO coupures VALUES(?,?,?)", coupures.values())
                if t - self._brouillage_ecrit_a >= 600 or fermer:
                    db.executemany("INSERT OR REPLACE INTO brouillage VALUES(?,?)", self.brouillage.a_ecrire())
                    db.execute("DELETE FROM brouillage WHERE bloc<=?", (int(t) // calques.BLOC_S - calques.BLOCS,))
                    self._brouillage_ecrit_a = t
                if self._purge != jour_de(t):
                    for table, cle in (("sante", "heure"), ("coupures", "debut"), ("heures", "heure")):
                        db.execute(f"DELETE FROM {table} WHERE {cle}<?", (int(t) - SANTE_JOURS * 86400,))
                    db.execute("DELETE FROM portee WHERE jour<?", (jour_de(t - PORTEE_JOURS * 86400),))
                    a, m = map(int, jour_de(t)[:7].split("-"))
                    m = a * 12 + m - CHALEUR_MOIS
                    db.execute("DELETE FROM chaleur WHERE mois<?", (f"{m // 12}-{m % 12 + 1:02}",))
                    db.execute("DELETE FROM journal WHERE debut<?", (int(t) - JOURNAL_JOURS * 86400,))
                    db.execute("DELETE FROM images WHERE t<?", (int(t) - self.jours * 86400,))
                    db.execute("DELETE FROM mouvements WHERE t<?", (int(t) - 90 * 86400,))
            self._purge = jour_de(t)
        finally:
            db.close()

    # --- Lecture ---------------------------------------------------------------------------------
    def _lire(self, requete, *p):
        db = self._base()
        try:
            return db.execute(requete, p).fetchall()
        finally:
            db.close()

    def avions(self):
        return {"avions": [dict(zip(CHAMPS, x)) for x in self._lire(
            f"SELECT {','.join(CHAMPS)} FROM avions ORDER BY derniere DESC")]}

    def avion(self, code):
        x = self._lire(f"SELECT {','.join(CHAMPS)} FROM avions WHERE hex=?", code)
        return dict(zip(CHAMPS, x[0])) if x else None

    def entendus(self, depuis):
        """(hex, indicatif, immatriculation, instant) des avions entendus par l'antenne depuis cet instant."""
        return self._lire("SELECT hex, indicatif, immat, derniere FROM avions WHERE derniere>=? "
                          "UNION SELECT hex, indicatif, immat, t FROM mouvements WHERE t>=?", int(depuis), int(depuis))

    def jours_de(self, code):
        """Les jours où l'avion est passé, du plus ancien au plus récent."""
        return [j for j, in self._lire("SELECT jour FROM vus WHERE hex=? ORDER BY jour", code)]

    def trace(self, code, t):
        """[t, lat, lon, altitude, vitesse, cap] de la dernière heure, d'après l'antenne locale."""
        marque, points = f'["{code}",'.encode(), []
        with self._verrou:
            attente = [(i[0], i[2]) for i in self._images]
        for quand, d in self._lire("SELECT t, d FROM images WHERE t>=? ORDER BY t", int(t) - TRACE_S) + attente:
            brut = zlib.decompress(d)
            debut = brut.find(marque)
            if debut < 0 or quand < t - TRACE_S:
                continue
            a = json.loads(brut[debut:brut.index(b"]", debut) + 1])
            if points and quand <= points[-1][0]:  # image écrite entre les deux lectures
                continue
            if points and quand - points[-1][0] > 600:
                points = []  # c'était un passage précédent
            points.append([quand, a[3], a[4], a[5], a[7], a[6]])
        return {"t": t, "points": points}

    def bilan(self, mois=None):
        """Le résumé d'un mois (AAAA-MM), le plus récent par défaut."""
        connus = [m for m, in self._lire("SELECT DISTINCT substr(jour,1,7) FROM jours ORDER BY 1 DESC")]
        mois = mois if mois in connus else connus[0] if connus else None
        if not mois:
            return {"mois": [], "choisi": None}
        a, m = map(int, mois.split("-"))
        debut, fin = (int(time.mktime((a, x, 1, 0, 0, 0, 0, 0, -1))) for x in (m, m + 1))
        cartes = "a.hex, a.immat, a.type, a.modele, a.compagnie, a.militaire"
        fiche = ("hex", "immat", "type", "modele", "compagnie", "militaire")
        jours = self._lire("SELECT jour, avions FROM jours WHERE substr(jour,1,7)=? ORDER BY jour", mois)
        def tete(champ):
            return self._lire(f"SELECT a.{champ}, COUNT(DISTINCT a.hex) n FROM vus v JOIN avions a USING(hex) "
                              f"WHERE v.jour BETWEEN ? AND ? AND a.{champ} IS NOT NULL GROUP BY 1 ORDER BY n DESC, 1 LIMIT 5", mois + "-01", mois + "-31")
        return {
            "mois": connus, "choisi": mois, "jours": jours,
            "avions": self._lire("SELECT COUNT(DISTINCT hex) FROM vus WHERE jour BETWEEN ? AND ?", mois + "-01", mois + "-31")[0][0],
            "nouveaux": self._lire("SELECT COUNT(*) FROM avions WHERE premiere>=? AND premiere<?", debut, fin)[0][0],
            "types": [dict(zip(fiche + ("t",), x)) for x in self._lire(
                f"SELECT {cartes}, MIN(a.premiere) p FROM avions a WHERE a.type IS NOT NULL GROUP BY a.type HAVING p>=? AND p<? ORDER BY p DESC LIMIT 12", debut, fin)],
            "fideles": [dict(zip(fiche + ("jours",), x)) for x in self._lire(
                f"SELECT {cartes}, COUNT(*) n FROM vus v JOIN avions a USING(hex) WHERE v.jour BETWEEN ? AND ? "
                "GROUP BY a.hex HAVING n>1 ORDER BY n DESC, a.passages DESC LIMIT 6", mois + "-01", mois + "-31")],
            "compagnies": tete("compagnie"), "modeles": tete("type"),
            "journal": dict(self._lire("SELECT CASE WHEN genre IN ('7500','7600','7700') THEN 'urgence' WHEN genre IN ('cercles','quadrillage') THEN 'inhabituel' ELSE genre END, COUNT(*) "
                                       "FROM journal WHERE debut>=? AND debut<? GROUP BY 1", debut, fin))}

    def couloirs(self):
        """[x, y, passages par étage] des cases survolées, sur les mois gardés."""
        cases = {}
        for e, x, y, n in self._lire("SELECT etage, x, y, SUM(n) FROM chaleur GROUP BY 1, 2, 3"):
            cases.setdefault((x, y), [x, y, 0, 0, 0])[2 + e] = n
        premier = self._lire("SELECT MIN(mois) FROM chaleur")[0][0]
        return {"cote": calques.COTE, "etages": calques.ETAGES, "mois": CHALEUR_MOIS, "depuis": premier, "cases": list(cases.values())}

    def comparer_portee(self, hauteur_m):
        """Ce que l'antenne a capté de plus loin dans chaque direction, et ce que le relief permet."""
        reel = {n: [None] * (360 // calques.PAS_AZIMUT) for n in calques.NIVEAUX}
        for n, a, km in self._lire("SELECT niveau, azimut, MAX(km) FROM portee GROUP BY 1, 2"):
            if n in reel:
                reel[n][a // calques.PAS_AZIMUT] = km
        return {"hauteur_m": hauteur_m, "sol_m": self.relief.sol[0] if self.relief.sol else None, "relief": self.relief.etat,
                "centre": self.centre, "pas": calques.PAS_AZIMUT, "depuis": self._lire("SELECT MIN(jour) FROM portee")[0][0], "jours": PORTEE_JOURS,
                "niveaux": [{"ft": n, "reel": reel[n], "theorique": self.relief.theorique(hauteur_m, n)} for n in calques.NIVEAUX]}

    def sante(self, t):
        """Réception de l'antenne : par jour sur 30 jours, par heure sur 48 heures, et les coupures."""
        def point(quand, l):
            messages, actif, coupe, avions, signal, mesures = l
            return {"t": quand, "debit": round(messages / actif, 1) if actif >= 300 else None, "coupe_s": round(coupe),
                    "par_avion": round(messages / avions, 3) if avions >= 3600 else None,
                    "signal": round(signal / mesures, 1) if mesures >= 50 else None, "actif_s": round(actif)}
        heures = self._lire("SELECT * FROM sante WHERE heure>=? ORDER BY heure", int(t) - 31 * 86400)
        premier = jour_de(t - 29 * 86400)
        jours = {}
        for h, *l in heures:
            if jour_de(h) >= premier:
                jours[jour_de(h)] = [a + b for a, b in zip(jours.get(jour_de(h), [0] * 6), l)]
        jours = [{**point(None, l), "jour": j} for j, l in jours.items()]
        # Le débit par avion ne dépend pas du trafic : s'il baisse nettement, c'est l'antenne ou son câble.
        complets = [j["par_avion"] for j in jours if j["jour"] != jour_de(t) and j["par_avion"] and j["actif_s"] >= 12 * 3600]
        tendance = None
        if len(complets) >= 8:
            habitude = statistics.median(complets[:-1])
            tendance = round(100 * (complets[-1] / habitude - 1))
        depuis = self._lire("SELECT MIN(heure) FROM sante")[0][0]
        return {"depuis": depuis, "jours": jours, "heures": [point(h, l) for h, *l in heures if h >= int(t) // 3600 * 3600 - 47 * 3600], "tendance": tendance,
                "coupures": [{"debut": a, "fin": b, "etat": e} for a, b, e in self._lire(
                    "SELECT * FROM coupures WHERE fin>=? ORDER BY debut DESC", int(t) - 30 * 86400)]}

    def statistiques(self, t):
        """Le trafic capté : heures de pointe, jours de la semaine, mois, compagnies et modèles sur 30 jours."""
        heures = {}
        for h, n in self._lire("SELECT heure, avions FROM heures WHERE heure>=?", int(t) - 30 * 86400):
            l = time.localtime(h)
            heures.setdefault((l.tm_hour, l.tm_wday >= 5), []).append(n)
        # Le premier jour et aujourd'hui sont incomplets : ils fausseraient les moyennes.
        complets = [(j, n) for j, n in self._lire("SELECT jour, avions FROM jours ORDER BY jour")[1:] if j < jour_de(t)]
        semaine = {}
        for j, n in complets[-84:]:
            semaine.setdefault(time.strptime(j, "%Y-%m-%d").tm_wday, []).append(n)
        mois = []
        for m, n, total in self._lire("SELECT substr(jour,1,7), COUNT(*), SUM(avions) FROM jours GROUP BY 1 ORDER BY 1 DESC LIMIT 12"):
            differents = self._lire("SELECT COUNT(DISTINCT hex) FROM vus WHERE jour BETWEEN ? AND ?", m + "-01", m + "-31")[0][0]
            mois.append({"mois": m, "jours": n, "avions": differents, "par_jour": round(total / n)})
        bornes = [jour_de(t - k * 86400) for k in (29, 30, 59)]
        def parts(champ):
            """[nom, avions, part en %, écart en points avec les 30 jours d'avant ou None]"""
            def compter(debut, fin):
                l = self._lire(f"SELECT a.{champ}, COUNT(DISTINCT a.hex) n FROM vus v JOIN avions a USING(hex) "
                               f"WHERE v.jour BETWEEN ? AND ? AND a.{champ} IS NOT NULL GROUP BY 1 ORDER BY n DESC, 1", debut, fin)
                return l, sum(n for _, n in l)
            (ici, total), (avant, total_avant) = compter(bornes[0], jour_de(t)), compter(bornes[2], bornes[1])
            avant = dict(avant) if anciens >= 15 else None
            return [[nom, n, round(100 * n / total, 1),
                     None if avant is None else round(100 * n / total - 100 * avant.get(nom, 0) / total_avant, 1)] for nom, n in ici[:10]]
        anciens = self._lire("SELECT COUNT(*) FROM jours WHERE jour BETWEEN ? AND ?", bornes[2], bornes[1])[0][0]
        moyenne = lambda l: round(sum(l) / len(l), 1) if l else None
        return {"heures": [[moyenne(heures.get((h, False))), moyenne(heures.get((h, True)))] for h in range(24)],
                "semaine": [moyenne(semaine.get(j)) for j in range(7)], "jours": len(complets), "mois": mois[::-1],
                "compagnies": parts("compagnie"), "modeles": parts("type")}

    def journal(self):
        return {"conserve_jours": JOURNAL_JOURS, "evenements": [dict(zip(EVENEMENT, x)) for x in self._lire(
            f"SELECT {','.join(EVENEMENT)} FROM journal ORDER BY debut DESC LIMIT 1000")]}

    def tableau(self):
        with self._verrou:
            records = {n: dict(r) for n, r in self.records.items()}
        for r in records.values():
            r["immat"] = (self.avion(r["hex"]) or {}).get("immat")
        meilleur = self._lire("SELECT jour, avions FROM jours ORDER BY avions DESC, jour LIMIT 1")
        return {"records": records, "meilleur_jour": meilleur[0] if meilleur else None,
                "jours": self._lire("SELECT jour, avions FROM jours ORDER BY jour DESC LIMIT 30")[::-1]}

    def resume_replay(self):
        """Le nombre d'avions par quart d'heure, pour dessiner la frise."""
        return {"conserve_jours": self.jours, "quarts": self._lire(
            "SELECT t/900*900, MAX(n) FROM images GROUP BY t/900 ORDER BY 1")}

    def heure_replay(self, debut):
        images = self._lire("SELECT t, d FROM images WHERE t>=? AND t<? ORDER BY t", debut, debut + 3600)
        corps = b",".join(b"[%d,%s]" % (t, zlib.decompress(d)) for t, d in images)
        codes = {c.decode() for c in re.findall(rb'\["([0-9a-f]{6})"', corps)}
        genres = {c: g for c in codes if (g := self.fiches.genre(c))}
        return b'{"images":[' + corps + b'],"remarquables":' + json.dumps(genres).encode() + b"}"

    def mouvements(self, t):
        a = self.aeroport
        if not a:
            return {"aeroport": None}
        meteo = self.meteo if self._meteo_a and t - self._meteo_a < 3 * 3600 else None
        cles = ("t", "sens", "hex", "indicatif", "immat", "type", "compagnie", "piste")
        mouvements = [dict(zip(cles, x)) for x in self._lire(
            f"SELECT {','.join(cles)} FROM mouvements WHERE t>=? ORDER BY t DESC", int(t) - 86400)]
        tour = self.tour(t)
        for m in mouvements + tour["remises"]:
            self._dire_trajet(m)
        return {"aeroport": {"nom": a.nom, "oaci": a.oaci,
                             "pistes": [{"nom": p["nom"], "cap": round(p["cap"]), "seuil": p["seuil"], "km": round(p["km"], 2)} for p in a.pistes]},
                "meteo": meteo, "mouvements": mouvements, **tour}

    def passes(self, depuis):
        """Les atterrissages et décollages captés depuis cet instant, avec leur trajet quand il est connu."""
        cles = ("t", "sens", "hex", "indicatif", "immat", "type", "compagnie", "piste")
        mouvements = [dict(zip(cles, x)) for x in self._lire(
            f"SELECT {','.join(cles)} FROM mouvements WHERE t>=? AND sens IN ('arrivee','depart') ORDER BY t", int(depuis))]
        for m in mouvements:
            self._dire_trajet(m)
        return mouvements

    def _dire_trajet(self, m):
        # Le trajet n'est pas écrit dans la base : il est vérifié à chaque lecture.
        sens = "depart" if m["sens"] == "depart" else "arrivee"
        # Le tableau du jour est plus sûr qu'un trajet publié, parfois ancien.
        vol = self.horaires.passage(sens, m["indicatif"], m["immat"], m["t"]) if self.horaires else None
        if vol and vol["ville"]:
            m.update(trajet="connu", ici=self.code_ici or self.aeroport.oaci, code=vol["code"], ville=vol["ville"], escale=vol["escale"], numero=vol["numero"])
            return
        m["trajet"], etapes = self.fiches.trajet_aeroport(m["indicatif"], sens, self.aeroport.oaci)
        if etapes:
            m["ici"], m["code"], m["ville"], m["escale"] = etapes[0]["code"], etapes[1]["code"], etapes[1]["ville"], etapes[1]["icao"]

    def qnh(self, t):
        """La pression du dernier METAR, si elle est encore d'actualité."""
        return self.meteo["qnh"] if self.meteo and self._meteo_a and t - self._meteo_a < 3 * 3600 else None

    def nuages(self, t):
        """Les couches de nuages du dernier METAR, s'il a moins de 90 minutes."""
        m = self.meteo
        quand = m and "heure" in m and dater(m, t)
        if not quand or not -600 < t - quand < 90 * 60:
            return None
        return {"t": quand, "nuages": m["nuages"], "visibilite_m": m["visibilite_m"], "sol_ft": self.aeroport.altitude, "lieu": self.aeroport.nom}

    def tour(self, t):
        """Ce que surveille la tour : approches interrompues, changements de piste et part de chaque piste."""
        cles = ("t", "sens", "hex", "indicatif", "immat", "type", "compagnie", "piste")
        debut = int(t) - 30 * 86400
        longueur = {p["nom"]: p["km"] for p in self.aeroport.pistes}
        longue = max(longueur.values())
        parts, changements, service, essai = {}, [], None, None
        for quand, piste in self._lire("SELECT t, piste FROM mouvements WHERE t>=? AND sens IN ('arrivee','depart') ORDER BY t", debut):
            parts[piste] = parts.get(piste, 0) + 1
            if longueur.get(piste, 0) < longue - .05:  # la petite piste sert en même temps que la grande
                continue
            if piste == service:
                essai = None
            elif essai and essai[1] == piste:  # deux mouvements de suite : ce n'est pas un vol isolé
                if service:
                    changements.append({"t": essai[0], "de": service, "vers": piste})
                service, essai = piste, None
            else:
                essai = (quand, piste)
        premier = self._lire("SELECT MIN(t) FROM mouvements WHERE t>=?", debut)[0][0]
        return {"parts": parts, "depuis": premier, "changements": changements[::-1][:20],
                "remises": [dict(zip(cles, x)) for x in self._lire(
                    f"SELECT {','.join(cles)} FROM mouvements WHERE t>=? AND sens IN ('remise','toucher') ORDER BY t DESC LIMIT 30", debut)]}
