#!/bin/bash
# Installe ou met à jour Radar ADS-B sur Debian (ARM64 ou autre). À lancer avec sudo.
set -euo pipefail
cd "$(dirname "$0")"
[ "$(id -u)" = 0 ] || { echo "Il faut les droits administrateur : ajoute sudo devant la commande."; exit 1; }

READSB=a20dff7f031edd18586d47d5995aeb13865e5b87   # version testée avec l'application
DEST=/opt/radar-adsb
CONFIG=/etc/radar-adsb/config.json
export DEBIAN_FRONTEND=noninteractive

echo "== 1/4 Paquets nécessaires"
apt-get update -qq
apt-get install -o DPkg::Lock::Timeout=300 -y -qq --no-install-recommends python3 openssl git ca-certificates curl tzdata smbclient \
  gcc make libc6-dev pkg-config libzstd-dev zlib1g-dev libncurses-dev >/dev/null

echo "== 2/4 Configuration"
if [ -f "$CONFIG" ]; then
  echo "Configuration existante conservée : $CONFIG"
  python3 configurer.py completer "$CONFIG"
else
  python3 configurer.py creer "$CONFIG"
fi
python3 configurer.py env "$CONFIG" > /etc/radar-adsb/readsb.env

echo "== 3/4 Décodeur du flux agrégé (quelques minutes la première fois)"
install -d "$DEST"
if [ "$(cat "$DEST/readsb.version" 2>/dev/null)" != "$READSB" ]; then
  SRC=$(mktemp -d)
  trap 'rm -rf "$SRC"' EXIT
  git -C "$SRC" init -q
  git -C "$SRC" fetch -q --depth 1 https://github.com/wiedehopf/readsb.git "$READSB"
  git -C "$SRC" checkout -q FETCH_HEAD
  make -C "$SRC" -j2 readsb >"$SRC/journal" 2>&1 || { tail -20 "$SRC/journal"; echo "La compilation a échoué."; exit 1; }
  install -m 755 "$SRC/readsb" "$DEST/readsb.new"
  mv "$DEST/readsb.new" "$DEST/readsb"
  echo "$READSB" > "$DEST/readsb.version"
fi
if curl -fsSL -o "$DEST/aircraft.new" https://raw.githubusercontent.com/wiedehopf/tar1090-db/csv/aircraft.csv.gz; then
  mv "$DEST/aircraft.new" "$DEST/aircraft.csv.gz"
elif [ ! -f "$DEST/aircraft.csv.gz" ]; then
  echo "La base des types d'avions n'a pas pu être téléchargée. Relance l'installation."; exit 1
fi
gzip -dc "$DEST/aircraft.csv.gz" > "$DEST/aircraft.csv.new"
mv "$DEST/aircraft.csv.new" "$DEST/aircraft.csv"
if curl -fsSL -o "$DEST/operators.new" https://raw.githubusercontent.com/wiedehopf/tar1090-db/master/db/operators.js; then
  mv "$DEST/operators.new" "$DEST/operators.js"
else
  echo "Noms des compagnies non téléchargés : la fiche s'affichera sans eux."
fi
if curl -fsSL -o "$DEST/rares.new" https://raw.githubusercontent.com/sdr-enthusiasts/plane-alert-db/main/plane-alert-db.csv; then
  mv "$DEST/rares.new" "$DEST/rares.csv"
else
  echo "Liste des avions rares non téléchargée : le journal notera les militaires et les urgences."
fi

echo "== 4/4 Application et démarrage automatique"
id radar-adsb >/dev/null 2>&1 || useradd --system --no-create-home --shell /usr/sbin/nologin radar-adsb
rm -rf "$DEST/web"
cp -r serveur.py aeroports.py aeroports.csv.gz carnet.py calques.py relief.py recompter.py sauvegarde.py certificat.py maj.py tableaux.py maison.py ponctualite.py croisements.py web "$DEST/"
chmod -R u=rwX,go=rX "$DEST"
chmod 755 "$DEST/readsb" "$DEST/sauvegarde.py" "$DEST/maj.py" "$DEST/tableaux.py"
ln -sf "$DEST/sauvegarde.py" /usr/local/bin/radar-sauvegarde
ln -sf "$DEST/maj.py" /usr/local/bin/radar-maj
ln -sf "$DEST/tableaux.py" /usr/local/bin/radar-homeassistant
python3 maj.py preparer radar-adsb
# La première adresse de la VM sur le réseau : le certificat n'est valable que pour elle.
IP=$(hostname -I | cut -d' ' -f1)
python3 certificat.py /etc/radar-adsb/certificat "$IP" radar-adsb ||
  echo "Adresse sécurisée non préparée : la position du téléphone ne sera pas disponible, le reste marche."
install -m 644 radar-adsb.service radar-readsb.service radar-sauvegarde.service radar-sauvegarde.timer radar-maj.service radar-maj.path /etc/systemd/system/
systemctl daemon-reload
systemctl enable -q radar-readsb radar-adsb radar-maj.path
systemctl restart radar-readsb radar-adsb
systemctl try-restart radar-sauvegarde.timer
systemctl start radar-maj.path

PORT=$(python3 configurer.py port "$CONFIG")
echo "Vérification des sources (jusqu'à une minute)..."
python3 - "$PORT" <<'PY'
import json, sys, time, urllib.request
ouvrir = urllib.request.build_opener(urllib.request.ProxyHandler({})).open
sources, erreur, fin = None, None, time.monotonic() + 75
while time.monotonic() < fin:
    time.sleep(3)
    try:
        sources = json.load(ouvrir(f"http://127.0.0.1:{sys.argv[1]}/api/station", timeout=5))["sources"]
        if all(s["etat"] == "connectee" and s["avions"] for s in sources):
            break
    except Exception as e:
        erreur = e
if sources is None:
    sys.exit(f"L'application ne répond pas : {erreur}\nRegarde le journal : sudo journalctl -u radar-adsb -n 30")
for s in sources:
    bon = s["etat"] == "connectee"
    print(f"  {s['nom']} : {'OK' if bon else 'PAS ENCORE CONNECTÉE'}, {s['avions']} avions" + (f" ({s['erreur']})" if s["erreur"] else ""))
if any(s["etat"] != "connectee" for s in sources):
    print("Copie ces lignes dans la discussion, avec le résultat de :\n  sudo journalctl -u radar-readsb -u radar-adsb -n 30 --no-pager")
PY
echo
VERSION=$(python3 -c 'import json, sys; print(json.load(open(sys.argv[1], encoding="utf-8"))[0]["version"])' "$DEST/web/versions.json")
echo "Terminé. Version $VERSION installée. Ouvre sur ton téléphone ou ton PC : http://$IP:$PORT"
SURE=$(python3 - "$PORT" <<'PY'
import json, sys, urllib.request
ouvrir = urllib.request.build_opener(urllib.request.ProxyHandler({})).open
print(json.load(ouvrir(f"http://127.0.0.1:{sys.argv[1]}/api/config", timeout=5)).get("adresse_sure") or "")
PY
) || SURE=
[ -z "$SURE" ] || echo "Adresse sécurisée, pour utiliser la position du téléphone : $SURE (certificat à installer d'abord, voir la page Station)"
echo "Prochaines mises à jour : page Station, avec le code $(cat /etc/radar-adsb/code-maj) (pour le revoir : sudo radar-maj code)"
[ -f /etc/radar-adsb/sauvegarde.acces ] || echo "Pour sauvegarder le carnet chaque nuit : sudo radar-sauvegarde configurer"
[ -f /etc/radar-adsb/homeassistant.json ] || echo "Pour afficher les tableaux d'arrivées et de départs de ton Home Assistant : sudo radar-homeassistant configurer"
