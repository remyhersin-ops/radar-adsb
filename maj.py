#!/usr/bin/env python3
"""Mise à jour depuis la page Station.

sudo radar-maj code       affiche le code à saisir dans la page Station
sudo radar-maj maintenant installe la dernière version publiée, comme le bouton

L'application, qui n'a aucun droit sur la machine, vérifie le code puis pose un simple fichier « demande ».
systemd lance alors cette tâche en root. Elle ne lit rien dans la demande : elle n'installe que la dernière
version publiée sur le dépôt officiel, et seulement si elle est plus récente que celle en place.
"""
import hmac
import json
import os
import re
import secrets
import shutil
import subprocess
import sys
import tempfile
import threading
import time
import urllib.request
from pathlib import Path

DEPOT = "remyhersin-ops/radar-adsb"
API = f"https://api.github.com/repos/{DEPOT}/commits/main"
BRUT = f"https://raw.githubusercontent.com/{DEPOT}"
DEST = Path("/opt/radar-adsb")
ETAT = Path("/var/lib/radar-maj/etat.json")      # écrit par root, lu par l'application
ANCIENNE = Path("/var/lib/radar-maj/precedente")
DEMANDE = Path("/var/lib/radar-adsb/maj-demande")
CODE = Path("/etc/radar-adsb/code-maj")
UNITES = Path("/etc/systemd/system")
VERIFIER_S, FORCER_S = 6 * 3600, 60
ESSAIS, BLOCAGE_S = 5, 15 * 60
TROP_LONG_S = 45 * 60


def numero(version):
    """« 1.10.2 » → (1, 10, 2), pour comparer deux versions."""
    if not isinstance(version, str) or not re.fullmatch(r"\d{1,4}(\.\d{1,4}){1,2}", version):
        raise ValueError("numéro de version illisible")
    n = tuple(map(int, version.split(".")))
    return n + (0,) * (3 - len(n))


def telecharger(url, maximum):
    requete = urllib.request.Request(url, headers={"User-Agent": "radar-adsb"})
    with urllib.request.urlopen(requete, timeout=20) as r:
        corps = r.read(maximum + 1)
    if len(corps) > maximum:
        raise ValueError("réponse trop volumineuse")
    return corps


def lire_versions(corps):
    """La version la plus récente, en tête de versions.json."""
    v = json.loads(corps)[0]
    numero(v["version"])
    return {"version": v["version"], "date": str(v["date"])[:10], "nouveautes": [str(n)[:300] for n in v["nouveautes"][:40]]}


def lire_etat():
    """L'état de la dernière mise à jour, ou None."""
    try:
        e = json.loads(ETAT.read_text(encoding="utf-8"))
        if e["etat"] == "en_cours" and time.time() - e["debut"] > TROP_LONG_S:
            e.update(etat="echec", message="La mise à jour s'est interrompue.")
        return e
    except (OSError, ValueError, KeyError, TypeError):
        return None


class Guichet:
    """Côté application : cherche une nouvelle version, vérifie le code, dépose la demande."""

    def __init__(self, installee, code=CODE, demande=DEMANDE):
        self.installee, self.code, self.demande = installee, Path(code), Path(demande)
        self._verrou = threading.Lock()
        self._vue, self._vue_a, self._erreur = None, None, None
        self._rates, self._bloque_a = 0, None

    def resume(self, forcer=False):
        """La recherche ne se fait que lorsqu'on ouvre la page Station : rien ne part tout seul."""
        with self._verrou:
            age = None if self._vue_a is None else time.monotonic() - self._vue_a
            if age is None or age > (FORCER_S if forcer or self._erreur else VERIFIER_S):
                self._vue_a = time.monotonic()
                try:
                    self._vue, self._erreur = lire_versions(telecharger(f"{BRUT}/main/web/versions.json", 200_000)), None
                except (OSError, ValueError, KeyError, IndexError, TypeError) as e:
                    self._erreur = str(e) or type(e).__name__
            vue, erreur = self._vue, self._erreur
        nouvelle = vue if vue and numero(vue["version"]) > numero(self.installee) else None
        return {"installee": self.installee, "nouvelle": nouvelle, "erreur": bool(erreur), "etat": lire_etat(),
                "demandee": self.demande.exists()}

    def demander(self, code):
        """Lève PermissionError si le code est faux ou les essais épuisés."""
        with self._verrou:
            if self._bloque_a is not None and time.monotonic() - self._bloque_a < BLOCAGE_S:
                raise PermissionError("Trop d'essais. Attends un quart d'heure.")
            attendu = self.code.read_text().strip()
            if len(attendu) < 6 or not isinstance(code, str) or not hmac.compare_digest(code.strip().encode(), attendu.encode()):
                self._rates += 1
                if self._rates >= ESSAIS:
                    self._rates, self._bloque_a = 0, time.monotonic()
                raise PermissionError("Ce n'est pas le bon code.")
            self._rates, self._bloque_a = 0, None
            self.demande.touch()


# --- Côté root -----------------------------------------------------------------------------------
def noter(**etat):
    ETAT.parent.mkdir(parents=True, exist_ok=True)
    neuf = ETAT.with_suffix(".tmp")
    neuf.write_text(json.dumps(etat, ensure_ascii=False), encoding="utf-8")
    neuf.chmod(0o644)
    neuf.replace(ETAT)


def garder():
    """Met de côté le programme en place, sans les bases, qui se téléchargent à nouveau."""
    shutil.rmtree(ANCIENNE, ignore_errors=True)
    (ANCIENNE / "unites").mkdir(parents=True)
    for f in (*DEST.glob("*.py"), *DEST.glob("aeroports.csv.gz")):
        shutil.copy2(f, ANCIENNE)
    shutil.copytree(DEST / "web", ANCIENNE / "web")
    for f in UNITES.glob("radar-*"):
        if f.is_file():
            shutil.copy2(f, ANCIENNE / "unites")


def revenir():
    for f in (*ANCIENNE.glob("*.py"), *ANCIENNE.glob("*.gz")):
        shutil.copy2(f, DEST)
    shutil.rmtree(DEST / "web", ignore_errors=True)
    shutil.copytree(ANCIENNE / "web", DEST / "web")
    for f in (ANCIENNE / "unites").iterdir():
        shutil.copy2(f, UNITES)
    systemctl("daemon-reload")
    systemctl("restart", "radar-readsb", "radar-adsb")


def systemctl(*args):
    subprocess.run(["systemctl", *args], check=False)


def installee():
    return json.loads((DEST / "web/versions.json").read_text(encoding="utf-8"))[0]["version"]


def executer():
    """Renvoie vrai si la machine est à jour en sortant."""
    debut, avant = int(time.time()), installee()
    etat = {"etat": "en_cours", "debut": debut, "avant": avant, "version": None, "etape": "Téléchargement"}
    noter(**etat)
    touche = False
    try:
        # Le numéro du commit évite le cache de GitHub, et garantit que la version lue est celle installée.
        commit = json.loads(telecharger(API, 2_000_000))["sha"]
        if not re.fullmatch(r"[0-9a-f]{40}", commit):
            raise ValueError("réponse de GitHub illisible")
        etat["version"] = lire_versions(telecharger(f"{BRUT}/{commit}/web/versions.json", 200_000))["version"]
        if numero(etat["version"]) <= numero(avant):
            noter(**{**etat, "etat": "a_jour", "fin": int(time.time())})
            return True
        corps = telecharger(f"{BRUT}/{commit}/installer-radar-adsb.sh", 40_000_000)
        if not corps.startswith(b"#!/bin/bash\n") or b"\n__ARCHIVE__\n" not in corps[:4000]:
            raise ValueError("l'installateur reçu est incomplet")
        garder()
        with tempfile.TemporaryDirectory() as d:
            script = Path(d) / "installer.sh"
            script.write_bytes(corps)
            touche = True
            p = subprocess.Popen(["bash", str(script)], stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                                 text=True, errors="replace")
            for ligne in p.stdout:
                print(ligne, end="", flush=True)
                if m := re.match(r"== (\d/\d .{1,80})", ligne):
                    etat["etape"] = m[1].strip()
                    noter(**etat)
            p.stdout.close()
            if p.wait():
                raise RuntimeError("l'installation a échoué")
        if installee() != etat["version"]:
            raise RuntimeError("la version installée n'est pas celle attendue")
    except Exception as e:
        print(f"Mise à jour : {type(e).__name__} {e}", file=sys.stderr, flush=True)
        message = str(e) or type(e).__name__
        if touche:
            try:
                revenir()
                message += f". La version {avant} a été remise en place"
            except OSError as x:
                message += f". Le retour à la version {avant} a échoué aussi : {x}"
        noter(**{**etat, "etat": "echec", "message": message + ".", "fin": int(time.time())})
        return False
    noter(**{**etat, "etat": "reussie", "fin": int(time.time())})
    return True


def preparer(groupe):
    """Crée le code une fois pour toutes, lisible par root et par l'application."""
    if not CODE.exists():
        with open(os.open(CODE, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o640), "w") as f:
            f.write(f"{secrets.randbelow(10 ** 6):06}\n")
    shutil.chown(CODE, "root", groupe)
    CODE.chmod(0o640)


def main():
    action = sys.argv[1] if len(sys.argv) > 1 else ""
    if action not in ("code", "maintenant", "executer", "preparer"):
        sys.exit(__doc__)
    if os.geteuid():
        sys.exit("Il faut les droits administrateur : ajoute sudo devant la commande.")
    if action == "code":
        print(CODE.read_text().strip())
    elif action == "preparer":
        preparer(sys.argv[2])
    elif action == "maintenant":
        sys.exit(subprocess.run(["systemctl", "start", "radar-maj.service"]).returncode)
    else:
        DEMANDE.unlink(missing_ok=True)  # d'abord : la tâche ne doit pas se relancer
        sys.exit(0 if executer() else 1)


if __name__ == "__main__":
    main()
