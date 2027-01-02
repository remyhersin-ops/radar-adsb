#!/usr/bin/env python3
"""Sauvegarde du carnet sur le disque de la Freebox (ou tout autre partage réseau SMB).

sudo radar-sauvegarde configurer          choisit le partage, puis lance la sauvegarde de chaque nuit
sudo radar-sauvegarde maintenant          sauvegarde tout de suite
sudo radar-sauvegarde etat                montre la dernière sauvegarde et les copies disponibles
sudo radar-sauvegarde restaurer [FICHIER] remet une copie en place

Le replay (7 jours, volumineux) n'est pas sauvegardé. Tout le reste l'est : avions, records, journal, aéroport.
"""
import getpass
import gzip
import hashlib
import json
import os
import re
import shutil
import sqlite3
import subprocess
import sys
import tempfile
import time
import zlib
from pathlib import Path

CONFIG = Path(os.environ.get("RADAR_CONFIG", "/etc/radar-adsb/config.json"))
ACCES = CONFIG.with_name("sauvegarde.acces")   # identifiants du partage, lisibles par root seul
DOSSIER = "radar-adsb"
FICHIER = re.compile(r"carnet-(\d{4}-\d{2})-\d{2}-\d{6}\.db\.gz")
JOURNALIERES, MENSUELLES = 30, 12
TEMPORAIRES = ("images", "brouillage")


# --- Copie de la base ----------------------------------------------------------------------------
def nom_copie(t=None):
    return time.strftime("carnet-%Y-%m-%d-%H%M%S.db.gz", time.localtime(t))


def copier(source, destination):
    """Copie compressée et cohérente de la base, même pendant que l'application écrit. Renvoie le nombre d'avions."""
    with tempfile.TemporaryDirectory() as d:
        db = sqlite3.connect(Path(d) / "copie.db", timeout=20, isolation_level=None)
        try:
            db.execute("ATTACH ? AS origine", (str(source),))
            db.execute("BEGIN")
            for nom, sql in db.execute("SELECT name, sql FROM origine.sqlite_master WHERE sql IS NOT NULL "
                                       "ORDER BY type='index'").fetchall():
                db.execute(sql)
                if nom not in TEMPORAIRES and sql.upper().startswith("CREATE TABLE"):
                    db.execute(f'INSERT INTO main."{nom}" SELECT * FROM origine."{nom}"')
            db.execute("COMMIT")
        finally:
            db.close()
        avions, _ = verifier(Path(d) / "copie.db")
        with open(Path(d) / "copie.db", "rb") as f, gzip.open(destination, "wb", 6) as g:
            shutil.copyfileobj(f, g)
    return avions


def verifier(base):
    """(nombre d'avions, date du dernier) ; une erreur si ce n'est pas une copie saine du carnet."""
    db = sqlite3.connect(base)
    try:
        if db.execute("PRAGMA integrity_check").fetchone()[0] != "ok":
            raise ValueError("la copie est abîmée")
        return db.execute("SELECT COUNT(*), MAX(derniere) FROM avions").fetchone()
    except sqlite3.Error as e:
        raise ValueError(f"ce n'est pas une copie du carnet ({e})") from None
    finally:
        db.close()


def remettre(copie, base):
    """Remplace la base par la copie (.db ou .db.gz). L'ancienne est gardée à côté, et son replay est repris."""
    base = Path(base)
    neuve = base.with_name("carnet-restauration.db")
    neuve.unlink(missing_ok=True)
    try:
        with open(copie, "rb") as f:
            compresse = f.read(2) == b"\x1f\x8b"
        with (gzip.open if compresse else open)(copie, "rb") as f, open(neuve, "wb") as g:
            try:
                shutil.copyfileobj(f, g)
            except (EOFError, zlib.error, gzip.BadGzipFile):
                raise ValueError("la copie est abîmée") from None
        verifier(neuve)
        if base.exists():
            try:
                db = sqlite3.connect(neuve, timeout=20)
                with db:
                    db.execute("ATTACH ? AS ancienne", (str(base),))
                    db.execute("INSERT OR IGNORE INTO images SELECT * FROM ancienne.images")
            except sqlite3.Error:
                pass  # base actuelle illisible : c'est peut-être pour cela qu'on restaure
            finally:
                db.close()
            ancienne = base.with_name(time.strftime("carnet-avant-restauration-%Y%m%d-%H%M%S.db"))
            # Le journal d'écriture suit sa base, sinon SQLite l'appliquerait à la nouvelle.
            for suffixe in ("-wal", "-shm", ""):
                if Path(f"{base}{suffixe}").exists():
                    os.replace(f"{base}{suffixe}", f"{ancienne}{suffixe}")
        droits = base.parent.stat()
        if os.getuid() == 0:
            os.chown(neuve, droits.st_uid, droits.st_gid)
        os.replace(neuve, base)
        return base
    finally:
        neuve.unlink(missing_ok=True)


def a_garder(noms):
    """Les 30 dernières copies, et la première de chaque mois pendant un an."""
    noms = sorted(n for n in noms if FICHIER.fullmatch(n))
    mois = {}
    for n in noms:
        mois.setdefault(FICHIER.fullmatch(n)[1], n)
    return set(noms[-JOURNALIERES:]) | set(sorted(mois.values())[-MENSUELLES:])


# --- Partage réseau ------------------------------------------------------------------------------
CAUSES = {
    "NT_STATUS_LOGON_FAILURE": "nom d'utilisateur ou mot de passe refusé",
    "NT_STATUS_ACCESS_DENIED": "accès refusé : le partage demande sans doute un mot de passe",
    "NT_STATUS_BAD_NETWORK_NAME": "ce partage n'existe pas",
    "NT_STATUS_DISK_FULL": "le disque est plein",
    "NT_STATUS_MEDIA_WRITE_PROTECTED": "le disque est en lecture seule",
    "NT_STATUS_HOST_UNREACHABLE": "l'adresse ne répond pas",
    "NT_STATUS_IO_TIMEOUT": "l'adresse ne répond pas",
    "NT_STATUS_CONNECTION_REFUSED": "le partage de fichiers n'est pas activé à cette adresse",
    "NT_STATUS_NOT_FOUND": "adresse introuvable",
    "NT_STATUS_UNSUCCESSFUL": "adresse introuvable",
    "NT_STATUS_CONNECTION_RESET": "connexion refusée : vérifie que SMBv2 est activé",
    "NT_STATUS_CONNECTION_DISCONNECTED": "connexion refusée : vérifie que SMBv2 est activé",
    "NT_STATUS_INVALID_NETWORK_RESPONSE": "connexion refusée : vérifie que SMBv2 est activé",
}


class Partage:
    def __init__(self, hote, partage, acces):
        self.hote, self.partage = hote, partage
        # Un fichier vide : partage ouvert, sans mot de passe.
        self._qui = ["-A", str(acces)] if Path(acces).stat().st_size else ["-U", "radar-adsb%"]

    def _smb(self, *args, cwd=None):
        try:
            r = subprocess.run(["smbclient", *self._qui, *args], cwd=cwd, stdin=subprocess.DEVNULL, timeout=600,
                               capture_output=True, text=True, errors="replace", env={**os.environ, "LC_ALL": "C.UTF-8"})
        except subprocess.TimeoutExpired:
            raise OSError("le partage ne répond plus") from None
        sortie = r.stdout + r.stderr
        erreur = re.search(r"NT_STATUS_(?!OK)\w+", sortie)
        if r.returncode or erreur:
            detail = erreur[0] if erreur else (sortie.strip().splitlines() or ["erreur inconnue"])[-1]
            raise OSError(CAUSES.get(detail, detail))
        return r.stdout

    def _dans(self, commande, cwd=None):
        return self._smb(f"//{self.hote}/{self.partage}", "-D", DOSSIER, "-c", commande, cwd=cwd)

    def partages(self):
        """Les partages de disques proposés par la machine."""
        lignes = (x.split("|") for x in self._smb("-g", "-L", f"//{self.hote}").splitlines())
        return [x[1] for x in lignes if x[0] == "Disk" and len(x) > 1 and not x[1].endswith("$")]

    def preparer(self):
        try:
            self._dans("ls")
        except OSError:
            self._smb(f"//{self.hote}/{self.partage}", "-c", f"mkdir {DOSSIER}")
            self._dans("ls")

    def lister(self):
        """{nom: taille} des copies présentes."""
        lignes = re.findall(r"^\s+(\S+)\s+[A-Z]*\s+(\d+)\s", self._dans("ls"), re.M)
        return {n: int(t) for n, t in lignes if FICHIER.fullmatch(n)}

    def envoyer(self, fichier):
        """Dépose le fichier, le relit pour le comparer, et ne lui donne son nom qu'ensuite."""
        fichier = Path(fichier)
        self._dans(f"put {fichier.name} envoi.partiel", fichier.parent)
        with tempfile.TemporaryDirectory() as d:
            self._dans("get envoi.partiel relu", d)
            if empreinte(Path(d) / "relu") != empreinte(fichier):
                raise OSError("la copie relue sur le disque est différente de l'original")
        self._dans(f"rename envoi.partiel {fichier.name}")

    def rapporter(self, nom, dossier):
        self._dans(f"get {nom}", dossier)
        return Path(dossier) / nom

    def effacer(self, nom):
        self._dans(f"del {nom}")


def empreinte(chemin):
    with open(chemin, "rb") as f:
        return hashlib.file_digest(f, "sha256").digest()


# --- État, affiché sur la page Station -----------------------------------------------------------
def lire_etat(dossier):
    """None tant que la sauvegarde n'a jamais été mise en route."""
    try:
        etat = json.loads((Path(dossier) / "sauvegarde.json").read_text(encoding="utf-8"))
        return etat if isinstance(etat, dict) else None
    except (OSError, ValueError):
        return None


def ecrire_etat(dossier, etat):
    chemin = Path(dossier) / "sauvegarde.json"
    provisoire = chemin.with_suffix(".tmp")
    provisoire.write_text(json.dumps(etat, ensure_ascii=False), encoding="utf-8")
    os.replace(provisoire, chemin)


def sauvegarder(base, partage, dossier):
    """Une sauvegarde complète. L'état garde la dernière réussite même quand l'essai échoue."""
    etat = {**(lire_etat(dossier) or {"reussie": None}), "essai": int(time.time()), "erreur": None}
    try:
        partage.preparer()
        with tempfile.TemporaryDirectory() as d:
            copie = Path(d) / nom_copie()
            avions = copier(base, copie)
            partage.envoyer(copie)
            etat.update(reussie=int(time.time()), octets=copie.stat().st_size, avions=avions)
        presentes = partage.lister()
        garder = a_garder(presentes)
        for nom in presentes.keys() - garder:
            partage.effacer(nom)
        etat["copies"] = len(garder)
    except Exception as e:
        etat["erreur"] = str(e) or type(e).__name__
        raise
    finally:
        ecrire_etat(dossier, etat)
    return etat


# --- Commandes -----------------------------------------------------------------------------------
def date(t):
    return time.strftime("%d/%m/%Y à %H:%M", time.localtime(t))


def taille(octets):
    return f"{octets / 1e6:.1f} Mo".replace(".", ",") if octets >= 1e6 else f"{max(1, round(octets / 1e3))} ko"


def montrer_etat(etat):
    if etat.get("reussie"):
        print(f"Dernière sauvegarde réussie : {date(etat['reussie'])}, {etat['avions']} avions, {taille(etat['octets'])}.")
    else:
        print("Aucune sauvegarde réussie pour l'instant.")
    if etat.get("erreur"):
        print(f"Le dernier essai, le {date(etat['essai'])}, a échoué : {etat['erreur']}.")


def demander(question):
    try:
        return input(question).strip()
    except EOFError:
        sys.exit("\nInterrompu. Rien n'a été modifié.")


def choisir(question, choix):
    for i, c in enumerate(choix, 1):
        print(f"  {i}. {c}")
    while True:
        r = demander(question)
        if r.isdigit() and 0 < int(r) <= len(choix):
            return int(r) - 1
        print(f"    Il faut un nombre entre 1 et {len(choix)}.")


def ecrire_acces(chemin, utilisateur, secret):
    """Écrit les identifiants sans qu'ils soient jamais lisibles par un autre compte."""
    Path(chemin).unlink(missing_ok=True)
    with os.fdopen(os.open(chemin, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600), "w", encoding="utf-8") as f:
        if utilisateur:
            f.write(f"username = {utilisateur}\npassword = {secret}\n")


def configurer(config):
    print("Le mot de passe saisi ici reste sur cette VM.\n")
    hote = demander("1/3 Adresse du partage [mafreebox.freebox.fr] : ") or "mafreebox.freebox.fr"
    if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9.-]*", hote):
        sys.exit("Il faut un nom ou une adresse IP, sans barre ni espace.")
    print("2/3 Accès au partage. S'il est ouvert, sans mot de passe, appuie seulement sur Entrée.")
    utilisateur = demander("    Nom d'utilisateur : ")
    secret = getpass.getpass("    Mot de passe (rien ne s'affiche) : ") if utilisateur else ""
    provisoire = ACCES.with_suffix(".essai")
    try:
        ecrire_acces(provisoire, utilisateur, secret)
        try:
            noms = Partage(hote, None, provisoire).partages()
        except OSError as e:
            sys.exit(f"\nConnexion impossible à {hote} : {e}.\nRien n'a été modifié. Corrige, puis relance la même commande.")
        if not noms:
            sys.exit(f"\n{hote} répond, mais ne propose aucun disque partagé avec cet accès. Rien n'a été modifié.")
        print("3/3 Disque où ranger les copies :")
        partage = noms[choisir("    Numéro : ", noms)]
        try:
            Partage(hote, partage, provisoire).preparer()
        except OSError as e:
            sys.exit(f"\nImpossible de créer le dossier {DOSSIER} sur « {partage} » : {e}.\nRien n'a été modifié.")
        os.replace(provisoire, ACCES)
    finally:
        provisoire.unlink(missing_ok=True)
    config["sauvegarde"] = {"hote": hote, "partage": partage}
    nouveau = CONFIG.with_suffix(".tmp")
    nouveau.write_text(json.dumps(config, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    nouveau.chmod(0o644)
    os.replace(nouveau, CONFIG)
    subprocess.run(["systemctl", "enable", "-q", "--now", "radar-sauvegarde.timer"], check=True)
    print(f"\nC'est réglé : une copie chaque nuit vers 4 h 30, dans le dossier {DOSSIER} du disque « {partage} ».")
    maintenant(config)


def maintenant(config):
    print("Première copie en cours..." if not lire_etat(config["dossier_donnees"]) else "Sauvegarde en cours...", flush=True)
    avant = time.time()
    # Un essai demandé à la main ne doit pas buter sur la limite d'essais automatiques.
    subprocess.run(["systemctl", "reset-failed", "radar-sauvegarde.service"], stderr=subprocess.DEVNULL)
    subprocess.run(["systemctl", "start", "radar-sauvegarde.service"], stderr=subprocess.DEVNULL)
    etat = lire_etat(config["dossier_donnees"])
    if not etat or etat["essai"] < int(avant):
        sys.exit("La sauvegarde n'a pas démarré. Regarde : sudo journalctl -u radar-sauvegarde -n 20 --no-pager")
    montrer_etat(etat)
    if etat["erreur"]:
        sys.exit(1)


def ouvrir(config, acces=ACCES):
    s = config.get("sauvegarde")
    if not s or not Path(acces).exists():
        sys.exit("La sauvegarde n'est pas encore réglée. Lance : sudo radar-sauvegarde configurer")
    return Partage(s["hote"], s["partage"], acces)


def restaurer(config, fichier=None):
    base = Path(config["dossier_donnees"]) / "carnet.db"
    with tempfile.TemporaryDirectory() as d:
        if not fichier:
            partage = ouvrir(config)
            noms = partage.lister()
            if not noms:
                sys.exit("Aucune copie sur le disque.")
            liste = sorted(noms, reverse=True)
            print("Copies disponibles, de la plus récente à la plus ancienne :")
            fichier = partage.rapporter(liste[choisir("Numéro de la copie à remettre : ",
                                                      [f"{n}  ({taille(noms[n])})" for n in liste])], d)
        # On ouvre d'abord la copie à part : rien ne bouge si elle est abîmée.
        avions, dernier = verifier(remettre(fichier, Path(d) / "essai.db"))
        print(f"Cette copie contient {avions} avions" + (f", le dernier vu le {date(dernier)}." if dernier else "."))
        if demander("Remplacer le carnet actuel par cette copie ? L'actuel sera gardé à côté. (oui/non) : ").lower() != "oui":
            sys.exit("Rien n'a été modifié.")
        subprocess.run(["systemctl", "stop", "radar-adsb"], check=True)
        try:
            remettre(fichier, base)
        finally:
            subprocess.run(["systemctl", "start", "radar-adsb"], check=True)
    print("C'est fait, l'application est relancée." + "".join(
        f"\nL'ancien carnet est gardé ici : {x}" for x in sorted(base.parent.glob("carnet-avant-restauration-*.db"))[-1:]))


def main():
    action = sys.argv[1] if len(sys.argv) > 1 else ""
    if action not in ("configurer", "maintenant", "etat", "restaurer", "executer"):
        sys.exit(__doc__.strip())
    os.environ.setdefault("TZ", "Europe/Paris")
    time.tzset()
    if action != "executer" and os.getuid() != 0:
        sys.exit("Il faut les droits administrateur : ajoute sudo devant la commande.")
    config = json.loads(CONFIG.read_text(encoding="utf-8"))
    donnees = config["dossier_donnees"]
    try:
        if action == "executer":   # lancé par systemd, sous le compte de l'application
            acces = Path(os.environ["CREDENTIALS_DIRECTORY"]) / "acces"
            montrer_etat(sauvegarder(Path(donnees) / "carnet.db", ouvrir(config, acces), donnees))
        elif action == "configurer":
            configurer(config)
        elif action == "maintenant":
            ouvrir(config)
            maintenant(config)
        elif action == "etat":
            partage = ouvrir(config)
            montrer_etat(lire_etat(donnees) or {})
            noms = partage.lister()
            print(f"{len(noms)} copies sur le disque." + "".join(f"\n  {n}  ({taille(noms[n])})" for n in sorted(noms, reverse=True)))
        else:
            restaurer(config, *sys.argv[2:3])
    except KeyboardInterrupt:
        sys.exit("\nInterrompu.")
    except (OSError, ValueError, sqlite3.Error) as e:
        sys.exit(f"Échec : {e}")


if __name__ == "__main__":
    main()
