#!/usr/bin/env python3
"""Tableaux d'arrivées et de départs, lus dans le Home Assistant de la maison.

sudo radar-homeassistant configurer    donne l'adresse et le jeton, vérifie, puis active les tableaux
sudo radar-homeassistant etat          montre les aéroports trouvés
sudo radar-homeassistant supprimer     oublie l'adresse et le jeton

Le radar ne fait que lire l'état des capteurs de l'intégration FlightRadar24 : il ne demande rien à Flightradar24.
"""
import getpass
import grp
import json
import os
import re
import sys
import threading
import time
import urllib.error
import urllib.request
from datetime import datetime
from pathlib import Path

ACCES = Path(os.environ.get("RADAR_HOMEASSISTANT", "/etc/radar-adsb/homeassistant.json"))
GROUPE = "radar-adsb"
RELEVE_S, PANNE_S, DELAI_S = 120, 300, 8
TAILLE_MAX = 4 * 1024 * 1024
LISTE_MAX = 64 * 1024 * 1024  # toutes les entités, lues au fil de l'eau
SUIVIS = 10               # Home Assistant numérote les aéroports suivis : rien, _2, _3…
VIEUX_S = 3600            # au-delà, le tableau est signalé comme ancien
PASSE_S = 3600            # un vol terminé reste affiché une heure
CAPTES_S = 30
OUBLI_S = 12 * 3600       # après une plus longue interruption, des vols ont pu être annoncés puis retirés sans être vus
GARDE_S = 50 * 3600       # les vols annoncés restent en mémoire, pour l'historique et la ville des mouvements captés
HISTORIQUE_S = 48 * 3600
ENTENDUS_S = 26 * 3600
PROCHE_S = 2 * 3600
ICI_PASSE_S = 3 * 3600   # à l'aéroport surveillé par l'antenne, les vols terminés restent plus longtemps
RETRAIT_S = 15 * 60       # retiré plus longtemps avant son heure, un vol a sans doute été annulé ou reprogrammé
SANS_NOUVELLE_S = 30 * 60 # au-delà, le mouvement d'un vol retiré aurait dû être capté
ANNULES = ("annule", "deroute")
FAMILLE = {"EJU": "EZY", "EZS": "EZY"}  # easyJet vole sous trois indicatifs
SENS = {"arrivee": ("arrivals", "arrival"), "depart": ("departures", "departure")}


class Refus(Exception):
    """Home Assistant refuse le jeton : inutile d'insister, il pourrait bannir l'adresse de la VM."""


class SansRedirection(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *_):  # le jeton ne doit pas suivre vers une autre adresse
        return None


def lire_adresse(saisie):
    """« http://hôte:port », ou None si l'adresse est incomplète."""
    m = re.fullmatch(r"(https?://[A-Za-z0-9.-]+(?::\d{1,5})?)(/.*)?", saisie.strip().strip("<>\"'“”« »"))
    return m and m[1]


def nombre(v):
    return int(v) if isinstance(v, (int, float)) and not isinstance(v, bool) and 0 < v < 1e11 else None


def texte(v):
    return (v.strip()[:80] or None) if isinstance(v, str) else None


def plaque(v):
    return (v or "").replace("-", "").upper()


def lire_vol(brut, sens):
    """Un vol de l'intégration FlightRadar24, réduit à ce que le tableau affiche. None s'il n'a pas d'horaire."""
    if not isinstance(brut, dict):
        return None
    ici, autre = SENS[sens][1], "departure" if sens == "arrivee" else "arrival"
    prevu, estime, reel = (nombre(brut.get(f"time_{x}_{ici}")) for x in ("scheduled", "estimated", "real"))
    if not (prevu or estime or reel):
        return None
    etat = (texte(brut.get("status")) or "").lower()
    parti = nombre(brut.get("time_real_departure"))
    if etat.startswith("cancel"):
        situation = "annule"
    elif etat.startswith("divert"):
        situation = "deroute"
    elif reel:
        situation = "pose" if sens == "arrivee" else "parti"
    elif sens == "arrivee" and parti:
        situation = "en_vol"
    else:
        situation = "prevu"
    vol = {"sens": sens, "prevu": prevu, "estime": estime, "reel": reel, "situation": situation,
           "numero": texte(brut.get("flight_number")), "indicatif": texte(brut.get("callsign")),
           "immat": texte(brut.get("aircraft_registration")), "type": texte(brut.get("aircraft_code")),
           "compagnie": texte(brut.get("airline_short")) or texte(brut.get("airline")),
           "ville": texte(brut.get("airport_city")) or texte(brut.get("airport_name")),
           "code": texte(brut.get("airport_code_iata")), "escale": texte(brut.get("airport_code_icao")), "retard_origine": None,
           "modele": texte(brut.get("aircraft_model")), "terminal": texte(brut.get("terminal")), "porte": texte(brut.get("gate")),
           "la_bas": [nombre(brut.get(f"time_{x}_{autre}")) for x in ("scheduled", "estimated", "real")],
           "decolle": parti, "cie": texte(brut.get("airline_icao")),
           "debut": parti or nombre(brut.get("time_estimated_departure")) or nombre(brut.get("time_scheduled_departure")),
           "fin": nombre(brut.get("time_real_arrival")) or nombre(brut.get("time_estimated_arrival")) or nombre(brut.get("time_scheduled_arrival"))}
    # Une arrivée sans heure estimée peut déjà être en retard au départ de l'autre ville.
    if situation == "prevu" and sens == "arrivee" and not estime:
        a, b = nombre(brut.get(f"time_scheduled_{autre}")), nombre(brut.get(f"time_estimated_{autre}"))
        if a and b and b - a >= 15 * 60:
            vol["retard_origine"] = (b - a) // 60
    return vol


def instant(vol):
    return vol["reel"] or vol["estime"] or vol["prevu"]


def cle(vol):
    return vol["sens"], vol["numero"] or vol["indicatif"], vol["prevu"]


def est_capte(vol, indicatif, immat, t):
    """Vrai si un avion entendu par l'antenne à l'instant t faisait ce vol."""
    debut, fin = vol["debut"] or instant(vol), vol["fin"] or instant(vol)
    if indicatif and vol["indicatif"] == indicatif:
        return debut - 3600 <= t <= fin + 3600
    # Le même avion enchaîne plusieurs vols : sans l'indicatif, il faut que celui-ci ait vraiment décollé.
    return bool(immat and vol["decolle"] and plaque(vol["immat"]) == plaque(immat) and debut - 600 <= t <= fin + 300)


def decoder(brut):
    """Une entité de la liste complète, ou None si le morceau n'en est pas une."""
    try:
        e = json.loads(brut.rstrip().rstrip(b",]"))
    except ValueError:
        return None
    return e if isinstance(e, dict) else None


class Client:
    def __init__(self, adresse, jeton):
        self.adresse, self.jeton = adresse, jeton
        # Réseau local : on ignore un éventuel proxy du système.
        self._ouvrir = urllib.request.build_opener(urllib.request.ProxyHandler({}), SansRedirection()).open

    def _demander(self, chemin):
        """La réponse ouverte, ou None si elle n'existe pas."""
        requete = urllib.request.Request(self.adresse + chemin, headers={"Authorization": f"Bearer {self.jeton}"})
        try:
            return self._ouvrir(requete, timeout=DELAI_S)
        except urllib.error.HTTPError as e:
            e.close()
            if e.code == 404:
                return None
            if e.code in (401, 403):
                raise Refus("Home Assistant refuse le jeton") from None
            raise OSError(f"Home Assistant répond par l'erreur {e.code}") from None

    def parcourir(self):
        """Le texte brut de chaque entité, l'une après l'autre : la liste entière pèserait trop en mémoire."""
        r = self._demander("/api/states")
        if r is None:
            return
        with r:
            reste, lu = b"", 0
            while morceau := r.read(65536):
                lu += len(morceau)
                if lu > LISTE_MAX:
                    raise OSError("réponse trop volumineuse")
                *entites, reste = re.split(rb'(?=\{"entity_id": ?")', reste + morceau)
                yield from (e for e in entites if e.startswith(b"{"))
                if len(reste) > TAILLE_MAX:
                    raise OSError("réponse trop volumineuse")
            if reste.startswith(b"{"):
                yield reste

    def etat(self, entite):
        """L'état d'une entité, ou None si elle n'existe pas."""
        r = self._demander("/api/states/" + entite)
        if r is None:
            return None
        with r:
            octets = r.read(TAILLE_MAX + 1)
        if len(octets) > TAILLE_MAX:
            raise OSError("réponse trop volumineuse")
        etat = json.loads(octets)
        if not isinstance(etat, dict):
            raise ValueError("réponse inattendue")
        return etat

    def relever(self):
        """{"LIL": {"arrivee": {"a": instant du relevé, "vols": [...]}, "depart": ...}}"""
        tableaux = {}
        for n in range(1, SUIVIS + 1):
            suffixe = "" if n == 1 else f"_{n}"
            suivi = self.etat("text.flightradar24_airport_track" + suffixe)
            code = (texte(suivi.get("state")) or "").upper() if suivi else ""
            if not re.fullmatch(r"[A-Z]{3,4}", code):
                continue
            tableau = {}
            for sens, (nom, _) in SENS.items():
                e = self.etat(f"sensor.flightradar24_airport_{nom}{suffixe}")
                vols = ((e or {}).get("attributes") or {}).get("flights")
                if not isinstance(vols, list) or e.get("state") in ("unavailable", "unknown"):
                    continue
                try:
                    a = int(datetime.fromisoformat((e.get("last_reported") or e.get("last_updated")).replace("Z", "+00:00")).timestamp())
                except (AttributeError, TypeError, ValueError):
                    a = None
                tableau[sens] = {"a": a, "vols": [v for v in (lire_vol(x, sens) for x in vols) if v]}
            if tableau:
                tableaux[code] = tableau
        return tableaux


class Tableaux:
    """Relève Home Assistant en boucle. Le fichier d'accès est relu dès qu'il change, sans redémarrage."""

    def __init__(self, acces=ACCES, villes=None, garder=(), entendus=None, mouvements=None, memoire=None, noter=None):
        self.acces, self.villes, self.garder = Path(acces), villes or {}, set(garder)
        self.memoire = memoire and Path(memoire)  # les vols annoncés, gardés d'un démarrage à l'autre
        self.noter = noter  # reçoit chaque relevé, pour la ponctualité
        self.mouvements = mouvements  # les atterrissages et décollages captés à cet aéroport
        self.entendus = entendus  # les avions entendus récemment par l'antenne
        self._verrou = threading.Lock()
        self._tableaux, self._passages, self._captes = {}, {}, {}
        self._noms, self._depuis, self._vu_a = {}, None, None  # avant « depuis », on ignore ce que le tableau annonçait
        self._se_souvenir()
        self._marque, self._client, self._refuse = None, None, False
        self.etat, self.erreur = "absent", None

    def _se_souvenir(self):
        try:
            d = json.loads(self.memoire.read_text(encoding="utf-8")) if self.memoire else None
            if d:
                passages = {cle(v): v for v in d["vols"] if instant(v)}
                self._depuis, self._vu_a, self._passages = int(d["depuis"]), int(d["vu_a"]), passages
        except FileNotFoundError:
            pass
        except (OSError, ValueError, KeyError, TypeError) as e:
            print(f"tableaux : mémoire illisible ({type(e).__name__})", file=sys.stderr, flush=True)

    def _retenir(self):
        if not self.memoire:
            return
        neuf = self.memoire.with_suffix(".tmp")
        try:
            neuf.write_text(json.dumps({"depuis": self._depuis, "vu_a": self._vu_a, "vols": list(self._passages.values())}, ensure_ascii=False), encoding="utf-8")
            os.replace(neuf, self.memoire)
        except OSError as e:
            print(f"tableaux : mémoire non écrite ({e})", file=sys.stderr, flush=True)

    def demarrer(self):
        threading.Thread(target=self._boucle, daemon=True).start()

    def _boucle(self):
        suivant = noter = 0
        while True:
            try:
                if self._recharger():
                    suivant = 0
                if self._client and not self._refuse and time.monotonic() >= suivant:
                    suivant = time.monotonic() + (RELEVE_S if self.relever(time.time()) else PANNE_S)
                    noter = 0
                if self._client and time.monotonic() >= noter:
                    noter = time.monotonic() + CAPTES_S
                    self.noter_captes(time.time())
            except Exception as e:  # les tableaux sont facultatifs : le reste du radar continue
                print(f"tableaux : {type(e).__name__} {e}", file=sys.stderr, flush=True)
            time.sleep(5)

    def client(self):
        """L'accès à Home Assistant pour les autres lectures, ou None s'il manque ou s'il est refusé."""
        with self._verrou:
            return None if self._refuse else self._client

    def refuser(self, erreur):
        with self._verrou:
            self.etat, self.erreur, self._refuse = "panne", erreur, True

    def _recharger(self):
        """Vrai si l'adresse ou le jeton vient de changer."""
        try:
            s = self.acces.stat()
            marque = (s.st_mtime_ns, s.st_ino)
        except OSError:
            marque = None
        if marque == self._marque:
            return False
        self._marque, client = marque, None
        if marque:
            try:
                d = json.loads(self.acces.read_text(encoding="utf-8"))
                client = Client(d["adresse"], d["jeton"])
            except (OSError, ValueError, KeyError, TypeError) as e:
                print(f"tableaux : accès illisible ({type(e).__name__})", file=sys.stderr, flush=True)
        with self._verrou:
            self._client, self._refuse, self._tableaux = client, False, {}
            self.etat, self.erreur = ("connexion" if client else "absent"), None
        return True

    def relever(self, t):
        try:
            tableaux = self._client.relever()
        except (Refus, OSError, ValueError) as e:
            refuse = isinstance(e, Refus)
            erreur = str(e) if refuse else "Home Assistant ne répond pas"
            with self._verrou:
                if self.etat != "panne":
                    print(f"tableaux : {e}", file=sys.stderr, flush=True)
                self.etat, self.erreur, self._refuse = "panne", erreur, refuse
            return False
        for tableau in tableaux.values():
            for s in tableau.values():
                for v in s["vols"]:
                    v["ville"] = self.villes.get(v["ville"], v["ville"])
        with self._verrou:
            self._tableaux, self.etat, self.erreur = tableaux, "connecte", None
            self._noms.update({v["cie"]: v["compagnie"] for x in tableaux.values() for s in x.values() for v in s["vols"] if v["cie"] and v["compagnie"]})
            suivis = self.garder & set(tableaux)
            if suivis:
                if self._vu_a is None or t - self._vu_a > OUBLI_S:
                    self._depuis = int(t)
                self._vu_a = int(t)
            for code in suivis:
                for sens, s in tableaux[code].items():
                    for v in s["vols"]:
                        self._passages[cle(v)] = {**v, "vu": int(t)}
            self._passages = {c: v for c, v in self._passages.items() if instant(v) > t - GARDE_S}
        if suivis:
            self._retenir()
        if self.noter:
            self.noter(tableaux, t)
        return True

    def noter_captes(self, t):
        """Retient quel avion entendu par l'antenne faisait quel vol, même une fois qu'il est parti."""
        recents = self.entendus(t - ENTENDUS_S) if self.entendus else []
        par_vol, par_plaque = {}, {}
        for x in recents:
            if x[1]:
                par_vol.setdefault(x[1], []).append(x)
            if x[2]:
                par_plaque.setdefault(plaque(x[2]), []).append(x)
        with self._verrou:
            annonces = [v for tableau in self._tableaux.values() for s in tableau.values() for v in s["vols"]]
            for v in (*annonces, *(v for v in self._passages.values() if instant(v) > t - ICI_PASSE_S)):  # même déjà retiré par Home Assistant
                for code, indicatif, immat, quand in (*par_vol.get(v["indicatif"], ()), *(par_plaque.get(plaque(v["immat"]), ()) if v["immat"] else ())):
                    connu = self._captes.get(cle(v))
                    if est_capte(v, indicatif, immat, quand) and (not connu or quand > connu["t"]):
                        self._captes[cle(v)] = {"hex": code, "t": quand}
            self._captes = {c: x for c, x in self._captes.items() if x["t"] > t - GARDE_S}

    def tableau(self, codes, t, avions=(), passe=False):
        """Le tableau d'un aéroport, d'après ses codes (IATA et OACI). Les avions reçus sont reliés à leur vol.

        passe : les vols terminés des deux derniers jours, du plus récent au plus ancien, à l'aéroport surveillé seulement.
        """
        with self._verrou:
            etat, erreur = self.etat, self.erreur
            trouves = [self._tableaux[c] for c in codes if c in self._tableaux]
            captes = dict(self._captes)
        if not trouves:
            return {"etat": "absent" if etat == "connecte" else etat, "erreur": erreur}
        locaux = {a["hex"] for a in avions if a["source"] == "locale"}
        recus = {a["indicatif"]: a["hex"] for a in avions if a["indicatif"]}
        plaques = {plaque(a["immat"]): a["hex"] for a in avions if a["immat"]}
        ici = bool(self.garder & set(codes))
        passe = passe and ici
        duree = HISTORIQUE_S if passe else ICI_PASSE_S if ici else PASSE_S
        reponse = {"etat": etat, "erreur": erreur, "passe": passe, "depuis": self._depuis if ici else None}
        if passe:  # un même indicatif revient chaque jour : l'avion reçu en ce moment ne fait pas ces vols
            avions, recus, plaques = (), {}, {}
        captes_ici = self.mouvements(t - duree) if ici and self.mouvements else []
        for sens in SENS:
            # Un aéroport suivi deux fois, sous ses deux codes : le relevé le plus récent.
            s = max((x[sens] for x in trouves if sens in x), key=lambda x: x["a"] or 0, default=None)
            if not s:
                continue
            vols = []
            tous = self._completer(sens, s["vols"], captes_ici, t, duree) if ici else s["vols"]
            for v in sorted(tous, key=lambda v: v["reel"] or v["prevu"] or v["estime"], reverse=passe):
                if passe and (v["situation"] in ("prevu", "en_vol") or instant(v) > t):
                    continue
                if "hors" in v:
                    vols.append({**v, "direct": any(a["hex"] == v["hex"] for a in avions)})
                    continue
                if instant(v) < t - duree and v["situation"] != "en_vol":
                    continue
                code = recus.get(v["indicatif"])
                if not code and v["immat"] and v["situation"] in ("en_vol", "parti"):
                    code = plaques.get(plaque(v["immat"]))
                capte = captes.get(cle(v)) or v.get("mouvement")
                vols.append({**{c: x for c, x in v.items() if c not in ("debut", "fin", "cie", "mouvement", "vu")}, "hex": code or (capte and capte["hex"]), "direct": bool(code),
                             "capte": int(t) if code in locaux else capte and capte["t"]})
            reponse[sens] = {"a": s["a"], "ancien": s["a"] is not None and t - s["a"] > VIEUX_S, "vols": vols}
        return reponse

    def _completer(self, sens, annonces, mouvements, t, duree):
        """Le tableau, plus les vols terminés que Home Assistant a déjà retirés et ceux que seule l'antenne a vus."""
        vols = {cle(v): v for v in annonces}
        with self._verrou:
            passages = [v for c, v in self._passages.items() if c[0] == sens]
            for v in passages:
                c = cle(v)
                if c in vols or instant(v) <= t - duree:
                    continue
                if v["situation"] in ANNULES:
                    if duree == HISTORIQUE_S:
                        vols[c] = v
                elif v["reel"]:
                    vols[c] = v
                elif self._retire(v, passages):
                    # Home Assistant retire souvent un départ pendant que l'avion roule encore : on ne le dit pas parti.
                    attente = t - max(instant(v), v["vu"]) < SANS_NOUVELLE_S
                    # Un vol retardé est retiré à son heure prévue : jusqu'à l'heure estimée, il reste annoncé.
                    vols[c] = v if t < instant(v) else {**v, "situation": "en_cours" if attente else "non_confirme"}
        pris, hors = set(), []
        for m in mouvements:
            if m["sens"] != sens:
                continue
            v = self.passage(sens, m["indicatif"], m["immat"], m["t"], True)
            if v and cle(v) not in pris:
                pris.add(cle(v))
                v = {**vols.get(cle(v), v), "mouvement": {"hex": m["hex"], "t": m["t"]}}
                if not v["reel"]:  # l'antenne l'a vu avant que le tableau ne le dise
                    v.update(reel=m["t"], situation="pose" if sens == "arrivee" else "parti")
                vols[cle(v)] = v
            else:
                nom = self._noms.get((m["indicatif"] or "")[:3])
                hors.append({"sens": sens, "prevu": None, "estime": None, "reel": m["t"], "situation": "pose" if sens == "arrivee" else "parti",
                             "numero": None, "retard_origine": None, "decolle": m["t"] if sens == "depart" else None, "capte": m["t"],
                             # Capté avant le premier relevé : il était peut-être annoncé, on ne le dit pas absent.
                             "hors": self._depuis is not None and m["t"] >= self._depuis,
                             **{c: m.get(c) for c in ("hex", "indicatif", "immat", "type", "compagnie", "ville", "code", "escale")}, "compagnie": nom or m.get("compagnie")})
        return [*vols.values(), *hors]

    @staticmethod
    def _retire(v, passages):
        """Vrai si ce vol, sans heure réelle, a quitté le tableau vers son heure, et non parce qu'il est annulé ou reprogrammé."""
        if "vu" not in v or min(instant(v), v["prevu"] or instant(v)) - v["vu"] > RETRAIT_S or (v["sens"] == "arrivee" and not v["decolle"]):
            return False
        return not any(u.get("vu", 0) > v["vu"] and (v["numero"] and v["numero"] == u["numero"] or v["indicatif"] and v["indicatif"] == u["indicatif"])
                       and abs(instant(u) - instant(v)) < 12 * 3600 for u in passages)

    def passage(self, sens, indicatif, immat, t, large=False):
        """Le vol du tableau qui correspond à un mouvement capté, ou None.

        large : accepte aussi le seul vol sans indicatif ni immatriculation de la même compagnie, à une demi-heure près.
        """
        with self._verrou:
            vols = [v for (s, _, _), v in self._passages.items() if s == sens and v["situation"] not in ANNULES]
        for champ, valeur in (("indicatif", indicatif), ("immat", immat)):
            proches = [v for v in vols if valeur and plaque(v[champ]) == plaque(valeur) and abs(instant(v) - t) <= (3 if champ == "indicatif" and not v["reel"] else 1) * PROCHE_S]
            if proches:
                return min(proches, key=lambda v: abs(instant(v) - t))
        cie = (indicatif or "")[:3]
        seuls = [v for v in vols if large and cie and not v["indicatif"] and not v["immat"] and v["cie"]
                 and FAMILLE.get(cie, cie) == FAMILLE.get(v["cie"], v["cie"]) and abs(instant(v) - t) <= 1800]
        if len(seuls) == 1:
            return seuls[0]
        return None


# --- Commande à lancer sur la VM -----------------------------------------------------------------
def essayer(adresse, jeton):
    """Les tableaux trouvés ; s'arrête avec une explication si l'accès ne marche pas."""
    try:
        tableaux = Client(adresse, jeton).relever()
    except Refus:
        sys.exit("\nHome Assistant refuse ce jeton. Copie-le en entier, puis relance la même commande.")
    except (OSError, ValueError) as e:
        sys.exit(f"\nHome Assistant ne répond pas correctement à {adresse} : {e}.\nVérifie l'adresse, puis relance la même commande.")
    if not tableaux:
        sys.exit("\nHome Assistant répond, mais aucun tableau de l'intégration FlightRadar24 n'a été trouvé.")
    return tableaux


def montrer(tableaux):
    for code, t in tableaux.items():
        print(f"  {code} : {len(t.get('arrivee', {}).get('vols', []))} arrivées, {len(t.get('depart', {}).get('vols', []))} départs")


def enregistrer(adresse, jeton):
    provisoire = ACCES.with_suffix(".essai")
    provisoire.unlink(missing_ok=True)
    try:
        # Lisible par root et par l'application seulement.
        with open(os.open(provisoire, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600), "w", encoding="utf-8") as f:
            json.dump({"adresse": adresse, "jeton": jeton}, f)
        os.chown(provisoire, 0, grp.getgrnam(GROUPE).gr_gid)
        provisoire.chmod(0o640)
        os.replace(provisoire, ACCES)
    finally:
        provisoire.unlink(missing_ok=True)


def main():
    action = sys.argv[1] if len(sys.argv) == 2 else None
    if action not in ("configurer", "etat", "supprimer"):
        sys.exit(__doc__)
    if os.geteuid() != 0:
        sys.exit("Il faut les droits administrateur : ajoute sudo devant la commande.")
    if action == "supprimer":
        ACCES.unlink(missing_ok=True)
        print("Adresse et jeton oubliés. Pense à supprimer aussi le jeton dans Home Assistant.")
    elif action == "etat":
        if not ACCES.exists():
            sys.exit("Aucun Home Assistant n'est réglé : sudo radar-homeassistant configurer")
        d = json.loads(ACCES.read_text(encoding="utf-8"))
        print(f"Home Assistant : {d['adresse']}")
        montrer(essayer(d["adresse"], d["jeton"]))
    else:
        print("Le jeton saisi ici reste sur cette VM.\n")
        try:
            adresse = lire_adresse(input("1/2 Adresse de Home Assistant sur ton réseau (http://IP:PORT) : "))
            if not adresse:
                sys.exit("Il faut une adresse complète, qui commence par http:// ou https://. Rien n'a été modifié.")
            jeton = "".join(getpass.getpass("2/2 Jeton d'accès longue durée (rien ne s'affiche) : ").split())
        except (EOFError, KeyboardInterrupt):
            sys.exit("\nInterrompu. Rien n'a été modifié.")
        if not re.fullmatch(r"[A-Za-z0-9._-]{20,1000}", jeton):
            sys.exit("Ce n'est pas un jeton complet. Rien n'a été modifié.")
        tableaux = essayer(adresse, jeton)
        enregistrer(adresse, jeton)
        print("\nC'est réglé. Aéroports trouvés :")
        montrer(tableaux)
        print("Les tableaux apparaissent dans la page Lesquin en moins d'une minute.")


if __name__ == "__main__":
    main()
