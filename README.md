# Epidemic Mobility Intelligence Platform (EMIP)

Plateforme d'analyse de la mobilité humaine, de la connectivité spatiale et de la
surveillance épidémiologique pour huit provinces de la RDC.

- Cahier des charges complet : `documentation/cahier_des_charges.md`
- Architecture technique et état d'avancement : `documentation/architecture.md`
- Méthodes de calcul : `documentation/methodology.md`

Ces deux derniers documents citent des résultats : ils restent sur l'ordinateur de travail et ne sont pas dans le dépôt GitHub.
Le dépôt ne contient que le code : aucune donnée (voir « Dépôt GitHub » plus bas).

## État

Étape 1 en cours (fondations géographiques et base de données). Les étapes
suivantes ne commencent qu'une fois la précédente testée.

## Mise en route

Depuis la racine du projet, dans l'environnement Python du projet :

```
pip install -r requirements.txt
python scripts/check_environment.py            # diagnostic (ne modifie rien)
python -m src.ingestion.download_sources       # téléchargement des données ouvertes
python -m src.ingestion.geographic_import      # import normalisé et contrôles (étape 1)
python -m src.spatial.population_analysis      # population par aire, zone et village
python -m src.epidemiology.alerts_import       # alertes et cas par aire, prise en charge par zone
python -m src.mobility.observed_flows          # matrices Flowminder -> flux départ-arrivée
python -m src.network.road_network             # graphe routier, villages situés sur le réseau (étape 2)
python -m src.network.edge_weights             # temps de parcours (raster de friction) et population rattachée par tronçon
python -m src.mobility.flow_assignment         # flux de mobilité par tronçon et itinéraires par paire de zones (matrice de référence portée sur le réseau, 15 à 20 min)
python -m src.network.zone_distances           # distance et temps par la route entre toutes les zones de santé, avec ou sans flux publié (SciPy ; environ 15 min)
python -m src.network.hub_detection            # centralité des zones de santé dans le graphe des flux publiés (quelques secondes)
python -m src.surveillance.control_points      # points d'entrée et de contrôle : registre, activité, alertes (comptes seulement)
python -m src.surveillance.service_location    # emplacements proposés pour des points de contrôle, d'après les flux portés sur le réseau
python -m src.epidemiology.risk_index          # indices de risque par zone : local, importation, diffusion, combiné (quelques secondes ; après un nouvel import des alertes)
python -m src.surveillance.risk_siting         # emplacements de points de contrôle pesés par la criticité épidémiologique (après risk_index ; quelques secondes)
python -m src.spatial.population_by_sex        # population par sexe (après le téléchargement des mailles « hommes » et « femmes »)
python -m pytest -q                            # tests
```

Le téléchargement est reprenable : relancer la commande ne récupère que ce qui
manque. Il écrit `data/raw/manifest.json` (provenance de chaque fichier) et
`data/raw/inventory.json` (couches, colonnes, effectifs).

## Données à déposer par l'utilisateur

| Dossier | Contenu |
|---|---|
| `data/raw/mobility/` | Données Flowminder (matrices OD, observations) |
| `data/raw/epidemiological/` | Linelists ou fichiers agrégés (CSV, Excel) |
| `data/raw/geographic/surveillance/` | Points de contrôle et services existants |

## Dépôt GitHub : la version sans données

```
python scripts/preparer_depot.py            # écrit le dossier « EPIMIP », à côté du dossier du projet
python scripts/preparer_depot.py --liste    # montre ce qui partirait, sans rien écrire
python scripts/preparer_depot.py --sortie CHEMIN   # écrit dans un autre dossier, par exemple un clone du dépôt
```

La commande copie uniquement le code (liste blanche) : `README.md`, `requirements.txt`, `.gitignore`, `.env.example`,
`Ouvrir EMIP.command`, la page (`app/index.html`, `app/emip.js`, `app/emip.css`, `app/lib/d3.min.js`), `config/`, `src/`,
`scripts/`, `tests/`, le cahier des charges et les notices des dossiers vides. Restent sur l'ordinateur : tout `data/`
(liste linéaire, liste des alertes, classeurs, rasters, résultats), `app/data/` (comptes préparés pour la page), `logs/`,
`.env`, `app/carte_cles.js` (clé Google ; le dépôt reçoit le modèle vide `app/carte_cles.exemple.js`), les images de
`app/assets/`, `documentation/methodology.md` et `documentation/architecture.md`, l'ancienne interface.

Chaque fichier est contrôlé avant la copie (type, taille, texte lisible, ni clé ni mot de passe) ; un fichier de code qui
échoue arrête tout, sans rien écrire. Le dossier écrit est relu à la fin : un fichier qui s'y trouverait sans faire partie
de la version est signalé. La commande ne supprime rien et n'appelle pas git : l'envoi au dépôt se fait ensuite à la main,
depuis le dossier écrit. Le `.gitignore` du projet écarte les mêmes fichiers, au cas où git serait lancé dans le dossier du
projet lui-même.

Après un clonage du dépôt : installer les paquets, déposer ses propres données dans `data/raw/`, lancer les modules puis
`python -m src.monitoring.dashboard_export`. Pour le fond Google, copier `app/carte_cles.exemple.js` en `app/carte_cles.js`
et y inscrire sa clé ; sans ce fichier, l'outil fonctionne, le bouton Google reste inactif.

## Organisation

```
config/         paramètres : provinces actives, sources, paramètres des modèles
data/raw/       données brutes telles que reçues (jamais modifiées)
data/processed/ données normalisées, avec identifiants stables
data/outputs/   résultats et exports
src/            modules analytiques (un dossier par domaine)
api/            API FastAPI
app/            interface : page locale (index.html)
scripts/        outils (diagnostic, lanceur local de la page, préparation de la version pour GitHub)
tests/          tests unitaires et fonctionnels
documentation/  cahier des charges, architecture, méthodes, dictionnaire de données
```

Pour changer la zone d'étude, modifier `active` dans `config/provinces.yaml` :
aucun nom de province n'est écrit dans le code.

## Interface

L'interface est une page locale, sans paquet à installer. Deux façons de l'ouvrir :

- un double-clic sur `Ouvrir EMIP.command` (à la racine du projet) : la page s'ouvre sur une adresse de cet ordinateur
  (`http://127.0.0.1:8765/index.html`, ou le port libre suivant), ce qui permet d'afficher un fond de carte OpenStreetMap ou Google. La fenêtre du Terminal
  reste ouverte pendant l'utilisation ; la fermer arrête l'outil. Même effet : `python3 scripts/serveur_local.py` ;
- un double-clic sur `app/index.html` : tout fonctionne sans connexion, cartes dynamiques comprises, mais sans fond de carte
  (OpenStreetMap refuse les pages ouvertes directement depuis un fichier). Les boutons « OpenStreetMap » et « Google » y restent
  cliquables : ils affichent alors pourquoi le fond ne peut pas venir et quoi faire.

Tant que la fenêtre du lanceur reste ouverte, un double-clic sur `app/index.html` conduit de lui-même à l'adresse locale (la page
retrouve le lanceur de son propre dossier), et `python -m src.monitoring.dashboard_export` ouvre aussi la page à cette adresse.
Si le fond ne s'affiche pas : vérifier dans la barre d'adresse du navigateur que l'adresse commence par `http://127.0.0.1` et non
par `file://` ; si macOS refuse d'ouvrir `Ouvrir EMIP.command`, lancer `python scripts/serveur_local.py` dans le terminal de PyCharm.

```
python -m src.monitoring.dashboard_export
```

Cette commande rassemble les résultats des modules dans `app/data/emip_data.js`, puis ouvre la page
dans le navigateur. Elle se relance après chaque nouvel import (par exemple une nouvelle liste linéaire) ;
entre deux mises à jour, un double-clic sur `Ouvrir EMIP.command` (ou sur `app/index.html`) suffit. Avec `--no-open`,
les données sont mises à jour sans ouvrir la page.

Cartes : toutes les cartes de l'outil sont dynamiques. Un clic sur la carte puis la molette (ou Ctrl + molette, ou le pincement
du pavé tactile) zoome ; un glisser déplace ; les boutons +, − et ⟲ zooment, dézooment et reviennent à la vue d'ensemble. Les
points gardent leur taille à l'écran. Le choix « Fond des cartes », à droite des filtres, vaut pour tous les onglets et est
retenu d'une ouverture à l'autre : « Sans fond », « OpenStreetMap », « Google plan », « Google satellite ».

- OpenStreetMap : rien à régler, il faut seulement ouvrir l'outil par `Ouvrir EMIP.command` et être connecté à Internet.
- Google : il faut une clé Google Maps Platform (service « Map Tiles API », compte Google Cloud avec facturation). La clé
  s'écrit entre les guillemets de `app/carte_cles.js` (`google: "…"`) ; ce fichier reste sur cet ordinateur et les mises à
  jour de l'outil ne l'écrasent pas. Google demande que son logo figure sur la carte : déposer l'image officielle dans
  `app/assets/google_logo.png` ; la mention des droits est affichée automatiquement sous la carte. Sans clé, le bouton
  Google reste inactif.
- Ce qui part sur Internet quand un fond est choisi : uniquement la demande des images du fond pour la zone affichée (et la
  clé pour Google). Aucune donnée de l'outil — cas, alertes, points, flux — n'est envoyée. Sans connexion, les cartes restent
  utilisables, simplement sans fond.

L'en-tête, le bandeau tricolore et la ligne d'onglets reprennent la forme du tableau de bord MVE 17 ;
les textes de l'en-tête se règlent dans `config/settings.yaml` (`interface.header`) et l'emblème se
dépose dans `app/assets/embleme.png`.

Onglets : Vue d'ensemble, Réseau (avec le sous-bouton Population), Mobilité, Hubs, Épidémiologie, Points de contrôle, Risque, Surveillance, Suivi, Données.
Chaque onglet lit les résultats produits par les modules ; un indicateur dont le module n'a pas encore tourné est
marqué « non calculé », aucune valeur n'est affichée à sa place. Les filtres (province, zone de santé, période)
sont communs aux onglets, et chaque tableau s'exporte en CSV.

Population (sous-bouton de l'onglet Réseau depuis le 18/12/2026, à côté de « Réseau et flux par tronçon » et « Départ et arrivée ») : la carte de l'entité choisie et, à côté, ses chiffres (population, hommes, femmes, densité…) ; un seul
détail à la fois sous la carte. La population par sexe apparaît après `python -m src.ingestion.download_sources --only population`
puis `python -m src.spatial.population_by_sex`.

Onglet Points de contrôle : la vue générale ne montre que les indicateurs phares — points recensés, points activés, personnes
passées, personnes screenées, alertes remontées, points ayant rapporté — et la carte des points. Tous les autres indicateurs sont
donnés par point : choisir le point dans la liste « Point de contrôle », ou cliquer dessus sur la carte. S'affichent alors sa fiche
(statut, équipement d'après le classeur, zone, nature, partenaire, coordonnées) et ses indicateurs : personnes passées (hommes,
femmes), screenées, refus de screening, lavage des mains, sensibilisation, alertes vivantes et corps sans vie des rapports
quotidiens, journées et semaines de rapport, puis les alertes remontées par le point d'après la liste des alertes (vivantes,
décédées, validées, référées, prélevées, résultats), avec la courbe des personnes passées et screenées par semaine. La liste
propose aussi les points que seuls la base d'activité ou la liste des alertes nomment (absents de la cartographie : ni statut,
ni équipement, ni carte). Les anciens tableaux et graphiques (par province, zone, semaine et point) restent sous le bouton
« Tableaux et graphiques détaillés », replié en bas de l'onglet.

Clic sur un point de contrôle : sur toutes les cartes qui montrent des points (Vue d'ensemble, Points de contrôle, Hubs, Risque,
Surveillance), un clic sur un point ouvre son équipement d'après le classeur des points de contrôle. Un panneau se pose sur la
carte : cabane (construite ou non), briefing (réalisé ou non), kit d'activation (doté ou non) et équipement de gestion des données
(Starlink, tablette, kit photovoltaïque : équipé ou non), avec le compte « n éléments présents sur 6 ». La fiche complète s'ouvre
sous la carte (zone, nature, partenaire, coordonnées, rapportage). Un élément vide dans le classeur reste « non renseigné » : il
n'est jamais compté absent. Un second clic sur le point, la croix ou « Fermer la fiche » referme ; la vue de la carte ne bouge pas.

Onglet Mobilité : les liens entre zones sont tracés en arcs fléchés (les plus forts, ou tous ceux de la zone choisie) et le
dégradé de la carte suit une mesure de « zone carrefour » au choix (fréquentation, zone de passage, volume des déplacements…) ou les flux publiés.
Onglet Hubs : sous-bouton « Zones carrefours » (le mot retenu pour la centralité des zones) — carte, classement et tableau par zone de santé, avec des noms courants et le nom technique entre parenthèses : fréquentation (PageRank), zone de passage (intermédiarité), volume des déplacements (degré pondéré), nombre de liaisons (degré), facilité d'accès (proximité), lien avec les zones importantes (vecteur propre), grande zone de départ (score de hub), grande zone d'arrivée (score d'autorité) ; l'indice composite n'apparaît que si
ses poids sont inscrits dans `config/model_parameters.yaml` (`hub_centrality_index.weights`). Le sous-bouton « Points de contrôle
proposés » montre la carte et le tableau des emplacements proposés d'après les flux (10, 20, 30, 50 ou 100 points) avec la part
du flux porté sur le réseau qui passe devant eux ; c'est une part des déplacements publiés, pas une part de la population résidente.

Onglet Risque : quatre cartes au choix (indice combiné, risque local, pression d'importation, potentiel de diffusion), les chiffres
de l'entité à côté, et un détail à la fois (classement, tableau, zones à investiguer ou à renforcer, origines de la pression,
sensibilité aux poids, évolution, aires de santé, méthode). Pour une zone choisie, des flèches montrent d'où vient sa pression
d'importation. Les poids de l'indice combiné se règlent dans `config/model_parameters.yaml` (`risk_index.weights`) : ils sont
égaux par défaut et restent à confirmer ; ces indices classent des zones, ce ne sont pas des probabilités.
Le sous-bouton « Où placer les points de contrôle » croise les routes où passent le plus de déplacements et la criticité
épidémiologique : chaque déplacement publié compte en proportion des cas confirmés récents par habitant de sa zone de départ, et
les emplacements sont choisis pour capter la plus grande part de ce flux pesé (`python -m src.surveillance.risk_siting`). La carte
superpose cinq couches que l'on coche ou décoche : cas confirmés récents par zone, routes selon le flux qu'elles portent, points de
contrôle existants, points proposés avec l'épidémiologie, points proposés d'après le mouvement seul. Le tableau donne, pour chaque
point, sa part du flux pesé, son rang dans le classement par le mouvement seul et le point existant le plus proche. Le poids est
un classement, pas un nombre de cas attendus (méthode et limites : `documentation/methodology.md`, §4 nonies).

Onglet Réseau : une seule ligne d'indicateurs en tête (temps de trajet moyen, distance moyenne, villages situés sur le réseau,
longueur du réseau). Temps et distance sont ceux de la paire choisie dans « Départ et arrivée », sinon ceux de l'entité des filtres
du haut (zone, province ou ensemble) ; villages et longueur suivent ces mêmes filtres. En bas de l'onglet, cinq tableaux repliés
(flux par zone de santé, flux par province, réseau et villages par province, villages par zone de santé, longueur par classe de
voie) : chacun reste un bouton et ne s'ouvre qu'au clic. L'onglet n'affiche plus de paragraphe explicatif : les méthodes et les
limites sont dans `documentation/methodology.md` (§4 bis à 4 quater). « Réseau et flux par tronçon » montre le flux de chaque tronçon (ensemble, province, zone, aire de santé) ;
dans « Départ et arrivée », le départ et l'arrivée se choisissent chacun par province puis par zone (toutes les provinces et
toutes les zones sont proposées, des deux côtés) ; la carte montre les routes empruntées et le flux porté par chaque tronçon,
du départ vers l'arrivée, de l'arrivée vers le départ ou les deux sens réunis. Une province choisie sans zone donne les flux de
toutes ses zones ; sans aucun choix, la carte montre tous les flux de toutes les zones. Le bouton « Distance », à côté de
« Flux », donne la distance et le temps par la route entre n'importe quelles zones des 8 provinces, qu'un flux soit publié ou
non (carte des distances depuis la zone choisie, tableau de toutes les zones ; méthode au §4 quater bis). Les cartes par tronçon sont lues à la demande dans
`app/data/reseau/` et `app/data/od/` (un fichier par zone).

La page ne contient que des comptes par zone, par aire et par semaine : la liste linéaire reste dans
`data/raw`, et aucun nom, téléphone ni adresse n'est écrit dans `app/data/emip_data.js`.

Fichiers : `app/index.html`, `app/emip.css`, `app/emip.js`, `app/carte_cles.js` (clé Google, facultative), `app/lib/d3.min.js` (D3 7.9, copie locale),
`Ouvrir EMIP.command` et `scripts/serveur_local.py` (ouverture de la page sur une adresse de cet ordinateur),
`src/monitoring/dashboard_data.py` (lecture des résultats), `src/monitoring/dashboard_export.py` (préparation
des données), `src/utils/gpkg_light.py` (lecture des limites et des points sans bibliothèque géospatiale).
