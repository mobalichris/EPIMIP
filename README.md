# Epidemic Mobility Intelligence Platform (EMIP)

Plateforme d'analyse de la mobilité humaine, de la connectivité spatiale et de la
surveillance épidémiologique pour huit provinces de la RDC.

- Cahier des charges complet : `documentation/cahier_des_charges.md`
- Architecture technique et état d'avancement : `documentation/architecture.md`
- Méthodes de calcul : `documentation/methodology.md`

Deux versions de l'outil (voir « Version statique sur GitHub » plus bas) : la version dynamique, ce projet complet, reste sur
l'ordinateur de travail et recalcule à partir des données ; la version statique — la page avec ses chiffres figés à la dernière
préparation — est publiée sur GitHub et s'ouvre par un lien. Les deux derniers documents ci-dessus sont des documents de
travail : ils restent sur l'ordinateur.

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
python -m src.network.osm_crossings            # ponts (attribut bridge) et rivières (type river) d'OpenStreetMap, pour les axes entre zones (quelques secondes)
python -m src.network.zone_axes                # axe le plus court entre zones : distance parcourue, temps, ponts et rivières traversées (SciPy ; environ 2 min)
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

## Version statique sur GitHub

Décision du 19 décembre 2026 : GitHub reçoit la **version statique** de l'outil — la page, ses chiffres et le code — et la
version dynamique reste sur l'ordinateur. Le dépôt est public : tout ce qui s'y trouve est lisible par tout le monde.

Après chaque mise à jour des données (dans le terminal de PyCharm, avec le Python du projet) :

```
python -m src.monitoring.dashboard_export --no-open   # prépare les chiffres de la page (app/data/)
python scripts/preparer_depot.py                      # refait la version statique dans le dossier « EPIMIP », à côté du projet
cd ../EPIMIP
git add .
git commit -m "Mise à jour des données"
git push                                              # la version en ligne s'actualise en quelques minutes
```

Autres formes : `python scripts/preparer_depot.py --liste` (montre ce qui partirait, sans rien écrire), `--sans-chiffres` (le code
seul, aucun chiffre), `--sortie CHEMIN` (autre dossier). `python scripts/controle_confidentialite.py` lance seul le contrôle des noms.

Lien à partager : une fois GitHub Pages activé dans les réglages du dépôt (branche `main`, dossier racine), la version statique
s'ouvre à `https://<compte>.github.io/<dépôt>/` ; le fichier `index.html` de la racine conduit à `app/index.html`. La page en
ligne donne la date de ses données dans l'en-tête. L'ancien pied de page (date de préparation, lieu de l'outil, sources) et la note de bas de l'onglet
Vue d'ensemble ont été retirés le 21/12/2026 à la demande de l'utilisateur.

Bas de page (demande du 21/12/2026) : sous chaque onglet, un bloc institutionnel sur le modèle de celui d'E-Mapping DRC — sceau, nom de l'outil, « Système de
gestion de l'incident MVE 17 », devise, « Développé par … │ équipe … », unité, institutions, barre tricolore, puis adresse de contact, licence et version. Tous ses
textes sont dans `config/settings.yaml`, bloc `interface.footer` (noms, équipe, contacts, licence, version) : on les change là, puis
`python -m src.monitoring.dashboard_export`. Sans ce bloc, la page n'a pas de bas de page ; une adresse ou un lien mal formés ne sont pas écrits. Le sceau est celui de
l'en-tête. La mention de licence est un choix de l'utilisateur ; le texte de la licence n'est pas dans le projet (pas de fichier `LICENSE`).

Cartes plus contrastées (demande du 21/12/2026) : les limites des zones et des aires sont tracées en gris foncé (elles étaient blanches ou gris très clair), les
teintes des cartes par zone sont plus franches (`BLEUS`, `ROUGES`, `GRIS` dans `app/emip.js`), et sur un fond de carte les couleurs sont plus opaques
(`.vm-avec-fond` dans `app/emip.css` : 0,8 au lieu de 0,58 ; une unité à zéro laisse voir le fond) tandis que le fond est un peu désaturé. Les cartes du réseau
(toile) suivent : limites `LIMITE`, `LIMITE_FOND`, `LIMITE_HORS`. Les classes, les seuils et les valeurs ne changent pas.
Vue d'ensemble : la carte de synthèse ne trace plus les 40 flux de mobilité en gris (même demande) ; elle montre les cas confirmés et les points de contrôle.
En-tête : le nom de l'outil (dernière ligne du titre) est en bleu, celui du bas de page (`.vm-title-nom`).

Calendriers (demande du 21/12/2026) : les deux listes « De la semaine du » / « À la semaine du » (Vue d'ensemble et Points de contrôle) sont remplacées par deux
champs de date « Du » et « Au », avec le calendrier du navigateur, où l'on choisit un jour. **Les chiffres restent comptés par semaine (lundi-dimanche)** : un jour
choisi désigne la semaine qui le contient, et la ligne sous les filtres écrit la période réellement affichée. Un jour hors de la période est ramené au premier ou
au dernier jour ; « du » après « au » : les deux sont échangés ; un calendrier vidé rend toute la période. Un jour cliqué est appliqué aussitôt ; un jour tapé au
clavier l'est à la touche Entrée ou à la sortie du champ. Compter au jour près demanderait des comptes par jour dans les imports (non fait).
Fonctions : `calendriers`, `choisirJour`, `semaineDuJour`, `bornesCalendrier` dans `app/emip.js`.

« Points de contrôle proposés » (demande du 21/12/2026) : cette vue (indicateurs, choix du nombre de points, carte et tableau des emplacements proposés d'après les
flux) a quitté l'onglet Zones carrefours pour l'onglet Points de contrôle, où elle est le second sous-bouton, à côté de « Points existants » (vue par défaut, état
`pcMode`). L'onglet Zones carrefours n'a plus de sous-bouton. Les calendriers de l'onglet ne s'affichent que pour « Points existants ». Les paragraphes plus
anciens de ce README décrivent encore l'ancien emplacement.

Mobilité et Zones carrefours (demande du 21/12/2026) : les boutons de choix du fichier de mobilité (un par matrice) sont retirés des deux onglets, qui montrent
toujours la matrice de référence (la première, s'il n'y en a pas) ; la note « Fichier : … — mois — matrice de référence. Mesure… Lecture de ce fichier… » est
retirée de l'onglet Mobilité. Ces précisions (matrice de référence, mesure, seuil de publication, sens de lecture déclaré, part portée sur le réseau) sont dans
l'onglet Méthodes, « Mobilité observée ». Reste, dans l'onglet Mobilité, le seul avertissement affiché quand le sens de lecture n'a pas été importé.

Clic sur une zone, onglet Mobilité (demande du 21/12/2026) : un clic sur une zone de la carte « Liens de mobilité » (ou sur son point) la choisit, comme la liste
« Zone à examiner » : ses liens, ses départs, ses arrivées, son solde et le tableau de ses zones partenaires s'affichent. Un second clic sur la zone choisie revient
à l'ensemble des flux. Un clic sur un lien tracé par-dessus une zone choisit la zone située dessous ; faire glisser la carte ne choisit rien. Les zones absentes de
la matrice ne sont pas cliquables. Option `clicZone` de `carteZones` dans `app/emip.js` ; classe `vm-zclic`.
La liste « Zone à examiner » a été retirée de l'onglet le même jour, à la demande de l'utilisateur : la zone se choisit par un clic sur la carte, ou par le filtre
« Zone de santé » du haut de la page ; un second clic sur la zone affichée revient toujours à l'ensemble des flux (`mobZoneAffichee`).

Un seul nom par mesure (demande du 21/12/2026) : les mesures des zones carrefours portent leur seul nom courant — fréquentation, zone de passage, volume des
déplacements, nombre de liaisons, facilité d'accès, lien avec les zones importantes, grande zone de départ, grande zone d'arrivée — sans nom technique entre
parenthèses, dans les onglets Mobilité (liste « Dégradé de la carte », qui n'a plus de préfixe « Zone carrefour — » ni « Flux publiés — ») et Zones carrefours
(boutons, titres, notes). Le terme du calcul (PageRank, intermédiarité, degré pondéré, degré, proximité, vecteur propre, scores HITS) n'est écrit que dans
l'onglet Méthodes, en fin de ligne de chaque mesure. Les paragraphes plus anciens de ce README citent encore les doubles noms.

Ce qui part (liste blanche) : `README.md`, `requirements.txt`, `.gitignore`, `.env.example`, `Ouvrir EMIP.command`,
`Partager EMIP.command`, `index.html`, la page (`app/index.html`, `app/emip.js`, `app/emip.css`, `app/lib/d3.min.js`, le sceau de
l'en-tête `app/assets/embleme.png`), `config/`,
`src/`, `scripts/`, `tests/`, le cahier des charges, et les chiffres préparés pour la page : `app/data/emip_data.js`,
`app/data/reseau/`, `app/data/od/`, `app/data/axes/` (comptes par zone, aire de santé, semaine et point de contrôle ; cartes par zone ; flux ; tracés des axes entre zones).

Ce qui ne part jamais : tout `data/` (liste linéaire, liste nominative des alertes, classeurs, rasters, résultats), `logs/`, `.env`,
`app/carte_cles.js` (clé Google ; le dépôt reçoit le modèle vide `app/carte_cles.exemple.js`), les autres images de `app/assets/`,
`documentation/methodology.md` et `documentation/architecture.md`, l'ancienne interface.

Contrôles faits avant d'écrire ; un seul échec arrête tout, sans rien écrire :

- chaque fichier : type attendu, taille, texte lisible, ni clé Google, ni jeton, ni mot de passe de base de données ;
- chiffres de la page : seuls les fichiers attendus de `app/data/`, sans intitulé de colonne nominative ni numéro de téléphone ;
- listes nominatives : les noms de personnes, téléphones et numéros d'identification de la liste linéaire et de la liste des
  alertes aux points sont relus sur place et cherchés dans les chiffres de la page ; aucun ne doit s'y trouver. Une valeur de la
  colonne du nom qui est en fait un nom de lieu, de point ou un libellé connus n'est pas comptée (son nombre est affiché). Ce
  contrôle demande pandas : sans lui, la version statique n'est pas écrite ;
- le dossier écrit est relu à la fin : un fichier qui s'y trouverait sans faire partie de la version est signalé.

La commande ne supprime rien et n'appelle pas git : l'envoi reste un geste fait à la main, depuis le dossier écrit. Le
`.gitignore` du projet continue d'écarter les données et les chiffres, au cas où git serait lancé dans le dossier du projet
lui-même ; celui de la version statique laisse passer les seuls chiffres de la page.

Après un clonage du dépôt : la page fonctionne telle quelle avec les chiffres publiés (`index.html`). Pour recalculer : installer
les paquets, déposer ses propres données dans `data/raw/`, lancer les modules puis `python -m src.monitoring.dashboard_export`.
Pour le fond Google, copier `app/carte_cles.exemple.js` en `app/carte_cles.js` et y inscrire sa clé ; sans ce fichier, l'outil
fonctionne, le bouton Google reste inactif.

## Organisation

```
config/         paramètres : provinces actives, sources, paramètres des modèles
data/raw/       données brutes telles que reçues (jamais modifiées)
data/processed/ données normalisées, avec identifiants stables
data/outputs/   résultats et exports
src/            modules analytiques (un dossier par domaine)
api/            API FastAPI
app/            interface : page locale (index.html)
scripts/        outils (diagnostic, lanceur local de la page, version statique pour GitHub, contrôle des noms avant publication)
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

Ajouter des données depuis l'outil (onglet Données, outil ouvert sur cet ordinateur par le lanceur) : deux emplacements,
« Épidémiologie » (la liste linéaire, en CSV, avec la date de son export ; la liste linéaire des points de contrôle, en
classeur Excel) et « Mobilité » (une matrice Flowminder, en CSV, ajoutée aux autres ou prise comme matrice de référence).
Un bouton « Choisir un fichier », puis « Ajouter et recalculer » : le lanceur range le fichier dans `data/raw`, relance les
calculs concernés et la page se recharge avec les nouveaux chiffres. À savoir :

- le fichier ne quitte pas l'ordinateur : il passe du navigateur au lanceur (127.0.0.1). Les emplacements n'existent ni dans la
  version en ligne ni pour un autre appareil en mode partage, et le lanceur refuse toute demande d'ajout venue d'ailleurs ;
- rien n'est supprimé ni écrasé : une liste linéaire est rangée sous `LINELIST_<date de l'export>.csv` à côté des précédentes
  (l'import prend la plus récente) ; le classeur des points va dans `data/raw/surveillance`, que l'import lit avant `data/` ;
  une matrice du même nom qu'une ancienne la remplace, l'ancienne étant déplacée dans `data/raw/mobility/remplaces` ;
- le fichier est contrôlé avant d'être rangé (type, colonnes ou nom attendus). Si son import échoue ensuite, il est écarté
  dans `data/raw/ecartes` et les calculs sont relancés sur les données précédentes ; si un calcul dérivé échoue, la page est
  mise à jour et le dit ;
- calculs relancés — liste linéaire : import des alertes, indices de risque, emplacements selon le risque ; points de
  contrôle : import des points ; matrice ajoutée : lecture des matrices, zones carrefours ; matrice de référence : en plus,
  flux portés sur le réseau (une vingtaine de minutes, demande SciPy), indices de risque, emplacements proposés. Puis, dans
  tous les cas, l'inventaire des fichiers (si GeoPandas est là) et la préparation de la page ;
- les calculs tournent avec le Python qui a ouvert l'outil : il lui faut pandas et PyYAML (openpyxl pour le classeur). Les
  lanceurs `.command` prennent d'abord le Python du projet ; sinon, dans le terminal de PyCharm : `python scripts/serveur_local.py` ;
- chaque ajout est noté dans `logs/ajouts.log` (nom, taille, empreinte, étapes), sans aucun contenu de fichier. Laisser la
  fenêtre du lanceur ouverte jusqu'à la fin des calculs. Après un ajout, la version en ligne ne change que par
  `python scripts/preparer_depot.py` puis `git push`.

Partager l'outil avec des collègues **du même réseau** (le Wi-Fi ou le câble du bureau) : un double-clic sur `Partager EMIP.command`
(ou `python3 scripts/serveur_local.py --partage`). La fenêtre du Terminal affiche le lien à leur donner, de la forme
`http://192.168.x.x:8765/index.html?acces=…` : ils l'ouvrent dans leur navigateur, sans rien installer, et voient l'outil avec ses
chiffres, servi par cet ordinateur. À savoir :

- l'adresse `http://127.0.0.1:…` ne se partage pas : sur chaque ordinateur, elle désigne cet ordinateur-là. Le lien à donner est
  celui que la fenêtre affiche, avec l'adresse de l'ordinateur sur le réseau ;
- le lien ne marche que pour les appareils du même réseau, tant que la fenêtre reste ouverte et que l'ordinateur reste allumé et
  relié à ce réseau. Ailleurs (autre bureau, autre ville, Internet), il ne mène nulle part. Si l'adresse de l'ordinateur change
  (autre réseau, autre jour), la fenêtre affiche le nouveau lien ;
- un autre appareil n'entre qu'avec le code contenu dans le lien (`?acces=…`) ; sans lui, il reçoit « Accès réservé ». Le code est
  gardé dans `logs/partage_acces.txt` et reste le même d'un lancement à l'autre ; `python3 scripts/serveur_local.py --partage
  --nouveau-code` le change, et l'ancien lien ne marche plus. Ce code écarte les curieux du réseau ; ce n'est pas une protection
  forte (la liaison n'est pas chiffrée) : qui a le lien voit tout le tableau de bord, il ne se donne qu'aux personnes autorisées ;
- la clé Google de `app/carte_cles.js` n'est jamais transmise aux autres appareils (ils ont le fond OpenStreetMap, pas le fond
  Google) ; la fenêtre signale chaque appareil qui entre ou qui est refusé ;
- au premier lancement, macOS peut demander d'autoriser les connexions entrantes pour Python : répondre « Autoriser », sinon les
  collègues n'atteignent pas l'ordinateur. `Ouvrir EMIP.command` reste sans partage : lui n'écoute que cet ordinateur.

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
les textes de l'en-tête se règlent dans `config/settings.yaml` (`interface.header`). L'en-tête montre le sceau à gauche
(`app/assets/embleme.png`, repris du tableau de bord MVE 17), puis trois lignes : le surtitre, le nom du système et le nom de
l'outil (dans le titre du réglage, « : » sépare ces deux dernières lignes), puis le sous-titre et la date des données.

Onglets : Vue d'ensemble, Routes et trajets (avec le sous-bouton Population), Mobilité, Zones carrefours, Points de contrôle, Risque, Surveillance, Suivi, Données, Méthodes.
L'onglet Épidémiologie a été retiré de la ligne d'onglets le 21/12/2026, à la demande de l'utilisateur : sa vue (répartition par zone de santé, zones les plus
touchées, tableau par zone, cas par aire de santé) n'est plus affichée ; l'ancienne adresse `#epidemio` conduit à la Vue d'ensemble. La fonction `epidemio` reste dans
`app/emip.js`, vérifiée par les tests, pour être replacée si l'utilisateur le demande. Les alertes et les cas par semaine restent dans la Vue d'ensemble.
« Routes et trajets » et « Zones carrefours » sont les noms choisis par l'utilisateur le 21/12/2026 pour les onglets appelés jusque-là « Réseau » et « Hubs »
(ce README les nomme encore ainsi plus bas). Seul le nom affiché change (`TABS` dans `app/emip.js`) : les clés `reseau` et `hubs`, les adresses `#reseau` et `#hubs`
et les sous-boutons sont inchangés ; les textes de la page qui citent un onglet lisent son nom dans `TABS` (`nomOnglet`).
Chaque onglet lit les résultats produits par les modules ; un indicateur dont le module n'a pas encore tourné est
marqué « non calculé », aucune valeur n'est affichée à sa place. Les filtres (province, zone de santé, période)
sont communs aux onglets, et chaque tableau s'exporte en CSV.

Méthodes (dernier onglet, demande du 20/12/2026) : chaque méthode utilisée par l'outil, une à la fois, choisie dans le sommaire de
gauche — principes communs, population, réseau et temps de trajet, mobilité observée, flux sur les routes, distances entre zones,
zones carrefours, alertes et cas, risque, points de contrôle, emplacements proposés. Pour chacune : ce qu'elle mesure, les données
utilisées, le calcul pas à pas, les réglages avec leur statut (décision de l'utilisateur, convention, par défaut à confirmer…), les
limites, où la voir dans l'outil et la commande du module. Les valeurs des réglages sont lues dans les résultats (`emip_data.js`) ;
si un module n'a pas tourné, son réglage est annoncé « non disponible : module non lancé ». Les filtres (province, zone, fond de
carte) n'ont pas d'effet sur cet onglet et n'y sont pas affichés. Le texte est dans `app/emip.js` (`metListe`).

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
non (carte des distances depuis la zone choisie, tableau de toutes les zones). Depuis le 21/12/2026, à la demande de l'utilisateur, cette distance est celle de
l'axe le plus court : le chemin le plus rapide par la route (surface de friction) entre la localité la plus peuplée de chaque zone, tracé sur la carte quand
les deux zones sont choisies ; la distance parcourue, le temps de trajet, le nombre de ponts et le nombre de rivières à traverser sont alors écrits en grand
au-dessus de la carte (demande du 21/12/2026, 16 h 10 : ils ne sont plus dans la ligne d'indicateurs du haut de l'onglet), et une fiche sous la carte nomme les
deux localités et les rivières (`python -m src.network.osm_crossings`, puis `python -m src.network.zone_axes`). Les ponts et
les rivières sont ceux qu'OpenStreetMap a relevés (attribut `bridge`, lignes d'eau de type `river`) : leur nombre est un minimum. Deux localités qu'aucune
route continue ne relie n'ont ni distance, ni temps, ni pont, ni rivière : tout reste manquant. Quand le réseau d'une zone est en plusieurs morceaux, la
localité est prise sur le morceau qui dessert le plus d'habitants de la zone (la fiche le dit). Quand les localités de deux zones ne sont reliées par aucune
route, l'axe relie la localité la plus peuplée de chaque zone qui est reliée à l'autre (« axe de repli », demande du 21/12/2026 sur Basali–Aungba) : la page
le signale au-dessus de la carte, avec la part des habitants de la zone que dessert la localité prise. Tant que les axes ne sont pas calculés, l'affichage garde
l'ancienne distance moyenne entre villages (`python -m src.network.zone_distances`), qui reste utilisée par l'affichage « Flux ». Les cartes par tronçon sont
lues à la demande dans `app/data/reseau/` et `app/data/od/` (un fichier par zone), les tracés des axes dans `app/data/axes/`.

La page ne contient que des comptes par zone, par aire et par semaine : la liste linéaire reste dans
`data/raw`, et aucun nom, téléphone ni adresse n'est écrit dans `app/data/emip_data.js`.

Fichiers : `app/index.html`, `app/emip.css`, `app/emip.js`, `app/carte_cles.js` (clé Google, facultative), `app/lib/d3.min.js` (D3 7.9, copie locale),
`Ouvrir EMIP.command`, `Partager EMIP.command` et `scripts/serveur_local.py` (ouverture de la page sur une adresse de cet ordinateur, partage sur son réseau), `scripts/ajout_donnees.py` (ajout de données depuis la page),
`src/monitoring/dashboard_data.py` (lecture des résultats), `src/monitoring/dashboard_export.py` (préparation
des données), `src/utils/gpkg_light.py` (lecture des limites et des points sans bibliothèque géospatiale).

## Onglet « Analyses » (demande du 23/12/2026)

L'onglet « Analyses » (entre « Suivi » et « Données ») accueille les treize analyses du protocole « Système intégré d'analyse de la mobilité
humaine » (MOB_01 à MOB_13 : 3SFCA, KDE, accessibilité spatiale, rayonnement, réseau dynamique, chaînes de Markov, Markov caché, bayésien
spatio-temporel, LSTM/GRU, graphes temporels, métapopulation, réaction-diffusion, réseau bayésien dynamique). Le protocole interdit de lancer
une analyse avant l'examen des données et la validation de l'utilisateur : l'onglet montre donc, pour chaque analyse, son état (réalisable,
réalisable en partie, non réalisable avec les données actuelles), les données disponibles dans l'outil, ce qui manque et la prochaine étape —
et **aucun résultat** tant qu'une analyse n'est pas faite. Ce diagnostic est écrit dans `config/analyses.yaml` (à corriger quand une donnée
arrive ou qu'un choix est fait) ; `python -m src.monitoring.dashboard_export` le passe à la page (`analyses`). Diagnostic du 23/12/2026, à
valider : 3 analyses réalisables (KDE, accessibilité, rayonnement), 6 en partie (3SFCA, Markov, Markov caché, bayésien spatio-temporel,
métapopulation, réaction-diffusion), 4 non réalisables sans flux de mobilité datés sur plusieurs périodes (réseau dynamique, LSTM/GRU, graphes
temporels, réseau bayésien dynamique).

**Analyses faites (depuis le 23/12/2026).** Les treize analyses sont rangées dans `analyses/` (arborescence du protocole ; voir
`analyses/README.md`). Une analyse faite écrit `results/tableau_de_bord.json` dans son dossier ; `config/analyses.yaml` le
désigne par `results_file`, et l'export le lit tel quel : la page de l'analyse montre alors ses indicateurs d'ensemble, une
carte et un tableau par zone de santé, ses limites et la liste de ses fichiers. Première analyse faite : **MOB_03, accessibilité
par la route** (`python analyses/02_MOBILITE_STRUCTURELLE/MOB_03_ACCESSIBILITE/scripts/mob03_accessibilite.py --figures`, SciPy
requis ; puis `python -m src.monitoring.dashboard_export`). Le dossier `analyses/` reste sur l'ordinateur ; seuls les chiffres
affichés par l'onglet partent dans la version publique.
