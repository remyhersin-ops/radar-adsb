import contextlib, gzip, io, json, math, socket, sqlite3, ssl, struct, subprocess, sys, tempfile, threading, time, unittest, urllib.request
from datetime import datetime, timezone
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path
RACINE = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(RACINE))
import aeroports
import calques
import carnet
import certificat
import configurer
import maison
import maj
import ponctualite
import recompter
import relief
import sauvegarde
import serveur
import tableaux
EXEMPLE = RACINE / "exemple" / "aircraft.json"


class Exemple(unittest.TestCase):
    def setUp(self):
        r = serveur.fusionner([serveur.SourceDemo(EXEMPLE)])
        self.avions = {a["hex"]: a for a in r["avions"]}

    def test_comptes(self):
        self.assertEqual(len(self.avions), 11)
        self.assertEqual(sum(a["position_recente"] for a in self.avions.values()), 9)

    def test_position_ancienne(self):
        a = self.avions["3900a9"]
        self.assertFalse(a["position_recente"])
        self.assertAlmostEqual(a["position_age_s"], 138.2)
        self.assertIsNone(a["squawk"])
        self.assertIsNone(a["altitude_ft"])

    def test_versions(self):
        versions = json.loads((Path(serveur.__file__).parent / "web/versions.json").read_text(encoding="utf-8"))
        numeros = [tuple(map(int, v["version"].split("."))) for v in versions]
        self.assertEqual(numeros, sorted(set(numeros), reverse=True))
        self.assertEqual(serveur.VERSION, versions[0]["version"])
        for v in versions:
            time.strptime(v["date"], "%Y-%m-%d")
            self.assertTrue(v["nouveautes"])

    def test_encore_recu(self):
        """« Voir sur la carte » n'est proposé que pour un avion reçu en ce moment."""
        with tempfile.TemporaryDirectory() as d:
            (Path(d) / "aircraft.csv").write_text("3900A9;F-AAAA;A320;00;;;\n3900FF;F-BBBB;A320;00;;;\n")
            s = serveur.creer_serveur("127.0.0.1", 0, [serveur.SourceDemo(EXEMPLE)], {}, serveur.Fiches(d))
            threading.Thread(target=s.serve_forever, daemon=True).start()
            lire = urllib.request.build_opener(urllib.request.ProxyHandler({})).open
            self.assertEqual([json.loads(lire(f"http://127.0.0.1:{s.server_port}/api/fiche/{c}").read())["direct"] for c in ("3900a9", "3900ff")], [True, False])
            s.shutdown(); s.server_close()

    def test_station(self):
        s = serveur.etat_station([serveur.SourceDemo(EXEMPLE)])["sources"][0]
        self.assertEqual((s["avions"], s["positions"], s["vus"], s["pic"]), (11, 9, 11, 11))
        self.assertEqual(s["secteurs_nm"][7], 89.6)
        self.assertIsNone(s["debit"])

    def test_debit(self):
        s = serveur.Station()
        s.noter([], 1000, 10)
        s.noter([], 1500, 12)
        self.assertEqual(s.debit, 250)
        s.noter([], 5, 14)          # décodeur redémarré : pas de débit négatif
        self.assertEqual(s.debit, 250)

    def test_sans_position(self):
        a = self.avions["3900ba"]
        self.assertIsNone(a["lat"])
        self.assertIsNone(a["indicatif"])
        self.assertEqual(a["immat"], "F-ZZKU")


class Divers(unittest.TestCase):
    def test_sol_et_invalides(self):
        self.assertTrue(serveur.normaliser({"hex": "ABCDEF", "alt_baro": "ground"}, "x")["au_sol"])
        for b in (None, {}, {"hex": "<b>"}, {"hex": "abcdef", "seen": 61}):
            self.assertIsNone(serveur.normaliser(b, "x"))
        self.assertIsNone(serveur.normaliser({"hex": "abcdef", "lat": 99, "lon": 1}, "x")["lat"])

    def test_modes(self):
        """Modes non transmis et aucun mode engagé sont deux choses différentes."""
        def tech(**k): return serveur.normaliser({"hex": "abcdef", **k}, "x")["tech"]
        self.assertNotIn("nav_modes", tech())
        self.assertNotIn("nav_modes", tech(nav_modes="autopilot"))
        self.assertEqual(tech(nav_modes=[])["nav_modes"], [])
        self.assertEqual(tech(nav_modes=["tcas", "<b>", ["x"], "autopilot"])["nav_modes"], ["autopilot", "tcas"])
        self.assertEqual(tech(mag_heading=12, track_rate=-.5), {"mag_heading": 12, "track_rate": -.5})

    def test_priorite(self):
        class S:
            def __init__(s, n, l): s.n, s.l = n, l
            def lire(s): return {"nom": s.n}, [serveur.normaliser({"hex": h}, s.n) for h in s.l]
        r = serveur.fusionner([S("locale", ["aaaaaa"]), S("agregee", ["aaaaaa", "bbbbbb"])])
        self.assertEqual([(a["hex"], a["source"]) for a in r["avions"]],
                         [("aaaaaa", "locale"), ("bbbbbb", "agregee")])


    def test_fusion_position(self):
        """Un avion local sans position prend celle du flux agrégé, et garde le reste."""
        class S:
            def __init__(s, n, b): s.n, s.b = n, b
            def lire(s): return {"nom": s.n}, [serveur.normaliser(s.b, s.n)]
        r = serveur.fusionner([
            S("locale", {"hex": "aaaaaa", "flight": "LOC1", "alt_baro": 1000}),
            S("1090 UK", {"hex": "aaaaaa", "flight": "UK1", "alt_baro": 2000, "lat": 50, "lon": 3, "t": "A320"})])
        a, = r["avions"]
        self.assertEqual((a["source"], a["indicatif"], a["altitude_ft"], a["type"], a["lat"], a["position_source"]),
                         ("locale", "LOC1", 1000, "A320", 50, "1090 UK"))

    def test_fusion_position_plus_fraiche(self):
        """L'antenne n'entend plus l'avion : la position et les mesures de l'autre source prennent le relais."""
        class S:
            def __init__(s, n, b): s.n, s.b = n, b
            def lire(s): return {"nom": s.n}, [serveur.normaliser(s.b, s.n)]
        vieux = {"hex": "aaaaaa", "alt_baro": 37000, "track": 90, "ias": 250, "rssi": -20, "lat": 50, "lon": 3}
        frais = {"hex": "aaaaaa", "alt_baro": 33000, "track": 180, "lat": 50.1, "lon": 3.5, "seen": 1, "seen_pos": 1}
        a, = serveur.fusionner([S("locale", {**vieux, "seen": 50, "seen_pos": 55}), S("1090 UK", frais)])["avions"]
        self.assertEqual((a["lat"], a["altitude_ft"], a["cap"], a["tech"], a["position_source"]), (50.1, 33000, 180, {"rssi": -20}, "1090 UK"))
        a, = serveur.fusionner([S("locale", {**vieux, "seen": 2, "seen_pos": 4}), S("1090 UK", frais)])["avions"]
        self.assertEqual((a["lat"], a["altitude_ft"], a["cap"]), (50, 37000, 90))

    def test_alleger(self):
        def avion(code, source, lat, **k):
            return serveur.normaliser({"hex": code, "lat": lat, "lon": 3, "mach": .8, **k}, source)
        def trafic():
            return {"sources": [{"nom": "locale"}, {"nom": "1090 UK"}], "avions": [
                avion("aaaaaa", "locale", 53), avion("bbbbbb", "1090 UK", 50.5), avion("cccccc", "1090 UK", 53), avion("dddddd", "1090 UK", 54)]}
        r = serveur.alleger(trafic(), [50, 3], 100, "dddddd")
        self.assertEqual([(a["hex"], bool(a["tech"])) for a in r["avions"]], [("aaaaaa", True), ("bbbbbb", False), ("dddddd", True)])
        self.assertEqual((r["total"], [s["avions"] for s in r["sources"]]), (4, [1, 3]))
        self.assertEqual(len(serveur.alleger(trafic(), [50, 3], None, "")["avions"]), 4)
        # Ailleurs dans le monde : ceux de la vue, en plus de l'antenne et de ce qui passe près de la maison.
        loin = lambda vue: [a["hex"] for a in serveur.alleger(trafic(), [50, 3], 100, "", None, serveur.lire_vue(vue))["avions"]]
        self.assertEqual(loin("53.5,-10,60,10"), ["aaaaaa", "bbbbbb", "dddddd"])
        self.assertEqual(loin("20,-130,50,-60"), ["aaaaaa", "bbbbbb"])
        for faux in ("", "1,2,3", "a,b,c,d", "nan,0,1,1"):
            self.assertIsNone(serveur.lire_vue(faux))

    def test_flux_mondial(self):
        # Le décodeur ne doit écarter aucune position du flux agrégé : la moitié du tour de la Terre fait 10 800 milles.
        service = (serveur.RACINE / "radar-readsb.service").read_text()
        self.assertGreater(int(service.split("--max-range=")[1].split()[0]), 10800)


class Memoire(unittest.TestCase):
    CONF = json.loads((serveur.RACINE / "config.exemple.json").read_text())

    def setUp(self):
        self.d = tempfile.TemporaryDirectory()
        self.addCleanup(self.d.cleanup)
        self.bruts, self.etat = [], "connectee"
        test = self

        class Source:
            def lire(self):
                return {"etat": test.etat}, [serveur.normaliser(b, "locale") for b in test.bruts]
        self.sources = [Source()]
        self.carnet = self.ouvrir()

    def ouvrir(self, **k):
        return carnet.Carnet(Path(self.d.name) / "c.db", self.sources, lambda s: {"avions": s[0].lire()[1]}, serveur.Fiches(self.d.name), self.CONF["aeroport"], **k)

    def avion(self, **k):
        return {"hex": "4ca80b", "flight": "RYR1", "seen": 0, "seen_pos": 0, "lat": 51, "lon": 3, "r_dst": 100,
                "alt_baro": 38000, "gs": 450, "track": 90, "baro_rate": 0, **k}

    def test_passages_records_et_reprise(self):
        T = 1_700_000_000
        self.bruts = [self.avion()]
        self.carnet.observer(T)
        self.bruts = [self.avion(r_dst=290, alt_baro=126000)]  # valeur aberrante, vue une fois
        self.carnet.observer(T + 5)
        self.bruts = [self.avion()]
        for k in range(2, 20):
            self.carnet.observer(T + 5 * k)
        self.carnet.ecrire(T + 100)
        a = self.carnet.avion("4ca80b")
        self.assertEqual((a["passages"], a["indicatif"]), (1, "RYR1"))
        self.assertAlmostEqual(self.carnet.records["loin"]["valeur"], 185.2)
        self.assertEqual(self.carnet.records["haut"]["valeur"], 38000)
        suite = self.ouvrir()  # redémarrage : tout est relu
        self.assertEqual(suite.records["haut"]["valeur"], 38000)
        for k in range(3):
            suite.observer(T + 7200 + 5 * k)
        suite.ecrire(T + 7300)
        self.assertEqual(suite.avion("4ca80b")["passages"], 2)
        self.assertEqual(suite.avion("4ca80b")["premiere"], a["premiere"])
        images = json.loads(suite.heure_replay(T))["images"]
        self.assertEqual(images[0][1][0][:3], ["4ca80b", "RYR1", ""])
        self.assertEqual(suite.tableau()["meilleur_jour"][1], 1)

    def test_code_vu_une_seule_fois_ignore(self):
        self.bruts = [self.avion(hex="abcdef")]
        self.carnet.observer(1_700_000_000)
        self.bruts = []
        self.carnet.observer(1_700_000_005)
        self.carnet.ecrire(1_700_000_010)
        self.assertEqual(self.carnet.avions()["avions"], [])

    def test_redemarrage_meme_passage(self):
        T = 1_700_000_000
        self.bruts = [self.avion()]
        for k in range(3): self.carnet.observer(T + 5 * k)
        self.carnet.ecrire(T + 15)
        suite = self.ouvrir()
        for k in range(8, 11): suite.observer(T + 5 * k)
        suite.ecrire(T + 60)
        self.assertEqual(suite.avion("4ca80b")["passages"], 1)
        for k in range(3): suite.observer(T + 7200 + 5 * k)
        suite.ecrire(T + 7300)
        self.assertEqual(suite.avion("4ca80b")["passages"], 2)

    def test_recompter(self):
        """Les passages en trop laissés par les anciens redémarrages se corrigent d'après le replay."""
        T, chemin = 1_700_000_000, Path(self.d.name) / "c.db"
        self.bruts = [self.avion(), self.avion(hex="abcdef")]
        for k in range(4): self.carnet.observer(T + 10 * k)
        self.bruts = [self.avion()]
        for k in range(4): self.carnet.observer(T + 7200 + 10 * k)  # un vrai deuxième passage
        self.carnet.ecrire(T + 7300)
        db = carnet.sqlite3.connect(chemin)
        with db: db.execute("UPDATE avions SET passages = passages + 2")
        self.assertEqual(sorted(recompter.recompter(db)), [("4ca80b", 4, 2), ("abcdef", 3, 1)])
        db.close()
        commande = [sys.executable, str(RACINE / "recompter.py"), str(chemin)]
        subprocess.run(commande, check=True, capture_output=True)
        self.assertEqual(self.carnet.avion("4ca80b")["passages"], 4)  # sans --appliquer, rien ne change
        subprocess.run([*commande, "--appliquer"], check=True, capture_output=True)
        self.assertEqual((self.carnet.avion("4ca80b")["passages"], self.carnet.avion("abcdef")["passages"]), (2, 1))
        self.assertEqual(len(list(Path(self.d.name).glob("carnet-avant-*.db"))), 1)

    def test_ecriture_impossible(self):
        T, vrai = 1_700_000_000, self.carnet.chemin
        self.carnet._ecrit_a = T
        self.bruts = [self.avion()]
        for k in range(3): self.carnet.observer(T + 5 * k)
        self.carnet.chemin = self.d.name  # un dossier : SQLite refuse
        with self.assertRaises(carnet.sqlite3.Error): self.carnet.ecrire(T + 15)
        self.carnet.observer(T + 20)
        self.carnet.chemin = vrai
        self.carnet.ecrire(T + 30)
        a = self.carnet.avion("4ca80b")
        self.assertEqual((a["passages"], a["premiere"], a["derniere"]), (1, T + 5, T + 20))
        self.assertEqual(len(json.loads(self.carnet.heure_replay(T))["images"]), 3)
        self.assertIsNotNone(self.carnet.tableau()["records"]["loin"])

    def test_journal(self):
        T = 1_700_000_000
        (Path(self.d.name) / "aircraft.csv").write_text("000000;;;10;;;Miscode - VARIOUS;\n3B7777;F-RAFA;A332;10;AIRBUS;2018;Armee;\n4CA80B;EI-X;B738;00;BOEING;2010;Ryanair;\n")
        (Path(self.d.name) / "rares.csv").write_text("$ICAO,a,b,c,d,#CMPG,1,2,3,Category,l\nABCDE1,,,,,Civ,,,,Historic,\nABCDE2,,,,,Civ,,,,PIA,\n")
        c = self.ouvrir()
        ordinaires = [self.avion(), self.avion(hex="000000"), self.avion(hex="abcde2")]
        self.bruts = ordinaires + [self.avion(hex="3b7777"), self.avion(hex="abcde1", r_dst=20), self.avion(hex="4ca80c", squawk="7600")]
        c.observer(T)
        c.observer(T + 5)
        self.bruts = ordinaires + [self.avion(hex="3b7777"), self.avion(hex="abcde1", r_dst=10), self.avion(hex="4ca80b", squawk="7700")]
        for k in range(2, 6): c.observer(T + 5 * k)
        c.ecrire(T + 30)
        j = {(e["hex"], e["genre"]): e for e in c.journal()["evenements"]}
        self.assertEqual(set(j), {("3b7777", "militaire"), ("abcde1", "rare"), ("4ca80b", "7700")})
        self.assertAlmostEqual(j["abcde1", "rare"]["km_min"], 18.52)
        # Cocardes et étoiles : même tri pour la carte en direct et pour le replay.
        fiches = c.fiches
        self.assertEqual([fiches.genre(h) for h in ("3b7777", "abcde1", "4ca80b", "000000", "abcde2")], ["militaire", "rare", None, None, None])
        self.assertFalse(fiches.chercher("000000")["militaire"])
        direct = serveur.alleger({"sources": [], "avions": [serveur.normaliser({"hex": "3b7777"}, "locale")]}, None, None, "", fiches)
        self.assertEqual(direct["avions"][0]["remarquable"], "militaire")
        self.assertEqual(json.loads(c.heure_replay(T))["remarquables"], {"3b7777": "militaire", "abcde1": "rare"})
        self.assertEqual((j["abcde1", "rare"]["categorie"], j["3b7777", "militaire"]["immat"]), ("Historic", "F-RAFA"))
        suite = self.ouvrir()  # un redémarrage prolonge l'événement au lieu d'en créer un autre
        for k in range(8, 12): suite.observer(T + 5 * k)
        suite.ecrire(T + 60)
        self.assertEqual(len(suite.journal()["evenements"]), 3)

    def remplir(self, T=1_700_000_000, **k):
        self.bruts = [self.avion(**k)]
        for i in range(4): self.carnet.observer(T + 10 * i)
        self.carnet.ecrire(T + 60)

    def test_sauvegarde_et_restauration(self):
        self.remplir()
        base, copie = Path(self.carnet.chemin), Path(self.d.name) / "copie.db.gz"
        db = carnet.sqlite3.connect(base)  # l'application garde la base ouverte
        db.execute("SELECT * FROM avions").fetchone()
        self.assertEqual(sauvegarde.copier(base, copie), 1)
        db.close()
        avant, records = self.carnet.avions(), self.carnet.tableau()
        self.remplir(1_700_100_000, hex="abcdef", alt_baro=40000)
        sauvegarde.remettre(copie, base)
        suite = self.ouvrir()
        self.assertEqual((suite.avions(), suite.tableau()), (avant, records))
        self.assertEqual(len(json.loads(suite.heure_replay(1_700_100_000 // 3600 * 3600))["images"]), 4)  # replay conservé
        ancien, = Path(self.d.name).glob("carnet-avant-restauration-*.db")
        self.assertEqual(sauvegarde.verifier(ancien)[0], 2)
        suite.ecrire(1_700_200_000)  # et la base remise accepte les écritures

    def test_restauration_refuse_une_copie_abimee(self):
        self.remplir()
        base, copie = Path(self.carnet.chemin), Path(self.d.name) / "copie.db.gz"
        sauvegarde.copier(base, copie)
        for contenu in (copie.read_bytes()[:-400], b"pas une base", b""):
            copie.write_bytes(contenu)
            with self.assertRaises(ValueError): sauvegarde.remettre(copie, base)
            self.assertEqual(len(self.carnet.avions()["avions"]), 1)
        sauvegarde.copier(base, copie)
        base.write_bytes(b"carnet detruit")  # la base actuelle est illisible : on restaure quand même
        sauvegarde.remettre(copie, base)
        self.assertEqual(len(self.ouvrir().avions()["avions"]), 1)

    def test_etat_de_la_sauvegarde(self):
        self.remplir()
        class Disque:
            fichiers, panne = {}, None
            def preparer(s):
                if s.panne: raise OSError(s.panne)
            def envoyer(s, f): s.fichiers[f.name] = f.stat().st_size
            def lister(s): return dict(s.fichiers)
            def effacer(s, n): del s.fichiers[n]
        disque = Disque()
        disque.fichiers = {f"carnet-2020-01-{j:02}-043000.db.gz": 1 for j in range(1, 32)}
        self.assertIsNone(sauvegarde.lire_etat(self.d.name))
        bon = sauvegarde.sauvegarder(self.carnet.chemin, disque, self.d.name)
        self.assertEqual((bon["avions"], bon["copies"], bon["erreur"]), (1, 31, None))
        self.assertNotIn("carnet-2020-01-02-043000.db.gz", disque.fichiers)
        disque.panne = "le disque est plein"
        with self.assertRaises(OSError): sauvegarde.sauvegarder(self.carnet.chemin, disque, self.d.name)
        etat = serveur.etat_station([], self.carnet)["sauvegarde"]
        self.assertEqual((etat["reussie"], etat["erreur"]), (bon["reussie"], "le disque est plein"))

    def test_copies_gardees(self):
        noms = [f"carnet-{a}-{m:02}-{j:02}-043000.db.gz" for a in (2025, 2026) for m in range(1, 13) for j in range(1, 29)]
        garde = sorted(sauvegarde.a_garder(noms + ["photo.jpg"]))
        self.assertEqual(garde[-30:], noms[-30:])
        self.assertEqual(garde[0], "carnet-2026-01-01-043000.db.gz")
        self.assertEqual(len(garde), 30 + 11)  # décembre est déjà dans les 30 dernières

    def test_telecharger(self):
        self.remplir()
        s = serveur.creer_serveur("127.0.0.1", 0, [serveur.SourceDemo(EXEMPLE)], {}, None, self.carnet)
        threading.Thread(target=s.serve_forever, daemon=True).start()
        r = urllib.request.build_opener(urllib.request.ProxyHandler({})).open(f"http://127.0.0.1:{s.server_port}/api/sauvegarde")
        nom = r.headers["Content-Disposition"].split('"')[1]
        self.assertRegex(nom, sauvegarde.FICHIER)
        (Path(self.d.name) / nom).write_bytes(r.read())
        s.shutdown(); s.server_close()
        sauvegarde.remettre(Path(self.d.name) / nom, self.carnet.chemin)
        self.assertEqual(len(self.ouvrir().avions()["avions"]), 1)

    def test_atterrissage_et_survol(self):
        T, seuil, c = 1_700_000_000, (50.5685, 3.12223), math.radians(257.3)
        for haut, vario, attendu in ((0, -750, 1), (3500, -750, 0), (0, 0, 0)):
            self.carnet._mouvements.clear(); self.carnet._derniers.clear(); self.carnet._finales.clear()
            for k in range(30):
                km = 10 - k * 0.3
                self.bruts = [self.avion(lat=seuil[0] - km / 111.195 * math.cos(c), track=257, baro_rate=vario, gs=140,
                                         lon=seuil[1] - km / (111.195 * math.cos(math.radians(seuil[0]))) * math.sin(c),
                                         alt_baro=157 + 172 * km + haut)]
                self.carnet._surveiller(self.sources[0].lire()[1], T + 5 * k)
            self.carnet._surveiller([], T + 300)
            self.assertEqual([(m[1], m[7]) for m in self.carnet._mouvements], [("arrivee", "26")] * attendu)

    def decoller(self, T, **k):
        seuil, c = (50.5685, 3.12223), math.radians(257.3)
        for i in range(4):
            km = 1 + i * 0.4
            self.bruts = [self.avion(lat=seuil[0] + km / 111.195 * math.cos(c), track=257, baro_rate=2000, gs=160, alt_baro=800 + 300 * i,
                                     lon=seuil[1] + km / (111.195 * math.cos(math.radians(seuil[0]))) * math.sin(c), **k)]
            self.carnet.observer(T + 5 * i)

    def approcher(self, T, points, **k):
        """Passe dans l'axe de la piste 26 : (km après le seuil, altitude, vario), un point toutes les 5 s."""
        seuil, c = (50.5685, 3.12223), math.radians(257.3)
        for i, (km, alt, vario) in enumerate(points):
            b = self.avion(lat=seuil[0] + km / 111.195 * math.cos(c), track=257, baro_rate=vario, gs=140, alt_baro=alt,
                           lon=seuil[1] + km / (111.195 * math.cos(math.radians(seuil[0]))) * math.sin(c), **k)
            self.bruts = [b]
            self.carnet.observer(T + 5 * i)
        return T + 5 * len(points)

    FINALE = [(-5 + i * .4, 1020 - 69 * i, -700) for i in range(10)]
    MONTEE = [(.6 + i * .4, 500 + 200 * i, 2000) for i in range(6)]

    def sens(self, t):
        self.carnet.ecrire(t)
        return [m["sens"] for m in self.carnet.mouvements(t)["mouvements"]][::-1]

    def poser(self, t):
        """Trop bas pour être entendu : l'avion se pose sans être revu."""
        self.bruts = []
        self.carnet.observer(t + 60)
        return t + 60

    def test_heure_du_toucher(self):
        T = 1_700_000_000
        t = self.approcher(T, self.FINALE, flight="RYR1")
        self.assertEqual(self.sens(t), [])   # encore à 1,4 km du seuil : pas atterri
        t = self.poser(t)
        self.assertEqual(self.sens(t), ["arrivee"])
        # Dernier point reçu à T + 45 s et 1,4 km du seuil, à 140 kt : 1,75 km en 24 s.
        self.assertAlmostEqual(self.carnet.mouvements(t)["mouvements"][0]["t"], T + 69, delta=1)
        # Vu au sol avant l'heure calculée : c'est l'heure du sol qui compte.
        T += 86400
        t = self.approcher(T, self.FINALE)
        self.bruts = [self.avion(alt_baro="ground")]
        self.carnet.observer(t)
        self.carnet.ecrire(t)
        self.assertAlmostEqual(self.carnet.mouvements(t)["mouvements"][0]["t"], t, delta=1)
        # Arrêt du radar pendant l'approche : l'arrivée n'est pas perdue.
        T += 86400
        t = self.approcher(T, self.FINALE)
        self.carnet.ecrire(t, fermer=True)
        self.assertEqual(len(self.ouvrir().mouvements(t + 60)["mouvements"]), 1)

    def test_remise_apres_inscription(self):
        """L'arrivée est déjà dans la base quand l'avion, perdu de vue, est retrouvé en montée."""
        T = 1_700_000_000
        t = self.poser(self.approcher(T, self.FINALE, flight=None))
        self.assertEqual(self.sens(t), ["arrivee"])
        t = self.approcher(t + 5, self.MONTEE, flight="RYR2")
        self.assertEqual(self.sens(t), ["remise"])
        self.assertEqual(self.carnet.mouvements(t)["remises"][0]["indicatif"], "RYR2")

    def test_remise_de_gaz(self):
        T = 1_700_000_000
        t = self.approcher(T, self.FINALE + self.MONTEE)
        t = self.poser(self.approcher(t + 400, self.FINALE))  # seconde approche, 8 minutes après
        self.assertEqual(self.sens(t), ["remise", "arrivee"])
        r, = self.carnet.mouvements(t)["remises"]
        self.assertEqual((r["sens"], r["piste"], r["t"]), ("remise", "26", T + 5))
        self.assertEqual(self.carnet.mouvements(t)["parts"], {"26": 1})  # une remise n'est pas un mouvement de piste
        # Le vrai départ, plus tard, reste un départ.
        t = self.approcher(t + 3000, self.MONTEE)
        self.assertEqual(self.sens(t), ["remise", "arrivee", "depart"])

    def test_remise_de_gaz_loin_de_la_piste(self):
        """L'avion quitte l'axe : seule la remontée le trahit. L'arrivée était déjà écrite dans la base."""
        T = 1_700_000_000
        t = self.approcher(T, self.FINALE[:4])
        self.carnet.ecrire(t)
        self.bruts = []
        for i in range(8):
            self.bruts = [self.avion(lat=50.60 + i * .003, lon=3.16, track=10, baro_rate=1800, alt_baro=900 + 150 * i)]
            self.carnet.observer(t + 5 * i)
        self.assertEqual(self.sens(t + 60), ["remise"])

    def test_toucher(self):
        T = 1_700_000_000
        t = self.approcher(T, self.FINALE)
        self.bruts = [self.avion(alt_baro="ground")]
        self.carnet.observer(t)
        self.assertEqual(self.sens(self.approcher(t + 5, self.MONTEE)), ["toucher"])

    def test_changement_de_piste(self):
        T = 1_700_000_000
        db = carnet.sqlite3.connect(self.carnet.chemin)
        pistes = ["26", "26", "08", "26", "08", "19", "08", "08"]  # un 08 isolé et la petite piste ne comptent pas
        with db: db.executemany("INSERT INTO mouvements(t, sens, hex, piste) VALUES(?,'depart','aaaaaa',?)", [(T + 600 * i, p) for i, p in enumerate(pistes)])
        db.close()
        m = self.carnet.mouvements(T + 6000)
        self.assertEqual(m["changements"], [{"t": T + 2400, "de": "26", "vers": "08"}])
        self.assertEqual(m["parts"], {"26": 3, "08": 4, "19": 1})

    def test_jours_trace_et_bilan(self):
        T = 1_700_000_000  # 14 novembre 2023
        for j in (0, 1, 5, 20):
            self.remplir(T + 86400 * j, t="B738")
        self.remplir(T + 86400 * 20 + 600, hex="abcdef", t="A388")
        jours = self.carnet.jours_de("4ca80b")
        self.assertEqual(len(jours), 4)  # gardés au-delà de deux jours
        b = self.carnet.bilan("2023-11")
        self.assertEqual((b["mois"], b["avions"], b["nouveaux"], [t["type"] for t in b["types"]], b["fideles"][0]["jours"]),
                         (["2023-12", "2023-11"], 1, 1, ["B738"], 3))
        self.assertEqual([t["type"] for t in self.carnet.bilan()["types"]], ["A388"])
        self.assertEqual(self.carnet.bilan("2023-13")["choisi"], "2023-12")
        p = self.carnet.trace("4ca80b", T + 86400 * 20 + 60)["points"]
        self.assertEqual(([x[1:4] for x in p][0], len(p)), ([51, 3, 38000], 4))
        self.assertEqual(self.carnet.trace("999999", T + 86400 * 20 + 60)["points"], [])

    def test_jours_retrouves(self):
        """Base d'une version précédente : les jours effacés reviennent du carnet et du replay, une seule fois."""
        T = 1_700_000_000
        for j in range(3): self.remplir(T + 86400 * j)
        db = carnet.sqlite3.connect(self.carnet.chemin)
        with db: db.execute("DELETE FROM vus")
        db.close()
        suite = self.ouvrir()
        suite.reprendre_jours()
        self.assertEqual(len(suite.jours_de("4ca80b")), 3)
        with contextlib.closing(carnet.sqlite3.connect(suite.chemin)) as db, db: db.execute("DELETE FROM vus")
        suite.reprendre_jours()
        self.assertEqual(suite.jours_de("4ca80b"), [])

    def test_indicatif_recu_apres_le_decollage(self):
        T = 1_700_000_000
        self.carnet.fiches.compagnies = {"RYR": {"n": "Ryanair"}}
        for ecrit_avant in (False, True):
            self.decoller(T, flight=None)
            if ecrit_avant:
                self.carnet.ecrire(T + 20)
                self.assertIsNone(self.carnet.mouvements(T + 21)["mouvements"][0]["indicatif"])
            self.bruts = [self.avion(flight="RYR51RG")]
            self.carnet.observer(T + 120)
            self.carnet.ecrire(T + 130)
            m = self.carnet.mouvements(T + 200)["mouvements"][0]
            self.assertEqual((m["t"], m["sens"], m["indicatif"], m["compagnie"]), (T + 5, "depart", "RYR51RG", "Ryanair"))
            T += 86400 * 2
        # Entendu trop tard : c'est peut-être un autre vol.
        self.decoller(T, flight=None)
        self.bruts = [self.avion()]
        self.carnet.observer(T + 1000)
        self.carnet.ecrire(T + 1010)
        self.assertIsNone(self.carnet.mouvements(T + 1100)["mouvements"][0]["indicatif"])

    def test_mouvements_passes_completes(self):
        T = 1_700_000_000
        self.carnet._ecrit_a = T
        self.decoller(T, flight=None, r="EI-ABC")
        self.bruts = [self.avion(flight="RYR51RG")]
        self.carnet.observer(T + 300)
        self.carnet.ecrire(T + 310)
        db = carnet.sqlite3.connect(self.carnet.chemin)
        with db: db.execute("UPDATE mouvements SET indicatif=NULL")  # comme l'ancienne version, qui ne complétait rien
        db.close()
        suite = self.ouvrir()
        self.assertIsNone(suite.mouvements(T + 400)["mouvements"][0]["indicatif"])
        suite.retrouver_indicatifs()
        suite.ecrire(T + 400)
        self.assertEqual(suite.mouvements(T + 400)["mouvements"][0]["indicatif"], "RYR51RG")

    def test_favoris(self):
        T = 1_700_000_000
        c = self.carnet
        c.choisir_favori("compagnie", "RYR", " Ryanair ", True, T)
        c.choisir_favori("avion", "abcdef", None, True, T)
        for faux in (("avion", "<b>", "x", True), ("compagnie", "ryr", "x", True), ("autre", "RYR", "x", True), ("avion", None, "x", True), ("avion", "abcdef", "x", 1)):
            with self.assertRaises(ValueError): c.choisir_favori(*faux, T)
        self.bruts = [self.avion(), self.avion(hex="abcdef", flight="FGXYZ"), self.avion(hex="aaaaaa", flight="RYRAB")]
        for k in range(4): c.observer(T + 5 * k)
        c.ecrire(T + 30)
        self.assertEqual({(e["hex"], e["genre"]) for e in c.journal()["evenements"] if e["genre"] != "croisement"}, {("4ca80b", "favori"), ("abcdef", "favori")})
        suite = self.ouvrir()  # la liste survit à un redémarrage
        self.assertEqual(suite.favoris["compagnie", "RYR"]["nom"], "Ryanair")
        suite.choisir_favori("compagnie", "RYR", None, False, T)
        self.assertEqual(list(suite.favoris), [("avion", "abcdef")])
        self.assertEqual(suite.bilan()["journal"]["favori"], 2)

    def voler(self, caps, T=1_700_000_000, pas=5, alt=3000, **k):
        """Fait voler un avion en suivant ces caps, et renvoie les genres notés au Journal."""
        lat, lon = 50.6, 3
        for i, cap in enumerate(caps):
            lat, lon = relief.destination((lat, lon), cap, .05 * pas)
            self.bruts = [self.avion(lat=lat, lon=lon, track=cap % 360, alt_baro=alt, gs=97, r_dst=10, **k)]
            self.carnet.observer(T + pas * i)
        self.carnet.ecrire(T + pas * len(caps))
        return [e["genre"] for e in self.carnet.journal()["evenements"]]

    def test_cercles(self):
        self.assertEqual(self.voler([10 * i for i in range(70)]), [])  # un tour et trois quarts : pas encore
        self.assertEqual(self.voler([10 * i for i in range(100)], 1_700_100_000), ["cercles"])

    def test_cercles_ecartes(self):
        self.assertEqual(self.voler([10 * i for i in range(100)], alt=1100), [])   # tours de piste
        self.assertEqual(self.voler([10 * i for i in range(100)], 1_700_100_000, t="GLID"), [])  # planeur
        self.assertEqual(self.voler([30 * (-1) ** i for i in range(300)], 1_700_200_000), [])  # virages qui s'annulent

    def test_quadrillage(self):
        ligne, retour, demi_g, demi_d = [0] * 30, [180] * 30, list(range(0, 180, 15)), list(range(180, 0, -15))
        vol = ligne + demi_g + retour + demi_d + ligne + demi_g + retour + demi_d + ligne + demi_g + retour
        self.assertEqual(self.voler(ligne + demi_g + retour + demi_d + ligne), [])
        self.assertEqual(self.voler(vol, 1_700_100_000), ["quadrillage"])

    def test_couloirs_et_portee(self):
        T = 1_700_000_000
        def passer(c, t):
            for k in range(30):
                lat, lon = relief.destination((50.7, 3.1), 90, 100 + 1.2 * k)
                self.bruts = [self.avion(lat=lat, lon=lon, alt_baro=35000, r_dst=(100 + 1.2 * k) / 1.852)]
                c.observer(t + 5 * k)
            c.ecrire(t + 200)
        c = self.ouvrir(centre=[50.7, 3.1])
        passer(c, T)
        cases = c.couloirs()["cases"]
        self.assertTrue(all(x[2:] == [0, 0, 1] for x in cases))  # une seule fois par case, à l'étage du haut
        self.assertIn(len(cases), range(15, 22))  # 35 km, cases de 2 km
        n = {x["ft"]: x for x in c.comparer_portee(10)["niveaux"]}
        self.assertAlmostEqual(max(x or 0 for x in n[35000]["reel"]), 133.6, delta=.2)
        self.assertEqual((n[10000]["reel"], n[35000]["theorique"]), ([None] * 72, None))
        passer(c, T + 7200)
        self.assertEqual(max(x[4] for x in c.couloirs()["cases"]), 2)
        # Première mise à jour : les calques sont refaits d'après le replay, dans les mêmes cases.
        avant = {tuple(x[:2]) for x in c.couloirs()["cases"]}
        db = c._base()
        with db: db.execute("DELETE FROM chaleur"); db.execute("DELETE FROM portee")
        db.close()
        c = self.ouvrir(centre=[50.7, 3.1])
        self.assertTrue(c._a_reprendre)
        c.reprendre_calques(T + 9000)
        c.ecrire(T + 9000)
        refait = {tuple(x[:2]) for x in c.couloirs()["cases"]}
        self.assertTrue(refait and refait <= avant)
        self.assertFalse(self.ouvrir(centre=[50.7, 3.1])._a_reprendre)
        c.ecrire(T + 120 * 86400)  # quatre mois plus tard
        self.assertEqual((c.couloirs()["cases"], c.comparer_portee(10)["depuis"]), ([], None))

    def test_brouillage(self):
        T = 1_700_000_000
        def trafic(mauvais, bons=20):
            return [self.avion(hex=f"{i:06x}", lat=54.14, lon=18, nac_p=0 if i < mauvais else 9) for i in range(mauvais + bons)]
        self.bruts = trafic(1)
        self.carnet.observer(T)
        self.assertEqual(self.carnet.brouillage.resume(T)["zones"], [])  # un seul appareil : sans doute mal réglé
        self.bruts = trafic(6)
        self.carnet.observer(T + 30)
        z, = self.carnet.brouillage.resume(T + 30)["zones"]
        self.assertEqual(z[2:], [round(100 * 5 / 26, 1), 6, 26])
        self.carnet.ecrire(T + 60, True)
        self.assertEqual(self.ouvrir().brouillage.resume(T + 60)["zones"], [z])
        self.assertEqual(self.ouvrir().brouillage.resume(T + 90000)["zones"], [])  # 24 heures glissantes

    def test_copie_avec_les_calques(self):
        self.carnet.choisir_favori("avion", "abcdef", "F-GXYZ", True, 1)
        self.carnet.brouillage.noter([], 1_700_000_000)
        self.carnet.ecrire(1_700_000_000, True)
        copie = Path(self.d.name) / "copie.db.gz"
        sauvegarde.copier(self.carnet.chemin, copie)
        brut = Path(self.d.name) / "lu.db"
        brut.write_bytes(gzip.decompress(copie.read_bytes()))
        db = carnet.sqlite3.connect(brut)
        self.assertEqual([db.execute(f"SELECT COUNT(*) FROM {t}").fetchone()[0] for t in ("favoris", "brouillage")], [1, 0])
        db.close()

    def test_sante(self):
        T = 1_700_000_000 // 3600 * 3600
        class S:
            etat, station = "connectee", serveur.Station()
            def lire(s): return {"etat": s.etat}, [serveur.normaliser(b, "locale") for b in ([self.avion(rssi=-20)] if s.etat == "connectee" else [])]
        s = S()
        self.carnet.sources = [s]
        for i in range(0, 1200, 5):
            s.etat = "coupee" if 600 <= i < 900 or i == 1000 else "connectee"
            s.station.total += 50 if s.etat == "connectee" else 0
            self.carnet.observer(T + i)
        self.carnet.ecrire(T + 1200)
        d = self.carnet.sante(T + 1200)
        h, = d["heures"]
        self.assertEqual((h["coupe_s"], h["actif_s"], h["signal"]), (305, 890, -20))
        self.assertAlmostEqual(h["debit"], 10, delta=.2)
        self.assertEqual([(c["debut"], c["fin"], c["etat"]) for c in d["coupures"]], [(T + 595, T + 895, "coupee")])  # le hoquet n'est pas noté
        self.assertIsNone(d["tendance"])
        # Neuf jours réguliers, puis une baisse nette alors que le trafic est le même.
        db = self.carnet._base()
        with db:
            for j in range(1, 10):
                for k in range(24):
                    db.execute("INSERT OR REPLACE INTO sante VALUES(?,?,3600,0,36000,-200,10)", (T - j * 86400 + k * 3600 - 12 * 3600, 36000 if j > 1 else 18000))
        db.close()
        self.assertLess(self.carnet.sante(T + 1200 )["tendance"], -20)

    def test_compteur_de_messages(self):
        s = serveur.Station()
        for n, total in ((1000, 0), (1500, 500), (20, 520), (50, 550)):  # le récepteur a redémarré
            s.noter([], n, n)
            self.assertEqual(s.total, total)

    def test_statistiques(self):
        T = 1_700_000_000 // 3600 * 3600
        for i in range(0, 300, 5):
            self.bruts = [self.avion(hex=f"{k:06x}", lat=50.6, lon=3, flight="AFR12") for k in range(1, 4)]
            self.carnet.observer(T + i)
        self.carnet.ecrire(T + 300)
        self.carnet.compter_heures(T + 300)
        self.assertEqual(self.carnet._lire("SELECT * FROM heures"), [])  # heure en cours
        self.carnet.compter_heures(T + 3800)
        self.assertEqual(self.carnet._lire("SELECT * FROM heures"), [(T, 3)])
        d = self.carnet.statistiques(T + 3800)
        h = carnet.time.localtime(T)
        self.assertEqual(d["heures"][h.tm_hour][h.tm_wday >= 5], 3)
        self.assertEqual((d["jours"], d["mois"][0]["avions"]), (0, 3))
        self.assertTrue(all(p[3] is None for p in d["modeles"]))

    def test_metar(self):
        m = carnet.lire_metar("LFQQ 311730Z VRB03G15KT 0800 -SHRA FG BKN004 M01/M02 Q0998 NOSIG=")
        self.assertEqual((m["vent_de"], m["vent_kt"], m["rafales_kt"], m["visibilite_m"], m["temp"], m["qnh"], m["temps"], m["nuages"]),
                         (None, 3, 15, 800, -1, 998, ["-SHRA", "FG"], [["BKN", 400]]))
        self.assertEqual(carnet.lire_metar("LFQQ 010000Z AUTO /////KT //// Q////")["vent_kt"], None)


class TerrainDuMonde(unittest.TestCase):
    def test_fiche(self):
        a = aeroports.Aeroports(RACINE / "aeroports.csv.gz")
        x = a.fiche("KBNA")
        self.assertEqual((x["iata"], x["pays"], x["fuseau"]), ("BNA", "US", "America/Chicago"))
        for code in ("ZZZZ", "lfqq", "LFQQ,", "../A"):
            self.assertIsNone(a.fiche(code))

    def test_meteo(self):
        a, demandes = aeroports.Aeroports("absent"), []
        t = carnet.datetime(2027, 1, 1, 0, 20, tzinfo=carnet.timezone.utc).timestamp()
        def demander(genre, code):
            demandes.append(genre)
            return ["LFQQ 312330Z 24010KT 9999 OVC033 05/03 Q0998", "LFQQ 010000Z 24010KT 9999 OVC033 06/03 Q0998"] if genre == "metar" else ["TAF"]
        a._demander = demander
        d = a.meteo("LFQQ", t)
        self.assertEqual((d["actuel"]["temp"], t - d["actuel"]["t"], len(d["heures"]), d["taf"]), (6, 1200, 2, "TAF"))  # la veille compte aussi
        a.meteo("LFQQ", t + 60)
        self.assertEqual(demandes, ["metar", "taf"])
        def panne(*_): raise OSError("coupé")
        a._demander = panne
        self.assertTrue(a.meteo("EBBR", t)["panne"])
        us = carnet.lire_metar("KJFK 021133Z 03008KT 1 1/2SM -SN BKN031 03/M02 A3006 RMK X")
        self.assertEqual((us["visibilite_m"], us["qnh"]), (2414, 1018))

    def test_autour(self):
        a = {"lat": 50.56, "lon": 3.1, "altitude_ft": 157}
        def avion(**k): return {"hex": "1", "indicatif": None, "immat": None, "type": None, "position_recente": True, "au_sol": False, "lat": 50.6, "lon": 3.1, "altitude_ft": 3000, "vario_ft_min": -700, **k}
        r = aeroports.autour(a, [avion(), avion(vario_ft_min=0), avion(altitude_ft=30000), avion(lat=52), avion(au_sol=True, altitude_ft=None)])
        self.assertEqual([x["sens"] for x in r], ["descend", "sol"])


class MiseAJour(unittest.TestCase):
    def setUp(self):
        d = tempfile.TemporaryDirectory()
        self.addCleanup(d.cleanup)
        self.d = Path(d.name)
        self.avant = {k: getattr(maj, k) for k in ("DEST", "ETAT", "ANCIENNE", "UNITES", "telecharger", "systemctl")}
        self.addCleanup(lambda: [setattr(maj, k, v) for k, v in self.avant.items()])
        maj.DEST, maj.ETAT, maj.ANCIENNE, maj.UNITES = self.d / "opt", self.d / "maj/etat.json", self.d / "maj/precedente", self.d / "unites"
        (maj.DEST / "web").mkdir(parents=True); maj.UNITES.mkdir()
        (maj.UNITES / "radar-adsb.service").write_text("ancien")
        (maj.DEST / "serveur.py").write_text("ancien")
        self.version("1.1", maj.DEST / "web/versions.json")
        self.ordres = []
        maj.systemctl = lambda *a: self.ordres.append(a)

    def version(self, v, ou=None):
        corps = json.dumps([{"version": v, "date": "2027-01-02", "nouveautes": ["x"]}])
        if ou: ou.write_text(corps)
        return corps.encode()

    def publier(self, v, suite):
        script = f"#!/bin/bash\nset -e\necho '== 1/4 Essai'\necho neuf > {maj.DEST}/serveur.py\n{suite}\nexit\n__ARCHIVE__\n".encode()
        maj.telecharger = lambda url, _: json.dumps({"sha": "a" * 40}).encode() if url == maj.API else self.version(v) if url.endswith("versions.json") else script

    def test_reussie(self):
        self.publier("1.2", f"sed -i s/1.1/1.2/ {maj.DEST}/web/versions.json")
        with contextlib.redirect_stdout(io.StringIO()): self.assertTrue(maj.executer())
        self.assertEqual((maj.lire_etat()["etat"], maj.installee(), self.ordres), ("reussie", "1.2", []))

    def test_echec_et_retour(self):
        self.publier("1.2", f"rm -r {maj.DEST}/web; echo neuf > {maj.UNITES}/radar-adsb.service; false")
        with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()): self.assertFalse(maj.executer())
        e = maj.lire_etat()
        self.assertEqual((e["etat"], maj.installee(), (maj.DEST / "serveur.py").read_text(), (maj.UNITES / "radar-adsb.service").read_text()), ("echec", "1.1", "ancien", "ancien"))
        self.assertIn("1.1 a été remise en place", e["message"])
        self.assertIn(("restart", "radar-readsb", "radar-adsb"), self.ordres)

    def test_jamais_en_arriere(self):
        for v in ("1.1", "1.0", "1.1.0"):
            self.publier(v, "false")
            self.assertTrue(maj.executer())
            self.assertEqual((maj.lire_etat()["etat"], (maj.DEST / "serveur.py").read_text()), ("a_jour", "ancien"))

    def test_guichet(self):
        code, demande = self.d / "code", self.d / "demande"
        code.write_text("012345\n")
        maj.telecharger = lambda *_: self.version("1.10")
        g = maj.Guichet("1.9", code, demande)
        self.assertEqual(g.resume()["nouvelle"]["version"], "1.10")
        self.assertIsNone(maj.Guichet("1.10", code, demande).resume()["nouvelle"])
        for essai in ("12345", 12345, None, "999999", ""):
            with self.assertRaises(PermissionError): g.demander(essai)
        with self.assertRaisesRegex(PermissionError, "quart d'heure"): g.demander("012345")  # bloqué, même avec le bon code
        self.assertFalse(demande.exists())
        g._bloque_a -= maj.BLOCAGE_S
        g.demander("012345")
        self.assertTrue(demande.exists() and g.resume()["demandee"])

    def test_http(self):
        (self.d / "code").write_text("012345")
        g = maj.Guichet("1.1", self.d / "code", self.d / "demande")
        s = serveur.creer_serveur("127.0.0.1", 0, [serveur.SourceDemo(EXEMPLE)], {}, guichet=g)
        threading.Thread(target=s.serve_forever, daemon=True).start()
        ouvrir = urllib.request.build_opener(urllib.request.ProxyHandler({})).open
        def poster(corps, mime="application/json"):
            try: return ouvrir(urllib.request.Request(f"http://127.0.0.1:{s.server_port}/api/maj", corps, {"Content-Type": mime})).status
            except urllib.error.HTTPError as e: return e.code
        self.assertEqual([poster(b'{"code":"1"}'), poster(b"[]"), poster(b'{"code":"012345"}', "text/plain"), (self.d / "demande").exists()], [403, 400, 400, False])
        self.assertEqual((poster(b'{"code":"012345"}'), (self.d / "demande").exists()), (200, True))
        s.shutdown(); s.server_close()


class Questions(unittest.TestCase):
    def test_centre(self):
        for saisie in ("48.85 2.35", "48.85, 2.35", "48,85 2,35", "48,85, 2,35", "48.85,2.35", "48,85 ; 2,35"):
            self.assertEqual(configurer.lire_centre(saisie), [48.85, 2.35], saisie)
        self.assertEqual(configurer.lire_centre("47.2 -1.55"), [47.2, -1.55])
        for saisie in ("", "48.85", "Paris", "95 2", "1 2 3"):
            self.assertIsNone(configurer.lire_centre(saisie), saisie)

    def test_adresse(self):
        u = "http://10.0.0.5:8080/data/aircraft.json"
        self.assertEqual(configurer.adresse_pi(f" {u} "), u)
        for saisie in ("", "10.0.0.5:8080", "http://10.0.0.5:8080", "ftp://x/aircraft.json"):
            self.assertIsNone(configurer.adresse_pi(saisie), saisie)


class Demarrage(unittest.TestCase):
    def test_pas_connectee_sans_message(self):
        with tempfile.TemporaryDirectory() as d:
            f = Path(d) / "aircraft.json"
            s = serveur.SourceHTTP("x", f.as_uri(), 1)
            for messages, attendu in ((0, "connexion"), (12, "connectee")):
                f.write_text(json.dumps({"now": 1 + messages, "messages": messages, "aircraft": []}))
                s.relever()
                self.assertEqual(s.lire()[0]["etat"], attendu)


class Relief(unittest.TestCase):
    def test_terrain_plat(self):
        """Sur un sol plat, on retrouve la formule usuelle : 4,12 fois la somme des racines des hauteurs."""
        sol = relief.array("h", bytes(2 * (1 + 360 * len(relief.PAS))))
        for ft in (10000, 35000):
            self.assertAlmostEqual(relief.portees(sol, 10, ft)[0], 4.12 * (math.sqrt(ft * .3048) + math.sqrt(10)), delta=1)

    def test_colline(self):
        sol = relief.array("h", bytes(2 * (1 + 360 * len(relief.PAS))))
        sol[1 + 90 * len(relief.PAS) + relief.PAS.index(10)] = 400  # une colline de 400 m, à 10 km à l'est
        p = relief.portees(sol, 10, 10000)
        self.assertLess(p[90], 80)
        self.assertGreater(p[91], 200)

    def test_png(self):
        import random, zlib
        alea = random.Random(1)
        def bloc(genre, d): return struct.pack(">I", len(d)) + genre + d + struct.pack(">I", zlib.crc32(genre + d))
        lignes = [bytes(alea.randrange(256) for _ in range(768)) for _ in range(256)]
        brut, avant = b"", bytes(768)
        for y, l in enumerate(lignes):  # les cinq filtres du format, chacun son tour
            f, g, c = y % 5, b"\0\0\0" + l[:-3], b"\0\0\0" + avant[:-3]
            def paeth(a, b, c): return min((abs(b - c), 0, a), (abs(a - c), 1, b), (abs(a + b - 2 * c), 2, c))[2]
            prevu = [bytes(768), g, avant, bytes((a + b) // 2 for a, b in zip(g, avant)), bytes(map(paeth, g, avant, c))][f]
            brut, avant = brut + bytes([f]) + bytes((a - b) & 255 for a, b in zip(l, prevu)), l
        png = b"\x89PNG\r\n\x1a\n" + bloc(b"IHDR", struct.pack(">IIBBBBB", 256, 256, 8, 2, 0, 0, 0)) + bloc(b"IDAT", zlib.compress(brut)) + bloc(b"IEND", b"")
        self.assertEqual([bytes(l) for l in relief.lire_png(png)], lignes)
        with self.assertRaises(ValueError): relief.lire_png(b"<html>")


class Recherche(unittest.TestCase):
    def test_partout(self):
        with tempfile.TemporaryDirectory() as d:
            (Path(d) / "operators.js").write_text('{"AFR": {"n": "Air France"}, "X": {"n": "?"}}')
            f = serveur.Fiches(d)
            def avions():
                return [serveur.normaliser(b, "1090 UK") for b in (
                    {"hex": "aaaaaa", "flight": "AFR12", "r": "F-GKXA", "t": "A320", "lat": 10, "lon": 3}, {"hex": "bbbbbb", "flight": "AFR1", "t": "A320", "lat": 50, "lon": 3},
                    {"hex": "cccccc", "flight": "AFRIC", "desc": "AIRBUS A-320", "mach": .8})]
            def trouver(q): return [a["hex"] for a in serveur.rechercher(avions(), q, [50, 3], f)["avions"]]
            self.assertEqual(f.noms_compagnies(), {"AFR": "Air France"})
            self.assertEqual(trouver("air france"), ["bbbbbb", "aaaaaa"])  # le plus proche d'abord
            self.assertEqual(trouver("fgkxa"), ["aaaaaa"])
            self.assertEqual(trouver("AFR1"), ["bbbbbb", "aaaaaa"])  # l'indicatif exact d'abord
            self.assertEqual((trouver("a"), trouver("zzz"), trouver("cccc")), ([], [], ["cccccc"]))
            self.assertEqual(serveur.rechercher(avions(), "afr", None, f, 1)["total"], 3)


class Bases(unittest.TestCase):
    def test_fiche(self):
        with tempfile.TemporaryDirectory() as d:
            lignes = [f"{i * 7:06X};R{i};A320;{'10' if i % 2 else '00'};AIRBUS;{1990 + i % 30};PROPRIO {i};" for i in range(1, 3000)]
            (Path(d) / "aircraft.csv").write_text("\n".join(lignes) + "\n")
            (Path(d) / "operators.js").write_bytes(gzip.compress(b'{"AFR":{"n":"Air France","c":"France","r":"AIRFRANS"}}'))
            f = serveur.Fiches(d)
            for i in (1, 2, 1500, 2998, 2999):
                self.assertEqual(f.chercher(f"{i * 7:06x}")["immat"], f"R{i}")
            for absent in ("000000", "000008", "ffffff"):
                self.assertEqual(f.chercher(absent), {})
            r = f.identite(serveur.normaliser({"hex": "000007", "flight": "AFR12"}, "x"))
            self.assertEqual((r["compagnie"], r["radio"], r["militaire"]), ("Air France", "AIRFRANS", True))


class Trajets(unittest.TestCase):
    def aeroport(self, iata, icao, ville, lat, lon):
        return {"iata_code": iata, "icao_code": icao, "municipality": ville, "latitude": lat, "longitude": lon}

    def setUp(self):
        LIL, GVA = self.aeroport("LIL", "LFQQ", "Lille/Lesquin", 50.56, 3.09), self.aeroport("GVA", "LSGG", "Geneva", 46.24, 6.11)
        MXP, MAN = self.aeroport("MXP", "LIMC", "Milan", 45.63, 8.72), self.aeroport("MAN", "EGCC", "Manchester", 53.35, -2.28)
        # Réponse de hexdb.io, relevée le 1er janvier 2027.
        BOD = {"icao": "LFBD", "iata": "BOD", "name": "Bordeaux-Merignac Airport", "latitude": 44.8283, "longitude": -0.715556}
        routes = {"EJU583N": [BOD, {"icao": "LFQQ", "iata": "LIL", "name": "Lille Airport (Lille-Lesquin Airport)", "latitude": 50.5633, "longitude": 3.08689}]}
        vols = {"EZS1343": (GVA, LIL), "EZS59BH": (LIL, GVA), "EJU583N": (MXP, MAN)}
        self.demandes, self.panne = [], False
        cas = self
        class H(BaseHTTPRequestHandler):
            def do_GET(self):
                n = self.path.split("/")[-1]
                if self.path.startswith("/routes/"):
                    self.send_response(200 if n in routes else 404)
                    self.end_headers()
                    self.wfile.write(json.dumps({"callsign": n, "airports": routes.get(n)}).encode())
                    return
                cas.demandes.append(n)
                vol = vols.get(n)
                corps = {"response": {"flightroute": {"origin": vol[0], "destination": vol[1]}} if vol else "unknown callsign"}
                self.send_response(500 if cas.panne else 200 if vol else 404)
                self.end_headers()
                self.wfile.write(json.dumps(corps).encode())
            def log_message(self, *_): pass
        s = HTTPServer(("127.0.0.1", 0), H)
        threading.Thread(target=s.serve_forever, daemon=True).start()
        self.addCleanup(s.server_close); self.addCleanup(s.shutdown)
        self.fiches = serveur.Fiches("/nulle/part", None, f"http://127.0.0.1:{s.server_port}/callsign")
        self.hexdb = f"http://127.0.0.1:{s.server_port}/routes"

    def etat(self, indicatif, sens):
        if indicatif: self.fiches.chercher_route(indicatif, 50.56, 3.1, lambda r: self.fiches.etapes(r, sens, "LFQQ"))
        etat, etapes = self.fiches.trajet_aeroport(indicatif, sens, "LFQQ")
        return etat, etapes and [e["ville"] for e in etapes]

    def test_mouvements(self):
        self.assertEqual(self.fiches.trajet_aeroport("EZS1343", "arrivee", "LFQQ"), ("attente", None))
        self.assertEqual(self.etat("EZS1343", "arrivee"), ("connu", ["Lille", "Genève"]))
        self.assertEqual(self.etat("EZS59BH", "depart"), ("connu", ["Lille", "Genève"]))
        self.assertEqual(self.etat("EZS1343", "depart"), ("ecarte", None))   # sens contraire
        self.assertEqual(self.etat("EJU583N", "arrivee"), ("ecarte", None))  # trajet publié sans Lille
        self.assertEqual(self.etat("XXX1", "arrivee"), ("inconnu", None))
        self.assertEqual(self.etat(None, "depart"), ("sans_indicatif", None))
        self.assertEqual(len(self.demandes), 4)  # une seule demande par indicatif, même inconnu
        self.panne = True
        self.assertEqual(self.etat("VOE8JV", "arrivee"), ("indisponible", None))

    def test_second_service(self):
        """La première réponse ne passe pas par Lille, ou le premier service est en panne : on demande au second."""
        escale, demandes = serveur.Fiches._escale, []
        bonne = [escale("BOD", "LFBD", "Bordeaux", 44.83, -0.7), escale("LIL", "LFQQ", "Lille", 50.56, 3.09)]
        self.fiches.url_trajets = "http://127.0.0.1:1/"
        self.fiches._demander_trajet = lambda *a: demandes.append(a[0]) or bonne
        self.assertEqual(self.etat("EZS1343", "arrivee"), ("connu", ["Lille", "Genève"]))
        self.assertEqual(demandes, [])
        self.assertEqual(self.etat("EJU583N", "arrivee"), ("connu", ["Lille", "Bordeaux"]))
        # Sur la carte, près de Milan, le même indicatif garde la route qui convient à la position.
        self.assertEqual(self.fiches.trajet("EJU583N", 46.5, 8.0)[0]["code"], "MXP")
        self.assertEqual(demandes, ["EJU583N"])
        # Une route trouvée pour la carte n'empêche pas d'en chercher une qui passe par Lille.
        self.fiches._trajets.clear()
        self.fiches.trajet("EJU583N", 46.5, 8.0)
        self.assertEqual(self.etat("EJU583N", "arrivee"), ("connu", ["Lille", "Bordeaux"]))
        self.panne = True
        self.assertEqual(self.etat("XXX1", "arrivee"), ("connu", ["Lille", "Bordeaux"]))

    def test_hexdb(self):
        self.fiches.url_routes = self.hexdb
        self.assertEqual(self.etat("EJU583N", "arrivee"), ("connu", ["Lille", "Bordeaux-Merignac"]))
        self.assertEqual(self.etat("XXX1", "arrivee"), ("inconnu", None))  # 404 des deux côtés

    def test_second_service_en_panne(self):
        def panne(*_): raise OSError
        self.fiches.url_trajets, self.fiches._demander_trajet = "http://127.0.0.1:1/", panne
        self.assertEqual(self.etat("XXX1", "arrivee"), ("inconnu", None))
        self.assertEqual(self.etat("EJU583N", "arrivee"), ("ecarte", None))
        self.etat("XXX1", "arrivee")
        self.assertEqual(self.demandes, ["XXX1", "EJU583N"])

    def test_carte(self):
        self.assertEqual([e["code"] for e in self.fiches.trajet("EZS1343", 48.5, 4.6)], ["GVA", "LIL"])
        self.assertIsNone(self.fiches.trajet("EZS1343", 55.0, -5.0))  # trop loin de la ligne


class HomeAssistant(unittest.TestCase):
    T = 1798891500

    def vol(self, sens, numero, indicatif, immat, ville, statut="scheduled", **heures):
        v = {"status": statut, "flight_number": numero, "callsign": indicatif, "aircraft_registration": immat, "aircraft_code": "B738",
             "airline_short": "Essai", "airport_city": ville, "airport_code_iata": "ALG", "airport_code_icao": "DAAG"}
        return {**v, **{f"time_{g}_{s}": None for g in ("scheduled", "estimated", "real") for s in ("departure", "arrival")}, **heures}

    def setUp(self):
        T, vol = self.T, self.vol
        releve = "2027-01-02T13:03:19.656003+01:00"
        arrivees = [
            vol("arrivee", "AT726", "RAM726", "CN-ROA", "Casablanca", "landed", time_scheduled_arrival=T, time_real_departure=T - 12000, time_real_arrival=T - 1500),
            vol("arrivee", "XX1", "XXX1", "", "Oran", "landed", time_scheduled_arrival=T - 9000, time_real_arrival=T - 9000),
            vol("arrivee", "AH1074", "DAH1074", "7T-VKN", "Algiers", time_scheduled_departure=T - 2700, time_estimated_departure=T - 900, time_scheduled_arrival=T + 6600),
            vol("arrivee", "V72733", "VOE66JP", "EC-NQN", "Tenerife", "estimated", time_real_departure=T - 5000, time_scheduled_arrival=T + 9900, time_estimated_arrival=T + 9542),
            vol("arrivee", "YY2", None, "", "Nice", "canceled", time_scheduled_arrival=T + 20000), {"flight_number": "sans horaire"}, None]
        departs = [vol("depart", "V72783", "VOE5BN", "EC-NOL", "Toulouse", "estimated", time_scheduled_departure=T + 900, time_estimated_departure=T + 2700)]
        etat = lambda vols: {"state": str(len(vols)), "attributes": {"flights": vols}, "last_reported": releve}
        self.etats = {"text.flightradar24_airport_track": {"state": "LIL"}, "text.flightradar24_airport_track_3": {"state": "LFQQ"}, "text.flightradar24_airport_track_4": {"state": "unknown"},
                      "sensor.flightradar24_airport_arrivals": etat(arrivees), "sensor.flightradar24_airport_departures": etat(departs),
                      "sensor.flightradar24_airport_arrivals_3": {"state": "unavailable", "attributes": {}}, "sensor.flightradar24_airport_departures_3": {"state": "unavailable", "attributes": {}}}
        self.demandes, self.redirige, self.recus = 0, False, []
        cas = self
        class H(BaseHTTPRequestHandler):
            def do_GET(self):
                cas.demandes += 1
                cas.recus.append(self.headers.get("Authorization"))
                e = [{"entity_id": n, **x} for n, x in cas.etats.items()] if self.path == "/api/states" else cas.etats.get(self.path.removeprefix("/api/states/"))
                bon = self.headers.get("Authorization") == "Bearer bon-jeton"
                self.send_response(302 if cas.redirige else 401 if not bon else 200 if e else 404)
                if cas.redirige: self.send_header("Location", "http://127.0.0.1:1/ailleurs")
                self.end_headers()
                if bon and e and not cas.redirige: self.wfile.write(json.dumps(e).encode())
            def log_message(self, *_): pass
        s = HTTPServer(("127.0.0.1", 0), H)
        threading.Thread(target=s.serve_forever, daemon=True).start()
        self.addCleanup(s.server_close); self.addCleanup(s.shutdown)
        self.adresse = f"http://127.0.0.1:{s.server_port}"
        d = tempfile.TemporaryDirectory(); self.addCleanup(d.cleanup)
        self.acces = Path(d.name) / "homeassistant.json"
        self.h = tableaux.Tableaux(self.acces, serveur.VILLES, ("LIL", "LFQQ"))

    def regler(self, jeton="bon-jeton"):
        self.acces.write_text(json.dumps({"adresse": self.adresse, "jeton": jeton}))
        self.assertTrue(self.h._recharger())
        return self.h.relever(self.T)

    def test_tableau(self):
        self.assertEqual(self.h.tableau(("LIL", "LFQQ"), self.T)["etat"], "absent")
        self.assertTrue(self.regler())
        avions = [{"indicatif": None, "immat": "ECNQN", "hex": "aaaaaa", "source": "1090 UK"}, {"indicatif": None, "immat": "EC-NOL", "hex": "bbbbbb", "source": "locale"}]
        r = self.h.tableau(("LIL", "LFQQ"), self.T, avions)
        self.assertEqual([(v["numero"], v["situation"], v["hex"]) for v in r["arrivee"]["vols"]],  
                         [("XX1", "pose", None), ("AT726", "pose", None), ("AH1074", "prevu", None), ("V72733", "en_vol", "aaaaaa"), ("YY2", "annule", None)])
        self.assertEqual((r["arrivee"]["vols"][2]["ville"], r["arrivee"]["vols"][2]["retard_origine"]), ("Alger", 30))
        self.assertIsNone(r["depart"]["vols"][0]["hex"])  # même avion, mais pas encore parti pour ce vol
        self.assertFalse(r["arrivee"]["ancien"])
        self.assertTrue(self.h.tableau(("LIL",), self.T + 7200)["arrivee"]["ancien"])
        self.assertEqual(self.h.tableau(("CDG", "LFPG"), self.T), {"etat": "absent", "erreur": None})

    def test_passage(self):
        self.regler()
        self.assertEqual(self.h.passage("arrivee", "RAM726", None, self.T - 1400)["ville"], "Casablanca")
        self.assertEqual(self.h.passage("arrivee", None, "CN-ROA", self.T - 1400)["numero"], "AT726")
        self.assertIsNone(self.h.passage("depart", "RAM726", None, self.T))
        self.assertIsNone(self.h.passage("arrivee", "RAM726", None, self.T + 20000))
        self.assertIsNone(self.h.passage("arrivee", None, None, self.T))

    def test_memoire(self):
        T, memoire = self.T, self.acces.with_name("annonces.json")
        mvt = lambda code, indicatif, immat, t: {"t": t, "sens": "arrivee", "hex": code, "indicatif": indicatif, "immat": immat, "type": "B738", "compagnie": "Royal Air Maroc Compagnie Nationale"}
        captes = [mvt("aaaaaa", "RAM726", "CN-ROA", T - 1800), mvt("bbbbbb", "RAM5", "CN-XYZ", T - 1000), mvt("cccccc", "RAM6", "CN-XYY", T + 100)]
        vols = self.etats["sensor.flightradar24_airport_arrivals"]["attributes"]["flights"]
        vols[0].update(airline_icao="RAM", airline_short="Royal Air Maroc")
        def neuf():
            h = tableaux.Tableaux(self.acces, {}, ("LIL", "LFQQ"), None, lambda depuis: captes, memoire)
            h._recharger()
            return h
        self.regler()
        lire = lambda h: {v["hex"]: (v["numero"], v.get("hors"), v["compagnie"]) for v in h.tableau(("LIL",), T + 200)["arrivee"]["vols"] if v["hex"]}
        attendu = {"aaaaaa": ("AT726", None, "Royal Air Maroc"),
                   "bbbbbb": (None, False, "Royal Air Maroc"),   # capté avant le premier relevé : rien ne dit qu'il était absent
                   "cccccc": (None, True, "Royal Air Maroc")}
        h = neuf()
        self.assertTrue(h.relever(T))
        self.assertEqual(lire(h), attendu)
        del vols[0]                                   # retiré par Home Assistant, puis le radar redémarre
        h = neuf()
        self.assertTrue(h.relever(T + 120))
        self.assertEqual(lire(h)["aaaaaa"][:2], ("AT726", None))
        self.assertEqual(lire(h)["cccccc"][1], True)
        self.assertEqual(h._depuis, T)
        h = neuf()
        h.relever(T + 50000)                          # longue interruption : la mémoire a un trou
        self.assertEqual(h._depuis, T + 50000)
        memoire.write_text("abîmé")
        self.assertTrue(neuf().relever(T))

    def test_captes(self):
        T, entendus = self.T, [("aaaaaa", "RAM726", None, self.T - 1600), ("aaaaaa", "RAM727", "CN-ROA", self.T - 100),   # le même avion repart sous un autre indicatif
                               ("bbbbbb", None, "EC-NQN", self.T - 60), ("cccccc", None, "7T-VKN", self.T - 60), ("dddddd", None, None, self.T)]
        self.h.entendus = lambda depuis: [x for x in entendus if x[3] >= depuis]
        self.regler()
        self.h.noter_captes(T)
        vols = lambda avions=(): {v["numero"]: (v["hex"], v["direct"], v["capte"], v["decolle"]) for v in self.h.tableau(("LIL",), T, avions)["arrivee"]["vols"]}
        r = vols()
        self.assertEqual(r["AT726"], ("aaaaaa", False, T - 1600, T - 12000))
        self.assertEqual(r["V72733"], ("bbbbbb", False, T - 60, T - 5000))
        self.assertEqual(r["AH1074"], (None, False, None, None))   # cet avion n'a pas encore décollé pour ce vol
        entendus.clear()
        self.h.noter_captes(T)                                     # déjà parti : la marque reste
        self.assertEqual(vols()["AT726"], r["AT726"])
        avion = {"indicatif": "VOE66JP", "immat": None, "hex": "bbbbbb", "source": "locale"}
        self.assertEqual(vols([avion])["V72733"][:3], ("bbbbbb", True, T))
        self.assertEqual(vols([{**avion, "source": "1090 UK"}])["V72733"][:3], ("bbbbbb", True, T - 60))

    def test_hors_tableau(self):
        T = self.T
        mvt = lambda sens, code, indicatif, immat, t: {"t": t, "sens": sens, "hex": code, "indicatif": indicatif, "immat": immat, "type": "A320", "compagnie": "Essai", "piste": "26", "trajet": "inconnu"}
        self.etats["sensor.flightradar24_airport_arrivals"]["attributes"]["flights"].append(
            {**self.vol("arrivee", "U29", None, "", "Lyon", time_scheduled_arrival=T - 600), "airline_icao": "EZY"})
        captes = [mvt("arrivee", "aaaaaa", "RAM99X", "CN-ROA", T - 1490),  # autre indicatif, même avion : déjà au tableau
                  mvt("arrivee", "eeeeee", "EJU12AB", "OE-INW", T - 500),  # vol annoncé sans avion, même compagnie
                  mvt("arrivee", "ffffff", None, "F-GABC", T - 7000), mvt("depart", "bbbbbb", "VOE5BN", None, T + 2600)]
        self.h.mouvements = lambda depuis: [dict(m) for m in captes if m["t"] >= depuis]
        self.h._depuis = self.h._vu_a = T - 9000   # le tableau est suivi depuis un moment
        self.regler()
        lire = lambda sens, t=T: [(v["numero"] or v["immat"], v["situation"], v.get("hors", False), v["capte"]) for v in self.h.tableau(("LIL", "LFQQ"), t)[sens]["vols"]]
        self.assertEqual(lire("arrivee")[:4], [("XX1", "pose", False, None), ("F-GABC", "pose", True, T - 7000), ("AT726", "pose", False, T - 1490), ("U29", "pose", False, T - 500)])
        self.assertEqual(lire("depart"), [("V72783", "parti", False, T + 2600)])
        self.etats["sensor.flightradar24_airport_departures"]["attributes"]["flights"].clear()
        self.h.relever(T + 2700)   # retiré par Home Assistant une fois parti : il reste, et n'est pas « hors tableau »
        self.assertEqual(lire("depart", T + 2700), [("V72783", "parti", False, T + 2600)])

    def test_retire_a_son_heure(self):
        T, captes = self.T, []
        vols = {s: self.etats[f"sensor.flightradar24_airport_{s}"]["attributes"]["flights"] for s in ("arrivals", "departures")}
        depart = lambda numero, quand, statut="estimated": self.vol("depart", numero, numero + "X", None, "Essai", statut, time_scheduled_departure=quand)
        vols["departures"][:] = [depart("AT727", T - 300), depart("TARD", T + 3600), depart("REPORTE", T - 60), depart("ANNULE", T), depart("DEMAIN", T - 120)]
        vols["arrivals"][:] = [self.vol("arrivee", "VOL", "VOLX", None, "Essai", time_real_departure=T - 5000, time_scheduled_arrival=T), self.vol("arrivee", "SOL", "SOLX", None, "Essai", time_scheduled_arrival=T)]
        self.h.mouvements = lambda depuis: [dict(m) for m in captes if m["t"] >= depuis]
        self.h.entendus = lambda depuis: [("aaaaaa", "AT727X", None, T + 400)]
        self.regler()
        vols["departures"][:] = [depart("REPORTE", T + 7200), depart("ANNULE", T, "canceled"), depart("DEMAIN", T + 86280)]
        self.h.relever(T + 120)
        vols["departures"][1] = depart("ANNULE", T + 600, "canceled"); vols["arrivals"].clear()   # annulé, puis déplacé : une seule ligne
        self.h.relever(T + 240)
        self.h.noter_captes(T + 400)
        lire = lambda sens, t: {(v["numero"], v["prevu"] - T): v["situation"] for v in self.h.tableau(("LIL",), t)[sens]["vols"]}
        prevus = {("REPORTE", 7200): "prevu", ("DEMAIN", 86280): "prevu"}
        self.assertEqual(lire("depart", T + 300), {("AT727", -300): "en_cours", ("DEMAIN", -120): "en_cours", ("ANNULE", 600): "annule", **prevus})
        self.assertEqual(lire("arrivee", T + 300), {("VOL", 0): "en_cours"})   # l'autre n'avait pas décollé
        self.assertEqual(lire("depart", T + 3000)[("AT727", -300)], "non_confirme")
        v = self.h.tableau(("LIL",), T + 3000)["depart"]["vols"][0]
        self.assertEqual((v["numero"], v["reel"], v["capte"], "vu" in v), ("AT727", None, T + 400, False))
        captes.append({"t": T + 500, "sens": "depart", "hex": "aaaaaa", "indicatif": "AT727X", "immat": None})
        v = self.h.tableau(("LIL",), T + 3000)["depart"]["vols"][1]
        self.assertEqual((v["situation"], v["reel"], "vu" in v), ("parti", T + 500, False))
        direct = [{"indicatif": "AT727X", "immat": None, "hex": "aaaaaa", "source": "locale"}]
        r = self.h.tableau(("LIL",), T + 12000, direct)   # trop tard : cet avion, sous le même indicatif, fait un autre vol
        self.assertEqual([(v["numero"], v["situation"], v["direct"]) for v in r["depart"]["vols"]],
                         [("DEMAIN", "non_confirme", False), ("AT727", "parti", False), ("ANNULE", "annule", False), ("REPORTE", "prevu", False), ("DEMAIN", "prevu", False)])
        self.assertEqual(r["depuis"], T)
        vols["departures"].clear()
        self.h.relever(T + 47 * 3600)
        self.assertEqual(len(self.h.tableau(("LIL",), T + 47 * 3600)["depart"]["vols"]), 3)
        self.assertEqual(self.h.tableau(("LIL",), T + 49 * 3600)["depart"]["vols"], [])

    def test_retarde_puis_retire(self):
        T, vols = self.T, self.etats["sensor.flightradar24_airport_departures"]["attributes"]["flights"]
        vols[:] = [self.vol("depart", "AT727", "RAM727", None, "Essai", "estimated", time_scheduled_departure=T - 240, time_estimated_departure=T + 3600)]
        self.regler()
        vols.clear()
        self.h.relever(T + 120)
        lire = lambda t: [v["situation"] for v in self.h.tableau(("LIL",), t)["depart"]["vols"]]
        self.assertEqual([lire(T + s) for s in (200, 3700, 6000)], [["prevu"], ["en_cours"], ["non_confirme"]])

    def test_refus_et_panne(self):
        self.assertFalse(self.regler("mauvais"))
        self.assertTrue(self.h._refuse)  # on n'insiste pas : Home Assistant peut bannir une adresse
        self.assertIn("jeton", self.h.tableau(("LIL",), self.T)["erreur"])
        self.assertEqual(self.demandes, 1)
        self.acces.unlink()
        self.assertTrue(self.regler())
        self.h._client.adresse = "http://127.0.0.1:1"
        self.assertFalse(self.h.relever(self.T))
        r = self.h.tableau(("LIL",), self.T)   # le dernier relevé reste, et la panne est dite
        self.assertEqual((r["etat"], len(r["arrivee"]["vols"])), ("panne", 5))
        self.acces.unlink()
        self.assertTrue(self.h._recharger())
        self.assertEqual(self.h.tableau(("LIL",), self.T), {"etat": "absent", "erreur": None})

    def test_jeton_jamais_redirige(self):
        self.redirige = True
        self.assertFalse(self.regler())
        self.assertEqual(self.demandes, 1)

    def test_adresse(self):
        lire = tableaux.lire_adresse
        self.assertEqual(lire(" http://192.0.2.1:8123/lovelace/0 "), "http://192.0.2.1:8123")
        self.assertEqual(lire("https://maison.exemple"), "https://maison.exemple")
        for x in ("192.0.2.1:8123", "http://", "ftp://x", "http://u:p@h:1"):
            self.assertIsNone(lire(x))

    def test_fiche_de_vol(self):
        v = tableaux.lire_vol(self.vol("depart", "AT727", "RAM727", "CN-ROA", "Casablanca", "estimated", aircraft_model="Boeing 737-8B6", gate="6", terminal=None,
                                       time_scheduled_departure=self.T, time_estimated_departure=self.T - 480, time_scheduled_arrival=self.T + 11400), "depart")
        self.assertEqual((v["modele"], v["porte"], v["terminal"], v["la_bas"]), ("Boeing 737-8B6", "6", None, [self.T + 11400, None, None]))

    def ajouter_maison(self):
        iso = lambda t: datetime.fromtimestamp(t, timezone.utc).isoformat()
        T = self.T
        passage = lambda nom, dans, dure=120, **k: {"title": nom + " +3", "satellite": nom, "start": iso(T + dans), "end": iso(T + dans + dure), "peak_elevation": 62.6, "peak_direction": "ESE", "magnitude": .5, "cloud_cover": 80, **k}
        self.etats.update({
            "sensor.01_weather_alert": {"state": "yellow", "attributes": {"options": ["green"], "Inondation": "Jaune", "Orages": "Vert", "attribution": "Data provided by Météo-France"}},
            "sensor.essai_next_rain": {"state": "unknown", "attributes": {"forecast_time_ref": iso(T - 300), "1_hour_forecast": {"0 min": "Temps sec", "10 min": "Pluie faible", "x": "y"}}},
            "sensor.maison_prochain_passage": {"state": iso(T + 100), "attributes": {"attribution": "Orbits: CelesTrak", "upcoming": [
                passage("VIEUX", -900), passage("COURT", 50, 9), *(passage(f"SAT {i}", 100 * i) for i in range(1, 8)), passage("ISS (ZARYA)", 90000, cloud_cover=None), {"satellite": 3}]}},
            "sensor.blitzortung_compteur": {"state": "2", "attributes": {"state_class": "total_increasing", "attribution": "Data provided by blitzortung.org"}},
            **{f"sensor.astroweather_maison_clouds_area_{n}": {"state": v, "attributes": {}, "last_updated": iso(T - 60)} for n, v in (("low", "41"), ("medium", "8"), ("high", "0"))},
            "geo_location.lightning_strike_a": {"state": "12", "attributes": {"source": "blitzortung", "latitude": 51.23456, "longitude": 3.5, "publication_date": iso(T - 30)}},
            "geo_location.lightning_strike_b": {"state": "12", "attributes": {"source": "blitzortung", "latitude": "?", "longitude": 3.5}},
            "geo_location.seisme": {"state": "12", "attributes": {"source": "usgs", "latitude": 1, "longitude": 3.5}},
            "sensor.remplissage": {"state": "é" * 200, "attributes": {"liste": [{"entity_id": "geo_location.piege", "x": "blitzortung"}] * 3000}}})

    def test_maison(self):
        T = self.T
        m = maison.Maison(self.h)
        m.tourner(T)
        self.assertEqual(m.resume(T)["vigilance"], None)
        self.regler()
        self.ajouter_maison()
        m.tourner(T)
        r = m.resume(T)
        self.assertEqual(r["vigilance"], {"niveau": "jaune", "risques": [["Inondation", "jaune"]]})
        self.assertEqual(r["pluie"], {"a": T - 300, "pas": [[0, "Temps sec"], [10, "Pluie faible"]]})
        self.assertEqual(r["nuages"], {"bas": 41, "moyens": 8, "hauts": 0})
        self.assertEqual([p["nom"] for p in r["satellites"]], ["SAT 1", "SAT 2", "SAT 3", "SAT 4", "ISS (ZARYA)"])
        self.assertEqual((r["satellites"][0]["autres"], r["satellites"][4]["iss"], r["satellites"][4]["nuages"]), (3, True, None))
        self.assertIsNone(m.resume(T + 3600)["pluie"])
        self.assertIsNone(m.resume(T + 8 * 3600)["nuages"])

        self.assertEqual(m.eclairs(T)["etat"], "attente")
        m.tourner(T + 1)
        self.assertEqual(m.eclairs(T + 1), {"etat": "connecte", "a": T + 1, "eclairs": [[51.235, 3.5, T - 30]]})
        # Sans orage, la liste complète n'est pas demandée.
        self.etats["sensor.blitzortung_compteur"]["state"] = "0"
        avant = self.demandes
        m.tourner(T + 70)
        self.assertEqual((self.demandes - avant, m.eclairs(T + 70)["eclairs"]), (1, []))
        # Personne ne regarde : plus aucune demande.
        m.tourner(T + 299)
        self.assertEqual(self.demandes - avant, 1)

    def test_maison_refusee(self):
        self.regler()
        m = maison.Maison(self.h)
        self.h._client.jeton = "mauvais"
        with self.assertRaises(tableaux.Refus):
            m.tourner(self.T)
        self.h.refuser("refus")
        avant = self.demandes
        m.tourner(self.T + 9999)
        self.assertEqual(self.demandes, avant)

    def test_ponctualite(self):
        d = tempfile.TemporaryDirectory(); self.addCleanup(d.cleanup)
        T, p = self.T, ponctualite.Ponctualite(lambda: sqlite3.connect(Path(d.name) / "p.db"))
        self.h.noter = p.noter
        self.assertEqual(p.resume(("LIL", "LFQQ"), T), {"depuis": None})
        self.assertTrue(self.regler())
        r = p.resume(("LIL", "LFQQ"), T)
        # Un vol posé 25 minutes en avance, un à l'heure, un annulé : ceux qui volent encore ne comptent pas.
        self.assertEqual({c: r["arrivee"][c] for c in ("vols", "a_l_heure", "retard_min", "annules")}, {"vols": 2, "a_l_heure": 100, "retard_min": 0, "annules": 1})
        self.assertEqual((r["depart"]["vols"], r["depart"]["retard_min"], r["arrivee"]["compagnies"]), (0, None, []))
        vol = lambda i, retard: {"numero": f"A{i}", "indicatif": None, "situation": "parti", "prevu": T - i * 60, "reel": T - i * 60 + retard * 60, "compagnie": "Essai", "ville": "Nice"}
        p.noter({"CRL": {"depart": {"vols": [vol(i, r) for i, r in enumerate((0, 14, 15, 40, -30))]}}}, T)
        p.noter({"CRL": {"depart": {"vols": [vol(3, 60)]}}}, T)  # l'heure réelle a été corrigée
        s = p.resume(("CRL", None), T)["depart"]
        self.assertEqual(s["compagnies"], [{"nom": "Essai", "vols": 5, "a_l_heure": 60, "retard_min": 18, "annules": 0, "deroutes": 0}])
        p.noter({}, T + 200 * 86400)
        self.assertEqual(p.resume(("CRL",), T), {"depuis": None})


class Croisement(unittest.TestCase):
    def avion(self, code, lat=50.6, lon=3.0, ft=30000, cap=90, **k):
        return {"hex": code, "indicatif": code.upper(), "immat": None, "type": "A320", "modele": None, "source": "locale", "squawk": None, "au_sol": False, "position_recente": True,
                "position_age_s": 0, "vu_s": 0, "lat": lat, "lon": lon, "altitude_ft": ft, "cap": cap, "vitesse_kt": 400, "vario_ft_min": 0, "tech": {}, "distance_nm": 10, **k}

    def deux(self, a, b):
        c = carnet.croisements.Croisements()
        self.assertEqual(c.noter([a, b], 0), [])  # un seul relevé ne suffit pas
        return [(x["hex"], y["hex"], round(km, 1), ft) for x, y, km, ft in c.noter([a, b], 5)]

    def test_reconnaitre(self):
        a = self.avion("aaaaaa")
        self.assertEqual(self.deux(self.avion("bbbbbb", lat=50.63, ft=30600), a), [("aaaaaa", "bbbbbb", 3.3, 600)])
        for b in (dict(lat=50.65), dict(ft=31000), dict(ft=30975), dict(au_sol=True), dict(position_age_s=9), dict(cap=None), dict(indicatif="AAAAAA"), dict(position_recente=False)):
            self.assertEqual(self.deux(a, self.avion("bbbbbb", **b)), [], b)
        # En approche de pistes parallèles, rien ; des caps croisés à la même hauteur, si.
        self.assertEqual(self.deux(self.avion("aaaaaa", ft=4000), self.avion("bbbbbb", lat=50.62, ft=4000, cap=95)), [])
        self.assertEqual(len(self.deux(self.avion("aaaaaa", ft=4000), self.avion("bbbbbb", lat=50.62, ft=4000, cap=190))), 1)
        # Une position vieille de 5 s est avancée le long de la route avant de mesurer.
        self.assertEqual(self.deux(a, self.avion("bbbbbb", lon=3.0, position_age_s=5))[0][2], 1.0)

    def test_journal(self):
        d = tempfile.TemporaryDirectory(); self.addCleanup(d.cleanup)
        class Source:
            avions = []
            def lire(self): return {"etat": "connectee"}, self.avions
        s = Source()
        fiches = serveur.Fiches(Path(d.name))
        c = carnet.Carnet(Path(d.name) / "carnet.db", [s], lambda _: {"avions": s.avions}, fiches)
        for i, ecart in enumerate((.04, .03, .01, .02, .03)):
            s.avions = [self.avion("aaaaaa"), self.avion("bbbbbb", lat=50.6 + ecart, ft=30500), self.avion("cccccc", lat=50.6 - ecart, ft=29500)]
            c.observer(1_700_000_000 + 5 * i)
        c.ecrire(1_700_000_100)
        l = c.journal()["evenements"]
        self.assertEqual({(e["hex"], json.loads(e["categorie"])["hex"], json.loads(e["categorie"])["km"], json.loads(e["categorie"])["pieds"]) for e in l},
                         {("aaaaaa", "bbbbbb", 1.1, 500), ("aaaaaa", "cccccc", 1.1, 500)})
        self.assertEqual({e["genre"] for e in l}, {"croisement"})
        self.assertEqual(c.bilan()["journal"], {"croisement": 2})


class Reseau(unittest.TestCase):
    def pi(self, port=0):
        cas = self
        class H(BaseHTTPRequestHandler):
            def do_GET(self):
                cas.now += cas.pas
                corps = json.dumps({"now": cas.now, "messages": getattr(cas, "messages", None), "aircraft": [{"hex": "abcdef", "seen": 0}]}).encode()
                self.send_response(200); self.end_headers(); self.wfile.write(corps)
            def log_message(self, *_): pass
        s = HTTPServer(("127.0.0.1", port), H)
        threading.Thread(target=s.serve_forever, daemon=True).start()
        return s

    def attendre(self, source, etat, delai=8):
        fin = time.time() + delai
        while time.time() < fin:
            if source.lire()[0]["etat"] == etat: return
            time.sleep(.05)
        self.fail(f"état {etat} jamais atteint : {source.lire()[0]}")

    def test_coupure_reprise_figee(self):
        self.now, self.pas = 1000, 1
        pi = self.pi(); port = pi.server_port
        s = serveur.SourceHTTP("locale", f"http://127.0.0.1:{port}/", .1)
        s.demarrer()
        self.attendre(s, "connectee")
        pi.shutdown(); pi.server_close()
        self.attendre(s, "coupee")
        self.assertEqual(len(s.lire()[1]), 1)
        pi = self.pi(port)
        self.attendre(s, "connectee")
        ancien, serveur.FIGE_APRES_S = serveur.FIGE_APRES_S, .5
        try:
            self.pas = 0
            self.attendre(s, "figee")
        finally:
            serveur.FIGE_APRES_S = ancien
            pi.shutdown(); pi.server_close()

    def test_muette(self):
        """Le fichier est à jour mais plus aucun message n'arrive (flux agrégé coupé)."""
        self.now, self.pas, self.messages = 1000, 1, 42
        pi = self.pi()
        ancien, serveur.MUET_APRES_S = serveur.MUET_APRES_S, .5
        try:
            s = serveur.SourceHTTP("1090 UK", f"http://127.0.0.1:{pi.server_port}/", .1)
            s.demarrer()
            self.attendre(s, "connectee")
            self.attendre(s, "muette")
            self.messages = 43
            self.attendre(s, "connectee")
        finally:
            serveur.MUET_APRES_S = ancien
            pi.shutdown(); pi.server_close()

    def test_https(self):
        """Certificat accepté une fois l'autorité installée, et aucune clé servie."""
        with tempfile.TemporaryDirectory() as d:
            dossier = Path(d) / "certificat"
            certificat.creer(dossier, "127.0.0.1")
            self.assertFalse([f for f in dossier.iterdir() if "racine" in f.name and f.suffix == ".key"])
            racine = (dossier / "racine.cer").read_bytes()
            s = serveur.creer_serveur("127.0.0.1", 0, [serveur.SourceDemo(EXEMPLE)], {}, racine=racine)
            serveur.securiser(s, dossier)
            threading.Thread(target=s.serve_forever, daemon=True).start()
            base = f"https://127.0.0.1:{s.server_port}"
            sortie = io.StringIO()
            try:
                with contextlib.redirect_stderr(sortie):
                    # Un client qui ne négocie pas ne bloque pas les autres.
                    muet = socket.create_connection(("127.0.0.1", s.server_port))
                    ouvrir = lambda c: urllib.request.build_opener(urllib.request.ProxyHandler({}), urllib.request.HTTPSHandler(context=c)).open
                    with self.assertRaises(urllib.error.URLError):
                        ouvrir(ssl.create_default_context())(base + "/api/config", timeout=5)
                    lire = ouvrir(ssl.create_default_context(cadata=racine))
                    self.assertEqual(lire(base + "/radar-adsb.cer", timeout=5).read(), racine)
                    with self.assertRaises(urllib.error.HTTPError): lire(base + "/serveur.key", timeout=5)
                    muet.close()
                    time.sleep(.3)
            finally:
                s.shutdown(); s.server_close()
            self.assertEqual(sortie.getvalue(), "")

    def test_certificats_successifs(self):
        """Dix ans sans rien refaire, et jamais plus de 825 jours par certificat (limite d'Apple)."""
        with tempfile.TemporaryDirectory() as d:
            dossier, t0 = Path(d) / "certificat", 1_800_000_000
            certificat.creer(dossier, "192.0.2.1", t0)
            subprocess.run(["openssl", "x509", "-inform", "DER", "-in", dossier / "racine.cer", "-out", Path(d) / "r.pem"], check=True)
            for jours in (0, 788, 790, 2000, 3650, 3900):
                f, t = certificat.actuel(dossier, t0 + jours * 86400), t0 + jours * 86400
                r = subprocess.run(["openssl", "verify", "-x509_strict", "-purpose", "sslserver", "-verify_ip", "192.0.2.1", "-attime", str(t),
                                    "-CAfile", Path(d) / "r.pem", f], capture_output=True, text=True)
                self.assertEqual(r.returncode, 0, r.stderr)
                debut, fin = (ssl.cert_time_to_seconds(x.split("=")[1]) for x in subprocess.run(
                    ["openssl", "x509", "-noout", "-startdate", "-enddate", "-in", f], capture_output=True, text=True).stdout.splitlines())
                self.assertLessEqual(fin - debut, 825 * 86400)

    def test_pistes(self):
        pistes = {t[0]: t for t in json.loads((serveur.RACINE / "web/pistes.json").read_text()) if t[0]}
        _, _, la, lo, rang, liste = pistes["LFQQ"]
        self.assertEqual((rang, [p[:2] for p in liste]), (0, [["01", "19"], ["08", "26"]]))
        # La piste 08/26 tombe sur les seuils connus par ailleurs dans la configuration.
        seuils = json.loads((serveur.RACINE / "config.exemple.json").read_text())["aeroport"]["pistes"][0]
        for k, s in zip((2, 4), seuils):
            self.assertAlmostEqual(la + liste[1][k] / 1e5, s["seuil"][0], 3)
            self.assertAlmostEqual(lo + liste[1][k + 1] / 1e5, s["seuil"][1], 3)
        self.assertTrue({"KJFK", "RJTT", "YSSY", "FACT", "SBGR"} <= set(pistes))

    def test_http(self):
        s = serveur.creer_serveur("127.0.0.1", 0, [serveur.SourceDemo(EXEMPLE)], {})
        threading.Thread(target=s.serve_forever, daemon=True).start()
        lire = urllib.request.build_opener(urllib.request.ProxyHandler({})).open
        base = f"http://127.0.0.1:{s.server_port}"
        self.assertEqual(len(json.load(lire(base + "/api/avions"))["avions"]), 11)
        self.assertEqual(lire(base + "/icone.png").read(4), b"\x89PNG")
        # Le fond de carte et les pistes, lourds, ne sont renvoyés que s'ils ont changé.
        for nom in ("fond", "pistes"):
            r = lire(urllib.request.Request(f"{base}/{nom}.json", headers={"Accept-Encoding": "gzip"}))
            brut = gzip.decompress(r.read())
            self.assertEqual(brut, lire(f"{base}/{nom}.json").read())
            self.assertEqual(brut, (serveur.RACINE / "web" / f"{nom}.json").read_bytes())
            with self.assertRaises(urllib.error.HTTPError) as e:
                lire(urllib.request.Request(f"{base}/{nom}.json", headers={"If-None-Match": r.headers["ETag"]}))
            self.assertEqual(e.exception.code, 304)
        sortie = io.StringIO()
        with contextlib.redirect_stderr(sortie):  # un navigateur qui coupe ne laisse pas de trace
            c = socket.create_connection(("127.0.0.1", s.server_port))
            c.sendall(b"GET /api/config HTTP/1.1\r\nHost: x\r\n\r\n")
            c.recv(999)
            c.setsockopt(socket.SOL_SOCKET, socket.SO_LINGER, struct.pack("ii", 1, 0))
            c.close()
            time.sleep(.3)
        self.assertEqual(sortie.getvalue(), "")
        with self.assertRaises(urllib.error.HTTPError) as e: lire(base + "/../serveur.py")
        self.assertEqual(e.exception.code, 404)
        s.shutdown(); s.server_close()


class Espaces(unittest.TestCase):
    def test_fabriquer(self):
        sys.path.insert(0, str(RACINE / "outils"))
        import fabriquer_espaces
        xml = """<SiaExport><Situation effDate="2026-12-24"><EspaceS>
<Espace pk="1" lk="[LF][CTR X]"><TypeEspace>CTR</TypeEspace><Nom>X</Nom></Espace>
<Espace pk="2" lk="[LF][P 9 L]"><TypeEspace>P</TypeEspace><Nom>9 L</Nom></Espace>
<Espace pk="3" lk="[NT][CTR Y]"><TypeEspace>CTR</TypeEspace><Nom>Y</Nom></Espace></EspaceS><PartieS>""" + "".join(
            f'<Partie pk="{i}"><Espace pk="{i}"/><NomPartie>.</NomPartie><Geometrie>50,3 50,3.5 50,4 51,4 50,3</Geometrie></Partie>' for i in (1, 2, 3)
        ) + "</PartieS><VolumeS>" + "".join(
            f'<Volume><Partie pk="{i}"/><PlafondRefUnite>ft AMSL</PlafondRefUnite><Plafond>1500</Plafond><Plafond2>1000</Plafond2><PlancherRefUnite>SFC</PlancherRefUnite><Plancher>0</Plancher><Classe>D</Classe><HorCode>HX</HorCode></Volume>' for i in (1, 2, 3)
        ) + "</VolumeS></Situation></SiaExport>"
        d, ecartees = fabriquer_espaces.lire(io.StringIO(xml))
        self.assertEqual((d["date"], ecartees, len(d["zones"])), ("2026-12-24", [], 1))  # ni drones, ni outre-mer
        z = d["zones"][0]
        self.assertEqual((z["n"], z["g"], z["c"], z["b"], z["h"], z["t"]), ("CTR X", "ctr", "D", [0, "SOL"], [1500, "FT", 1000], 1))
        self.assertEqual(len(z["p"]), 6)  # le point aligné est retiré

    def test_fichier_embarque(self):
        d = json.loads((RACINE / "web/espaces.json").read_text(encoding="utf-8"))
        self.assertTrue(serveur.ESPACES)
        for z in d["zones"]:
            la = lo = aire = 0
            l = [((la := la + a), (lo := lo + b)) for a, b in zip(z["p"][::2], z["p"][1::2])]
            self.assertTrue(all(41000 < a < 51600 and -9000 < b < 11000 for a, b in l), z["n"])
            aire = sum(a[1] * b[0] - b[1] * a[0] for a, b in zip(l, l[1:] + l[:1]))
            self.assertGreater(aire, 0, z["n"])  # même sens partout


if __name__ == "__main__":
    unittest.main()
