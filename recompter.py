#!/usr/bin/env python3
"""Recompte les passages du carnet d'après le replay enregistré. À lancer à la main, jamais automatique.

recompter.py BASE               montre ce qui changerait, sans rien modifier
recompter.py BASE --appliquer   sauvegarde la base à côté, puis corrige

Avant la version du 1er janvier 2027, chaque redémarrage comptait un passage de plus pour les avions en vue.
Seuls les avions dont toute l'histoire est dans le replay sont corrigés, et un compte ne peut que baisser.
"""
import json
import sqlite3
import sys
import time
import zlib
from pathlib import Path

from carnet import PASSAGE_S


def recompter(db):
    """[(code hex, passages enregistrés, passages recomptés)] pour les avions comptés en trop."""
    debut, vus = None, {}
    for t, image in db.execute("SELECT t, d FROM images ORDER BY t"):
        debut = t if debut is None else debut
        for code in {a[0] for a in json.loads(zlib.decompress(image))}:
            dernier, n = vus.get(code, (None, 0))
            vus[code] = (t, n + 1 if dernier is None or t - dernier > PASSAGE_S else n)
    if debut is None:
        return []
    return [(code, n, vus[code][1]) for code, n in db.execute(
        "SELECT hex, passages FROM avions WHERE premiere >= ?", (debut,)) if code in vus and vus[code][1] < n]


def main():
    chemin, appliquer = Path(sys.argv[1]), "--appliquer" in sys.argv[2:]
    if not chemin.is_file():
        sys.exit(f"Base introuvable : {chemin}")
    db = sqlite3.connect(chemin, timeout=20, isolation_level=None)
    if appliquer:
        copie = chemin.with_name(f"carnet-avant-recomptage-{time.strftime('%Y%m%d-%H%M%S')}.db")
        with sqlite3.connect(copie) as sauvegarde:
            db.backup(sauvegarde)
        sauvegarde.close()
        db.execute("BEGIN IMMEDIATE")  # l'application peut continuer à tourner
    trop = recompter(db)
    print(f"{len(trop)} avions comptés en trop, {sum(a - b for _, a, b in trop)} passages à retirer.")
    if appliquer:
        db.executemany("UPDATE avions SET passages=? WHERE hex=?", [(n, code) for code, _, n in trop])
        db.execute("COMMIT")
        print(f"Corrigé. Sauvegarde : {copie}")
    else:
        print("Rien n'a été modifié. Ajoute --appliquer pour corriger.")
    db.close()


if __name__ == "__main__":
    main()
