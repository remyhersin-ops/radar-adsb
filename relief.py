"""Portée théorique de l'antenne : jusqu'où le relief et la rondeur de la Terre laissent voir un avion.

Le calcul est fait ici. Seules des dalles d'altitude de 100 km de côté sont téléchargées, autour de la région :
la position de l'antenne n'est envoyée à personne.
"""
import json
import math
import struct
import sys
import time
import urllib.request
import zlib
from array import array
from pathlib import Path

URL = "https://s3.amazonaws.com/elevation-tiles-prod/terrarium/{z}/{x}/{y}.png"
ZOOM = 8              # un point tous les 400 m environ en France
RAYON_KM = 200        # plus loin, la rondeur de la Terre cache déjà tout relief ordinaire
TERRE_KM = 6371
COURBURE_KM = TERRE_KM * 4 / 3  # la radio suit un peu la courbure de la Terre
PAS = [k / 2 for k in range(1, 60)] + [float(k) for k in range(30, RAYON_KM + 1)]


def lire_png(octets):
    """Pixels d'un PNG RVB 8 bits non entrelacé, ligne par ligne. Pas de bibliothèque d'images à installer."""
    if octets[:8] != b"\x89PNG\r\n\x1a\n":
        raise ValueError("ce n'est pas une image PNG")
    i, donnees, entete = 8, b"", None
    while i < len(octets):
        n, genre = struct.unpack(">I4s", octets[i:i + 8])
        if genre == b"IHDR":
            entete = struct.unpack(">IIBBBBB", octets[i + 8:i + 21])
        elif genre == b"IDAT":
            donnees += octets[i + 8:i + 8 + n]
        i += n + 12
    if entete != (256, 256, 8, 2, 0, 0, 0):
        raise ValueError("format d'image inattendu")
    largeur, pas = 256, 3
    brut, avant, lignes = zlib.decompress(donnees), bytearray(largeur * pas), []
    for y in range(256):
        d = y * (largeur * pas + 1)
        filtre, l = brut[d], bytearray(brut[d + 1:d + 1 + largeur * pas])
        if filtre == 2:
            l = bytearray((a + b) & 255 for a, b in zip(l, avant))
        elif filtre:
            for k in range(len(l)):
                g, h = l[k - pas] if k >= pas else 0, avant[k]
                if filtre == 1:
                    p = g
                elif filtre == 3:
                    p = (g + h) // 2
                else:
                    c = avant[k - pas] if k >= pas else 0
                    e = g + h - c
                    p = min((abs(e - g), 0, g), (abs(e - h), 1, h), (abs(e - c), 2, c))[2]
                l[k] = (l[k] + p) & 255
        lignes.append(l)
        avant = l
    return lignes


def destination(centre, cap, km):
    a, d, c = math.radians(centre[0]), km / TERRE_KM, math.radians(cap)
    lat = math.asin(math.sin(a) * math.cos(d) + math.cos(a) * math.sin(d) * math.cos(c))
    lon = math.radians(centre[1]) + math.atan2(math.sin(c) * math.sin(d) * math.cos(a), math.cos(d) - math.sin(a) * math.sin(lat))
    return math.degrees(lat), math.degrees(lon)


def telecharger(x, y):
    requete = urllib.request.Request(URL.format(z=ZOOM, x=x, y=y), headers={"User-Agent": "radar-adsb"})
    with urllib.request.urlopen(requete, timeout=20) as r:
        return r.read(1_000_000)


def relever(centre, dalle=telecharger, pause=.2):
    """Altitude du sol en mètres, sur 360 rayons, dalle par dalle pour ménager la mémoire."""
    n = 2 ** ZOOM * 256
    demandes = {}
    for i, (cap, km) in enumerate([(0, 0)] + [(c, k) for c in range(360) for k in PAS]):
        lat, lon = destination(centre, cap, km)
        s = math.sin(math.radians(lat))
        x, y = int((lon + 180) / 360 % 1 * n), int((.5 - math.log((1 + s) / (1 - s)) / (4 * math.pi)) * n)
        demandes.setdefault((x >> 8, y >> 8), array("I")).extend((i, x & 255, y & 255))
    sol = array("h", bytes(2 * (1 + 360 * len(PAS))))
    for (x, y), points in demandes.items():
        lignes = lire_png(dalle(x, y))
        for k in range(0, len(points), 3):
            l, c = lignes[points[k + 2]], 3 * points[k + 1]
            # Les fonds marins sont ramenés au niveau de la mer.
            sol[points[k]] = max(0, round(l[c] * 256 + l[c + 1] + l[c + 2] / 256 - 32768))
        time.sleep(pause)
    return sol


def portees(sol, hauteur_m, altitude_ft):
    """Distance maximale en km, tous les degrés, pour un avion à cette altitude."""
    antenne, avion, n = (sol[0] + hauteur_m) / 1000, altitude_ft * .0003048, len(PAS)
    resultat = []
    for cap in range(360):
        d = 1 + cap * n
        horizon = max((sol[d + k] / 1000 - antenne) / km - km / (2 * COURBURE_KM) for k, km in enumerate(PAS))
        reste = horizon * horizon + 2 * (avion - antenne) / COURBURE_KM
        resultat.append(round(COURBURE_KM * (math.sqrt(reste) - horizon), 1) if reste > 0 else 0)
    return resultat


class Relief:
    """Le relief autour de l'antenne, téléchargé une seule fois puis gardé sur le disque."""

    def __init__(self, centre, dossier):
        self.centre, self.fichier = centre, Path(dossier) / "relief.json"
        self.sol, self.etat = None, "calcul" if centre else "indisponible"
        self._calculs = {}

    def charger(self):
        try:
            d = json.loads(self.fichier.read_text())
            if d["centre"] == list(self.centre) and len(d["sol"]) == 1 + 360 * len(PAS):
                self.sol = array("h", d["sol"])
        except (OSError, ValueError, KeyError, TypeError, OverflowError):
            pass
        if self.sol is None:
            self.sol = relever(self.centre)
            self.fichier.write_text(json.dumps({"centre": list(self.centre), "sol": list(self.sol)}, separators=(",", ":")))
        self.etat = "pret"

    def boucle(self):
        while self.centre and self.sol is None:
            try:
                self.charger()
            except Exception as e:  # relief facultatif : on réessaie plus tard
                print(f"relief : {type(e).__name__} {e}", file=sys.stderr, flush=True)
                if self.sol is None:
                    self.etat = "indisponible"
                    time.sleep(3600)
                else:  # calculé, mais pas écrit sur le disque
                    self.etat = "pret"

    def theorique(self, hauteur_m, altitude_ft):
        if self.sol is None:
            return None
        cle = hauteur_m, altitude_ft
        if cle not in self._calculs:
            if len(self._calculs) > 30:
                self._calculs.clear()
            self._calculs[cle] = portees(self.sol, hauteur_m, altitude_ft)
        return self._calculs[cle]
