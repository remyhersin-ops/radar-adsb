import gzip, json, math, sys, tempfile, threading, time, unittest, urllib.request
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path
RACINE = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(RACINE))
import carnet
import configurer
import serveur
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

    def ouvrir(self):
        return carnet.Carnet(Path(self.d.name) / "c.db", self.sources, lambda s: {"avions": s[0].lire()[1]}, serveur.Fiches(self.d.name), self.CONF["aeroport"])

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

    def test_atterrissage_et_survol(self):
        T, seuil, c = 1_700_000_000, (50.5685, 3.12223), math.radians(257.3)
        for haut, vario, attendu in ((0, -750, 1), (3500, -750, 0), (0, 0, 0)):
            self.carnet._mouvements.clear(); self.carnet._derniers.clear()
            for k in range(30):
                km = 10 - k * 0.3
                self.bruts = [self.avion(lat=seuil[0] - km / 111.195 * math.cos(c), track=257, baro_rate=vario, gs=140,
                                         lon=seuil[1] - km / (111.195 * math.cos(math.radians(seuil[0]))) * math.sin(c),
                                         alt_baro=157 + 172 * km + haut)]
                self.carnet._surveiller(self.sources[0].lire()[1], T + 5 * k)
            self.assertEqual([(m[1], m[7]) for m in self.carnet._mouvements], [("arrivee", "26")] * attendu)

    def test_metar(self):
        m = carnet.lire_metar("LFQQ 311730Z VRB03G15KT 0800 -SHRA FG BKN004 M01/M02 Q0998 NOSIG=")
        self.assertEqual((m["vent_de"], m["vent_kt"], m["rafales_kt"], m["visibilite_m"], m["temp"], m["qnh"], m["temps"], m["nuages"]),
                         (None, 3, 15, 800, -1, 998, ["-SHRA", "FG"], [["BKN", 400]]))
        self.assertEqual(carnet.lire_metar("LFQQ 010000Z AUTO /////KT //// Q////")["vent_kt"], None)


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
            r = f.fiche(serveur.normaliser({"hex": "000007", "flight": "AFR12"}, "x"))
            self.assertEqual((r["compagnie"], r["radio"], r["militaire"], r["trajet"]), ("Air France", "AIRFRANS", True, None))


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

    def test_http(self):
        s = serveur.creer_serveur("127.0.0.1", 0, [serveur.SourceDemo(EXEMPLE)], {})
        threading.Thread(target=s.serve_forever, daemon=True).start()
        lire = urllib.request.build_opener(urllib.request.ProxyHandler({})).open
        base = f"http://127.0.0.1:{s.server_port}"
        self.assertEqual(len(json.load(lire(base + "/api/avions"))["avions"]), 11)
        with self.assertRaises(urllib.error.HTTPError) as e: lire(base + "/../serveur.py")
        self.assertEqual(e.exception.code, 404)
        s.shutdown(); s.server_close()


if __name__ == "__main__":
    unittest.main()
