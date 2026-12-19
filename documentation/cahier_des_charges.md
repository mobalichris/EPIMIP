# README — EPIDEMIC MOBILITY INTELLIGENCE PLATFORM
## Plateforme intégrée d'analyse de la mobilité humaine, de connectivité spatiale et de surveillance épidémiologique

**Nom du projet :** Epidemic Mobility Intelligence Platform (EMIP)  
**Nature :** Application géospatiale et épidémiologique d'aide à la décision  
**Territoire d'étude :** Huit provinces de la République démocratique du Congo concernées par des épidémies  
**Unités administratives :** Zones de santé et aires de santé  
**Unités spatiales de mobilité :** Villages géolocalisés à proximité des réseaux de transport  
**Approche :** Analyse de réseaux, modélisation gravitaire, analyse spatiale, épidémiologie computationnelle et intelligence décisionnelle  
**Technologies principales :** Python, PostgreSQL/PostGIS, NetworkX, GeoPandas, FastAPI et Dash ou Streamlit.

---

# 1. CONTEXTE ET VISION DU PROJET

## 1.1. Contexte

La mobilité humaine constitue un facteur important dans la dynamique spatiale des épidémies. Les déplacements entre villages, localités, marchés, centres urbains et autres lieux d'échange contribuent à structurer les relations entre territoires.

Dans les contextes épidémiques, la connaissance de ces mouvements permet notamment :

- D'identifier les principaux axes de mobilité.
- De comprendre la structure des réseaux de transport.
- De déterminer les centres de mobilité et les territoires fortement connectés.
- D'estimer les flux de population entre les localités.
- D'évaluer les relations entre mobilité et dynamique épidémiologique.
- D'identifier les territoires nécessitant un renforcement de la surveillance.
- D'améliorer la planification géographique des services sanitaires.
- D'anticiper les changements de mobilité associés à l'évolution de l'épidémie.

L'objectif est de développer une plateforme intégrée permettant de réunir ces différentes dimensions dans un environnement informatique unique.

La plateforme ne doit pas être un simple système cartographique. Elle doit intégrer un véritable moteur analytique capable de calculer automatiquement les indicateurs de mobilité, de connectivité, de centralité et de risque épidémiologique.

## 1.2. Objectif général

Développer une plateforme géospatiale et épidémiologique permettant d'analyser, de suivre et d'anticiper les mouvements de population dans les territoires affectés par des épidémies, à partir de données de mobilité, de réseaux de transport, de distribution de population et de surveillance épidémiologique.

## 1.3. Objectifs spécifiques

1. Cartographier la distribution spatiale de la population dans les huit provinces concernées.
2. Construire un réseau de mobilité intégrant les infrastructures routières, fluviales, lacustres et les autres voies de déplacement disponibles.
3. Calculer les caractéristiques et les poids des tronçons du réseau.
4. Estimer et analyser les flux de mobilité entre les villages.
5. Identifier les hubs primaires, secondaires et locaux.
6. Analyser la connectivité entre les aires de santé et les zones de santé.
7. Intégrer périodiquement les données épidémiologiques.
8. Calculer les indicateurs de risque local, d'importation et de diffusion épidémiologique.
9. Identifier les territoires nécessitant un renforcement de la surveillance.
10. Évaluer les besoins de couverture géographique des services sanitaires.
11. Suivre les variations temporelles de la mobilité et leur relation avec la situation épidémiologique.

---

# 2. PRINCIPES STRUCTURANTS À RESPECTER

Le développement doit respecter impérativement les principes suivants.

## 2.1. Couverture géographique

La plateforme doit couvrir les huit provinces épidémiques de la RDC.

Les provinces doivent être sélectionnables et configurables dans l'application. Ne pas coder définitivement les noms des provinces dans les algorithmes.

La hiérarchie administrative utilisée est limitée à deux niveaux :

- Zone de santé (ZS).
- Aire de santé (AS).

Les villages constituent les unités spatiales élémentaires de mobilité.

La plateforme doit permettre de passer de l'échelle village à l'aire de santé, puis à la zone de santé, sans perdre les informations géographiques initiales.

## 2.2. Interdiction de l'utilisation des centroïdes comme unités de mobilité

EXIGENCE TECHNIQUE MAJEURE :

Ne jamais utiliser les centroïdes des zones de santé ou des aires de santé pour construire les origines et destinations du réseau de mobilité.

Les villages doivent être représentés par leurs coordonnées géographiques réelles.

Chaque village doit être associé :

- À une aire de santé.
- À une zone de santé.
- À une province.
- Au réseau de transport accessible le plus proche, lorsque la proximité est suffisamment établie.

Les villages seront connectés au réseau par une opération de rattachement spatial (network snapping), avec une distance maximale paramétrable.

La distance maximale ne doit pas être imposée arbitrairement. Elle doit être documentée et adaptée aux caractéristiques géographiques du territoire.

Les villages qui ne peuvent pas être raisonnablement rattachés au réseau doivent être signalés comme non connectés ou insuffisamment documentés.

Ils ne doivent pas être supprimés silencieusement.

## 2.3. Approche hybride

La plateforme doit distinguer trois catégories de données :

**A. Données géographiques et de mobilité téléchargées**

- Réseaux de transport.
- Villages.
- Limites administratives.
- Population.
- Infrastructures.
- Structures sanitaires.
- Autres informations géographiques disponibles.

**B. Données de mobilité observées**

- Comptages disponibles.
- Données de mobilité de l'OIM.
- Enquêtes de déplacement.
- Matrices origine-destination.
- Autres observations disponibles.

**C. Données épidémiologiques importées périodiquement**

- Cas.
- Décès.
- Guérisons, lorsque disponibles.
- Dates de notification.
- Dates de confirmation.
- Localisation des cas.
- Statut épidémiologique.
- Autres variables disponibles dans les fichiers importés.

Les données épidémiologiques ne doivent pas être considérées comme statiques. Chaque nouvel import doit pouvoir actualiser les analyses.

## 2.4. Traçabilité des estimations

Chaque indicateur doit être accompagné de sa provenance.

La plateforme doit différencier :

- Données observées.
- Données estimées.
- Données calculées.
- Données manquantes.
- Données imputées.

Aucune estimation de flux ne doit être présentée comme un comptage réel.

---

# 3. ARCHITECTURE FONCTIONNELLE DE LA PLATEFORME

Développer les modules suivants.

## MODULE 1 — POPULATION DISTRIBUTION

### Objectif

Analyser la répartition spatiale de la population dans les huit provinces et leurs unités administratives.

### Données nécessaires

- Limites des provinces.
- Limites des zones de santé.
- Limites des aires de santé.
- Localisation des villages.
- Données démographiques.
- Rasters de population, lorsque disponibles.

### Fonctionnalités

1. Cartographie de la population.
2. Calcul de la densité de population.
3. Estimation de la population associée aux villages.
4. Agrégation de la population par aire de santé.
5. Agrégation de la population par zone de santé.
6. Analyse de la population accessible à partir des réseaux.
7. Identification des territoires faiblement desservis.

### KPI

| Indicateur | Définition |
|---|---|
| Total Population | Population totale |
| Population Density | Population par km² |
| Village Population | Population estimée par village |
| Population per AS | Population par aire de santé |
| Population per ZS | Population par zone de santé |
| Accessible Population | Population accessible par le réseau |
| Accessibility Coverage | Part de population bénéficiant d'un accès défini |
| Population Exposure | Population située dans les territoires présentant une exposition épidémiologique |

Attention : si les données de population sont issues de rasters, ne pas attribuer automatiquement toute la population d'une aire administrative à son centroïde. Utiliser une allocation spatiale fondée sur les cellules de population et les localisations des villages, en documentant les hypothèses.

---

## MODULE 2 — TRANSPORT NETWORK ANALYSIS

### Objectif

Construire un réseau géographique pondéré représentant les possibilités de déplacement entre les villages.

### Types de réseaux

- Routes principales.
- Routes secondaires.
- Pistes rurales.
- Sentiers.
- Voies fluviales.
- Voies lacustres.
- Autres connexions disponibles.

### Architecture du réseau

Utiliser une représentation en graphe.

- Nodes : villages, intersections et points de connexion du réseau.
- Edges : tronçons de transport reliant les nœuds.
- Attributes : caractéristiques géographiques, physiques et fonctionnelles.

Utiliser NetworkX pour les analyses de graphes.

Les tronçons doivent être conservés dans une couche géographique permettant leur visualisation et leur interrogation.

### Attributs obligatoires des tronçons

| Variable | Description |
|---|---|
| edge_id | Identifiant unique |
| source | Nœud de départ |
| target | Nœud d'arrivée |
| transport_type | Type de transport |
| length_km | Longueur |
| travel_time | Temps estimé |
| travel_cost | Coût généralisé de déplacement |
| slope | Pente, si disponible |
| accessibility | Accessibilité |
| flow_volume | Volume de flux observé ou estimé |
| edge_weight | Poids analytique du tronçon |
| data_source | Source |
| observation_date | Date de référence |

### Distinction fondamentale entre poids et flux

Ne jamais confondre :

1. Le coût de déplacement.
2. Le poids structurel du tronçon.
3. Le volume de population qui emprunte le tronçon.

Ces trois dimensions doivent être conservées séparément.

Le coût de déplacement peut intégrer la distance, le temps, le type de transport et les contraintes physiques.

Exemple conceptuel :

Cost_ij = Travel_Time_ij × Cost_Factor_ij

Le facteur de coût doit être calibré selon le type de transport et les données disponibles.

Le volume de mobilité représente le flux observé ou estimé entre les localités.

Le poids structurel peut représenter l'importance du tronçon dans le fonctionnement global du réseau.

### KPI des tronçons

- Longueur.
- Temps de déplacement.
- Coût de déplacement.
- Débit de mobilité.
- Centralité d'intermédiarité des arêtes.
- Connectivité.
- Accessibilité.
- Variabilité temporelle.
- Importance structurelle.
- Disponibilité des itinéraires alternatifs.

### Analyses complémentaires

- Chemins les plus courts.
- Accessibilité des villages.
- Accessibilité des structures sanitaires.
- Identification des connexions critiques.
- Analyse de la résilience du réseau.
- Comparaison entre réseaux routiers et fluviaux.

---

## MODULE 3 — HUMAN MOBILITY MODELING

### Objectif

Estimer et analyser les flux humains entre les villages en combinant les données observées, la population, les opportunités de destination et les caractéristiques des réseaux.

### Unités de mobilité

Les origines et destinations doivent être les villages.

Les flux seront ensuite agrégés aux niveaux des aires et des zones de santé.

### 3.1. Matrice origine-destination

Construire une matrice :

M(i,j,t)

Où :

- i : village d'origine.
- j : village de destination.
- t : période.
- M : volume de mobilité.

La matrice doit permettre d'analyser les flux journaliers, hebdomadaires ou mensuels selon la résolution temporelle des données disponibles.

### 3.2. Modèle gravitaire

Développer un modèle gravitaire permettant d'estimer les flux en l'absence d'observations complètes.

Formulation générale :

T_ij = k × P_i^α × P_j^β × O_j^γ / f(c_ij)

Avec :

- T_ij : flux estimé entre i et j.
- P_i : population du village d'origine.
- P_j : population du village de destination.
- O_j : opportunités de destination.
- c_ij : coût ou temps de déplacement.
- α, β, γ : paramètres à calibrer.
- k : constante de normalisation.

La fonction de résistance au déplacement peut être exponentielle ou puissance.

Le modèle doit être calibré lorsque des flux observés sont disponibles.

Ne pas imposer des coefficients arbitraires comme s'ils étaient des paramètres empiriquement validés.

### 3.3. Combinaison des flux observés et estimés

Développer une méthode de fusion permettant d'intégrer les observations disponibles et les estimations gravitaires.

Les flux observés doivent être prioritaires pour les relations effectivement mesurées.

Les flux estimés doivent compléter les relations non observées, avec un indicateur explicite de leur niveau de confiance.

Ne jamais additionner directement des sources qui mesurent des populations, des passages et des déplacements sans vérifier leur définition.

### 3.4. KPI de mobilité

| KPI | Description |
|---|---|
| Inflow | Flux entrant |
| Outflow | Flux sortant |
| Net Flow | Flux entrant moins flux sortant |
| Total Mobility | Flux total |
| Mobility Intensity | Intensité des déplacements |
| OD Flow | Flux entre deux villages |
| Destination Diversity | Diversité des destinations |
| Origin Diversity | Diversité des origines |
| External Mobility Dependency | Dépendance aux échanges extérieurs |
| Mobility Variation | Variation temporelle des flux |
| Flow Concentration | Concentration des flux |

### 3.5. Agrégation administrative

Créer automatiquement :

- Matrice OD village-village.
- Matrice OD aire de santé-aire de santé.
- Matrice OD zone de santé-zone de santé.

L'agrégation doit reposer sur les relations spatiales réelles des villages avec leurs aires et zones de santé.

Ne pas remplacer la matrice village-village par une matrice construite à partir des centroïdes administratifs.

---

## MODULE 4 — HUB IDENTIFICATION AND NETWORK CENTRALITY

### Objectif

Identifier les villages et localités jouant un rôle important dans l'organisation des flux humains.

### Indicateurs de centralité obligatoires

1. Degree Centrality.
2. Weighted Degree.
3. Betweenness Centrality.
4. Closeness Centrality.
5. Eigenvector Centrality.
6. PageRank.
7. Hub and Authority Scores, si le graphe orienté le permet.
8. Edge Betweenness Centrality.

### Classification des hubs

Créer une classification :

- Hub primaire.
- Hub secondaire.
- Hub local.
- Nœud de connexion important.
- Village périphérique.
- Village faiblement connecté.

La classification doit reposer sur les mesures calculées, et non sur une classification manuelle.

### Indice composite de centralité

Construire un indice composite à partir des indicateurs de centralité normalisés.

Exemple :

HCI_i = Σ(w_k × C_ik)

Où :

- HCI : Hub Centrality Index.
- C_ik : indicateur de centralité normalisé.
- w_k : poids attribué à chaque indicateur.

Les poids doivent être configurables et documentés.

Conserver les indicateurs individuels pour permettre une interprétation correcte du résultat.

### Résultats attendus

- Carte des hubs.
- Classement des villages selon leur centralité.
- Distribution des hubs par aire de santé.
- Distribution des hubs par zone de santé.
- Réseau des principaux flux.
- Analyse des hubs au cours du temps.

---

## MODULE 5 — EPIDEMIOLOGICAL INTELLIGENCE

### Objectif

Intégrer les données épidémiologiques et analyser leur relation avec la mobilité humaine.

### Importation des données

L'application doit disposer d'un module permettant d'importer périodiquement des fichiers CSV et Excel.

L'utilisateur doit pouvoir importer une nouvelle linelist ou un fichier agrégé.

### Variables attendues

Les champs doivent être configurables en fonction du fichier importé.

Exemples :

- Case_ID.
- Province.
- Health_Zone.
- Health_Area.
- Village.
- Onset_Date.
- Alert_Date.
- Notification_Date.
- Confirmation_Date.
- Outcome.
- Case_Status.
- Death_Status.
- Reporting_Date.

Ne pas exiger toutes les variables si elles ne sont pas disponibles.

### Contrôle de qualité

À chaque import :

1. Vérifier les colonnes.
2. Vérifier les formats de dates.
3. Vérifier les doublons.
4. Vérifier les identifiants géographiques.
5. Détecter les villages non reconnus.
6. Identifier les données manquantes.
7. Vérifier les incohérences.
8. Générer un rapport de qualité.
9. Présenter les modifications avant validation de l'import.

Ne jamais supprimer automatiquement les doublons ou les observations suspectes sans conserver une trace des opérations.

### KPI épidémiologiques

- Cas cumulés.
- Nouveaux cas.
- Cas actifs, si leur définition est disponible.
- Décès.
- Guérisons.
- Incidence.
- Létalité.
- Croissance hebdomadaire.
- Tendance épidémique.
- Rt, lorsque les données permettent une estimation fiable.
- Délai de notification.
- Délai de confirmation.
- Complétude des données.

### Analyses temporelles

Développer :

- Séries temporelles.
- Comparaisons hebdomadaires.
- Analyse par aire de santé.
- Analyse par zone de santé.
- Analyse par province.
- Détection des changements de tendance.
- Comparaison de la situation épidémiologique avec les variations de mobilité.

Les données doivent être agrégées de façon à protéger les informations individuelles.

---

## MODULE 6 — EPIDEMIC RISK AND MOBILITY INTEGRATION

### Objectif

Développer un moteur analytique qui combine les données de mobilité et les données épidémiologiques.

La plateforme doit distinguer trois dimensions du risque.

### 6.1. Local Epidemic Risk

Mesure l'intensité de la situation épidémiologique dans un territoire.

Variables possibles :

- Incidence.
- Nouveaux cas.
- Croissance des cas.
- Rt.
- Tendance épidémique.

Formulation conceptuelle :

R_local = f(Incidence, Rt, Epidemic_Growth)

### 6.2. Epidemic Importation Pressure

Mesure la pression potentielle d'introduction d'infections provenant des territoires connectés.

Pour une destination i :

Importation_i = Σ_j (F_ji × P_j)

Avec :

- F_ji : flux de mobilité de j vers i.
- P_j : pression épidémiologique estimée dans la zone j.

La pression épidémiologique doit être définie à partir des données disponibles, en tenant compte de la population, de la période et de la qualité de la surveillance.

Ne pas assimiler directement les cas cumulés à la prévalence infectieuse.

### 6.3. Epidemic Diffusion Potential

Évalue la capacité d'un territoire à être connecté à plusieurs territoires et à contribuer aux échanges avec ceux-ci.

Variables possibles :

- Centralité.
- Volume des flux sortants.
- Diversité des destinations.
- Connectivité aux territoires affectés.
- Accessibilité.

### 6.4. Risk Classification

Produire une classification territoriale :

- Risque local élevé.
- Risque d'importation élevé.
- Potentiel de diffusion élevé.
- Risque combiné élevé.
- Surveillance à renforcer.

Ne pas présenter ces catégories comme des probabilités individuelles d'infection.

### 6.5. Indice composite

Développer un indice de risque combiné :

Risk_Index = w1 × R_local + w2 × R_importation + w3 × R_diffusion

Les composantes doivent être normalisées sur une échelle commune.

Les poids doivent être configurables, documentés et soumis à une analyse de sensibilité.

Ne pas confondre cet indice composite avec une probabilité calibrée de survenue d'une épidémie.

### 6.6. Résultats

- Carte du risque local.
- Carte de la pression d'importation.
- Carte du potentiel de diffusion.
- Carte du risque combiné.
- Classement des zones de santé.
- Classement des aires de santé.
- Évolution temporelle des indicateurs.
- Identification des territoires nécessitant une investigation complémentaire.

---

## MODULE 7 — SURVEILLANCE PLANNING AND SERVICE LOCATION

### Objectif

Aider les équipes sanitaires à déterminer les territoires où renforcer les services de surveillance et les capacités de réponse.

Les localisations envisagées doivent être des points de services sanitaires, d'information, d'orientation et de surveillance communautaire.

La plateforme doit privilégier une approche de santé publique, volontaire, proportionnée et non discriminatoire.

### Critères de localisation

- Volume agrégé de mobilité.
- Population desservie.
- Accessibilité.
- Centralité du réseau.
- Situation épidémiologique.
- Disponibilité des structures sanitaires.
- Distance aux services existants.
- Équité géographique.
- Coût estimé de fonctionnement.

### Méthodes

Développer une analyse de localisation-allocation.

Méthodes possibles :

- Location-Allocation.
- Maximum Coverage Location Problem.
- P-Median Problem.
- Analyse de temps d'accès.
- Comparaison de scénarios.

### Scénarios

Permettre à l'utilisateur de simuler plusieurs configurations :

- Couverture minimale.
- Couverture intermédiaire.
- Couverture renforcée.

L'utilisateur doit pouvoir modifier le nombre de points de services et les seuils d'accessibilité.

### KPI

- Population desservie.
- Pourcentage de couverture.
- Temps moyen d'accès.
- Population insuffisamment desservie.
- Nombre de structures accessibles.
- Coût estimé.
- Couverture par aire de santé.
- Couverture par zone de santé.
- Équité de couverture territoriale.

La plateforme doit expliquer les critères ayant contribué à chaque recommandation et ne doit pas transformer les estimations de flux en consignes automatiques de contrôle des déplacements.

---

## MODULE 8 — MOBILITY AND EPIDEMIC MONITORING

### Objectif

Assurer un suivi temporel de la mobilité et de la situation épidémiologique.

### KPI supplémentaires

| Indicateur | Description |
|---|---|
| Mobility Intensity Index | Intensité de mobilité |
| Mobility Disruption Index | Changements inhabituels de mobilité |
| Network Accessibility Index | Accessibilité du réseau |
| Network Resilience Index | Résilience structurelle |
| Hub Exposure Index | Connexion des hubs aux territoires affectés |
| Epidemic Mobility Association | Association temporelle entre mobilité et épidémie |
| Importation Pressure Trend | Évolution de la pression d'importation |
| Surveillance Coverage Index | Couverture des services de surveillance |
| Reporting Completeness | Complétude des rapports |
| Alert Investigation Delay | Délai d'investigation des alertes |

### Comparaison temporelle

La plateforme doit permettre de comparer :

- Situation avant épidémie.
- Début de l'épidémie.
- Phase de transmission active.
- Phase de diminution.
- Période post-épidémique.

Ces périodes doivent être définies à partir des dates réelles de l'épidémie.

Les changements de mobilité doivent être calculés par rapport à une période de référence comparable.

Ne pas attribuer automatiquement les changements de mobilité à l'épidémie : les relations temporelles observées ne démontrent pas nécessairement une causalité.

---

# 4. ARCHITECTURE DES DONNÉES

Créer une architecture de données structurée et relationnelle.

## 4.1. Données géographiques

| Fichier | Description |
|---|---|
| provinces.gpkg | Limites provinciales |
| health_zones.gpkg | Limites des zones de santé |
| health_areas.gpkg | Limites des aires de santé |
| villages.gpkg | Localisation des villages |
| transport_network.gpkg | Réseau de transport |
| health_facilities.gpkg | Structures sanitaires |
| population.tif | Raster de population |
| mobility_nodes.gpkg | Nœuds du réseau |
| mobility_edges.gpkg | Tronçons du réseau |

## 4.2. Données tabulaires

| Fichier | Description |
|---|---|
| mobility_observations.csv | Mobilité observée |
| mobility_matrix.csv | Matrices OD |
| population_villages.csv | Population des villages |
| network_metrics.csv | Indicateurs de réseau |
| hubs_metrics.csv | Indicateurs de centralité |
| epidemiological_data.csv | Données épidémiologiques |
| risk_assessment.csv | Indicateurs de risque |
| surveillance_metrics.csv | Indicateurs de surveillance |
| kpi_timeseries.csv | Historique des KPI |

## 4.3. Structure relationnelle

Utiliser PostgreSQL et PostGIS.

Tables principales :

- provinces
- health_zones
- health_areas
- villages
- transport_nodes
- transport_edges
- population_estimates
- mobility_observations
- mobility_flows
- network_metrics
- hub_metrics
- epidemiological_imports
- epidemiological_records
- risk_metrics
- health_facilities
- surveillance_services
- surveillance_metrics
- kpi_history
- data_sources
- import_history

Chaque table doit posséder un identifiant unique et des clés de relation appropriées.

Prévoir des identifiants géographiques stables pour éviter les erreurs d'association lors des imports successifs.

---

# 5. ARCHITECTURE TECHNIQUE

Utiliser une architecture modulaire.

## 5.1. Backend et traitement

Python.

Bibliothèques recommandées :

- pandas
- numpy
- geopandas
- shapely
- rasterio
- pyproj
- networkx
- osmnx
- scipy
- scikit-learn
- statsmodels
- pyarrow

## 5.2. Base de données

PostgreSQL + PostGIS.

Utiliser une base centralisée pour conserver les données géographiques, les matrices, les imports épidémiologiques et les résultats analytiques.

## 5.3. API

FastAPI.

L'API doit gérer :

- Imports de données.
- Validation.
- Requêtes géographiques.
- Calculs analytiques.
- Actualisation des KPI.
- Export des résultats.

## 5.4. Interface utilisateur

Utiliser Dash ou Streamlit.

L'interface doit intégrer :

- Cartes interactives.
- Tableaux analytiques.
- Graphiques temporels.
- Matrices OD.
- Classements.
- Filtres géographiques.
- Filtres temporels.
- Gestion des imports.
- Export Excel, CSV et GeoPackage.

Privilégier une interface sobre, professionnelle, fonctionnelle et adaptée aux écrans des ordinateurs de bureau.

---

# 6. ARCHITECTURE DES DOSSIERS DU PROJET

Organiser le code de manière professionnelle.

```text
EMIP/
│
├── README.md
├── requirements.txt
├── .env.example
├── config/
│   ├── settings.yaml
│   ├── provinces.yaml
│   ├── data_sources.yaml
│   └── model_parameters.yaml
│
├── data/
│   ├── raw/
│   │   ├── geographic/
│   │   ├── population/
│   │   ├── mobility/
│   │   └── epidemiological/
│   │
│   ├── processed/
│   │   ├── geographic/
│   │   ├── population/
│   │   ├── networks/
│   │   ├── mobility/
│   │   └── epidemiological/
│   │
│   └── outputs/
│
├── src/
│   ├── ingestion/
│   │   ├── geographic_import.py
│   │   ├── mobility_import.py
│   │   ├── epidemiological_import.py
│   │   └── validation.py
│   │
│   ├── spatial/
│   │   ├── population_analysis.py
│   │   ├── village_network_matching.py
│   │   ├── spatial_aggregation.py
│   │   └── accessibility.py
│   │
│   ├── network/
│   │   ├── graph_builder.py
│   │   ├── edge_weights.py
│   │   ├── network_metrics.py
│   │   ├── hub_detection.py
│   │   └── network_resilience.py
│   │
│   ├── mobility/
│   │   ├── gravity_model.py
│   │   ├── observed_flows.py
│   │   ├── od_matrix.py
│   │   ├── flow_integration.py
│   │   └── mobility_kpi.py
│   │
│   ├── epidemiology/
│   │   ├── epidemiological_metrics.py
│   │   ├── temporal_analysis.py
│   │   ├── importation_pressure.py
│   │   ├── diffusion_potential.py
│   │   └── risk_index.py
│   │
│   ├── surveillance/
│   │   ├── service_location.py
│   │   ├── location_allocation.py
│   │   └── surveillance_kpi.py
│   │
│   ├── monitoring/
│   │   ├── temporal_monitoring.py
│   │   ├── anomaly_detection.py
│   │   └── kpi_history.py
│   │
│   ├── database/
│   │   ├── connection.py
│   │   ├── models.py
│   │   └── repositories.py
│   │
│   └── utils/
│       ├── logging.py
│       ├── metadata.py
│       └── quality_checks.py
│
├── app/
│   ├── main.py
│   ├── pages/
│   │   ├── overview.py
│   │   ├── population.py
│   │   ├── networks.py
│   │   ├── mobility.py
│   │   ├── hubs.py
│   │   ├── epidemiology.py
│   │   ├── risk.py
│   │   ├── surveillance.py
│   │   └── monitoring.py
│   │
│   └── components/
│       ├── maps.py
│       ├── charts.py
│       ├── tables.py
│       └── filters.py
│
├── tests/
│   ├── test_ingestion.py
│   ├── test_spatial.py
│   ├── test_network.py
│   ├── test_mobility.py
│   ├── test_epidemiology.py
│   └── test_risk.py
│
└── documentation/
    ├── data_dictionary.md
    ├── methodology.md
    ├── indicators.md
    └── user_guide.md
```

Cette structure est indicative, mais la séparation entre les modules doit être conservée.

---

# 7. WORKFLOW OPÉRATIONNEL DE LA PLATEFORME

Développer le workflow suivant.

## PHASE 1 — INITIALISATION GÉOGRAPHIQUE

1. Importer les limites des huit provinces.
2. Importer les zones de santé.
3. Importer les aires de santé.
4. Importer les villages.
5. Importer les réseaux de transport.
6. Importer les données de population.
7. Vérifier les systèmes de coordonnées.
8. Vérifier les relations administratives.
9. Identifier les villages proches des réseaux.
10. Construire les nœuds et les tronçons.

Résultat : base géographique initiale.

## PHASE 2 — CONSTRUCTION DU RÉSEAU

1. Nettoyer les géométries.
2. Identifier les intersections.
3. Construire les connexions.
4. Associer les villages aux réseaux.
5. Calculer les longueurs.
6. Calculer les temps de déplacement lorsque les paramètres sont disponibles.
7. Définir les coûts de déplacement.
8. Calculer les poids structurels.
9. Construire le graphe.
10. Vérifier la connectivité.

Résultat : réseau de mobilité opérationnel.

## PHASE 3 — MODÉLISATION DE LA MOBILITÉ

1. Importer les flux observés disponibles.
2. Construire les matrices origine-destination.
3. Estimer les flux manquants avec le modèle gravitaire.
4. Calibrer le modèle si des observations sont disponibles.
5. Combiner les flux observés et estimés.
6. Calculer les indicateurs de mobilité.
7. Agréger les résultats aux niveaux AS et ZS.

Résultat : système de mobilité village-village et matrices administratives.

## PHASE 4 — IDENTIFICATION DES HUBS

1. Calculer les mesures de centralité.
2. Construire l'indice composite.
3. Classifier les hubs.
4. Identifier les principaux flux.
5. Analyser leur distribution territoriale.
6. Produire les cartes.

Résultat : cartographie des hubs.

## PHASE 5 — IMPORTATION ÉPIDÉMIOLOGIQUE

1. Importer le fichier épidémiologique.
2. Vérifier sa structure.
3. Contrôler les doublons.
4. Vérifier les dates.
5. Contrôler les identifiants géographiques.
6. Produire un rapport de qualité.
7. Valider l'import.
8. Actualiser les indicateurs épidémiologiques.

Résultat : données épidémiologiques intégrées.

## PHASE 6 — ANALYSE INTÉGRÉE

1. Calculer le risque local.
2. Calculer la pression d'importation.
3. Calculer le potentiel de diffusion.
4. Calculer le risque combiné.
5. Croiser les résultats avec les hubs.
6. Analyser les changements temporels.
7. Identifier les territoires prioritaires pour la surveillance.

Résultat : cartographie intégrée mobilité-épidémiologie.

## PHASE 7 — PLANIFICATION DE LA SURVEILLANCE

1. Identifier les territoires insuffisamment desservis.
2. Calculer les temps d'accès aux services.
3. Comparer les scénarios de couverture.
4. Identifier les besoins de renforcement des services.
5. Calculer les KPI de couverture.

Résultat : système d'aide à la planification.

## PHASE 8 — MONITORING CONTINU

À chaque nouvel import épidémiologique :

1. Conserver l'historique des données.
2. Actualiser les séries temporelles.
3. Recalculer les indicateurs concernés.
4. Comparer la nouvelle situation avec la période précédente.
5. Détecter les changements importants.
6. Actualiser les cartes et les tableaux de bord.
7. Produire un rapport de suivi.

Ne pas reconstruire inutilement le réseau géographique à chaque import épidémiologique. Le réseau doit être actualisé seulement lorsque les données de transport changent.

---

# 8. TABLEAU DE BORD PRINCIPAL

Créer une interface principale avec les sections suivantes :

### A. Overview

Présenter les principaux indicateurs :

- Population totale couverte.
- Nombre de villages.
- Nombre d'aires de santé.
- Nombre de zones de santé.
- Nombre de nœuds.
- Nombre de tronçons.
- Volume total de mobilité estimé ou observé.
- Nombre de hubs identifiés.
- Nombre de cas épidémiques.
- Nombre de territoires nécessitant une surveillance renforcée.

Ne pas afficher de valeurs fictives. Les indicateurs doivent être calculés à partir des données effectivement chargées.

### B. Population

- Carte de population.
- Densité.
- Répartition par village.
- Répartition par aire de santé.
- Répartition par zone de santé.

### C. Network

- Carte du réseau.
- Poids des tronçons.
- Temps de déplacement.
- Accessibilité.
- Connexions critiques.
- Résilience.

### D. Mobility

- Matrice OD.
- Flux entrants.
- Flux sortants.
- Flux nets.
- Intensité de mobilité.
- Variations temporelles.

### E. Hubs

- Carte des hubs.
- Classement des hubs.
- Mesures de centralité.
- Hiérarchie des nœuds.

### F. Epidemiology

- Cas.
- Décès.
- Incidence.
- Létalité.
- Rt lorsque disponible.
- Séries temporelles.
- Distribution territoriale.

### G. Risk Intelligence

- Risque local.
- Pression d'importation.
- Potentiel de diffusion.
- Risque combiné.
- Classement territorial.

### H. Surveillance Planning

- Structures sanitaires.
- Accessibilité.
- Couverture.
- Population desservie.
- Scénarios de localisation des services.

### I. Monitoring

- Historique des KPI.
- Changements de mobilité.
- Changements épidémiologiques.
- Alertes analytiques.
- Rapports périodiques.

Tous les modules doivent partager les mêmes filtres géographiques et temporels.

---

# 9. EXIGENCES DE QUALITÉ SCIENTIFIQUE

Le développement doit intégrer des mécanismes de validation scientifique.

## 9.1. Validation des réseaux

- Vérifier la topologie.
- Détecter les tronçons déconnectés.
- Identifier les géométries invalides.
- Vérifier les distances.
- Vérifier les connexions village-réseau.
- Documenter les hypothèses de déplacement.

## 9.2. Validation des flux

Lorsque des données observées existent :

- Comparer les flux estimés aux flux observés.
- Calculer MAE.
- Calculer RMSE.
- Calculer MAPE lorsque pertinent.
- Évaluer la corrélation.
- Réaliser une validation temporelle ou spatiale.

Éviter d'utiliser uniquement des mesures de corrélation pour valider un modèle gravitaire.

## 9.3. Validation des indicateurs de risque

- Tester différentes pondérations.
- Effectuer une analyse de sensibilité.
- Comparer les résultats avec les tendances épidémiologiques observées.
- Évaluer les performances prédictives lorsque des données historiques suffisantes existent.
- Documenter les incertitudes.

## 9.4. Gestion des données manquantes

Ne jamais remplacer automatiquement une valeur manquante par zéro.

Distinguer :

- Absence réelle d'événement.
- Donnée non collectée.
- Donnée non disponible.
- Donnée non applicable.
- Valeur estimée.

## 9.5. Protection des données

- Utiliser des données agrégées pour les analyses de mobilité.
- Ne pas développer de suivi individuel des déplacements.
- Limiter les accès aux données sensibles.
- Éviter la publication de petits effectifs susceptibles de permettre une réidentification.
- Conserver les journaux d'importation et de modification.
- Respecter les règles de confidentialité et de gouvernance des données.

---

# 10. GESTION DES IMPORTS ET ACTUALISATION

Cette fonctionnalité est fondamentale.

La plateforme doit disposer d'un espace nommé :

**DATA MANAGEMENT**

Il doit permettre :

1. D'importer un fichier CSV.
2. D'importer un fichier Excel.
3. De visualiser les premières lignes.
4. D'associer les colonnes du fichier aux variables attendues.
5. De sélectionner la période des données.
6. De sélectionner la maladie concernée.
7. De vérifier les identifiants géographiques.
8. De visualiser les erreurs.
9. De valider l'import.
10. D'actualiser les analyses.

### Historique des imports

Chaque import doit être enregistré avec :

- Identifiant de l'import.
- Nom du fichier.
- Date d'importation.
- Période couverte.
- Type de données.
- Maladie.
- Nombre d'observations.
- Nombre de doublons.
- Nombre d'erreurs.
- Statut de validation.
- Utilisateur ayant effectué l'import.

### Actualisation des résultats

La plateforme doit recalculer automatiquement :

- Les KPI épidémiologiques.
- Les indicateurs de risque.
- Les indicateurs de surveillance.
- Les séries temporelles.

Les résultats antérieurs doivent être conservés afin de permettre des comparaisons temporelles et une reproductibilité des analyses.

---

# 11. LIVRABLES ATTENDUS

Le LLM chargé du développement doit produire :

1. Une application fonctionnelle.
2. Une base de données géospatiale structurée.
3. Un module d'importation géographique.
4. Un module d'importation épidémiologique.
5. Un moteur de construction des réseaux.
6. Un moteur de calcul des poids des tronçons.
7. Un moteur de modélisation gravitaire.
8. Un moteur d'analyse des hubs.
9. Un moteur d'analyse épidémiologique.
10. Un moteur de calcul des indices de risque.
11. Un module de planification des services sanitaires.
12. Un tableau de bord interactif.
13. Un système de monitoring.
14. Un système d'exportation des résultats.
15. Une documentation technique.
16. Une documentation méthodologique.
17. Des tests unitaires et fonctionnels.

---

# 12. DIRECTIVES D'EXÉCUTION POUR LE LLM

Tu es chargé d'agir comme un ingénieur logiciel senior spécialisé en géomatique, analyse de réseaux, modélisation de mobilité humaine, épidémiologie spatiale et développement d'applications décisionnelles.

Tu dois construire cette plateforme de manière professionnelle.

### Règle 1 — Ne pas produire une simple démonstration

L'objectif est de développer une véritable application fonctionnelle.

Ne pas produire uniquement une maquette graphique, des cartes statiques ou des scripts isolés.

### Règle 2 — Respecter l'architecture

Respecter la séparation des modules.

Chaque fonction analytique doit être indépendante, testable et réutilisable.

### Règle 3 — Ne pas inventer de données

Si une donnée n'est pas disponible, prévoir un mécanisme d'importation.

Ne jamais créer des valeurs fictives pour faire fonctionner artificiellement les tableaux de bord.

### Règle 4 — Ne pas utiliser les centroïdes

Les villages doivent être les unités spatiales de mobilité.

Les analyses administratives doivent être obtenues par agrégation des données villageoises.

### Règle 5 — Construire les analyses de façon reproductible

Tous les calculs doivent être documentés.

Les paramètres des modèles doivent être enregistrés.

Les résultats doivent pouvoir être reproduits à partir des données et des paramètres utilisés.

### Règle 6 — Prévoir une gestion robuste des erreurs

L'application ne doit pas s'arrêter brutalement lorsqu'un fichier contient des colonnes manquantes ou des géométries invalides.

Afficher les erreurs, expliquer leur origine et proposer des corrections.

### Règle 7 — Développer progressivement

Ne pas essayer de construire tous les modules simultanément.

Respecter l'ordre de développement suivant :

**Étape 1 : Fondations géographiques et base de données.**

**Étape 2 : Construction et validation des réseaux.**

**Étape 3 : Analyse de mobilité et modèle gravitaire.**

**Étape 4 : Identification des hubs.**

**Étape 5 : Importation et analyse épidémiologique.**

**Étape 6 : Intégration mobilité-épidémiologie et calcul des risques.**

**Étape 7 : Planification de la surveillance.**

**Étape 8 : Monitoring et tableau de bord final.**

Chaque étape doit être testée avant de passer à la suivante.

### Règle 8 — Ne pas complexifier inutilement

Privilégier des méthodes scientifiques éprouvées.

Ne pas introduire des algorithmes d'intelligence artificielle ou des modèles complexes sans justification méthodologique et sans données suffisantes.

### Règle 9 — Interface professionnelle

Construire une interface claire, sobre et intuitive.

Les cartes doivent être interactives.

Les filtres doivent fonctionner.

Les graphiques doivent être liés aux données réelles.

Les résultats doivent être exportables.

### Règle 10 — Transparence scientifique

Chaque indicateur doit disposer :

- D'un nom.
- D'une définition.
- D'une formule.
- D'une unité.
- D'une source.
- D'une fréquence de calcul.
- D'une interprétation.
- D'une indication de disponibilité et de qualité.

---

# 13. CRITÈRES DE VALIDATION FINALE

La plateforme ne sera considérée comme opérationnelle que si les tests suivants sont réussis.

| Test | Résultat attendu |
|---|---|
| Import des huit provinces | Réussi |
| Import des zones de santé | Réussi |
| Import des aires de santé | Réussi |
| Import des villages | Réussi |
| Rattachement des villages aux réseaux | Validé |
| Construction du graphe | Validée |
| Calcul des poids des tronçons | Validé |
| Construction des matrices OD | Validée |
| Modélisation gravitaire | Validée |
| Identification des hubs | Validée |
| Import épidémiologique | Réussi |
| Calcul des KPI épidémiologiques | Validé |
| Calcul des indices de risque | Validé |
| Actualisation après nouvel import | Réussie |
| Affichage cartographique | Réussi |
| Export des résultats | Réussi |
| Conservation de l'historique | Réussie |

---

# 14. RÉSULTAT FINAL ATTENDU

À la fin du développement, l'utilisateur doit disposer d'une plateforme capable de répondre aux questions suivantes :

**Concernant la population :**
- Où se trouve la population ?
- Comment est-elle répartie entre les villages, les aires et les zones de santé ?
- Quelle proportion est accessible par les réseaux disponibles ?

**Concernant les réseaux :**
- Quels sont les principaux axes de mobilité ?
- Quels tronçons ont les poids les plus importants ?
- Quels sont les tronçons les plus coûteux en temps de déplacement ?
- Quelles localités sont faiblement connectées ?

**Concernant la mobilité :**
- Quels sont les principaux flux entre les villages ?
- Quelles sont les destinations les plus fréquentées ?
- Comment les flux évoluent-ils dans le temps ?
- Quels territoires dépendent le plus des échanges extérieurs ?

**Concernant les hubs :**
- Quels sont les principaux hubs ?
- Quelle est leur importance dans le réseau ?
- Quelles aires et zones de santé sont desservies par ces hubs ?

**Concernant l'épidémiologie :**
- Quelles zones présentent une transmission importante ?
- Quelles zones sont fortement connectées aux territoires affectés ?
- Où existe-t-il une pression potentielle d'importation ?
- Quels territoires présentent un potentiel élevé de diffusion ?

**Concernant la surveillance :**
- Quels territoires nécessitent un renforcement de la surveillance ?
- Quels services sont accessibles à la population ?
- Où existe-t-il des insuffisances de couverture ?
- Comment améliorer la distribution géographique des services sanitaires ?
- Comment évoluent les indicateurs après chaque actualisation des données ?

---

## INSTRUCTION FINALE

Construis cette plateforme comme un véritable outil opérationnel de surveillance et d'intelligence épidémiologique spatiale pour la République démocratique du Congo.

La priorité est de produire un système scientifiquement rigoureux, géographiquement précis, actualisable, transparent et capable de fonctionner avec des données hétérogènes.

La plateforme doit permettre de passer de la connaissance des réseaux de mobilité à l'analyse de la situation épidémiologique, puis à l'aide à la décision pour la surveillance sanitaire.

Ne considère pas le projet comme terminé lorsque l'interface graphique est construite. Le projet sera terminé lorsque les modules analytiques, les imports, les calculs, les validations, les cartes et les actualisations fonctionneront réellement de bout en bout.

Commence par examiner l'environnement de développement, proposer l'architecture technique définitive, créer la structure des dossiers et développer les fondations géographiques. Procède ensuite module par module, en exécutant les tests et en documentant chaque étape.

**Nom officiel du projet : EPIDEMIC MOBILITY INTELLIGENCE PLATFORM (EMIP).**