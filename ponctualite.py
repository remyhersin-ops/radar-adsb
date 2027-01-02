"""Ponctualité des vols annoncés par les tableaux : chaque vol terminé est noté une fois, dans le carnet."""
import sqlite3
import sys
import time

JOURS = 120
A_L_HEURE_MIN = 15
MIN_VOLS = 5      # en dessous, une moyenne ne veut rien dire
RETARD_MAX_MIN = 24 * 60
FINIS = {"pose": "fait", "parti": "fait", "annule": "annule", "deroute": "deroute"}
SCHEMA = """CREATE TABLE IF NOT EXISTS ponctualite(aeroport TEXT, sens TEXT, numero TEXT, prevu INT, compagnie TEXT, ville TEXT,
  etat TEXT, retard INT, PRIMARY KEY(aeroport, sens, prevu, numero)) WITHOUT ROWID;"""


def lire(vol):
    """(numero, prevu, compagnie, ville, etat, retard en minutes), ou None si le vol n'est pas terminé."""
    numero, etat = vol["numero"] or vol["indicatif"], FINIS.get(vol["situation"])
    if not numero or not vol["prevu"] or not etat:
        return None
    retard = None
    if etat == "fait":
        retard = round((vol["reel"] - vol["prevu"]) / 60)
        if abs(retard) > RETARD_MAX_MIN:
            return None
    return numero, vol["prevu"], vol["compagnie"], vol["ville"], etat, retard


class Ponctualite:
    def __init__(self, base):
        self._base, self._connus, self._purge = base, {}, 0
        db = base()
        try:
            with db:
                db.executescript(SCHEMA)
        finally:
            db.close()

    def noter(self, tableaux, t):
        neufs = {}
        for code, tableau in tableaux.items():
            for sens, s in tableau.items():
                for v in s["vols"]:
                    if x := lire(v):
                        cle = code, sens, x[1], x[0]
                        if self._connus.get(cle) != x:
                            neufs[cle] = x
        purger = t - self._purge >= 86400
        if not neufs and not purger:
            return
        try:
            db = self._base()
            try:
                with db:
                    db.executemany("INSERT OR REPLACE INTO ponctualite VALUES(?,?,?,?,?,?,?,?)", [(c, s, *x) for (c, s, _, _), x in neufs.items()])
                    if purger:
                        db.execute("DELETE FROM ponctualite WHERE prevu<?", (int(t) - JOURS * 86400,))
            finally:
                db.close()
        except sqlite3.Error as e:  # nouvel essai au prochain relevé
            print(f"ponctualité : {e}", file=sys.stderr, flush=True)
            return
        self._connus = {c: x for c, x in {**self._connus, **neufs}.items() if c[2] > t - 3 * 86400}
        if purger:
            self._purge = t

    def resume(self, codes, t, jours=30):
        """Par sens : l'ensemble, puis les compagnies et les villes qui ont assez de vols."""
        codes, debut = [c for c in codes if c], int(t) - jours * 86400
        db = self._base()
        try:
            suivis = [c for c, in db.execute(f"SELECT aeroport FROM ponctualite WHERE aeroport IN ({','.join('?' * len(codes))}) GROUP BY 1 ORDER BY COUNT(*) DESC", codes)]
            if not suivis:
                return {"depuis": None}
            ici = suivis[0]  # un aéroport suivi sous ses deux codes ne compte qu'une fois
            r = {"depuis": db.execute("SELECT MIN(prevu) FROM ponctualite WHERE aeroport=? AND prevu>=?", (ici, debut)).fetchone()[0], "jours": jours, "a_l_heure": A_L_HEURE_MIN}
            # Une avance compte pour zéro : elle ne doit pas effacer le retard d'un autre vol.
            mesures = (f"SUM(etat='fait'), SUM(etat='fait' AND retard<{A_L_HEURE_MIN}), AVG(CASE WHEN etat='fait' THEN MAX(retard, 0) END), "
                       "SUM(etat='annule'), SUM(etat='deroute') FROM ponctualite WHERE aeroport=? AND sens=? AND prevu>=?")
            def ligne(x):
                faits, heure, retard, annules, deroutes = x
                return {"vols": faits or 0, "a_l_heure": round(100 * heure / faits) if faits else None, "retard_min": round(retard) if retard is not None else None,
                        "annules": annules or 0, "deroutes": deroutes or 0}
            for sens in ("arrivee", "depart"):
                s = ligne(db.execute("SELECT " + mesures, (ici, sens, debut)).fetchone())
                for champ, nom in (("compagnie", "compagnies"), ("ville", "villes")):
                    s[nom] = [{"nom": n, **ligne(x)} for n, *x in db.execute(
                        f"SELECT {champ}, {mesures} AND {champ} IS NOT NULL GROUP BY 1 HAVING COUNT(*)>={MIN_VOLS} ORDER BY COUNT(*) DESC, 1 LIMIT 12", (ici, sens, debut))]
                r[sens] = s
            return r
        finally:
            db.close()
