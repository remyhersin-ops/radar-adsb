#!/usr/bin/env python3
"""Fabrique web/espaces.json à partir de l'export « XML-SIA » du Service de l'Information Aéronautique.

    python3 -I outils/fabriquer_espaces.py XML_SIA_2026-12-24.xml

L'export est gratuit (Licence Ouverte) et change toutes les quatre semaines : « Données aéronautiques
XML AIRAC », sur sia.aviation-civile.gouv.fr. On garde les CTR, TMA et zones P, R et D de métropole.
Les zones P dont le nom finit par L n'interdisent que les drones : elles sont laissées de côté.
"""
import json
import math
import sys
import xml.etree.ElementTree as ET
from pathlib import Path

GENRES = {"CTR": "ctr", "TMA": "tma", "P": "p", "R": "r", "D": "d"}
UNITES = {"ft AMSL": "FT", "FL": "FL", "ft ASFC": "SOL", "SFC": "SOL"}
TOLERANCE = .0004  # degré, environ 45 m
SORTIE = Path(__file__).resolve().parent.parent / "web/espaces.json"


def simplifier(points):
    """Douglas-Peucker, sur une ligne ouverte."""
    garder, pile = {0, len(points) - 1}, [(0, len(points) - 1)]
    while pile:
        a, b = pile.pop()
        (ya, xa), (yb, xb) = points[a], points[b]
        k = math.cos(math.radians(ya))
        dx, dy = (xb - xa) * k, yb - ya
        long, pire, ou = math.hypot(dx, dy), TOLERANCE, None
        for i in range(a + 1, b):
            px, py = (points[i][1] - xa) * k, points[i][0] - ya
            u = max(0, min(1, (px * dx + py * dy) / long ** 2)) if long else 0
            d = math.hypot(px - u * dx, py - u * dy)
            if d > pire:
                pire, ou = d, i
        if ou:
            garder.add(ou)
            pile += [(a, ou), (ou, b)]
    return [points[i] for i in sorted(garder)]


def contour(texte):
    """« lat,lon lat,lon… » → liste plate en millièmes de degré, chaque point relatif au précédent."""
    points = [tuple(map(float, p.split(","))) for p in texte.split()]
    if len(points) > 1 and points[0] == points[-1]:
        points.pop()
    if len(points) < 3:
        return None
    loin = max(range(len(points)), key=lambda i: math.dist(points[0], points[i]))
    points = simplifier(points[:loin + 1])[:-1] + simplifier(points[loin:] + points[:1])[:-1]
    ronds = []
    for p in points:
        q = (round(p[0] * 1000), round(p[1] * 1000))
        if not ronds or q != ronds[-1]:
            ronds.append(q)
    aire = sum(a[1] * b[0] - b[1] * a[0] for a, b in zip(ronds, ronds[1:] + ronds[:1]))
    if len(ronds) < 3 or not aire:
        return None
    if aire < 0:  # même sens partout : deux zones superposées ne s'effacent pas à l'écran
        ronds.reverse()
    plat, avant = [], (0, 0)
    for q in ronds:
        plat += [q[0] - avant[0], q[1] - avant[1]]
        avant = q
    return plat


def limite(volume, nom):
    """[valeur, unité] ou [valeur, unité, autre limite en pieds au-dessus du sol]."""
    unite = UNITES[volume.findtext(nom + "RefUnite")]
    sortie = [int(volume.findtext(nom)), unite]
    if volume.findtext(nom + "2"):
        sortie.append(int(volume.findtext(nom + "2")))
    return sortie


def lire(chemin):
    situation = ET.parse(chemin).getroot().find("Situation")
    espaces = {}
    for e in situation.find("EspaceS"):
        genre, nom = e.findtext("TypeEspace"), e.findtext("Nom") or ""
        territoire = e.get("lk")[1:].split("]")[0]
        if genre in GENRES and territoire.startswith("LF") and not (genre == "P" and nom.endswith(" L")):
            espaces[e.get("pk")] = (genre, nom)
    parties, ecartees = {}, []
    for p in situation.find("PartieS"):
        espace = espaces.get(p.find("Espace").get("pk"))
        if not espace:
            continue
        genre, nom = espace
        partie = (p.findtext("NomPartie") or "").strip(" .")
        nom = f"{genre} {nom}" if genre in ("CTR", "TMA") else f"LF-{genre} {nom}"
        points = contour(p.findtext("Geometrie") or "")
        if points:
            parties[p.get("pk")] = (GENRES[genre], f"{nom} {partie}".strip().replace(" /", "/"), points)
        else:
            ecartees.append(nom)
    zones = []
    for v in situation.find("VolumeS"):
        partie = parties.get(v.find("Partie").get("pk"))
        if partie:
            genre, nom, points = partie
            zones.append({"n": nom, "g": genre, "c": v.findtext("Classe"), "b": limite(v, "Plancher"), "h": limite(v, "Plafond"),
                          "t": int(v.findtext("HorCode") != "H24"), "p": points})
    zones.sort(key=lambda z: (z["g"], z["n"]))
    return {"date": situation.get("effDate"), "source": "SIA", "zones": zones}, ecartees


if __name__ == "__main__":
    donnees, ecartees = lire(sys.argv[1])
    SORTIE.write_text(json.dumps(donnees, ensure_ascii=False, separators=(",", ":")) + "\n", encoding="utf-8")
    print(f"{len(donnees['zones'])} zones au {donnees['date']}, {SORTIE.stat().st_size // 1024} Ko. Sans contour exploitable : {', '.join(ecartees) or 'aucune'}")
