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
SUIVIS = 10               # Home Assistant numérote les aéroports suivis : rien, _2, _3…
VIEUX_S = 3600            # au-delà, le tableau est signalé comme ancien
PASSE_S = 3600            # un vol terminé reste affiché une heure
GARDE_S = 26 * 3600       # pour donner sa ville à un mouvement capté dans les dernières 24 h
PROCHE_S = 2 * 3600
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
           "code": texte(brut.get("airport_code_iata")), "escale": texte(brut.get("airport_code_icao")), "retard_origine": None}
    # Une arrivée sans heure estimée peut déjà être en retard au départ de l'autre ville.
    if situation == "prevu" and sens == "arrivee" and not estime:
        a, b = nombre(brut.get(f"time_scheduled_{autre}")), nombre(brut.get(f"time_estimated_{autre}"))
        if a and b and b - a >= 15 * 60:
            vol["retard_origine"] = (b - a) // 60
    return vol


def instant(vol):
    return vol["reel"] or vol["estime"] or vol["prevu"]


class Client:
    def __init__(self, adresse, jeton):
        self.adresse, self.jeton = adresse, jeton
        # Réseau local : on ignore un éventuel proxy du système.
        self._ouvrir = urllib.request.build_opener(urllib.request.ProxyHandler({}), SansRedirection()).open

    def etat(self, entite):
        """L'état d'une entité, ou None si elle n'existe pas."""
        requete = urllib.request.Request(f"{self.adresse}/api/states/{entite}", headers={"Authorization": f"Bearer {self.jeton}"})
        try:
            with self._ouvrir(requete, timeout=DELAI_S) as r:
                octets = r.read(TAILLE_MAX + 1)
        except urllib.error.HTTPError as e:
            e.close()
            if e.code == 404:
                return None
            if e.code in (401, 403):
                raise Refus("Home Assistant refuse le jeton") from None
            raise OSError(f"Home Assistant répond par l'erreur {e.code}") from None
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

    def __init__(self, acces=ACCES, villes=None, garder=()):
        self.acces, self.villes, self.garder = Path(acces), villes or {}, set(garder)
        self._verrou = threading.Lock()
        self._tableaux, self._passages = {}, {}
        self._marque, self._client, self._refuse = None, None, False
        self.etat, self.erreur = "absent", None

    def demarrer(self):
        threading.Thread(target=self._boucle, daemon=True).start()

    def _boucle(self):
        suivant = 0
        while True:
            try:
                if self._recharger():
                    suivant = 0
                if self._client and not self._refuse and time.monotonic() >= suivant:
                    suivant = time.monotonic() + (RELEVE_S if self.relever(time.time()) else PANNE_S)
            except Exception as e:  # les tableaux sont facultatifs : le reste du radar continue
                print(f"tableaux : {type(e).__name__} {e}", file=sys.stderr, flush=True)
            time.sleep(5)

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
            for code in self.garder & set(tableaux):
                for sens, s in tableaux[code].items():
                    for v in s["vols"]:
                        if v["situation"] not in ("annule", "deroute"):
                            self._passages[sens, v["numero"] or v["indicatif"], v["prevu"]] = v
            self._passages = {c: v for c, v in self._passages.items() if instant(v) > t - GARDE_S}
        return True

    def tableau(self, codes, t, avions=()):
        """Le tableau d'un aéroport, d'après ses codes (IATA et OACI). Les avions reçus sont reliés à leur vol."""
        with self._verrou:
            etat, erreur = self.etat, self.erreur
            trouves = [self._tableaux[c] for c in codes if c in self._tableaux]
        if not trouves:
            return {"etat": "absent" if etat == "connecte" else etat, "erreur": erreur}
        recus = {a["indicatif"]: a["hex"] for a in avions if a["indicatif"]}
        plaques = {plaque(a["immat"]): a["hex"] for a in avions if a["immat"]}
        reponse = {"etat": etat, "erreur": erreur}
        for sens in SENS:
            # Un aéroport suivi deux fois, sous ses deux codes : le relevé le plus récent.
            s = max((x[sens] for x in trouves if sens in x), key=lambda x: x["a"] or 0, default=None)
            if not s:
                continue
            vols = []
            for v in sorted(s["vols"], key=lambda v: v["prevu"] or instant(v)):
                if instant(v) < t - PASSE_S and v["situation"] != "en_vol":
                    continue
                code = recus.get(v["indicatif"])
                if not code and v["immat"] and v["situation"] in ("en_vol", "parti"):
                    code = plaques.get(plaque(v["immat"]))
                vols.append({**v, "hex": code})
            reponse[sens] = {"a": s["a"], "ancien": s["a"] is not None and t - s["a"] > VIEUX_S, "vols": vols}
        return reponse

    def passage(self, sens, indicatif, immat, t):
        """Le vol du tableau qui correspond à un mouvement capté, ou None."""
        with self._verrou:
            vols = [v for (s, _, _), v in self._passages.items() if s == sens]
        for cle, valeur in (("indicatif", indicatif), ("immat", immat)):
            proches = [v for v in vols if valeur and plaque(v[cle]) == plaque(valeur) and abs(instant(v) - t) <= PROCHE_S]
            if proches:
                return min(proches, key=lambda v: abs(instant(v) - t))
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
