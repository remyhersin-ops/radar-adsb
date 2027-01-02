"""Fabrique web/fond.json (carte du monde) et web/pistes.json (aéroports et pistes).

Usage : python3 outils/fabriquer_fond.py DOSSIER
Les sources, toutes dans le domaine public, sont téléchargées dans DOSSIER si elles n'y sont pas déjà.
À relancer de temps en temps pour suivre les changements de pistes. L'installateur n'embarque que le résultat.
"""
import csv, json, math, re, sys, urllib.request
from pathlib import Path

NE = "https://raw.githubusercontent.com/nvkelso/natural-earth-vector/master/geojson/ne_10m_%s.geojson"
OA = "https://raw.githubusercontent.com/davidmegginson/ourairports-data/main/%s.csv"
WEB = Path(__file__).resolve().parent.parent / "web"
# Zone dessinée finement (ouest, sud, est, nord) ; ailleurs, le trait est simplifié davantage.
FINE = (-6, 46.5, 12, 55)
PAS_FIN, PAS = .002, .01
VILLES = {"Lille", "Reims", "Rouen", "Caen", "Amiens", "Metz", "Anvers", "Norwich", "Liège", "Eindhoven", "Troyes", "Orléans", "Le Mans", "Nancy"}
BOURGS = [["Tournai", 50.61, 3.39], ["Courtrai", 50.83, 3.27], ["Roubaix", 50.69, 3.17], ["Armentières", 50.69, 2.88],
          ["Lens", 50.43, 2.83], ["Douai", 50.37, 3.08], ["Valenciennes", 50.36, 3.52], ["Béthune", 50.53, 2.64],
          ["Dunkerque", 51.03, 2.38], ["Calais", 50.95, 1.85], ["Gand", 51.05, 3.72], ["Ypres", 50.85, 2.88],
          ["Arras", 50.29, 2.78], ["Mons", 50.45, 3.95], ["Cambrai", 50.18, 3.23], ["Saint-Omer", 50.75, 2.26],
          ["Boulogne", 50.73, 1.61], ["Bruges", 51.21, 3.22], ["Ostende", 51.23, 2.92]]

# Noms d'usage, plus courts que ceux de la source.
PAYS = {"République populaire de Chine": "Chine", "République démocratique du Congo": "RD Congo", "République du Congo": "Congo",
        "République centrafricaine": "Centrafrique", "République dominicaine": "Rép. dominicaine", "États fédérés de Micronésie": "Micronésie"}


def source(dossier, modele, nom):
    url = modele % nom
    chemin = dossier / url.rsplit("/", 1)[1]
    if not chemin.exists():
        urllib.request.urlretrieve(url, chemin)
    return chemin


def simplifier(points):
    """Douglas-Peucker, avec une tolérance plus serrée dans la zone fine."""
    garde = {0, len(points) - 1}
    pile = [(0, len(points) - 1)]
    while pile:
        a, b = pile.pop()
        (xa, ya), (xb, yb) = points[a][:2], points[b][:2]
        k = math.cos(math.radians((ya + yb) / 2))
        dx, dy = (xb - xa) * k, yb - ya
        n = dx * dx + dy * dy
        pire, ou = 0, None
        for i in range(a + 1, b):
            x, y = (points[i][0] - xa) * k, points[i][1] - ya
            t = max(0, min(1, (x * dx + y * dy) / n)) if n else 0
            d = math.hypot(x - t * dx, y - t * dy)
            lon, lat = points[i][:2]
            if FINE[0] <= lon <= FINE[2] and FINE[1] <= lat <= FINE[3]:
                d *= PAS / PAS_FIN
            if d > pire:
                pire, ou = d, i
        if pire > PAS:
            garde.add(ou)
            pile += [(a, ou), (ou, b)]
    return [points[i] for i in sorted(garde)]


def coder(points):
    """Latitude et longitude en millièmes de degré, chaque point en écart avec le précédent."""
    sortie, la, lo = [], 0, 0
    for x, y in (p[:2] for p in points):
        y2, x2 = round(max(-85, y) * 1000), round(x * 1000)
        if not sortie or (y2, x2) != (la, lo):
            sortie += [y2 - la, x2 - lo]
        la, lo = y2, x2
    return sortie


def raccorder(lignes):
    """Met bout à bout les morceaux de frontière qui se suivent, pour des pointillés réguliers."""
    lignes = [list(map(tuple, l)) for l in lignes]
    debuts = {}
    for i, l in enumerate(lignes):
        debuts.setdefault(l[0], []).append(i)
    pris, sortie = set(), []
    arrivees = {l[-1] for l in lignes}
    for i in sorted(range(len(lignes)), key=lambda i: lignes[i][0] in arrivees):
        if i in pris:
            continue
        pris.add(i)
        l = lignes[i]
        while True:
            suite = next((j for j in debuts.get(l[-1], ()) if j not in pris), None)
            if suite is None:
                break
            pris.add(suite)
            l = l + lignes[suite][1:]
        sortie.append(l)
    return sortie


def anneau(points):
    # Un contour fermé commence et finit au même point : on le coupe en deux pour le simplifier.
    m = max(range(len(points)), key=lambda i: math.dist(points[0][:2], points[i][:2]))
    code = coder(simplifier(points[:m + 1]) + simplifier(points[m:])[1:])
    return code if len(code) >= 8 else None


def polygones(objets):
    for o in objets:
        g = o["geometry"]
        for p in [g["coordinates"]] if g["type"] == "Polygon" else g["coordinates"]:
            a = [c for c in map(anneau, p) if c]
            if a and anneau(p[0]):
                yield a


def fond(dossier):
    def lire(nom):
        return json.loads(source(dossier, NE, nom).read_text())["features"]
    frontieres = []
    for o in lire("admin_0_boundary_lines_land"):
        p, g = o["properties"], o["geometry"]
        if p["FCLASS_FR"] == "Unrecognized" or p["FEATURECLA"] in ("Overlay limit", "Lease limit", "Unrecognized"):
            continue
        for l in [g["coordinates"]] if g["type"] == "LineString" else g["coordinates"]:
            frontieres.append(l)
    frontieres = [coder(simplifier(l)) for l in raccorder(frontieres)]
    lieux = []
    for o in lire("populated_places"):
        p = o["properties"]
        nom = p["NAME_FR"] or p["NAME"]
        la, lo = p["LATITUDE"], p["LONGITUDE"]
        zoom = p["MIN_ZOOM"]
        if nom in VILLES and FINE[0] <= lo <= FINE[2] and FINE[1] <= la <= FINE[3]:
            zoom = min(zoom, 5)
        if any(nom == b[0] and abs(la - b[1]) < .3 for b in BOURGS):
            continue
        lieux.append([nom, round(la, 2), round(lo, 2), round(max(3, zoom), 1), p["POP_MAX"]])
    lieux += [[*b, 7.4, 0] for b in BOURGS]
    lieux.sort(key=lambda v: (v[3], -v[4]))
    pays = [[PAYS.get(p["NAME_FR"], p["NAME_FR"] or p["NAME"]), round(p["LABEL_Y"], 1), round(p["LABEL_X"], 1), p["MIN_LABEL"]]
            for p in (o["properties"] for o in lire("admin_0_countries")) if p["MIN_LABEL"] <= 6]
    pays.sort(key=lambda v: v[3])
    lacs = [o for o in lire("lakes") if o["properties"]["scalerank"] <= 5]
    return {"terres": list(polygones(lire("land"))), "lacs": list(polygones(lacs)), "frontieres": frontieres,
            "pays": pays, "villes": [v[:4] for v in lieux]}


def metres(a, b, c, d):
    return math.hypot(a - c, (b - d) * math.cos(math.radians(a))) * 111195


def pistes(dossier):
    terrains, parcours = {}, {}
    with open(source(dossier, OA, "airports"), newline="") as f:
        for r in csv.DictReader(f):
            if r["type"] in ("large_airport", "medium_airport", "small_airport"):
                terrains[r["id"]] = r
    with open(source(dossier, OA, "runways"), newline="") as f:
        for r in csv.DictReader(f):
            if r["closed"] == "1" or r["airport_ref"] not in terrains:
                continue
            # Les aires d'hélicoptères et les hydrobases ne sont pas des pistes.
            if re.match(r"H\d*$", r["le_ident"]) or "WATER" in r["surface"].upper():
                continue
            try:
                a, b, c, d = (float(r[k]) for k in ("le_latitude_deg", "le_longitude_deg", "he_latitude_deg", "he_longitude_deg"))
            except ValueError:
                continue
            t = terrains[r["airport_ref"]]
            reel, annonce = metres(a, b, c, d), float(r["length_ft"] or 0) * .3048
            # Coordonnées incohérentes avec la longueur annoncée ou avec l'aéroport : piste écartée.
            if not 150 < reel < 7000 or (annonce and not .6 < reel / annonce < 1.6):
                continue
            la, lo = float(t["latitude_deg"]), float(t["longitude_deg"])
            if metres(la, lo, a, b) > 12000:
                continue
            s = r["surface"].upper()
            dur = bool(re.match(r"(ASP|CON|PEM|BIT|TAR|PAV|MAC|COM|BRI|MET|PSP|ASF|BET)", s)) or (not s and t["type"] != "small_airport")
            large = min(90, max(10, round(float(r["width_ft"] or 0) * .3048) or (45 if dur else 30)))
            parcours.setdefault(t["id"], []).append(
                [r["le_ident"], r["he_ident"], *(round(v * 1e5) for v in (a - la, b - lo, c - la, d - lo)), large, int(dur)])
    sortie = []
    for cle, t in terrains.items():
        code = t["icao_code"] or (t["ident"] if re.fullmatch(r"[A-Z]{4}", t["ident"]) else "")
        rang = ("large_airport", "medium_airport", "small_airport").index(t["type"])
        if cle not in parcours and not code:
            continue
        nom = re.sub(r"\s+(International\s+)?(Airport|Airfield|Aerodrome|Airpark|Airstrip)\b", "", t["name"]).strip()
        sortie.append([code, nom, float("%.5f" % float(t["latitude_deg"])), float("%.5f" % float(t["longitude_deg"])), rang, parcours.get(cle, [])])
    sortie.sort(key=lambda t: t[4])
    return sortie


if __name__ == "__main__":
    dossier = Path(sys.argv[1])
    dossier.mkdir(parents=True, exist_ok=True)
    for nom, contenu in (("fond", fond(dossier)), ("pistes", pistes(dossier))):
        corps = json.dumps(contenu, ensure_ascii=False, separators=(",", ":"))
        (WEB / f"{nom}.json").write_text(corps)
        print(nom, len(corps.encode()) // 1024, "Ko")
