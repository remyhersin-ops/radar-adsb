"""Mémoire du radar : avions captés, records, traces pour le replay, mouvements de l'aéroport.

Une base SQLite, écrite une fois par minute pour ménager le disque.
"""
import json
import math
import re
import sqlite3
import sys
import threading
import time
import urllib.request
import zlib
from datetime import datetime, timezone
from pathlib import Path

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
VOL = re.compile(r"^[A-Z]{3}\d")

SCHEMA = """
CREATE TABLE IF NOT EXISTS avions(hex TEXT PRIMARY KEY, immat TEXT, type TEXT, modele TEXT, compagnie TEXT,
  indicatif TEXT, militaire INT, premiere INT, derniere INT, passages INT, km_min REAL, alt_max INT);
CREATE TABLE IF NOT EXISTS vus(jour TEXT, hex TEXT, PRIMARY KEY(jour, hex)) WITHOUT ROWID;
CREATE TABLE IF NOT EXISTS jours(jour TEXT PRIMARY KEY, avions INT);
CREATE TABLE IF NOT EXISTS records(nom TEXT PRIMARY KEY, valeur REAL, hex TEXT, indicatif TEXT, type TEXT, t INT);
CREATE TABLE IF NOT EXISTS images(t INTEGER PRIMARY KEY, n INT, d BLOB);
CREATE TABLE IF NOT EXISTS mouvements(t INT, sens TEXT, hex TEXT, indicatif TEXT, immat TEXT, type TEXT,
  compagnie TEXT, piste TEXT, code TEXT, ville TEXT);
CREATE INDEX IF NOT EXISTS mouvements_t ON mouvements(t);
CREATE TABLE IF NOT EXISTS journal(hex TEXT, genre TEXT, debut INT, fin INT, indicatif TEXT, immat TEXT, type TEXT,
  modele TEXT, exploitant TEXT, categorie TEXT, source TEXT, km_min REAL, altitude INT, PRIMARY KEY(hex, genre, debut));
CREATE INDEX IF NOT EXISTS journal_debut ON journal(debut);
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
    if v := re.search(r"\s(M?\d{2})/(M?\d{2})?(?=\s|$)", corps):
        lire = lambda s: int(s.replace("M", "-")) if s else None
        m["temp"], m["rosee"] = lire(v[1]), lire(v[2])
    if v := re.search(r"\bQ(\d{4})\b", corps):
        m["qnh"] = int(v[1])
    m["nuages"] = [[a, int(b) * 100] for a, b in re.findall(r"\b(FEW|SCT|BKN|OVC|VV)(\d{3})", corps)]
    m["temps"] = re.findall(r"(?<=\s)([+-]?(?:VC)?(?:TS|SH|FZ|DR|BL|MI|BC|PR)?(?:DZ|RA|SN|SG|PL|GR|GS|BR|FG|HZ|FU|DU|SA|SQ|TS)+)(?=\s)", corps)
    return m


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


class Carnet:
    def __init__(self, chemin, sources, fusionner, fiches, aeroport=None, jours=7):
        self.chemin, self.sources, self.fusionner, self.fiches = str(chemin), sources, fusionner, fiches
        self.jours = jours
        self.aeroport = Aeroport(aeroport) if aeroport else None
        self.meteo, self._meteo_a = None, None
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
        db.close()
        self._records_sales = set()
        self._evenements_sales, self._codes_urgence = set(), {}
        self._sans_indicatif, self._complements = {}, []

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

    def _boucle(self):
        erreur = None
        while True:
            try:
                self.observer(time.time())
                erreur = None
            except Exception as e:  # un disque plein ne doit pas arrêter la carte
                if str(e) != erreur:
                    erreur = str(e)
                    print(f"carnet : {type(e).__name__} {e}", file=sys.stderr, flush=True)
            time.sleep(PAS_S)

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
        for indicatif, sens in self._lire("SELECT indicatif, sens FROM mouvements WHERE t>=? AND indicatif IS NOT NULL GROUP BY 1, 2 ORDER BY MAX(t) DESC",
                                          int(t) - 86400):
            def convient(route):
                return self.fiches.etapes(route, sens, oaci)
            if not self.fiches.route_connue(indicatif, convient)[1]:
                self.fiches.chercher_route(indicatif, lat, lon, convient)
                time.sleep(pause)

    def retrouver_indicatifs(self):
        """Complète les mouvements déjà enregistrés sans indicatif, d'après le replay."""
        complements = []
        for t, sens, code in self._lire("SELECT t, sens, hex FROM mouvements WHERE indicatif IS NULL AND t>=(SELECT MIN(t) FROM images)"):
            # Une arrivée a pu être entendue avant ; un départ ne l'est qu'après.
            debut = t - COMPLETER_S if sens == "arrivee" else t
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
            if etat["etat"] == "connectee":
                self._noter(avions, t)
                if t - self._image_a >= IMAGE_S:
                    self._image_a = t
                    self._photographier(avions, t)
            self._consigner(avions if etat["etat"] == "connectee" else [], tous, t)
        if self.aeroport:
            self._surveiller(tous, t)
        if t - self._ecrit_a >= ECRITURE_S:
            self.ecrire(t)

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

    def _consigner(self, locaux, tous, t):
        """Journal : militaires et avions rares captés par l'antenne, codes d'urgence de toutes les sources."""
        for a in locaux:
            vue = self._en_vue.get(a["hex"])
            if vue is None or vue["t"] != t:  # pas entendu à l'instant, ou pas encore confirmé
                continue
            if "remarquable" not in vue:
                vue["remarquable"] = self.fiches.remarquable(a["hex"])
            if vue["remarquable"]:
                self._tracer(a, *vue["remarquable"], t)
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
            if not r:
                continue
            approches[a["hex"]] = r
            if self._approches.get(a["hex"]) != r or t - self._derniers.get((a["hex"], r[0]), 0) < 15 * 60:
                continue
            self._derniers[(a["hex"], r[0])] = t
            f = self.fiches.identite(a)
            if not a["indicatif"]:
                self._sans_indicatif[a["hex"]] = int(t)
            with self._verrou:
                self._mouvements.append((int(t), r[0], a["hex"], a["indicatif"], a["immat"] or f.get("immat"),
                                         a["type"] or f.get("type"), f.get("compagnie"), r[1], None, None))
        self._approches = approches
        self._sans_indicatif = {c: x for c, x in self._sans_indicatif.items() if t - x < COMPLETER_S}
        self._derniers = {c: x for c, x in self._derniers.items() if t - x < 15 * 60}

    def ecrire(self, t):
        with self._verrou:
            sales, self._sales = self._sales, {}
            images, self._images = self._images, []
            mouvements, self._mouvements = self._mouvements, []
            complements, self._complements = self._complements, []
            vus, self._vus = self._vus, set()
            records, self._records_sales = self._records_sales, set()
            evenements = {c: dict(self._evenements[c]) for c in self._evenements_sales}
            self._evenements_sales = set()
            self._ecrit_a = t
        try:
            self._enregistrer(t, sales, images, mouvements, complements, vus, records, evenements)
        except Exception:
            self._reprendre(sales, images, mouvements, complements, vus, records, evenements)
            raise

    def _reprendre(self, sales, images, mouvements, complements, vus, records, evenements):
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
            self._vus |= vus
            self._records_sales |= records
            self._evenements_sales |= {c for c in evenements if c in self._evenements}

    def _enregistrer(self, t, sales, images, mouvements, complements, vus, records, evenements):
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
                for n in records:
                    r = self.records[n]
                    db.execute("INSERT OR REPLACE INTO records VALUES(?,?,?,?,?,?)",
                               (n, r["valeur"], r["hex"], r["indicatif"], r["type"], r["t"]))
                db.executemany(f"INSERT OR REPLACE INTO journal({','.join(EVENEMENT)}) VALUES({','.join('?' * len(EVENEMENT))})",
                               [[e[c] for c in EVENEMENT] for e in evenements.values()])
                if self._purge != jour_de(t):
                    db.execute("DELETE FROM journal WHERE debut<?", (int(t) - JOURNAL_JOURS * 86400,))
                    db.execute("DELETE FROM vus WHERE jour<?", (jour_de(t - 2 * 86400),))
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
        for m in mouvements:
            # Le trajet n'est pas écrit dans la base : il est vérifié à chaque lecture.
            m["trajet"], etapes = self.fiches.trajet_aeroport(m["indicatif"], m["sens"], a.oaci)
            if etapes:
                m["ici"], m["code"], m["ville"] = etapes[0]["code"], etapes[1]["code"], etapes[1]["ville"]
        return {"aeroport": {"nom": a.nom, "oaci": a.oaci,
                             "pistes": [{"nom": p["nom"], "cap": round(p["cap"]), "seuil": p["seuil"], "km": round(p["km"], 2)} for p in a.pistes]},
                "meteo": meteo,
                "mouvements": mouvements}
