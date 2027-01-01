#!/usr/bin/env python3
"""Prépare l'adresse sécurisée (https) : certificat.py DOSSIER IP [GROUPE]

Une autorité propre à cette machine signe d'avance les certificats du serveur, puis sa clé est détruite :
personne, même avec un accès à la VM, ne peut s'en servir pour imiter un autre site.
Apple refuse un certificat de plus de 825 jours, d'où plusieurs certificats qui se suivent.
"""
import ipaddress
import os
import shutil
import subprocess
import sys
import tempfile
import time
from pathlib import Path

JOUR = 86400
DUREE_J, PAS_J, NOMBRE = 820, 790, 5

CONF = """[ca]
default_ca=radar
[radar]
database={d}/index
serial={d}/serie
new_certs_dir={d}
default_md=sha256
policy=libre
unique_subject=no
[libre]
commonName=supplied
[req]
distinguished_name=nom
prompt=no
[nom]
CN=Radar ADS-B {ip}
[racine]
basicConstraints=critical,CA:TRUE,pathlen:0
keyUsage=critical,keyCertSign,cRLSign
subjectKeyIdentifier=hash
[feuille]
basicConstraints=critical,CA:FALSE
keyUsage=critical,digitalSignature
extendedKeyUsage=serverAuth
subjectAltName=IP:{ip}
subjectKeyIdentifier=hash
authorityKeyIdentifier=keyid
"""


def openssl(*args):
    r = subprocess.run(["openssl", *map(str, args)], capture_output=True, text=True)
    if r.returncode:
        raise RuntimeError(r.stderr.strip() or "openssl a échoué")


def actuel(dossier, maintenant=None):
    """Le certificat en cours de validité : le dernier dont le début est passé."""
    maintenant = time.time() if maintenant is None else maintenant
    debuts = sorted(int(f.stem.split("-")[1]) for f in Path(dossier).glob("serveur-*.crt"))
    passes = [d for d in debuts if d <= maintenant]
    return Path(dossier) / f"serveur-{passes[-1]}.crt" if passes else None


def adresse(dossier):
    try:
        return (Path(dossier) / "adresse").read_text().strip()
    except OSError:
        return None


def date(t):
    return time.strftime("%Y%m%d%H%M%SZ", time.gmtime(t))


def creer(dossier, ip, maintenant=None):
    dossier = Path(dossier)
    debut = int(time.time() if maintenant is None else maintenant) - JOUR
    nouveau = dossier.with_name(dossier.name + ".nouveau")
    shutil.rmtree(nouveau, ignore_errors=True)
    nouveau.mkdir(mode=0o750, parents=True)
    # /run est en mémoire vive : la clé de l'autorité ne touche jamais le disque.
    with tempfile.TemporaryDirectory(dir="/run" if os.access("/run", os.W_OK) else None) as d:
        d = Path(d)
        conf, cle = d / "conf", nouveau / "serveur.key"
        conf.write_text(CONF.format(d=d, ip=ip))
        (d / "index").touch()
        (d / "serie").write_text("01" + os.urandom(8).hex() + "\n")
        for c in (d / "racine.key", cle):
            openssl("genpkey", "-algorithm", "EC", "-pkeyopt", "ec_paramgen_curve:P-256", "-out", c)
        for c, sortie in ((d / "racine.key", "racine.csr"), (cle, "serveur.csr")):
            openssl("req", "-new", "-config", conf, "-key", c, "-out", d / sortie)
        fin = debut + (PAS_J * (NOMBRE - 1) + DUREE_J) * JOUR
        commun = ("ca", "-batch", "-notext", "-config", conf, "-keyfile", d / "racine.key")
        openssl(*commun, "-selfsign", "-extensions", "racine", "-in", d / "racine.csr", "-out", d / "racine.pem",
                "-startdate", date(debut), "-enddate", date(fin))
        for i in range(NOMBRE):
            t = debut + i * PAS_J * JOUR
            openssl(*commun, "-cert", d / "racine.pem", "-extensions", "feuille", "-subj", f"/CN={ip}", "-in", d / "serveur.csr",
                    "-out", nouveau / f"serveur-{t}.crt", "-startdate", date(t), "-enddate", date(t + DUREE_J * JOUR))
        openssl("x509", "-in", d / "racine.pem", "-outform", "DER", "-out", nouveau / "racine.cer")
    (nouveau / "adresse").write_text(ip + "\n")
    shutil.rmtree(dossier, ignore_errors=True)
    nouveau.rename(dossier)


def main():
    dossier, ip = Path(sys.argv[1]), str(ipaddress.IPv4Address(sys.argv[2]))
    if adresse(dossier) != ip or not actuel(dossier):
        ancien = adresse(dossier)
        creer(dossier, ip)
        print(f"Certificat créé pour {ip}." + (" Il faut l'installer à nouveau sur tes appareils." if ancien else ""))
    if len(sys.argv) > 3:
        for f in (dossier, *dossier.iterdir()):
            shutil.chown(f, "root", sys.argv[3])
            f.chmod(0o750 if f.is_dir() else 0o640)


if __name__ == "__main__":
    main()
