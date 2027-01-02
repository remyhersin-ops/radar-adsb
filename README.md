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

À partir de la version 1.1, les mises à jour suivantes se font depuis la page **Station**, avec un code à 6 chiffres affiché à la fin de l'installation (`sudo radar-maj code` pour le revoir).
La page ne fait que déposer une demande. Une tâche root distincte (`radar-maj.service`) installe alors la dernière version de la branche `main` de ce dépôt, jamais une autre ni une plus ancienne, et remet la précédente en place si l'installation échoue. Cinq codes faux bloquent les essais pendant un quart d'heure. La recherche d'une nouvelle version ne se fait que lorsque la page Station est ouverte.

Au premier lancement, trois questions : l'adresse de `aircraft.json` sur le récepteur, le centre de la carte et le port de la page web.
Les réponses restent sur la machine, dans `/etc/radar-adsb/config.json`, et sont conservées lors des mises à jour.
La page est ouverte à tout le réseau local, sans mot de passe : ne l'expose pas sur Internet.

## Tableaux d'arrivées et de départs (facultatif)

Si ton Home Assistant utilise l'intégration FlightRadar24 et suit des aéroports, le radar peut afficher leurs tableaux. Sur la VM :

```
sudo radar-homeassistant configurer
```

La commande demande l'adresse de Home Assistant et un jeton d'accès longue durée, puis vérifie. Un jeton donne tous les droits de son compte : crée pour le radar un utilisateur sans droits d'administration.
Le jeton reste dans `/etc/radar-adsb/homeassistant.json`, lisible par root et par l'application seulement. Le radar lit l'état des capteurs toutes les 2 minutes et ne demande rien à Flightradar24.
Une marque verte signale les vols captés par l'antenne. À l'aéroport surveillé, les atterrissages et décollages captés mais absents du tableau s'y ajoutent en violet pendant 3 heures. Un vol que Home Assistant retire vers son heure reste lui aussi 3 heures : « en cours », puis « Décollé » ou « Atterri » quand l'antenne le voit, ou « non confirmé » après une demi-heure sans nouvelle. « Revoir les 2 derniers jours » montre les vols terminés, annulés compris ; les vols annoncés n'y figurent qu'à partir du premier relevé de Home Assistant.
Avec le même accès, le radar reconnaît aussi ces capteurs, sans autre réglage. Ce qui manque ne s'affiche pas :

| Intégration | Dans le radar |
|---|---|
| Météo-France | vigilance du département et pluie dans l'heure |
| AstroWeather | nuages bas, moyens et élevés, pour « À l'œil nu » |
| [Satellite Spotter](https://github.com/kedube/ha-satellite-spotter) | prochains passages visibles de l'ISS et des satellites |
| [Blitzortung](https://github.com/mrk-its/homeassistant-blitzortung) | calque des éclairs, lu seulement quand il est affiché. Usage privé, pas un service d'alerte |

La ponctualité est comptée par le radar à partir des tableaux, et gardée 120 jours. Une nouvelle intégration est trouvée en 6 heures au plus, ou tout de suite après `sudo systemctl restart radar-adsb`.

`sudo radar-homeassistant etat` montre les aéroports trouvés, `supprimer` oublie l'accès.

## Ce que montrent les pages

- **Carte** : l'avion choisi laisse la trace de sa dernière heure, avec son profil vertical. Sous 5 000 ft et à moins de 150 km, l'altitude est corrigée avec la pression de l'aéroport ; au-dessus, elle est donnée en niveau de vol.
- **Monde** : la carte couvre le monde entier, sans service extérieur. En zoomant, les aéroports puis leurs pistes apparaissent, avec leurs numéros. En dézoomant ou en s’éloignant de chez soi, tous les avions du flux agrégé s’affichent, sans tenir compte de la portée choisie.
- **Militaires** : le menu Avions de la carte et du replay peut n'afficher que les avions signalés militaires par tar1090-db ou plane-alert-db. Un avion absent de ces listes n'apparaît pas.
- **Recherche** : par vol, type, compagnie ou immatriculation, parmi tous les avions en vol reçus. Le même champ filtre la carte. Les menus Modèle et Compagnie suivent le trafic affiché.
- **Calques** (bouton sous les autres, à droite de la carte) :
  - *Pluie* : la dernière image de RainViewer, chargée par le navigateur. Usage personnel, zoom 7 au plus (agrandi ensuite).
  - *Couloirs* : les avions de l'antenne, comptés par cases de 2 km et trois étages d'altitude, sur 3 mois. Au premier démarrage, ils partent du replay.
  - *Espaces aériens* : CTR, TMA et zones interdites, réglementées ou dangereuses de métropole, d'après les données du Service de l'Information Aéronautique (Licence Ouverte). Fichier embarqué, simplifié à une centaine de mètres près et daté dans la légende ; il se refait avec `outils/fabriquer_espaces.py`. Deux menus choisissent le type et la tranche d'altitude. La fiche de l'avion cite les zones où il vole ; une limite comptée depuis le sol n'y est retenue que si elle est certaine. Non destiné à la navigation.
  - *Brouillage GPS* : comme [gpsjam.org](https://gpsjam.org/faq/), la part des avions dont la précision annoncée (NACp) est sous 7, par hexagone et sur 24 heures, à partir de 2 %. Un avion est retiré par tranche de 3 heures pour éviter les fausses zones.
  - *Portée* : le plus loin capté sur 30 jours, et le possible selon le relief (rayon radio de 4/3 de la Terre), vers 10 000, 20 000 et 35 000 ft. Le calcul se fait sur la machine : seules des dalles d'altitude de 100 km de côté sont téléchargées, une fois. La hauteur de l'antenne se règle dans la page Station (10 m par défaut).
- **D'une page à l'autre** : la fiche ouverte depuis le Carnet, le Journal ou un tableau des vols a un bouton « Voir sur la carte » tant que l'avion est reçu.
- **Favoris** : avions et compagnies choisis depuis une fiche. La liste est commune à tous les appareils.
- **Journal** : militaires, rares, favoris et vols inhabituels captés par l'antenne, codes d'urgence de toutes les sources. Inhabituel : deux tours dans le même sens en 20 minutes, ou cinq lignes parallèles, au-dessus de 1 500 ft et hors planeurs. Sans notification.
- **Instruments** : vitesse, altitude, cap, modes du pilote automatique et valeurs choisies à bord, avec leur tendance à 10 secondes. « Cockpit plein écran » y ajoute un écran de navigation : trace, vent et avions proches. La présentation suit l'avion (Airbus, Boeing ou cadrans ronds) ou se choisit. Ce que l'avion n'émet pas reste vide.
- **Approche** : près de l'aéroport suivi, l'écart avec l'axe de piste et le plan de descente à 3° est calculé d'après la position et l'altitude. C'est une estimation, pas l'ILS de l'avion.
- **Page d'un aéroport** : en touchant son nom sur la carte ou dans un trajet. Heure locale, météo (METAR et TAF) et avions au sol, en montée ou en descente à moins de 40 km, d'après les sources reçues. Les horaires publiés s'ouvrent sur Flightradar24.
- **Santé de l'antenne** (page Station) : messages par seconde, force moyenne du signal et coupures d'au moins une minute. L'alerte de baisse compare les messages reçus par avion entendu, hier et les jours d'avant : elle ne dépend pas du trafic.
- **Statistiques** (dans le Carnet) : avions par heure, jour de la semaine et mois, part des compagnies et des modèles sur 30 jours.
- **Carnet** : les jours de passage de chaque avion, conservés sans limite, et un bilan par mois.
- **Aéroport** : une approche suivie d'une remontée dans les 4 minutes est une remise de gaz, ou un toucher si l'avion a été vu au sol. La part de chaque piste et ses changements portent sur 30 jours.

## Autour de moi

Les distances, les cercles et la portée partent de la maison, ou de la position de l'appareil. Cette position ne quitte pas le navigateur.
iOS ne la donne qu'à une page https : l'installateur prépare donc une deuxième adresse, `https://IP:8443`, à côté de l'adresse http.
Son certificat est signé par une autorité créée sur la machine, à installer une fois sur chaque appareil (page Station). La clé de cette autorité est détruite aussitôt : elle ne peut servir pour aucun autre site.
Cinq certificats sont préparés d'avance, soit plus de dix ans. Si l'adresse IP de la machine change, l'installateur en refait, à installer à nouveau.
`"https_port": null` dans la configuration désactive cette adresse.

## Sauvegarder

`sudo radar-sauvegarde configurer` demande un partage réseau SMB (le disque d'une Freebox par exemple) et y dépose une copie du carnet chaque nuit.
Chaque copie est relue et comparée avant d'être validée. Les 30 dernières sont gardées, plus une par mois pendant un an.
Le mot de passe reste sur la machine, dans un fichier lisible par root seul. Le replay (7 jours) n'est pas sauvegardé.

- `sudo radar-sauvegarde maintenant` sauvegarde tout de suite, `sudo radar-sauvegarde etat` montre les copies.
- `sudo radar-sauvegarde restaurer` remet une copie en place, et garde l'ancien carnet à côté.

La page Station affiche la dernière sauvegarde réussie et permet d'en télécharger une copie.

## Développer

- `python3 -m unittest discover -s tests` lance les tests.
- `python3 outils/fabriquer_fond.py DOSSIER` refait la carte du monde et la liste des pistes depuis Natural Earth et OurAirports.
- `python3 outils/fabriquer_aeroports.py DOSSIER` refait la liste des aéroports et de leurs fuseaux horaires (module `timezonefinder` nécessaire).
- À chaque évolution, ajoute une entrée en tête de `web/versions.json` (numéro, date, nouveautés) : la page Station et l'installateur l'affichent. 1.1, 1.2… pour une nouveauté, 1.0.1 pour une correction seule.
- `bash paquet.sh installer-radar-adsb.sh` refabrique l'installateur à partir des sources.

## Données

Décodeur : readsb. Types d'avions et compagnies : tar1090-db. Avions rares : [plane-alert-db](https://github.com/sdr-enthusiasts/plane-alert-db) (licence ODbL 1.0). Photos : Planespotters.net. Trajets : [adsbdb](https://www.adsbdb.com), puis [hexdb](https://hexdb.io) (usage personnel), puis adsb.im, interrogés à la demande et gardés en mémoire seulement. Météo : MET Norway. Aéroports : OurAirports, fuseaux horaires d'après les contours d'OpenStreetMap (ODbL). Silhouettes et cocardes : dessins originaux de ce dépôt, calculés depuis les dimensions des appareils. Fond de carte : Natural Earth. Aéroports et pistes : [OurAirports](https://ourairports.com/data/) (domaine public). Pluie : [RainViewer](https://www.rainviewer.com). Relief : [Terrain Tiles](https://registry.opendata.aws/terrain-tiles/) (Mapzen). Carte : Leaflet.
