# Radar ADS-B

Carte en direct des avions reçus par une antenne ADS-B, à installer sur une petite machine Debian (ARM64 ou x86-64, 1 Go de mémoire).
L'application lit le `aircraft.json` d'un récepteur readsb ou tar1090, et peut y ajouter un flux agrégé au format Beast.

Carte et fiche avec photo, replay, carnet de spotter, records, arrivées et départs d'un aéroport, journal des avions rares, des militaires et des codes d'urgence.

## Installer ou mettre à jour

```
sudo apt-get update && sudo apt-get install -y curl
curl -fsSLO https://raw.githubusercontent.com/remyhersin-ops/radar-adsb/main/installer-radar-adsb.sh
sudo bash installer-radar-adsb.sh
```

Au premier lancement, trois questions : l'adresse de `aircraft.json` sur le récepteur, le centre de la carte et le port de la page web.
Les réponses restent sur la machine, dans `/etc/radar-adsb/config.json`, et sont conservées lors des mises à jour.
La page est ouverte à tout le réseau local, sans mot de passe : ne l'expose pas sur Internet.

## Développer

- `python3 -m unittest discover -s tests` lance les tests.
- `bash paquet.sh installer-radar-adsb.sh` refabrique l'installateur à partir des sources.

## Données

Décodeur : readsb. Types d'avions et compagnies : tar1090-db. Avions rares : [plane-alert-db](https://github.com/sdr-enthusiasts/plane-alert-db) (licence ODbL 1.0). Photos : Planespotters.net. Trajets : adsb.im. Météo : MET Norway. Silhouettes et cocardes : dessins originaux de ce dépôt, calculés depuis les dimensions des appareils. Fond de carte : Natural Earth. Carte : Leaflet.
