#!/bin/bash
# Fabrique l'installateur en un seul fichier : paquet.sh SORTIE
set -euo pipefail
cd "$(dirname "$0")"
{
  cat <<'T'
#!/bin/bash
# Radar ADS-B : installateur en un seul fichier. Usage : sudo bash installer-radar-adsb.sh
set -euo pipefail
D=$(mktemp -d); trap 'rm -rf "$D"' EXIT
sed '1,/^__ARCHIVE__$/d' "$0" | base64 -d | tar xz -C "$D"
bash "$D/installer.sh"
exit
__ARCHIVE__
T
  tar cz --owner=0 --group=0 --exclude=__pycache__ serveur.py aeroports.py aeroports.csv.gz carnet.py calques.py relief.py recompter.py sauvegarde.py certificat.py maj.py tableaux.py maison.py ponctualite.py croisements.py configurer.py config.exemple.json installer.sh \
    radar-adsb.service radar-readsb.service \
    radar-sauvegarde.service radar-sauvegarde.timer radar-maj.service radar-maj.path web | base64
} > "$1"
