"""Fabrique aeroports.csv.gz : nom, ville, pays, altitude et fuseau horaire des aéroports qui ont un code OACI.

Usage : python3 outils/fabriquer_aeroports.py DOSSIER   (demande le module timezonefinder, sur le poste de développement seulement)
DOSSIER contient airports.csv d'OurAirports (domaine public), téléchargé s'il manque. Les contours des fuseaux viennent d'OpenStreetMap (ODbL).
"""
import csv
import gzip
import io
import re
import sys
import urllib.request
from pathlib import Path

from timezonefinder import TimezoneFinder

SOURCE = "https://raw.githubusercontent.com/davidmegginson/ourairports-data/main/airports.csv"
SORTIE = Path(__file__).resolve().parent.parent / "aeroports.csv.gz"

brut = Path(sys.argv[1]) / "airports.csv"
if not brut.exists():
    urllib.request.urlretrieve(SOURCE, brut)
fuseaux, lignes = TimezoneFinder(), {}
with open(brut, newline="", encoding="utf-8") as f:
    for r in csv.DictReader(f):
        code = r["icao_code"] or r["ident"]
        if r["type"] not in ("large_airport", "medium_airport", "small_airport") or not re.fullmatch(r"[A-Z]{4}", code):
            continue
        if code in lignes and not r["icao_code"]:
            continue
        lat, lon = float(r["latitude_deg"]), float(r["longitude_deg"])
        nom = re.sub(r"\s+(International\s+)?(Airport|Airfield|Aerodrome|Airpark|Airstrip)\b", "", r["name"]).strip()
        lignes[code] = [code, r["iata_code"], nom, re.sub(r"\s*\(.*", "", r["municipality"]), r["iso_country"], f"{lat:.4f}", f"{lon:.4f}",
                        r["elevation_ft"], fuseaux.timezone_at(lng=lon, lat=lat) or ""]
texte = io.StringIO()
csv.writer(texte, lineterminator="\n").writerows(lignes[c] for c in sorted(lignes))
SORTIE.write_bytes(gzip.compress(texte.getvalue().encode(), 9, mtime=0))
print(len(lignes), "aéroports,", SORTIE.stat().st_size // 1024, "Ko")
