#!/usr/bin/env python3
"""Prépare la configuration.

configurer.py creer CONFIG        pose trois questions, vérifie le Pi, écrit la configuration
configurer.py completer CONFIG    ajoute les réglages manquants après une mise à jour
configurer.py env CONFIG          affiche les réglages du décodeur (readsb.env)
configurer.py port CONFIG         affiche le port de la page web
"""
import json
import re
import sys
from pathlib import Path

import serveur



def adresse_pi(saisie):
    """L'adresse nettoyée, ou None si ce n'est pas celle d'un aircraft.json."""
    saisie = saisie.strip().strip("<>\"'“”« »")
    return saisie if re.fullmatch(r"https?://[^\s/]+/\S*aircraft\.json", saisie) else None


def lire_centre(saisie):
    """[latitude, longitude], avec un point ou une virgule décimale ; None si c'est ambigu."""
    nombres = re.findall(r"[-−]?\d+(?:[.,]\d+)?", saisie)
    if len(nombres) != 2:
        return None
    lat, lon = (float(n.replace(",", ".").replace("−", "-")) for n in nombres)
    return [lat, lon] if abs(lat) <= 90 and abs(lon) <= 180 else None


if __name__ != "__main__":
    action = None
else:
    action, chemin = sys.argv[1], Path(sys.argv[2])

if action == "port":
    print(serveur.lire_config(chemin)["ecoute_port"])

elif action == "env":
    config = serveur.lire_config(chemin)
    beast = (config.get("source_agregee") or {}).get("beast") or ""
    centre = config["carte"].get("centre")
    if not re.fullmatch(r"[A-Za-z0-9.-]+:\d{1,5}", beast) or not centre:
        sys.exit("Flux agrégé : il faut « beast » (hôte:port) et « carte.centre » dans la configuration.")
    print(f"BEAST={beast.replace(':', ',')},beast_in\nLAT={float(centre[0])}\nLON={float(centre[1])}")

elif action == "completer":
    # Mise à jour : ajoute les réglages apparus depuis, sans toucher aux réglages existants.
    config = json.loads(chemin.read_text(encoding="utf-8"))
    modele = json.loads((serveur.RACINE / "config.exemple.json").read_text(encoding="utf-8"))
    chemin.write_text(json.dumps({**modele, **config}, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")

elif action == "creer":
    config = json.loads((serveur.RACINE / "config.exemple.json").read_text(encoding="utf-8"))
    terminal = open("/dev/tty", encoding="utf-8", errors="replace")

    def demander(question):
        print(question, end="", flush=True)
        ligne = terminal.readline()
        if not ligne:
            sys.exit("\nInstallation interrompue. Rien n'a été enregistré.")
        return ligne.strip()

    essayee = None
    while True:
        url = adresse_pi(demander("1/3 Adresse de aircraft.json sur le Pi (http://IP:PORT/chemin/aircraft.json) : "))
        if not url:
            print("    Il faut une adresse complète, qui commence par http:// et finit par aircraft.json.")
            continue
        try:
            source = serveur.SourceHTTP("locale", url, 2)
            source.relever()
            print(f"    Pi joint : {len(source.lire()[1])} avions reçus.")
            break
        except Exception as e:
            print(f"    Le Pi ne répond pas à cette adresse : {e}")
            if url == essayee:
                print("    Adresse gardée, l'application réessaiera toute seule.")
                break
            print("    Corrige-la, ou saisis la même une deuxième fois pour la garder.")
            essayee = url
    while True:
        centre = lire_centre(demander("2/3 Centre de la carte, latitude puis longitude (exemple : 48.85 2.35) : "))
        if centre:
            break
        print("    Il faut deux nombres, par exemple : 48.85 2.35")
    while True:
        port = demander("3/3 Port de la page web sur cette VM [8080] : ") or "8080"
        if port.isdigit() and 0 < int(port) < 65536:
            break
        print("    Il faut un nombre entre 1 et 65535.")
    config["source_locale"]["url"] = url
    config["carte"]["centre"] = centre
    # 0.0.0.0 : tout le réseau local en IPv4, et rien en IPv6 (public sur une Freebox).
    config["ecoute_adresse"], config["ecoute_port"] = "0.0.0.0", int(port)
    chemin.parent.mkdir(parents=True, exist_ok=True)
    chemin.write_text(json.dumps(config, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    chemin.chmod(0o644)
