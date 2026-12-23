// Rend chaque onglet du tableau de bord hors navigateur et signale toute valeur mal formée.
// Les scripts de la page sont évalués comme dans un navigateur (sans système de modules).
// Usage : node tests/render_page.cjs <dossier app> <emip_data.js>
const fs = require("fs"), path = require("path"), vm = require("vm");
const app = path.resolve(process.argv[2]);
const w = {console, Intl, Date, Math, JSON, Set, Map, Array, Object, String, Number, isNaN, parseInt, parseFloat, setTimeout};
w.window = w;
vm.createContext(w);
for (const f of [path.join(app, "lib", "d3.min.js"), path.resolve(process.argv[3]), path.join(app, "emip.js")]) vm.runInContext(fs.readFileSync(f, "utf8"), w, {filename: f});
const D = w.EMIP_DATA, page = w.EMIP_PAGE;
// cartes du réseau : les fichiers de zone sont lus comme la page le ferait à la demande (toutes, ou celles de EMIP_ZONES)
const cartes = (D.network && D.network.maps) || {}, voulues = (process.env.EMIP_ZONES || "").split(",").filter(Boolean);
const zonesCarte = (voulues.length ? voulues : Object.keys(cartes).slice(0, 3)).filter((z) => cartes[z]);
for (const z of zonesCarte) { const f = path.join(path.dirname(path.resolve(process.argv[3])), "reseau", cartes[z].file); vm.runInContext(fs.readFileSync(f, "utf8"), w, {filename: f}); }
// carte d'ensemble des flux, si l'affectation a tourné
const ensemble = D.network && D.network.flows && D.network.flows.overview;
if (ensemble) { const f = path.join(path.dirname(path.resolve(process.argv[3])), "reseau", ensemble.file); vm.runInContext(fs.readFileSync(f, "utf8"), w, {filename: f}); }
// itinéraires entre zones (départ et arrivée), si les paires sont calculées : mêmes zones que les cartes, sinon les premières du fichier
const od = (D.network && D.network.flows && D.network.flows.od) || null;
const zonesOD = od ? (zonesCarte.filter((z) => od[z]).length ? zonesCarte.filter((z) => od[z]) : Object.keys(od).slice(0, 2)) : [];
const provinceDe = (id) => { const l = D.population ? D.population.zones.find((x) => x[0] === id) : null; return l ? l[2] : ""; };
// … et toutes les zones de la province de la première, pour rendre un choix par province (la page lit alors les itinéraires de chacune)
const provOD = zonesOD.length ? provinceDe(zonesOD[0]) : "", zonesProvOD = od && D.population && provOD ? D.population.zones.filter((x) => x[2] === provOD && od[x[0]]).map((x) => x[0]) : [];
for (const z of new Set(zonesOD.concat(zonesProvOD))) { const f = path.join(path.dirname(path.resolve(process.argv[3])), "od", od[z].file); vm.runInContext(fs.readFileSync(f, "utf8"), w, {filename: f}); }
// axes entre zones (distance parcourue, ponts, rivières), s'ils sont calculés : le réseau des axes et l'arbre de quelques zones de départ, lus comme la page le ferait
const AX = (D.network && D.network.axes) || null;
const zoneRepli = AX && AX.alt && AX.alt.length ? AX.ids[AX.alt[0][0]] : null;                      // une zone qui a une localité de repli, s'il y en a
const zonesAxe = AX ? [...new Set(zonesOD.filter((z) => AX.files[z]).concat(AX.ids.slice(0, 2), zoneRepli ? [zoneRepli] : []))] : [];
const clesAxe = AX ? Object.keys(AX.files).filter((k) => zonesAxe.some((z) => k === z || k.indexOf(z + "~") === 0)) : [];      // la localité principale de ces zones, et leurs localités de repli
if (AX) for (const f of [AX.index].concat(clesAxe.map((k) => AX.files[k]))) { const c = path.join(path.dirname(path.resolve(process.argv[3])), "axes", f); vm.runInContext(fs.readFileSync(c, "utf8"), w, {filename: c}); }
const zone = D.population && D.population.zones.find((z) => z[2] === D.meta.provinces[0]);
const etats = [{}, {province: D.meta.provinces[0]}, {province: D.meta.provinces[0], zone: zone ? zone[0] : ""}, {w0: 2, w1: 5}, {popMeasure: "density", epiMeasure: "alerts", matrix: "0", mobZone: "0"},
               {resVue: "vitesse"}, {resVue: "eloignes", province: D.meta.provinces[D.meta.provinces.length - 1]}, {resVue: "flux", province: D.meta.provinces[D.meta.provinces.length - 1]},
               {pcVue: "dispositif", pcCarte: "part"}, {pcVue: "alertes", pcAlerte: "positive"}, {pcVue: "qualite"}, {pcVue: "alertes", province: D.meta.provinces[0]},
               {pcVue: "activite", pcW0: 1, pcW1: 2, pcMesure: "taux"}, {pcVue: "dispositif", province: D.meta.provinces[0], zone: zone ? zone[0] : ""},
               {resMode: "od"}, {resMode: "od", province: D.meta.provinces[0]},
               {mobMesure: "c:betweenness", mobNb: "tous", hubMesure: "betweenness"}, {mobMesure: "solde", mobNb: "200", hubMesure: "weighted_degree", province: D.meta.provinces[0]},
               {mobMesure: "c:degree", hubMesure: "degree", matrix: "0"}, {zone: zone ? zone[0] : "", mobLiens: "arrivees", hubMesure: "closeness"},
               {zone: zone ? zone[0] : "", mobMesure: "echanges", mobLiens: "departs"}, {mobZone: "0", mobMesure: "c:eigenvector", hubMesure: "hci"},
               {popBloc: "zones", popMeasure: "density"}, {popBloc: "aires", province: D.meta.provinces[0]}, {popBloc: "source", popMeasure: "women"}, {popBloc: "provinces"},
               {pcBloc: "dispositif/equipementetrapportagedespointscarteettableau"}, {pcBloc: "emplacements/emplacementsproposescarteettableau", pcNb: "50"},
               {pcBloc: "emplacements/partdufluxcapteeselonlenombredepoints", province: D.meta.provinces[0]}, {pcBloc: "qualite/fichierslus", pcPoint: "x"},
               {risMesure: "importation", risBloc: "investiguer"}, {risMesure: "local", risBloc: "evolution", province: D.meta.provinces[0]}, {risMesure: "diffusion", risBloc: "sensibilite"},
               {risBloc: "zones"}, {risBloc: "aires", zone: zone ? zone[0] : ""}, {risMesure: "importation", risBloc: "origines", zone: zone ? zone[0] : ""}, {risBloc: "methode", risMesure: "inconnue"},
               {resOuverts: "flux_zones,flux_provinces,provinces,zones,classes"},
               {pcMode: "proposes"}, {pcMode: "proposes", pcNb: "50", province: D.meta.provinces[0]}, {pcMode: "proposes", zone: zone ? zone[0] : ""}, {pcMode: "inconnue"},
               {risVue: "placer"}, {risVue: "placer", pcNb: "50", province: D.meta.provinces[0]}, {risVue: "placer", risCouches: "aucune", zone: zone ? zone[0] : ""}, {fond: "osm"}, {fond: "google", risVue: "placer"},
               {pcBloc: "phares/indicateurspharesetcartedespoints"}, {pcBloc: "phares/indicateurspharesetcartedespoints", province: D.meta.provinces[0], zone: zone ? zone[0] : ""}, {pcVue: "phares", pcW0: 1, pcW1: 2}];
if (D.checkpoints && D.checkpoints.registry) for (const p of D.checkpoints.registry.points.slice(0, 6)) etats.push({pcPoint: page.pcId(p)}, {pcPoint: page.pcId(p), province: p.p, zone: p.z || ""});      // fiche d'un point, avec et sans filtres
const sansFichier = od && D.population ? (D.population.zones.find((x) => !od[x[0]]) || [null])[0] : null;                      // une zone sans aucun flux publié, s'il y en a
const sansPaire = (z) => { const voisins = new Set(w.EMIP_OD[z].p.map((p) => p[0])); return (Object.keys(od).find((x) => x !== z && !voisins.has(x)) || null); };   // une zone sans flux publié avec z
for (const z of zonesOD) {
  const p = w.EMIP_OD[z].p;
  etats.push({resMode: "od", odA: z}, {resMode: "od", zone: z, odSens: "depart"}, {resMode: "od", odA: z, odB: p[0][0]}, {resMode: "od", odA: z, odB: p[p.length - 1][0], odSens: "arrivee"});
  etats.push({resMode: "od"}, {resMode: "od", odPA: provinceDe(z)}, {resMode: "od", odPB: provinceDe(z), odSens: "arrivee"}, {resMode: "od", odA: z, odPB: provinceDe(p[0][0])}, {resMode: "od", odB: z},
             {resMode: "od", odB: z, odPA: provinceDe(p[0][0]), odSens: "depart"}, {resMode: "od", zone: z, odPA: provinceDe(z)}, {resMode: "od", odA: sansFichier || z}, {resMode: "od", odA: z, odB: sansPaire(z) || p[0][0]});
  // choix par province des deux côtés, et affichage « Distance » : sans zone, depuis une zone, vers une zone, pour une paire avec ou sans flux publié
  etats.push({resMode: "od", odPA: provinceDe(z), odPB: provinceDe(z)}, {resMode: "od", odPA: provinceDe(z), odPB: provinceDe(p[0][0]), odSens: "depart"}, {resMode: "od", province: provinceDe(z), odSens: "arrivee"},
             {resMode: "od", odAff: "distance"}, {resMode: "od", odAff: "distance", odPA: provinceDe(z), odPB: provinceDe(z)}, {resMode: "od", odAff: "distance", odA: z}, {resMode: "od", odAff: "distance", odA: z, odSens: "depart"},
             {resMode: "od", odAff: "distance", odB: z, odSens: "arrivee"}, {resMode: "od", odAff: "distance", odA: z, odB: p[0][0]}, {resMode: "od", odAff: "distance", odA: z, odPB: provinceDe(p[0][0])},
             {resMode: "od", odAff: "distance", odA: sansFichier || z, odB: sansPaire(z) || p[0][0]}, {resMode: "od", odAff: "distance", zone: z}, {resMode: "od", odAff: "inconnu", odA: z});
}
if (AX) {                                        // affichage « Distance » avec les axes : paire reliée (tracé lu ou non), paire sans axe, zone dont la localité retenue n'est pas la plus peuplée
  const a0 = zonesAxe[0], relie = AX.ids.find((x) => x !== a0 && page.axePaire(D, a0, x).relie), coupe = AX.ids.find((x) => x !== a0 && !page.axePaire(D, a0, x).relie);
  const autre = AX.ids.find((x) => !page.axeLieu(D, x).plusPeuplee), nonLue = AX.ids.find((x) => zonesAxe.indexOf(x) < 0);
  for (const e of [{odA: a0}, {odB: a0}, relie ? {odA: a0, odB: relie} : null, relie ? {odA: relie, odB: a0} : null, coupe ? {odA: a0, odB: coupe} : null, autre ? {odA: a0, odB: autre} : null, autre ? {odA: autre} : null,
                   nonLue && relie ? {odA: nonLue, odB: a0} : null, {odPA: D.meta.provinces[0]}, {}]) if (e) etats.push(Object.assign({resMode: "od", odAff: "distance"}, e));
}
for (const z of zonesCarte) {
  const aire = w.EMIP_RESEAU[z].aires[0][0];
  etats.push({zone: z}, {zone: z, aire: aire, resMesure: "population"}, {zone: z, resMesure: "temps"}, {zone: z, aire: aire, resMesure: "classe"}, {zone: z, resMesure: "vitesse"},
             {zone: z, resMesure: "fluxZone"}, {zone: z, aire: aire, resMesure: "flux"});
}
const bilan = {onglets: 0, defauts: [], textes: {}, cartes: {}};
const ONGLETS = page.TABS.map((t) => t[0]).concat(["population", "epidemio"]);      // anciennes adresses : « population » est rendue comme le sous-bouton Population, « epidemio » (onglet retiré le 21/12) comme la Vue d'ensemble
for (const onglet of ONGLETS) {
  for (const e of etats) {
    const r = page.rendre(D, Object.assign(page.etatInitial(), e, {tab: onglet}));
    bilan.onglets += 1;
    for (const partie of ["entete", "onglets", "filtres", "page", "pied"]) {
      if (/\bNaN\b|undefined|\[object Object\]|Infinity/.test(r[partie])) bilan.defauts.push(onglet + "/" + partie + "/" + JSON.stringify(e));
    }
    if (/page préparée le|ne quitte cet ordinateur|sources : GRID3/.test(r.entete + r.onglets + r.filtres + r.page + r.pied)) bilan.defauts.push(onglet + "/ancien pied de page/" + JSON.stringify(e));
    // boutons de choix du fichier de mobilité et note « Fichier : … » de l'onglet Mobilité : retirés le 21/12, ils ne doivent revenir dans aucun onglet
    if (/data-etat="matrix"|· référence</.test(r.page) || (onglet === "mobilite" && /class="vm-note">Fichier : /.test(r.page))) bilan.defauts.push(onglet + "/choix ou note du fichier de mobilité/" + JSON.stringify(e));
    if (!Object.keys(e).length) bilan.textes[onglet] = r.page;
    if (!Object.keys(e).length && onglet === "apercu") {
      bilan.entete = r.entete;
      bilan.enteteLogo = page.rendre(Object.assign({}, D, {meta: Object.assign({}, D.meta, {logo: "assets/embleme.png"})}), page.etatInitial()).entete;   // avec l'emblème déposé
      bilan.noteApercu = /Seules des valeurs calculées/.test(r.page);          // note de bas d'onglet retirée le 21/12 : doit rester absente
      bilan.modulesApercu = /État des modules/.test(r.page);                    // retiré de la Vue d'ensemble le 19/12 : doit rester absent
      page.tableModules(D, "modules"); bilan.csv = page.csv("modules").split("\n").length;      // l'export CSV, vérifié sur le tableau des modules construit à part
    }
  }
}
if (D.epi) {
  const e = page.epiAgg(D, page.etatInitial());
  bilan.total = e.tot; bilan.soins = {adm: e.soins.adm, sorties: e.soins.sorties};
  const c = page.comparaison(D, page.etatInitial(), false);
  bilan.comparaison = c && {lignes: c.lignes, periodes: c.periodes};
}
for (const z of zonesCarte) {
  bilan.cartes[z] = {aires: page.chargeAires(w.EMIP_RESEAU[z]), troncons: page.decoder(w.EMIP_RESEAU[z]).map((e) => [e.a, e.L, e.T, e.P, e.N, e.xy.length / 2, e.F, e.Fz]),
                     page: page.rendre(D, Object.assign(page.etatInitial(), {tab: "reseau", zone: z})).page};
}
if (ensemble) {
  const tous = page.decoderFlux(w.EMIP_FLUX), maximum = tous.reduce((m, e) => Math.max(m, e.F), 0);
  bilan.flux = {n: tous.length, ensemble: page.fluxEnsemble(w.EMIP_FLUX).length, maximum, troncons: tous.slice(0, 50).map((e) => [e.p, e.F, e.L, e.xy.length / 2]), classes: page.classesFlux(maximum).libelles,
                selection: (({departs, arrivees, part, kmFlux, max, transit, sansFlux}) => ({departs, arrivees, part, kmFlux, max, transit, sansFlux}))(page.selectionFlux(D, page.etatInitial()))};
} else bilan.flux = null;
// ligne unique d'indicateurs de l'onglet Réseau : ensemble, première province, première zone
const ligne = (plus) => page.ligneReseau(D, Object.assign(page.etatInitial(), {tab: "reseau"}, plus || {})).map((c) => [c.l, c.v == null ? null : c.v, c.v == null ? c.vide : c.d]);
bilan.ligne = D.network ? {ensemble: ligne(), province: ligne({province: D.meta.provinces[0]}), zone: zone ? ligne({zone: zone[0]}) : null,
                           cartes: (page.rendre(D, Object.assign(page.etatInitial(), {tab: "reseau"})).page.split('<div class="vm-kpis"')[1] || "").split('class="vm-kpi"').length - 1,
                           lignes: page.rendre(D, Object.assign(page.etatInitial(), {tab: "reseau"})).page.split('<div class="vm-kpis"').length - 1} : null;
// tableaux repliés en bas de l'onglet Réseau : des boutons tant qu'on ne clique pas, un tableau par bouton ouvert
const replis = (plus) => {
  const h = page.rendre(D, Object.assign(page.etatInitial(), {tab: "reseau"}, plus || {})).page, bas = h.slice(h.indexOf('class="vm-card vm-repli"'));
  return {boutons: [...h.matchAll(/class="vm-repli-b" data-etat="resOuverts" data-valeur="([^"]+)" aria-expanded="(true|false)">([^<]*)</g)].map((m) => [m[1], m[2] === "true", m[3]]),
          tableaux: h.indexOf('class="vm-card vm-repli"') < 0 ? 0 : bas.split("<table").length - 1, apres: h.indexOf('class="vm-card vm-repli"') > h.lastIndexOf('class="vm-kpis"'),
          textes: h.split('<p class="vm-kpi-d"').length - 1 + h.split('<p class="vm-note"').length - 1};
};
bilan.replis = D.network ? {ferme: replis(), un: replis({resOuverts: page.basculer("", "zones")}), tous: replis({resOuverts: "flux_zones,flux_provinces,provinces,zones,classes"}),
                            province: replis({province: D.meta.provinces[0], resOuverts: "flux_zones,flux_provinces,provinces,zones,classes"})} : null;
// boutons de vue de la carte par zone : par défaut, et avec une ancienne valeur d'état qui n'existe plus
const boutonsVue = (plus) => [...page.rendre(D, Object.assign(page.etatInitial(), {tab: "reseau"}, plus || {})).page.matchAll(/data-etat="resVue" data-valeur="([^"]+)" aria-pressed="(true|false)"/g)].map((m) => m[1] + (m[2] === "true" ? "*" : ""));
bilan.vues = D.network ? {defaut: boutonsVue(), vitesse: boutonsVue({resVue: "vitesse"}), ancienne: boutonsVue({resVue: "longueur"})} : null;
// « Départ et arrivée » : les quatre listes (province et zone de départ, province et zone d'arrivée), les trois sens, et ce que montre la carte selon le choix
bilan.odChoix = null;
if (zonesOD.length) {
  const listes = (h) => [...h.matchAll(/<label>([^<]*)<select data-etat="(od[A-Z]+)">([\s\S]*?)<\/select>/g)].map((m) => [m[2], m[1], m[3].split("<option").length - 1, (m[3].match(/ selected>([^<]*)</) || [])[1] || null,
    [...m[3].matchAll(/<optgroup label="([^"]*)"/g)].map((g) => g[1])]);
  const vue = (plus) => { const h = page.rendre(D, Object.assign(page.etatInitial(), {tab: "reseau", resMode: "od"}, plus || {})).page;
    const boutons = (cle) => [...h.matchAll(new RegExp('data-etat="' + cle + '" data-valeur="([a-z]+)" aria-pressed="(true|false)"', "g"))].map((m) => m[1] + (m[2] === "true" ? "*" : ""));
    const table = (h.match(/<h2>(Zones? d(?:'arrivée|e départ)|Flux publiés entre zones de départ et zones d'arrivée|Distance par la route entre zones de santé)<\/h2>[\s\S]*?<table[\s\S]*?<\/table>/) || [""])[0];
    return {listes: listes(h), ensemble: h.indexOf('id="carte-flux"') >= 0, routes: h.indexOf('id="carte-od"') >= 0, sens: boutons("odSens"), affichage: boutons("odAff"),
            titre: (h.match(/<h2>((?:Routes empruntées|Départ et arrivée|Distance par la route —)[^<]*)<\/h2>/) || [null, null])[1], note: (h.match(/<p class="vm-note"[^>]*>([^<]*)</) || [null, null])[1],
            tableau: (table.match(/<h2>([^<]*)<\/h2>/) || [null, null])[1], entetes: [...table.matchAll(/<th class="n?">([^<]*)</g)].map((m) => m[1]), lignes: table ? table.split("<tr>").length - 2 : 0,
            premiere: [...(table.split("<tbody><tr>")[1] || "").split("</tr>")[0].matchAll(/<td class="n?">([^<]*)</g)].map((m) => m[1]),
            carte: (h.match(/aria-label="Carte : ([^"]*)"/) || [null, null])[1], cerclee: h.indexOf("zone choisie</span>") >= 0, sansChemin: h.indexOf("aucun chemin par la route</span>") >= 0}; };
  const z0 = zonesOD[0], p0 = w.EMIP_OD[z0].p[0][0], autre = sansPaire(z0);
  bilan.odChoix = {sans: vue(), provinceDepart: vue({odPA: provinceDe(z0)}), provinceArrivee: vue({odPB: provinceDe(p0)}), depart: vue({odA: z0}), departEtProvince: vue({odA: z0, odPB: provinceDe(p0)}),
                   paire: vue({odA: z0, odB: p0, odSens: "arrivee"}), arrivee: vue({odB: z0}), filtreZone: vue({zone: z0}), filtreZonePuisProvince: vue({zone: z0, odPA: provinceDe(z0)}),
                   sansFichier: sansFichier ? vue({odA: sansFichier}) : null, sansPaire: autre ? vue({odA: z0, odB: autre}) : null,
                   ligneArrivee: ligne({resMode: "od", odB: z0}),
                   provinces: vue({odPA: provinceDe(z0), odPB: provinceDe(p0)}), provinceFiltre: vue({province: provinceDe(z0)}), provinceVersZone: vue({odPA: provinceDe(p0), odB: z0}),
                   ligneProvinces: ligne({resMode: "od", odPA: provinceDe(z0), odPB: provinceDe(p0)}),
                   distance: {sans: vue({odAff: "distance"}), provinces: vue({odAff: "distance", odPA: provinceDe(z0), odPB: provinceDe(p0)}), depart: vue({odAff: "distance", odA: z0}),
                              departSens: vue({odAff: "distance", odA: z0, odSens: "depart"}), arrivee: vue({odAff: "distance", odB: z0, odSens: "arrivee"}), paire: vue({odAff: "distance", odA: z0, odB: p0}),
                              departEtProvince: vue({odAff: "distance", odA: z0, odPB: provinceDe(p0)}), sansPaire: autre ? vue({odAff: "distance", odA: z0, odB: autre}) : null}};
}
// distance et temps par la route entre toutes les zones : valeurs lues par la page, symétrie, ligne d'indicateurs d'une paire avec et sans flux publié
bilan.distance = null;
if (D.network && D.network.distances) {
  const T = D.network.distances, a = zonesOD.length ? zonesOD[0] : T.ids[0], b = zonesOD.length ? w.EMIP_OD[a].p[0][0] : T.ids[1], autre = zonesOD.length ? sansPaire(a) : null;
  bilan.distance = {zones: T.ids.length, paires: T.km.length, reliees: T.km.filter((x) => x != null).length, a, b, paire: page.distPaire(D, a, b), retour: page.distPaire(D, b, a), soi: page.distPaire(D, a, a),
                    inconnue: page.distPaire(D, a, "zone-inconnue"), ligne: zonesOD.length ? ligne({resMode: "od", odA: a, odB: b}) : null, autre,
                    paireSansFlux: autre ? page.distPaire(D, a, autre) : null, ligneSansFlux: autre ? ligne({resMode: "od", odA: a, odB: autre}) : null,
                    sansFichier: sansFichier ? {zone: sansFichier, paire: page.distPaire(D, a, sansFichier), ligne: ligne({resMode: "od", odA: a, odB: sansFichier})} : null};
}
// axe le plus court entre deux zones (demande du 21/12) : valeurs lues par la page, tracé reconstitué, ligne d'indicateurs, fiche, carte ; paire sans axe : tout reste manquant
bilan.axes = null;
if (AX) {
  const nomZ = (id) => { const l = D.population ? D.population.zones.find((x) => x[0] === id) : null; return l ? l[1] : id; };
  const hav = (x1, y1, x2, y2) => { const r = Math.PI / 180, h = Math.sin((y2 - y1) * r / 2) ** 2 + Math.cos(y1 * r) * Math.cos(y2 * r) * Math.sin((x2 - x1) * r / 2) ** 2; return 2 * 6371.0088 * Math.asin(Math.sqrt(h)); };
  const longueur = (xy) => { let km = 0; for (let k = 2; k < xy.length; k += 2) km += hav(xy[k - 2], xy[k - 1], xy[k], xy[k + 1]); return km; };
  const a = zonesAxe[0], b = AX.ids.find((x) => x !== a && page.axePaire(D, a, x).relie) || null, coupe = AX.ids.find((x) => x !== a && !page.axePaire(D, a, x).relie) || null;
  const vue = (plus) => page.rendre(D, Object.assign(page.etatInitial(), {tab: "reseau", resMode: "od", odAff: "distance"}, plus || {})).page;
  const texte = (h) => h.replace(/<[^>]*>/g, " ").replace(/&amp;/g, "&").replace(/&#39;/g, "'").replace(/\s+/g, " ").trim();
  const lire = (h) => { const table = (h.match(/<h2>(Zones? d(?:'arrivée|e départ)|Axe le plus court entre zones de santé)<\/h2>[\s\S]*?<table[\s\S]*?<\/table>/) || [""])[0];
    return {titre: (h.match(/<h2>(Axe le plus court par la route —[^<]*)<\/h2>/) || [null, null])[1], tableau: (table.match(/<h2>([^<]*)<\/h2>/) || [null, null])[1],
            entetes: [...table.matchAll(/<th class="n?">([^<]*)</g)].map((m) => m[1]), lignes: table ? table.split("<tr>").length - 2 : 0,
            premiere: [...(table.split("<tbody><tr>")[1] || "").split("</tr>")[0].matchAll(/<td class="n?">([^<]*)</g)].map((m) => m[1]),
            fiche: (h.match(/<ul class="vm-axe">([\s\S]*?)<\/ul>/) || [null, null])[1] == null ? null : [...h.match(/<ul class="vm-axe">([\s\S]*?)<\/ul>/)[1].matchAll(/<li>([\s\S]*?)<\/li>/g)].map((m) => texte(m[1])),
            grand: [...h.matchAll(/<div class="vm-axe-g"><span>([^<]*)<\/span><b>([^<]*)<\/b><small>([^<]*)<\/small>/g)].map((m) => [m[1], texte(m[2]), texte(m[3])]),      // chiffres de l'axe écrits en grand
            grandAvantCarte: h.indexOf('class="vm-axe-grand') < 0 || h.indexOf('<svg class="vm-carte"') < 0 ? null : h.indexOf('class="vm-axe-grand') < h.indexOf('<svg class="vm-carte"'),
            repli: (h.match(/<p class="vm-axe-repli">([\s\S]*?)<\/p>/) || [null, null])[1] == null ? null : texte(h.match(/<p class="vm-axe-repli">([\s\S]*?)<\/p>/)[1]),
            carte: (h.match(/aria-label="Carte : ([^"]*)"/) || [null, null])[1], trace: (h.match(/<path d="M[^"]*" fill="none" stroke="#b8301f" stroke-width="3.2"/g) || []).length,
            legende: /axe le plus court par la route<\/span>/.test(h), localites: [...h.matchAll(/<title>(Localité (?:de départ|d'arrivée|la plus peuplée)[^<]*)<\/title>/g)].map((m) => m[1]),
            attente: /id="axe-attente"/.test(h), notes: [...h.matchAll(/<p class="vm-note"[^>]*>([^<]*)</g)].map((m) => m[1]), sansAxe: h.indexOf("aucun axe par la route</span>") >= 0,
            ancien: /Villages reliés \(%\)|Distance par la route —/.test(h)}; };
  const trace = b ? page.axeTrace(D, a, b) : null, P = b ? page.axePaire(D, a, b) : null;
  // tous les axes des zones de départ lues : chaque paire reliée a un tracé, qui part de la localité de départ, arrive à celle d'arrivée et dont la longueur suit la distance parcourue
  let traces = 0, manquants = 0, ecartMax = 0, boutsMax = 0, plusLongue = 0, nomsFaux = 0;
  for (const z of zonesAxe) for (const x of AX.ids) {
    if (x === z) continue;
    const p = page.axePaire(D, z, x);
    if (!p.relie) { if (page.axeTrace(D, z, x)) manquants += 1; continue; }
    const t = page.axeTrace(D, z, x);
    if (!t || t.xy.length < 4) { manquants += 1; continue; }
    traces += 1;
    const km = longueur(t.xy), n = t.xy.length;
    ecartMax = Math.max(ecartMax, Math.abs(km - p.km) / Math.max(p.km, 1)); plusLongue = Math.max(plusLongue, km - p.km);
    boutsMax = Math.max(boutsMax, hav(t.xy[0], t.xy[1], p.de.lon, p.de.lat), hav(t.xy[n - 2], t.xy[n - 1], p.vers.lon, p.vers.lat));
    if (t.rivieres.length > p.rivieres || new Set(t.rivieres).size !== t.rivieres.length || t.rivieres.some((r) => !r)) nomsFaux += 1;
  }
  const nonLue = AX.ids.find((x) => zonesAxe.indexOf(x) < 0 && x !== a && page.axePaire(D, x, a).relie) || null;
  bilan.axes = {zones: AX.ids.length, paires: AX.km.length, reliees: AX.km.filter((x) => x != null).length, a, b, coupe, noms: [nomZ(a), b ? nomZ(b) : null, coupe ? nomZ(coupe) : null],
                paire: P, retour: b ? page.axePaire(D, b, a) : null, soi: page.axePaire(D, a, a), inconnue: page.axePaire(D, a, "zone-inconnue"), lieu: page.axeLieu(D, a), lieuInconnu: page.axeLieu(D, "zone-inconnue"),
                trace: trace ? {points: trace.xy.length / 2, km: longueur(trace.xy), debut: trace.xy.slice(0, 2), fin: trace.xy.slice(-2), rivieres: trace.rivieres} : null,
                retourTrace: b && page.axeTrace(D, b, a) ? page.axeTrace(D, b, a).xy.length / 2 : null,
                phrase: P ? page.axeRivieres(P, trace ? trace.rivieres : null) : null, phraseSansNoms: P ? page.axeRivieres(P, null) : null,
                ligne: b ? ligne({resMode: "od", odAff: "distance", odA: a, odB: b}) : null, ligneFlux: b ? ligne({resMode: "od", odA: a, odB: b}) : null, ligneDepart: ligne({resMode: "od", odAff: "distance", odA: a}),
                ligneCoupe: coupe ? ligne({resMode: "od", odAff: "distance", odA: a, odB: coupe}) : null, paireCoupe: coupe ? page.axePaire(D, a, coupe) : null, traceCoupe: coupe ? page.axeTrace(D, a, coupe) : null,
                vue: {sans: lire(vue()), depart: lire(vue({odA: a})), arrivee: lire(vue({odB: a})), paire: b ? lire(vue({odA: a, odB: b})) : null, coupe: coupe ? lire(vue({odA: a, odB: coupe})) : null,
                      nonLue: nonLue ? lire(vue({odA: nonLue, odB: a})) : null, flux: b ? lire(page.rendre(D, Object.assign(page.etatInitial(), {tab: "reseau", resMode: "od", odA: a, odB: b})).page) : null},
                tous: {departs: zonesAxe.length, traces, manquants, ecartMax, boutsMax, plusLongue, nomsFaux},
                repli: (() => {                 // axe de repli : la paire le dit, le tracé part de la localité de repli et la page l'écrit au-dessus de la carte
                  if (!zoneRepli) return null;
                  const x = AX.ids.find((y) => y !== zoneRepli && page.axePaire(D, zoneRepli, y).repli && page.axePaire(D, zoneRepli, y).de.repli);
                  if (!x) return null;
                  const p = page.axePaire(D, zoneRepli, x), t = page.axeTrace(D, zoneRepli, x), r = page.axePaire(D, x, zoneRepli);
                  return {a: zoneRepli, b: x, noms: [nomZ(zoneRepli), nomZ(x)], paire: p, retour: {km: r.km, vers: r.vers.nom, repli: r.repli}, principale: page.axeLieu(D, zoneRepli).nom,
                          trace: t ? {km: longueur(t.xy), debut: t.xy.slice(0, 2), fin: t.xy.slice(-2)} : null, vue: lire(vue({odA: zoneRepli, odB: x})),
                          tableau: lire(vue({odA: zoneRepli})).premiere, paires: Object.keys(AX.fallback_pairs).length};
                })(),
                methode: (() => { const m = page.metListe(D).find((x) => x.id === "axes"); return m ? {bouton: m.bouton, commandes: m.commandes, reglages: (m.blocs.find((q) => q[1] === "reglages") || [0, 0, []])[2].map((r) => [r[0], r[1], r[2]])} : null; })(),
                changees: AX.anchors.changed.length, coupees: AX.anchors.cut_off.length};
}
// onglet « Analyses » (demande du 23/12) : diagnostic des treize analyses, aucun résultat
bilan.analyses = (() => {
  const L = page.anaListe(D);
  if (!L.length) return null;
  const rendu = (v) => page.rendre(D, Object.assign(page.etatInitial(), {tab: "analyses"}, v || {}));
  const tout = rendu().page, un = rendu({anaVue: L[0].code}).page;
  return {n: L.length, codes: L.map((a) => a.code), etats: L.map((a) => a.status), menu: (tout.match(/<nav class="vm-met-menu"[\s\S]*?<\/nav>/)[0].match(/data-etat="anaVue"/g) || []).length,
          lignes: (tout.match(/class="vm-ana-ligne"/g) || []).length, libelles: [...tout.matchAll(/class="vm-kpi-l"[^>]*>([^<]*)</g)].map((m) => m[1]), valeurs: [...tout.matchAll(/class="vm-kpi-v"[^>]*>([^<]*)</g)].map((m) => m[1]),
          etiquettes: [...new Set([...tout.matchAll(/class="vm-ana-etat vm-ana-[a-z_]*">([^<]*)</g)].map((m) => m[1]))], filtres: rendu().filtres,
          detail: {blocs: [...un.matchAll(/<h2>([^<]*)<\/h2>/g)].map((m) => m[1]), nonLancee: un.indexOf("Analyse non lancée") >= 0, etat: (un.match(/class="vm-ana-etat vm-ana-[a-z_]*">([^<]*)</) || [0, null])[1]},
          details: L.filter((a) => rendu({anaVue: a.code}).page.indexOf("<h2>" + a.code + " — ") >= 0).length, inconnue: rendu({anaVue: "MOB_99"}).page === tout,
          faites: L.filter((a) => a.results).map((a) => { const p = rendu({anaVue: a.code}).page;       // analyses faites : résultats rendus pour chaque indicateur
            return {code: a.code, date: a.results.date, indicateurs: a.results.indicators.length, zones: Object.keys(a.results.zones).length, cartes: (p.match(/<svg/g) || []).length,
                    kpis: [...p.matchAll(/class="vm-kpi-v[^"]*"[^>]*>([^<]*)</g)].map((m) => m[1]), nonLancee: p.indexOf("Analyse non lancée") >= 0, blocs: [...p.matchAll(/<h2>([^<]*)<\/h2>/g)].map((m) => m[1]),
                    defauts: a.results.indicators.filter((i) => /undefined|NaN|\[object/.test(rendu({anaVue: a.code, anaInd: i.key}).page)).length}; })};
})();
bilan.od = null;
bilan.odProvince = null;
if (zonesOD.length) {
  bilan.od = {};
  const resume = (r) => ({max: r.max, km: r.km, fluxKm: r.fluxKm, troncons: Array.from(r.v).filter((x) => x > 0).length, flux: Array.from(r.v).filter((x) => x > 0).sort((a, b) => a - b).slice(-20)});
  for (const z of zonesOD) {
    const Z = w.EMIP_OD[z], b = Z.p[0][0], etat = (plus) => Object.assign(page.etatInitial(), {tab: "reseau", resMode: "od", odA: z}, plus || {});
    bilan.od[z] = {partenaires: Z.p.map((p) => p.slice(0, 6)), toutes: resume(page.odCalcul(w.EMIP_FLUX, D, etat())), paire: resume(page.odCalcul(w.EMIP_FLUX, D, etat({odB: b}))),
                   depart: resume(page.odCalcul(w.EMIP_FLUX, D, etat({odB: b, odSens: "depart"}))), arrivee: resume(page.odCalcul(w.EMIP_FLUX, D, etat({odB: b, odSens: "arrivee"}))),
                   page: page.rendre(D, etat({odB: b})).page, pageToutes: page.rendre(D, etat()).page, ligne: ligne({resMode: "od", odA: z, odB: b}), ligneToutes: ligne({resMode: "od", odA: z}),
                   ligneSens: ligne({resMode: "od", odA: z, odB: b, odSens: "depart"}),
                   inverseDepart: resume(page.odCalcul(w.EMIP_FLUX, D, {odB: z, odSens: "depart"})), inverseArrivee: resume(page.odCalcul(w.EMIP_FLUX, D, {odB: z, odSens: "arrivee"})),
                   inverseDeux: resume(page.odCalcul(w.EMIP_FLUX, D, {odB: z}))};
  }
  // choix par province : flux entre les zones de la province et toutes les zones, puis à l'intérieur de la province ; totaux par sens et flux sur les tronçons
  const etatP = (plus) => Object.assign(page.etatInitial(), {tab: "reseau", resMode: "od", odPA: provOD}, plus || {}), total = (plus) => { const r = page.odLignes(D, etatP(plus)); return r ? r.total : null; };
  const lecture = (plus) => { const L = page.odLecture(D, etatP(plus)); return {tout: L.tout, inverse: L.inverse, lues: L.ids.length, autres: L.autres.size}; };
  bilan.odProvince = {province: provOD, zones: zonesProvOD.length, lecture: lecture(), lectureInverse: lecture({odPA: "", odPB: provOD}), lectureTout: lecture({odPA: ""}),
                      versTout: {deux: total(), depart: total({odSens: "depart"}), arrivee: total({odSens: "arrivee"}), lignes: page.odLignes(D, etatP()).lignes.length, calcul: resume(page.odCalcul(w.EMIP_FLUX, D, etatP()))},
                      depuisTout: {deux: total({odPA: "", odPB: provOD}), depart: total({odPA: "", odPB: provOD, odSens: "depart"}), arrivee: total({odPA: "", odPB: provOD, odSens: "arrivee"})},
                      interne: {deux: total({odPB: provOD}), depart: total({odPB: provOD, odSens: "depart"}), arrivee: total({odPB: provOD, odSens: "arrivee"}), calcul: resume(page.odCalcul(w.EMIP_FLUX, D, etatP({odPB: provOD})))},
                      paires: page.odLignes(D, etatP()).lignes.map((l) => [l.depart, l.arrivee, l.aller, l.retour, l.poids])};
}
const detailDe = (h) => { const i = h.indexOf('data-etat="pcDetail"'); return i < 0 ? h : h.slice(h.indexOf("</section>", i) + 10); };      // onglet Points de contrôle : ce qui suit le bouton des tableaux détaillés
if (D.checkpoints) {
  const st0 = page.etatInitial(), C = D.checkpoints, vue = (v, plus) => detailDe(page.rendre(D, Object.assign(page.etatInitial(), {tab: "controle", pcVue: v}, plus || {})).page);
  bilan.controle = {semaines: C.weeks.length, activite: C.activity ? page.pcActivite(D, st0).tot : null, points: C.activity ? page.pcActivite(D, st0).nPoints : null,
                    alertes: C.alerts ? page.pcAlertes(D, st0).tot : null, registre: C.registry ? page.pcRegistre(D, st0).length : null,
                    pages: {activite: vue("activite"), dispositif: vue("dispositif"), alertes: vue("alertes"), qualite: vue("qualite")}};
} else bilan.controle = null;
// centralités : matrice de référence (sinon la première), mesures disponibles, premières zones, pages Mobilité et Hubs
bilan.hubs = null;
if (D.hubs && D.mobility.length) {
  const m = D.mobility.find((x) => x.reference) || D.mobility[0], C = page.centralites(D, m);
  if (C) {
    const parMesure = (cle) => C.zones.map((l) => [l[0], C._z[l[0]][cle]]).sort((a, b) => b[1] - a[1]).slice(0, 5);
    const vue = (onglet, plus) => page.rendre(D, Object.assign(page.etatInitial(), {tab: onglet}, plus || {})).page, zoneGraphe = C.zones[0][0];
    bilan.hubs = {matrice: m.name, zones: C.zones.length, mesures: C._dispo.map((c) => c[0]), pagerank: parMesure("pagerank"), intermediarite: parMesure("betweenness"),
                  rang: page.rangCentralite(C, "pagerank", parMesure("pagerank")[0][0]), valeurs: C._z,
                  pages: {mobilite: vue("mobilite"), zone: vue("mobilite", {zone: zoneGraphe}), arrivees: vue("mobilite", {zone: zoneGraphe, mobLiens: "arrivees"}), hubs: vue("hubs")}};
  }
}
// points de contrôle : chaque bloc de la liste déroulante est rendu seul, avec et sans filtres
bilan.blocs = null;
if (D.checkpoints || D.siting) {
  const vue = (plus) => page.rendre(D, Object.assign(page.etatInitial(), {tab: "controle"}, plus || {})).page, ferme = vue(), defaut = vue({pcDetail: "1"});
  const options = [...defaut.matchAll(/<option value="([a-z]+\/[^"]*)"( selected)?>([^<]*)</g)].map((m) => ({id: m[1], choisi: !!m[2], titre: m[3]}));
  const repli = (h) => (h.match(/data-etat="pcDetail" data-valeur="1" aria-expanded="([a-z]+)"/) || [null, null])[1];
  bilan.blocs = {options, pages: {}, repli: {ferme: repli(ferme), listeFermee: ferme.indexOf('data-etat="pcBloc"') >= 0, detailFerme: detailDe(ferme).length, ouvert: repli(defaut), listeOuverte: defaut.indexOf('data-etat="pcBloc"') >= 0,
                                             parBloc: options.length ? repli(vue({pcBloc: options[options.length - 1].id})) : null}};
  for (const o of options) {
    for (const plus of [{}, {province: D.meta.provinces[0]}, {province: D.meta.provinces[0], zone: zone ? zone[0] : ""}, {pcW0: 1, pcW1: 2}]) {
      const p = vue(Object.assign({pcBloc: o.id}, plus));
      bilan.onglets += 1;
      if (/\bNaN\b|undefined|\[object Object\]|Infinity/.test(p)) bilan.defauts.push("controle/" + o.id + "/" + JSON.stringify(plus));
      if (!Object.keys(plus).length) bilan.blocs.pages[o.id] = detailDe(p);
    }
  }
  if (D.checkpoints && D.checkpoints.registry) {
    const pts = D.checkpoints.registry.points, R = D.checkpoints.activity ? page.pcRapportage(D, page.etatInitial()) : null;
    bilan.blocs.dotation = pts.slice(0, 40).map((p) => [p.n, page.pcDotation(p)]);
    bilan.blocs.rapportage = R && {semaines: R.semaines, points: Object.keys(R.parPoint).length, exemples: Object.entries(R.parPoint).slice(0, 5).map(([k, x]) => [k, x.jours, x.nSem, x.part])};
  }
}
// tête de l'onglet Points de contrôle : indicateurs phares, carte dont les points se cliquent ; pour le point choisi, sa fiche et tous ses indicateurs
const titresDe = (h) => [...h.matchAll(/<h2>([^<]*)<\/h2>/g)].map((m) => m[1]), cartesDe = (h) => [...h.matchAll(/class="vm-kpi-l">([^<]*)<\/div><div class="vm-kpi-v[^"]*">([^<]*)</g)].map((m) => [m[1], m[2]]);
bilan.phares = null;
if (D.checkpoints && D.checkpoints.registry) {
  const vue = (plus) => page.rendre(D, Object.assign(page.etatInitial(), {tab: "controle"}, plus || {})).page, defaut = vue(), C = D.checkpoints, st0 = page.etatInitial();
  const clics = [...defaut.matchAll(/data-clic="1" data-etat="pcPoint" data-valeur="([^"]*)"/g)].map((m) => m[1].replace(/&quot;/g, '"').replace(/&lt;/g, "<").replace(/&gt;/g, ">").replace(/&amp;/g, "&"));
  const etatsDe = (h) => [...h.matchAll(/class="vm-etat vm-etat-([a-z]+)"><b>([^<]*)<\/b> : ([^<]*)</g)].map((m) => [m[2], m[3], m[1]]);
  const I = page.pcIndex(D), pts = C.registry.points, avecTout = (p) => { const e = I.parCle[page.pcCle(p)]; return p.lon != null && e && e.activite && e.alertes; };
  const exemple = pts.find((p) => p.st === true && avecTout(p)) || pts.find((p) => p.lon != null && p.st === true) || pts[0], fiche = vue({pcPoint: page.pcId(exemple)});
  const lignes = (h) => [...((h.split("Fiche du point")[1] || "").split("</table>")[0]).matchAll(/<tr><td class="">([^<]*)<\/td><td class="">([^<]*)</g)].map((m) => [m[1], m[2]]);
  const tableDe = (h, titre) => [...((h.split(titre)[1] || "").split("</table>")[0]).matchAll(/<tr>([\s\S]*?)<\/tr>/g)].map((m) => [...m[1].matchAll(/<td[^>]*>([^<]*)<\/td>/g)].map((c) => c[1])).filter((l) => l.length);
  const indicateurs = (h) => tableDe(h, "Activité rapportée par le point (rapports quotidiens)").map((l) => ["Rapports quotidiens"].concat(l)).concat(tableDe(h, "Alertes remontées par le point (liste des alertes)").map((l) => ["Liste des alertes"].concat(l)));
  const liste = page.pcListe(D, st0), hors = liste.hors[0] || null, ficheHors = hors ? vue({pcPoint: page.pcId(hors)}) : "";
  // conservation : la somme des points nommés, plus les lignes sans nom de point, redonne les totaux de la vue générale
  const somme = {passed: 0, screened: 0, alerts: 0, jours: 0}, sansNom = {passed: 0, screened: 0, alerts: 0};
  I.ordre.forEach((k) => { const i = k.indexOf("|"); if (!k.slice(i + 1)) return; const x = page.pcDuPoint(D, st0, {p: k.slice(0, i), k: k.slice(i + 1), n: ""});
    if (x.act) { somme.passed += x.act.passed || 0; somme.screened += x.act.screened || 0; somme.jours += x.jours; } if (x.al) somme.alerts += x.al.alerts || 0; });
  if (C.activity) { const A = C.activity, iP = A.columns.indexOf("passed"), iS = A.columns.indexOf("screened");
    A.rows.forEach((l) => { const k = A.keys && A.keys[l[3]] != null ? A.keys[l[3]] : page.pcCleNom(l[3]); if (!k) { sansNom.passed += l[7 + iP] || 0; sansNom.screened += l[7 + iS] || 0; } }); }
  if (C.alerts) C.alerts.rows.forEach((l) => { if (!page.pcCleNom(l[3])) sansNom.alerts += l[6] || 0; });
  const duPoint = page.pcDuPoint(D, st0, exemple);
  bilan.phares = {titres: titresDe(defaut), cartes: cartesDe(defaut), clics: clics.length, distincts: new Set(clics).size, connus: clics.filter((c) => pts.some((p) => page.pcId(p) === c)).length,
                  localises: pts.filter((p) => p.lon != null && p.lat != null && p.pc !== "hors des zones suivies").length, sansChoix: etatsDe(defaut).length,
                  groupes: [...defaut.matchAll(/<optgroup label="([^"]*)">/g)].map((m) => m[1]), registre: liste.registre.length, hors: liste.hors.length,
                  point: exemple.n, fiche: titresDe(fiche), etats: etatsDe(fiche), lignes: lignes(fiche), cercle: fiche.split('stroke="#f6c544"').length - 1,
                  cartesPoint: cartesDe(fiche).slice(cartesDe(defaut).length), indicateurs: indicateurs(fiche), duPoint: {act: duPoint.act, al: duPoint.al, jours: duPoint.jours, sems: duPoint.sems, part: duPoint.part, memeNom: duPoint.memeNom},
                  avecActivite: (() => { const q = pts.find((x) => { const e = I.parCle[page.pcCle(x)]; return e && e.activite && e.alertes; }); if (!q) return null; const h = vue({pcPoint: page.pcId(q)}), x = page.pcDuPoint(D, st0, q);
                    return {nom: q.n, cartes: cartesDe(h).slice(cartesDe(defaut).length), indicateurs: indicateurs(h), act: x.act, al: x.al, jours: x.jours, sems: x.sems, courbe: (h.split("Personnes passées et screenées par semaine")[1] || "").indexOf("<svg") >= 0}; })(),
                  semaines: (() => { const s = vue({pcPoint: page.pcId(exemple), pcW0: 1, pcW1: 2}); return {cartes: cartesDe(s).slice(cartesDe(defaut).length), titres: titresDe(s)}; })(),
                  choisiDansListe: (fiche.match(/<select data-etat="pcPoint">[\s\S]*?<option value="[^"]*" selected>([^<]*)</) || [null, null])[1],
                  horsPoint: hors && {nom: hors.n, id: page.pcId(hors), sources: hors.sources, titres: titresDe(ficheHors), cartes: cartesDe(ficheHors).slice(cartesDe(defaut).length), etats: etatsDe(ficheHors).length, lignes: lignes(ficheHors),
                                      choisi: (ficheHors.match(/<select data-etat="pcPoint">[\s\S]*?<option value="[^"]*" selected>([^<]*)</) || [null, null])[1]},
                  somme, sansNom, total: {passed: C.activity ? page.pcActivite(D, st0).tot.passed : null, screened: C.activity ? page.pcActivite(D, st0).tot.screened : null, alerts: C.alerts ? page.pcAlertes(D, st0).tot.alerts : null},
                  clesDifferentes: C.activity && C.activity.keys ? Object.keys(C.activity.keys).filter((k) => page.pcCleNom(k) !== C.activity.keys[k]).length : null,
                  nomsPartages: I.ordre.filter((k) => I.parCle[k].registre.length > 1).length,
                  inconnu: titresDe(vue({pcPoint: "point|inconnu|"})), horsInconnu: titresDe(vue({pcPoint: "Ituri|pointinvente|hors"})), cliqueDepuisCarte: clics.length ? titresDe(vue({pcPoint: clics[0]})) : null};
}
// clic sur un point de contrôle, sur toutes les cartes qui en montrent : fiche avec l'équipement d'après le classeur
bilan.fiche = null;
if (D.checkpoints && D.checkpoints.registry) {
  const pts = D.checkpoints.registry.points, vue = (onglet, plus) => page.rendre(D, Object.assign(page.etatInitial(), {tab: onglet}, plus || {})).page;
  const exemple = pts.find((p) => p.lon != null && p.pc !== "hors des zones suivies" && page.pcQualite(p).presents.length && page.pcQualite(p).absents.length) || pts.find((p) => p.lon != null) || pts[0], id = page.pcId(exemple);
  const clics = (h) => (h.match(/data-clic="1" data-etat="pcPoint"/g) || []).length, fiches = (h) => h.split('id="fiche-point"').length - 1, resume = (h) => (h.match(/<div class="vm-qualite">[\s\S]*?<\/p><\/div>/) || [""])[0];
  const blocs = [...vue("controle", {pcDetail: "1"}).matchAll(/<option value="([a-z]+\/[a-z0-9]+)"[^>]*>([^<]*)</g)].map((m) => [m[1], m[2]]).filter((b) => /^Carte |carte et tableau/.test(b[1]));
  const lieux = [["apercu", {}], ["surveillance", {}], ["controle", {pcMode: "proposes"}], ["risque", {risVue: "placer"}]].concat(blocs.map((b) => ["controle", {pcBloc: b[0]}]));
  const qualites = [{cab: true, bri: true, kit: true, tab: true, sl: true, sol: true}, {cab: true, bri: false, kit: true, tab: null, sl: false, sol: false}, {cab: false, bri: false, kit: false, tab: false, sl: false, sol: false},
                    {cab: null, bri: null, kit: null, tab: null, sl: null, sol: null}, {cab: true, bri: true, kit: null, tab: null, sl: null, sol: null}, {cab: false, bri: null, kit: null, tab: null, sl: null, sol: null}];
  const equip = "dispositif/equipementetrapportagedespointscarteettableau", merc = (h) => (h.match(/data-merc="([^"]*)"/) || [null, null])[1];
  bilan.fiche = {point: exemple.n, id, qualite: page.pcQualite(exemple),
    lieux: lieux.map(([o, e]) => { const partie = (h) => o === "controle" && !e.pcMode ? detailDe(h) : h, sans = partie(vue(o, e)), avec = partie(vue(o, Object.assign({pcPoint: id}, e)));      // Points de contrôle : le bloc détaillé, sous la vue générale
      return {ou: e.pcMode ? "points-proposes" : o + (e.pcBloc ? "/" + e.pcBloc : e.risVue ? "/" + e.risVue : ""), clics: clics(sans), canevas: sans.indexOf('id="carte-couches"') >= 0, ficheSans: fiches(sans), ficheAvec: fiches(avec),
              titreFiche: avec.indexOf("Fiche du point : " + exemple.n) >= 0, resume: resume(avec).length > 0, fermer: avec.indexOf('data-etat="pcPoint" data-valeur="">Fermer la fiche') >= 0, cercle: avec.split('stroke="#f6c544"').length - 1}; }),
    resume: resume(vue("risque", {risVue: "placer", pcPoint: id})).replace(/<[^>]+>/g, " ").replace(/\s+/g, " ").trim(), jauge: [...resume(vue("risque", {risVue: "placer", pcPoint: id})).matchAll(/<i class="([a-z]+)" title="([^"]*)"/g)].map((m) => [m[1], m[2]]),
    exemples: qualites.map((q) => { const r = page.pcQualite(q); return [r.titre, r.presents.length, r.absents.length, r.inconnus.length]; }),
    ancienne: (D.points || []).map((q) => { const r = page.pcDuRegistre(D, q); return [q.nom, r ? r.n : null]; }),
    eclair: page.pcEclair(D, {pcPoint: id}).replace(/<\/(?:li|div|b|span)>/g, "|").replace(/<[^>]+>/g, "").split("|").map((x) => x.trim()).filter(Boolean), eclairVide: page.pcEclair(D, {pcPoint: ""}) + page.pcEclair(D, {pcPoint: "point|inconnu|"}),
    inconnu: fiches(vue("risque", {risVue: "placer", pcPoint: "point|inconnu|"})),
    cadreListe: merc(detailDe(vue("controle", {pcBloc: equip, pcPoint: id}))) !== merc(detailDe(vue("controle", {pcBloc: equip}))), cadreCarte: merc(detailDe(vue("controle", {pcBloc: equip, pcPoint: id, pcDepuis: "carte"}))) === merc(detailDe(vue("controle", {pcBloc: equip}))),
    cadreGeneral: merc(vue("controle", {pcPoint: id})) === merc(vue("controle")),
    sansRegistre: (() => { const E = Object.assign({}, D, {checkpoints: null, _points: null, _pcNoms: null, _pcTitres: null}); return ["apercu", "surveillance", "risque"].map((o) => fiches(page.rendre(E, Object.assign(page.etatInitial(), {tab: o, risVue: "placer", pcPoint: id})).page)); })()};
}
// « Points de contrôle proposés » : sous-bouton de l'onglet Points de contrôle depuis le 21/12 (avant : de l'onglet Zones carrefours, qui n'a plus de sous-bouton)
bilan.pointsProposes = null;
{
  const vue = (plus) => page.rendre(D, Object.assign(page.etatInitial(), {tab: "controle"}, plus || {})), boutons = (h) => [...h.matchAll(/data-etat="pcMode" data-valeur="([a-z]+)" aria-pressed="(true|false)">([^<]*)</g)].map((m) => m[3] + (m[2] === "true" ? "*" : ""));
  const defaut = vue().page, proposes = vue({pcMode: "proposes"}).page, c = page.emplContexte(D, page.etatInitial());
  const carrefours = page.rendre(D, Object.assign(page.etatInitial(), {tab: "hubs", hubVue: "proposes"})).page;
  bilan.pointsProposes = {boutonsDefaut: boutons(defaut), boutons: boutons(proposes), titres: titresDe(proposes), cartes: cartesDe(proposes), reperes: (proposes.match(/<g[^>]*><title>Rang /g) || []).length,
                          calcule: !!c, nb: c ? c.nb : null, bas: c ? c.bas : null, haut: c ? c.haut : null, memeCarte: !c || proposes.indexOf("Carte des emplacements proposés") >= 0,
                          cinquante: c ? (vue({pcMode: "proposes", pcNb: "50"}).page.match(/<g[^>]*><title>Rang /g) || []).length : null,
                          inconnue: vue({pcMode: "inconnue"}).page === defaut, generaleAbsente: !c || proposes.indexOf("Tableaux et graphiques détaillés") < 0,
                          calendriers: [/type="date"/.test(vue().filtres), /type="date"/.test(vue({pcMode: "proposes"}).filtres)],
                          carrefours: {sousBoutons: /data-etat="(hubVue|pcMode)"/.test(carrefours), emplacements: /emplacements proposés/i.test(carrefours),
                                       inchangee: carrefours === page.rendre(D, Object.assign(page.etatInitial(), {tab: "hubs"})).page}};
}
// cartes dynamiques : chaque carte de zones ou d'aires porte sa projection de Mercator et un groupe zoomable ; les tuiles de fond se placent comme le veulent les formules habituelles
bilan.dynamique = (() => {
  const pages = ONGLETS.map((o) => page.rendre(D, Object.assign(page.etatInitial(), {tab: o}, zone && o === "population" ? {zone: zone[0]} : {})).page).join("");
  const titrees = pages.match(/<svg[^>]*aria-label="Carte[^"]*"[^>]*>/g) || [], filtres = page.rendre(D, Object.assign(page.etatInitial(), {tab: "population"})).filtres;
  const fonds = [...filtres.matchAll(/data-etat="(fond|fondAide)" data-valeur="([a-z_]*)" aria-pressed="(true|false)"[^>]*>([^<]*)</g)].map((m) => [m[2], m[3] === "true", m[1] === "fondAide", m[4]]);      // troisième valeur : le bouton ne charge pas de fond, il explique ce qui manque
  const aide = (plus) => { const r = page.rendre(D, Object.assign(page.etatInitial(), {tab: "apercu"}, plus)); return [r.page.indexOf('<div class="vm-alerte vm-aide">') === 0, (r.page.match(/<div class="vm-alerte vm-aide"><b>([^<]*)<\/b>/) || [null, null])[1], r.page.indexOf('data-etat="fondAide" data-valeur="">Fermer ce message') > 0]; };
  const v = {a: -620.3, b: 52.93, c: 327.9, L: 1372, H: 638, densite: 1}, t = page.tuilesVisibles(v, 19), proche = page.tuilesVisibles(Object.assign({}, v, {a: -13200, b: 460.2, c: 892}), 19);
  const ecart = (liste, w) => Math.max(...liste.map((q) => { const n = 2 ** q.z, lon = q.x / n * 360 - 180, lat = Math.atan(Math.sinh(Math.PI * (1 - 2 * q.y / n))) * 180 / Math.PI;
    return Math.max(Math.abs(w.a + w.b * lon - q.gauche), Math.abs(w.c - w.b * page.mercLat(lat) - q.haut), Math.abs(360 * w.b / n - q.cote)); }));
  const couvre = (liste, w) => liste.some((q) => q.gauche <= 0 && q.haut <= 0) && liste.some((q) => q.gauche + q.cote >= w.L && q.haut + q.cote >= w.H);
  const pm = page.planMercator({type: "Polygon", coordinates: [[[10, -1], [12, -1], [12, 1], [10, 1], [10, -1]]]}, [[0, 0], [200, 200]]);
  return {cartes: titrees.length, sansProjection: titrees.filter((x) => !/class="vm-carte" data-merc="[-0-9.e]+,[-0-9.e]+,[-0-9.e]+"/.test(x)).length, groupes: pages.split('<g class="vm-zoom">').length - 1, fermes: pages.split("</g></svg>").length - 1,
          fixes: pages.split('class="vm-fixe" style="transform-origin:').length - 1, fonds, tuiles: t.length, niveau: t[0].z, niveauProche: proche[0].z, ecart: Math.max(ecart(t, v), ecart(proche, Object.assign({}, v, {a: -13200, b: 460.2, c: 892}))),
          couvre: couvre(t, v) && couvre(proche, Object.assign({}, v, {a: -13200, b: 460.2, c: 892})), mercator: [page.mercLat(0), page.mercLat(5), page.mercLat(-5)],
          plan: [pm.point([10, 1]), pm.point([12, -1]), pm.point([11, 0])], fondSansCle: page.fondCourant({fond: "google"}), fondOsm: page.fondCourant({fond: "osm"}), fondInconnu: page.fondCourant({fond: "autre"}),
          aideSans: aide({}), aideGoogle: aide({fondAide: "google"}), aideFichier: aide({fondAide: "fichier"}), aideDonnees: page.rendre(D, Object.assign(page.etatInitial(), {tab: "donnees", fondAide: "fichier"})).page.indexOf("vm-aide") >= 0,
          empreintes: ["", "a", "foobar"].map(page.empreinte), dossiers: ["/Users/x/EMIP app", "/Users/x/EMIP app/", "/C:/Users/Élodie/EMIP app/", "C:\\Users\\Élodie\\EMIP app", "/Users/X/emip APP"].map(page.cleDossier), sondes: page.SONDES,
          pied: Object.keys(page.rendre(D, page.etatInitial())).sort(),
          lieux: [null, {protocol: "file:", hostname: ""}, {protocol: "http:", hostname: "127.0.0.1"}, {protocol: "http:", hostname: "localhost"}, {protocol: "http:", hostname: "192.168.1.20"},
                  {protocol: "http:", hostname: "10.0.0.7"}, {protocol: "http:", hostname: "172.20.3.4"}, {protocol: "http:", hostname: "172.40.3.4"}, {protocol: "http:", hostname: "macbook-pro.local"},
                  {protocol: "https:", hostname: "mobalichris.github.io"}].map((l) => page.lieuPage(l))};
})();
// ajout de données : les deux emplacements de l'onglet Données (outil ouvert sur cet ordinateur seulement)
bilan.ajouts = {
  local: page.ajouts("local"), ligne: page.ajouts("ligne"), reseau: page.ajouts("reseau"),
  dansDonnees: page.rendre(D, Object.assign(page.etatInitial(), {tab: "donnees"})).page.indexOf('<section class="vm-card" id="ajouts">') === 0,
  enPlace: [
    {cle: "linelist", actuel: {nom: "LINELIST_16122026.csv", date: "2026-12-16", taille: 69000000, dossier: "data/raw/epidemiological"}}, {cle: "linelist", actuel: null},
    {cle: "alertes_points", actuel: {nom: "LISTE <b> POE.xlsx", taille: 154428, dossier: "data"}},
    {cle: "flowminder", matrices: [{nom: "flowminder__inflow__static.matrix.csv", sens: "inflow", mois: null, reference: false}, {nom: "flowminder__outflow_202604__static.matrix (1).csv", sens: "outflow", mois: "2026-04", reference: true}]},
    {cle: "flowminder", matrices: []}].map((e) => page.ajoutEnPlace(e)),
  suivi: [null,
    {statut: "en_cours", libelle: "Liste linéaire (linelist)", fichier: "LINELIST_19122026.csv", message: "Indices de risque…", notes: [], etapes: [
      {cle: "alerts_import", libelle: "Import de la liste linéaire", statut: "faite", duree: 41.6, message: ""}, {cle: "risk_index", libelle: "Indices de risque", statut: "en_cours", duree: null, message: "lecture <des> flux"},
      {cle: "inventaire", libelle: "Inventaire des fichiers fournis", statut: "sautee", duree: null, message: "bibliothèque absente de ce Python : geopandas"}, {cle: "dashboard_export", libelle: "Mise à jour de la page", statut: "attente", duree: null, message: ""}]},
    {statut: "termine", libelle: "Matrice Flowminder", fichier: "flowminder__outflow_202611__static.matrix.csv", reference: true, message: "Fichier ajouté, calculs refaits, page mise à jour.", notes: ["L'ancienne matrice du même nom est mise de côté."], etapes: []},
    {statut: "refuse", libelle: "Liste linéaire (linelist)", fichier: "LINELIST_19122026.csv", message: "Le fichier n'a pas pu être importé.", notes: [], etapes: [{cle: "alerts_import", libelle: "Import de la liste linéaire", statut: "echec", duree: 2, message: "ValueError : colonne illisible"}]},
    {statut: "reserve", libelle: "Liste linéaire (linelist)", fichier: "x.csv", message: "Calculs en échec.", notes: [], etapes: []}].map((t) => page.ajoutSuivi(t))};
// risque : « Où placer les points de contrôle », carte à couches cochables et tableau des emplacements pesés par les cas récents
bilan.placer = (() => {
  const vue = (plus) => page.rendre(D, Object.assign(page.etatInitial(), {tab: "risque", risVue: "placer"}, plus || {})).page, h = vue(), c = page.epiContexte(D, page.etatInitial());
  const cases = (x) => [...x.matchAll(/data-couche="([a-z]+)"( checked)?/g)].map((m) => m[1] + (m[2] ? "*" : "")), table = (h.match(/<h2>Emplacements proposés d'après le mouvement et la situation épidémiologique<\/h2>[\s\S]*?<\/table>/) || [""])[0];
  const defaut = page.rendre(D, Object.assign(page.etatInitial(), {tab: "risque"})).page;
  return {calcule: !!c, sousBoutons: [...defaut.matchAll(/data-etat="risVue" data-valeur="([a-z]+)" aria-pressed="(true|false)">([^<]*)</g)].map((m) => m[3] + (m[2] === "true" ? "*" : "")),
          titres: titresDe(h), cartes: cartesDe(h), couches: cases(h), choisies: cases(vue({risCouches: "reseau,mouvement"})), aucune: cases(vue({risCouches: "aucune"})), canevas: h.indexOf('id="carte-couches"') >= 0,
          note: (h.match(/<p class="vm-note"[^>]*>([^<]*)</) || [null, null])[1], entetes: [...table.matchAll(/<th class="n?">([^<]*)</g)].map((m) => m[1]), lignes: table ? table.split("<tr>").length - 2 : 0,
          premiere: [...(table.split("<tbody><tr>")[1] || "").split("</tr>")[0].matchAll(/<td class="n?">([^<]*)</g)].map((m) => m[1]),
          nb: c ? c.nb : null, risque: c ? c.risque : null, flux: c ? c.flux : null, palier: c ? c.palier : null, couchesDefaut: page.couches({}), legende: h.indexOf("Réseau chargé") >= 0 && h.indexOf("existant, activé") >= 0};
})();
// indices de risque : chaque dimension et chaque bloc, pour l'ensemble, une province, la zone en tête et une zone sans indice
bilan.risque = null;
if (D.risk && D.population) {
  const R = page.risZones(D), vue = (plus) => page.rendre(D, Object.assign(page.etatInitial(), {tab: "risque"}, plus || {})).page;
  const classees = R._liste.filter((z) => z.risk_rank != null).sort((a, b) => a.risk_rank - b.risk_rank), sans = R._liste.find((z) => z.missing_reason);
  const filtres = [{}, {province: D.meta.provinces[0]}].concat(classees.length ? [{zone: classees[0].id}] : [], sans ? [{zone: sans.id}] : [], zone ? [{zone: zone[0]}] : []);
  for (const dim of ["combine", "local", "importation", "diffusion"]) for (const bloc of ["classement", "zones", "investiguer", "origines", "sensibilite", "evolution", "aires", "methode"]) for (const f of filtres) {
    const h = vue(Object.assign({risMesure: dim, risBloc: bloc}, f));
    bilan.onglets += 1;
    if (/\bNaN\b|undefined|\[object Object\]|Infinity/.test(h)) bilan.defauts.push("risque/" + dim + "/" + bloc + "/" + JSON.stringify(f));
  }
  const court = (z) => [z.id, z.nom, z.risk_rank, z.risk_index, z.score_local, z.score_importation, z.score_diffusion, z.trend, page.risCategories(z)];
  bilan.risque = {zones: R._liste.length, classees: classees.length, tete: classees.slice(0, 5).map(court), toutes: R._liste.map(court), poids: D.risk.weights, statut: D.risk.weights_status,
                  renforcer: R._liste.filter((z) => z.strengthen_surveillance).map((z) => z.nom), rangs: R._rang, origines: D.risk.origins, semaines: D.risk.series_weeks.length,
                  pages: {defaut: vue(), zone: classees.length ? vue({zone: classees[0].id, risMesure: "importation", risBloc: "origines"}) : null, tableau: vue({risBloc: "zones"}),
                          sensibilite: vue({risBloc: "sensibilite"}), evolution: vue({risBloc: "evolution"}), aires: vue({risBloc: "aires"}), methode: vue({risBloc: "methode"}),
                          investiguer: vue({risBloc: "investiguer", risMesure: "importation"})}};
}
bilan.population = D.population ? {zone: zone ? page.rendre(D, Object.assign(page.etatInitial(), {tab: "population", zone: zone[0]})).page : null,
                                   province: page.rendre(D, Object.assign(page.etatInitial(), {tab: "population", province: D.meta.provinces[0], popBloc: "zones"})).page} : null;
// Population : sous-bouton de l'onglet Réseau ; l'ancienne adresse de l'onglet y conduit
bilan.sousPopulation = (() => {
  const rendu = (plus) => page.rendre(D, Object.assign(page.etatInitial(), plus)), ancien = rendu({tab: "population"}), sous = rendu({tab: "reseau", resMode: "population"}), reseau = rendu({tab: "reseau"});
  const boutons = (h) => [...h.matchAll(/data-etat="resMode" data-valeur="([a-z]+)" aria-pressed="(true|false)">([^<]*)</g)].map((m) => m[3] + (m[2] === "true" ? "*" : ""));
  return {onglets: [...ancien.onglets.matchAll(/data-tab="([a-z]+)" aria-selected="(true|false)">([^<]*)</g)].map((m) => m[3] + (m[2] === "true" ? "*" : "")), identique: ancien.page === sous.page && ancien.onglets === sous.onglets,
          boutons: boutons(sous.page), boutonsReseau: boutons(reseau.page), chiffres: sous.page.indexOf("Chiffres — ") >= 0, carte: sous.page.indexOf("Carte — ") >= 0, reseauIntact: reseau.page.indexOf("Chiffres — ") < 0};
})();
// onglet Méthodes : une méthode à la fois, choisie dans le sommaire ; aucun filtre ; les réglages viennent des résultats (D)
bilan.methodes = (() => {
  const liste = page.metListe(D), rendu = (plus) => page.rendre(D, Object.assign(page.etatInitial(), {tab: "methodes"}, plus || {}));
  const defaut = rendu(), menu = (h) => [...h.matchAll(/data-etat="metVue" data-valeur="([a-z]+)" aria-pressed="(true|false)"><span class="vm-met-n">[^<]*<\/span>([^<]*)</g)].map((m) => m[3] + (m[2] === "true" ? "*" : ""));
  const pages = liste.map((m) => rendu({metVue: m.id, province: D.meta.provinces[0], fond: "osm", fondAide: "google"}));
  return {ids: liste.map((m) => m.id), menu: menu(defaut.page), filtres: defaut.filtres, inconnue: menu(rendu({metVue: "inconnue"}).page)[0],
          titres: pages.map((r) => (/<section class="vm-card vm-met-tete"><h2>([^<]*)</.exec(r.page) || [])[1] || null),
          blocs: pages.map((r) => [...r.page.matchAll(/<section class="vm-card"><h2>([^<]*)</g)].map((m) => m[1])),
          unSeul: pages.every((r) => r.page.split('class="vm-card vm-met-tete"').length === 2), sansFiltre: pages.every((r) => r.filtres === "" && r.page.indexOf("vm-aide") < 0),
          reglages: liste.map((m) => [].concat(...m.blocs.filter((b) => b[1] === "reglages").map((b) => b[2]))),
          statutsInconnus: [...new Set([].concat(...pages.map((r) => [...r.page.matchAll(/class="vm-met-s vm-met-s-([a-z]+)">([^<]*)</g)].filter((m) => !page.metStatuts[m[1]] || page.metStatuts[m[1]] !== m[2].replace(/&[a-z]+;/g, "'")).map((m) => m[1]))))],
          ouvrir: pages.map((r) => [...r.page.matchAll(/class="vm-btn" data-tab="([a-z]+)">/g)].map((m) => m[1])), onglets: page.TABS.map((t) => t[0]),
          commandes: liste.map((m) => m.commandes), textes: pages.map((r) => r.page), export: pages.every((r) => r.page.indexOf("data-export") < 0)};
})();
// onglet Mobilité (demande du 21/12) : un clic sur une zone de la carte la choisit — ses départs et ses arrivées s'affichent ; les autres cartes n'ont pas de zone cliquable
bilan.mobiliteClic = (() => {
  if (!D.mobility || !D.mobility.length || !D.geo || !D.population) return null;
  const vue = (plus) => page.rendre(D, Object.assign(page.etatInitial(), {tab: "mobilite"}, plus || {})).page;
  const zones = (h) => [...h.matchAll(/<path class="zone[^"]*vm-zclic" d="[^"]*" fill="[^"]*"(?: style="[^"]*")? data-clic="1" data-etat="mobZone" data-valeur="([0-9]+)"><title>([^<]*)</g)].map((m) => [m[1], m[2].split(" (")[0]]);
  const defaut = vue(), cliquables = zones(defaut), premiere = cliquables[0] || null, choisie = premiere ? vue({mobZone: premiere[0]}) : "";
  return {cliquables: cliquables.length, zones: (defaut.match(/<path class="zone/g) || []).length, noeuds: (defaut.match(/<circle[^>]*data-clic="1" data-etat="mobZone"/g) || []).length,
          premiere, titres: premiere ? titresDe(choisie) : null, aide: /Cliquer sur une zone de la carte affiche ses (départs et ses arrivées|valeurs)/.test(defaut), retour: /cliquer de nouveau sur [^<]* revient à l'ensemble des flux/.test(choisie),
          encoreCliquable: premiere ? zones(choisie).some((z) => z[0] === premiere[0]) : null,
          liste: /Zone à examiner|<select data-etat="mobZone"/.test(defaut + choisie),      // la liste « Zone à examiner » a été retirée le 21/12 : la zone se choisit sur la carte ou par le filtre du haut
          filtre: (() => { const z = premiere && D.population.zones.find((x) => x[1] === premiere[1]); if (!z) return null;      // zone du filtre du haut : affichée ; « ensemble » (second clic) : retour à l'ensemble des flux
            const st = () => Object.assign(page.etatInitial(), {tab: "mobilite", zone: z[0]}), retour = () => Object.assign(st(), {mobZone: "ensemble"});
            return {rang: page.mobZoneAffichee(D, st()), ensemble: page.mobZoneAffichee(D, retour()), titre: /Liens de mobilité de /.test(page.rendre(D, st()).page), titreEnsemble: /Liens de mobilité entre zones de santé/.test(page.rendre(D, retour()).page),
                    clicGagne: page.mobZoneAffichee(D, Object.assign(st(), {mobZone: "7"}))}; })(),
          ailleurs: page.TABS.filter((o) => o[0] !== "mobilite").filter((o) => /vm-zclic|data-etat="mobZone"/.test(page.rendre(D, Object.assign(page.etatInitial(), {tab: o[0]})).page)).map((o) => o[0])};
})();
// calendriers (demande du 21/12) : deux champs de date « Du » et « Au » à la place des listes de semaines ; un jour désigne la semaine qui le contient
bilan.calendriers = (() => {
  const w = (D.epi || {}).weeks || [], f = (plus) => page.rendre(D, Object.assign(page.etatInitial(), plus || {})).filtres;
  const champs = (h) => [...h.matchAll(/<label>(Du|Au)<input type="date" data-etat="([a-zA-Z0-9]+)" value="([^"]*)" min="([^"]*)" max="([^"]*)"><\/label>/g)].map((m) => m.slice(1));
  const note = (h) => (/<span class="vm-filtre-note">([^<]*)</.exec(h) || [])[1] || null;
  const defaut = f(), assez = w.length > 4;
  const choix = (suite, pc) => { const st = page.etatInitial(); const vus = suite.map((c) => page.choisirJour(D, st, c[0], c[1])); return {vus, rangs: pc ? [st.pcW0, st.pcW1] : [st.w0, st.w1], jours: pc ? [st.pcJ0, st.pcJ1] : [st.j0, st.j1]}; };
  const Cw = (D.checkpoints || {}).weeks || [];
  return {semaines: w, bornes: page.bornesCalendrier(D, false), listes: /data-etat="(w0|w1|pcW0|pcW1)"|De la semaine du|À la semaine du/.test(defaut + page.rendre(D, Object.assign(page.etatInitial(), {tab: "controle"})).filtres),
          defaut: champs(defaut), noteDefaut: note(defaut), milieu: assez ? champs(f({w0: 1, w1: 2})) : null, noteMilieu: assez ? note(f({w0: 1, w1: 2})) : null,
          jourGarde: assez ? champs(f({w0: 1, w1: 2, j0: page.finSemaine(w[1]), j1: w[2]})) : null, jourPerime: assez ? champs(f({w0: 1, w1: 2, j0: w[0], j1: w[3]})) : null,
          rangs: w.length ? [w[0], page.finSemaine(w[0]), w[w.length - 1], "1999-01-01", "2999-01-01", "", "2026-02-30", "pas une date", null].map((j) => page.semaineDuJour(w, j)).concat([page.semaineDuJour([], "2026-05-01")]) : null,
          dimanche: w.length ? page.finSemaine(w[0]) : null,
          choisir: assez ? {milieu: choix([["j0", page.finSemaine(w[1])], ["j1", w[3]]]), echange: choix([["j1", w[1]], ["j0", w[3]]]), horsPeriode: choix([["j0", "1999-01-01"], ["j1", "2999-01-01"]]),
                             vide: choix([["j0", w[2]], ["j1", w[3]], ["j0", ""], ["j1", "n'importe quoi"]]), memeSemaine: choix([["j0", page.finSemaine(w[2])], ["j1", w[2]]])} : null,
          controle: champs(page.rendre(D, Object.assign(page.etatInitial(), {tab: "controle"})).filtres), bornesPc: page.bornesCalendrier(D, true), semainesPc: Cw,
          choisirPc: Cw.length > 2 ? choix([["pcJ0", page.finSemaine(Cw[1])], ["pcJ1", Cw[2]]], true) : null,
          autres: page.TABS.filter((o) => o[0] !== "apercu" && o[0] !== "controle").filter((o) => /type="date"/.test(page.rendre(D, Object.assign(page.etatInitial(), {tab: o[0]})).filtres)).map((o) => o[0])};
})();
// bas de page institutionnel (demande du 21/12) : le même sous chaque onglet, tout entier tiré de meta.footer ; sans ce bloc, rien
bilan.bas = (() => {
  const essai = {name: "Outil d'essai", system: "Système d'essai", motto: "Un. Deux.", developers: "Fictif Alpha, Fictif Bêta et al.", team: "équipe <d'essai> & Cie", unit: "Unité d'essai",
                 institutions: "Institution A · Institution B", contacts: ["essai@exemple.org", "autre@exemple.org"], licence: "Licence d'essai", licence_url: "https://exemple.org/licence", version: "v9.9"};
  const avec = (plus, logo) => page.pied(Object.assign({}, D, {meta: Object.assign({}, D.meta, {footer: Object.assign({}, essai, plus), logo: logo === undefined ? "assets/embleme.png" : logo})}));
  const texte = (h) => h.replace(/<[^>]*>/g, " ").replace(/&amp;/g, "&").replace(/&lt;/g, "<").replace(/&gt;/g, ">").replace(/\s+/g, " ").trim();
  const parOnglet = page.TABS.map((t) => page.rendre(D, Object.assign(page.etatInitial(), {tab: t[0], province: D.meta.provinces[0]})).pied);
  const complet = avec({});
  return {reel: parOnglet[0], reelTexte: texte(parOnglet[0]), memePartout: parOnglet.every((x) => x === parOnglet[0]), meta: (D.meta || {}).footer || null,
          sansBloc: page.pied(Object.assign({}, D, {meta: Object.assign({}, D.meta, {footer: null})})), sansNom: avec({name: ""}),
          texte: texte(complet), sceau: /<img class="vm-bas-logo" src="assets\/embleme\.png" alt="Sceau de la Présidence de la République">/.test(complet), sansSceau: avec({}, null).indexOf("<img") < 0,
          liens: [...complet.matchAll(/<a href="([^"]*)"/g)].map((m) => m[1]), echappe: complet.indexOf("équipe &lt;d'essai&gt; &amp; Cie") >= 0 && complet.indexOf("<d'essai>") < 0,
          sansOptions: texte(avec({motto: null, team: null, unit: null, institutions: null, contacts: [], licence: null, licence_url: null, version: null})),
          licenceSansLien: avec({licence_url: null}).indexOf("<span>Licence d'essai</span>") >= 0};
})();
// onglet Épidémiologie retiré de la ligne d'onglets (demande du 21/12) : plus d'onglet ; l'ancienne adresse conduit à la Vue d'ensemble ; la vue gardée reste rendue ici pour vérification
bilan.epidemio = (() => {
  const adresse = page.rendre(D, Object.assign(page.etatInitial(), {tab: "epidemio"})), apercu = page.rendre(D, page.etatInitial());
  const texte = page.epidemio(D, page.etatInitial());
  return {onglet: page.TABS.some((t) => t[0] === "epidemio" || t[1] === "Épidémiologie"), adresseVersApercu: adresse.page === apercu.page && adresse.onglets === apercu.onglets,
          ouvert: (/aria-selected="true">([^<]*)</.exec(adresse.onglets) || [])[1] || null, texte, defaut: /\bNaN\b|undefined|\[object Object\]|Infinity/.test(texte),
          cite: page.TABS.map((t) => page.rendre(D, Object.assign(page.etatInitial(), {tab: t[0]})).page).concat(page.metListe(D).map((m) => page.rendre(D, Object.assign(page.etatInitial(), {tab: "methodes", metVue: m.id})).page))
                  .filter((h) => /onglets? Épidémiologie|Ouvrir Épidémiologie|data-tab="epidemio"/i.test(h)).length};
})();
bilan.points = page.pointsLocalises(D).map((p) => [p.nom, p.zsPos, p.provPos]);
process.stdout.write(JSON.stringify(bilan));
