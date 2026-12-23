/* Tableau de bord local EMIP. Tout ce qui s'affiche vient de data/emip_data.js (résultats des modules) :
   aucune valeur n'est fabriquée ici, et ce qui n'est pas calculé est annoncé comme tel. */
(function (root) {
"use strict";
var d3 = root.d3 || (typeof require === "function" ? require("./lib/d3.min.js") : null);

var TABS = [["apercu", "Vue d'ensemble"], ["reseau", "Routes et trajets"], ["mobilite", "Mobilité"], ["hubs", "Zones carrefours"],      // noms choisis par l'utilisateur le 21/12/2026 (avant : « Réseau », « Hubs ») ; « Population » est un sous-bouton de l'onglet « reseau » (18/12/2026)
            ["controle", "Points de contrôle"], ["risque", "Risque"], ["surveillance", "Surveillance"], ["suivi", "Suivi"], ["analyses", "Analyses"], ["donnees", "Données"], ["methodes", "Méthodes"]];      // « Analyses » : demande du 23/12/2026
var BLEUS = ["#c6dbef", "#8cc0dd", "#4f9bcb", "#1f6fb5", "#08306b"], GRIS = "#d3d8e0";      // teintes renforcées le 21/12/2026 (cartes jugées trop pâles)
var LIMITE = "#5b6675", LIMITE_FOND = "#2b3442", LIMITE_HORS = "#aab2be";      // limites des zones et des aires : sans fond de carte, sur un fond de carte, hors de la sélection
var MOIS = ["janv.", "févr.", "mars", "avr.", "mai", "juin", "juil.", "août", "sept.", "oct.", "nov.", "déc."];
var EXPORTS = {};
var LIBELLES = {rattachee: "retrouvée dans le référentiel", hors_zone_etude: "hors des provinces suivies", inconnue: "non retrouvée", ambigue: "nom ambigu", autre_province: "retrouvée dans une autre province",
  autre_zone: "retrouvée dans une autre zone", absente: "non renseignée", sans_objet: "sans objet (zone hors étude)", confirme: "cas confirmé", probable: "cas probable", suspect: "cas suspect",
  non_cas: "non-cas", autre: "libellé non reconnu", non_classe: "non classé", health_area: "aire de santé", health_zone: "zone de santé"};
function lib(v) { return LIBELLES[v] || v; }

function esc(s) { return String(s == null ? "" : s).replace(/[&<>"]/g, function (c) { return {"&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;"}[c]; }); }
function nf(v, d) {
  if (v == null || (typeof v === "number" && isNaN(v))) return "—";
  return new Intl.NumberFormat("fr-FR", {minimumFractionDigits: d || 0, maximumFractionDigits: d || 0}).format(v);
}
function moisFr(v) { var m = /^(\d{4})-(\d{2})$/.exec(v || ""); return m ? ["janvier", "février", "mars", "avril", "mai", "juin", "juillet", "août", "septembre", "octobre", "novembre", "décembre"][+m[2] - 1] + " " + m[1] : v; }
function jour(iso) { var p = String(iso).slice(0, 10).split("-"); return new Date(+p[0], +p[1] - 1, +p[2]); }
function isoJour(d) { return d.getFullYear() + "-" + String(d.getMonth() + 1).padStart(2, "0") + "-" + String(d.getDate()).padStart(2, "0"); }
function finSemaine(iso) { var d = jour(iso); d.setDate(d.getDate() + 6); return isoJour(d); }      // dimanche de la semaine qui commence le lundi `iso`
function estJour(iso) { return /^\d{4}-\d{2}-\d{2}$/.test(String(iso == null ? "" : iso)) && isoJour(jour(iso)) === iso; }
/* Calendriers (demande du 21/12/2026) : l'utilisateur choisit des jours ; les chiffres, eux, sont comptés par semaine (lundi-dimanche).
   Un jour choisi désigne donc la semaine qui le contient : la période affichée va du lundi de la première semaine au dimanche de la dernière. */
function semaineDuJour(weeks, iso) {            // rang de la semaine qui contient le jour ; avant la première : 0 ; après la dernière : la dernière ; jour illisible : null
  if (!estJour(iso) || !weeks || !weeks.length) return null;
  var r = 0;
  for (var i = 0; i < weeks.length; i++) if (weeks[i] <= iso) r = i;
  return r;
}
function bornesCalendrier(D, pc) {             // semaines et jours extrêmes proposés par les calendriers : période des alertes (pc faux) ou de l'activité des points de contrôle (pc vrai)
  var weeks = pc ? ((D.checkpoints || {}).weeks || []) : ((D.epi || {}).weeks || []);
  if (!weeks.length) return {weeks: weeks, min: null, max: null};
  var min = weeks[0], dernier = weeks[weeks.length - 1], max = finSemaine(dernier);
  if (pc) {
    var reel = ((((D.checkpoints || {}).activity || {}).quality || {}).period) || {};      // premier et dernier jours réellement rapportés, s'ils tombent dans les semaines extrêmes
    if (estJour(reel.start) && reel.start >= min && reel.start <= finSemaine(min)) min = reel.start;
    if (estJour(reel.end) && reel.end >= dernier && reel.end <= max) max = reel.end;
  } else if (estJour(D.meta.data_date) && D.meta.data_date >= dernier && D.meta.data_date <= max) max = D.meta.data_date;      // la dernière semaine s'arrête à la date du fichier
  return {weeks: weeks, min: min, max: max};
}
function choisirJour(D, st, cle, valeur) {     // jour choisi dans un calendrier (cle : j0, j1, pcJ0, pcJ1) : il désigne la semaine qui le contient ; calendrier vidé : la borne revient au début ou à la fin
  var pc = cle.indexOf("pc") === 0, debut = cle === "j0" || cle === "pcJ0", b = bornesCalendrier(D, pc);
  if (estJour(valeur) && b.min) valeur = valeur < b.min ? b.min : valeur > b.max ? b.max : valeur; else valeur = "";      // hors de la période : ramené au premier ou au dernier jour
  st[(pc ? "pcW" : "w") + (debut ? "0" : "1")] = valeur ? semaineDuJour(b.weeks, valeur) : null;
  st[cle] = valeur;
  var c0 = pc ? "pcJ0" : "j0", c1 = pc ? "pcJ1" : "j1", r0 = pc ? "pcW0" : "w0", r1 = pc ? "pcW1" : "w1";
  if (st[r0] != null && st[r1] != null && st[r0] > st[r1]) { var t = st[r0]; st[r0] = st[r1]; st[r1] = t; t = st[c0]; st[c0] = st[c1]; st[c1] = t; }      // « du » après « au » : les deux sont échangés
  if (st[c0] && st[c1] && st[c0] > st[c1]) { var u = st[c0]; st[c0] = st[c1]; st[c1] = u; }
  return st[cle];
}
function calendriers(D, st, pc) {              // deux calendriers « Du » et « Au » et, à côté, la période réellement comptée
  var b = bornesCalendrier(D, pc), cles = pc ? ["pcJ0", "pcJ1"] : ["j0", "j1"], sem = pc ? pcSemaines(D.checkpoints, st) : semaines(D, st);
  if (!b.weeks.length) return "";
  var dans = function (iso, rang) { return estJour(iso) && semaineDuJour(b.weeks, iso) === rang ? iso : null; };      // un jour gardé seulement s'il désigne encore la semaine en vigueur
  var du = dans(st[cles[0]], sem.w0) || (sem.w0 === 0 ? b.min : b.weeks[sem.w0]);
  var au = dans(st[cles[1]], sem.w1) || (sem.w1 === b.weeks.length - 1 ? b.max : finSemaine(b.weeks[sem.w1]));
  var debut = sem.w0 === 0 ? b.min : b.weeks[sem.w0], fin = sem.w1 === b.weeks.length - 1 ? b.max : finSemaine(b.weeks[sem.w1]);
  var champ = function (cle, libelle, valeur) {
    return "<label>" + libelle + '<input type="date" data-etat="' + cle + '" value="' + esc(valeur) + '" min="' + esc(b.min) + '" max="' + esc(b.max) + '"></label>'; };
  return champ(cles[0], "Du", du) + champ(cles[1], "Au", au)
    + '<span class="vm-filtre-note">Les chiffres sont comptés par semaine entière (lundi-dimanche) : période affichée du ' + esc(dateFr(debut)) + " au " + esc(dateFr(fin)) + ".</span>";
}
function dateFr(iso) { if (!iso) return ""; var d = jour(iso); return d.getDate() + " " + MOIS[d.getMonth()] + " " + d.getFullYear(); }
function somme(a, f) { var s = 0; for (var i = 0; i < a.length; i++) s += f(a[i]) || 0; return s; }
function decroissant(f) { return function (a, b) { var x = f(a), y = f(b); return (x == null) - (y == null) || y - x; }; }   // valeurs manquantes en dernier

/* ---------------------------------------------------------------- sélection commune à tous les onglets */
function zonesSel(D, st) {
  if (!D.population) return [];
  return D.population.zones.filter(function (z) { return (!st.province || z[2] === st.province) && (!st.zone || z[0] === st.zone); })
    .map(function (z) { return {id: z[0], zs: z[1], prov: z[2], pop: z[3], km2: z[4], dens: z[5], nAs: z[6], flag: z[7], men: z[8] == null ? null : z[8], women: z[9] == null ? null : z[9]}; });
}
function zoneIds(D, st) {
  var ids = new Set();
  if (D.population) zonesSel(D, st).forEach(function (z) { ids.add(z.id); });
  else if (D.epi) Object.keys(D.epi.zone_names).forEach(function (id) {
    if ((!st.province || D.epi.zone_names[id][1] === st.province) && (!st.zone || id === st.zone)) ids.add(id); });
  return ids;
}
function semaines(D, st) {
  var n = D.epi ? D.epi.weeks.length : 0, w0 = st.w0 == null ? 0 : st.w0, w1 = st.w1 == null ? n - 1 : st.w1;
  return {w0: Math.min(w0, w1), w1: Math.max(w0, w1), tout: Math.min(w0, w1) <= 0 && Math.max(w0, w1) >= n - 1};
}
function dansPeriode(s, sem) { return s == null ? sem.tout : (s >= sem.w0 && s <= sem.w1); }
function semaineIncomplete(D, i) {            // une semaine qui s'achève après la date du fichier
  if (!D.meta.data_date) return false;
  var fin = jour(D.epi.weeks[i]); fin.setDate(fin.getDate() + 6);
  return fin > jour(D.meta.data_date);
}
function epiAgg(D, st) {
  var ids = zoneIds(D, st), sem = semaines(D, st), tot = {alerts: 0, cases: 0, probable: 0, suspect: 0, nonCas: 0, nonClasse: 0}, parSem = {}, parZone = {};
  D.epi.zone_week.forEach(function (r) {
    if (!ids.has(r[0]) || !dansPeriode(r[1], sem)) return;
    tot.alerts += r[2]; tot.cases += r[3]; tot.probable += r[4]; tot.suspect += r[5]; tot.nonCas += r[6]; tot.nonClasse += r[7] || 0;
    if (r[1] != null) { var s = parSem[r[1]] || (parSem[r[1]] = {alerts: 0, cases: 0}); s.alerts += r[2]; s.cases += r[3]; }
    var z = parZone[r[0]] || (parZone[r[0]] = {alerts: 0, cases: 0, probable: 0, suspect: 0}); z.alerts += r[2]; z.cases += r[3]; z.probable += r[4]; z.suspect += r[5];
  });
  var soins = {adm: 0, admCas: 0, sorties: 0, parZone: {}, parSem: {}};
  D.epi.care.forEach(function (r) {
    if (!ids.has(r[0]) || !dansPeriode(r[1], sem)) return;
    soins.adm += r[2]; soins.admCas += r[3]; soins.sorties += r[4];
    var z = soins.parZone[r[0]] || (soins.parZone[r[0]] = [0, 0, 0]); z[0] += r[2]; z[1] += r[3]; z[2] += r[4];
    if (r[1] != null) { var w = soins.parSem[r[1]] || (soins.parSem[r[1]] = {adm: 0, sorties: 0}); w.adm += r[2]; w.sorties += r[4]; }
  });
  return {tot: tot, parSem: parSem, parZone: parZone, soins: soins};
}
function airesAgg(D, st) {
  var ids = zoneIds(D, st), sem = semaines(D, st), acc = {};
  D.epi.area_week.forEach(function (r) {
    var a = D.epi.areas[r[0]];
    if (!ids.has(a[1]) || !dansPeriode(r[1], sem)) return;
    var x = acc[r[0]] || (acc[r[0]] = [0, 0, 0, 0]); x[0] += r[2]; x[1] += r[3]; x[2] += r[4]; x[3] += r[5];
  });
  return Object.keys(acc).map(function (k) { var a = D.epi.areas[k], x = acc[k]; return [a[0], a[2], a[3], a[4], x[0], x[1], x[2], x[3]]; })
    .sort(function (p, q) { return q[5] - p[5] || q[4] - p[4]; });
}
function comparaison(D, st, parZone) {        // quatre dernières semaines complètes contre les quatre précédentes
  var completes = [];
  for (var i = 0; i < D.epi.weeks.length; i++) if (!semaineIncomplete(D, i)) completes.push(i);
  if (completes.length < 8) return null;
  var rec = completes.slice(-4), prec = completes.slice(-8, -4), ids = zoneIds(D, {province: st.province, zone: parZone ? st.zone : ""}), acc = {};
  D.epi.zone_week.forEach(function (r) {
    if (!ids.has(r[0]) || r[1] == null) return;
    var quand = rec.indexOf(r[1]) >= 0 ? 1 : (prec.indexOf(r[1]) >= 0 ? 0 : -1);
    if (quand < 0) return;
    var nom = D.epi.zone_names[r[0]], cle = parZone ? r[0] : nom[1];
    var x = acc[cle] || (acc[cle] = {prov: nom[1], zs: parZone ? nom[0] : null, a: [0, 0], c: [0, 0]});
    x.a[quand] += r[2]; x.c[quand] += r[3];
  });
  var pct = function (v) { return v[0] ? Math.round(1000 * (v[1] - v[0]) / v[0]) / 10 : null; };
  var lignes = Object.keys(acc).map(function (k) { var x = acc[k]; return (parZone ? [x.prov, x.zs] : [x.prov]).concat([x.a[0], x.a[1], pct(x.a), x.c[0], x.c[1], pct(x.c)]); });
  var col = parZone ? 3 : 2;
  lignes.sort(function (p, q) { return q[col] - p[col]; });
  var fin = function (i) { var d = jour(D.epi.weeks[i]); d.setDate(d.getDate() + 6); return d.getFullYear() + "-" + String(d.getMonth() + 1).padStart(2, "0") + "-" + String(d.getDate()).padStart(2, "0"); };
  return {lignes: lignes, periodes: [D.epi.weeks[prec[0]], fin(prec[3]), D.epi.weeks[rec[0]], fin(rec[3])], parZone: parZone ? acc : null};
}

/* ---------------------------------------------------------------- éléments d'affichage */
function kpis(cartes) {
  var n = cartes.length > 7 ? Math.ceil(cartes.length / 2) : cartes.length;
  return '<div class="vm-kpis" style="--n:' + n + '">' + cartes.map(function (c) {
    var vide = c.v == null;
    return '<div class="vm-kpi" style="--k:' + (c.k || "#1f4e9e") + '"><div class="vm-kpi-l">' + esc(c.l) + '</div><div class="vm-kpi-v' + (vide ? " vm-vide" : "") + '">'
      + esc(vide ? (c.vide || "Non calculé") : c.v) + '</div><div class="vm-kpi-d">' + esc(c.d || "") + "</div></div>";
  }).join("") + "</div>";
}
function note(t) { return '<p class="vm-note">' + esc(t) + "</p>"; }
function carte(titre, corps) { return '<section class="vm-card">' + (titre ? "<h2>" + esc(titre) + "</h2>" : "") + corps + "</section>"; }
function choix(cle, valeur, options) {
  return '<div class="vm-choix">' + options.map(function (o) {
    return '<button type="button" data-etat="' + cle + '" data-valeur="' + esc(o[0]) + '" aria-pressed="' + (o[0] === valeur) + '">' + esc(o[1]) + "</button>"; }).join("") + "</div>";
}
function tableau(id, entetes, lignes, max, libre, serre) {   // entetes : [libellé, numérique ?, décimales, formateur] ; serre : cellules sur une ligne (tableau large, à faire défiler)
  EXPORTS[id] = {entetes: entetes.map(function (e) { return e[0]; }), lignes: lignes};
  var vues = max ? lignes.slice(0, max) : lignes;
  var h = '<div class="vm-scroll"' + (libre ? ' style="max-height:none"' : "") + '><table class="vm-t' + (serre ? " vm-serre" : "") + '"><thead><tr>' + entetes.map(function (e) { return '<th class="' + (e[1] ? "n" : "") + '">' + esc(e[0]) + "</th>"; }).join("") + "</tr></thead><tbody>";
  h += vues.map(function (l) { return "<tr>" + l.map(function (v, i) {
    var e = entetes[i]; return '<td class="' + (e[1] ? "n" : "") + '">' + (e[3] ? e[3](v) : (e[1] ? nf(v, e[2]) : esc(v == null ? "—" : v))) + "</td>"; }).join("") + "</tr>"; }).join("");
  h += "</tbody></table></div>";
  if (max && lignes.length > max) h += '<p class="vm-kpi-d">' + nf(lignes.length) + " lignes ; les " + nf(max) + " premières sont affichées, l'export les contient toutes.</p>";
  return h + '<button type="button" class="vm-btn" data-export="' + id + '">Exporter en CSV</button>';
}
function csv(id) {
  var e = EXPORTS[id], q = function (v) { v = v == null ? "" : String(v); return /[";\n]/.test(v) ? '"' + v.replace(/"/g, '""') + '"' : v; };
  return "﻿" + [e.entetes].concat(e.lignes).map(function (l) { return l.map(q).join(";"); }).join("\n");
}

/* ---------------------------------------------------------------- graphiques (SVG) */
function serieHebdo(points, o) {              // points : [{t: Date, v: nombre, partiel: booléen}] ; o : {titre, couleur, barres}
  var W = 620, H = 250, m = {g: 52, d: 12, h: 12, b: 34};
  if (!points.length) return note("Aucune donnée dans la sélection.");
  var x = d3.scaleTime().domain([d3.timeDay.offset(points[0].t, -4), d3.timeDay.offset(points[points.length - 1].t, 4)]).range([m.g, W - m.d]);
  var y = d3.scaleLinear().domain([0, d3.max(points, function (p) { return p.v; }) || 1]).nice(5).range([H - m.b, m.h]);
  var s = '<svg viewBox="0 0 ' + W + " " + H + '" role="img" aria-label="' + esc(o.titre) + '" style="width:100%;height:auto">';
  y.ticks(5).forEach(function (t) { s += '<line x1="' + m.g + '" x2="' + (W - m.d) + '" y1="' + y(t) + '" y2="' + y(t) + '" stroke="#e3e7ee"/><text x="' + (m.g - 6) + '" y="' + (y(t) + 4) + '" text-anchor="end" font-size="11" fill="#5b6675">' + nf(t) + "</text>"; });
  x.ticks(d3.timeMonth.every(1)).forEach(function (t) { s += '<text x="' + x(t) + '" y="' + (H - m.b + 16) + '" text-anchor="middle" font-size="11" fill="#5b6675">' + MOIS[t.getMonth()] + "</text>"; });
  s += '<line x1="' + m.g + '" x2="' + (W - m.d) + '" y1="' + (H - m.b) + '" y2="' + (H - m.b) + '" stroke="#5b6675"/>';
  var info = function (p) { return "<title>Semaine du " + dateFr(p.iso) + " : " + nf(p.v) + (p.partiel ? " (semaine incomplète)" : "") + "</title>"; };
  if (o.barres) {
    var l = Math.max(3, (W - m.g - m.d) / points.length * 0.62);
    points.forEach(function (p) { s += '<rect x="' + (x(p.t) - l / 2) + '" y="' + y(p.v) + '" width="' + l + '" height="' + Math.max(0, H - m.b - y(p.v)) + '" fill="' + (p.partiel ? "none" : o.couleur) + '" stroke="' + o.couleur + '">' + info(p) + "</rect>"; });
  } else {
    var pleins = points.filter(function (p) { return !p.partiel; });
    s += '<path d="' + d3.line().x(function (p) { return x(p.t); }).y(function (p) { return y(p.v); })(pleins) + '" fill="none" stroke="' + o.couleur + '" stroke-width="1.8"/>';
    points.forEach(function (p) { s += '<circle cx="' + x(p.t) + '" cy="' + y(p.v) + '" r="' + (p.partiel ? 4 : 3) + '" fill="' + (p.partiel ? "#fff" : o.couleur) + '" stroke="' + o.couleur + '" stroke-width="1.5">' + info(p) + "</circle>"; });
  }
  return s + '<text x="' + m.g + '" y="' + (H - 4) + '" font-size="11" fill="#5b6675">' + esc(o.titre) + "</text></svg>";
}
function barresH(items, o) {                  // items : [{k, v}]
  if (!items.length) return note("Aucune donnée dans la sélection.");
  var W = 460, lh = 28, H = items.length * lh + 26;
  var m = {g: Math.min(210, Math.max(104, 12 + 7 * d3.max(items, function (i) { return String(i.k).length; }))), d: 70};
  var x = d3.scaleLinear().domain([0, d3.max(items, function (i) { return i.v; }) || 1]).range([m.g, W - m.d]);
  var s = '<svg viewBox="0 0 ' + W + " " + H + '" role="img" aria-label="' + esc(o.titre) + '" style="width:100%;max-width:560px;height:auto;display:block">';
  items.forEach(function (it, i) {
    var yy = i * lh + 4;
    s += '<text x="' + (m.g - 8) + '" y="' + (yy + 15) + '" text-anchor="end" font-size="12" fill="#1c2330">' + esc(it.k) + '</text><rect x="' + m.g + '" y="' + yy + '" width="' + Math.max(1, x(it.v) - m.g) + '" height="20" fill="' + (o.couleur || "#1f4e9e") + '"/>'
      + '<text x="' + (x(it.v) + 6) + '" y="' + (yy + 15) + '" font-size="12" fill="#5b6675">' + (o.fmt ? o.fmt(it.v) : nf(it.v)) + "</text>";
  });
  return s + '<text x="' + m.g + '" y="' + (H - 4) + '" font-size="11" fill="#5b6675">' + esc(o.titre) + "</text></svg>";
}
function projection(features, W, H) {         // coordonnées planes : près de l'équateur, longitude et latitude se valent
  return d3.geoPath(d3.geoIdentity().reflectY(true).fitExtent([[6, 6], [W - 6, H - 6]], {type: "FeatureCollection", features: features}));
}
var DIVERGENT = ["#2166ac", "#92c5de", "#f2f2f2", "#f4a582", "#b2182b"];
/* ---------------------------------------------------------------- cartes dynamiques : projection de Mercator, vue de chaque carte, fonds de carte */
function mercLat(lat) { return 180 / Math.PI * Math.log(Math.tan(Math.PI / 4 + lat * Math.PI / 360)); }     // latitude de Mercator, dans l'unité de la longitude (degrés) : celle des tuiles des fonds de carte
function planMercator(objet, etendue) {        // projection ajustée à l'étendue [[x0, y0], [x1, y1]] : x = tx + k × longitude, y = ty − k × latitude de Mercator
  var brut = d3.geoPath(d3.geoTransform({point: function (lon, lat) { this.stream.point(lon, -mercLat(lat)); }})).bounds(objet);
  var l = (brut[1][0] - brut[0][0]) || 1e-6, h = (brut[1][1] - brut[0][1]) || 1e-6, k = Math.min((etendue[1][0] - etendue[0][0]) / l, (etendue[1][1] - etendue[0][1]) / h);
  var tx = (etendue[0][0] + etendue[1][0]) / 2 - k * (brut[0][0] + brut[1][0]) / 2, ty = (etendue[0][1] + etendue[1][1]) / 2 - k * (brut[0][1] + brut[1][1]) / 2;
  return {k: k, tx: tx, ty: ty, point: function (p) { return [tx + k * p[0], ty - k * mercLat(p[1])]; },
          chemin: d3.geoPath(d3.geoTransform({point: function (lon, lat) { this.stream.point(tx + k * lon, ty - k * mercLat(lat)); }}))};
}
function fixe(xy, plus) {                      // élément qui garde sa taille à l'écran quand on zoome (point, nom, repère) : il ne grossit pas, il reste accroché à son lieu
  return ' class="vm-fixe" style="transform-origin:' + (+xy[0]).toFixed(1) + "px " + (+xy[1]).toFixed(1) + "px" + (plus ? ";" + plus : "") + '"';
}
var FONDS = [["", "Sans fond"], ["osm", "OpenStreetMap"], ["google", "Google plan"], ["google_sat", "Google satellite"]];
var FOND_URL = {osm: "https://tile.openstreetmap.org/{z}/{x}/{y}.png", google: "https://tile.googleapis.com/v1/2dtiles/{z}/{x}/{y}"};
var FOND_ZMAX = {osm: 19, google: 20};
var CARTES = {fond: "", vues: {}};             // fond affiché et vue (zoom, déplacement) de chaque carte, gardée tant que son cadrage de départ ne change pas
function cleGoogle() { var c = root.EMIP_CLES; return c && typeof c.google === "string" && c.google.trim() ? c.google.trim() : ""; }      // clé Google Maps Platform, fournie par l'utilisateur dans app/carte_cles.js
function pageFichier() { return !!root.location && root.location.protocol === "file:"; }      // page ouverte par double-clic : les serveurs de fonds de carte la refusent (aucune adresse d'origine)
function lieuPage(loc) {                        // où la page est servie : "local" (cet ordinateur), "reseau" (partagée par un ordinateur du même réseau), "ligne" (version statique publiée sur Internet)
  loc = loc || root.location;
  if (!loc || loc.protocol === "file:") return "local";
  var h = String(loc.hostname || "").toLowerCase();
  if (h === "" || h === "localhost" || h === "127.0.0.1" || h === "::1" || h === "[::1]") return "local";
  return /^(10\.|192\.168\.|172\.(1[6-9]|2\d|3[01])\.|169\.254\.)/.test(h) || /\.local$/.test(h) || h.indexOf(".") < 0 ? "reseau" : "ligne";
}
function fondCourant(st) { return pageFichier() ? "" : st.fond === "osm" || ((st.fond === "google" || st.fond === "google_sat") && cleGoogle()) ? st.fond : ""; }
function tuilesVisibles(v, zmax) {             // v : x = a + b × longitude, y = c − b × latitude de Mercator, fenêtre L × H, densité de pixels ; renvoie les tuiles à afficher et leur place
  var monde = 360 * v.b * (v.densite || 1), z = Math.max(0, Math.min(zmax, Math.round(Math.log(monde / 256) / Math.LN2))), n = Math.pow(2, z), cote = 360 * v.b / n;
  var x0 = Math.max(0, Math.floor(((0 - v.a) / v.b + 180) / 360 * n)), x1 = Math.min(n - 1, Math.floor(((v.L - v.a) / v.b + 180) / 360 * n));
  var y0 = Math.max(0, Math.floor((180 - v.c / v.b) / 360 * n)), y1 = Math.min(n - 1, Math.floor((180 - (v.c - v.H) / v.b) / 360 * n)), t = [];
  for (var x = x0; x <= x1 && t.length < 120; x++) for (var y = y0; y <= y1 && t.length < 120; y++)
    t.push({z: z, x: x, y: y, gauche: v.a + v.b * (-180 + 360 * x / n), haut: v.c - v.b * (180 - 360 * y / n), cote: cote});
  return t;
}
var SONDES = [8765, 8766, 8767, 8768, 8769];    // ports où le lanceur local peut répondre (les mêmes que dans scripts/serveur_local.py)
function empreinte(texte) {                     // empreinte courte d'un texte (FNV-1a, 32 bits) : la même que dans scripts/serveur_local.py
  var h = 0x811c9dc5, o = unescape(encodeURIComponent(String(texte)));      // octets UTF-8
  for (var i = 0; i < o.length; i++) h = Math.imul(h ^ o.charCodeAt(i), 0x01000193) >>> 0;
  return ("0000000" + h.toString(16)).slice(-8);
}
function cleDossier(chemin) {                   // empreinte d'un dossier : barres obliques, sans barre finale, en minuscules (comme le lanceur la calcule pour le dossier qu'il sert)
  return empreinte(String(chemin).normalize("NFC").replace(/\\/g, "/").replace(/^\/(?=[A-Za-z]:\/)/, "").replace(/\/+$/, "").toLowerCase());
}
function choixFond(st) {                       // un seul choix pour toutes les cartes de l'outil
  var f = fondCourant(st), cle = cleGoogle(), fichier = pageFichier();
  var ailleurs = lieuPage() !== "local";         // page vue depuis un autre appareil (partage, version en ligne) : sans clé, le fond Google n'est pas proposé, la clé se règle sur l'ordinateur de l'outil
  var h = '<div><div class="vm-kpi-l" style="margin-bottom:3px">Fond des cartes</div><div class="vm-choix">' + FONDS.filter(function (o) { return cle || (o[0] !== "google_sat" && !(ailleurs && o[0] === "google")); }).map(function (o) {
    var sansCle = o[0] === "google" && !cle, aide = !o[0] ? "" : sansCle ? "google" : fichier ? "fichier" : "";      // fond impossible ici : le bouton reste cliquable et dit pourquoi, au lieu de rester muet
    return aide ? '<button type="button" data-etat="fondAide" data-valeur="' + aide + '" aria-pressed="false">' + esc(sansCle ? "Google (clé à fournir)" : o[1]) + "</button>"
      : '<button type="button" data-etat="fond" data-valeur="' + o[0] + '" aria-pressed="' + (o[0] === f) + '">' + esc(o[1]) + "</button>"; }).join("") + "</div>";
  if (fichier) h += '<div class="vm-kpi-d">Fonds de carte : ouvrir l\'outil avec « Ouvrir EMIP.command ».</div>';
  return h + "</div>";
}
function aideFond(st) {                         // pourquoi le fond demandé ne peut pas s'afficher et quoi faire : affiché en tête de page quand un bouton de fond indisponible est cliqué
  if (!st.fondAide || st.tab === "donnees" || st.tab === "methodes" || st.tab === "analyses") return "";
  var fermer = ' <button type="button" class="vm-btn" data-etat="fondAide" data-valeur="">Fermer ce message</button>';
  if (st.fondAide === "google") return '<div class="vm-alerte vm-aide"><b>Fond Google : il manque votre clé.</b> Google ne donne ses fonds de carte qu\'avec une clé Google Maps Platform (service « Map Tiles API », compte Google Cloud avec facturation). '
    + "Écrire cette clé entre les guillemets du fichier <code>app/carte_cles.js</code>, puis recharger la page" + (pageFichier() ? ", ouverte avec « Ouvrir EMIP.command »" : "") + ". Le fond OpenStreetMap ne demande aucune clé." + fermer + "</div>";
  return '<div class="vm-alerte vm-aide"><b>Le fond de carte ne peut pas s\'afficher de cette façon.</b> L\'outil est ouvert ici par un double-clic sur son fichier ; OpenStreetMap et Google refusent d\'envoyer leurs images à une page ouverte ainsi. '
    + "Pour avoir le fond, ouvrir l'outil par l'une de ces deux voies :<ol><li>double-cliquer sur <b>Ouvrir EMIP.command</b>, dans le dossier du projet ;</li>"
    + "<li>ou, dans le terminal de PyCharm, lancer <code>python scripts/serveur_local.py</code>.</li></ol>"
    + "L'outil se rouvre alors à une adresse de cet ordinateur (http://127.0.0.1:8765) et le fond s'affiche. Tant que la fenêtre ainsi ouverte reste ouverte, un double-clic sur <code>app/index.html</code> y conduit aussi." + fermer + "</div>";
}
function carteZones(D, o) {                    // o : {ids, valeurs, libelle, fmt, divergent, seuils, accent, liens, sens, legendeLiens, points, palette, largeur, hauteur, cadre, arcs, noeuds, accentOr, noms, accent2, legendeAccent2, libelleManque, sansZero}
  if (!D.geo) return note("Limites des zones de santé non disponibles : la carte ne peut pas être tracée.");
  var feats = D.geo.features.filter(function (f) { return o.ids.has(f.properties.zs_id); });
  if (!feats.length) return note("Aucune zone dans la sélection.");
  var W = o.largeur || 760, H = o.hauteur || 470, PAL = o.palette || BLEUS;
  var vus = o.cadre ? feats.filter(function (f) { return o.cadre.has(f.properties.zs_id); }) : feats, bord = o.cadre && vus.length ? 36 : 6;      // cadre : la vue se règle sur ces zones, les autres restent tracées autour
  var aCadrer = vus.length ? vus : feats;
  if (o.cadreTraces && o.traces && o.traces.length) {      // la vue contient aussi les tracés (un axe sort souvent des deux zones qu'il relie)
    var sommets = [];
    o.traces.forEach(function (t) { for (var k = 0; k < t.xy.length; k += 2) sommets.push([t.xy[k], t.xy[k + 1]]); });
    if (sommets.length) aCadrer = aCadrer.concat([{type: "Feature", properties: {}, geometry: {type: "MultiPoint", coordinates: sommets}}]);
  }
  var pm = planMercator({type: "FeatureCollection", features: aCadrer}, [[bord, bord], [W - bord, H - bord]]), plan = pm.point, chemin = pm.chemin;
  var val = o.valeurs || {}, fmt = o.fmt || function (v) { return nf(v); }, seuils, teinte, classe, leg = [];
  var connues = feats.map(function (f) { return val[f.properties.zs_id]; }).filter(function (v) { return v != null; });
  if (o.divergent) {
    var abs = connues.filter(function (v) { return v !== 0; }).map(Math.abs).sort(d3.ascending);
    seuils = o.seuils || (abs.length >= 4 ? [d3.quantileSorted(abs, 0.5), d3.quantileSorted(abs, 0.85)] : [0, 0]);
    classe = function (v) { return v < -seuils[1] ? 0 : v < -seuils[0] ? 1 : v <= seuils[0] ? 2 : v <= seuils[1] ? 3 : 4; };
    teinte = function (c) { return DIVERGENT[c]; };
    leg = ["moins de " + fmt(-seuils[1]), fmt(-seuils[1]) + " à " + fmt(-seuils[0]), fmt(-seuils[0]) + " à " + fmt(seuils[0]), fmt(seuils[0]) + " à " + fmt(seuils[1]), "plus de " + fmt(seuils[1])]
      .map(function (t, i) { return [DIVERGENT[i], t]; });
  } else {
    var pos = connues.filter(function (v) { return v > 0; }).sort(d3.ascending);
    seuils = pos.length >= 5 ? Array.from(new Set([0.2, 0.4, 0.6, 0.8].map(function (q) { return d3.quantileSorted(pos, q); }))) : [];
    teinte = function (c) { return seuils.length ? PAL[Math.round(c * 4 / seuils.length)] : PAL[2]; };
    classe = function (v) { var c = 0; for (var i = 0; i < seuils.length; i++) if (v > seuils[i]) c = i + 1; return c; };
    if (seuils.length) leg = ["≤ " + fmt(seuils[0])].concat(seuils.slice(1).map(function (t, i) { return fmt(seuils[i]) + " – " + fmt(t); }), ["> " + fmt(seuils[seuils.length - 1])])
      .map(function (t, i) { return [teinte(i), t]; });
  }
  var zero = false, manque = false;
  var s = '<svg class="vm-carte" data-merc="' + pm.k + "," + pm.tx + "," + pm.ty + '" viewBox="0 0 ' + W + " " + H + '" role="img" aria-label="Carte : ' + esc(o.libelle || "zones de santé")
    + '" style="width:100%;height:auto;background:#f9fafb;border-radius:6px"><g class="vm-zoom">';
  feats.forEach(function (f) {
    var id = f.properties.zs_id, v = val[id], connu = v != null, fond;
    if (!o.valeurs) fond = "#e3e8f0";
    else if (!connu) { fond = GRIS; manque = true; }
    else if (o.divergent || v > 0) fond = teinte(classe(v));
    else { fond = "#fff"; zero = true; }
    var cz = o.clicZone ? o.clicZone(id) : null;      // [clé d'état, valeur] : la zone se choisit d'un clic ; un second clic sur elle la désélectionne
    s += '<path class="zone' + (fond === "#fff" || !o.valeurs ? " vm-z0" : "") + (cz ? " vm-zclic" : "") + '" d="' + chemin(f) + '" fill="' + fond + '"' + (id === o.accent && !o.accentOr ? ' style="stroke:#1c2330;stroke-width:2.2"' : "")
      + (cz ? ' data-clic="1" data-etat="' + esc(cz[0]) + '" data-valeur="' + esc(cz[1]) + '"' : "") + "><title>"
      + esc(f.properties.zs_name) + " (" + esc(f.properties.province_name) + ")" + (o.valeurs ? " — " + esc(o.libelle) + " : " + (connu ? fmt(v) : (o.libelleManque || "non disponible")) : "") + (cz && o.aideClic ? " — " + esc(o.aideClic) : "") + "</title></path>";
  });
  var traces = 0, ancre = {}, rayon = 4.4;
  D.geo.features.forEach(function (f) { if (f.properties.anchor) ancre[f.properties.zs_id] = plan(f.properties.anchor); });
  if (o.liens && o.liens.length && o.arcs) {   // liens : arcs fléchés du point d'ancrage de la zone de départ à celui de la zone d'arrivée ; l'épaisseur suit le flux
    var vmaxA = d3.max(o.liens, function (l) { return l.v; }) || 1, u = function (x) { return x.toFixed(1); };
    o.liens.slice().sort(function (p, q) { return q.v - p.v; }).forEach(function (l) {
      var A = ancre[l.a], B = ancre[l.b];
      if (!A || !B) return;
      var dx = B[0] - A[0], dy = B[1] - A[1], n = Math.hypot(dx, dy);
      if (n < 0.5) return;
      var w = 0.9 + 6.5 * Math.sqrt(l.v / vmaxA), c = l.c || "#7a1410", retrait = Math.min(rayon + 1.5, 0.3 * n);          // deux zones voisines : l'arc est court, il reste tracé
      var cx = (A[0] + B[0]) / 2 - dy * 0.18, cy = (A[1] + B[1]) / 2 + dx * 0.18;          // courbure du même côté du sens de marche : l'aller et le retour ne se recouvrent pas
      var tx = B[0] - cx, ty = B[1] - cy, tn = Math.hypot(tx, ty) || 1, ex = B[0] - tx / tn * retrait, ey = B[1] - ty / tn * retrait;
      traces++;
      var trace = "M" + u(A[0]) + "," + u(A[1]) + "Q" + u(cx) + "," + u(cy) + " " + u(ex) + "," + u(ey);                     // liseré clair dessous : l'arc reste lisible sur un fond foncé
      s += '<g><title>' + esc(l.t) + '</title><path d="' + trace + '" fill="none" stroke="#fff" stroke-width="' + (w + 1.8).toFixed(1) + '" stroke-opacity=".55" stroke-linecap="round"/>'
        + '<path d="' + trace + '" fill="none" stroke="' + c + '" stroke-width="' + w.toFixed(1) + '" stroke-opacity=".68" stroke-linecap="round"/>';
      if (o.sens !== false) {                    // pointe de flèche aux deux tiers de l'arc, tournée vers la zone d'arrivée
        var t = 0.66, q = 1 - t, px = q * q * A[0] + 2 * q * t * cx + t * t * ex, py = q * q * A[1] + 2 * q * t * cy + t * t * ey;
        var gx = 2 * q * (cx - A[0]) + 2 * t * (ex - cx), gy = 2 * q * (cy - A[1]) + 2 * t * (ey - cy), gn = Math.hypot(gx, gy) || 1, k = 3.6 + 1.5 * w;
        gx /= gn; gy /= gn;
        s += '<polygon points="' + u(px + gx * k) + "," + u(py + gy * k) + " " + u(px - gx * k * 0.55 - gy * k * 0.62) + "," + u(py - gy * k * 0.55 + gx * k * 0.62) + " "
          + u(px - gx * k * 0.55 + gy * k * 0.62) + "," + u(py - gy * k * 0.55 - gx * k * 0.62) + '" fill="' + c + '" fill-opacity=".92" stroke="#fff" stroke-width=".7"' + fixe([px, py]) + "/>";
      }
      s += "</g>";
    });
  } else if (o.liens && o.liens.length) {      // flux : un coin qui s'amincit vers la zone d'arrivée ; point d'ancrage = villages de la zone, pondérés par leur population
    var vmax = d3.max(o.liens, function (l) { return l.v; }) || 1;
    o.liens.slice().sort(function (p, q) { return q.v - p.v; }).forEach(function (l) {
      var A = ancre[l.a], B = ancre[l.b];
      if (!A || !B) return;
      var w = 1.4 + 8 * Math.sqrt(l.v / vmax), dx = B[0] - A[0], dy = B[1] - A[1], n = Math.hypot(dx, dy) || 1, px = -dy / n * w / 2, py = dx / n * w / 2, c = l.c || "#8a2f14";
      traces++;
      s += (o.sens === false ? '<line x1="' + A[0].toFixed(1) + '" y1="' + A[1].toFixed(1) + '" x2="' + B[0].toFixed(1) + '" y2="' + B[1].toFixed(1) + '" stroke="' + c + '" stroke-width="' + (w / 2).toFixed(1) + '" stroke-opacity=".5">'
        : '<polygon points="' + (A[0] + px).toFixed(1) + "," + (A[1] + py).toFixed(1) + " " + (A[0] - px).toFixed(1) + "," + (A[1] - py).toFixed(1) + " " + B[0].toFixed(1) + "," + B[1].toFixed(1) + '" fill="' + c + '" fill-opacity=".6" stroke="#fff" stroke-width=".4">')
        + "<title>" + esc(l.t) + "</title>" + (o.sens === false ? "</line>" : "</polygon>");
    });
  }
  if (o.accent && o.accentOr) feats.forEach(function (f) {   // zone choisie : contour doré, au-dessus des fonds et des liens
    if (f.properties.zs_id !== o.accent) return;
    var d = chemin(f);
    s += '<path d="' + d + '" fill="none" stroke="#9a6a12" stroke-width="5" stroke-linejoin="round" pointer-events="none"/><path d="' + d + '" fill="none" stroke="#f6c544" stroke-width="2.8" stroke-linejoin="round" pointer-events="none"/>';
  });
  if (o.accent2) feats.forEach(function (f) {    // seconde zone choisie : contour sombre
    if (f.properties.zs_id === o.accent2) s += '<path d="' + chemin(f) + '" fill="none" stroke="#fff" stroke-width="4.4" stroke-linejoin="round" pointer-events="none"/><path d="' + chemin(f) + '" fill="none" stroke="#1c2330" stroke-width="2.4" stroke-linejoin="round" pointer-events="none"/>';
  });
  var dansVue = function (xy) { return xy && xy[0] >= 0 && xy[0] <= W && xy[1] >= 0 && xy[1] <= H; }, nNoeuds = 0;
  if (o.noeuds) feats.forEach(function (f) {    // un nœud par zone, à son point d'ancrage
    var id = f.properties.zs_id, xy = ancre[id];
    if (!o.noeuds.ids.has(id) || !dansVue(xy)) return;
    nNoeuds++;
    var cn = o.clicZone ? o.clicZone(id) : null;      // le nœud d'une zone cliquable se clique comme la zone
    s += '<circle cx="' + xy[0].toFixed(1) + '" cy="' + xy[1].toFixed(1) + '" r="' + rayon + '" fill="#7090bf" stroke="#fff" stroke-width="1.6"' + (cn ? ' data-clic="1" data-etat="' + esc(cn[0]) + '" data-valeur="' + esc(cn[1]) + '"' : "")
      + fixe(xy, cn ? "cursor:pointer" : "") + "><title>" + esc(o.noeuds.titre ? o.noeuds.titre(id, f) : f.properties.zs_name) + (cn && o.aideClic ? " — " + esc(o.aideClic) : "") + "</title></circle>";
  });
  if (o.accent && o.accentOr && dansVue(ancre[o.accent])) {   // nœud de la zone choisie : cerclé d'or, tracé en dernier (une petite zone urbaine disparaît sous ses liens)
    var xa = ancre[o.accent];
    s += '<circle cx="' + xa[0].toFixed(1) + '" cy="' + xa[1].toFixed(1) + '" r="' + (rayon + 3.2) + '" fill="#7090bf" stroke="#9a6a12" stroke-width="4.6" pointer-events="none"' + fixe(xa) + "/>"
      + '<circle cx="' + xa[0].toFixed(1) + '" cy="' + xa[1].toFixed(1) + '" r="' + (rayon + 3.2) + '" fill="#7090bf" stroke="#f6c544" stroke-width="2.6" pointer-events="none"' + fixe(xa) + "/>";
  }
  if (o.noms && o.noms.length) {               // noms des zones voulues, dans l'ordre donné ; un nom qui en recouvrirait un autre n'est pas écrit
    var poses = [], parId = {};
    feats.forEach(function (f) { parId[f.properties.zs_id] = f; });
    o.noms.forEach(function (id) {
      var f = parId[id], xy = ancre[id];
      if (!f || !dansVue(xy)) return;
      var nomZ = f.properties.zs_name, l = 6.3 * nomZ.length + 6, x = Math.min(W - l / 2 - 2, Math.max(l / 2 + 2, xy[0])), y = xy[1] - rayon - 5 < 12 ? xy[1] + rayon + 14 : xy[1] - rayon - 5;
      if (poses.some(function (q) { return Math.abs(q[0] - x) < (q[2] + l) / 2 && Math.abs(q[1] - y) < 13; })) return;
      poses.push([x, y, l]);
      s += '<text x="' + x.toFixed(1) + '" y="' + y.toFixed(1) + '" text-anchor="middle" font-size="11.5" font-weight="' + (id === o.accent ? 700 : 600) + '" fill="#2b3442" stroke="#fff" stroke-width="3" stroke-opacity=".85" paint-order="stroke" pointer-events="none"' + fixe(xy) + ">"
        + esc(nomZ) + "</text>";
    });
  }
  (o.traces || []).forEach(function (t) {       // tracés (longitude, latitude alternées), par exemple le tronçon d'un emplacement proposé
    var d = "";
    for (var k = 0; k < t.xy.length; k += 2) { var q = plan([t.xy[k], t.xy[k + 1]]); d += (k ? "L" : "M") + q[0].toFixed(1) + "," + q[1].toFixed(1); }
    s += '<path d="' + d + '" fill="none" stroke="' + (t.c || "#b8301f") + '" stroke-width="' + (t.w || 3) + '" stroke-linecap="round" stroke-linejoin="round" pointer-events="none"/>';
  });
  (o.points || []).forEach(function (p) {       // points : par défaut rond jaune (activé) ou carré blanc ; couleur, forme et texte au choix
    var xy = plan([p.lon, p.lat]);
    if (!xy || xy[0] < 0 || xy[0] > W || xy[1] < 0 || xy[1] > H) return;
    var rond = p.forme ? p.forme === "rond" : !!p.actif, fond = p.c || (p.actif ? "#f2c200" : "#fff"), r = p.r || 4.5;
    var clic = (p.clic ? ' data-clic="1" data-etat="' + esc(p.clic[0]) + '" data-valeur="' + esc(p.clic[1]) + '"' : "") + fixe(xy, p.clic ? "cursor:pointer" : "");      // clic : [clé d'état, valeur] ; un second clic sur le même point le désélectionne
    if (p.accent) s += '<circle cx="' + xy[0].toFixed(1) + '" cy="' + xy[1].toFixed(1) + '" r="' + (r + 5.5) + '" fill="none" stroke="#9a6a12" stroke-width="4.4" pointer-events="none"' + fixe(xy) + "/>"
      + '<circle cx="' + xy[0].toFixed(1) + '" cy="' + xy[1].toFixed(1) + '" r="' + (r + 5.5) + '" fill="none" stroke="#f6c544" stroke-width="2.4" pointer-events="none"' + fixe(xy) + "/>";
    s += (rond ? '<circle cx="' + xy[0].toFixed(1) + '" cy="' + xy[1].toFixed(1) + '" r="' + r + '" fill="' + fond + '" stroke="#1c2330" stroke-width="1.2"' + clic + ">"
               : '<rect x="' + (xy[0] - r + 0.5).toFixed(1) + '" y="' + (xy[1] - r + 0.5).toFixed(1) + '" width="' + (2 * r - 1) + '" height="' + (2 * r - 1) + '" fill="' + fond + '" stroke="#1c2330" stroke-width="1.4"' + clic + ">")
      + "<title>" + esc(p.titre || (p.nom + " — " + p.categorie + ", " + p.nature + " — " + p.statut)) + "</title>" + (rond ? "</circle>" : "</rect>");
  });
  (o.reperes || []).slice().reverse().forEach(function (p) {   // repères numérotés ; le premier de la liste est tracé en dernier, donc au-dessus
    var xy = plan([p.lon, p.lat]);
    if (!xy || xy[0] < 0 || xy[0] > W || xy[1] < 0 || xy[1] > H) return;
    var t = String(p.n), r = t.length > 2 ? 10.5 : 8.5;
    s += "<g" + fixe(xy) + "><title>" + esc(p.titre || t) + '</title><circle cx="' + xy[0].toFixed(1) + '" cy="' + xy[1].toFixed(1) + '" r="' + r + '" fill="' + (p.c || "#b8301f") + '" stroke="#fff" stroke-width="1.6"/>'
      + '<text x="' + xy[0].toFixed(1) + '" y="' + (xy[1] + 3.4).toFixed(1) + '" text-anchor="middle" font-size="' + (t.length > 2 ? 8.5 : 9.5) + '" font-weight="700" fill="#fff" pointer-events="none">' + esc(t) + "</text></g>";
  });
  if (o.etiquettes || o.etiquettesLibres) {     // valeur écrite sur chaque unité : {id: texte}, ou à un endroit donné : [{xy, texte}] ; une étiquette qui en recouvrirait une autre n'est pas écrite
    var posesE = [], aEcrire = (o.etiquettesLibres || []).map(function (e) { return [plan(e.xy), e.texte]; });
    (o.ordreEtiquettes || Object.keys(o.etiquettes || {})).forEach(function (id) { aEcrire.push([ancre[id], (o.etiquettes || {})[id]]); });
    aEcrire.forEach(function (paire) {
      var xy = paire[0], txt = paire[1];
      if (!txt || !dansVue(xy)) return;
      var lignesE = String(txt).split("\n"), l = 6.1 * d3.max(lignesE, function (q) { return q.length; }) + 8, ht = 13 * lignesE.length;
      if (posesE.some(function (q) { return Math.abs(q[0] - xy[0]) < (q[2] + l) / 2 && Math.abs(q[1] - xy[1]) < (q[3] + ht) / 2; })) return;
      posesE.push([xy[0], xy[1], l, ht]);
      lignesE.forEach(function (q, i) {
        s += '<text x="' + xy[0].toFixed(1) + '" y="' + (xy[1] - (lignesE.length - 1) * 6.5 + i * 13 + 4).toFixed(1) + '" text-anchor="middle" font-size="' + (i ? 11.5 : 10.5) + '" font-weight="' + (i ? 700 : 500)
          + '" fill="#1c2330" stroke="#fff" stroke-width="3" stroke-opacity=".85" paint-order="stroke" pointer-events="none"' + fixe(xy) + ">" + esc(q) + "</text>";
      });
    });
  }
  s += '</g></svg><div class="vm-leg">' + (zero && !o.sansZero ? '<span><i style="background:#fff"></i>0</span>' : "") + leg.map(function (l) { return '<span><i style="background:' + l[0] + '"></i>' + esc(l[1]) + "</span>"; }).join("")
    + (manque ? '<span><i style="background:' + GRIS + '"></i>' + esc(o.libelleManque || "non disponible") + "</span>" : "")
    + (nNoeuds ? '<span><svg width="12" height="12"><circle cx="6" cy="6" r="4.4" fill="#7090bf" stroke="#fff" stroke-width="1.4"/></svg> zone de santé</span>' : "")
    + (o.accent && o.accentOr ? '<span><svg width="14" height="12"><rect x="1.5" y="1.5" width="11" height="9" fill="none" stroke="#9a6a12" stroke-width="3"/><rect x="1.5" y="1.5" width="11" height="9" fill="none" stroke="#f6c544" stroke-width="1.6"/></svg> zone choisie</span>' : "")
    + (o.accent2 ? '<span><svg width="14" height="12"><rect x="1.5" y="1.5" width="11" height="9" fill="none" stroke="#1c2330" stroke-width="2.2"/></svg> ' + esc(o.legendeAccent2 || "seconde zone") + "</span>" : "")
    + (traces ? "<span>" + esc(o.legendeLiens || "Flux : le trait s'amincit vers la zone d'arrivée, sa largeur suit le volume.") + "</span>" : "")
    + (o.legendePoints ? o.legendePoints.map(function (l) { return '<span><svg width="12" height="12">' + (l[2] === "carre" ? '<rect x="2" y="2" width="8" height="8" fill="' + l[0] + '" stroke="#1c2330" stroke-width="1.3"/>'
          : '<circle cx="6" cy="6" r="4.5" fill="' + l[0] + '" stroke="#1c2330"/>') + "</svg> " + esc(l[1]) + "</span>"; }).join("")
      : o.points && o.points.length ? '<span><svg width="12" height="12"><circle cx="6" cy="6" r="4.5" fill="#f2c200" stroke="#1c2330"/></svg> point de contrôle activé</span><span><svg width="12" height="12"><rect x="2" y="2" width="8" height="8" fill="#fff" stroke="#1c2330" stroke-width="1.4"/></svg> non activé</span>' : "")
    + (o.legendeTraces ? '<span><svg width="20" height="10"><line x1="2" y1="5" x2="18" y2="5" stroke="#b8301f" stroke-width="3.2" stroke-linecap="round"/></svg> ' + esc(o.legendeTraces) + "</span>" : "")
    + (o.reperes && o.reperes.length ? '<span><svg width="14" height="14"><circle cx="7" cy="7" r="6" fill="' + (o.couleurReperes || "#b8301f") + '" stroke="#fff"/></svg> ' + esc(o.legendeReperes || "repère numéroté") + "</span>" : "")
    + (o.valeurs && !o.divergent && seuils.length ? "<span>Classes par quintiles des zones affichées.</span>" : "") + "<span>Survoler pour lire les valeurs.</span></div>";
  return s;
}
function choroplethe(D, valeurs, ids, libelle, fmt) { return carteZones(D, {valeurs: valeurs, ids: ids, libelle: libelle, fmt: fmt}); }
function carteAires(Z, valeurs, libelle, fmt, avecChiffre) { // aires de santé d'une zone, colorées par classes ; valeurs : une par aire, null si inconnue ; avecChiffre : la valeur est écrite sous le nom
  var x0 = Infinity, x1 = -Infinity, y0 = Infinity, y1 = -Infinity;
  Z.aires.forEach(function (a) { a[2].forEach(function (pol) { var r = pol[0]; for (var k = 0; k < r.length; k += 2) { x0 = Math.min(x0, r[k]); x1 = Math.max(x1, r[k]); y0 = Math.min(y0, r[k + 1]); y1 = Math.max(y1, r[k + 1]); } }); });
  var W = 760, H = 470, m0 = mercLat(y0 / 1e5), m1 = mercLat(y1 / 1e5), ech = Math.min((W - 12) / ((x1 - x0) / 1e5 || 1e-9), (H - 12) / ((m1 - m0) || 1e-9)), ox = (W - (x1 - x0) / 1e5 * ech) / 2, oy = (H - (m1 - m0) * ech) / 2;
  var X = function (v) { return (ox + (v - x0) / 1e5 * ech).toFixed(1); }, Y = function (v) { return (oy + (m1 - mercLat(v / 1e5)) * ech).toFixed(1); };      // même projection que les zones : x = tx + k × longitude, y = ty − k × latitude de Mercator
  var pos = valeurs.filter(function (v) { return v != null && v > 0; }).sort(d3.ascending);
  var seuils = pos.length >= 5 ? Array.from(new Set([0.2, 0.4, 0.6, 0.8].map(function (q) { return d3.quantileSorted(pos, q); }))) : [];
  var teinte = function (c) { return seuils.length ? BLEUS[Math.round(c * 4 / seuils.length)] : BLEUS[2]; }, classe = function (v) { var c = 0; for (var i = 0; i < seuils.length; i++) if (v > seuils[i]) c = i + 1; return c; };
  var zero = false, manque = false, noms = "", s = '<svg class="vm-carte" data-merc="' + ech + "," + (ox - x0 / 1e5 * ech) + "," + (oy + m1 * ech) + '" viewBox="0 0 ' + W + " " + H + '" role="img" aria-label="Carte des aires de santé : ' + esc(libelle)
    + '" style="width:100%;height:auto;background:#f9fafb;border-radius:6px"><g class="vm-zoom">';
  Z.aires.forEach(function (a, i) {
    var v = valeurs[i], d = "", sx = 0, sy = 0, n = 0;
    a[2].forEach(function (pol, p) { pol.forEach(function (r, q) { for (var k = 0; k < r.length; k += 2) { d += (k ? "L" : "M") + X(r[k]) + "," + Y(r[k + 1]); if (!p && !q) { sx += +X(r[k]); sy += +Y(r[k + 1]); n++; } } d += "Z"; }); });
    if (v == null) manque = true; else if (!(v > 0)) zero = true;
    s += '<path class="vm-aire' + (v === 0 ? " vm-z0" : "") + '" d="' + d + '" fill-rule="evenodd" fill="' + (v == null ? GRIS : v > 0 ? teinte(classe(v)) : "#fff") + '" stroke="' + LIMITE + '" stroke-width=".9"><title>' + esc(a[1]) + " — " + esc(libelle) + " : " + (v == null ? "non disponible" : fmt(v)) + "</title></path>";
    if (Z.aires.length <= 30 && n) noms += '<text x="' + (sx / n).toFixed(1) + '" y="' + (sy / n).toFixed(1) + '" text-anchor="middle" font-size="10.5" fill="#1c2330" stroke="#fff" stroke-width="2.6" paint-order="stroke" pointer-events="none"' + fixe([sx / n, sy / n]) + ">" + esc(a[1]) + "</text>"
      + (avecChiffre && v != null ? '<text x="' + (sx / n).toFixed(1) + '" y="' + (sy / n + 12.5).toFixed(1) + '" text-anchor="middle" font-size="11.5" font-weight="700" fill="#1c2330" stroke="#fff" stroke-width="2.8" paint-order="stroke" pointer-events="none"' + fixe([sx / n, sy / n]) + ">" + esc(fmt(v)) + "</text>" : "");
  });
  var leg = seuils.length ? ["≤ " + fmt(seuils[0])].concat(seuils.slice(1).map(function (t, i) { return fmt(seuils[i]) + " – " + fmt(t); }), ["> " + fmt(seuils[seuils.length - 1])]) : [];
  return s + noms + '</g></svg><div class="vm-leg">' + (zero ? '<span><i style="background:#fff"></i>0</span>' : "") + leg.map(function (t, i) { return '<span><i style="background:' + teinte(i) + '"></i>' + esc(t) + "</span>"; }).join("")
    + (manque ? '<span><i style="background:' + GRIS + '"></i>non disponible</span>' : "") + "<span>Survoler une aire pour lire sa valeur.</span></div>";
}
function carteAiresZone(D, st, titre, lignes, libelle, fmt) {   // lignes : [[nom d'aire, valeur]] ; carte des aires de la zone choisie, si son fichier est chargé
  var cartes = D.network && D.network.maps;
  if (!st.zone || !cartes || !cartes[st.zone]) return "";
  var Z = zoneReseau(st);
  if (!Z) return carte(titre, '<p class="vm-note" id="reseau-attente">Chargement de la carte des aires de santé…</p>');
  var parNom = {}, trouves = 0;
  lignes.forEach(function (l) { parNom[norme(l[0])] = l[1]; });
  var valeurs = Z.aires.map(function (a) { var k = norme(a[1]); if (k in parNom) { trouves++; return parNom[k]; } return null; });
  return carte(titre + " — zone de santé " + Z.nom, carteAires(Z, valeurs, libelle, fmt)
    + (lignes.length > trouves ? '<p class="vm-kpi-d">' + (lignes.length - trouves) + " aire(s) du tableau ne figurent pas sur la carte : leur nom n'a pas été retrouvé dans le référentiel des aires.</p>" : ""));
}
function cartePoints(D, pts, province) {
  if (!D.geo) return note("Limites des zones de santé non disponibles : la carte ne peut pas être tracée.");
  var feats = D.geo.features.filter(function (f) { return !province || f.properties.province_name === province; });
  var W = 760, H = 470, id = d3.geoIdentity().reflectY(true).fitExtent([[6, 6], [W - 6, H - 6]], {type: "FeatureCollection", features: feats}), chemin = d3.geoPath(id);
  var s = '<svg viewBox="0 0 ' + W + " " + H + '" role="img" aria-label="Carte des points de contrôle" style="width:100%;height:auto;background:#f9fafb;border-radius:6px">';
  feats.forEach(function (f) { s += '<path d="' + chemin(f) + '" fill="#e3e8f0" stroke="' + LIMITE + '" stroke-width=".7"/>'; });
  pts.forEach(function (p) {
    var xy = id([p.lon, p.lat]);
    if (!xy || xy[0] < 0 || xy[0] > W || xy[1] < 0 || xy[1] > H) return;
    s += (p.actif ? '<circle cx="' + xy[0] + '" cy="' + xy[1] + '" r="5" fill="#1f4e9e" stroke="#fff" stroke-width="1.2">'
                  : '<rect x="' + (xy[0] - 4.5) + '" y="' + (xy[1] - 4.5) + '" width="9" height="9" fill="#fff" stroke="#5b6675" stroke-width="1.6">')
      + "<title>" + esc(p.nom) + " — " + esc(p.categorie) + ", " + esc(p.nature) + " — " + esc(p.statut) + " — ZS déclarée : " + esc(p.zone) + "</title>" + (p.actif ? "</circle>" : "</rect>");
  });
  return s + '</svg><div class="vm-leg"><span><svg width="14" height="14"><circle cx="7" cy="7" r="5" fill="#1f4e9e"/></svg>activé</span>'
    + '<span><svg width="14" height="14"><rect x="2.5" y="2.5" width="9" height="9" fill="#fff" stroke="#5b6675" stroke-width="1.6"/></svg>non activé</span><span>Survoler un point pour lire son nom.</span></div>';
}

/* ---------------------------------------------------------------- points de contrôle : zone d'après la position */
function dansAnneau(x, y, a) {
  var dedans = false;
  for (var i = 0, j = a.length - 1; i < a.length; j = i++)
    if ((a[i][1] > y) !== (a[j][1] > y) && x < (a[j][0] - a[i][0]) * (y - a[i][1]) / (a[j][1] - a[i][1]) + a[i][0]) dedans = !dedans;
  return dedans;
}
function dansGeometrie(x, y, g) {
  var polys = g.type === "Polygon" ? [g.coordinates] : g.coordinates;
  return polys.some(function (p) { return p.length && dansAnneau(x, y, p[0]) && !p.slice(1).some(function (trou) { return dansAnneau(x, y, trou); }); });
}
function norme(t) { return String(t == null ? "" : t).normalize("NFD").replace(/[\u0300-\u036f]/g, "").toLowerCase().replace(/[^a-z0-9]+/g, ""); }
function pointsLocalises(D) {                 // la zone lue sur la carte s'ajoute à la zone déclarée, sans la remplacer
  if (D._points) return D._points;
  D._points = (D.points || []).map(function (p) {
    if (p.localise) return Object.assign({}, p, {zsPos: p.zs_position, provPos: p.province_position});
    var f = D.geo ? D.geo.features.find(function (g) { return dansGeometrie(p.lon, p.lat, g.geometry); }) : null;
    return Object.assign({}, p, {zsPos: f ? f.properties.zs_name : null, provPos: f ? f.properties.province_name : null});
  });
  return D._points;
}
function pointsSel(D, st) {
  return pointsLocalises(D).filter(function (p) { return !st.province || !(D.geo || p.localise) || p.provPos === st.province; });
}

/* ---------------------------------------------------------------- en-tête, onglets, filtres */
function enTete(D) {
  var m = D.meta;
  var lignes = String(m.title || "").split(" : ");        // « Système de Gestion de l'Incident MVE 17 : Epidemic Mobility Intelligence Platform » : une ligne par partie
  return (m.logo ? '<img class="vm-logo" src="' + esc(m.logo) + '" alt="Sceau de la Présidence de la République">' : "")
    + '<div><div class="vm-eyebrow">' + esc(m.surtitle) + '</div><h1 class="vm-title">'
    + lignes.map(function (l, i) { return '<span class="vm-title-l' + (i && i === lignes.length - 1 ? " vm-title-nom" : "") + '">' + esc(l) + "</span>"; }).join("") + '</h1><p class="vm-sub">' + esc(m.subtitle)      // dernière ligne : le nom de l'outil, en bleu (demande du 21/12)
    + (m.data_date_fr ? " · " + esc(m.data_date_fr) : "") + "</p></div>";
}
function onglets(st) {
  return TABS.map(function (t) { return '<button type="button" class="vm-tab" role="tab" data-tab="' + t[0] + '" aria-selected="' + (st.tab === t[0]) + '">' + t[1] + "</button>"; }).join("");
}
function selecteur(cle, libelle, valeur, options) {
  return "<label>" + esc(libelle) + '<select data-etat="' + cle + '">' + options.map(function (o) {
    return '<option value="' + esc(o[0]) + '"' + (String(o[0]) === String(valeur == null ? "" : valeur) ? " selected" : "") + ">" + esc(o[1]) + "</option>"; }).join("") + "</select></label>";
}
function filtres(D, st) {
  if (st.tab === "methodes" || st.tab === "analyses") return "";      // les méthodes et le diagnostic des analyses ne dépendent ni de la province, ni de la zone, ni du fond de carte
  var provs = D.meta.provinces || [], h = selecteur("province", "Province", st.province, [["", "Les " + provs.length + " provinces"]].concat(provs.map(function (p) { return [p, p]; })));
  if (D.population) {
    var zs = D.population.zones.filter(function (z) { return !st.province || z[2] === st.province; }).map(function (z) { return [z[0], z[1] + (st.province ? "" : " (" + z[2] + ")")]; })
      .sort(function (a, b) { return a[1].localeCompare(b[1], "fr"); });
    h += selecteur("zone", "Zone de santé", st.zone, [["", "Toutes les zones"]].concat(zs));
  }
  if (D.epi && D.epi.weeks.length && (st.tab === "apercu" || st.tab === "epidemio")) {
    h += calendriers(D, st, false);
  }
  if (st.tab === "controle" && D.checkpoints && D.checkpoints.weeks.length && pcMode(D, st) !== "proposes") {      // la période ne porte que sur l'activité des points existants
    h += calendriers(D, st, true);
  }
  return h + (st.tab === "donnees" ? "" : choixFond(st));
}
function periodeTexte(D, st) {
  var sem = semaines(D, st);
  return "semaines du " + dateFr(D.epi.weeks[sem.w0]) + " au " + dateFr(D.epi.weeks[sem.w1]);
}
function etatChip(v) {
  var t = String(v || ""), eteint = /^(Non |En attente|À lancer|Aucune)/.test(t);
  return '<span class="vm-chip' + (eteint ? " vm-chip-off" : "") + '" style="white-space:normal">' + esc(t) + "</span>";
}
function tableModules(D, id, etapes) {
  var lignes = D.modules.filter(function (m) { return !etapes || etapes.indexOf(m[0]) >= 0; });
  return tableau(id, [["Étape"], ["Module"], ["État", 0, 0, etatChip], ["Dernière exécution"]], lignes.map(function (m) { return [m[0], m[1], m[2], m[3] || null]; }), 0, true);
}
function serieEpi(D, st, e, champ) {
  var sem = semaines(D, st), pts = [];
  for (var i = sem.w0; i <= sem.w1; i++) pts.push({t: jour(D.epi.weeks[i]), iso: D.epi.weeks[i], v: e.parSem[i] ? e.parSem[i][champ] : 0, partiel: semaineIncomplete(D, i)});
  return pts;
}
function alerteClassification(D) {
  return D.epi && D.epi.unreadable ? '<p class="vm-alerte"><b>Cas confirmés non disponibles.</b> Au dernier import, les codes de la colonne de classification (CC, CP, CS, NC) n\'ont pas été reconnus : '
    + "aucun cas n'a donc été compté, et aucun chiffre de cas n'est affiché. Relancer <code>python -m src.epidemiology.alerts_import</code> puis <code>python -m src.monitoring.dashboard_export</code>.</p>" : "";
}
function casOuVide(D, v) { return D.epi.unreadable ? null : nf(v); }

/* ---------------------------------------------------------------- sections */
function apercu(D, st) {
  var zs = zonesSel(D, st), ids = zoneIds(D, st), e = D.epi ? epiAgg(D, st) : null, pts = pointsSel(D, st);
  var sansPop = zs.filter(function (z) { return z.pop == null; }).length;
  var source = D.population ? String(D.population.provider || "").split(" (")[0] + (D.population.period ? " " + D.population.period : "") : "";
  var h = kpis([
    {l: "Provinces", v: D.population ? nf(new Set(zs.map(function (z) { return z.prov; })).size) : nf((D.meta.provinces || []).length), d: "périmètre de l'étude"},
    {l: "Zones de santé", v: D.population ? nf(zs.length) : null, vide: "Non importé"},
    {l: "Aires de santé", v: D.population ? nf(D.population.areas.filter(function (a) { return ids.has(a[0]); }).length) : null, vide: "Non importé"},
    {l: "Population", v: D.population && sansPop < zs.length ? nf(somme(zs, function (z) { return z.pop; })) : null, d: sansPop ? sansPop + " zone(s) sans valeur, non comptée(s)" : "somme des mailles · " + source},
    {l: "Points de contrôle", v: D.points.length ? nf(pts.length) : null, vide: "Aucun fichier", d: D.points.length ? nf(pts.filter(function (p) { return p.actif; }).length) + " activés" : ""},
    {l: "Alertes notifiées", v: e ? nf(e.tot.alerts) : null, vide: "Non importé", d: e ? periodeTexte(D, st) : "", k: "#8a2f14"},
    {l: "Cas confirmés", v: e ? casOuVide(D, e.tot.cases) : null, vide: e ? "Classification non reconnue" : "Non importé", d: e && !D.epi.unreadable ? nf(e.tot.probable) + " probables · " + nf(e.tot.suspect) + " suspects" : "", k: "#c1272d"},
    {l: "Admissions en CTE", v: e ? nf(e.soins.adm) : null, vide: "Non importé", d: e ? nf(e.soins.sorties) + " sorties" : "", k: "#8a2f14"},
    {l: "Réseau routier", v: D.network ? nf(D.network.graph.km) + " km" : null, d: D.network ? (fluxCalcules(D) ? "flux de mobilité portés sur " + nf(D.network.flows.edges.km_with_flow) + " km" : nf(D.network.graph.nodes) + " nœuds · " + nf(D.network.graph.edges) + " tronçons") : "étape 2", k: "#5b6675"},
    {l: "Hubs et indices de risque", v: null, d: "étapes 4 et 6", k: "#5b6675"}
  ]);
  h += alerteClassification(D);
  var gauche = !e ? carte("Alertes notifiées par semaine", note("Alertes non importées : lancer python -m src.epidemiology.alerts_import."))
    : carte("Alertes notifiées par semaine", serieHebdo(serieEpi(D, st, e, "alerts"), {titre: "Alertes par semaine de rapportage (lundi-dimanche) ; cercle vide : semaine incomplète", couleur: "#1f4e9e"}))
      + (D.epi.unreadable ? "" : carte("Cas confirmés par semaine", serieHebdo(serieEpi(D, st, e, "cases"), {titre: "Cas confirmés par semaine de rapportage ; barre vide : semaine incomplète", couleur: "#c1272d", barres: true})));
  var synthese = "";
  if (D.geo) {
    var fondS = null;                         // les 40 flux de mobilité tracés en gris sur cette carte ont été retirés (demande du 21/12) ; ils restent dans l'onglet Mobilité
    if (e && !D.epi.unreadable) { fondS = {}; ids.forEach(function (id) { fondS[id] = e.parZone[id] ? e.parZone[id].cases : 0; }); }
    synthese = carte("Carte de synthèse" + (fondS ? " : cas confirmés et points de contrôle" : ""), carteZones(D, {ids: ids, valeurs: fondS, libelle: "Cas confirmés", points: pcCliquables(D, pts, st), accent: st.zone || null}) + pcFicheSous(D, st));
  }
  h += synthese ? '<div class="vm-grid2"><div class="vm-col">' + gauche + '</div><div class="vm-col">' + synthese + "</div></div>" : '<div class="vm-col">' + gauche + "</div>";      // le tableau « État des modules » a été retiré de cet onglet (demande du 19/12)
  return h;                                    // la note de bas d'onglet (« Seules des valeurs calculées… ») a été retirée (demande du 21/12)
}

function chiffresEntite(titre, lignes, pied) {   // panneau de chiffres placé à côté de la carte d'une entité : [[libellé, valeur, détail, texte si absent]] ; la première ligne est en grand
  return carte(titre, '<div class="vm-chiffres">' + lignes.map(function (l, i) {
    return '<div class="vm-chiffre' + (i ? "" : " vm-chiffre-1") + '"><div class="vm-kpi-l">' + esc(l[0]) + '</div><div class="vm-chiffre-v' + (l[1] == null ? " vm-vide" : "") + '">' + esc(l[1] == null ? (l[3] || "Non disponible") : l[1])
      + "</div>" + (l[2] ? '<div class="vm-kpi-d">' + esc(l[2]) + "</div>" : "") + "</div>"; }).join("") + "</div>" + (pied || ""));
}
var POP_BLOCS = [["classement", "Classement (graphique)"], ["provinces", "Tableau par province"], ["zones", "Tableau par zone de santé"], ["aires", "Tableau par aire de santé"], ["source", "Source et contrôles"]];
function population(D, st) {
  if (!D.population) return note("Population non calculée : lancer python -m src.spatial.population_analysis, puis python -m src.monitoring.dashboard_export.");
  var zs = zonesSel(D, st), ids = zoneIds(D, st), noms = {};
  D.population.zones.forEach(function (z) { noms[z[0]] = z[1]; });
  var aires = D.population.areas.filter(function (a) { return ids.has(a[0]); });
  var connues = zs.filter(function (z) { return z.pop != null; }), sansPop = zs.length - connues.length;
  var pop = somme(connues, function (z) { return z.pop; }), km2 = somme(connues, function (z) { return z.km2; });
  var signalees = zs.filter(function (z) { return z.flag === "a_verifier"; }), controle = D.population.plausibility || {checked: false}, S = D.population.sex;
  var parSexe = zs.filter(function (z) { return z.men != null && z.women != null; }), sexe = parSexe.length > 0, hommes = sexe ? somme(parSexe, function (z) { return z.men; }) : null, femmes = sexe ? somme(parSexe, function (z) { return z.women; }) : null;
  var partF = function (h, f) { return h != null && f != null && h + f > 0 ? 100 * f / (h + f) : null; };
  var uneZone = st.zone && zs.length === 1, entite = uneZone ? "Zone de santé de " + zs[0].zs : st.province ? "Province : " + st.province : "Les " + (D.meta.provinces || []).length + " provinces suivies";
  var mesures = [["population", "Population"], ["density", "Densité"]].concat(sexe ? [["women", "Part des femmes"]] : []), mesure = mesures.some(function (m) { return m[0] === st.popMeasure; }) ? st.popMeasure : "population";
  var libelle = {population: "Population", density: "Habitants par km²", women: "Part des femmes (%)"}[mesure], fmt = function (v) { return mesure === "population" ? nf(v) : nf(v, 1) + (mesure === "women" ? " %" : ""); };
  // ---- carte de l'entité, avec le chiffre écrit sur chaque unité quand la place le permet
  var corps, cartes = D.network && D.network.maps, Z = uneZone ? zoneReseau(st) : null;
  if (uneZone && cartes && cartes[st.zone] && !Z) corps = '<p class="vm-note" id="reseau-attente">Chargement de la carte des aires de santé…</p>';
  else if (uneZone && Z) {
    var parNom = {};
    aires.forEach(function (a) { parNom[norme(a[1])] = mesure === "population" ? a[2] : mesure === "density" ? (a[2] != null && a[3] > 0 ? a[2] / a[3] : null) : partF(a[5], a[6]); });
    corps = carteAires(Z, Z.aires.map(function (a) { var k = norme(a[1]); return k in parNom ? parNom[k] : null; }), libelle, fmt, true)
      + '<p class="vm-kpi-d">Aires de santé de la zone ; le chiffre de chaque aire est écrit sous son nom quand la zone compte 30 aires au plus, sinon il se lit au survol.</p>';
  } else {
    var valeurs = {}, etiquettes = {}, libres = [];
    zs.forEach(function (z) { valeurs[z.id] = mesure === "population" ? z.pop : mesure === "density" ? z.dens : partF(z.men, z.women); });
    if (st.province || uneZone) zs.forEach(function (z) { if (valeurs[z.id] != null) etiquettes[z.id] = z.zs + "\n" + fmt(valeurs[z.id]); });
    else if (D.geo) {                           // toutes les provinces : un chiffre par province, posé au milieu de ses zones (moyenne des points d'ancrage pondérée par la population)
      var ancres = {};
      D.geo.features.forEach(function (f) { if (f.properties.anchor) ancres[f.properties.zs_id] = f.properties.anchor; });
      d3.rollups(connues.filter(function (z) { return ancres[z.id]; }), function (g) {
        var p = somme(g, function (z) { return z.pop; }), k = somme(g, function (z) { return z.km2; }), gs = g.filter(function (z) { return z.men != null && z.women != null; });
        var v = mesure === "population" ? p : mesure === "density" ? (k > 0 ? p / k : null) : partF(gs.length ? somme(gs, function (z) { return z.men; }) : null, gs.length ? somme(gs, function (z) { return z.women; }) : null);
        return {xy: [somme(g, function (z) { return z.pop * ancres[z.id][0]; }) / (p || 1), somme(g, function (z) { return z.pop * ancres[z.id][1]; }) / (p || 1)], v: v};
      }, function (z) { return z.prov; }).forEach(function (r) { if (r[1].v != null) libres.push({xy: r[1].xy, texte: r[0] + "\n" + fmt(r[1].v)}); });
    }
    corps = carteZones(D, {ids: ids, valeurs: valeurs, libelle: libelle, fmt: fmt, largeur: 760, hauteur: 520, etiquettes: etiquettes, etiquettesLibres: libres,
        ordreEtiquettes: zs.slice().sort(function (a, b) { return (b.pop || 0) - (a.pop || 0); }).map(function (z) { return z.id; })})
      + '<p class="vm-kpi-d">' + (st.province ? "Le chiffre de chaque zone de santé est écrit sous son nom ; quand deux noms se recouvriraient, seule la zone la plus peuplée est écrite, les autres se lisent au survol."
        : "Le chiffre de chaque province est écrit sur la carte ; choisir une province pour lire celui de chaque zone de santé, puis une zone pour celui de chaque aire.") + "</p>";
  }
  var gauche = carte((uneZone ? "Aires de santé — " : "Carte — ") + entite, choix("popMeasure", mesure, mesures) + corps);
  var villages = aires.some(function (a) { return a[4] != null; }) ? somme(aires, function (a) { return a[4]; }) : null, pF = partF(hommes, femmes);
  var droite = chiffresEntite("Chiffres — " + entite, [
    ["Population", connues.length ? nf(pop) : null, sansPop ? sansPop + " zone(s) sans valeur, non comptée(s)" : "somme des mailles de population"],
    ["Hommes", sexe ? nf(hommes) : null, sexe && pF != null ? nf(100 - pF, 1) + " %" : "", "Non calculé"],
    ["Femmes", sexe ? nf(femmes) : null, sexe && pF != null ? nf(pF, 1) + " %" : "", "Non calculé"],
    ["Densité", km2 ? nf(pop / km2, 1) + " hab./km²" : null, ""],
    ["Superficie", km2 ? nf(km2) + " km²" : null, ""],
    ["Zones de santé", nf(zs.length), ""],
    ["Aires de santé", nf(aires.length), ""],
    ["Villages (GRID3)", villages == null ? null : nf(villages), "dans ces aires"],
    ["Zones à vérifier", controle.checked ? nf(signalees.length) : null, controle.checked ? "contrôle de vraisemblance" : "", "Contrôle non lancé"]],
    sexe ? (parSexe.length < zs.length ? '<p class="vm-kpi-d">Population par sexe connue pour ' + nf(parSexe.length) + " zone(s) sur " + nf(zs.length) + ".</p>" : "")
      : '<p class="vm-kpi-d"><b>Population par sexe non calculée.</b> Les mailles « hommes » et « femmes » ne sont pas encore traitées : dans le terminal du projet, lancer <code>python -m src.ingestion.download_sources --only population</code>, '
        + "puis <code>python -m src.spatial.population_by_sex</code> et <code>python -m src.monitoring.dashboard_export</code>. Aucune répartition n'est supposée d'ici là.</p>");
  var h = '<div class="vm-grid32">' + gauche + droite + "</div>";
  var alerte = signalees.length ? '<p class="vm-alerte"><b>' + signalees.length + " zone(s) à vérifier</b> : " + esc(signalees.map(function (z) { return z.zs; }).join(", "))
    + ". Indicateur : " + esc(controle.indicator || "habitants par maille peuplée") + (controle.median != null ? " (médiane des zones : " + nf(controle.median, 2) + ")" : "") + " ; règle : " + esc(controle.rule || "écart à la médiane des zones")
    + ". Ce signalement ne modifie aucune valeur : une zone signalée est à vérifier, pas forcément fausse.</p>" : "";
  h += alerte;                                  // le signalement reste visible : il suit tout chiffre calculé avec ces zones
  // ---- un seul bloc de détail à la fois
  var blocs = POP_BLOCS.filter(function (b) { return b[0] !== "provinces" || !st.province; }), quoi = blocs.some(function (b) { return b[0] === st.popBloc; }) ? st.popBloc : "classement";
  h += '<div class="vm-od">' + selecteur("popBloc", "Détail à afficher", quoi, blocs) + "</div>";
  var colSexe = sexe ? [["Hommes", 1], ["Femmes", 1]] : [];
  if (quoi === "classement") {
    var barres, titre;
    if (uneZone) { barres = aires.filter(function (a) { return a[2] != null; }).sort(function (a, b) { return b[2] - a[2]; }).slice(0, 20).map(function (a) { return {k: a[1], v: a[2]}; }); titre = "Aires de santé les plus peuplées"; }
    else if (st.province) { barres = connues.slice().sort(function (a, b) { return b.pop - a.pop; }).slice(0, 20).map(function (z) { return {k: z.zs, v: z.pop}; }); titre = "Zones de santé les plus peuplées"; }
    else { barres = d3.rollups(connues, function (g) { return somme(g, function (z) { return z.pop; }); }, function (z) { return z.prov; }).map(function (r) { return {k: r[0], v: r[1]}; }).sort(function (a, b) { return b.v - a.v; }); titre = "Population par province"; }
    h += carte(titre, barresH(barres, {titre: "Habitants (somme des mailles)"}));
  } else if (quoi === "provinces") {
    h += carte("Population par province", tableau("population_provinces", [["Province"], ["Zones", 1], ["Aires", 1], ["Population", 1]].concat(colSexe, [["Hab. par km²", 1, 1]]), d3.rollups(zs, function (g) {
        var c = g.filter(function (z) { return z.pop != null; }), p = somme(c, function (z) { return z.pop; }), k = somme(c, function (z) { return z.km2; }), gs = g.filter(function (z) { return z.men != null && z.women != null; });
        return [g.length, somme(g, function (z) { return z.nAs; }), c.length ? p : null].concat(sexe ? [gs.length ? somme(gs, function (z) { return z.men; }) : null, gs.length ? somme(gs, function (z) { return z.women; }) : null] : [], [k ? p / k : null]); },
      function (z) { return z.prov; }).map(function (r) { return [r[0]].concat(r[1]); }).sort(decroissant(function (r) { return r[3]; })), 0, true)
      + (sansPop ? '<p class="vm-kpi-d">' + sansPop + " zone(s) sans valeur de population : elles n'entrent ni dans les sommes ni dans les densités.</p>" : ""));
  } else if (quoi === "zones") {
    h += carte("Population par zone de santé", tableau("population_zones", [["Province"], ["Zone de santé"], ["Population", 1]].concat(colSexe, [["Superficie (km²)", 1], ["Habitants par km²", 1, 1], ["Aires", 1], ["Contrôle"]]),
      zs.slice().sort(decroissant(function (z) { return z.pop; })).map(function (z) { return [z.prov, z.zs, z.pop].concat(sexe ? [z.men, z.women] : [], [z.km2, z.dens, z.nAs, z.flag === "a_verifier" ? "à vérifier" : (controle.checked ? "aucun signalement" : null)]); })));
  } else if (quoi === "aires") {
    h += carte(uneZone ? "Population par aire de santé de la zone" : "Population par aire de santé", tableau("population_aires", [["Zone de santé"], ["Aire de santé"], ["Population", 1]].concat(colSexe, [["Superficie (km²)", 1], ["Villages (GRID3)", 1]]),
      aires.slice().sort(decroissant(function (a) { return a[2]; })).map(function (a) { return [noms[a[0]], a[1], a[2]].concat(sexe ? [a[5], a[6]] : [], [a[3], a[4]]); }), 200));
  } else {
    var texte = "Source : " + (D.population.provider || "non renseignée") + (D.population.period ? ", " + D.population.period : "")
      + ". La population est reconstituée de bas en haut : chaque maille est rattachée à l'aire de santé qui contient son centre, les aires sont sommées en zones, les zones en provinces. Aucun total externe n'est imposé.";
    if (S) texte += " Population par sexe : " + (S.provider || "source non renseignée") + (S.period ? ", " + S.period : "") + ", mailles « hommes » et « femmes » sommées par aire de la même façon"
      + (S.ratio_to_total != null ? " ; leur somme vaut " + nf(100 * S.ratio_to_total, 1) + " % de la population totale" + (S.zones_differing ? ", avec un écart de plus de 1 % dans " + nf(S.zones_differing) + " zone(s)" : "") : "") + ".";
    h += carte("Source et contrôles", note(texte) + (signalees.length ? '<p class="vm-kpi-d">' + nf(signalees.length) + " zone(s) signalée(s) par le contrôle de vraisemblance : voir l'encadré au-dessus.</p>"
      : controle.checked ? '<p class="vm-kpi-d">Contrôle de vraisemblance : aucune zone signalée dans la sélection.</p>'
        : '<p class="vm-kpi-d">Contrôle de vraisemblance non lancé.</p>'));
  }
  return h;
}
function nonCalcule(D, titre, etapes, texte, regles) {
  return kpis(titre.map(function (l) { return {l: l, v: null, k: "#5b6675"}; }))
    + '<p class="vm-note">' + texte + "</p>" + (regles ? carte("Règles qui s'appliqueront au calcul", "<ul style=\"margin:0;padding-left:20px\">" + regles.map(function (r) { return "<li>" + esc(r) + "</li>"; }).join("") + "</ul>") : "")
    + carte("État des modules concernés", tableModules(D, "modules_" + etapes.join(""), etapes));
}
/* ---------------------------------------------------------------- cartes du réseau : tronçons d'une zone de santé, flux d'ensemble (fichiers chargés à la demande) */
var MESURES = [["flux", "Flux de mobilité"], ["fluxZone", "Flux propre à la zone"], ["vitesse", "Vitesse équivalente"], ["temps", "Temps de parcours"], ["population", "Population rattachée"], ["classe", "Classe de voie"]];
var TEINTES = {vitesse: ["#c1272d", "#e08a3c", "#d9b92e", "#5a9bd4", "#08519c"], sequence: ["#9ecae1", "#6baed6", "#4292c6", "#2171b5", "#08306b"], classe: ["#8a2f14", "#1f4e9e", "#6b8e23", "#9aa3b0"],
  flux: ["#f6c88f", "#f29a4a", "#e2632a", "#c1272d", "#7a0f1f"]};
var EPAISSEURS_FLUX = [0.8, 1.4, 2.2, 3.3, 4.8];
var GROUPES = [["Routes principales", /^(motorway|trunk|primary|secondary|tertiary)/], ["Voies locales", /^(unclassified|residential|service|road|living_street)/], ["Pistes", /^track/], ["Sentiers et autres", /./]];
function fluxCalcules(D) { return !!(D.network && D.network.flows); }
function estFlux(mesure) { return mesure === "flux" || mesure === "fluxZone"; }
function mesureReseau(D, st, Z) {              // poids affiché : le flux dès qu'il est calculé, sinon la vitesse
  var dispo = fluxCalcules(D) && (!Z || Z.flux);
  return st.resMesure && (dispo || !estFlux(st.resMesure)) ? st.resMesure : (dispo ? "flux" : "vitesse");
}
function vueReseau(D, st) { var o = fluxCalcules(D) && D.network.flows.overview; return st.resVue === "vitesse" || (st.resVue === "flux" && o) ? st.resVue : (o ? "flux" : "vitesse"); }
function zoneReseau(st) { return st.zone && root.EMIP_RESEAU ? root.EMIP_RESEAU[st.zone] : null; }
function decoder(Z) {                          // tracés : premier point puis écarts successifs, en cent-millièmes de degré
  if (Z._e) return Z._e;
  Z._groupe = Z.classes.map(function (c) { return GROUPES.findIndex(function (g) { return g[1].test(c); }); });
  Z._e = Z.e.map(function (l) {
    var xy = [l[8] / 1e5, l[9] / 1e5], x = l[8], y = l[9];
    for (var i = 10; i < l.length; i += 2) { x += l[i]; y += l[i + 1]; xy.push(x / 1e5, y / 1e5); }
    var T = l[3] == null ? null : l[3] / 100;
    return {a: l[0], c: l[1], L: l[2], T: T, V: T > 0 ? l[2] / 1000 * 60 / T : null, P: l[4], N: l[5], F: l[6] == null ? null : l[6] / 10, Fz: l[7] == null ? null : l[7] / 10, xy: xy};
  });
  return Z._e;
}
function decoderFlux(X) {                      // carte d'ensemble : [province, classe, flux en dixièmes, longueur, premier point, écarts…]
  if (X._e) return X._e;
  X._e = X.e.map(function (l) {
    var xy = [l[4] / 1e5, l[5] / 1e5], x = l[4], y = l[5];
    for (var i = 6; i < l.length; i += 2) { x += l[i]; y += l[i + 1]; xy.push(x / 1e5, y / 1e5); }
    return {p: l[0], c: l[1], F: l[2] / 10, L: l[3], xy: xy};
  });
  return X._e;
}
function fluxEnsemble(X) {                     // carte d'ensemble : seulement les tronçons au moins au seuil (le fichier les porte tous, pour les itinéraires)
  if (!X._s) { var seuil = X.seuil || 0; X._s = decoderFlux(X).filter(function (e) { return e.F >= seuil; }); }
  return X._s;
}
function valeurMesure(e, mesure) {
  return mesure === "flux" ? (e.F > 0 ? e.F : null) : mesure === "fluxZone" ? (e.Fz > 0 ? e.Fz : null) : mesure === "vitesse" ? e.V : mesure === "temps" ? e.T : mesure === "population" ? (e.P > 0 ? e.P : null) : null;
}
function nfFlux(v) { return v == null ? "—" : nf(v, v > 0 && v < 10 ? 1 : 0); }
function classesFlux(maximum) {                // cinq classes, chacune trois fois la précédente, jusqu'au flux maximal affiché
  var bornes = maximum > 0 ? Array.from(new Set([81, 27, 9, 3].map(function (d) { return Number((maximum / d).toPrecision(2)); }))) : [];
  var libelles = bornes.length ? ["moins de " + nfFlux(bornes[0])].concat(bornes.slice(1).map(function (b, i) { return nfFlux(bornes[i]) + " à " + nfFlux(b); }), ["plus de " + nfFlux(bornes[bornes.length - 1])]) : ["flux affecté"];
  var teintes = bornes.map(function (b, i) { return TEINTES.flux[Math.round(i * 4 / bornes.length)]; }).concat([TEINTES.flux[4]]);
  return {bornes: bornes, teintes: teintes, libelles: libelles, classe: function (x) { if (!(x > 0)) return -1; var r = 0; for (var i = 0; i < bornes.length; i++) if (x >= bornes[i]) r = i + 1; return r; }};
}
function classesMesure(troncons, mesure, Z) {  // bornes et libellés de la légende
  if (mesure === "classe") return {bornes: null, teintes: TEINTES.classe, libelles: GROUPES.map(function (g) { return g[0]; }), rang: function (e) { return Z._groupe[e.c]; }};
  if (estFlux(mesure)) {
    var cf = classesFlux(d3.max(troncons, function (e) { return valeurMesure(e, mesure); }) || 0);
    return {bornes: cf.bornes, teintes: cf.teintes, libelles: cf.libelles, rang: function (e) { return cf.classe(valeurMesure(e, mesure)); }};
  }
  var bornes, unite = mesure === "vitesse" ? " km/h" : mesure === "temps" ? " min" : " hab.", dec = mesure === "temps" ? 1 : 0;
  if (mesure === "vitesse") bornes = [5, 10, 20, 30];
  else {
    var v = troncons.map(function (e) { return valeurMesure(e, mesure); }).filter(function (x) { return x != null; }).sort(d3.ascending);
    bornes = v.length >= 5 ? Array.from(new Set([0.2, 0.4, 0.6, 0.8].map(function (q) { return d3.quantileSorted(v, q); }))) : [];
  }
  var teintes = mesure === "vitesse" ? TEINTES.vitesse : bornes.map(function (b, i) { return TEINTES.sequence[Math.round(i * 4 / bornes.length)]; }).concat([TEINTES.sequence[4]]);
  var libelles = bornes.length ? ["moins de " + nf(bornes[0], dec) + unite].concat(bornes.slice(1).map(function (b, i) { return nf(bornes[i], dec) + " à " + nf(b, dec) + unite; }), ["plus de " + nf(bornes[bornes.length - 1], dec) + unite]) : ["valeur connue"];
  return {bornes: bornes, teintes: teintes, libelles: libelles, rang: function (e) { var x = valeurMesure(e, mesure); if (x == null) return -1; var r = 0; for (var i = 0; i < bornes.length; i++) if (x >= bornes[i]) r = i + 1; return r; }};
}
function chargeAires(Z) {                      // « charge » de chaque aire : ce que son réseau porte (desserte) et ce qui y circule (flux)
  var E = decoder(Z), t = Z.aires.map(function (a) {
    var f = a[3] || null;
    return {id: a[0], nom: a[1], n: 0, m: 0, mTemps: 0, min: 0, pop: 0, rattaches: 0, loin: 0, kmFlux: f ? f[0] : null, fluxKm: f ? f[1] : null, fluxKmZone: f ? f[2] : null, fluxMax: f ? f[3] : null};
  });
  E.forEach(function (e) { var x = t[e.a]; x.n++; x.m += e.L; x.pop += e.P; if (e.T != null) { x.mTemps += e.L; x.min += e.T; } });
  Z.v.forEach(function (v) { if (v[3] == null) return; if (v[4] === 0) t[v[3]].loin++; else t[v[3]].rattaches++; });
  return t;
}
function partTransit(fluxKm, fluxKmZone) { return fluxKm > 0 && fluxKmZone != null ? Math.max(0, 100 * (1 - fluxKmZone / fluxKm)) : null; }
function texteFlux(D) {                        // d'où viennent les flux et ce qu'ils ne disent pas
  var F = D.network.flows, m = F.matrix || {}, v = F.volumes || {};
  return "Flux : " + (m.measure || "flux de la matrice de mobilité") + ", " + (m.period_label || "matrice de référence") + " (" + (m.provider || "source non renseignée") + "). "
    + "Le flux publié entre deux zones de santé est réparti entre leurs villages rattachés au prorata de la population, puis porté sur le chemin le plus rapide ; le flux d'un tronçon réunit les deux sens. "
    + nf(100 * v.routed_share, 1) + " % du volume publié entre zones suivies est porté sur le réseau (" + nf(v.routed) + " sur " + nf(v.published) + "). "
    + "Valeurs estimées, et minimums : une cellule non publiée (moins de " + nf(m.redaction_threshold) + ") n'est pas remplacée.";
}
function selectionFlux(D, st) {                // bilan des flux des zones de la sélection
  var ids = zoneIds(D, st), z = D.network.flows.zones.filter(function (l) { return ids.has(l[0]); });
  var pub = somme(z, function (l) { return (l[2] || 0) + (l[3] || 0); }), porte = somme(z, function (l) { return (l[7] || 0) + (l[8] || 0); });
  var fk = somme(z, function (l) { return l[12] || 0; }), connues = z.filter(function (l) { return l[13] != null; });
  return {zones: z, departs: somme(z, function (l) { return l[2] || 0; }), arrivees: somme(z, function (l) { return l[3] || 0; }), part: pub > 0 ? 100 * porte / pub : null,
    km: somme(z, function (l) { return l[10] || 0; }), kmFlux: somme(z, function (l) { return l[11] || 0; }), fluxKm: fk, max: d3.max(z, function (l) { return l[14]; }),
    transit: partTransit(somme(connues, function (l) { return l[12] || 0; }), connues.length ? somme(connues, function (l) { return l[13]; }) : null), sansFlux: z.filter(function (l) { return !l[1]; }).length};
}
function carteFluxEnsemble(D, st) {            // tous les tronçons empruntés des provinces suivies ; zoom sur la province choisie
  var F = D.network.flows, o = F.overview, X = root.EMIP_FLUX, h;
  if (!X) h = '<p class="vm-note" id="flux-attente">Chargement de la carte des flux (' + nf(o.edges) + " tronçons)…</p>";
  else {
    var ip = st.province ? X.provinces.indexOf(st.province) : -1, E = fluxEnsemble(X), choisis = ip < 0 ? E : E.filter(function (e) { return e.p === ip; });
    var cf = classesFlux(d3.max(choisis, function (e) { return e.F; }) || 0);
    h = '<canvas id="carte-flux" style="width:100%;height:600px;display:block;background:#fbfcfd;border:1px solid #d9dee6;border-radius:6px" role="img" aria-label="Carte des flux de mobilité par tronçon'
      + (st.province ? ", province " + esc(st.province) : "") + '"></canvas>'
      + '<div class="vm-leg">' + cf.libelles.map(function (t, i) { return '<span><i style="background:' + cf.teintes[i] + '"></i>' + esc(t) + "</span>"; }).join("")
      + "<span>" + nf(choisis.length) + " tronçons tracés (" + nf(somme(choisis, function (e) { return e.L; }) / 1000) + " km). L'épaisseur et la couleur suivent le flux ; chaque classe vaut trois fois la précédente." + (ip < 0 ? "" : " Les tronçons des autres provinces sont estompés.") + "</span></div>";
  }
  return h;
}
function carteReseau(D, st) {
  var cartes = D.network && D.network.maps;
  if (!cartes) return carte("Carte du réseau", note("Carte non préparée : lancer python -m src.network.edge_weights, puis python -m src.monitoring.dashboard_export."));
  var flux = fluxCalcules(D);
  if (!st.zone) {
    var R = D.network, ids0 = zoneIds(D, st), vue = vueReseau(D, st), v0 = {};
    var vues = (flux && R.flows.overview ? [["flux", "Flux de mobilité par tronçon"]] : []).concat([["vitesse", "Vitesse équivalente"]]);
    if (vue === "flux") return carte("Flux de mobilité par tronçon" + (st.province ? " — province " + st.province : " — provinces suivies"), choix("resVue", vue, vues) + carteFluxEnsemble(D, st));
    ids0.forEach(function (id) { var c0 = cartes[id]; v0[id] = c0 && c0.hours > 0 ? c0.km_time / c0.hours : null; });
    return carte("Carte du réseau par zone de santé", choix("resVue", vue, vues)
      + carteZones(D, {ids: ids0, valeurs: v0, libelle: "Vitesse équivalente (km/h)", fmt: function (v) { return nf(v, 1) + " km/h"; }}));
  }
  if (!cartes[st.zone]) return carte("Carte du réseau", note("Aucun tronçon du réseau routier n'est situé dans cette zone de santé."));
  var Z = zoneReseau(st);
  if (!Z) return carte("Carte du réseau", '<p class="vm-note" id="reseau-attente">Chargement de la carte (' + nf(cartes[st.zone].edges) + " tronçons)…</p>");
  var E = decoder(Z), ia = Z.aires.findIndex(function (a) { return a[0] === st.aire; }), choisis = ia < 0 ? E : E.filter(function (e) { return e.a === ia; });
  flux = flux && Z.flux;
  var mesure = mesureReseau(D, st, Z), cl = classesMesure(choisis, mesure, Z), aires = chargeAires(Z), sel = ia < 0 ? aires : [aires[ia]];
  var km = somme(sel, function (a) { return a.m; }) / 1000, kmT = somme(sel, function (a) { return a.mTemps; }) / 1000, min = somme(sel, function (a) { return a.min; });
  var fz = flux ? D.network.flows.zones.find(function (l) { return l[0] === st.zone; }) : null, publie = fz && fz[1];
  var h = '<div class="vm-filtres" style="padding:0 0 10px">' + selecteur("aire", "Aire de santé", st.aire, [["", "Toutes les aires de la zone (" + Z.aires.length + ")"]].concat(
      Z.aires.map(function (a) { return [a[0], a[1] || a[0]]; }).sort(function (x, y) { return x[1].localeCompare(y[1], "fr"); })))
    + '<div><div class="vm-kpi-l" style="margin-bottom:5px">Poids affiché sur les tronçons</div>' + choix("resMesure", mesure, MESURES.filter(function (m) { return flux || !estFlux(m[0]); })) + "</div></div>";
  h += '<canvas id="carte-reseau" style="width:100%;height:560px;display:block;background:#fbfcfd;border:1px solid #d9dee6;border-radius:6px" role="img" aria-label="Carte du réseau routier de la zone de santé ' + esc(Z.nom) + '"></canvas>';
  h += '<div class="vm-leg">' + cl.libelles.map(function (t, i) { return '<span><i style="background:' + cl.teintes[i] + '"></i>' + esc(t) + "</span>"; }).join("")
    + (mesure === "classe" ? "" : '<span><i style="background:#aab2be"></i>' + ({population: "aucun village rattaché", flux: "aucun flux affecté", fluxZone: publie ? "aucun flux de la zone" : "zone sans flux publié"}[mesure] || "temps non disponible") + "</span>")
    + '<span><svg width="12" height="12"><circle cx="6" cy="6" r="3" fill="#1c2330"/></svg> village rattaché</span><span><svg width="12" height="12"><circle cx="6" cy="6" r="4" fill="none" stroke="#c1272d" stroke-width="1.6"/></svg> village non rattachable</span>'
    + (estFlux(mesure) ? "<span>Chaque classe vaut trois fois la précédente, jusqu'au flux maximal de la sélection.</span>" : "") + "</div>";
  if (!flux) h += note("Le volume de personnes qui empruntent chaque tronçon (flux) n'est pas encore calculé : lancer python -m src.mobility.flow_assignment.");
  h = carte("Carte du réseau — zone de santé " + Z.nom + (ia < 0 ? "" : ", aire de santé " + Z.aires[ia][1]), h);
  if (flux) {
    var kmF = somme(sel, function (a) { return a.kmFlux || 0; }), fk = somme(sel, function (a) { return a.fluxKm || 0; }), propres = sel.filter(function (a) { return a.fluxKmZone != null; });
    h += kpis([
      {l: "Flux maximal sur un tronçon", v: nfFlux(d3.max(sel, function (a) { return a.fluxMax; })), vide: "Aucun flux", d: "les deux sens réunis, transit compris", k: "#8a2f14"},
      {l: "Tronçons empruntés", v: nf(kmF, 1) + " km", d: km > 0 ? nf(100 * kmF / km, 1) + " % de la longueur" : "", k: "#8a2f14"},
      {l: "Flux × kilomètres", v: nf(fk), d: "parcourus sur les tronçons de la sélection", k: "#8a2f14"},
      {l: "Part du transit", v: (function (t) { return t == null ? null : nf(t, 1) + " %"; })(partTransit(somme(propres, function (a) { return a.fluxKm || 0; }), propres.length ? somme(propres, function (a) { return a.fluxKmZone; }) : null)),
        vide: publie ? "Non disponible" : "Zone sans flux publié", d: "ne part pas de la zone et n'y arrive pas", k: "#8a2f14"},
      {l: "Flux publiés de la zone", v: publie ? nf(fz[2] + fz[3]) : null, vide: "Non publié", d: publie ? "départs " + nf(fz[2]) + ", arrivées " + nf(fz[3]) : "absente de la matrice ou sous le seuil", k: "#5b6675"},
      {l: "Porté sur le réseau", v: publie && fz[9] != null ? nf(100 * fz[9], 1) + " %" : null, vide: "Sans objet", d: fz && fz[4] != null ? nf(100 * fz[4], 1) + " % de la population dans un village rattaché" : "", k: "#5b6675"}
    ]);
  }
  h += kpis([
    {l: "Tronçons", v: nf(somme(sel, function (a) { return a.n; }))},
    {l: "Longueur", v: nf(km, 1) + " km"},
    {l: "Temps de parcours cumulé", v: kmT > 0 ? nf(min / 60, 1) + " h" : null, vide: "Non disponible", d: kmT > 0 && km - kmT > 0.05 ? nf(km - kmT, 1) + " km sans temps (hors du raster)" : (kmT > 0 ? "tous les tronçons mis bout à bout" : "zone hors de l'emprise du raster de friction")},
    {l: "Vitesse équivalente", v: min > 0 ? nf(kmT * 60 / min, 1) + " km/h" : null, vide: "Non disponible", d: "longueur divisée par le temps"},
    {l: "Population rattachée", v: nf(somme(sel, function (a) { return a.pop; })), d: "villages rattachés au réseau"},
    {l: "Villages rattachés", v: nf(somme(sel, function (a) { return a.rattaches; })), d: nf(somme(sel, function (a) { return a.loin; })) + " non rattachables", k: "#5b6675"}
  ]);
  var enTetes = [["Aire de santé"], ["Tronçons", 1], ["Longueur (km)", 1, 1]].concat(flux ? [["Tronçons empruntés (km)", 1, 1], ["Flux maximal sur un tronçon", 1, 0, nfFlux], ["Flux × km", 1], ["Part du transit (%)", 1, 1]] : [],
    [["Temps de parcours cumulé (h)", 1, 1], ["Vitesse équivalente (km/h)", 1, 1], ["Population rattachée", 1], ["Villages rattachés", 1], ["Villages non rattachables", 1]]);
  var tri = flux ? 4 : 5;
  h += carte("Charge de chaque aire de santé de la zone", tableau("reseau_aires", enTetes,
    aires.map(function (a) { return [a.nom, a.n, a.m / 1000].concat(flux ? [a.kmFlux, a.fluxMax, a.fluxKm, partTransit(a.fluxKm, a.fluxKmZone)] : [],
      [a.mTemps > 0 ? a.min / 60 : null, a.min > 0 ? a.mTemps / 1000 * 60 / a.min : null, a.pop, a.rattaches, a.loin]); }).sort(decroissant(function (r) { return r[tri]; }))));
  var col = {flux: 3, fluxZone: 4, classe: 2, vitesse: flux ? 7 : 4, temps: flux ? 6 : 3, population: flux ? 8 : 5}[mesure];
  h += carte("Tronçons de la sélection, du plus lourd au plus léger", tableau("reseau_troncons",
    [["Aire de santé"], ["Classe"], ["Longueur (m)", 1]].concat(flux ? [["Flux", 1, 0, nfFlux], ["Dont flux propre à la zone", 1, 0, nfFlux], ["Flux × km", 1, 1]] : [],
      [["Temps de parcours (min)", 1, 2], ["Vitesse équivalente (km/h)", 1, 1], ["Population rattachée", 1], ["Villages", 1]]),
    choisis.map(function (e) { return [Z.aires[e.a][1], Z.classes[e.c], e.L].concat(flux ? [e.F, e.Fz, e.F == null ? null : e.F * e.L / 1000] : [], [e.T, e.V, e.P, e.N]); }).sort(decroissant(function (r) { return r[col]; })), 100));
  return h;
}
function cadre(toile, x0, x1, y0, y1) {        // toile prête à dessiner et projection de Mercator (longitude, latitude -> pixels), avec le zoom et le déplacement en cours de cette carte
  var ratio = root.devicePixelRatio || 1, L = toile.clientWidth, H = toile.clientHeight, c = toile.getContext("2d");
  toile.width = Math.round(L * ratio); toile.height = Math.round(H * ratio); c.setTransform(ratio, 0, 0, ratio, 0, 0); c.clearRect(0, 0, L, H);
  var marge = 0.06 * Math.max(x1 - x0, y1 - y0) + 1e-4; x0 -= marge; x1 += marge; y0 -= marge; y1 += marge;
  var m0 = mercLat(y0), m1 = mercLat(y1), ech = Math.min(L / (x1 - x0), H / (m1 - m0)), ox = (L - (x1 - x0) * ech) / 2, oy = (H - (m1 - m0) * ech) / 2;
  var cle = [x0, x1, y0, y1].map(function (q) { return q.toFixed(4); }).join("|") + "|" + L + "|" + H, v = CARTES.vues[toile.id];
  if (!v || v.cle !== cle) v = CARTES.vues[toile.id] = {cle: cle, k: 1, x: 0, y: 0};      // autre cadrage de départ (autre sélection, autre taille de fenêtre) : la vue repart de l'ensemble
  var b = ech * v.k, a = v.x + v.k * (ox - x0 * ech), h = v.y + v.k * (oy + m1 * ech);
  var inverse = function (x, y) { return [(x - a) / b, 360 / Math.PI * Math.atan(Math.exp((h - y) / b * Math.PI / 180)) - 90]; }, hg = inverse(-30, -30), bd = inverse(L + 30, H + 30);
  toile._vue = {a: a, b: b, c: h, L: L, H: H, densite: Math.min(2, ratio)};
  c.lineCap = "round"; c.lineJoin = "round";
  return {c: c, L: L, H: H, k: v.k, voile: CARTES.fond ? 0.14 : 1, inverse: inverse, X: function (lon) { return a + b * lon; }, Y: function (lat) { return h - b * mercLat(lat); },
          vis: function (bb) { return bb[2] >= hg[0] && bb[0] <= bd[0] && bb[3] >= bd[1] && bb[1] <= hg[1]; }};      // l'emprise [lon min, lat min, lon max, lat max] touche-t-elle la fenêtre ?
}
function dessinerReseau(D, st) {               // navigateur seulement
  var toile = root.document && root.document.getElementById("carte-reseau"), Z = zoneReseau(st);
  if (!toile || !Z) return;
  var E = decoder(Z), ia = Z.aires.findIndex(function (a) { return a[0] === st.aire; }), choisis = ia < 0 ? E : E.filter(function (e) { return e.a === ia; });
  var mesure = mesureReseau(D, st, Z), cl = classesMesure(choisis, mesure, Z);
  var x0 = Infinity, x1 = -Infinity, y0 = Infinity, y1 = -Infinity;
  Z.aires.forEach(function (a, i) { if (ia >= 0 && i !== ia) return; a[2].forEach(function (pol) { var r = pol[0]; for (var k = 0; k < r.length; k += 2) { x0 = Math.min(x0, r[k]); x1 = Math.max(x1, r[k]); y0 = Math.min(y0, r[k + 1]); y1 = Math.max(y1, r[k + 1]); } }); });
  var p = cadre(toile, x0 / 1e5, x1 / 1e5, y0 / 1e5, y1 / 1e5), c = p.c, X = p.X, Y = p.Y;
  Z.aires.forEach(function (a, i) {
    c.beginPath();
    a[2].forEach(function (pol) { pol.forEach(function (r) { for (var k = 0; k < r.length; k += 2) { if (k) c.lineTo(X(r[k] / 1e5), Y(r[k + 1] / 1e5)); else c.moveTo(X(r[k] / 1e5), Y(r[k + 1] / 1e5)); } c.closePath(); }); });
    c.fillStyle = ia >= 0 && i !== ia ? "#eef0f4" : "#f6f8fb"; c.globalAlpha = p.voile; c.fill("evenodd"); c.globalAlpha = 1;
    c.strokeStyle = i === ia ? "#1f4e9e" : (p.voile < 1 ? LIMITE_FOND : LIMITE); c.lineWidth = i === ia ? 2.2 : 1; c.stroke();
  });
  var trait = function (e) { c.beginPath(); c.moveTo(X(e.xy[0]), Y(e.xy[1])); for (var k = 2; k < e.xy.length; k += 2) c.lineTo(X(e.xy[k]), Y(e.xy[k + 1])); c.stroke(); };
  var decalage = cl.bornes ? 4 - cl.bornes.length : 0;      // moins de cinq classes : les plus lourdes gardent les traits les plus épais
  if (ia >= 0) {                               // tronçons des autres aires : en retrait ; leur flux reste lisible, estompé, pour suivre les axes au-delà de l'aire
    c.strokeStyle = "#b4bcc8"; c.lineWidth = 0.7;
    var voisins = E.filter(function (e) { return e.a !== ia; });
    voisins.forEach(function (e) { if (!estFlux(mesure) || cl.rang(e) < 0) trait(e); });
    if (estFlux(mesure)) {
      c.globalAlpha = 0.3;
      voisins.forEach(function (e) { var r = cl.rang(e); if (r < 0) return; c.strokeStyle = cl.teintes[r]; c.lineWidth = EPAISSEURS_FLUX[Math.min(4, r + decalage)]; trait(e); });
      c.globalAlpha = 1;
    }
  }
  var parRang = {};
  choisis.forEach(function (e) { var r = cl.rang(e); (parRang[r] || (parRang[r] = [])).push(e); });
  var fin = choisis.length > 6000 ? 0.7 : 1, ordre = Object.keys(parRang).map(Number).sort(function (a, b) { return mesure === "classe" ? b - a : a - b; });
  ordre.forEach(function (r) {                 // les tronçons les plus lourds sont tracés en dernier, au-dessus des autres
    var poids = mesure === "classe" ? 3 - r : r;
    c.strokeStyle = r < 0 ? (estFlux(mesure) ? "#aab2be" : "#8d97a5") : cl.teintes[r];
    c.lineWidth = r < 0 ? (estFlux(mesure) ? 0.6 : 0.8) * fin : estFlux(mesure) ? EPAISSEURS_FLUX[Math.min(4, r + decalage)] * (fin < 1 ? 0.85 : 1) : (0.9 + 0.55 * poids) * fin;
    parRang[r].forEach(trait);
  });
  Z.v.forEach(function (v) {
    if (ia >= 0 && v[3] !== ia) return;
    c.beginPath(); c.arc(X(v[0] / 1e5), Y(v[1] / 1e5), v[4] === 0 ? 3.4 : (ia >= 0 ? 2.6 : 1.7), 0, 2 * Math.PI);
    if (v[4] === 0) { c.strokeStyle = "#c1272d"; c.lineWidth = 1.5; c.stroke(); } else { c.fillStyle = "#1c2330"; c.fill(); }
  });
  if (ia >= 0 || Z.aires.length <= 45) {       // noms : villages d'une aire, ou aires d'une zone qui en compte peu
    c.font = "11px 'Segoe UI', system-ui, Arial"; c.fillStyle = "#3b4656"; c.textAlign = "center"; c.lineWidth = 3; c.strokeStyle = "rgba(255,255,255,.85)";
    var ecrire = function (t, x, y) { if (!t) return; c.strokeText(t, x, y); c.fillText(t, x, y); };
    if (ia >= 0) Z.v.forEach(function (v) { if (v[3] === ia) ecrire(v[2], X(v[0] / 1e5), Y(v[1] / 1e5) - 6); });
    else Z.aires.forEach(function (a) { var r = a[2][0] && a[2][0][0]; if (!r) return; var sx = 0, sy = 0, n = r.length / 2; for (var k = 0; k < r.length; k += 2) { sx += r[k]; sy += r[k + 1]; } ecrire(a[1], X(sx / n / 1e5), Y(sy / n / 1e5)); });
  }
}
function anneaux(geometrie) { return !geometrie ? [] : geometrie.type === "Polygon" ? geometrie.coordinates : geometrie.type === "MultiPolygon" ? [].concat.apply([], geometrie.coordinates) : []; }
function dessinerFlux(D, st) {                 // navigateur seulement : carte d'ensemble des tronçons empruntés
  var toile = root.document && root.document.getElementById("carte-flux"), XF = root.EMIP_FLUX;
  if (!toile || !XF || !D.geo) return;
  var ids = zoneIds(D, st), x0 = Infinity, x1 = -Infinity, y0 = Infinity, y1 = -Infinity;
  D.geo.features.forEach(function (f) {
    if (!ids.has(f.properties.zs_id)) return;
    anneaux(f.geometry).forEach(function (r) { r.forEach(function (q) { x0 = Math.min(x0, q[0]); x1 = Math.max(x1, q[0]); y0 = Math.min(y0, q[1]); y1 = Math.max(y1, q[1]); }); });
  });
  if (!isFinite(x0)) return;
  var p = cadre(toile, x0, x1, y0, y1), c = p.c, X = p.X, Y = p.Y;
  D.geo.features.forEach(function (f) {         // fond : zones de la sélection, les autres en retrait
    var dans = ids.has(f.properties.zs_id);
    c.beginPath();
    anneaux(f.geometry).forEach(function (r) { r.forEach(function (q, k) { if (k) c.lineTo(X(q[0]), Y(q[1])); else c.moveTo(X(q[0]), Y(q[1])); }); c.closePath(); });
    c.fillStyle = dans ? "#f6f8fb" : "#eceff3"; c.globalAlpha = p.voile; c.fill("evenodd"); c.globalAlpha = 1; c.strokeStyle = dans ? (p.voile < 1 ? LIMITE_FOND : LIMITE) : LIMITE_HORS; c.lineWidth = 0.9; c.stroke();
  });
  var ip = st.province ? XF.provinces.indexOf(st.province) : -1, E = fluxEnsemble(XF), choisis = ip < 0 ? E : E.filter(function (e) { return e.p === ip; });
  var cf = classesFlux(d3.max(choisis, function (e) { return e.F; }) || 0), decalage = 4 - cf.bornes.length;
  var tracer = function (liste) { c.beginPath(); liste.forEach(function (e) { if (!p.vis(boite(e))) return; c.moveTo(X(e.xy[0]), Y(e.xy[1])); for (var k = 2; k < e.xy.length; k += 2) c.lineTo(X(e.xy[k]), Y(e.xy[k + 1])); }); c.stroke(); };
  var reduit = ip < 0 ? 0.8 : 1;                // vue d'ensemble : traits un peu plus fins
  var parClasse = function (liste) {
    var lots = {};
    liste.forEach(function (e) { var r = cf.classe(e.F); (lots[r] || (lots[r] = [])).push(e); });
    Object.keys(lots).map(Number).sort(function (a, b) { return a - b; }).forEach(function (r) {
      c.strokeStyle = cf.teintes[r]; c.lineWidth = EPAISSEURS_FLUX[Math.min(4, r + decalage)] * reduit; tracer(lots[r]);
    });
  };
  if (ip >= 0) { c.globalAlpha = 0.3; parClasse(E.filter(function (e) { return e.p !== ip; })); c.globalAlpha = 1; }    // autres provinces : estompées, pour suivre les axes au-delà de la limite
  parClasse(choisis);
  if (ids.size <= 45) {                        // noms des zones quand elles sont peu nombreuses (une province) ; un nom qui en recouvrirait un autre n'est pas écrit
    c.font = "11px 'Segoe UI', system-ui, Arial"; c.fillStyle = "#3b4656"; c.textAlign = "center"; c.lineWidth = 3; c.strokeStyle = "rgba(255,255,255,.85)";
    var poses = [];
    D.geo.features.forEach(function (f) {
      var a = f.properties.anchor;
      if (!ids.has(f.properties.zs_id) || !a) return;
      var x = X(a[0]), y = Y(a[1]), w = c.measureText(f.properties.zs_name).width / 2 + 3;
      if (poses.some(function (q) { return Math.abs(q[0] - x) < q[2] + w && Math.abs(q[1] - y) < 13; })) return;
      poses.push([x, y, w]);
      c.strokeText(f.properties.zs_name, x, y); c.fillText(f.properties.zs_name, x, y);
    });
  }
}

/* ---------------------------------------------------------------- départ et arrivée : routes empruntées entre deux zones et leur poids */
var OD_SENS = [["deux", "Les deux sens"], ["depart", "Départ → arrivée"], ["arrivee", "Arrivée → départ"]];
var OD_AFF = [["flux", "Flux"], ["distance", "Distance"]];
function modeReseau(D, st) { return st.resMode === "population" ? "population" : st.resMode === "od" && odDisponible(D) ? "od" : "carte"; }      // sous-bouton affiché dans l'onglet Réseau
function odDisponible(D) { return fluxCalcules(D) && D.network.flows.od ? D.network.flows.od : null; }
function distances(D) { var T = D.network && D.network.distances; return T && T.ids && T.km ? T : null; }      // distance et temps par la route entre toutes les zones (python -m src.network.zone_distances)
function distPaire(D, a, b) {                  // {km, minutes, part reliée} entre deux zones ; km et minutes manquent si aucun chemin ne les relie ; null si le calcul n'a pas ces zones
  var T = distances(D);
  if (!T || !a || !b || a === b) return null;
  if (!T._rang) { T._rang = {}; T.ids.forEach(function (id, k) { T._rang[id] = k; }); }
  var i = T._rang[a], j = T._rang[b], n = T.ids.length;
  if (i == null || j == null) return null;
  if (i > j) { var x = i; i = j; j = x; }
  var k = i * (2 * n - i - 1) / 2 + (j - i - 1);
  return {km: T.km[k], minutes: T.minutes[k], part: T.share[k]};
}
/* Axe le plus court entre deux zones (python -m src.network.zone_axes) : chemin le plus rapide entre la localité la plus peuplée de chaque zone,
   distance parcourue, temps, ponts et rivières. Demande de l'utilisateur du 21/12/2026 pour l'affichage « Distance ». Sans ce calcul, l'affichage
   garde l'ancienne distance moyenne entre villages (zone_distances). */
function axes(D) { var A = D.network && D.network.axes; return A && A.ids && A.km && A.places ? A : null; }
function axeLieu(D, id) {                      // localité de départ ou d'arrivée d'une zone ; null si la zone n'est pas dans le calcul
  var A = axes(D);
  if (!A) return null;
  if (!A._rang) { A._rang = {}; A.ids.forEach(function (z, k) { A._rang[z] = k; }); }
  var k = A._rang[id], l = k == null ? null : A.places[k];
  return l ? {nom: l[0], lon: l[1], lat: l[2], population: l[3], plusPeuplee: !!l[4], autre: l[5], part: l[6], principal: !!l[7], cle: id} : null;
}
function axeRepli(A, k, principale) {          // localité de repli d'une zone : la plus peuplée de ses localités reliées à l'autre zone, quand sa localité principale ne l'est pas
  var l = A.alt[k];
  return {nom: l[1], lon: l[2], lat: l[3], population: l[4], part: l[5], repli: true, plusPeuplee: false, autre: null, principal: true, principaleNom: principale.nom, cle: A.ids[l[0]] + "~" + k};
}
function axePaire(D, a, b) {                   // {relie, km, minutes, ponts, rivieres, franchissements, surPont, de, vers} ; sans axe, tout sauf les localités reste manquant ; null si le calcul n'a pas ces zones
  var A = axes(D), la = axeLieu(D, a), lb = axeLieu(D, b);
  if (!A || !la || !lb || a === b) return null;
  var i = A._rang[a], j = A._rang[b], n = A.ids.length;
  if (i > j) { var x = i; i = j; j = x; }
  var k = i * (2 * n - i - 1) / 2 + (j - i - 1), f = A.fallback_pairs && A.alt ? A.fallback_pairs[k] : null, premier = A._rang[a] < A._rang[b];      // f : [repli de la première zone ou -1, repli de la seconde ou -1]
  var ra = f ? f[premier ? 0 : 1] : -1, rb = f ? f[premier ? 1 : 0] : -1;
  return {relie: A.km[k] != null, km: A.km[k], minutes: A.minutes[k], ponts: A.bridges[k], rivieres: A.rivers[k], franchissements: A.crossings[k], surPont: A.on_bridge[k],
          de: ra >= 0 ? axeRepli(A, ra, la) : la, vers: rb >= 0 ? axeRepli(A, rb, lb) : lb, repli: ra >= 0 || rb >= 0};
}
function axeSelection(D, st) {                 // paire choisie dans « Départ et arrivée », affichage « Distance » : son axe ; null sinon
  if (!axes(D) || modeReseau(D, st) !== "od" || odAffichage(D, st) !== "distance") return null;
  var c = odChoix(D, st), p = c.a && c.b ? axePaire(D, c.a, c.b) : null;
  return p ? {a: c.a, b: c.b, p: p} : null;
}
function axeLigne(S, k) {                      // tracé d'une ligne du réseau des axes : [lon, lat, lon, lat…], décodé une fois
  if (!S._xy) S._xy = {};
  if (!S._xy[k]) { var e = S.l[k][2], xy = new Array(e.length), x = 0, y = 0; for (var q = 0; q < e.length; q += 2) { x += e[q]; y += e[q + 1]; xy[q] = x / 1e5; xy[q + 1] = y / 1e5; } S._xy[k] = xy; }
  return S._xy[k];
}
function axeTrace(D, a, b) {                   // tracé de l'axe, de la localité de la zone a à celle de la zone b : {xy: [lon, lat…], rivieres: [noms, dans l'ordre du trajet]} ; null tant que les fichiers ne sont pas lus, ou sans axe
  var P = axePaire(D, a, b);
  if (!P || !P.relie) return null;
  var S = root.EMIP_AXES, T = root.EMIP_AXE && root.EMIP_AXE[P.de.cle];      // l'arbre des axes est celui de la localité de départ de cette paire (la principale de la zone, ou sa localité de repli)
  if (!S || !T || S.z[P.de.cle] == null || S.z[P.vers.cle] == null) return null;
  if (!T._parent) { T._parent = {}; for (var k = 0; k < T.t.length; k += 3) T._parent[T.t[k]] = [T.t[k + 1], T.t[k + 2]]; }
  var n = S.z[P.vers.cle], fin = S.z[P.de.cle], xy = [], pas = 0;
  while (n !== fin) {                          // de la localité d'arrivée, nœud après nœud, jusqu'à la localité de départ
    var q = T._parent[n];
    if (!q || ++pas > S.l.length) return null;
    var L = S.l[q[1]], pts = axeLigne(S, q[1]), envers = L[1] === n;      // la ligne est écrite de son bout a vers son bout b : lue à l'envers quand on part de b
    for (var i = envers ? pts.length - 2 : 0; envers ? i >= 0 : i < pts.length; i += envers ? -2 : 2) {
      if (xy.length && xy[xy.length - 2] === pts[i] && xy[xy.length - 1] === pts[i + 1]) continue;      // nœud commun à deux lignes : écrit une fois
      xy.push(pts[i], pts[i + 1]);
    }
    n = q[0];
  }
  var sens = [];
  for (var m = xy.length - 2; m >= 0; m -= 2) sens.push(xy[m], xy[m + 1]);                                 // remis dans le sens du trajet : du départ vers l'arrivée
  return {xy: sens, rivieres: ((T.r || {})[b] || []).map(function (r) { return S.r[r]; })};
}
function pluriel(n, un, plusieurs) { return nf(n) + " " + (n > 1 ? plusieurs : un); }
function deNom(n) { return (/^[aeiouàâäéèêëîïôöùûü]/i.test(String(n)) ? "d'" : "de ") + n; }      // « de Watsa », « d'Aketi », « de Yakusu »
function axeRivieres(p, noms) {                // phrase sur les rivières de l'axe ; noms : rivières nommées dans l'ordre du trajet, null tant que le fichier de la zone de départ n'est pas lu
  if (!p.rivieres) return "Aucune rivière à traverser sur cet axe.";
  var sansNom = noms ? Math.max(0, p.rivieres - noms.length) : 0, hors = p.franchissements - p.surPont;
  var qui = !noms ? "" : " : " + noms.join(", ") + (sansNom ? (noms.length ? " et " : "") + nf(sansNom) + " sans nom dans OpenStreetMap" : "");
  return pluriel(p.rivieres, "rivière", "rivières") + " à traverser" + qui + ". " + pluriel(p.franchissements, "franchissement", "franchissements") + ", dont " + nf(p.surPont) + " sur un pont relevé"
    + (hors > 0 ? " et " + nf(hors) + " sans pont relevé (pont non cartographié, gué ou bac)" : "") + ".";
}
function axeGrand(P, de, vers) {               // les chiffres de l'axe, écrits en grand au-dessus de la carte (demande du 21/12/2026, 16 h 10) ; de, vers : « localité (zone) »
  var bloc = function (titre, valeur, detail) { return '<div class="vm-axe-g"><span>' + esc(titre) + "</span><b>" + esc(valeur) + "</b><small>" + esc(detail) + "</small></div>"; };
  if (!P.relie) return '<div class="vm-axe-grand vm-axe-sans">' + bloc("Distance parcourue et temps de trajet", "Aucun axe par la route", "entre " + de + " et " + vers) + "</div>";
  return '<div class="vm-axe-grand">' + bloc("Distance parcourue", nfKm(P.km) + " km", "de " + de + " à " + vers + ", par la route")
    + bloc("Temps de trajet", duree(P.minutes), "par la route la plus rapide, d'après la surface de friction")
    + bloc("Ponts sur le trajet", nf(P.ponts), "relevés dans OpenStreetMap")
    + bloc("Rivières à traverser", nf(P.rivieres), !P.rivieres ? "aucune rivière relevée sur l'axe" : pluriel(P.franchissements, "franchissement", "franchissements") + ", dont " + nf(P.surPont) + " sur un pont relevé") + "</div>";
}
function odAffichage(D, st) { return st.odAff === "distance" && (distances(D) || axes(D)) ? "distance" : "flux"; }
function odChoix(D, st) {                      // les quatre listes : province et zone de départ, province et zone d'arrivée (la zone du filtre du haut vaut zone de départ tant qu'aucune province de départ n'est choisie)
  var noms = odNoms(D), prov = function (id) { return noms[id] ? noms[id][1] : ""; };
  var a = st.odA || (!st.odPA && st.zone ? st.zone : ""), b = st.odB || "";
  return {a: a, b: b, pA: a ? prov(a) : (st.odPA || st.province || ""), pB: b ? prov(b) : (st.odPB || "")};
}
function odEnsembles(D, st) {                  // zones de départ et zones d'arrivée de la sélection : la zone choisie, sinon celles de la province choisie, sinon toutes
  var c = odChoix(D, st), noms = odNoms(D), ids = Object.keys(noms);
  var de = function (zone, province) { return zone ? [zone] : province ? ids.filter(function (id) { return noms[id][1] === province; }) : ids; };
  return {c: c, A: de(c.a, c.pA), B: de(c.b, c.pB), toutA: !c.a && !c.pA, toutB: !c.b && !c.pB};
}
function odLecture(D, st) {                    // zones dont les itinéraires sont lus : celles du côté qui en compte le moins ; `inverse` : ce côté est celui de l'arrivée
  var E = odEnsembles(D, st), od = odDisponible(D) || {};
  if (E.toutA && E.toutB) return {E: E, tout: true, inverse: false, ids: [], autres: new Set()};
  var la = E.A.filter(function (id) { return od[id]; }), lb = E.B.filter(function (id) { return od[id]; });
  var inverse = E.toutA || (!E.toutB && lb.length < la.length);
  return {E: E, tout: false, inverse: inverse, ids: inverse ? lb : la, autres: new Set(inverse ? E.A : E.B)};
}
function odInverse(st) { return !(st.odA || (!st.odPA && st.zone)) && !!st.odB; }      // seule la zone d'arrivée est choisie : ce sont ses itinéraires qui sont lus, les rôles sont inversés
function odVue() { return {province: "", zone: ""}; }                                  // carte d'ensemble de « Départ et arrivée » : toutes les provinces, sans zoom
function odPoids(p, sens, inverse) {           // flux de la paire dans le sens choisi ; p[1] part de la zone lue, p[2] y arrive ; rôles inversés quand la zone lue est celle d'arrivée
  return sens === "depart" ? ((inverse ? p[2] : p[1]) || 0) : sens === "arrivee" ? ((inverse ? p[1] : p[2]) || 0) : (p[1] || 0) + (p[2] || 0);
}
function odLignes(D, st) {                      // paires (zone de départ, zone d'arrivée) de la sélection qui ont un flux publié ; null tant que les itinéraires des zones lues ne sont pas tous chargés
  var L = odLecture(D, st), sens = st.odSens || "deux", F = root.EMIP_OD || {};
  if (L.tout || L.ids.some(function (id) { return !F[id]; })) return null;
  var lus = new Set(L.ids), lignes = [], total = 0;
  L.ids.forEach(function (x) {
    F[x].p.forEach(function (p) {
      var y = p[0];
      if (!L.autres.has(y)) return;
      var deja = sens === "deux" && lus.has(y) && L.autres.has(x) && x > y;      // les deux zones sont des deux côtés : la paire est lue deux fois, ses deux sens réunis ne comptent qu'une fois
      var poids = deja ? 0 : odPoids(p, sens, L.inverse);
      lignes.push({depart: L.inverse ? y : x, arrivee: L.inverse ? x : y, aller: (L.inverse ? p[2] : p[1]) || 0, retour: (L.inverse ? p[1] : p[2]) || 0, relie: p[3], minutes: p[4], km: p[5], poids: poids, chemin: p[6]});
      total += poids;
    });
  });
  return {lignes: lignes, total: total, sens: sens, inverse: L.inverse, L: L};
}
function odCalcul(X, D, st) {                   // flux de la sélection sur chaque arête de routage, puis sur chaque tronçon ; null tant que les itinéraires ne sont pas chargés
  var r = odLignes(D, st);
  if (!r) return null;
  var aretes = new Map(), v = new Float64Array(X.e.length), km = 0, fluxKm = 0, max = 0;
  r.lignes.forEach(function (l) {
    if (!(l.poids > 0)) return;
    for (var k = 0, c = 0; k < l.chemin.length; k += 2) { c += l.chemin[k]; aretes.set(c, (aretes.get(c) || 0) + l.poids * l.chemin[k + 1] / 10000); }
  });
  aretes.forEach(function (val, c) {
    km += X.ck[c] / 1000; fluxKm += val * X.ck[c] / 1000;
    if (val > max) max = val;
    for (var k = X.cd[c]; k < X.cd[c + 1]; k++) { var e = X.ce[k]; if (val > v[e]) v[e] = val; }     // un tronçon coupé par un village garde son morceau le plus chargé
  });
  r.v = v; r.max = max; r.km = km; r.fluxKm = fluxKm;
  return r;
}
function odNoms(D) { var n = {}; if (D.population) D.population.zones.forEach(function (z) { n[z[0]] = [z[1], z[2]]; }); return n; }
function odListe(cle, libelle, valeur, premier, groupes) {      // liste déroulante : une première option (« toutes »), puis des groupes d'options [{nom, options: [[valeur, libellé]]}]
  return "<label>" + esc(libelle) + '<select data-etat="' + cle + '"><option value=""' + (valeur ? "" : " selected") + ">" + esc(premier) + "</option>" + groupes.filter(function (g) { return g.options.length; }).map(function (g) {
    var corps = g.options.map(function (o) { return '<option value="' + esc(o[0]) + '"' + (o[0] === valeur ? " selected" : "") + ">" + esc(o[1]) + "</option>"; }).join("");
    return g.nom ? '<optgroup label="' + esc(g.nom) + '">' + corps + "</optgroup>" : corps; }).join("") + "</select></label>";
}
function nfKm(v) { return v == null ? "—" : nf(v, v < 20 ? 1 : 0); }
function odAxes(D, st, L, h, depart, arrivee) {        // affichage « Distance » quand les axes sont calculés : l'axe le plus court par la route, sa distance parcourue, son temps, ses ponts et ses rivières
  var noms = odNoms(D), nom = function (id) { return noms[id] ? noms[id][0] : id; }, prov = function (id) { return noms[id] ? noms[id][1] : ""; };
  var E = L.E, c = E.c, ref = c.a || c.b, sens = st.odSens || "deux", F = root.EMIP_OD || {}, od = odDisponible(D) || {};
  var titre = "Axe le plus court par la route — départ : " + depart + ", arrivée : " + arrivee;
  var colonnes = [["Distance parcourue (km)", 1, 0, nfKm], ["Temps de trajet (h)", 1, 1], ["Ponts", 1], ["Rivières à traverser", 1]];
  var mesures = function (p) { var r = p && p.relie; return [r ? p.km : null, r ? p.minutes / 60 : null, r ? p.ponts : null, r ? p.rivieres : null]; };
  var parKm = function (i) { return function (x, y) { return (x[i] == null) - (y[i] == null) || x[i] - y[i]; }; };
  var regle = "Chaque zone est prise à sa localité la plus peuplée ; l'axe est le chemin le plus rapide par la route entre les deux localités, et la distance est la longueur de ce chemin. "
    + "Quand la localité la plus peuplée d'une zone n'est reliée à l'autre zone par aucune route, l'axe part de la plus peuplée de ses localités qui le sont (« repli »). "
    + "Ponts et rivières : ceux relevés dans OpenStreetMap. Une paire sans valeur n'a aucune route continue entre les localités des deux zones.";
  if (!ref) {                                   // aucune zone choisie : pour chaque zone de départ (par ordre alphabétique), les zones d'arrivée de la plus proche à la plus éloignée
    var paires = [];
    E.A.slice().sort(function (x, y) { return nom(x).localeCompare(nom(y), "fr") || prov(x).localeCompare(prov(y), "fr"); }).forEach(function (x) {
      var depuis = [];
      E.B.forEach(function (y) { if (x !== y) depuis.push([nom(x), prov(x), nom(y), prov(y)].concat(mesures(axePaire(D, x, y)))); });
      paires = paires.concat(depuis.sort(parKm(4)));
    });
    return carte(titre, h + note("Choisir une zone de départ et une zone d'arrivée pour voir l'axe le plus court, sa distance parcourue, ses ponts et ses rivières."))
      + carte("Axe le plus court entre zones de santé", tableau("od_axes_paires", [["Zone de départ"], ["Province"], ["Zone d'arrivée"], ["Province"]].concat(colonnes), paires, 100) + '<p class="vm-kpi-d">' + esc(regle) + "</p>");
  }
  var cote = c.a ? E.B : E.A, autres = cote.filter(function (id) { return id !== ref; }), valeurs = {}, restreint = c.a ? !E.toutB : !E.toutA, autre = c.a && c.b ? c.b : "";
  Object.keys(noms).forEach(function (id) { var p = id === ref ? null : axePaire(D, ref, id); valeurs[id] = id === ref ? 0 : p && p.relie ? p.km : null; });
  var lr = axeLieu(D, ref), P = autre ? axePaire(D, c.a, c.b) : null, T = P && P.relie ? axeTrace(D, c.a, c.b) : null;
  var lieuDe = function (l, id) { return l.nom + " (zone de santé " + deNom(nom(id)) + ")"; };
  var habitants = function (l) { return l.population == null ? "" : " — " + nf(l.population) + " habitants (estimation de la maille de population)"; };
  var points = [], legende = [];
  if (P) {                                      // paire choisie : les deux localités, et l'axe une fois ses fichiers lus
    points.push({lon: P.de.lon, lat: P.de.lat, forme: "rond", c: "#1f4e9e", r: 5.5, titre: "Localité de départ : " + lieuDe(P.de, c.a) + habitants(P.de)},
                {lon: P.vers.lon, lat: P.vers.lat, forme: "carre", c: "#8a2f14", r: 5.5, titre: "Localité d'arrivée : " + lieuDe(P.vers, c.b) + habitants(P.vers)});
    legende.push(["#1f4e9e", "localité de départ : " + P.de.nom], ["#8a2f14", "localité d'arrivée : " + P.vers.nom, "carre"]);
  } else if (lr) {
    points.push({lon: lr.lon, lat: lr.lat, forme: "rond", c: "#1f4e9e", r: 5.5, titre: "Localité la plus peuplée de la zone de santé " + deNom(nom(ref)) + " : " + lr.nom + habitants(lr)});
    legende.push(["#1f4e9e", "localité d'où partent les axes : " + lr.nom]);
  }
  if (P) h += axeGrand(P, P.de.nom + " (" + nom(c.a) + ")", P.vers.nom + " (" + nom(c.b) + ")");
  if (P && P.relie && P.repli) {                // axe de repli : dit en clair au-dessus de la carte, avec la part de la zone que dessert la localité prise
    var parRepli = function (l, id, autreId) {
      return !l.repli ? "" : "La localité la plus peuplée de la zone de santé " + deNom(nom(id)) + ", " + l.principaleNom + ", n'est reliée à la zone " + deNom(nom(autreId)) + " par aucune route : l'axe "
        + (id === c.a ? "part de " : "arrive à ") + l.nom + ", la plus peuplée de ses localités qui le sont" + (l.part == null ? "" : " (" + nf(100 * l.part, l.part < 0.01 ? 1 : 0) + " % des habitants rattachés de la zone)") + ". ";
    };
    h += '<p class="vm-axe-repli"><b>Axe de repli.</b> ' + esc(parRepli(P.de, c.a, c.b) + parRepli(P.vers, c.b, c.a)) + "</p>";
  }
  if (P && !P.relie) {
    var isolees = [[P.de, c.a], [P.vers, c.b]].filter(function (q) { return !q[0].principal; }).map(function (q) { return q[0].nom + " (" + nom(q[1]) + ")"; });
    h += note("Aucun axe routier continu entre " + lieuDe(P.de, c.a) + " et " + lieuDe(P.vers, c.b) + " dans le réseau d'OpenStreetMap : fleuve ou rivière sans pont relevé, bac, ou route non cartographiée. "
      + (isolees.length === 1 ? isolees[0] + " est sur une partie du réseau routier séparée du réseau principal. " : isolees.length === 2 ? isolees.join(" et ") + " sont sur des parties du réseau routier séparées du réseau principal. " : "")
      + "Aucune distance, aucun pont et aucune rivière ne sont donnés pour cette paire.");
  }
  h += carteZones(D, {ids: new Set(Object.keys(noms)), valeurs: valeurs, libelle: "Distance parcourue depuis " + nom(ref) + " (km)", fmt: function (v) { return nfKm(v) + " km"; },
    accent: ref, accentOr: true, accent2: autre, legendeAccent2: c.a ? "zone d'arrivée" : "zone de départ", noms: [ref].concat(autre ? [autre] : []),
    cadre: T || (P && P.relie) ? new Set([c.a, c.b]) : restreint ? new Set(autres.concat([ref])) : null, cadreTraces: !!T,
    traces: T ? [{xy: T.xy, c: "#fff", w: 6.4}, {xy: T.xy, c: "#b8301f", w: 3.2}] : [], legendeTraces: T ? "axe le plus court par la route" : "", points: points, legendePoints: legende,
    libelleManque: "aucun axe par la route", sansZero: true, hauteur: 520});      // la zone choisie est à zéro kilomètre d'elle-même : elle reste blanche, cerclée d'or, sans entrée « 0 » dans la légende
  if (P && P.relie && !T) h += '<p class="vm-note" id="axe-attente">Chargement du tracé de l\'axe…</p>';
  var fiche = "";
  if (P) {
    var bout = function (l, id, role) {
      return "<li><b>" + role + " :</b> " + esc(lieuDe(l, id)) + (l.plusPeuplee ? ", localité la plus peuplée de la zone" : l.repli ? ", localité de repli" : "") + esc(habitants(l).replace(" — ", ", ")) + "."
        + (l.plusPeuplee || l.repli ? "" : " " + esc("La localité la plus peuplée de la zone, " + l.autre + ", est sur un bout de route isolé : l'axe part de la plus peuplée du morceau de réseau qui dessert "
            + (l.part == null ? "le plus d'habitants" : nf(100 * l.part, 0) + " % des habitants rattachés") + " de la zone.")) + "</li>";
    };
    fiche = "<ul class=\"vm-axe\">" + bout(P.de, c.a, "Départ") + bout(P.vers, c.b, "Arrivée");
    if (P.relie && P.rivieres) fiche += "<li><b>Rivières :</b> " + esc(axeRivieres(P, T ? T.rivieres : null)) + "</li>";
    fiche += "</ul>";
  }
  var Z = F[ref], flux = {}, avecFlux = !!Z || !od[ref];                           // flux publiés de la zone choisie : connus une fois ses itinéraires lus (ou si elle n'en a aucun)
  if (Z) Z.p.forEach(function (p) { flux[p[0]] = p; });
  var vers = function (id) { return flux[id] ? flux[id][1] : null; }, depuis = function (id) { return flux[id] ? flux[id][2] : null; };   // de la zone choisie vers la zone listée, et retour
  var aller = c.a ? vers : depuis, retour = c.a ? depuis : vers;                   // départ → arrivée, arrivée → départ
  var colFlux = !avecFlux ? [] : sens === "depart" ? [["Flux publié départ → arrivée", 1, 0, nfFlux]] : sens === "arrivee" ? [["Flux publié arrivée → départ", 1, 0, nfFlux]]
    : [["Flux publié vers elle", 1, 0, nfFlux], ["Flux publié depuis elle", 1, 0, nfFlux]];
  var lignes = autres.map(function (id) {
    var q = axePaire(D, ref, id), l = q ? q.vers : axeLieu(D, id);      // localité de la zone listée pour cette paire : sa principale, ou sa localité de repli
    return [nom(id), prov(id), l ? l.nom + (l.repli ? " (repli)" : "") : null].concat(mesures(q), !avecFlux ? [] : sens === "depart" ? [aller(id)] : sens === "arrivee" ? [retour(id)] : [vers(id), depuis(id)]);
  }).sort(parKm(3));
  return carte(titre, h + fiche) + carte(c.a ? (c.b ? "Zone d'arrivée" : "Zones d'arrivée") : "Zones de départ",
    tableau("od_axes", [[c.a ? "Zone d'arrivée" : "Zone de départ"], ["Province"], [c.a ? "Localité d'arrivée" : "Localité de départ"]].concat(colonnes, colFlux), lignes, 200) + '<p class="vm-kpi-d">' + esc(regle) + "</p>");
}
function odDistances(D, st, L, h, depart, arrivee) {   // affichage « Distance » : par la route, entre toutes les zones des provinces suivies, qu'un flux soit publié ou non
  if (axes(D)) return odAxes(D, st, L, h, depart, arrivee);      // axes calculés : la distance est celle de l'axe le plus court ; sinon, l'ancienne distance moyenne entre villages
  var noms = odNoms(D), nom = function (id) { return noms[id] ? noms[id][0] : id; }, prov = function (id) { return noms[id] ? noms[id][1] : ""; };
  var E = L.E, c = E.c, ref = c.a || c.b, sens = st.odSens || "deux", F = root.EMIP_OD || {}, od = odDisponible(D) || {};
  var titre = "Distance par la route — départ : " + depart + ", arrivée : " + arrivee;
  var colonnes = [["Distance (km)", 1, 0, nfKm], ["Temps de trajet (h)", 1, 1], ["Villages reliés (%)", 1, 1]];
  var mesures = function (d) { var relie = d && d.km != null; return [relie ? d.km : null, relie ? d.minutes / 60 : null, d && d.part != null ? 100 * d.part : null]; };
  var parKm = function (i) { return function (x, y) { return (x[i] == null) - (y[i] == null) || x[i] - y[i]; }; };
  if (!ref) {                                   // aucune zone choisie : pour chaque zone de départ (par ordre alphabétique), les zones d'arrivée de la plus proche à la plus éloignée
    var paires = [];
    E.A.slice().sort(function (x, y) { return nom(x).localeCompare(nom(y), "fr") || prov(x).localeCompare(prov(y), "fr"); }).forEach(function (x) {
      var depuis = [];
      E.B.forEach(function (y) { if (x !== y) depuis.push([nom(x), prov(x), nom(y), prov(y)].concat(mesures(distPaire(D, x, y)))); });
      paires = paires.concat(depuis.sort(parKm(4)));
    });
    return carte(titre, h + note("Choisir une zone de départ ou d'arrivée pour voir la carte des distances depuis cette zone."))
      + carte("Distance par la route entre zones de santé", tableau("od_distances_paires", [["Zone de départ"], ["Province"], ["Zone d'arrivée"], ["Province"]].concat(colonnes), paires, 100));
  }
  var cote = c.a ? E.B : E.A, autres = cote.filter(function (id) { return id !== ref; }), valeurs = {}, restreint = c.a ? !E.toutB : !E.toutA, autre = c.a && c.b ? c.b : "";
  Object.keys(noms).forEach(function (id) { var d = id === ref ? null : distPaire(D, ref, id); valeurs[id] = id === ref ? 0 : d && d.km != null ? d.km : null; });
  h += carteZones(D, {ids: new Set(Object.keys(noms)), valeurs: valeurs, libelle: "Distance par la route depuis " + nom(ref) + " (km)", fmt: function (v) { return nfKm(v) + " km"; },
    accent: ref, accentOr: true, accent2: autre, legendeAccent2: c.a ? "zone d'arrivée" : "zone de départ", noms: [ref].concat(autre ? [autre] : []), cadre: restreint ? new Set(autres.concat([ref])) : null,
    libelleManque: "aucun chemin par la route", sansZero: true, hauteur: 520});      // la zone choisie est à zéro kilomètre d'elle-même : elle reste blanche, cerclée d'or, sans entrée « 0 » dans la légende
  var Z = F[ref], flux = {}, avecFlux = !!Z || !od[ref];                           // flux publiés de la zone choisie : connus une fois ses itinéraires lus (ou si elle n'en a aucun)
  if (Z) Z.p.forEach(function (p) { flux[p[0]] = p; });
  var vers = function (id) { return flux[id] ? flux[id][1] : null; }, depuis = function (id) { return flux[id] ? flux[id][2] : null; };   // de la zone choisie vers la zone listée, et retour
  var aller = c.a ? vers : depuis, retour = c.a ? depuis : vers;                   // départ → arrivée, arrivée → départ
  var colFlux = !avecFlux ? [] : sens === "depart" ? [["Flux publié départ → arrivée", 1, 0, nfFlux]] : sens === "arrivee" ? [["Flux publié arrivée → départ", 1, 0, nfFlux]]
    : [["Flux publié vers elle", 1, 0, nfFlux], ["Flux publié depuis elle", 1, 0, nfFlux]];
  var lignes = autres.map(function (id) {
    return [nom(id), prov(id)].concat(mesures(distPaire(D, ref, id)), !avecFlux ? [] : sens === "depart" ? [aller(id)] : sens === "arrivee" ? [retour(id)] : [vers(id), depuis(id)]);
  }).sort(parKm(2));
  return carte(titre, h) + carte(c.a ? (c.b ? "Zone d'arrivée" : "Zones d'arrivée") : "Zones de départ",
    tableau("od_distances", [[c.a ? "Zone d'arrivée" : "Zone de départ"], ["Province"]].concat(colonnes, colFlux), lignes, 200));
}
function carteOD(D, st) {
  var od = odDisponible(D), noms = odNoms(D), nom = function (id) { return noms[id] ? noms[id][0] : id; }, prov = function (id) { return noms[id] ? noms[id][1] : ""; };
  var L = odLecture(D, st), c = L.E.c, F = root.EMIP_OD || {}, X = root.EMIP_FLUX, sens = st.odSens || "deux", aff = odAffichage(D, st), alpha = function (x, y) { return x[1].localeCompare(y[1], "fr"); };
  var provinces = [{nom: "", options: (D.meta.provinces || []).map(function (q) { return [q, q]; })}];
  var zones = function (province, autre, Z) {   // zones proposées dans une liste : celles de la province choisie (ou toutes) ; Z : itinéraires lus de la zone d'en face, dont les zones à flux publié viennent d'abord
    var paires = {};
    if (Z) Z.p.forEach(function (p) { paires[p[0]] = p; });
    var ids = Object.keys(noms).filter(function (id) { return id !== autre && (!province || prov(id) === province); }), avec = function (id) { return Z ? !!paires[id] : !!od[id]; };
    var libelle = function (id) { var p = Z ? paires[id] : null; return [id, nom(id) + (province || !prov(id) ? "" : " (" + prov(id) + ")") + (p ? " — " + nf(p[1]) + " vers elle, " + nf(p[2]) + " depuis elle" : "")]; };
    return {n: ids.length, groupes: [{nom: Z ? "Flux publié avec " + nom(autre) : "", options: ids.filter(avec).map(libelle).sort(alpha)},
                                     {nom: Z ? "Aucun flux publié avec " + nom(autre) : "Aucun flux publié dans la matrice", options: ids.filter(function (id) { return !avec(id); }).map(libelle).sort(alpha)}]};
  };
  var departs = zones(c.pA, c.b, c.b && L.inverse && L.ids.length === 1 ? F[c.b] : null), arrivees = zones(c.pB, c.a, c.a && !L.inverse && L.ids.length === 1 ? F[c.a] : null);
  var h = '<div class="vm-od">' + odListe("odPA", "Province de départ", c.pA, "Toutes les provinces", provinces) + odListe("odA", "Zone de départ", c.a, "Toutes les zones (" + departs.n + ")", departs.groupes)
    + odListe("odPB", "Province d'arrivée", c.pB, "Toutes les provinces", provinces) + odListe("odB", "Zone d'arrivée", c.b, "Toutes les zones (" + arrivees.n + ")", arrivees.groupes)
    + (distances(D) || axes(D) ? '<div><div class="vm-kpi-l" style="margin-bottom:5px">Affichage</div>' + choix("odAff", aff, OD_AFF) + "</div>" : "")
    + '<div><div class="vm-kpi-l" style="margin-bottom:5px">Sens du flux affiché</div>' + choix("odSens", sens, OD_SENS) + "</div></div>";
  var depart = c.a ? nom(c.a) : c.pA ? "zones de la province " + c.pA : "toutes les zones", arrivee = c.b ? nom(c.b) : c.pB ? "zones de la province " + c.pB : "toutes les zones";
  if (aff === "distance") return odDistances(D, st, L, h, depart, arrivee);
  var titre = "Routes empruntées — départ : " + depart + ", arrivée : " + arrivee;
  if (L.tout) return carte("Départ et arrivée — toutes les zones de santé, tous les flux", h + carteFluxEnsemble(D, odVue()));      // aucun choix : tous les flux portés sur le réseau
  var d = c.a && c.b ? distPaire(D, c.a, c.b) : null;                              // la distance par la route existe même sans flux publié
  var parRoute = !d ? "" : d.km == null ? " Aucun chemin ne relie ces deux zones dans le réseau routier." : " Par la route : " + nfKm(d.km) + " km, " + duree(d.minutes) + ".";
  var sansFlux = c.a && !od[c.a] ? c.a : c.b && !od[c.b] ? c.b : "";
  if (sansFlux) return carte(titre, h + note("Aucun flux publié pour la zone de santé " + nom(sansFlux) + " dans la matrice de mobilité : aucune route à tracer." + parRoute));
  var entre = (c.a ? nom(c.a) : "les " + depart) + " et " + (c.b ? nom(c.b) : "les " + arrivee);
  var aucun = "Aucun flux publié entre " + entre + " dans la matrice de mobilité (moins de 15, ou non mesuré) : aucune route à tracer." + parRoute;
  if (!L.ids.length) return carte(titre, h + note(aucun));
  var r = X && X.cd ? odCalcul(X, D, st) : null;
  if (!r) {
    var lues = L.ids.filter(function (id) { return F[id]; }).length;
    return carte(titre, h + '<p class="vm-note" id="od-attente">' + esc(L.ids.length === 1 ? "Chargement des itinéraires de la zone " + nom(L.ids[0]) + "…" : "Chargement des itinéraires : " + nf(lues) + " zones lues sur " + nf(L.ids.length) + "…") + "</p>");
  }
  if (!r.lignes.length) return carte(titre, h + note(aucun));
  var une = !!(c.a && c.b), cf = classesFlux(r.max), E = decoderFlux(X), nDep = new Set(r.lignes.map(function (l) { return l.depart; })).size, nArr = new Set(r.lignes.map(function (l) { return l.arrivee; })).size;
  var libelleSens = {deux: "les deux sens réunis", depart: "du départ vers l'arrivée", arrivee: "de l'arrivée vers le départ"}[sens];
  h += '<canvas id="carte-od" style="width:100%;height:600px;display:block;background:#fbfcfd;border:1px solid #d9dee6;border-radius:6px" role="img" aria-label="' + esc(titre) + '"></canvas>';
  h += '<div class="vm-leg">' + cf.libelles.map(function (t, i) { return '<span><i style="background:' + cf.teintes[i] + '"></i>' + esc(t) + "</span>"; }).join("")
    + '<span><svg width="14" height="12"><rect x="1" y="1" width="12" height="10" fill="none" stroke="#1f4e9e" stroke-width="2.2"/></svg> zone' + (nDep > 1 ? "s" : "") + " de départ</span>"
    + '<span><svg width="14" height="12"><rect x="1" y="1" width="12" height="10" fill="none" stroke="#8a2f14" stroke-width="2.2"/></svg> zone' + (nArr > 1 ? "s" : "") + " d'arrivée</span>"
    + "<span>Flux " + libelleSens + " ; chaque classe vaut trois fois la précédente.</span></div>";
  h = carte(titre, h);
  var fin = [["Porté sur le réseau (%)", 1, 1], ["Temps de trajet moyen (h)", 1, 1], ["Distance moyenne (km)", 1, 0]], mesure = function (l) { return [l.relie == null ? null : 100 * l.relie, l.minutes == null ? null : l.minutes / 60, l.km]; };
  if (!une && c.a) h += carte("Zones d'arrivée", tableau("od_destinations", [["Zone d'arrivée"], ["Province"], ["Flux vers elle", 1], ["Flux depuis elle", 1]].concat(fin),
      r.lignes.map(function (l) { return [nom(l.arrivee), prov(l.arrivee) || null, l.aller, l.retour].concat(mesure(l)); })));
  else if (!une && c.b) h += carte("Zones de départ", tableau("od_destinations", [["Zone de départ"], ["Province"], ["Flux vers elle", 1], ["Flux depuis elle", 1]].concat(fin),
      r.lignes.map(function (l) { return [nom(l.depart), prov(l.depart) || null, l.retour, l.aller].concat(mesure(l)); })));
  else if (!une) h += carte("Flux publiés entre zones de départ et zones d'arrivée", tableau("od_destinations", [["Zone de départ"], ["Province"], ["Zone d'arrivée"], ["Province"], ["Flux départ → arrivée", 1], ["Flux arrivée → départ", 1]].concat(fin),
      r.lignes.map(function (l) { return [nom(l.depart), prov(l.depart) || null, nom(l.arrivee), prov(l.arrivee) || null, l.aller, l.retour].concat(mesure(l)); }).sort(decroissant(function (q) { return q[4] + q[5]; })), 100));
  var lourds = [];
  for (var i = 0; i < E.length; i++) if (r.v[i] > 0) lourds.push(i);
  lourds.sort(function (x, y) { return r.v[y] - r.v[x]; });
  var parGroupe = GROUPES.map(function () { return 0; }), cumul = 0;
  lourds.forEach(function (i) { var g = GROUPES.findIndex(function (q) { return q[1].test(X.classes[E[i].c]); }), q = r.v[i] * E[i].L / 1000; parGroupe[g] += q; cumul += q; });
  h += '<div class="vm-grid32">' + carte("Tronçons les plus chargés de la sélection", tableau("od_troncons", [["Province"], ["Classe de voie"], ["Longueur (m)", 1], ["Flux", 1, 0, nfFlux]].concat(une ? [["Part du flux de la paire (%)", 1, 1]] : []),
        lourds.map(function (i) { return [X.provinces[E[i].p], X.classes[E[i].c], E[i].L, r.v[i]].concat(une ? [r.total > 0 ? 100 * r.v[i] / r.total : null] : []); }), 60))
    + carte("Trajet par type de voie", cumul > 0 ? barresPct(GROUPES.map(function (g, k) { return {k: g[0], n: Math.round(parGroupe[k]), d: Math.round(cumul)}; }).filter(function (x) { return x.n > 0; }), {titre: "Part du flux × kilomètres de la sélection", couleur: "#8a2f14", sansDetail: true})
        : note("Aucun flux porté dans la sélection.")) + "</div>";
  return h;
}
function dessinerOD(D, st) {                   // navigateur seulement
  var toile = root.document && root.document.getElementById("carte-od"), X = root.EMIP_FLUX;
  if (!toile || !X || !X.cd || !D.geo) return;
  var r = odCalcul(X, D, st);
  if (!r) return;
  var E = decoderFlux(X), cz = r.L.E.c, une = !!(cz.a && cz.b), departs = new Map(), arrivees = new Map();      // zone -> flux de la sélection dans le sens choisi
  var compte = function (l) { return r.sens === "depart" ? l.aller : r.sens === "arrivee" ? l.retour : l.aller + l.retour; };
  r.lignes.forEach(function (l) { var w = compte(l); if (w > 0 || une) { departs.set(l.depart, (departs.get(l.depart) || 0) + w); arrivees.set(l.arrivee, (arrivees.get(l.arrivee) || 0) + w); } });
  var bleu = ["rgba(31,78,158,.10)", "#1f4e9e"], brun = ["rgba(138,47,20,.07)", "#8a2f14"];
  var x0 = Infinity, x1 = -Infinity, y0 = Infinity, y1 = -Infinity, etendre = function (x, y) { x0 = Math.min(x0, x); x1 = Math.max(x1, x); y0 = Math.min(y0, y); y1 = Math.max(y1, y); };
  D.geo.features.forEach(function (f) { var id = f.properties.zs_id; if (departs.has(id) || arrivees.has(id)) anneaux(f.geometry).forEach(function (q) { q.forEach(function (pt) { etendre(pt[0], pt[1]); }); }); });
  for (var i = 0; i < E.length; i++) if (r.v[i] > 0 && r.v[i] >= r.max / 243) { etendre(E[i].xy[0], E[i].xy[1]); etendre(E[i].xy[E[i].xy.length - 2], E[i].xy[E[i].xy.length - 1]); }
  if (!isFinite(x0)) return;
  var p = cadre(toile, x0, x1, y0, y1), c = p.c, PX = p.X, PY = p.Y;
  var contour = function (f) { c.beginPath(); anneaux(f.geometry).forEach(function (q) { q.forEach(function (pt, k) { if (k) c.lineTo(PX(pt[0]), PY(pt[1])); else c.moveTo(PX(pt[0]), PY(pt[1])); }); c.closePath(); }); };
  D.geo.features.forEach(function (f) { contour(f); c.fillStyle = "#f6f8fb"; c.globalAlpha = p.voile; c.fill("evenodd"); c.globalAlpha = 1; c.strokeStyle = p.voile < 1 ? LIMITE_FOND : "#7a8494"; c.lineWidth = 0.8; c.stroke(); });
  D.geo.features.forEach(function (f) { var id = f.properties.zs_id; if (arrivees.has(id) && !departs.has(id)) { contour(f); c.fillStyle = brun[0]; c.fill("evenodd"); c.strokeStyle = brun[1]; c.lineWidth = arrivees.size === 1 ? 2.4 : 1; c.stroke(); } });
  D.geo.features.forEach(function (f) { if (departs.has(f.properties.zs_id)) { contour(f); c.fillStyle = bleu[0]; c.fill("evenodd"); c.strokeStyle = bleu[1]; c.lineWidth = departs.size === 1 ? 2.4 : 1; c.stroke(); } });
  var cf = classesFlux(r.max), decalage = 4 - cf.bornes.length, lots = {};
  for (var j = 0; j < E.length; j++) if (r.v[j] > 0) { var k = cf.classe(r.v[j]); (lots[k] || (lots[k] = [])).push(E[j]); }
  Object.keys(lots).map(Number).sort(function (m, n) { return m - n; }).forEach(function (k) {
    c.strokeStyle = cf.teintes[k]; c.lineWidth = EPAISSEURS_FLUX[Math.min(4, k + decalage)]; c.beginPath();
    lots[k].forEach(function (e) { if (!p.vis(boite(e))) return; c.moveTo(PX(e.xy[0]), PY(e.xy[1])); for (var q = 2; q < e.xy.length; q += 2) c.lineTo(PX(e.xy[q]), PY(e.xy[q + 1])); });
    c.stroke();
  });
  c.font = "600 12px 'Segoe UI', system-ui, Arial"; c.textAlign = "center"; c.lineWidth = 3.5; c.strokeStyle = "rgba(255,255,255,.9)";
  var poses = [], ecrire = function (f, teinte) {
    var q = f.properties.anchor; if (!q) return;
    var x = PX(q[0]), y = PY(q[1]), w = c.measureText(f.properties.zs_name).width / 2 + 3;
    if (poses.some(function (o) { return Math.abs(o[0] - x) < o[2] + w && Math.abs(o[1] - y) < 14; })) return;
    poses.push([x, y, w]); c.fillStyle = teinte; c.strokeText(f.properties.zs_name, x, y); c.fillText(f.properties.zs_name, x, y);
  };
  var parId = {}, premiers = function (m) { return Array.from(m.entries()).sort(function (a, b) { return b[1] - a[1]; }).slice(0, 12).map(function (q) { return q[0]; }); };
  D.geo.features.forEach(function (f) { parId[f.properties.zs_id] = f; });
  var ordre = departs.size <= arrivees.size ? [[departs, bleu[1]], [arrivees, brun[1]]] : [[arrivees, brun[1]], [departs, bleu[1]]];      // le côté le moins nombreux est nommé d'abord
  ordre.forEach(function (o) { premiers(o[0]).forEach(function (id) { if (parId[id] && !(o[0] === arrivees && departs.has(id))) ecrire(parId[id], o[1]); }); });
}

function basculer(liste, id) {                 // liste d'identifiants séparés par des virgules : ajoute l'identifiant s'il manque, le retire sinon
  var ids = String(liste || "").split(",").filter(Boolean), i = ids.indexOf(id);
  if (i >= 0) ids.splice(i, 1); else ids.push(id);
  return ids.join(",");
}
function duree(m) { return m == null ? null : m >= 90 ? nf(m / 60, 1) + " h" : nf(m, 0) + " min"; }
function trajetsSelection(D, st) {             // temps et distance moyens : la paire choisie dans « Départ et arrivée », sinon l'entité des filtres du haut
  var F = fluxCalcules(D) ? D.network.flows : null, noms = odNoms(D), nom = function (id) { return noms[id] ? noms[id][0] : id; };
  if (!F) return {vide: "Flux par tronçon non calculés"};
  var L = modeReseau(D, st) === "od" ? odLecture(D, st) : null;
  if (L && !L.tout) {
    var c = L.E.c, d = c.a && c.b ? distPaire(D, c.a, c.b) : null;
    if (d) return {minutes: d.km == null ? null : d.minutes, km: d.km, vide: "Aucun chemin par la route", quoi: "entre " + nom(c.a) + " et " + nom(c.b), paire: true};      // paire choisie : par la route, qu'un flux soit publié ou non
    var seule = c.a || c.b, od = odDisponible(D) || {}, manque = c.a && !od[c.a] ? c.a : c.b && !od[c.b] ? c.b : "";
    if (manque || !L.ids.length) return {vide: "Aucun flux publié", quoi: manque ? "zone de santé de " + nom(manque) : "dans la sélection"};
    var r = odLignes(D, st);
    if (!r) return {vide: "Chargement…", quoi: seule ? "itinéraires de " + nom(seule) : "itinéraires de la sélection"};
    var relies = r.lignes.filter(function (l) { return l.relie > 0; }), poids = somme(relies, function (l) { return l.poids * l.relie; });
    var moyenne = function (cle) { return poids > 0 ? somme(relies, function (l) { return l.poids * l.relie * (l[cle] || 0); }) / poids : null; };
    return {minutes: moyenne("minutes"), km: moyenne("km"), vide: !r.lignes.length ? "Aucun flux publié" : r.total > 0 ? "Aucune route reliée" : "Aucun flux dans ce sens",
            quoi: c.a && c.b ? "entre " + nom(c.a) + " et " + nom(c.b) : seule ? "entre " + nom(seule) + " et ses " + nf(r.lignes.length) + (c.a ? " zones d'arrivée" : " zones de départ")
              : "entre zones de départ et zones d'arrivée (" + nf(r.lignes.length) + " paires)"};
  }
  var T = F.trips, e = F.edges || {}, v = F.volumes || {};
  if (!T && (st.zone || st.province)) return {vide: "Non calculé : relancer l'export"};
  var m = st.zone ? T.zones[st.zone] : st.province ? T.provinces[st.province] : T ? T.all : [v.routed > 0 && e.flow_hours != null ? 60 * e.flow_hours / v.routed : null, e.mean_trip_km];
  return {minutes: m ? m[0] : null, km: m ? m[1] : null, vide: "Aucun flux porté sur le réseau",
          quoi: st.zone ? "échanges de " + nom(st.zone) + " avec les autres zones" : st.province ? "échanges des zones de la province" : "tous les flux portés sur le réseau"};
}
function ligneReseau(D, st) {                  // la seule ligne d'indicateurs de l'onglet : temps de trajet, distance, villages situés, longueur du réseau
  var R = D.network, dist = R.villages.distance_to_network || {}, q = dist.quantiles_m || {}, T = trajetsSelection(D, st);
  var zl = st.zone ? R.zones.find(function (z) { return z[1] === st.zone; }) : null, pl = !zl && st.province ? R.provinces.find(function (p) { return p[0] === st.province; }) : null;
  var E = zl ? {quoi: "zone de santé de " + zl[2], villages: zl[4], p50: zl[5], km: R.maps && R.maps[zl[1]] ? R.maps[zl[1]].km : null}
        : pl ? {quoi: "province : " + pl[0], villages: pl[4], p50: pl[5], km: pl[2], troncons: pl[1]}
        : {quoi: nf((D.meta.provinces || []).length) + " provinces", villages: dist.villages, p50: q.p50, km: R.graph.km, troncons: R.graph.edges};
  var X = axeSelection(D, st);
  if (X) return [                                // paire choisie, affichage « Distance » : la distance parcourue, le temps, les ponts et les rivières de l'axe sont écrits en grand au-dessus de la carte (demande du 21/12/2026, 16 h 10), plus dans cette ligne
    {l: "Villages situés sur le réseau", v: E.villages == null ? null : nf(E.villages), vide: "Non disponible", d: E.quoi + (E.p50 == null ? "" : " ; distance médiane au réseau : " + nf(E.p50, 1) + " m")},
    {l: "Longueur du réseau", v: E.km == null ? null : nf(E.km) + " km", vide: "Non disponible", d: E.quoi + (E.troncons == null ? "" : " ; " + nf(E.troncons) + " tronçons")}
  ];
  return [
    {l: "Temps de trajet moyen", v: duree(T.minutes), vide: T.vide, d: T.quoi ? T.quoi + ", par la route la plus rapide" : "", k: "#5b6675"},
    {l: "Distance moyenne", v: T.km == null ? null : nf(T.km, T.km < 20 ? 1 : 0) + " km", vide: T.vide, d: !T.quoi ? "" : T.paire ? "par la route, entre les villages des deux zones" : "par la route, pondérée par le flux", k: "#5b6675"},
    {l: "Villages situés sur le réseau", v: E.villages == null ? null : nf(E.villages), vide: "Non disponible", d: E.quoi + (E.p50 == null ? "" : " ; distance médiane au réseau : " + nf(E.p50, 1) + " m")},
    {l: "Longueur du réseau", v: E.km == null ? null : nf(E.km) + " km", vide: "Non disponible", d: E.quoi + (E.troncons == null ? "" : " ; " + nf(E.troncons) + " tronçons")}
  ];
}
var RES_TABLEAUX = [["flux_zones", "Flux par zone de santé"], ["flux_provinces", "Flux par province"], ["provinces", "Réseau et villages par province"], ["zones", "Villages par zone de santé"],
  ["classes", "Longueur par classe de voie"]];
function tableauxReseau(D, st) {               // tableaux repliés en bas de l'onglet : un bouton par tableau, qui ne s'ouvre qu'au clic (st.resOuverts : identifiants ouverts, séparés par des virgules)
  var R = D.network, flux = fluxCalcules(D), ouverts = String(st.resOuverts || "").split(",");
  var plus = R.candidates.map(function (d, i) { return [d, i]; }).filter(function (x) { return x[0] === 1000 || x[0] === 5000; });
  if (!plus.length) plus = R.candidates.map(function (d, i) { return [d, i]; }).slice(-2);
  var titresLoin = plus.map(function (x) { return ["À plus de " + (x[0] >= 1000 ? nf(x[0] / 1000) + " km" : nf(x[0]) + " m"), 1]; });
  var corps = {
    flux_zones: function () {
      var noms = {}, zones = selectionFlux(D, st).zones;
      if (D.population) D.population.zones.forEach(function (z) { noms[z[0]] = [z[2], z[1]]; });
      return tableau("reseau_flux_zones", [["Province"], ["Zone de santé"], ["Départs publiés", 1], ["Arrivées publiées", 1], ["Porté sur le réseau (%)", 1, 1], ["Population rattachée (%)", 1, 1],
          ["Tronçons empruntés (km)", 1, 1], ["Flux maximal sur un tronçon", 1, 0, nfFlux], ["Flux × km", 1], ["Part du transit (%)", 1, 1]],
        zones.map(function (l) { var n = noms[l[0]] || ["", l[0]]; return [n[0], n[1], l[1] ? l[2] : null, l[1] ? l[3] : null, l[9] == null ? null : 100 * l[9], l[4] == null ? null : 100 * l[4], l[11], l[14], l[12], l[15] == null ? null : 100 * l[15]]; })
          .sort(decroissant(function (r) { return r[7]; })));
    },
    flux_provinces: function () {
      return tableau("reseau_flux_provinces", [["Province"], ["Longueur du réseau (km)", 1], ["Tronçons empruntés (km)", 1], ["Flux × km", 1], ["Flux maximal sur un tronçon", 1, 0, nfFlux]],
        R.flows.by_province.slice().sort(function (a, b) { return b[3] - a[3]; }), 0, true);
    },
    provinces: function () {
      return tableau("reseau_provinces", [["Province"], ["Longueur (km)", 1], ["Dont composante principale (km)", 1], ["Villages", 1], ["Distance médiane (m)", 1, 1], ["90 % à moins de (m)", 1], ["Maximum (m)", 1],
          ["Villages sur la composante principale", 1]].concat(titresLoin),
        R.provinces.filter(function (q) { return !st.province || q[0] === st.province; }).map(function (q) { return [q[0]].concat(q.slice(2, 9), plus.map(function (x) { return q[9 + x[1]]; })); })
          .sort(function (a, b) { return b[1] - a[1]; }), 0, true);
    },
    zones: function () {
      return tableau("reseau_zones", [["Province"], ["Zone de santé"], ["Villages", 1], ["Distance médiane (m)", 1, 1], ["90 % à moins de (m)", 1], ["Maximum (m)", 1], ["Villages sur la composante principale", 1]].concat(titresLoin),
        R.zones.filter(function (z) { return (!st.province || z[0] === st.province) && (!st.zone || z[1] === st.zone); })
          .map(function (z) { return [z[0], z[2], z[3], z[5], z[6], z[7], z[8]].concat(plus.map(function (x) { return z[9 + x[1]]; })); }).sort(decroissant(function (r) { return r[5]; })));
    },
    classes: function () {
      return tableau("reseau_classes", [["Classe OpenStreetMap"], ["Tronçons", 1], ["Longueur (km)", 1], ["Dont composante principale (km)", 1]], R.by_class.slice().sort(function (a, b) { return b[2] - a[2]; }));
    }
  };
  return RES_TABLEAUX.filter(function (t) { return t[0] === "flux_zones" ? flux : t[0] === "flux_provinces" ? flux && !st.province : true; }).map(function (t) {
    var ouvert = ouverts.indexOf(t[0]) >= 0;
    return '<section class="vm-card vm-repli"><button type="button" class="vm-repli-b" data-etat="resOuverts" data-valeur="' + t[0] + '" aria-expanded="' + ouvert + '">' + esc(t[1]) + "</button>"
      + (ouvert ? '<div class="vm-repli-c">' + corps[t[0]]() + "</div>" : "") + "</section>";
  }).join("");
}
function reseau(D, st) {
  var R = D.network, mode = modeReseau(D, st);
  var sous = "<div>" + choix("resMode", mode, [["carte", "Réseau et flux par tronçon"]].concat(odDisponible(D) ? [["od", "Départ et arrivée"]] : []).concat([["population", "Population"]])) + "</div>";
  if (mode === "population") return (R ? kpis(ligneReseau(D, st)) : "") + sous + population(D, st) + (R ? tableauxReseau(D, st) : "");      // l'ancien onglet Population, inchangé, sous son sous-bouton
  if (!R) return sous + nonCalcule(D, ["Temps de trajet moyen", "Distance moyenne", "Villages situés sur le réseau", "Longueur du réseau"], ["1", "2"],
    "<b>Réseau non construit (étape 2).</b> Lancer <code>python -m src.network.road_network</code>, puis <code>python -m src.monitoring.dashboard_export</code>. Aucun chiffre n'est affiché ici tant que ce calcul n'existe pas.",
    ["Les unités sont les zones et les aires de santé ; aucun centroïde n'est utilisé.", "Chaque aire est représentée par ses villages rattachés au réseau, pondérés par leur population.",
     "La distance maximale de rattachement est un paramètre documenté.", "Un village non rattachable est signalé et conservé : il n'est jamais supprimé en silence."]);
  return kpis(ligneReseau(D, st)) + sous + (mode === "od" ? carteOD(D, st) : carteReseau(D, st)) + tableauxReseau(D, st);
}
/* Points de contrôle proposés d'après les flux portés sur le réseau : indicateurs, carte et tableau. Cette vue était un sous-bouton de l'onglet
   Zones carrefours (ex-Hubs) ; elle a été déplacée dans l'onglet Points de contrôle à la demande de l'utilisateur (21/12/2026). */
var PC_MODES = [["existants", "Points existants"], ["proposes", "Points de contrôle proposés"]];
function pcMode(D, st) { return (st || {}).pcMode === "proposes" && emplContexte(D, st || {}) ? "proposes" : "existants"; }      // vue affichée dans l'onglet Points de contrôle
function pointsProposes(D, st) {
  var c = emplContexte(D, st);
  return emplKpis(c) + emplCarteTableau(D, st, c);
}
function hubs(D, st) {                         // onglet « Zones carrefours » : une seule vue, sans sous-bouton, depuis le 21/12/2026
  var H = D.hubs, m = null, k = 0;
  if (H && D.mobility.length) {
    var ref = D.mobility.findIndex(function (x) { return x.reference; });
    k = Math.max(ref, 0);                      // toujours la matrice de référence (la première, à défaut) : les boutons de choix du fichier ont été retirés (demande du 21/12/2026)
    m = D.mobility[k];
  }
  var C = m ? centralites(D, m) : null;
  if (!C || !D.population) return nonCalcule(D, ["Zones carrefours", "Zones de passage", "Flux entrants", "Flux sortants", "Corridors"], ["2", "3", "4"],
    "<b>Zones carrefours non calculées (étape 4).</b> Le poids des zones de santé dans les déplacements se calcule à partir de la mobilité observée : lancer <code>python -m src.network.hub_detection</code>, puis <code>python -m src.monitoring.dashboard_export</code>. Aucun classement provisoire n'est affiché.");
  var st2 = st || {}, cm = mesureCentralite(C, st2.hubMesure || "pagerank"), zones = {}, ids = zoneIds(D, {province: st2.province, zone: ""});
  D.population.zones.forEach(function (z) { zones[z[0]] = [z[1], z[2]]; });
  var nom = function (id) { return zones[id] ? zones[id][0] : id; }, prov = function (id) { return zones[id] ? zones[id][1] : null; };
  var lignes = C.zones.filter(function (l) { return ids.has(l[0]); }).map(function (l) { return [l[0], C._z[l[0]]]; }).sort(function (a, b) { return (b[1][cm[0]] || 0) - (a[1][cm[0]] || 0); });
  var h = "";
  var composite = C._dispo.some(function (c) { return c[0] === "hci"; }), tete = lignes[0];
  h += kpis([
    {l: "Zones dans le graphe", v: nf(C.nodes), d: "sur " + nf(C.zones_in_perimeter) + " zones suivies ; " + nf(C.zones_absent_from_matrix) + " absentes de la matrice, " + nf(C.zones_without_published_link) + " sans flux publié"},
    {l: "Liens publiés", v: nf(C.links), d: "total publié : " + nf(C.published_total)},
    {l: "Première zone carrefour", v: tete ? nom(tete[0]) : null, vide: "Aucune zone dans la sélection", d: tete ? cm[1] + " : " + cm[2](tete[1][cm[0]]) + (st2.province ? " ; dans " + st2.province : "") : "", k: "#8a2f14"},
    {l: "Composantes fortement connexes", v: nf(C.strongly_connected), d: "la plus grande réunit " + nf(C.largest_strongly_connected) + " zones", k: "#5b6675"},
    {l: "Indice composite", v: composite ? "Calculé" : null, vide: "Non calculé : poids à fixer", d: composite ? "poids de config/model_parameters.yaml" : "poids à fixer dans config/model_parameters.yaml", k: "#5b6675"},
    {l: "Classification des hubs", v: null, vide: "Non calculée", d: "règles et niveau village à venir", k: "#5b6675"}
  ]);
  h += note("Zones carrefours : le poids de chaque zone de santé dans les déplacements, mesuré sur le graphe des flux publiés de la matrice " + m.name + (m.reference ? " (référence)" : "") + " : un nœud par zone suivie ayant au moins un flux publié avec une autre zone suivie, "
    + "un lien orienté par flux publié. Pour les chemins les plus courts (zone de passage, facilité d'accès), la longueur d'un lien est l'inverse de son flux. "
    + (H.pagerank_damping != null ? "Fréquentation : réglage d'amortissement de " + nf(H.pagerank_damping, 2) + ", valeur d'usage du calcul et non paramètre calé sur les données. " : "")
    + "Les flux publiés sont des minimums (rien sous le seuil de publication) : les mesures portent sur un graphe incomplet. " + nf(C.links_with_zone_outside_perimeter) + " liens avec une zone hors des provinces suivies ("
    + nf(C.volume_with_zone_outside_perimeter) + ") ne sont pas dans le graphe. Le niveau village et la classification des hubs (primaire, secondaire, local) ne sont pas calculés : ils attendent les flux village-village et des règles de classement.");
  h += "<div>" + choix("hubMesure", cm[0], C._dispo.map(function (c) { return [c[0], c[1]]; })) + "</div>";
  var valeurs = {}, tous = new Set(ids);
  ids.forEach(function (id) { valeurs[id] = C._z[id] ? C._z[id][cm[0]] : null; });
  h += '<div class="vm-grid32">' + carte("Carte des zones carrefours : " + basC(cm[1]), carteZones(D, {ids: tous, valeurs: valeurs, libelle: cm[1], fmt: cm[2], palette: ROUGES,
        noeuds: {ids: new Set(lignes.map(function (l) { return l[0]; })), titre: function (id) { return nom(id) + " — " + cm[1] + " : " + cm[2](valeurs[id]); }}, noms: lignes.slice(0, 12).map(function (l) { return l[0]; })})
      + '<p class="vm-kpi-d">' + esc(cm[1] + " : " + cm[3] + ". Zone grisée : absente de la matrice ou sans flux publié avec une autre zone suivie (valeur manquante, pas zéro). Les liens sont tracés dans l'onglet Mobilité.") + "</p>")
    + carte("Classement : " + basC(cm[1]), barresH(lignes.slice(0, 15).map(function (l) { return {k: nom(l[0]), v: l[1][cm[0]]}; }), {titre: "Quinze premières zones" + (st2.province ? " de la province" : ""), fmt: cm[2], couleur: "#b8301f"})) + "</div>";
  var cent = function (v) { return v == null ? null : 100 * v; };          // parts écrites en pourcentage : affichage et export identiques
  var entetes = [["Province"], ["Zone de santé"], ["Fréquentation (%)", 1, 2], ["Zone de passage (%)", 1, 1], ["Volume des déplacements", 1], ["Flux entrants", 1], ["Flux sortants", 1], ["Zones d'origine", 1], ["Zones de destination", 1],
    ["Facilité d'accès", 1, 1], ["Lien avec les zones importantes", 1, 3], ["Grande zone de départ (%)", 1, 2], ["Grande zone d'arrivée (%)", 1, 2]].concat(composite ? [["Indice composite", 1, 3]] : []);
  h += carte("Zones carrefours : mesures par zone de santé", tableau("hubs_zones", entetes, lignes.map(function (l) {
      var z = l[1]; return [prov(l[0]), nom(l[0]), cent(z.pagerank), cent(z.betweenness), z.weighted_degree, z.strength_in, z.strength_out, z.degree_in, z.degree_out, z.closeness, z.eigenvector, cent(z.hub_score), cent(z.authority_score)].concat(composite ? [z.hci] : []); }))
    + '<p class="vm-kpi-d">Classement selon la mesure choisie. Fréquentation, grande zone de départ et grande zone d\'arrivée : parts d\'un total de 100 % sur le graphe. '
    + "Le calcul de chaque mesure est décrit dans l'onglet Méthodes. "
    + "Zone de passage : part des chemins les plus courts entre deux autres zones. Lien avec les zones importantes : une zone située en amont de la plus grande composante fortement connexe vaut 0, c'est la mesure.</p>");
  var parLien = C.edges.filter(function (e) { return ids.has(e[0]) || ids.has(e[1]); }).sort(function (a, b) { return b[3] - a[3] || b[2] - a[2]; });
  h += carte("Liens les plus empruntés par les chemins les plus courts", tableau("hubs_liens", [["Zone de départ"], ["Province"], ["Zone d'arrivée"], ["Province"], ["Flux publié", 1], ["Lien de passage (%)", 1, 2]],
      parLien.map(function (e) { return [nom(e[0]), prov(e[0]), nom(e[1]), prov(e[1]), e[2], cent(e[3])]; }), 60)
    + '<p class="vm-kpi-d">Lien de passage : part des chemins les plus courts entre deux zones qui l\'empruntent. Un lien de faible flux peut être très emprunté s\'il est le seul accès publié à un groupe de zones.</p>');
  var manque = C.missing.filter(function (x) { return ids.has(x[0]); });
  if (manque.length) h += carte("Zones sans valeur", tableau("hubs_manquantes", [["Province"], ["Zone de santé"], ["Raison"]], manque.map(function (x) { return [prov(x[0]), nom(x[0]), x[1]]; }).sort(function (a, b) { return String(a[0]).localeCompare(String(b[0]), "fr") || a[1].localeCompare(b[1], "fr"); }), 0, true)
    + '<p class="vm-kpi-d">Ces zones gardent une valeur manquante : aucune mesure ne leur est attribuée.</p>');
  return h;
}
/* ---------------------------------------------------------------- risque : où placer les points de contrôle (mouvement et situation épidémiologique), carte à couches */
var RIS_VUES = [["indices", "Indices de risque"], ["placer", "Où placer les points de contrôle"]];
var COUCHES = [["cas", "Cas confirmés récents"], ["reseau", "Réseau chargé par le mouvement"], ["existants", "Points de contrôle existants"], ["epi", "Points proposés : mouvement et épidémiologie"],
  ["mouvement", "Points proposés : mouvement seul"]];
var COUCHES_DEFAUT = ["cas", "reseau", "existants", "epi"];
function couches(st) {                         // couches cochées ; « aucune » quand tout est décoché
  var v = st.risCouches;
  return v == null || v === "" ? COUCHES_DEFAUT.slice() : String(v).split(",").filter(function (k) { return COUCHES.some(function (c) { return c[0] === k; }); });
}
function epiContexte(D, st) {                  // emplacements classés d'après le flux pesé par les cas récents ; null si l'analyse n'est pas calculée
  var S = D.siting_epi;
  if (!S || !S.sites || !S.sites.length) return null;
  var I = {}; S.columns.forEach(function (c, i) { I[c] = i; });
  var n = S.sites.length, choixNb = [10, 20, 30, 50, 100].filter(function (k) { return k < n; }).concat([n]), nb = choixNb.indexOf(parseInt(st.pcNb, 10)) >= 0 ? parseInt(st.pcNb, 10) : Math.min(20, n);
  var retenus = S.sites.slice(0, nb), ici = retenus.filter(function (l) { return (!st.province || l[I.province_name] === st.province) && (!st.zone || l[I.zs_id] === st.zone); });
  var V = S.volumes || {}, dernier = retenus[nb - 1], palier = (S.milestones || []).filter(function (m) { return m.points === nb; })[0] || null;
  return {S: S, I: I, n: n, choixNb: choixNb, nb: nb, retenus: retenus, ici: ici, V: V, dernier: dernier, palier: palier,
          risque: V.risk_routed ? 100 * dernier[I.risk_cumulative_min] / V.risk_routed : null, risqueMax: V.risk_routed ? 100 * dernier[I.risk_cumulative_max] / V.risk_routed : null,
          flux: V.flow_routed ? 100 * dernier[I.flow_cumulative_min] / V.flow_routed : null};
}
function classesCas(D, st) {                   // cas confirmés récents des zones de la sélection, en classes (quintiles des zones touchées)
  var val = {}, ids = zoneIds(D, {province: st.province, zone: ""});
  if (D.risk && D.population) risZones(D)._liste.forEach(function (z) { if (ids.has(z.id)) val[z.id] = z.cases_recent; });
  var pos = Object.keys(val).map(function (k) { return val[k]; }).filter(function (v) { return v > 0; }).sort(d3.ascending);
  var seuils = pos.length >= 5 ? Array.from(new Set([0.2, 0.4, 0.6, 0.8].map(function (q) { return d3.quantileSorted(pos, q); }))) : [];
  var teinte = function (c) { return seuils.length ? ROUGES[Math.round(c * 4 / seuils.length)] : ROUGES[2]; };
  var libelles = seuils.length ? ["≤ " + nf(seuils[0])].concat(seuils.slice(1).map(function (t, i) { return nf(seuils[i]) + " – " + nf(t); }), ["> " + nf(seuils[seuils.length - 1])]) : (pos.length ? ["au moins 1 cas"] : []);
  return {val: val, ids: ids, seuils: seuils, teinte: teinte, libelles: libelles, classe: function (v) { var c = 0; for (var i = 0; i < seuils.length; i++) if (v > seuils[i]) c = i + 1; return c; }};
}
function fluxCouche(D, st) {                   // tronçons chargés de la sélection et leurs classes, une fois la carte d'ensemble des flux lue
  var XF = root.EMIP_FLUX;
  if (!XF) return null;
  var ip = st.province ? XF.provinces.indexOf(st.province) : -1, E = fluxEnsemble(XF), choisis = ip < 0 ? E : E.filter(function (e) { return e.p === ip; });
  return {E: E, choisis: choisis, ip: ip, cf: classesFlux(d3.max(choisis, function (e) { return e.F; }) || 0)};
}
function risPlacer(D, st) {
  var c = epiContexte(D, st);
  if (!c) return note("Analyse non calculée : lancer python -m src.epidemiology.risk_index, puis python -m src.surveillance.risk_siting et python -m src.monitoring.dashboard_export. Aucun emplacement n'est affiché avant ce calcul.");
  var S = c.S, I = c.I, nb = c.nb, Zn = S.zones || {}, m = c.palier, actives = couches(st), cc = classesCas(D, st), ou = st.zone || st.province, fenetre = risFenetre({recent_weeks: (S.window || {}).recent_weeks});
  var existants = D.checkpoints && D.checkpoints.registry ? pcSymboles(pcRegistre(D, {province: st.province, zone: ""})) : [], F = fluxCouche(D, st), flux = fluxCalcules(D) ? D.network.flows.overview : null;
  var pct = function (v) { return v == null ? null : nf(v, 1) + " %"; };
  var h = kpis([
    {l: "Flux à risque capté par " + nf(nb) + " points, au moins", v: pct(c.risque), d: "flux pesé par les cas récents de la zone de départ ; au plus " + pct(c.risqueMax), k: "#8a2f14"},
    {l: "Flux total capté par ces " + nf(nb) + " points", v: pct(c.flux), vide: "Non calculé", d: "part du flux porté sur le réseau, tous départs confondus"},
    {l: "Flux à risque capté par les points du mouvement seul", v: m ? pct(100 * m.movement_based.share_of_risk_min) : null, vide: "Non calculé pour ce nombre de points",
      d: m ? "avec les " + nf(nb) + " points choisis d'après le mouvement seul (flux total : " + pct(100 * m.movement_based.share_of_flow_min) + ")" : "", k: "#5b6675"},
    {l: "Zones avec cas confirmés récents", v: nf(Zn.with_recent_cases), d: fenetre, k: "#b8301f"},
    {l: "Flux à risque venant de zones à population à vérifier", v: Zn.share_of_risk_from_flagged_population == null ? null : pct(100 * Zn.share_of_risk_from_flagged_population), vide: "Non calculé",
      d: "leurs cas par habitant sont incertains", k: "#5b6675"},
    {l: ou ? "Points proposés dans la sélection" : "Points proposés", v: nf(c.ici.length), d: ou ? "parmi les " + nf(nb) + " premiers" : nf(c.n) + " emplacements classés au total"}
  ]);
  var carteH = '<div class="vm-od"><div><div class="vm-kpi-l" style="margin-bottom:5px">Nombre de points</div>' + choix("pcNb", String(nb), c.choixNb.map(function (k) { return [String(k), nf(k)]; })) + "</div>"
    + '<div><div class="vm-kpi-l" style="margin-bottom:5px">Couches de la carte</div><div class="vm-couches">' + COUCHES.map(function (k) {
        return '<label><input type="checkbox" data-couche="' + k[0] + '"' + (actives.indexOf(k[0]) >= 0 ? " checked" : "") + "> " + esc(k[1]) + "</label>"; }).join("") + "</div></div></div>";
  if (!D.geo) carteH += note("Limites des zones de santé non disponibles : la carte ne peut pas être tracée.");
  else {
    carteH += '<canvas id="carte-couches" style="width:100%;height:640px;display:block;background:#fbfcfd;border:1px solid #d9dee6;border-radius:6px" role="img" aria-label="Carte à couches : cas confirmés récents, réseau chargé par le mouvement, points de contrôle existants et proposés"></canvas>';
    if (flux && !F && actives.indexOf("reseau") >= 0) carteH += '<p class="vm-kpi-d" id="flux-attente">Chargement du réseau chargé par le mouvement (' + nf(flux.edges) + " tronçons)…</p>";
    var trait = function (teinte, w) { return '<svg width="22" height="10"><line x1="1" y1="5" x2="21" y2="5" stroke="' + teinte + '" stroke-width="' + w + '" stroke-linecap="round"/></svg>'; };
    var disque = function (teinte) { return '<svg width="16" height="16"><circle cx="8" cy="8" r="7" fill="' + teinte + '" stroke="#fff"/><text x="8" y="11.2" text-anchor="middle" font-size="8.5" font-weight="700" fill="#fff">1</text></svg>'; };
    carteH += '<div class="vm-leg"><span><b>Cas confirmés récents</b></span><span><i style="background:#fff"></i>aucun</span>' + cc.libelles.map(function (t, i) { return '<span><i style="background:' + cc.teinte(i) + '"></i>' + esc(t) + "</span>"; }).join("") + "</div>"
      + '<div class="vm-leg"><span><b>Réseau chargé</b></span>' + (F ? F.cf.libelles.map(function (t, i) { return "<span>" + trait(BLEUS_ROUTE[Math.min(4, i + 5 - F.cf.libelles.length)], EPAISSEURS_FLUX[Math.min(4, i + 5 - F.cf.libelles.length)]) + esc(t) + "</span>"; }).join("")
          : "<span>" + trait(BLEUS_ROUTE[1], 1.4) + trait(BLEUS_ROUTE[4], 4.8) + "trait plus épais et plus foncé : plus de flux</span>") + "</div>"
      + '<div class="vm-leg"><span><b>Points</b></span><span><svg width="12" height="12"><circle cx="6" cy="6" r="4.5" fill="#f2c200" stroke="#1c2330"/></svg> existant, activé</span>'
      + '<span><svg width="12" height="12"><rect x="2" y="2" width="8" height="8" fill="#fff" stroke="#1c2330" stroke-width="1.4"/></svg> existant, non activé</span>'
      + "<span>" + disque("#b8301f") + " proposé : mouvement et épidémiologie (numéro = rang)</span><span>" + disque("#1f4e9e") + " proposé : mouvement seul</span><span>rouge cerclé de bleu : retenu par les deux</span></div>"
      + (existants.length ? '<p class="vm-kpi-d">Cliquer sur un point existant pour voir son équipement (cabane, briefing, kit d\'activation, Starlink, tablette, kit photovoltaïque).</p>' : "");
    carteH += pcFicheSous(D, st);
  }
  h += carte("Où placer les points de contrôle : cas, réseau chargé, points existants et points proposés", carteH);
  h += carte("Emplacements proposés d'après le mouvement et la situation épidémiologique", tableau("ris_emplacements", [["Rang", 1], ["Zone de santé"], ["Aire de santé"], ["Village le plus proche"],
        ["Flux à risque capté, cumul (%)", 1, 1], ["Flux total capté, cumul (%)", 1, 1], ["Flux passant", 1, 0, nfFlux], ["Dont zones à population à vérifier (%)", 1, 0], ["Point « mouvement seul » le plus proche"], ["À (km)", 1, 1],
        ["Point existant le plus proche"], ["À (km)", 1, 1], ["Principales zones de départ du risque"], ["Province"], ["Latitude", 1, 5], ["Longitude", 1, 5]],
      c.ici.map(function (l) { return [l[I.rank], l[I.zs_name], l[I.as_name], l[I.nearest_village], c.V.risk_routed ? 100 * l[I.risk_cumulative_min] / c.V.risk_routed : null, c.V.flow_routed ? 100 * l[I.flow_cumulative_min] / c.V.flow_routed : null,
        l[I.flow_through], l[I.share_from_flagged_population] == null ? null : 100 * l[I.share_from_flagged_population], l[I.nearest_movement_rank] == null ? null : "rang " + l[I.nearest_movement_rank], l[I.nearest_movement_km],
        l[I.nearest_existing_point] ? l[I.nearest_existing_point] + (l[I.nearest_existing_activated] == null ? "" : l[I.nearest_existing_activated] ? " (activé)" : " (non activé)") : null, l[I.nearest_existing_km],
        l[I.main_sources], l[I.province_name], l[I.lat], l[I.lon]]; }), 0, false, true)
    + '<p class="vm-kpi-d">Flux à risque : flux publié multiplié par les cas confirmés récents par habitant de la zone de départ (' + esc(fenetre) + "). C'est un indice pour classer des routes, pas un nombre de cas attendus. "
    + "Les points sont choisis un par un : à chaque pas, le tronçon qui ajoute le plus de flux à risque non encore capté. Emplacements à vérifier sur place (sécurité, accès, personnel).</p>");
  return h;
}
var BLEUS_ROUTE = ["#b7c4dc", "#8aa0c8", "#5c7bb3", "#33589c", "#16346b"];
function boite(e) {                            // emprise d'un tronçon (longitudes et latitudes extrêmes), calculée une fois
  if (!e.bb) { var a = Infinity, b = Infinity, c = -Infinity, d = -Infinity; for (var k = 0; k < e.xy.length; k += 2) { a = Math.min(a, e.xy[k]); c = Math.max(c, e.xy[k]); b = Math.min(b, e.xy[k + 1]); d = Math.max(d, e.xy[k + 1]); } e.bb = [a, b, c, d]; }
  return e.bb;
}
function dansAnneaux(geometrie, lon, lat) {    // le point est-il dans le polygone ? (règle pair-impair, coordonnées planes)
  var dedans = false;
  anneaux(geometrie).forEach(function (r) {
    for (var i = 0, j = r.length - 1; i < r.length; j = i++) if ((r[i][1] > lat) !== (r[j][1] > lat) && lon < (r[j][0] - r[i][0]) * (lat - r[i][1]) / (r[j][1] - r[i][1]) + r[i][0]) dedans = !dedans;
  });
  return dedans;
}
function emprise(f) {                          // emprise d'une zone, calculée une fois
  if (!f._bb) { var a = Infinity, b = Infinity, c = -Infinity, d = -Infinity; anneaux(f.geometry).forEach(function (r) { r.forEach(function (q) { a = Math.min(a, q[0]); c = Math.max(c, q[0]); b = Math.min(b, q[1]); d = Math.max(d, q[1]); }); }); f._bb = [a, b, c, d]; }
  return f._bb;
}
function dessinerCouches(D, st) {              // navigateur seulement : carte à couches de l'onglet Risque
  var toile = root.document && root.document.getElementById("carte-couches"), ctx = epiContexte(D, st);
  if (!toile || !D.geo || !ctx) return;
  var actives = couches(st), on = function (k) { return actives.indexOf(k) >= 0; }, cc = classesCas(D, st), ids = cc.ids, cadreIds = st.zone && ids.has(st.zone) ? new Set([st.zone]) : ids;
  var x0 = Infinity, x1 = -Infinity, y0 = Infinity, y1 = -Infinity;
  D.geo.features.forEach(function (f) { if (cadreIds.has(f.properties.zs_id)) { var q = emprise(f); x0 = Math.min(x0, q[0]); y0 = Math.min(y0, q[1]); x1 = Math.max(x1, q[2]); y1 = Math.max(y1, q[3]); } });
  if (!isFinite(x0)) return;
  var p = cadre(toile, x0, x1, y0, y1), c = p.c, X = p.X, Y = p.Y, cibles = [], fond = !!CARTES.fond, noms = risZones(D)._z;
  D.geo.features.forEach(function (f) {         // zones : couleur des cas quand la couche est cochée
    if (!p.vis(emprise(f))) return;
    var id = f.properties.zs_id, dans = ids.has(id), v = cc.val[id];
    c.beginPath();
    anneaux(f.geometry).forEach(function (r) { r.forEach(function (q, k) { if (k) c.lineTo(X(q[0]), Y(q[1])); else c.moveTo(X(q[0]), Y(q[1])); }); c.closePath(); });
    if (on("cas") && dans) { c.fillStyle = v == null ? GRIS : v > 0 ? cc.teinte(cc.classe(v)) : "#fff"; c.globalAlpha = fond ? (v > 0 ? 0.8 : v == null ? 0.45 : 0.15) : 1; }
    else { c.fillStyle = dans ? "#f6f8fb" : "#eceff3"; c.globalAlpha = p.voile; }
    c.fill("evenodd"); c.globalAlpha = 1;
    c.strokeStyle = dans ? (fond ? LIMITE_FOND : LIMITE) : LIMITE_HORS; c.lineWidth = id === st.zone ? 2.4 : 0.9; c.stroke();
  });
  var F = on("reseau") ? fluxCouche(D, st) : null;
  if (F) {                                      // réseau : épaisseur et teinte selon le flux porté
    var decalage = 5 - F.cf.libelles.length, lots = {};
    F.choisis.forEach(function (e) { if (!p.vis(boite(e))) return; var r = F.cf.classe(e.F); (lots[r] || (lots[r] = [])).push(e); });
    Object.keys(lots).map(Number).sort(function (a, b) { return a - b; }).forEach(function (r) {
      c.strokeStyle = BLEUS_ROUTE[Math.max(0, Math.min(4, r + decalage))]; c.lineWidth = EPAISSEURS_FLUX[Math.max(0, Math.min(4, r + decalage))] * (p.k > 3 ? 1.25 : 0.85); c.beginPath();
      lots[r].forEach(function (e) { c.moveTo(X(e.xy[0]), Y(e.xy[1])); for (var k = 2; k < e.xy.length; k += 2) c.lineTo(X(e.xy[k]), Y(e.xy[k + 1])); });
      c.stroke();
    });
  }
  if (ids.size <= 45 || p.k >= 4) {            // noms des zones : une province, ou une vue rapprochée
    c.font = "11px 'Segoe UI', system-ui, Arial"; c.fillStyle = "#3b4656"; c.textAlign = "center"; c.lineWidth = 3; c.strokeStyle = "rgba(255,255,255,.85)";
    var poses = [];
    D.geo.features.forEach(function (f) {
      var a = f.properties.anchor;
      if (!ids.has(f.properties.zs_id) || !a) return;
      var x = X(a[0]), y = Y(a[1]), w = c.measureText(f.properties.zs_name).width / 2 + 3;
      if (x < -40 || x > p.L + 40 || y < -10 || y > p.H + 10 || poses.some(function (q) { return Math.abs(q[0] - x) < q[2] + w && Math.abs(q[1] - y) < 13; })) return;
      poses.push([x, y, w]); c.strokeText(f.properties.zs_name, x, y); c.fillText(f.properties.zs_name, x, y);
    });
  }
  if (on("existants") && D.checkpoints && D.checkpoints.registry) pcRegistre(D, {province: st.province, zone: ""}).filter(pcLocalise).forEach(function (q) {
    var x = X(q.lon), y = Y(q.lat);
    if (x < -8 || x > p.L + 8 || y < -8 || y > p.H + 8) return;
    c.lineWidth = 1.2; c.strokeStyle = "#1c2330"; c.fillStyle = q.st == null ? "#c9ced6" : q.st ? "#f2c200" : "#fff"; c.beginPath();
    if (q.st === true) c.arc(x, y, 4.6, 0, 2 * Math.PI); else c.rect(x - 4, y - 4, 8, 8);
    c.fill(); c.stroke();
    if (st.pcPoint && pcId(q) === st.pcPoint) { c.beginPath(); c.arc(x, y, 10.5, 0, 2 * Math.PI); c.lineWidth = 4.4; c.strokeStyle = "#9a6a12"; c.stroke(); c.beginPath(); c.arc(x, y, 10.5, 0, 2 * Math.PI); c.lineWidth = 2.4; c.strokeStyle = "#f6c544"; c.stroke(); }      // point dont la fiche est ouverte
    cibles.push({x: x, y: y, r: 7, clic: ["pcPoint", pcId(q)],
      t: "Point existant : " + (q.n || "point non nommé") + " (" + (q.zn || "zone non renseignée") + ") — " + (q.st == null ? "statut non renseigné" : q.st ? "activé" : "non activé") + " — " + pcQualite(q).titre.toLowerCase() + " — cliquer pour voir l'équipement"});
  });
  var repere = function (lon, lat, n, teinte, texte) {
    var x = X(lon), y = Y(lat), t = String(n), r = t.length > 2 ? 10.5 : 8.5;
    if (x < -12 || x > p.L + 12 || y < -12 || y > p.H + 12) return;
    c.beginPath(); c.arc(x, y, r, 0, 2 * Math.PI); c.fillStyle = teinte; c.fill(); c.lineWidth = 1.6; c.strokeStyle = "#fff"; c.stroke();
    c.font = "700 " + (t.length > 2 ? 8.5 : 9.5) + "px 'Segoe UI', system-ui, Arial"; c.textAlign = "center"; c.fillStyle = "#fff"; c.fillText(t, x, y + 3.4);
    cibles.push({x: x, y: y, r: r + 2, t: texte});
  };
  var dansProv = function (prov) { return !st.province || prov === st.province; };
  if (on("mouvement") && D.siting && D.siting.sites) {
    var J = {}; D.siting.columns.forEach(function (k, i) { J[k] = i; });
    D.siting.sites.slice(0, ctx.nb).filter(function (l) { return dansProv(l[J.province_name]); }).reverse().forEach(function (l) {
      repere(l[J.lon], l[J.lat], l[J.rank], "#1f4e9e", "Proposé d'après le mouvement seul, rang " + l[J.rank] + " — " + (l[J.zs_name] || l[J.province_name]) + (l[J.as_name] ? ", aire " + l[J.as_name] : "") + " — flux passant : " + nfFlux(l[J.flow_through])); });
  }
  if (on("epi")) {
    var I = ctx.I;
    ctx.retenus.filter(function (l) { return dansProv(l[I.province_name]); }).reverse().forEach(function (l) {
      var rm = l[I.movement_rank], aussi = on("mouvement") && rm != null && rm <= ctx.nb;      // même tronçon retenu par les deux classements
      repere(l[I.lon], l[I.lat], l[I.rank], "#b8301f", "Proposé d'après le mouvement et l'épidémiologie, rang " + l[I.rank] + " — " + (l[I.zs_name] || l[I.province_name]) + (l[I.as_name] ? ", aire " + l[I.as_name] : "")
        + " — flux passant : " + nfFlux(l[I.flow_through]) + " — départs à risque : " + (l[I.main_sources] || "non renseigné") + (aussi ? " — retenu aussi d'après le mouvement seul (rang " + rm + ")" : ""));
      if (aussi) { var xa = X(l[I.lon]), ya = Y(l[I.lat]);
        if (xa >= -12 && xa <= p.L + 12 && ya >= -12 && ya <= p.H + 12) { c.beginPath(); c.arc(xa, ya, (String(l[I.rank]).length > 2 ? 10.5 : 8.5) + 3.2, 0, 2 * Math.PI); c.lineWidth = 2.6; c.strokeStyle = "#1f4e9e"; c.stroke(); } } });
  }
  var sous = function (x, y) {                  // point tracé sous le pointeur : le plus proche de ceux qui le couvrent
    var mieux = null, d2 = Infinity;
    cibles.forEach(function (q) { var d = (q.x - x) * (q.x - x) + (q.y - y) * (q.y - y); if (d <= q.r * q.r && d < d2) { d2 = d; mieux = q; } });
    return mieux;
  };
  toile._clic = function (x, y) { var q = sous(x, y); return q && q.clic ? q.clic : null; };      // point existant sous le pointeur : [clé d'état, valeur], sinon null
  toile._survol = function (x, y) {             // texte à afficher sous le pointeur : le point le plus proche, sinon la zone
    var mieux = sous(x, y);
    if (mieux) return mieux.t;
    var ll = p.inverse(x, y), zone = null;
    D.geo.features.some(function (f) { var q = emprise(f); if (ll[0] < q[0] || ll[0] > q[2] || ll[1] < q[1] || ll[1] > q[3] || !dansAnneaux(f.geometry, ll[0], ll[1])) return false; zone = f; return true; });
    if (!zone) return null;
    var z = noms[zone.properties.zs_id];
    return zone.properties.zs_name + " (" + zone.properties.province_name + ")" + (z && z.cases_recent != null ? " — " + nf(z.cases_recent) + " cas confirmés récents" : "");
  };
}

var RIS_DIMS = {
  combine: {cle: "combine", titre: "Indice combiné", champ: "risk_index", note: "risk_index", haut: "high_combined", libelle: "Indice combiné (0 à 100)", dec: 1,
    quoi: "moyenne pondérée des trois notes (locale, importation, diffusion), de 0 à 100"},
  local: {cle: "local", titre: "Risque local", champ: "incidence_per_100k", note: "score_local", haut: "high_local", libelle: "Cas confirmés récents pour 100 000 habitants", dec: 1,
    quoi: "cas confirmés de la fenêtre récente rapportés à la population de la zone"},
  importation: {cle: "importation", titre: "Pression d'importation", champ: "importation_pressure", note: "score_importation", haut: "high_importation", libelle: "Pression d'importation (indice)", dec: 2,
    quoi: "somme, sur les zones de départ, du flux publié vers la zone multiplié par les cas récents par habitant de la zone de départ"},
  diffusion: {cle: "diffusion", titre: "Potentiel de diffusion", champ: "outflow", note: "score_diffusion", haut: "high_diffusion", libelle: "Flux sortants publiés", dec: 0,
    quoi: "flux publiés qui sortent de la zone vers les autres zones suivies"}
};
var RIS_BLOCS = [["classement", "Classement (graphique)"], ["zones", "Tableau par zone de santé"], ["investiguer", "Zones à investiguer ou à renforcer"], ["origines", "Origines de la pression d'importation"],
  ["sensibilite", "Sensibilité aux poids de l'indice combiné"], ["evolution", "Évolution dans le temps"], ["aires", "Aires de santé (risque local)"], ["methode", "Méthode et limites"]];
/* onglet Risque : situation locale, pression d'importation, potentiel de diffusion, indice combiné */
function ordinal(r) { return r === 1 ? "1er" : nf(r) + "e"; }
function risZones(D) {                          // lignes de D.risk.zones lues une fois : objets par zone, rangs par dimension, destinations de chaque zone d'origine
  var R = D.risk;
  if (R._z) return R;
  var noms = {};
  D.population.zones.forEach(function (z) { noms[z[0]] = z; });
  R._z = {};
  R._liste = R.zones.map(function (l) {
    var o = {};
    R.columns.forEach(function (c, i) { o[c] = l[i]; });
    o.id = o.zs_id; o.nom = noms[o.id] ? noms[o.id][1] : o.id; o.prov = noms[o.id] ? noms[o.id][2] : null; o.pop = noms[o.id] ? noms[o.id][3] : null;
    R._z[o.id] = o;
    return o;
  });
  R._rang = {}; R._n = {};
  Object.keys(RIS_DIMS).forEach(function (k) {   // rang de chaque zone pour la dimension (1 = la plus haute), parmi les zones qui ont une valeur ; ex æquo au même rang
    var champ = RIS_DIMS[k].champ, connues = R._liste.filter(function (z) { return z[champ] != null; }).sort(function (a, b) { return b[champ] - a[champ]; }), rangs = {};
    connues.forEach(function (z, i) { rangs[z.id] = i && connues[i - 1][champ] === z[champ] ? rangs[connues[i - 1].id] : i + 1; });
    R._rang[k] = rangs; R._n[k] = connues.length;
  });
  R._dest = {};
  Object.keys(R.origins || {}).forEach(function (d) { R.origins[d].forEach(function (o) { (R._dest[o[0]] = R._dest[o[0]] || []).push([d, o[1], o[3]]); }); });
  return R;
}
function risCategories(z) {                     // groupes du cahier des charges (module 6.4) : des classements, pas des probabilités
  var c = [];
  if (z.high_combined) c.push("combiné élevé");
  if (z.high_local) c.push("local élevé");
  if (z.high_importation) c.push("importation élevée");
  if (z.high_diffusion) c.push("diffusion élevée");
  if (z.strengthen_surveillance) c.push("surveillance à renforcer");
  return c;
}
function risFenetre(R) {                        // « du 16 novembre au 13 décembre 2026 » : du lundi de la première semaine au dimanche de la dernière
  var s = R.recent_weeks || [];
  if (!s.length) return "";
  var fin = d3.timeDay.offset(jour(s[s.length - 1]), 6), debut = jour(s[0]);
  return "du " + debut.getDate() + " " + MOIS[debut.getMonth()] + " au " + fin.getDate() + " " + MOIS[fin.getMonth()] + " " + fin.getFullYear();
}
function risque(D, st) {
  var R = D.risk;
  if (!R || !D.population) return nonCalcule(D, ["Risque local", "Pression d'importation", "Potentiel de diffusion", "Indice combiné", "Surveillance à renforcer"], ["3", "5", "6"],
    "<b>Indices de risque non calculés (étape 6).</b> Ils se calculent à partir des cas par zone (étape 5), de la population et des flux observés (étape 3) : lancer <code>python -m src.epidemiology.risk_index</code>, "
    + "puis <code>python -m src.monitoring.dashboard_export</code>. Aucune valeur n'est affichée avant ce calcul.");
  st = st || {};
  risZones(D);
  var vueR = st.risVue === "placer" ? "placer" : "indices", sousBoutons = "<div>" + choix("risVue", vueR, RIS_VUES) + "</div>";
  if (vueR === "placer") return sousBoutons + risPlacer(D, st);
  var Z = R._z, T = R.totals || {}, fen = R.window_weeks, combineCalcule = !!R.weights;
  var dims = ["combine", "local", "importation", "diffusion"].filter(function (k) { return k !== "combine" || combineCalcule; });
  var dim = RIS_DIMS[dims.indexOf(st.risMesure) >= 0 ? st.risMesure : dims[0]], fmtD = function (v) { return nf(v, dim.dec); };
  var idsP = zoneIds(D, {province: st.province, zone: ""}), selP = R._liste.filter(function (z) { return idsP.has(z.id); });       // la province choisie, ou les provinces suivies
  var zone = st.zone && Z[st.zone] ? Z[st.zone] : null, portee = st.province ? "de la province (" + st.province + ")" : "des " + (D.meta.provinces || []).length + " provinces";
  var compte = function (f) { return selP.filter(f).length; }, cas = somme(selP, function (z) { return z.cases_recent; }), avant = somme(selP, function (z) { return z.cases_previous; });
  var poidsTexte = combineCalcule ? "local " + nf(R.weights.local, 2) + ", importation " + nf(R.weights.importation, 2) + ", diffusion " + nf(R.weights.diffusion, 2) : "";
  var h = sousBoutons + kpis([
    {l: "Cas confirmés, " + fen + " dernières semaines", v: nf(cas), d: risFenetre(R) + " ; " + nf(avant) + " sur les " + fen + " semaines précédentes", k: "#b8301f"},
    {l: "Zones avec cas récents", v: nf(compte(function (z) { return z.cases_recent > 0; })), d: nf(compte(function (z) { return z.trend === "hausse"; })) + " en hausse, " + nf(compte(function (z) { return z.trend === "reprise"; })) + " reprise(s), "
      + nf(compte(function (z) { return z.trend === "nouveau foyer"; })) + " nouveau(x) foyer(s) ; sur " + nf(selP.length) + " zones", k: "#b8301f"},
    {l: "Risque local élevé", v: nf(compte(function (z) { return z.high_local; })), d: "zones " + portee, k: "#8a2f14"},
    {l: "Importation élevée", v: nf(compte(function (z) { return z.high_importation; })), d: "zones les plus exposées aux zones touchées", k: "#8a2f14"},
    {l: "Diffusion élevée", v: nf(compte(function (z) { return z.high_diffusion; })), d: "zones qui envoient le plus de personnes", k: "#8a2f14"},
    {l: "Indice combiné élevé", v: combineCalcule ? nf(compte(function (z) { return z.high_combined; })) : null, vide: "Non calculé : poids à fixer",
      d: combineCalcule ? (R.weights_status === "par_defaut_a_confirmer" ? "poids par défaut, à confirmer" : "poids de config/model_parameters.yaml") : "config/model_parameters.yaml, risk_index.weights", k: "#8a2f14"},
    {l: "Surveillance à renforcer", v: nf(compte(function (z) { return z.strengthen_surveillance; })), d: "importation élevée, aucun cas confirmé récent", k: "#1f4e9e"},
    {l: "Zones sans indice de mobilité", v: nf(compte(function (z) { return z.missing_reason; })), d: "absentes de la matrice ou sans flux publié : valeur manquante, pas zéro", k: "#5b6675"}
  ]);
  var partHaute = R.high_class_share != null ? nf(100 * R.high_class_share) + " %" : "cinquième";
  h += "<div>" + choix("risMesure", dim.cle, dims.map(function (k) { return [k, RIS_DIMS[k].titre]; })) + "</div>";

  // ---- carte de la dimension choisie et, à côté, les chiffres de l'entité affichée
  var valeurs = {}, tout = zoneIds(D, {province: "", zone: ""}), corpsCarte, legende = "";
  var nomZ = function (id) { return Z[id] ? Z[id].nom : id; }, provZ = function (id) { return Z[id] ? Z[id].prov : null; };
  if (zone) {
    tout.forEach(function (id) { valeurs[id] = Z[id] ? Z[id][dim.champ] : null; });
    var liens = [], arrivees = dim.cle !== "diffusion", partenaires;
    if (arrivees) {
      partenaires = (R.origins[zone.id] || []).slice().sort(function (a, b) { return b[3] - a[3]; });
      var totalA = somme(partenaires, function (o) { return o[3]; }) || 1;
      liens = partenaires.map(function (o) { return {a: o[0], b: zone.id, v: o[3], c: "#7a1410", t: nomZ(o[0]) + " → " + zone.nom + " : flux publié " + nf(o[1]) + ", " + nf(o[2]) + " cas récents à l'origine ; "
        + nf(100 * o[3] / totalA, 1) + " % de la pression d'importation"}; });
      legende = liens.length ? nf(liens.length) + (liens.length > 1 ? " zones d'origine touchées" : " zone d'origine touchée")
        + " : la flèche pointe vers la zone choisie, son épaisseur suit la part de la pression d'importation qui vient de cette origine." : "";
    } else {
      partenaires = (R._dest[zone.id] || []).slice().sort(function (a, b) { return b[2] - a[2]; });
      liens = partenaires.map(function (o) { return {a: zone.id, b: o[0], v: o[2], c: "#143a7b", t: zone.nom + " → " + nomZ(o[0]) + " : flux publié " + nf(o[1])}; });
      legende = liens.length ? nf(liens.length) + (liens.length > 1 ? " zones de destination" : " zone de destination") + " : la flèche part de la zone choisie, son épaisseur suit le flux publié vers la destination." : "";
    }
    var cadre = new Set([zone.id]);
    liens.forEach(function (l) { cadre.add(l.a); cadre.add(l.b); });
    if (cadre.size === 1) zoneIds(D, {province: zone.prov, zone: ""}).forEach(function (id) { cadre.add(id); });          // aucun lien à tracer : la vue se règle sur la province de la zone
    corpsCarte = carteZones(D, {ids: tout, valeurs: valeurs, libelle: dim.libelle, fmt: fmtD, palette: ROUGES, largeur: 760, hauteur: 540, cadre: cadre, accent: zone.id, accentOr: true, liens: liens, arcs: true,
        legendeLiens: legende, noms: [zone.id].concat(partenaires.slice(0, 10).map(function (o) { return o[0]; })),
        noeuds: {ids: new Set([zone.id].concat(liens.map(function (l) { return arrivees ? l.a : l.b; }))),
          titre: function (id) { return nomZ(id) + (valeurs[id] == null ? "" : " — " + dim.libelle + " : " + fmtD(valeurs[id])); }}})
      + '<p class="vm-kpi-d">' + esc("Dégradé : " + dim.titre.toLowerCase() + " de chaque zone (" + dim.quoi + "). "
        + (liens.length ? "" : arrivees ? (zone.missing_reason ? "Aucune flèche : " + zone.missing_reason + ". " : "Aucune flèche : aucune zone touchée n'a de flux publié vers " + zone.nom + ". ")
          : (zone.cases_recent > 0 ? "Aucune flèche : aucun flux publié ne sort de " + zone.nom + " vers une zone suivie. " : "Aucune flèche : " + zone.nom + " n'a pas de cas confirmé sur la fenêtre, elle n'exerce donc aucune pression sur d'autres zones ; ses flux sortants se lisent dans l'onglet Mobilité. "))
        + (dim.cle === "local" ? "" : "Zone grisée : valeur manquante (zone absente de la matrice de mobilité ou sans flux publié), jamais remplacée par zéro.")) + "</p>";
  } else {
    idsP.forEach(function (id) { valeurs[id] = Z[id] ? Z[id][dim.champ] : null; });
    var ancres = {};
    if (D.geo) D.geo.features.forEach(function (f) { if (f.properties.anchor) ancres[f.properties.zs_id] = f.properties.anchor; });
    var reperes = selP.filter(function (z) { return z.strengthen_surveillance && ancres[z.id]; }).map(function (z) {
      return {lon: ancres[z.id][0], lat: ancres[z.id][1], n: "!", c: "#1f4e9e", titre: z.nom + " — surveillance à renforcer : pression d'importation élevée, aucun cas confirmé sur la fenêtre"}; });
    var premiers = selP.filter(function (z) { return z[dim.champ] > 0; }).sort(function (a, b) { return b[dim.champ] - a[dim.champ]; }).slice(0, 12).map(function (z) { return z.id; });
    corpsCarte = carteZones(D, {ids: idsP, valeurs: valeurs, libelle: dim.libelle, fmt: fmtD, palette: ROUGES, largeur: 760, hauteur: 540, noms: premiers, reperes: reperes,
        legendeReperes: "surveillance à renforcer (exposée, sans cas confirmé récent)", couleurReperes: "#1f4e9e"})
      + '<p class="vm-kpi-d">' + esc(dim.titre + " : " + dim.quoi + ". Les noms écrits sont ceux des zones les plus hautes. Zone blanche : valeur nulle"
        + (dim.cle === "local" ? "" : " ; zone grisée : valeur manquante (zone absente de la matrice de mobilité ou sans flux publié), jamais remplacée par zéro")
        + ". Choisir une zone de santé pour voir d'où vient sa pression d'importation.") + "</p>";
  }
  var entite = zone ? "Zone de santé de " + zone.nom : st.province ? "Province : " + st.province : "Les " + (D.meta.provinces || []).length + " provinces suivies", lignes;
  if (zone) {
    var rangTexte = function (k) {
      var r = R._rang[k][zone.id];
      return r ? ordinal(r) + " rang sur " + nf(R._n[k]) + " zones" : "";
    };
    var parDim = {
      combine: ["Indice combiné", zone.risk_index == null ? null : nf(zone.risk_index, 1) + " sur 100",
        zone.risk_index == null ? "" : rangTexte("combine") + (zone.rank_best != null ? " ; du " + ordinal(zone.rank_best) + " au " + ordinal(zone.rank_worst) + " rang selon les poids" : ""), combineCalcule ? "Non disponible" : "Non calculé"],
      local: ["Incidence récente", zone.incidence_per_100k == null ? null : nf(zone.incidence_per_100k, 1) + " pour 100 000", zone.incidence_per_100k == null ? "" : "note " + nf(zone.score_local, 0) + " sur 100 ; " + rangTexte("local")],
      importation: ["Pression d'importation", zone.importation_pressure == null ? null : nf(zone.importation_pressure, 2),
        zone.importation_pressure == null ? "" : "note " + nf(zone.score_importation, 0) + " sur 100 ; " + rangTexte("importation") + " ; " + nf((R.origins[zone.id] || []).length) + " zone(s) d'origine touchée(s)"],
      diffusion: ["Flux sortants publiés", zone.outflow == null ? null : nf(zone.outflow),
        zone.outflow == null ? "" : "note " + nf(zone.score_diffusion, 0) + " sur 100 ; " + rangTexte("diffusion") + " ; " + nf(zone.destinations) + " destination(s), " + nf(zone.effective_destinations, 1) + " effective(s)"]
    };
    var categories = risCategories(zone);
    lignes = [parDim[dim.cle]].concat(["combine", "local", "importation", "diffusion"].filter(function (k) { return k !== dim.cle && (k !== "combine" || combineCalcule); }).map(function (k) { return parDim[k]; }), [
      ["Cas confirmés (" + fen + " sem.)", nf(zone.cases_recent), nf(zone.cases_previous) + " sur les " + fen + " semaines précédentes — " + zone.trend],
      ["Alertes notifiées (" + fen + " sem.)", nf(zone.alerts_recent), zone.alerts_recent === 0 ? "zone silencieuse : aucune alerte sur la fenêtre" : ""],
      ["Population", zone.pop == null ? null : nf(zone.pop), zone.population_flag ? "à vérifier (contrôle de vraisemblance)" : ""],
      ["Points de contrôle activés", zone.activated_control_points == null ? null : nf(zone.activated_control_points), zone.activated_control_points == null ? "" : "au registre, dans la zone", "Registre non importé"],
      ["Classement", categories.length ? categories.join(" ; ") : "aucun groupe « élevé »", zone.missing_reason ? "Mobilité : " + zone.missing_reason : ""]]);
  } else {
    var pop = somme(selP.filter(function (z) { return z.pop != null; }), function (z) { return z.pop; }), tete = selP.filter(function (z) { return z[dim.champ] != null; }).sort(function (a, b) { return b[dim.champ] - a[dim.champ]; })[0];
    lignes = [
      ["Cas confirmés (" + fen + " sem.)", nf(cas), avant > 0 ? (cas >= avant ? "+" : "−") + nf(100 * Math.abs(cas - avant) / avant, 0) + " % par rapport aux " + fen + " semaines précédentes (" + nf(avant) + ")" : "aucun cas sur les " + fen + " semaines précédentes"],
      ["Incidence récente", pop > 0 ? nf(1e5 * cas / pop, 1) + " pour 100 000" : null, "cas récents rapportés à la population de la sélection"],
      ["Alertes notifiées (" + fen + " sem.)", nf(somme(selP, function (z) { return z.alerts_recent; })), nf(compte(function (z) { return z.alerts_recent === 0; })) + " zone(s) silencieuse(s), sans alerte"],
      ["Zones en hausse", nf(compte(function (z) { return z.trend === "hausse"; })), nf(compte(function (z) { return z.trend === "baisse"; })) + " en baisse, " + nf(compte(function (z) { return z.trend === "stable"; })) + " stable(s)"],
      ["Reprises", nf(compte(function (z) { return z.trend === "reprise"; })), "cas récents après " + fen + " semaines sans cas, dans une zone déjà touchée"],
      ["Nouveaux foyers", nf(compte(function (z) { return z.trend === "nouveau foyer"; })), "premiers cas confirmés de la zone dans le fichier"],
      ["Zones sans cas récent", nf(compte(function (z) { return !(z.cases_recent > 0); })), nf(compte(function (z) { return z.trend === "plus de cas"; })) + " n'ont plus de cas après en avoir eu"],
      ["Zone la plus haute", tete ? tete.nom : null, tete ? dim.titre + " : " + fmtD(tete[dim.champ]) : "", "Aucune valeur"],
      ["Zones à population à vérifier", nf(compte(function (z) { return z.population_flag; })), "incidence à lire avec prudence"]];
  }
  h += '<div class="vm-grid32">' + carte("Carte — " + dim.titre.toLowerCase() + (zone ? " autour de " + zone.nom : st.province ? " — " + st.province : ""), corpsCarte) + chiffresEntite("Chiffres — " + entite, lignes) + "</div>";

  // ---- un seul bloc de détail à la fois
  var quoi = RIS_BLOCS.some(function (b) { return b[0] === st.risBloc; }) ? st.risBloc : "classement";
  h += '<div class="vm-od">' + selecteur("risBloc", "Détail à afficher", quoi, RIS_BLOCS) + "</div>";
  var cent = function (v) { return v == null ? null : 100 * v; }, texteCat = function (z) { return risCategories(z).join(" ; ") || null; };
  if (quoi === "classement") {
    var barres = selP.filter(function (z) { return z[dim.champ] > 0; }).sort(function (a, b) { return b[dim.champ] - a[dim.champ]; }).slice(0, 15).map(function (z) { return {k: z.nom, v: z[dim.champ]}; });
    var notes = selP.filter(function (z) { return z.risk_index != null; }).sort(function (a, b) { return b.risk_index - a.risk_index; }).slice(0, 15);
    h += '<div class="vm-grid2">' + carte("Classement : " + dim.titre.toLowerCase(), barresH(barres, {titre: "Quinze premières zones " + portee, fmt: fmtD, couleur: "#b8301f"}))
      + carte("Les trois notes des zones en tête de l'indice combiné", notes.length ? barresEmpilees(notes.map(function (z) { return {k: z.nom, v: [z.score_local, z.score_importation, z.score_diffusion]}; }),
            [["Note locale", "#b8301f"], ["Note d'importation", "#e08a3c"], ["Note de diffusion", "#1f4e9e"]], {titre: "Notes de 0 à 100, empilées (sans pondération)"})
          + '<p class="vm-kpi-d">Lecture : une barre longue et équilibrée désigne une zone haute sur les trois dimensions ; une barre dominée par une couleur, une zone haute sur une seule.</p>'
        : note(combineCalcule ? "Aucune zone classée dans la sélection." : "Indice combiné non calculé : ses poids ne sont pas fixés.")) + "</div>";
  } else if (quoi === "zones") {
    var tri = selP.slice().sort(decroissant(function (z) { return z[dim.note]; }));
    h += carte("Indices de risque par zone de santé", tableau("risque_zones", [["Province"], ["Zone de santé"], ["Indice combiné", 1, 1], ["Rang", 1], ["Cas (" + fen + " sem.)", 1], ["Cas (" + fen + " sem. préc.)", 1], ["Tendance"], ["Incidence pour 100 000", 1, 1], ["Note locale", 1, 0],
        ["Pression d'importation", 1, 2], ["Note importation", 1, 0], ["Flux sortants", 1], ["Note diffusion", 1, 0], ["Groupes"], ["Population"], ["Mobilité"]],
      tri.map(function (z) { return [z.prov, z.nom, z.risk_index, z.risk_rank, z.cases_recent, z.cases_previous, z.trend, z.incidence_per_100k, z.score_local, z.importation_pressure, z.score_importation, z.outflow, z.score_diffusion,
        texteCat(z), z.population_flag ? "à vérifier" : null, z.missing_reason]; }), 0, false, true)
      + '<p class="vm-kpi-d">Tri selon la dimension choisie. Notes : 0 pour une valeur nulle, sinon rang parmi les zones à valeur positive, ramené entre 0 et 100. Rang : rang de l\'indice combiné parmi les ' + nf(T.zones_ranked)
      + " zones classées des provinces suivies. Un tiret est une valeur manquante, pas un zéro.</p>");
  } else if (quoi === "investiguer") {
    var aRenforcer = selP.filter(function (z) { return z.strengthen_surveillance; }).sort(function (a, b) { return b.importation_pressure - a.importation_pressure; });
    var principales = function (z) { return (R.origins[z.id] || []).slice().sort(function (a, b) { return b[3] - a[3]; }).slice(0, 3).map(function (o) { return nomZ(o[0]); }).join(", ") || null; };
    h += carte("Surveillance à renforcer : zones exposées, sans cas confirmé récent", (aRenforcer.length ? tableau("risque_renforcer", [["Province"], ["Zone de santé"], ["Pression d'importation", 1, 2], ["Note importation", 1, 0],
          ["Flux reçu de zones touchées", 1], ["Alertes (" + fen + " sem.)", 1], ["Points de contrôle activés", 1], ["Principales origines"]],
        aRenforcer.map(function (z) { return [z.prov, z.nom, z.importation_pressure, z.score_importation, z.inflow_from_affected_zones, z.alerts_recent, z.activated_control_points, principales(z)]; }), 0, true)
        : note("Aucune zone de la sélection n'est dans ce groupe."))
      + '<p class="vm-kpi-d">Zones du groupe « importation élevée » sans cas confirmé sur la fenêtre : elles reçoivent des flux de zones touchées. Une zone sans alerte peut être une zone sans surveillance plutôt qu\'une zone sans cas.</p>');
    if (selP.some(function (z) { return z.activated_control_points != null; })) {          // registre des points importé : zones hautes sans point activé
      var sansPoint = selP.filter(function (z) { return z.activated_control_points === 0 && risCategories(z).length; }).sort(decroissant(function (z) { return z[dim.note]; }));
      h += carte("Zones classées « élevé » sans point de contrôle activé au registre", (sansPoint.length ? tableau("risque_sans_point", [["Province"], ["Zone de santé"], ["Indice combiné", 1, 1], ["Rang", 1], ["Cas (" + fen + " sem.)", 1],
            ["Pression d'importation", 1, 2], ["Flux sortants", 1], ["Groupes"]],
          sansPoint.map(function (z) { return [z.prov, z.nom, z.risk_index, z.risk_rank, z.cases_recent, z.importation_pressure, z.outflow, texteCat(z)]; }), 60)
          : note("Toutes les zones classées « élevé » de la sélection ont au moins un point de contrôle activé au registre."))
        + '<p class="vm-kpi-d">Points du registre rattachés à la zone qu\'ils déclarent ; un point dont la zone n\'est pas reconnue dans le référentiel n\'est compté nulle part. '
        + "Ce tableau croise deux classements ; il ne dit pas où placer un point : voir « Emplacements proposés » dans l'onglet Points de contrôle.</p>");
    }
    var ordreT = {"nouveau foyer": 0, "reprise": 1, "hausse": 2}, foyers = selP.filter(function (z) { return z.trend in ordreT; }).sort(function (a, b) { return ordreT[a.trend] - ordreT[b.trend] || b.cases_recent - a.cases_recent; });
    h += carte("Nouveaux foyers, reprises et zones en hausse", (foyers.length ? tableau("risque_foyers", [["Province"], ["Zone de santé"], ["Tendance"], ["Cas (" + fen + " sem.)", 1], ["Cas (" + fen + " sem. préc.)", 1], ["Cas plus anciens", 1],
          ["Incidence pour 100 000", 1, 1], ["Flux sortants", 1], ["Groupes"]],
        foyers.map(function (z) { return [z.prov, z.nom, z.trend, z.cases_recent, z.cases_previous, z.cases_earlier, z.incidence_per_100k, z.outflow, texteCat(z)]; }), 60)
        : note("Aucune zone de la sélection n'est en hausse.")) + '<p class="vm-kpi-d">Comparaison exacte des deux fenêtres, sans seuil : une hausse d\'un seul cas est une hausse. Nouveau foyer : premiers cas confirmés de la zone dans le fichier ; '
      + "reprise : cas récents après " + fen + " semaines sans cas, dans une zone déjà touchée. Les effectifs sont à lire à côté de la tendance.</p>");
  } else if (quoi === "origines") {
    if (zone) {
      var orig = (R.origins[zone.id] || []).slice().sort(function (a, b) { return b[3] - a[3]; }), totO = somme(orig, function (o) { return o[3]; }) || 1;
      h += carte("D'où vient la pression d'importation de " + zone.nom, (orig.length ? tableau("risque_origines", [["Zone d'origine"], ["Province"], ["Flux publié vers la zone", 1], ["Cas récents de l'origine", 1],
            ["Contribution", 1, 3], ["Part de la pression (%)", 1, 1], ["Population de l'origine"]],
          orig.map(function (o) { return [nomZ(o[0]), provZ(o[0]), o[1], o[2], o[3], 100 * o[3] / totO, o[4] ? "à vérifier" : null]; }), 0)
          : note(zone.missing_reason ? "Pression d'importation non calculée : " + zone.missing_reason + "." : "Aucune zone touchée n'a de flux publié vers " + zone.nom + "."))
        + '<p class="vm-kpi-d">Contribution d\'une origine : flux publié vers la zone multiplié par les cas récents par habitant de l\'origine.'
        + (zone.importation_share_from_flagged_origins > 0 ? " " + nf(100 * zone.importation_share_from_flagged_origins, 1) + " % de cette pression vient de zones dont la population est « à vérifier »." : "") + "</p>");
    } else {
      var paires = [];
      selP.forEach(function (z) { (R.origins[z.id] || []).forEach(function (o) { paires.push([nomZ(o[0]), provZ(o[0]), z.nom, z.prov, o[1], o[2], o[3], o[4] ? "à vérifier" : null]); }); });
      paires.sort(function (a, b) { return b[6] - a[6]; });
      h += carte("Liens qui portent le plus de pression d'importation", tableau("risque_origines", [["Zone d'origine"], ["Province"], ["Zone d'arrivée"], ["Province"], ["Flux publié", 1], ["Cas récents de l'origine", 1], ["Contribution", 1, 3],
          ["Population de l'origine"]], paires, 80)
        + '<p class="vm-kpi-d">Contribution d\'un lien : flux publié multiplié par les cas récents par habitant de la zone d\'origine. Zones d\'arrivée ' + esc(portee) + ". Choisir une zone de santé pour ne voir que ses origines, tracées sur la carte.</p>");
    }
  } else if (quoi === "sensibilite") {
    var S = R.sensitivity || {}, classees = selP.filter(function (z) { return z.rank_best != null; }).sort(function (a, b) { return (a.risk_rank == null) - (b.risk_rank == null) || (a.risk_rank - b.risk_rank) || (a.rank_best - b.rank_best); });
    h += carte("Sensibilité du classement aux poids de l'indice combiné", note("Le classement est recalculé pour " + nf(S.weight_sets) + " jeux de poids : tous les triplets (local, importation, diffusion) multiples de " + nf(S.step, 2)
        + " et de somme 1, y compris ceux qui ne retiennent qu'une dimension. Une zone dont le meilleur et le plus mauvais rang sont proches est classée de façon robuste ; une zone « élevée » dans 100 % des jeux le reste quels que soient les poids."
        + (combineCalcule ? " Poids retenus pour la colonne « Rang » : " + poidsTexte + "." : " L'indice combiné n'a pas de poids fixés : la colonne « Rang » est vide."))
      + tableau("risque_sensibilite", [["Province"], ["Zone de santé"], ["Rang (poids retenus)", 1], ["Meilleur rang", 1], ["Plus mauvais rang", 1], ["Écart de rangs", 1], ["« Élevée » dans … % des jeux de poids", 1, 0],
          ["Note locale", 1, 0], ["Note importation", 1, 0], ["Note diffusion", 1, 0]],
        classees.map(function (z) { return [z.prov, z.nom, z.risk_rank, z.rank_best, z.rank_worst, z.rank_worst - z.rank_best, cent(z.high_share_across_weights), z.score_local, z.score_importation, z.score_diffusion]; }), 80)
      + '<p class="vm-kpi-d">Groupe « élevé » de l\'analyse : les ' + nf(S.high_group_size) + " premières zones de chaque jeu de poids. Seules les zones dont les trois notes sont connues sont classées.</p>");
  } else if (quoi === "evolution") {
    var sem = R.series_weeks || [], dans = zone ? [zone] : selP, casT = sem.map(function () { return 0; }), touchees = sem.map(function () { return 0; });
    dans.forEach(function (z) { var s = R.series[z.id]; if (s) s[0].forEach(function (v, i) { if (v) { casT[i] += v; touchees[i] += 1; } }); });
    var second = zone ? (R.series[zone.id] && R.series[zone.id][1].some(function (v) { return v != null; })
        ? carte("Pression d'importation de " + zone.nom, courbesHebdo(sem, [{nom: "Pression d'importation", couleur: "#e08a3c", v: R.series[zone.id][1]}], {titre: "Indice calculé à chaque semaine complète, sur les " + fen + " semaines qui s'achèvent", dec: 2}))
        : carte("Pression d'importation de " + zone.nom, note(zone.missing_reason ? "Non calculée : " + zone.missing_reason + "." : "Aucune pression d'importation sur la période.")))
      : carte("Zones de santé avec au moins un cas confirmé sur " + fen + " semaines", courbesHebdo(sem, [{nom: "Zones touchées", couleur: "#8a2f14", v: touchees}], {titre: "Nombre de zones, à chaque semaine complète"}));
    h += '<div class="vm-grid2">' + carte("Cas confirmés sur " + fen + " semaines glissantes — " + (zone ? zone.nom : st.province || "provinces suivies"),
        courbesHebdo(sem, [{nom: "Cas confirmés", couleur: "#b8301f", v: casT}], {titre: "Somme des " + fen + " semaines qui s'achèvent à la semaine indiquée"})) + second + "</div>"
      + '<p class="vm-kpi-d">Chaque point couvre ' + fen + " semaines complètes ; le dernier est la fenêtre des indices. La mobilité est celle de la matrice de référence à toutes les dates : seule la situation des zones d'origine fait varier la pression d'importation.</p>";
  } else if (quoi === "aires") {
    var idsA = zone ? new Set([zone.id]) : idsP, aires = (R.areas || []).filter(function (a) { return idsA.has(a[0]); }).sort(function (a, b) { return b[2] - a[2] || b[4] - a[4]; });
    h += carte("Risque local par aire de santé" + (zone ? " — " + zone.nom : ""), (aires.length ? tableau("risque_aires", [["Zone de santé"], ["Aire de santé"], ["Cas (" + fen + " sem.)", 1], ["Cas (" + fen + " sem. préc.)", 1], ["Tendance"],
          ["Alertes (" + fen + " sem.)", 1], ["Population", 1], ["Incidence pour 100 000", 1, 1]],
        aires.map(function (a) { return [nomZ(a[0]), a[1], a[2], a[3], a[7], a[4], a[5], a[6]]; }), 200) : note("Aucune aire de santé avec cas ou alerte récents dans la sélection."))
      + '<p class="vm-kpi-d">Aires ayant au moins un cas ou une alerte sur les deux fenêtres. Seul le risque local est calculé par aire : la mobilité n\'est connue qu\'entre zones de santé. '
      + "Les cas dont l'aire n'est pas reconnue dans la liste linéaire ne figurent pas ici ; ils restent comptés dans leur zone. Une incidence sur une petite population varie fortement pour un seul cas.</p>");
  } else {
    var M = R.mobility_matrix || {}, defs = R.definitions || {};
    var liste = function (items) { return '<ul style="margin:0 0 8px;padding-left:20px">' + items.map(function (t) { return "<li>" + t + "</li>"; }).join("") + "</ul>"; };
    h += carte("Méthode", liste([
        "<b>Risque local</b> : " + esc(defs.incidence_per_100k || RIS_DIMS.local.quoi) + ". La tendance compare la fenêtre récente à la précédente. Le taux de reproduction (Rt) n'est pas estimé.",
        "<b>Pression d'importation</b> : " + esc(defs.importation_pressure || RIS_DIMS.importation.quoi) + ".",
        "<b>Potentiel de diffusion</b> : " + esc(defs.outflow || RIS_DIMS.diffusion.quoi) + ". Sont donnés à côté le nombre de destinations, leur nombre effectif et la fréquentation de la zone.",
        "<b>Notes</b> : " + esc(R.normalisation || "") + ". Aucune transformation n'a de paramètre à régler.",
        "<b>Indice combiné</b> : " + (combineCalcule ? "moyenne des trois notes pondérée par " + esc(poidsTexte) + " (" + esc(R.weights_status === "par_defaut_a_confirmer" ? "valeurs par défaut, à confirmer" : String(R.weights_status)) + ")."
          : "non calculé, ses poids ne sont pas fixés (config/model_parameters.yaml, risk_index.weights).") + " Une zone à laquelle il manque une note n'a pas d'indice.",
        "<b>Groupes</b> : « élevé » = parmi les " + esc(partHaute) + " de zones les plus hautes pour la dimension ; « surveillance à renforcer » = " + esc(defs.strengthen_surveillance || "importation élevée sans cas confirmé récent") + "."])
      + '<p class="vm-kpi-d">Fenêtre : ' + esc(fen + " semaines complètes, " + risFenetre(R)) + (R.window_weeks_status ? " (" + esc(R.window_weeks_status) + ")" : "") + ". Matrice de mobilité : " + esc(M.file || "non renseignée") + (M.period_label ? " — " + esc(M.period_label) : "")
      + (M.published_links != null ? " ; " + nf(M.published_links) + " liens publiés entre zones suivies, total " + nf(M.published_total) : "") + (M.orientation_status === "declaree" ? " ; sens de lecture déclaré, à confirmer" : "")
      + ". Réglages : config/model_parameters.yaml, bloc risk_index.</p>")
      + carte("Limites", liste((R.limits || []).map(esc)));
  }
  return h;
}
function fluxMatrice(D, m) {                   // zone de santé de chaque libellé, départs et arrivées publiés par zone
  if (m._f) return m._f;
  var parNom = {}, id = {}, ligne = {}, colonne = {};
  (D.population ? D.population.zones : []).forEach(function (z) { parNom[z[1] + "|" + z[2]] = z[0]; });
  Object.keys(m.perimeter).forEach(function (i) { id[i] = parNom[m.perimeter[i][0] + "|" + m.perimeter[i][1]] || null; });
  m.links.forEach(function (l) {
    if (l[0] === l[1]) return;
    if (id[l[0]]) ligne[id[l[0]]] = (ligne[id[l[0]]] || 0) + l[2];
    if (id[l[1]]) colonne[id[l[1]]] = (colonne[id[l[1]]] || 0) + l[2];
  });
  var ligneDepart = m.orientation !== "row_destination";
  return (m._f = {id: id, dep: ligneDepart ? ligne : colonne, arr: ligneDepart ? colonne : ligne, presentes: new Set(Object.keys(id).map(function (i) { return id[i]; }).filter(Boolean))});
}
/* ---------------------------------------------------------------- centralité des zones (graphe des flux publiés) et carte des liens de mobilité */
var ROUGES = ["#fbd3c1", "#f5a488", "#e66f55", "#c8402f", "#8e1b14"];
var pctC = function (d) { return function (v) { return nf(100 * v, d) + " %"; }; }, basC = function (t) { return t.charAt(0).toLowerCase() + t.slice(1); };
var CENTRALITES = [                            // [clé, libellé, format, définition] ; un seul nom par mesure, le nom courant (demande du 21/12/2026) : le nom technique n'est écrit que dans l'onglet Méthodes
  ["pagerank", "Fréquentation", pctC(2), "part du temps qu'un voyageur qui suivrait les flux publiés au hasard passerait dans la zone"],
  ["betweenness", "Zone de passage", pctC(1), "part des chemins les plus courts entre deux autres zones qui passent par la zone ; deux zones sont d'autant plus proches que leur flux est fort"],
  ["weighted_degree", "Volume des déplacements", function (v) { return nf(v); }, "flux publiés entrants et sortants de la zone"],
  ["degree", "Nombre de liaisons", function (v) { return nf(v); }, "nombre de liens publiés de la zone, entrants et sortants"],
  ["closeness", "Facilité d'accès", function (v) { return nf(v, 1); }, "inverse de la distance moyenne depuis les zones qui peuvent atteindre la zone, par les liens les plus forts"],
  ["eigenvector", "Lien avec les zones importantes", function (v) { return nf(v, 3); }, "importance tirée de celle des zones dont la zone reçoit des flux"],
  ["hub_score", "Grande zone de départ", pctC(2), "poids de la zone comme point de départ vers les zones qui reçoivent le plus"],
  ["authority_score", "Grande zone d'arrivée", pctC(2), "poids de la zone comme point d'arrivée depuis les zones qui envoient le plus"],
  ["hci", "Indice composite", function (v) { return nf(v, 3); }, "moyenne pondérée des mesures ramenées entre 0 et 1"]
];
function centralites(D, m) {                   // mesures de la matrice affichée, par zone : C._z[id][mesure] ; null si elles ne sont pas calculées
  var H = D.hubs, C = H && m && H.matrices ? H.matrices[m.name] : null;
  if (!C) return null;
  if (!C._z) {
    C._z = {};
    C.zones.forEach(function (l) { var o = {}; H.measures.forEach(function (k, i) { o[k] = l[i + 1]; }); o.degree = o.degree_in == null ? null : o.degree_in + o.degree_out; C._z[l[0]] = o; });
    C._dispo = CENTRALITES.filter(function (c) { return C.zones.some(function (l) { return C._z[l[0]][c[0]] != null; }); });
  }
  return C._dispo.length ? C : null;
}
function mesureCentralite(C, cle) { return C._dispo.find(function (c) { return c[0] === cle; }) || C._dispo[0]; }
function rangCentralite(C, cle, id) {          // rang de la zone pour la mesure (1 = la plus centrale), parmi les zones du graphe
  var v = C._z[id] ? C._z[id][cle] : null;
  if (v == null) return null;
  return {v: v, rang: 1 + C.zones.filter(function (l) { return C._z[l[0]][cle] > v; }).length, sur: C.zones.length};
}
function carteFlux(D, st, m, choisie) {
  if (!D.geo || !D.population) return "";
  var F = fluxMatrice(D, m), connu = m.orientation === "row_origin" || m.orientation === "row_destination", ligneDepart = m.orientation !== "row_destination";
  var sens = function (l) { return ligneDepart ? [F.id[l[0]], F.id[l[1]]] : [F.id[l[1]], F.id[l[0]]]; };          // [zone de départ, zone d'arrivée]
  var noms = {};
  D.population.zones.forEach(function (z) { noms[z[0]] = z[1]; });
  var nom = function (id) { return noms[id] || id; };
  var titreFlux = function (d, a, v) { return connu ? nom(d) + " → " + nom(a) + " : " + nf(v) : nom(d) + " – " + nom(a) + " : " + nf(v); };
  var C = centralites(D, m), parZone = choisie !== "" && !!m.perimeter[choisie], moi = parZone ? F.id[choisie] : null;
  if (parZone && !moi) return "";
  // fond de la carte : une mesure de centralité (par défaut, si elles sont calculées) ou les flux publiés
  var flux = parZone ? [["echanges", "Échanges avec la zone choisie"]]
    : connu ? [["solde", "Solde des arrivées et des départs"], ["departs", "Nombre de départs"], ["arrivees", "Nombre d'arrivées"]] : [["volume", "Volume des flux"]];
  var options = (C ? C._dispo.map(function (c) { return ["c:" + c[0], c[1]]; }) : []).concat(flux);      // un seul nom par choix (demande du 21/12/2026)
  var fond = options.some(function (o) { return o[0] === st.mobMesure; }) ? st.mobMesure : options[0][0], cm = fond.slice(0, 2) === "c:" ? mesureCentralite(C, fond.slice(2)) : null;
  var tout = zoneIds(D, {province: "", zone: ""}), ids = parZone ? tout : zoneIds(D, {province: st.province, zone: ""}), liens, echanges = {}, legende, cadre = null;
  if (parZone) {
    var c = +choisie, quels = connu ? (st.mobLiens || "deux") : "deux";
    liens = [];
    m.links.forEach(function (l) {
      if (l[0] === l[1] || (l[0] !== c && l[1] !== c)) return;
      var p = sens(l), autre = p[0] === moi ? p[1] : p[0], arrivee = p[1] === moi;
      if (!autre) return;
      echanges[autre] = (echanges[autre] || 0) + l[2];
      if (quels === "deux" || (quels === "arrivees") === arrivee) liens.push({a: p[0], b: p[1], v: l[2], c: !connu ? "#3b4656" : arrivee ? "#7a1410" : "#143a7b", t: titreFlux(p[0], p[1], l[2])});
    });
    cadre = new Set([moi]);
    liens.forEach(function (l) { cadre.add(l.a); cadre.add(l.b); });
    legende = nf(liens.length) + " liens publiés de la zone choisie" + (connu ? " : arrivées en rouge, départs en bleu ; la flèche pointe vers la zone d'arrivée, l'épaisseur suit le flux." : " (sens de lecture non importé) ; l'épaisseur suit le flux.");
  } else {
    var dispo = m.links.filter(function (l) { var p = sens(l); return l[0] !== l[1] && p[0] && p[1] && (ids.has(p[0]) || ids.has(p[1])); }).sort(function (x, y) { return y[2] - x[2]; });
    var nb = st.mobNb === "tous" ? dispo.length : Math.min(dispo.length, parseInt(st.mobNb, 10) || 80);
    liens = dispo.slice(0, nb).map(function (l) { var p = sens(l); return {a: p[0], b: p[1], v: l[2], t: titreFlux(p[0], p[1], l[2])}; });
    ids = new Set(ids);
    liens.forEach(function (l) { ids.add(l.a); ids.add(l.b); });
    legende = (nb < dispo.length ? "Les " + nf(nb) + " liens publiés les plus forts sur " + nf(dispo.length) : "Les " + nf(nb) + " liens publiés")
      + (connu ? " ; la flèche pointe vers la zone d'arrivée, l'épaisseur suit le flux." : " (sens de lecture non importé) ; l'épaisseur suit le flux.");
  }
  var valeurs = {};
  ids.forEach(function (id) {
    if (cm) { valeurs[id] = C._z[id] ? C._z[id][cm[0]] : null; return; }
    if (fond === "echanges") { valeurs[id] = id === moi ? null : (echanges[id] || 0); return; }
    if (!F.presentes.has(id)) { valeurs[id] = null; return; }
    var d = F.dep[id] || 0, a = F.arr[id] || 0;
    valeurs[id] = fond === "departs" ? d : fond === "arrivees" ? a : fond === "solde" ? a - d : a + d;
  });
  var libelle = cm ? cm[1] : {echanges: "Échanges publiés avec " + nom(moi), solde: "Solde publié", departs: "Départs publiés", arrivees: "Arrivées publiées", volume: "Volume publié (ligne et colonne)"}[fond];
  var fmt = cm ? cm[2] : function (v) { return (fond === "solde" && v > 0 ? "+" : "") + nf(v); };
  var noeuds = new Set(Array.from(ids).filter(function (id) { return C ? !!C._z[id] : F.presentes.has(id); }));
  // noms : la zone choisie et ses premiers partenaires, sinon les zones les plus hautes pour la mesure du fond
  var premiers = parZone ? [moi].concat(Object.keys(echanges).sort(function (x, y) { return echanges[y] - echanges[x]; }).slice(0, 12))
    : Array.from(ids).filter(function (id) { return valeurs[id] != null; }).sort(function (x, y) { return Math.abs(valeurs[y]) - Math.abs(valeurs[x]); }).slice(0, 14);
  var h = '<div class="vm-od">' + selecteur("mobMesure", "Dégradé de la carte", fond, options)
    + (parZone ? (connu ? '<div><div class="vm-kpi-l" style="margin-bottom:5px">Liens affichés</div>' + choix("mobLiens", st.mobLiens || "deux", [["deux", "Arrivées et départs"], ["arrivees", "Arrivées"], ["departs", "Départs"]]) + "</div>" : "")
      : '<div><div class="vm-kpi-l" style="margin-bottom:5px">Liens affichés</div>' + choix("mobNb", st.mobNb === "tous" ? "tous" : String(parseInt(st.mobNb, 10) || 80), [["80", "80 plus forts"], ["200", "200 plus forts"], ["tous", "Tous"]]) + "</div>")
    + "</div>";
  var rangZone = {};                          // rang de chaque zone dans la matrice : c'est la valeur de l'état mobZone
  Object.keys(m.perimeter).forEach(function (i) { if (F.id[i]) rangZone[F.id[i]] = i; });
  h += carteZones(D, {ids: ids, valeurs: valeurs, libelle: libelle, fmt: fmt, divergent: fond === "solde", palette: cm ? ROUGES : null, largeur: 1000, hauteur: 600, cadre: cadre,
    accent: moi, accentOr: true, liens: liens, arcs: true, sens: connu, legendeLiens: legende, noms: premiers,
    clicZone: function (id) { return rangZone[id] != null ? ["mobZone", String(rangZone[id])] : null; },      // clic sur une zone : ses départs et ses arrivées s'affichent ; second clic : retour à l'ensemble
    aideClic: connu ? (parZone ? "cliquer pour afficher ses départs et ses arrivées (sur la zone choisie : revenir à l'ensemble)" : "cliquer pour afficher ses départs et ses arrivées") : "cliquer pour afficher ses valeurs",
    noeuds: {ids: noeuds, titre: function (id) { return nom(id) + (valeurs[id] == null ? "" : " — " + libelle + " : " + fmt(valeurs[id])); }}});
  var texte = cm ? "Dégradé : " + basC(cm[1]) + " de chaque zone de santé dans le graphe des flux publiés (" + nf(C.nodes) + " zones, " + nf(C.links) + " liens) — " + cm[3] + ". "
      + "Une zone grisée n'a pas de valeur : elle est absente de la matrice ou n'a aucun flux publié avec une autre zone suivie. "
    : fond === "echanges" ? "Dégradé : volume publié échangé avec la zone choisie, dans les deux sens. " : "Dégradé : total publié par zone (minimum, les flux inférieurs au seuil de publication n'y figurent pas). ";
  if (cm && parZone) { var r = rangCentralite(C, cm[0], moi); texte += r ? nom(moi) + " : " + cm[2](r.v) + ", " + (r.rang === 1 ? "1er" : r.rang + "e") + " rang sur " + nf(r.sur) + " zones. " : nom(moi) + " n'a pas de valeur pour cette mesure. "; }
  texte = (connu ? "Cliquer sur une zone de la carte affiche ses départs et ses arrivées" : "Cliquer sur une zone de la carte affiche ses valeurs") + (parZone ? " ; cliquer de nouveau sur " + nom(moi) + " revient à l'ensemble des flux. " : ". ") + texte;
  texte += "Chaque zone est placée à son point d'ancrage : la position moyenne de ses villages, pondérée par leur population." + (parZone ? " Les échanges avec les zones hors des provinces suivies ne sont pas tracés ; ils restent dans le tableau." : "");
  return carte(parZone ? "Liens de mobilité de " + nom(moi) : "Liens de mobilité entre zones de santé" + (st.province ? " — " + st.province : ""), h + '<p class="vm-kpi-d">' + esc(texte) + "</p>");
}
function mobZoneAffichee(D, st, m) {            // rang, dans la matrice, de la zone dont l'onglet Mobilité montre les départs et les arrivées ; "" : l'ensemble des flux
  if (!m) { var ref = D.mobility.findIndex(function (x) { return x.reference; }); m = D.mobility[Math.max(ref, 0)]; }
  if (!m || st.mobZone === "ensemble") return "";      // « ensemble » : retour demandé par un second clic sur la zone, même si le filtre du haut porte une zone
  if (st.mobZone !== "" && st.mobZone != null) return String(st.mobZone);
  if (st.zone && D.population) {               // sans zone cliquée : la zone du filtre du haut, si elle est dans la matrice
    var z = D.population.zones.find(function (x) { return x[0] === st.zone; });
    return Object.keys(m.perimeter).find(function (i) { return z && m.perimeter[i][0] === z[1] && m.perimeter[i][1] === z[2]; }) || "";
  }
  return "";
}
function mobilite(D, st) {
  if (!D.mobility.length) return note("Aucune matrice de mobilité dans data/raw/mobility.");
  var ref = D.mobility.findIndex(function (x) { return x.reference; });
  var k = Math.max(ref, 0), m = D.mobility[k], s = m.stats;      // toujours la matrice de référence (la première, à défaut) : les boutons de choix du fichier ont été retirés (demande du 21/12/2026)
  var connu = m.orientation === "row_origin" || m.orientation === "row_destination", ligneDepart = m.orientation === "row_origin";
  var nomZone = function (i) { return m.labels[i]; }, prov = function (i) { return m.perimeter[i] ? m.perimeter[i][1] : "hors périmètre"; };
  var h = kpis([
    {l: "Zones dans le fichier", v: nf(m.zones_in_file), d: "pays entier"},
    {l: "Zones du périmètre retrouvées", v: nf(s.zones), d: D.population ? "sur " + nf(D.population.zones.length) + " zones du projet" : ""},
    {l: "Flux publiés", v: nf(s.published_links), d: "entre zones du périmètre"},
    {l: "Total publié", v: nf(s.published_total), d: "entre zones du périmètre"},
    {l: "Cellules vides", v: nf(s.empty_cells), d: "valeur non publiée, pas un zéro"},
    {l: "Plus petite valeur publiée", v: nf(s.min_published)}
  ]);
  // La note « Fichier : … — mois — matrice de référence. Mesure… Lecture de ce fichier… » a été retirée (demande du 21/12/2026) : ces précisions sont dans l'onglet Méthodes
  // (« Mobilité observée »). Reste seulement l'avertissement utile au fonctionnement, quand le sens de lecture n'a pas été importé.
  if (!connu) h += note("Le sens de lecture n'est pas encore importé : lancer python -m src.mobility.observed_flows. Les valeurs de la ligne et de la colonne d'une zone sont affichées côte à côte, sans être interprétées.");
  if (m.orientation_status === "contredite") h += '<p class="vm-alerte"><b>Sens de lecture à corriger.</b> La comparaison des fichiers contredit la lecture déclarée dans config/mobility.yaml.</p>';
  var choisie = mobZoneAffichee(D, st, m);      // la liste « Zone à examiner » a été retirée (demande du 21/12/2026) : la zone se choisit d'un clic sur la carte, ou par le filtre « Zone de santé » du haut
  h += carteFlux(D, st, m, choisie);
  if (choisie === "" || !m.perimeter[choisie]) {
    var liens = m.links.filter(function (l) { return l[0] !== l[1] && (!st.province || prov(l[0]) === st.province || prov(l[1]) === st.province); }).sort(function (a, b) { return b[2] - a[2]; });
    var entetes = connu ? [["Zone de départ"], ["Province"], ["Zone d'arrivée"], ["Province"], ["Flux publié", 1]] : [["Zone en ligne"], ["Province"], ["Zone en colonne"], ["Province"], ["Valeur publiée", 1]];
    return h + carte("Flux publiés les plus forts" + (st.province ? " touchant " + st.province : ""), tableau("mobilite_flux", entetes,
      liens.map(function (l) { var d = connu && !ligneDepart ? l[1] : l[0], a = connu && !ligneDepart ? l[0] : l[1]; return [nomZone(d), prov(d), nomZone(a), prov(a), l[2]]; }), 60)
      + '<p class="vm-kpi-d">Flux dont au moins une zone appartient aux provinces suivies ; « hors périmètre » : zone d\'une autre province.</p>');
  }
  var c = +choisie, ligne = {}, colonne = {}, partenaires = new Set();
  m.links.forEach(function (l) {
    if (l[0] === l[1]) return;
    if (l[0] === c) { ligne[l[1]] = l[2]; partenaires.add(l[1]); }
    if (l[1] === c) { colonne[l[0]] = l[2]; partenaires.add(l[0]); }
  });
  var departs = connu && !ligneDepart ? colonne : ligne, arrivees = connu && !ligneDepart ? ligne : colonne;       // sans sens connu : ligne puis colonne
  var table = Array.from(partenaires).map(function (i) { return [nomZone(i), prov(i), departs[i] == null ? null : departs[i], arrivees[i] == null ? null : arrivees[i]]; })
    .sort(function (a, b) { return Math.max(b[2] || 0, b[3] || 0) - Math.max(a[2] || 0, a[3] || 0); });
  var haut = function (col) { return table.filter(function (r) { return r[col] != null; }).sort(function (a, b) { return b[col] - a[col]; }).slice(0, 10).map(function (r) { return {k: r[0], v: r[col]}; }); };
  var zc = m.perimeter[choisie][0], sd = somme(table, function (r) { return r[2]; }), sa = somme(table, function (r) { return r[3]; });
  var t1 = connu ? "Départs de " + zc : "Valeurs sur la ligne de " + zc, t2 = connu ? "Arrivées à " + zc : "Valeurs sur la colonne de " + zc;
  if (connu) h += kpis([
    {l: "Départs publiés", v: nf(sd), d: nf(table.filter(function (r) { return r[2] != null; }).length) + " zones d'arrivée", k: "#8a2f14"},
    {l: "Arrivées publiées", v: nf(sa), d: nf(table.filter(function (r) { return r[3] != null; }).length) + " zones de départ"},
    {l: "Solde publié", v: (sa - sd > 0 ? "+" : "") + nf(sa - sd), d: "arrivées moins départs", k: "#5b6675"}
  ]) + note("Ces totaux additionnent les seules valeurs publiées : ce sont des minimums, les flux inférieurs au seuil de publication n'y figurent pas.");
  h += '<div class="vm-grid2">' + carte(t1, barresH(haut(2), {titre: connu ? "Dix premières zones d'arrivée (flux publiés)" : "Dix valeurs publiées les plus élevées de la ligne"}))
    + carte(t2, barresH(haut(3), {titre: connu ? "Dix premières zones de départ (flux publiés)" : "Dix valeurs publiées les plus élevées de la colonne"})) + "</div>";
  return h + carte("Zones liées à " + zc, tableau("mobilite_" + zc, [["Zone partenaire"], ["Province"], [connu ? "Départs de " + zc + " vers cette zone" : "Sur la ligne de " + zc, 1],
      [connu ? "Arrivées à " + zc + " depuis cette zone" : "Sur la colonne de " + zc, 1]], table)
    + '<p class="vm-kpi-d">« — » : aucune valeur positive publiée pour ce flux (valeur nulle ou inférieure au seuil de publication).</p>');
}

/* Contenu de l'ancien onglet Épidémiologie. L'onglet a été retiré de la ligne d'onglets à la demande de l'utilisateur (21/12/2026) : cette vue
   n'est plus affichée nulle part (ni onglet, ni adresse). Elle est gardée, et vérifiée par les tests, pour pouvoir être replacée s'il le demande. */
function epidemio(D, st) {
  if (!D.epi) return note("Alertes non importées : lancer python -m src.epidemiology.alerts_import, puis python -m src.monitoring.dashboard_export.");
  var e = epiAgg(D, st), ids = zoneIds(D, st), illisible = D.epi.unreadable;
  var h = kpis([
    {l: "Alertes notifiées", v: nf(e.tot.alerts), d: periodeTexte(D, st), k: "#8a2f14"},
    {l: "Cas confirmés", v: casOuVide(D, e.tot.cases), vide: "Classification non reconnue", k: "#c1272d"},
    {l: "Cas probables", v: casOuVide(D, e.tot.probable), vide: "—", k: "#c1272d"},
    {l: "Cas suspects", v: casOuVide(D, e.tot.suspect), vide: "—", k: "#c1272d"},
    {l: "Non-cas", v: casOuVide(D, e.tot.nonCas), vide: "—"},
    {l: "Alertes non classées", v: casOuVide(D, e.tot.nonClasse), vide: "—", d: e.tot.alerts ? nf(100 * e.tot.nonClasse / e.tot.alerts, 1) + " % des alertes" : "", k: "#5b6675"},
    {l: "Admissions en CTE", v: nf(e.soins.adm), d: illisible ? "" : "dont " + nf(e.soins.admCas) + " cas confirmés", k: "#8a2f14"},
    {l: "Sorties de CTE", v: nf(e.soins.sorties), k: "#8a2f14"}
  ]);
  var avecCas = Object.keys(e.parZone).filter(function (id) { return e.parZone[id].cases > 0; }).length;
  h += alerteClassification(D);
  h += note("Fichier : " + (D.epi.file || "non renseigné") + ". Les alertes sont rattachées à l'unité qui les a notifiées et datées par leur date de rapportage ; les cas sont agrégés par aire de santé, la prise en charge en CTE par zone de santé. "
    + (illisible ? "" : "Dans la sélection, " + nf(avecCas) + " zone(s) de santé comptent au moins un cas confirmé. ")
    + "Aucun nom ni identifiant de personne n'est lu par cette page : elle ne contient que des comptes.");
  h += '<div class="vm-grid2">' + carte("Alertes par semaine", serieHebdo(serieEpi(D, st, e, "alerts"), {titre: "Alertes par semaine de rapportage ; cercle vide : semaine incomplète", couleur: "#1f4e9e"}))
    + carte("Cas confirmés par semaine", illisible ? note("Non disponible : classification non reconnue au dernier import.")
      : serieHebdo(serieEpi(D, st, e, "cases"), {titre: "Cas confirmés par semaine de rapportage ; barre vide : semaine incomplète", couleur: "#c1272d", barres: true})) + "</div>";
  var mesure = illisible ? "alerts" : st.epiMeasure, valeurs = {};
  ids.forEach(function (id) { valeurs[id] = e.parZone[id] ? e.parZone[id][mesure] : 0; });
  var parZone = Object.keys(e.parZone).map(function (id) { var z = e.parZone[id], n = D.epi.zone_names[id], s = e.soins.parZone[id] || [0, 0, 0];
    return [n[1], n[0], z.alerts, illisible ? null : z.cases, illisible ? null : z.probable, illisible ? null : z.suspect, s[0], s[2]]; })
    .sort(function (a, b) { return (b[3] || 0) - (a[3] || 0) || b[2] - a[2]; });
  var hautes = parZone.filter(function (z) { return (mesure === "cases" ? z[3] : z[2]) > 0; }).sort(function (x, y) { return mesure === "cases" ? y[3] - x[3] : y[2] - x[2]; }).slice(0, 15)
    .map(function (z) { return {k: z[1], v: mesure === "cases" ? z[3] : z[2]}; });
  h += '<div class="vm-grid32">' + carte("Répartition par zone de santé", (illisible ? "" : choix("epiMeasure", st.epiMeasure, [["cases", "Cas confirmés"], ["alerts", "Alertes"]]))
      + choroplethe(D, valeurs, ids, mesure === "cases" ? "Cas confirmés" : "Alertes notifiées", function (v) { return nf(v); }))
    + carte("Zones de santé les plus touchées", barresH(hautes, {titre: (mesure === "cases" ? "Cas confirmés" : "Alertes notifiées") + " sur la période, quinze premières zones"})) + "</div>";
  h += carte("Zones de santé", tableau("epi_zones", [["Province"], ["Zone de santé"], ["Alertes", 1], ["Cas confirmés", 1], ["Probables", 1], ["Suspects", 1], ["Admissions CTE", 1], ["Sorties CTE", 1]], parZone));
  h += carteAiresZone(D, st, (mesure === "cases" ? "Cas confirmés" : "Alertes notifiées") + " par aire de santé", airesAgg(D, st).map(function (a) { return [a[2], mesure === "cases" ? a[5] : a[4]]; }),
    mesure === "cases" ? "Cas confirmés" : "Alertes notifiées", function (v) { return nf(v); });
  h += carte("Aires de santé", tableau("epi_aires", [["Province"], ["Zone de santé"], ["Aire de santé"], ["Rattachement"], ["Alertes", 1], ["Cas confirmés", 1], ["Probables", 1], ["Suspects", 1]],
    airesAgg(D, st).map(function (a) { a = a.slice(); a[3] = lib(a[3]); return illisible ? a.slice(0, 5).concat([null, null, null]) : a; }), 300)
    + '<p class="vm-kpi-d">Une aire non retrouvée dans le référentiel est conservée sous le nom que porte le fichier : ses alertes et ses cas ne sont ni supprimés ni réaffectés.</p>');
  return h;
}

function surveillance(D, st) {
  if (!D.points.length) return note("Aucun point de contrôle : déposer la couche dans data/raw/geographic/surveillance, puis lancer python -m src.monitoring.dashboard_export.");
  var pts = pointsSel(D, st), compte = function (f) { return pts.filter(f).length; };
  var natures = d3.rollups(pts, function (g) { return g.length; }, function (p) { return p.nature; }).sort(function (a, b) { return b[1] - a[1]; });
  var avec = new Set(pointsLocalises(D).map(function (p) { return p.provPos; })), sans = (D.meta.provinces || []).filter(function (p) { return !avec.has(p); });
  var ecarts = compte(function (p) { return p.zsPos && norme(p.zone) !== norme(p.zsPos); }), exact = pts.length > 0 && pts.every(function (p) { return p.localise; });
  var h = kpis([
    {l: "Points de contrôle", v: nf(pts.length), d: natures.map(function (n) { return nf(n[1]) + " " + n[0]; }).join(" · ")},
    {l: "Activés", v: nf(compte(function (p) { return p.actif; }))},
    {l: "Non activés", v: nf(compte(function (p) { return !p.actif; })), k: "#5b6675"},
    {l: "Hors des provinces suivies", v: D.geo || exact ? nf(pointsLocalises(D).filter(function (p) { return !p.provPos; }).length) : null, vide: "Carte absente", d: "d'après la position", k: "#5b6675"},
    {l: "Points à renforcer", v: null, d: "étape 7", k: "#5b6675"}
  ]);
  h += note("Les scénarios de surveillance (étape 7) ne sont pas calculés : cette page montre les points reçus, tels que déclarés. "
    + (exact ? "La zone « d'après la position » est celle dont les limites contiennent le point ; elle diffère de la zone déclarée pour " + nf(ecarts) + " point(s) de la sélection. "
      : (D.geo ? "La zone « d'après la position » est lue sur les limites simplifiées des zones de santé (écart possible près d'une limite) ; elle diffère de la zone déclarée pour " + nf(ecarts) + " point(s) de la sélection. " : ""))
    + (sans.length && !st.province ? "Aucun point reçu dans : " + sans.join(", ") + "." : ""));
  var fond = null, idsS = zoneIds(D, {province: st.province, zone: ""});
  if (D.epi && !D.epi.unreadable) { var eS = epiAgg(D, {province: st.province, zone: "", w0: null, w1: null}); fond = {}; idsS.forEach(function (id) { fond[id] = eS.parZone[id] ? eS.parZone[id].cases : 0; }); }
  h += '<div class="vm-grid32">' + carte("Points de contrôle" + (fond ? " et cas confirmés par zone de santé" : ""), carteZones(D, {ids: idsS, valeurs: fond, libelle: "Cas confirmés (toutes semaines)", points: pcCliquables(D, pts, st)}) + pcFicheSous(D, st))
    + carte("Points par catégorie", barresH(d3.rollups(pts, function (g) { return g.length; }, function (p) { return p.categorie; }).map(function (r) { return {k: r[0], v: r[1]}; })
      .sort(function (a, b) { return b.v - a.v; }), {titre: "Nombre de points"})) + "</div>";
  return h + carte("Liste des points", tableau("points_controle", [["Nom"], ["Catégorie"], ["Nature"], ["Statut"], ["Zone déclarée"], ["Zone d'après la position"], ["Province d'après la position"]],
    pts.slice().sort(function (a, b) { return String(a.provPos).localeCompare(String(b.provPos), "fr") || a.nom.localeCompare(b.nom, "fr"); })
      .map(function (p) { return [p.nom, p.categorie, p.nature, p.statut, p.zone, p.zsPos, p.provPos || (D.geo ? "hors des provinces suivies" : null)]; })));
}

function suivi(D, st) {
  var h = "";
  if (D.epi) {
    var illisible = D.epi.unreadable, bloc = function (parZone, titre, id, max) {
      var c = comparaison(D, st, parZone);
      if (!c) return note("Moins de huit semaines complètes : la comparaison des quatre dernières semaines n'est pas calculée.");
      var premiers = parZone ? [["Province"], ["Zone de santé"]] : [["Province"]], dec = parZone ? 2 : 1;
      var lignes = c.lignes.map(function (l) { return illisible ? l.slice(0, dec + 3).concat([null, null, null]) : l; });
      if (parZone && !illisible) lignes.sort(function (x, y) { return y[dec + 4] - x[dec + 4] || y[dec + 1] - x[dec + 1]; });
      return carte(titre, tableau(id, premiers.concat([["Alertes, 4 sem. précédentes", 1], ["Alertes, 4 dernières sem.", 1], ["Variation (%)", 1, 1], ["Cas, 4 sem. précédentes", 1], ["Cas, 4 dernières sem.", 1], ["Variation (%)", 1, 1]]), lignes, max)
        + '<p class="vm-kpi-d">Précédentes : du ' + dateFr(c.periodes[0]) + " au " + dateFr(c.periodes[1]) + " ; dernières : du " + dateFr(c.periodes[2]) + " au " + dateFr(c.periodes[3])
        + ". La semaine en cours, incomplète, est écartée. « — » : variation non calculable (aucune alerte ou aucun cas sur la période précédente).</p>");
    };
    h += alerteClassification(D);
    var cz = comparaison(D, st, true);
    if (cz) {
      var quoi = illisible ? "alerts" : st.suiviMesure, vz = {};
      zoneIds(D, {province: st.province, zone: ""}).forEach(function (id) { var x = cz.parZone[id], p = x ? (quoi === "cases" ? x.c : x.a) : [0, 0]; vz[id] = p[0] ? Math.round(1000 * (p[1] - p[0]) / p[0]) / 10 : (p[1] ? null : 0); });
      h += carte("Carte de l'évolution : quatre dernières semaines complètes contre les quatre précédentes", (illisible ? "" : choix("suiviMesure", st.suiviMesure, [["alerts", "Alertes"], ["cases", "Cas confirmés"]]))
        + carteZones(D, {ids: zoneIds(D, {province: st.province, zone: ""}), valeurs: vz, libelle: "Variation des " + (quoi === "cases" ? "cas confirmés" : "alertes"), divergent: true, seuils: [10, 50], accent: st.zone || null,
            fmt: function (v) { return (v > 0 ? "+" : "") + nf(v) + " %"; }})
        + '<p class="vm-kpi-d">Rouge : hausse ; bleu : baisse. « Non disponible » : zone passée de zéro à au moins une notification, la variation en pourcentage n\'existe pas.</p>');
    }
    if (!st.province) h += bloc(false, "Provinces : quatre dernières semaines complètes contre les quatre précédentes", "suivi_provinces");
    if (comparaison(D, st, true)) h += bloc(true, "Zones de santé : quatre dernières semaines complètes contre les quatre précédentes", "suivi_zones", 60);
  } else h += note("Alertes non importées : le suivi hebdomadaire n'est pas disponible.");
  h += carte("Dernières exécutions des traitements", tableau("executions", [["Traitement"], ["Dernière exécution"]], D.runs.map(function (r) { return [r[0], r[1] || "jamais lancé"]; }), 0, true));
  return h + note("Les indicateurs de suivi des hubs, des corridors et des points de surveillance s'ajouteront quand les étapes 2 à 7 seront calculées.");
}

/* ---------------------------------------------------------------- ajout de données (outil ouvert sur cet ordinateur seulement) */
var AJOUTS = [
  {place: "epidemiologie", titre: "Épidémiologie", lots: [
    {cle: "linelist", libelle: "Liste linéaire (linelist)", accepte: ".csv", date: true,
      aide: "Export DHIS2 de la liste linéaire des alertes, au format CSV. La date de l'export devient la date des données de l'outil."},
    {cle: "alertes_points", libelle: "Liste linéaire des points de contrôle", accepte: ".xlsx",
      aide: "Classeur Excel de la liste linéaire des alertes aux points d'entrée et de contrôle."}]},
  {place: "mobilite", titre: "Mobilité", lots: [
    {cle: "flowminder", libelle: "Matrice Flowminder", accepte: ".csv", reference: true,
      aide: "Matrice carrée de Flowminder, au format CSV, sous son nom d'origine (il annonce le sens, inflow ou outflow, et le mois)."}]}
];
function ajouts(lieu) {                          // les deux emplacements de l'onglet Données ; rien dans la version en ligne ni sur un autre appareil
  if ((lieu || lieuPage()) !== "local") return "";
  return '<section class="vm-card" id="ajouts"><h2>Ajouter des données</h2>'
    + '<p class="vm-kpi-d">Le fichier choisi reste sur cet ordinateur : l\'outil le range dans data/raw, refait les calculs concernés, puis met la page à jour. Rien n\'est supprimé : l\'ancien fichier est gardé.</p>'
    + '<div class="vm-grid2">' + AJOUTS.map(function (p) {
      return '<div class="vm-ajout" data-place="' + p.place + '"><h3 class="vm-h3">' + esc(p.titre) + "</h3>" + p.lots.map(function (l) {
        return '<form class="vm-ajout-lot" data-ajout="' + l.cle + '"><div class="vm-ajout-t">' + esc(l.libelle) + '</div><p class="vm-kpi-d">' + esc(l.aide) + "</p>"
          + '<p class="vm-ajout-place" data-en-place="' + l.cle + '"></p><div class="vm-ajout-c">'
          + '<input type="file" accept="' + l.accepte + '" aria-label="Fichier à ajouter : ' + esc(l.libelle) + '">'
          + (l.date ? '<label>Date de l\'export <input type="date"></label>' : "")
          + (l.reference ? '<label class="vm-ajout-ref"><input type="checkbox"> En faire la matrice de référence des calculs (flux sur le réseau, zones carrefours, risque) : une vingtaine de minutes. '
            + "Sinon elle s'ajoute aux autres matrices et la référence ne change pas.</label>" : "")
          + '<button type="submit" class="vm-btn" disabled>Ajouter et recalculer</button></div></form>';
      }).join("") + "</div>";
    }).join("") + '</div><div id="ajout-suivi" class="vm-ajout-suivi" aria-live="polite"></div></section>';
}
function tailleFr(octets) { return octets >= 1e6 ? nf(octets / 1e6, 1) + " Mo" : nf(Math.max(1, Math.round(octets / 1e3))) + " Ko"; }
function ajoutEnPlace(e) {                       // e : un emplacement de /api/etat ; ce que l'import lit aujourd'hui
  if (e.cle === "flowminder") {
    var m = e.matrices || [];
    return m.length ? "En place : " + m.map(function (x) {
      return esc(x.nom) + " (" + (x.sens === "inflow" ? "entrées" : x.sens === "outflow" ? "sorties" : "sens non annoncé") + (x.mois ? ", " + esc(x.mois) : ", mois non annoncé")
        + (x.reference ? ", <b>matrice de référence</b>" : "") + ")";
    }).join(" ; ") + "." : "Aucune matrice en place.";
  }
  var a = e.actuel;
  if (!a) return "Aucun fichier en place.";
  return "En place : " + esc(a.nom) + (a.date ? ", export du " + dateFr(a.date) : "") + " (" + tailleFr(a.taille) + ", dossier " + esc(a.dossier) + ").";
}
var AJOUT_ETATS = {attente: "en attente", en_cours: "en cours…", faite: "fait", echec: "ÉCHEC", sautee: "non lancée"};
function ajoutSuivi(t) {                         // t : le travail de /api/etat (ajout en cours ou dernier ajout), ou rien
  if (!t) return "";
  var classe = t.statut === "termine" ? "vm-note" : t.statut === "en_cours" ? "vm-note vm-ajout-cours" : "vm-alerte";
  var titre = {en_cours: "Ajout en cours", termine: "Dernier ajout : terminé", reserve: "Dernier ajout : terminé avec des calculs en échec", refuse: "Dernier ajout : fichier refusé",
    echec: "Dernier ajout : échec"}[t.statut] || "Dernier ajout";
  var h = '<div class="' + classe + '"><b>' + titre + "</b> — " + esc(t.libelle) + (t.fichier ? " : " + esc(t.fichier) : "") + (t.reference ? " (matrice de référence)" : "")
    + ". " + esc(t.message || "");
  if ((t.etapes || []).length) h += '<ol class="vm-etapes">' + t.etapes.map(function (e) {
    return '<li class="vm-etape-' + e.statut + '">' + esc(e.libelle) + " : <b>" + AJOUT_ETATS[e.statut] + "</b>" + (e.statut === "faite" && e.duree != null ? " en " + nf(e.duree, e.duree < 10 ? 1 : 0) + " s" : "")
      + (e.message && e.statut !== "faite" ? ' <span class="vm-kpi-d">— ' + esc(e.message) + "</span>" : "") + "</li>";
  }).join("") + "</ol>";
  (t.notes || []).forEach(function (n) { h += '<p class="vm-kpi-d">' + esc(n) + "</p>"; });
  if (t.statut === "en_cours") h += '<p class="vm-kpi-d">Laisser ouvertes cette page et la fenêtre du lanceur jusqu\'à la fin des calculs.</p>';
  return h + "</div>";
}

function donnees(D) {
  var h = ajouts() + carte("Fichiers fournis", D.inventory.length ? tableau("fichiers", [["Dossier"], ["Fichier"], ["Taille (Mo)", 1, 2], ["Nature"], ["Lignes", 1], ["Lecture"]], D.inventory, 0, true)
    : note("Inventaire non lancé : python -m src.ingestion.user_data_inventory."));
  if (D.epi && D.epi.quality && D.epi.quality.rows) {
    var q = D.epi.quality, r = q.rows, loc = q.location || {}, paires = function (o, f) { return Object.keys(o || {}).map(function (k) { return [f ? f(k) : k, f && typeof o[k] === "string" ? f(o[k]) : o[k]]; }); };
    h += kpis([
      {l: "Lignes lues", v: nf(r.read)}, {l: "Doublons exacts retirés", v: nf(r.exact_duplicates_removed)}, {l: "Lignes conservées", v: nf(r.kept)},
      {l: "Identifiants d'alerte répétés", v: nf(r.repeated_alert_ids), d: "conservés, signalés"}, {l: "Unités non retrouvées", v: nf(loc.unmatched_units), d: "zones ou aires"}
    ]);
    h += '<div class="vm-grid2">' + carte("Rattachement des alertes aux zones", tableau("rattachement_zones", [["Statut"], ["Alertes", 1]], paires(loc.alerts_by_zone_status, lib), 0, true))
      + carte("Rattachement des alertes aux aires", tableau("rattachement_aires", [["Statut"], ["Alertes", 1]], paires(loc.alerts_by_area_status, lib), 0, true)) + "</div>";
    h += '<div class="vm-grid2">' + carte("Lecture de la classification", tableau("classification", [["Code dans le fichier"], ["Classe retenue"]], Object.keys(q.labels || {}).map(function (k) { return [k, lib(q.labels[k])]; }), 0, true)
        + '<p class="vm-kpi-d">Seuls les cas confirmés sont comptés comme cas (config/epidemiology.yaml, case_classes) ; probables et suspects sont comptés à part.</p>')
      + carte("Dates de rapportage", tableau("dates", [["Contrôle"], ["Valeur"]], [["Première date", dateFr((q.dates || {}).min)], ["Dernière date", dateFr((q.dates || {}).max)],
        ["Dates manquantes ou illisibles", nf((q.dates || {}).missing_or_unreadable)], ["Dates postérieures au fichier", nf((q.dates || {}).after_file_date)]], 0, true)) + "</div>";
    var hors = D.epi.care_outside_weeks;
    if (hors && (hors.admissions || hors.discharges)) h += note(nf(hors.admissions) + " admission(s) et " + nf(hors.discharges) + " sortie(s) portent une date située hors des semaines de rapportage du fichier : "
      + "elles sont comptées dans les totaux toutes semaines confondues, mais n'entrent dans aucune sélection de semaines.");
    if (D.epi.unmatched.length) h += carte("Unités du fichier non retrouvées dans le référentiel", tableau("unites_non_retrouvees",
      [["Niveau"], ["Province"], ["Zone"], ["Nom dans le fichier"], ["Statut"], ["Alertes", 1], ["Cas", 1], ["Nom le plus proche du référentiel"]],
      D.epi.unmatched.map(function (u) { u = u.slice(); u[0] = lib(u[0]); u[4] = lib(u[4]); return u; }))
      + '<p class="vm-kpi-d">Aucun rapprochement approximatif n\'est fait : une correspondance s\'ajoute à la main dans config/unit_aliases.csv.</p>');
  }
  h += carte("Mettre à jour le tableau de bord", '<pre class="vm-code">cd "$HOME/Documents/EPIDEMIC MOBILITY INTELLIGENCE PLATFORM"\npython -m src.epidemiology.alerts_import      # après le dépôt d\'une nouvelle liste linéaire\npython -m src.mobility.observed_flows         # après le dépôt d\'une nouvelle matrice de mobilité\npython -m src.network.road_network            # réseau routier et situation des villages\npython -m src.monitoring.dashboard_export     # met à jour les données et ouvre cette page</pre>'
    + '<p class="vm-kpi-d">La page fonctionne sans serveur et sans connexion : un double-clic sur app/index.html suffit pour la rouvrir.</p>');
  return h + note("Confidentialité : la liste linéaire reste dans data/raw sur cet ordinateur. Cette page ne contient que des comptes par zone, par aire et par semaine ; les noms, téléphones et adresses ne sont jamais lus. "
    + "Avant de diffuser un export, vérifier qu'il ne publie pas de petits effectifs par aire.");
}

/* ---------------------------------------------------------------- points d'entrée et de contrôle : activité, dispositif, alertes */
var PC_VUES = [["activite", "Activité de dépistage"], ["dispositif", "Dispositif et équipement des points"], ["alertes", "Alertes aux points"], ["emplacements", "Emplacements proposés d'après les flux"],
  ["qualite", "Qualité des données"]];
var PC_SYMPTOMES = {fever: "Fièvre", bloody_diarrhoea: "Diarrhée sanglante", headache: "Céphalées", rash: "Éruption", fatigue: "Fatigue intense", muscle_pain: "Douleurs musculaires et articulaires",
  abdominal_pain: "Douleurs abdominales", vomiting: "Vomissements"};
var PC_ZONES = {rattachee: "retrouvée dans le référentiel", alias: "rapprochée par une correspondance à confirmer", autre_province: "zone d'une autre province que celle de la feuille", ambigue: "nom ambigu",
  inconnue: "non retrouvée", absente: "non renseignée", hors_perimetre: "hors des provinces suivies"};
function pcSemaines(C, st) { var n = C.weeks.length, a = st.pcW0 == null ? 0 : +st.pcW0, b = st.pcW1 == null ? n - 1 : +st.pcW1; return {w0: Math.min(a, b), w1: Math.max(a, b), tout: Math.min(a, b) <= 0 && Math.max(a, b) >= n - 1}; }
function pcDans(st) { return function (r) { return (!st.province || r[0] === st.province) && (!st.zone || r[1] === st.zone); }; }
function pcPeriode(C, sem, reel) {             // toutes les semaines : dates réelles du fichier ; sinon, bornes des semaines choisies
  if (!C.weeks.length) return "";
  if (sem.tout && reel && reel.start) return "du " + dateFr(reel.start) + " au " + dateFr(reel.end);
  var fin = jour(C.weeks[sem.w1]); fin.setDate(fin.getDate() + 6);
  return "semaines du " + dateFr(C.weeks[sem.w0]) + " au " + fin.getDate() + " " + MOIS[fin.getMonth()] + " " + fin.getFullYear();
}
function momentFr(iso) { var g = new Date(iso), deux = function (n) { return String(n).padStart(2, "0"); }; return isNaN(g) ? String(iso || "") : g.getDate() + " " + MOIS[g.getMonth()] + " " + g.getFullYear() + " à " + deux(g.getHours()) + " h " + deux(g.getMinutes()); }
function pcAjoute(acc, r, colonnes, base) {    // somme chaque mesure renseignée ; une mesure jamais renseignée reste absente (pas zéro)
  acc.n = (acc.n || 0) + 1;
  colonnes.forEach(function (c, i) { var v = r[base + i]; if (v != null) acc[c] = (acc[c] || 0) + v; });
  return acc;
}
// taux : colonnes n_… et d_… de l'import, sommées sur les seules journées où la mesure et les passages sont tous deux renseignés
function pcTaux(acc, mesure) { return acc && acc["d_" + mesure] > 0 ? 100 * acc["n_" + mesure] / acc["d_" + mesure] : null; }
function pcActivite(D, st) {                    // activité de la sélection : total, par semaine, par zone, par point, par province
  var C = D.checkpoints, A = C.activity, sem = pcSemaines(C, st), dans = pcDans(st), cols = A.columns, base = 7;
  var r = {tot: {}, parSem: {}, parZone: {}, parPoint: {}, parProv: {}, jours: 0, sem: sem};
  A.rows.forEach(function (l) {
    if (!dans(l) || l[4] == null || l[4] < sem.w0 || l[4] > sem.w1) return;
    pcAjoute(r.tot, l, cols, base); r.jours += l[5] || 0;
    pcAjoute(r.parSem[l[4]] || (r.parSem[l[4]] = {}), l, cols, base);
    pcAjoute(r.parProv[l[0]] || (r.parProv[l[0]] = {}), l, cols, base);
    var kz = l[1] || "?" + l[0] + "|" + (l[2] || ""), z = r.parZone[kz] || (r.parZone[kz] = {id: l[1], prov: l[0], nom: l[2], points: {}, jours: 0});
    pcAjoute(z, l, cols, base); z.jours += l[5] || 0;
    var kp = kz + "|" + l[3], p = r.parPoint[kp] || (r.parPoint[kp] = {prov: l[0], zone: l[2], nom: l[3], jours: 0, w0: l[4], w1: l[4], base: 0, feuille: 0});
    pcAjoute(p, l, cols, base); p.jours += l[5] || 0; p.w0 = Math.min(p.w0, l[4]); p.w1 = Math.max(p.w1, l[4]); if (l[6]) p.feuille++; else p.base++;
    z.points[l[3]] = 1;
  });
  r.nPoints = Object.keys(r.parPoint).length;
  return r;
}
function pcAlertes(D, st) {
  var C = D.checkpoints, A = C.alerts, sem = pcSemaines(C, st), dans = pcDans(st), cols = A.columns, base = 6;
  var r = {tot: {}, parSem: {}, parZone: {}, parPoint: {}, parProv: {}, sansDate: 0, sem: sem};
  A.rows.forEach(function (l) {
    if (!dans(l)) return;
    if (l[5] == null) { if (!sem.tout) return; r.sansDate += l[base]; }
    else if (l[5] < sem.w0 || l[5] > sem.w1) return;
    pcAjoute(r.tot, l, cols, base);
    if (l[5] != null) pcAjoute(r.parSem[l[5]] || (r.parSem[l[5]] = {}), l, cols, base);
    pcAjoute(r.parProv[l[0]] || (r.parProv[l[0]] = {}), l, cols, base);
    var kz = l[1] || "?" + l[0] + "|" + (l[2] || "");
    pcAjoute(r.parZone[kz] || (r.parZone[kz] = {id: l[1], prov: l[0], nom: l[2]}), l, cols, base);
    pcAjoute(r.parPoint[kz + "|" + l[3]] || (r.parPoint[kz + "|" + l[3]] = {prov: l[0], zone: l[2], nom: l[3], nature: l[4]}), l, cols, base);
  });
  return r;
}
function pcRegistre(D, st) { var dans = function (p) { return (!st.province || p.p === st.province) && (!st.zone || p.z === st.zone); }; return D.checkpoints.registry.points.filter(dans); }
function pcSymboles(points, st) {               // points du registre qui ont des coordonnées, pour les cartes ; un clic sur un point ouvre sa fiche (état pcPoint)
  return points.filter(function (p) { return p.lon != null && p.lat != null && p.pc !== "hors des zones suivies"; })
    .map(function (p) {
      var s = {lon: p.lon, lat: p.lat, nom: p.n, categorie: p.cat || "catégorie non renseignée", nature: p.nat || "nature non renseignée", statut: p.st == null ? "statut non renseigné" : p.st ? "Activé" : "Non activé", actif: p.st === true};
      if (st) { s.clic = ["pcPoint", pcId(p)]; s.accent = st.pcPoint === pcId(p); s.titre = (p.n || "point non nommé") + " — " + s.categorie + ", " + s.nature + " — " + s.statut + " — cliquer pour voir l'équipement"; }
      return s; });
}
/* graphiques propres à cet onglet */
function courbesHebdo(isos, series, o) {       // series : [{nom, couleur, v: [valeur ou null par semaine]}] ; o : {titre, pct, dec : décimales de l'axe et des valeurs}
  if (!isos.length || !series.some(function (s) { return s.v.some(function (x) { return x != null; }); })) return note("Aucune donnée dans la sélection.");
  var W = 620, H = 250, m = {g: 56, d: 12, h: 12, b: 34}, t = isos.map(jour), dec = o.dec != null ? o.dec : (o.pct ? 1 : 0), decAxe = o.dec || 0;
  var x = d3.scaleTime().domain([d3.timeDay.offset(t[0], -4), d3.timeDay.offset(t[t.length - 1], 4)]).range([m.g, W - m.d]);
  var max = d3.max(series, function (s) { return d3.max(s.v, function (v) { return v == null ? 0 : v; }); }) || 1;
  var y = d3.scaleLinear().domain([0, max]).nice(5).range([H - m.b, m.h]);
  var s = '<svg viewBox="0 0 ' + W + " " + H + '" role="img" aria-label="' + esc(o.titre) + '" style="width:100%;max-width:820px;height:auto;display:block">';
  y.ticks(5).forEach(function (k) { s += '<line x1="' + m.g + '" x2="' + (W - m.d) + '" y1="' + y(k) + '" y2="' + y(k) + '" stroke="#e3e7ee"/><text x="' + (m.g - 6) + '" y="' + (y(k) + 4) + '" text-anchor="end" font-size="11" fill="#5b6675">' + nf(k, decAxe) + (o.pct ? " %" : "") + "</text>"; });
  x.ticks(d3.timeMonth.every(1)).forEach(function (k) { s += '<text x="' + x(k) + '" y="' + (H - m.b + 16) + '" text-anchor="middle" font-size="11" fill="#5b6675">' + MOIS[k.getMonth()] + "</text>"; });
  s += '<line x1="' + m.g + '" x2="' + (W - m.d) + '" y1="' + (H - m.b) + '" y2="' + (H - m.b) + '" stroke="#5b6675"/>';
  series.forEach(function (serie) {
    var pts = serie.v.map(function (v, i) { return {t: t[i], v: v, iso: isos[i]}; });
    s += '<path d="' + d3.line().defined(function (p) { return p.v != null; }).x(function (p) { return x(p.t); }).y(function (p) { return y(p.v); })(pts) + '" fill="none" stroke="' + serie.couleur + '" stroke-width="1.8"/>';
    pts.forEach(function (p) { if (p.v != null) s += '<circle cx="' + x(p.t) + '" cy="' + y(p.v) + '" r="2.6" fill="' + serie.couleur + '"><title>' + esc(serie.nom) + ", semaine du " + dateFr(p.iso) + " : " + nf(p.v, dec) + (o.pct ? " %" : "") + "</title></circle>"; });
  });
  s += '<text x="' + m.g + '" y="' + (H - 4) + '" font-size="11" fill="#5b6675">' + esc(o.titre) + "</text></svg>";
  return s + (series.length > 1 ? '<div class="vm-leg">' + series.map(function (q) { return '<span><i style="background:' + q.couleur + '"></i>' + esc(q.nom) + "</span>"; }).join("") + "</div>" : "");
}
function barresEmpilees(items, parts, o) {     // items : [{k, v: [une valeur par partie]}] ; parts : [[nom, couleur]]
  items = items.filter(function (i) { return somme(i.v, function (x) { return x; }) > 0; });
  if (!items.length) return note("Aucune donnée dans la sélection.");
  var W = 460, lh = 28, H = items.length * lh + 26, mg = Math.min(210, Math.max(104, 12 + 7 * d3.max(items, function (i) { return String(i.k).length; })));
  var x = d3.scaleLinear().domain([0, d3.max(items, function (i) { return somme(i.v, function (q) { return q; }); }) || 1]).range([mg, W - 70]);
  var s = '<svg viewBox="0 0 ' + W + " " + H + '" role="img" aria-label="' + esc(o.titre) + '" style="width:100%;max-width:560px;height:auto;display:block">';
  items.forEach(function (it, i) {
    var yy = i * lh + 4, x0 = mg, total = somme(it.v, function (q) { return q; });
    s += '<text x="' + (mg - 8) + '" y="' + (yy + 15) + '" text-anchor="end" font-size="12" fill="#1c2330">' + esc(it.k) + "</text>";
    it.v.forEach(function (v, j) {
      if (!(v > 0)) return;
      var l = x(v) - x(0);
      s += '<rect x="' + x0 + '" y="' + yy + '" width="' + Math.max(1, l) + '" height="20" fill="' + parts[j][1] + '" stroke="#fff" stroke-width=".6"><title>' + esc(it.k) + " — " + esc(parts[j][0]) + " : " + nf(v) + "</title></rect>";
      x0 += l;
    });
    s += '<text x="' + (x0 + 6) + '" y="' + (yy + 15) + '" font-size="12" fill="#5b6675">' + nf(total) + "</text>";
  });
  return s + '<text x="' + mg + '" y="' + (H - 4) + '" font-size="11" fill="#5b6675">' + esc(o.titre) + '</text></svg><div class="vm-leg">'
    + parts.map(function (p) { return '<span><i style="background:' + p[1] + '"></i>' + esc(p[0]) + "</span>"; }).join("") + "</div>";
}
function barresPct(items, o) {                 // items : [{k, n, d}] : n sur d valeurs renseignées
  items = items.filter(function (i) { return i.d > 0; });
  if (!items.length) return note("Aucune valeur renseignée dans la sélection.");
  var W = 520, lh = 28, H = items.length * lh + 26, mg = Math.min(230, Math.max(104, 12 + 7 * d3.max(items, function (i) { return String(i.k).length; })));
  var x = d3.scaleLinear().domain([0, 100]).range([mg, W - 158]);
  var s = '<svg viewBox="0 0 ' + W + " " + H + '" role="img" aria-label="' + esc(o.titre) + '" style="width:100%;max-width:640px;height:auto;display:block">';
  items.forEach(function (it, i) {
    var yy = i * lh + 4, p = 100 * it.n / it.d;
    s += '<text x="' + (mg - 8) + '" y="' + (yy + 15) + '" text-anchor="end" font-size="12" fill="#1c2330">' + esc(it.k) + '</text><rect x="' + mg + '" y="' + yy + '" width="' + (x(100) - mg) + '" height="20" fill="#eef1f6"/>'
      + '<rect x="' + mg + '" y="' + yy + '" width="' + Math.max(p > 0 ? 1 : 0, x(p) - mg) + '" height="20" fill="' + (o.couleur || "#1f4e9e") + '"/>'
      + '<text x="' + (x(100) + 6) + '" y="' + (yy + 15) + '" font-size="12" fill="#5b6675">' + nf(p, 0) + " %" + (o.sansDetail ? "" : " (" + nf(it.n) + " sur " + nf(it.d) + ")") + "</text>";
  });
  return s + '<text x="' + mg + '" y="' + (H - 4) + '" font-size="11" fill="#5b6675">' + esc(o.titre) + "</text></svg>";
}
function pyramide(groupes) {                   // [[tranche d'âge, hommes, femmes, sexe non renseigné]]
  if (!groupes || !groupes.length) return note("Aucune donnée dans la sélection.");
  var W = 460, lh = 24, H = groupes.length * lh + 34, c = W / 2, mg = 78, max = d3.max(groupes, function (g) { return Math.max(g[1], g[2]); }) || 1, l = d3.scaleLinear().domain([0, max]).range([0, c - mg - 40]);
  var s = '<svg viewBox="0 0 ' + W + " " + H + '" role="img" aria-label="Alertes par âge et par sexe" style="width:100%;max-width:560px;height:auto;display:block">';
  groupes.slice().reverse().forEach(function (g, i) {
    var yy = i * lh + 4;
    s += '<rect x="' + (c - mg - l(g[1])) + '" y="' + yy + '" width="' + l(g[1]) + '" height="18" fill="#1f4e9e"><title>' + esc(g[0]) + ", hommes : " + nf(g[1]) + "</title></rect>"
      + '<rect x="' + (c + mg) + '" y="' + yy + '" width="' + l(g[2]) + '" height="18" fill="#c1272d"><title>' + esc(g[0]) + ", femmes : " + nf(g[2]) + "</title></rect>"
      + '<text x="' + c + '" y="' + (yy + 13) + '" text-anchor="middle" font-size="11" fill="#1c2330">' + esc(g[0]) + "</text>"
      + '<text x="' + (c - mg - l(g[1]) - 4) + '" y="' + (yy + 13) + '" text-anchor="end" font-size="11" fill="#5b6675">' + nf(g[1]) + '</text><text x="' + (c + mg + l(g[2]) + 4) + '" y="' + (yy + 13) + '" font-size="11" fill="#5b6675">' + nf(g[2]) + "</text>";
  });
  return s + '<text x="' + (c - mg) + '" y="' + (H - 8) + '" text-anchor="end" font-size="11" fill="#1f4e9e">Hommes</text><text x="' + (c + mg) + '" y="' + (H - 8) + '" font-size="11" fill="#c1272d">Femmes</text></svg>';
}
function pcCompte(liste, cle) { var x = (liste || []).filter(function (l) { return l[0] === cle; })[0]; return x ? x[1] : 0; }
function pcSources(C) {
  var f = C.files || {}, noms = {registry: "registre", activity: "activité", alerts: "alertes"};
  return Object.keys(noms).filter(function (k) { return f[k]; }).map(function (k) { return noms[k] + " : " + f[k].file + " (fichier du " + dateFr(f[k].modified) + ")"; }).join(" ; ");
}
function pcVueActivite(D, st) {
  var C = D.checkpoints, A = C.activity;
  if (!A) return note("Base d'activité des points non trouvée (fichier « BD MOBILITE… ») : la déposer dans data/, puis lancer python -m src.surveillance.control_points.");
  var a = pcActivite(D, st), t = a.tot, sem = a.sem, q = A.quality || {}, idx = d3.range(sem.w0, sem.w1 + 1), isos = idx.map(function (i) { return C.weeks[i]; });
  var pct = function (v) { return v == null ? null : nf(v, 1) + " %"; }, depuis = q.unified_from ? dateFr(q.unified_from) : null;
  var h = kpis([
    {l: "Voyageurs passés", v: t.passed == null ? null : nf(t.passed), vide: "Non renseigné", d: t.passed_m != null ? nf(t.passed_m) + " hommes, " + nf(t.passed_f) + " femmes" : ""},
    {l: "Voyageurs dépistés", v: t.screened == null ? null : nf(t.screened), vide: "Non renseigné", d: pcTaux(t, "screened") == null ? "" : pct(pcTaux(t, "screened")) + " des passages"},
    {l: "Lavage des mains", v: t.washed == null ? null : nf(t.washed), vide: "Non renseigné", d: pcTaux(t, "washed") == null ? "" : pct(pcTaux(t, "washed")) + " des passages"},
    {l: "Voyageurs sensibilisés", v: t.sensitized == null ? null : nf(t.sensitized), vide: "Non renseigné", d: pcTaux(t, "sensitized") == null ? "" : pct(pcTaux(t, "sensitized")) + " des passages"},
    {l: "Refus de dépistage", v: t.refused_screening == null ? null : nf(t.refused_screening), vide: "Non renseigné", d: pcTaux(t, "refused_screening") == null ? "" : pct(pcTaux(t, "refused_screening")) + " des passages où le refus est renseigné", k: "#8a2f14"},
    {l: "Refus du lavage des mains", v: t.refused_washing == null ? null : nf(t.refused_washing), vide: "Non renseigné", d: pcTaux(t, "refused_washing") == null ? "" : pct(pcTaux(t, "refused_washing")) + " des passages où il est renseigné", k: "#8a2f14"},
    {l: "Alertes détectées, vivantes", v: t.alerts_alive == null ? null : nf(t.alerts_alive), vide: "Non renseigné", d: depuis ? "renseigné depuis le " + depuis : "", k: "#8a2f14"},
    {l: "Corps sans vie", v: t.bodies == null ? null : nf(t.bodies), vide: "Non renseigné", d: depuis ? "renseigné depuis le " + depuis : "", k: "#8a2f14"},
    {l: "Points ayant rapporté", v: nf(a.nPoints), d: nf(a.jours) + " journées de rapport", k: "#5b6675"},
    {l: "Zones de santé couvertes", v: nf(Object.keys(a.parZone).filter(function (k) { return a.parZone[k].id; }).length), d: "avec au moins un rapport", k: "#5b6675"}
  ]);
  h += note("Activité quotidienne rapportée par les points d'entrée et de contrôle, " + pcPeriode(C, sem, q.period) + ". Source : " + pcSources({files: {activity: C.files.activity}}) + ". "
    + (depuis ? "À partir du " + depuis + ", les totaux viennent de la base commune à toutes les coordinations ; avant, des feuilles provinciales. Refus, alertes et corps sans vie ne sont renseignés que dans la base commune et dans les feuilles détaillées. " : "")
    + "Une cellule vide reste manquante : elle n'est jamais comptée zéro. Les taux sont calculés sur les seules journées où les deux valeurs sont renseignées. Un voyageur qui passe par plusieurs points est compté à chacun.");
  var serie = function (f) { return idx.map(function (i) { var s = a.parSem[i]; return s ? f(s) : null; }); };
  h += '<div class="vm-grid2">' + carte("Voyageurs passés et dépistés par semaine", courbesHebdo(isos, [{nom: "Voyageurs passés", couleur: "#1f4e9e", v: serie(function (s) { return s.passed == null ? null : s.passed; })},
        {nom: "Voyageurs dépistés", couleur: "#e08a3c", v: serie(function (s) { return s.screened == null ? null : s.screened; })}], {titre: "Voyageurs par semaine"}))
    + carte("Dépistage, lavage des mains et sensibilisation par semaine", courbesHebdo(isos, [{nom: "Dépistés", couleur: "#e08a3c", v: serie(function (s) { return pcTaux(s, "screened"); })},
        {nom: "Lavage des mains", couleur: "#2e8b57", v: serie(function (s) { return pcTaux(s, "washed"); })}, {nom: "Sensibilisés", couleur: "#6a51a3", v: serie(function (s) { return pcTaux(s, "sensitized"); })}],
        {titre: "Part des voyageurs passés (%)", pct: true})) + "</div>";
  h += '<div class="vm-grid2">' + carte("Refus par semaine", courbesHebdo(isos, [{nom: "Refus de dépistage", couleur: "#8a2f14", v: serie(function (s) { return s.refused_screening == null ? null : s.refused_screening; })},
        {nom: "Refus du lavage des mains", couleur: "#d9b92e", v: serie(function (s) { return s.refused_washing == null ? null : s.refused_washing; })}], {titre: "Refus par semaine"}))
    + carte("Alertes détectées et corps sans vie par semaine", courbesHebdo(isos, [{nom: "Alertes vivantes", couleur: "#c1272d", v: serie(function (s) { return s.alerts_alive == null ? null : s.alerts_alive; })},
        {nom: "Corps sans vie", couleur: "#1c2330", v: serie(function (s) { return s.bodies == null ? null : s.bodies; })}], {titre: "Alertes et corps sans vie comptés par les points"})) + "</div>";
  var rapports = carte("Points ayant rapporté par semaine", courbesHebdo(isos, [{nom: "Points", couleur: "#5b6675", v: serie(function (s) { return s.n; })}], {titre: "Points avec au moins un rapport dans la semaine"}));
  if (t.completeness_n > 0) {                   // complétude et promptitude : la feuille qui les tient
    rapports += carte("Complétude et promptitude des rapports", courbesHebdo(isos, [{nom: "Complétude", couleur: "#1f4e9e", v: serie(function (s) { return s.completeness_n > 0 ? 100 * s.completeness / s.completeness_n : null; })},
        {nom: "Promptitude", couleur: "#2e8b57", v: serie(function (s) { return s.completeness_n > 0 && s.timeliness != null ? 100 * s.timeliness / s.completeness_n : null; })}], {titre: "Part des rapports attendus (%)", pct: true})
      + '<p class="vm-kpi-d">Indicateurs tenus dans la feuille de l\'Ituri seulement : ' + nf(100 * t.completeness / t.completeness_n, 1) + " % de complétude et " + nf(100 * (t.timeliness || 0) / t.completeness_n, 1)
      + " % de promptitude sur " + nf(t.completeness_n) + " rapports attendus dans la sélection.</p>");
  }
  h += '<div class="vm-grid2">' + rapports + "</div>";
  // carte par zone
  var mesure = st.pcMesure || "passed", mesures = [["passed", "Voyageurs passés"], ["taux", "Taux de dépistage"], ["lavage", "Lavage des mains"], ["refus", "Refus de dépistage"], ["alertes", "Alertes et corps sans vie"]];
  var zonesP = zoneIds(D, {province: st.province, zone: ""}), aP = pcActivite(D, {province: st.province, zone: "", pcW0: st.pcW0, pcW1: st.pcW1}), valeurs = {};
  zonesP.forEach(function (id) {                // toute la province reste visible : la zone choisie est cerclée
    var z = aP.parZone[id];
    valeurs[id] = !z ? null : mesure === "passed" ? (z.passed == null ? null : z.passed) : mesure === "taux" ? pcTaux(z, "screened") : mesure === "lavage" ? pcTaux(z, "washed") : mesure === "refus" ? pcTaux(z, "refused_screening")
      : (z.alerts_alive == null && z.bodies == null ? null : (z.alerts_alive || 0) + (z.bodies || 0));
  });
  var estPct = mesure === "taux" || mesure === "lavage" || mesure === "refus", libelle = mesures.filter(function (m) { return m[0] === mesure; })[0][1] + (estPct ? " (%)" : "");
  var symboles = C.registry ? pcSymboles(pcRegistre(D, {province: st.province, zone: ""}), st) : [];
  h += '<div class="vm-grid32">' + carte("Carte de l'activité par zone de santé", choix("pcMesure", mesure, mesures)
      + carteZones(D, {ids: zonesP, valeurs: valeurs, libelle: libelle, fmt: function (v) { return estPct ? nf(v, 1) + " %" : nf(v); }, accent: st.zone || null, points: symboles})
      + '<p class="vm-kpi-d">Zone grisée : aucun rapport dans la période. Les symboles sont les points du registre qui ont des coordonnées (' + nf(symboles.length) + ") ; cliquer sur un point pour voir son équipement.</p>" + pcFicheSous(D, st))
    + carte("Voyageurs passés par province", barresH(Object.keys(a.parProv).map(function (p) { return {k: p, v: a.parProv[p].passed || 0}; }).sort(function (x, y) { return y.v - x.v; }), {titre: "Voyageurs passés"})
      + '<h2 style="margin-top:14px">Voyageurs passés par sexe</h2>' + (t.passed_m != null ? barresH([{k: "Hommes", v: t.passed_m}, {k: "Femmes", v: t.passed_f || 0}], {titre: "Journées où le sexe est renseigné"}) : note("Sexe non renseigné dans la sélection."))) + "</div>";
  var points = Object.keys(a.parPoint).map(function (k) { return a.parPoint[k]; });
  h += '<div class="vm-grid2">' + carte("Points les plus fréquentés", barresH(points.filter(function (p) { return p.passed > 0; }).sort(function (x, y) { return y.passed - x.passed; }).slice(0, 15)
        .map(function (p) { return {k: p.nom || "point non nommé", v: p.passed}; }), {titre: "Voyageurs passés, 15 premiers points"}))
    + carte("Refus de dépistage les plus nombreux", barresH(points.filter(function (p) { return p.refused_screening > 0; }).sort(function (x, y) { return y.refused_screening - x.refused_screening; }).slice(0, 15)
        .map(function (p) { return {k: p.nom || "point non nommé", v: p.refused_screening}; }), {titre: "Refus de dépistage, 15 premiers points"})) + "</div>";
  // détail par sens et par âge (feuilles détaillées)
  var dC = A.detail_columns, det = {};
  A.detail.forEach(function (l) { if ((st.province && l[0] !== st.province) || l[1] == null || l[1] < sem.w0 || l[1] > sem.w1) return; pcAjoute(det, l, dC, 2); });
  if (!st.zone && det.passed_in != null) {
    var dq = (q.detail || {}), per = dq.period ? "du " + dateFr(dq.period.start) + " au " + dateFr(dq.period.end) : "";
    h += '<div class="vm-grid2">' + carte("Entrées et sorties", barresH([{k: "Entrées", v: det.passed_in || 0}, {k: "Sorties", v: det.passed_out || 0}], {titre: "Voyageurs passés selon le sens"})
        + '<p class="vm-kpi-d">Détail tenu dans les feuilles de ' + esc((dq.provinces || []).join(", ")) + " (" + per + ") : il ne couvre ni l'Ituri ni le Bas-Uele, et n'est pas comparable aux totaux ci-dessus.</p>")
      + carte("Enfants de moins de 5 ans", barresH([{k: "Moins de 5 ans", v: det.passed_under5 || 0}, {k: "5 ans et plus", v: det.passed_over5 || 0}], {titre: "Voyageurs passés selon l'âge"})
        + '<p class="vm-kpi-d">' + nf(det.passed_under5 + det.passed_over5 > 0 ? 100 * det.passed_under5 / (det.passed_under5 + det.passed_over5) : null, 1) + " % des voyageurs de ces feuilles ont moins de 5 ans.</p>") + "</div>";
  }
  var zones = Object.keys(a.parZone).map(function (k) { return a.parZone[k]; });
  h += carte("Tableau de l'activité par zone de santé", tableau("pc_activite_zones", [["Province"], ["Zone de santé"], ["Points", 1], ["Journées de rapport", 1], ["Voyageurs passés", 1], ["Dépistés", 1], ["Taux de dépistage (%)", 1, 1],
      ["Lavage des mains (%)", 1, 1], ["Sensibilisés (%)", 1, 1], ["Refus de dépistage", 1], ["Alertes vivantes", 1], ["Corps sans vie", 1]],
    zones.map(function (z) { return [z.prov, (z.nom || "zone non renseignée") + (z.id ? "" : " (non retrouvée dans le référentiel)"), Object.keys(z.points).length, z.jours, z.passed, z.screened, pcTaux(z, "screened"), pcTaux(z, "washed"),
      pcTaux(z, "sensitized"), z.refused_screening, z.alerts_alive, z.bodies]; }).sort(decroissant(function (r) { return r[4]; }))));
  h += carte("Tableau de l'activité par point", tableau("pc_activite_points", [["Province"], ["Zone de santé"], ["Point"], ["Première semaine"], ["Dernière semaine"], ["Journées de rapport", 1], ["Voyageurs passés", 1], ["Dépistés", 1],
      ["Taux de dépistage (%)", 1, 1], ["Lavage des mains (%)", 1, 1], ["Refus de dépistage", 1], ["Alertes vivantes", 1], ["Corps sans vie", 1]],
    points.map(function (p) { return [p.prov, p.zone, p.nom, dateFr(C.weeks[p.w0]), dateFr(C.weeks[p.w1]), p.jours, p.passed, p.screened, pcTaux(p, "screened"), pcTaux(p, "washed"), p.refused_screening, p.alerts_alive, p.bodies]; })
      .sort(decroissant(function (r) { return r[6]; })), 60));
  return h;
}
function pcVueDispositif(D, st) {
  var C = D.checkpoints, R = C.registry;
  if (!R) return note("Cartographie des points non trouvée (fichier « CARTOGRAPHIE… ») : la déposer dans data/, puis lancer python -m src.surveillance.control_points.");
  var pts = pcRegistre(D, st), n = function (f) { return pts.filter(f).length; }, oui = function (c) { return n(function (p) { return p[c] === true; }); }, connu = function (c) { return n(function (p) { return p[c] != null; }); };
  var part = function (c) { return connu(c) ? nf(100 * oui(c) / connu(c), 0) + " % des " + nf(connu(c)) + " renseignés" : "non renseigné"; }, syn = R.synthesis || {};
  var h = kpis([
    {l: "Points recensés", v: nf(pts.length), d: nf(n(function (p) { return p.nat === "PoE"; })) + " PoE · " + nf(n(function (p) { return p.nat === "PoC"; })) + " PoC"},
    {l: "Points activés", v: nf(oui("st")), d: part("st")},
    {l: "Points non activés", v: nf(n(function (p) { return p.st === false; })), d: nf(n(function (p) { return p.st == null; })) + " sans statut", k: "#5b6675"},
    {l: "Cabane construite", v: connu("cab") ? nf(oui("cab")) : null, vide: "Non renseigné", d: part("cab")},
    {l: "Briefing réalisé", v: connu("bri") ? nf(oui("bri")) : null, vide: "Non renseigné", d: part("bri")},
    {l: "Kit d'activation doté", v: connu("kit") ? nf(oui("kit")) : null, vide: "Non renseigné", d: part("kit")},
    {l: "Tablette", v: connu("tab") ? nf(oui("tab")) : null, vide: "Non renseigné", d: part("tab"), k: "#5b6675"},
    {l: "Starlink", v: connu("sl") ? nf(oui("sl")) : null, vide: "Non renseigné", d: part("sl"), k: "#5b6675"},
    {l: "Kit photovoltaïque", v: connu("sol") ? nf(oui("sol")) : null, vide: "Non renseigné", d: part("sol"), k: "#5b6675"},
    {l: "Avec coordonnées", v: nf(n(function (p) { return p.lon != null; })), d: nf(n(function (p) { return p.pc === "dans la zone déclarée"; })) + " dans la zone déclarée", k: "#5b6675"}
  ]);
  h += note("Registre des points d'entrée (PoE) et de contrôle (PoC) tenu par les coordinations provinciales. Source : " + pcSources({files: {registry: C.files.registry}}) + ". Chaque point distinct compte une fois ("
    + nf(R.rows_read) + " lignes lues, " + nf(R.rows_merged) + " répétitions réunies). La liste de synthèse du même classeur annonce " + nf(syn.points) + " points (" + nf(syn.poe) + " PoE, " + nf(syn.poc) + " PoC) pour "
    + Object.keys(syn.by_province || {}).length + " provinces ; les feuilles provinciales en décrivent davantage (" + nf(syn.only_in_sheets) + " points absents de la synthèse), et le statut diffère entre les deux pour " + nf(syn.status_differs)
    + " point(s) : le statut de la feuille provinciale est affiché. " + nf(R.outside) + " points d'une province non suivie ne sont pas comptés ici. Un indicateur vide dans le classeur reste « non renseigné ».");
  var zonesP = zoneIds(D, {province: st.province, zone: ""}), tous = pcRegistre(D, {province: st.province, zone: ""}), vue = st.pcCarte || "points", parZone = {};
  tous.forEach(function (p) { if (!p.z) return; var z = parZone[p.z] || (parZone[p.z] = {n: 0, act: 0, connus: 0}); z.n++; if (p.st != null) z.connus++; if (p.st === true) z.act++; });
  var valeurs = {};
  zonesP.forEach(function (id) { var z = parZone[id]; valeurs[id] = vue === "points" ? (z ? z.n : 0) : vue === "actifs" ? (z ? z.act : 0) : (z && z.connus ? 100 * z.act / z.connus : null); });
  var symboles = pcSymboles(tous, st), provs = d3.rollups(pts, function (g) { return [g.filter(function (p) { return p.st === true; }).length, g.filter(function (p) { return p.st === false; }).length, g.filter(function (p) { return p.st == null; }).length]; },
    function (p) { return p.p; }).map(function (r) { return {k: r[0], v: r[1]}; }).sort(function (x, y) { return somme(y.v, function (q) { return q; }) - somme(x.v, function (q) { return q; }); });
  h += pcBlocEquipement(D, st, pts);
  h += '<div class="vm-grid32">' + carte("Carte des points par zone de santé", choix("pcCarte", vue, [["points", "Points recensés"], ["actifs", "Points activés"], ["part", "Part activée"]])
      + carteZones(D, {ids: zonesP, valeurs: valeurs, libelle: {points: "Points recensés", actifs: "Points activés", part: "Part des points activés (%)"}[vue], fmt: function (v) { return vue === "part" ? nf(v, 0) + " %" : nf(v); },
          accent: st.zone || null, points: symboles})
      + '<p class="vm-kpi-d">' + nf(symboles.length) + " points ont des coordonnées lisibles et sont placés sur la carte ; les autres ne sont comptés que dans leur zone de santé. "
      + nf(tous.filter(function (p) { return !p.z; }).length) + " point(s) dont la zone n'est pas retrouvée dans le référentiel ne sont sur aucune zone. Cliquer sur un point pour voir son équipement.</p>" + pcFicheSous(D, st))
    + carte("Statut par province", barresEmpilees(provs, [["Activé", "#2e8b57"], ["Non activé", "#c9ced6"], ["Statut non renseigné", "#f2e3a0"]], {titre: "Nombre de points"})) + "</div>";
  var cat = d3.rollups(pts, function (g) { return [g.filter(function (p) { return p.st === true; }).length, g.filter(function (p) { return p.st !== true; }).length]; }, function (p) { return p.cg || "non renseignée"; })
    .map(function (r) { return {k: r[0], v: r[1]}; }).sort(function (x, y) { return somme(y.v, function (q) { return q; }) - somme(x.v, function (q) { return q; }); });
  h += '<div class="vm-grid2">' + carte("Équipement des points", barresPct([["Activé", "st"], ["Briefing réalisé", "bri"], ["Kit d'activation doté", "kit"], ["Cabane construite", "cab"], ["Tablette", "tab"], ["Kit photovoltaïque", "sol"], ["Starlink", "sl"]]
        .map(function (c) { return {k: c[0], n: oui(c[1]), d: connu(c[1])}; }), {titre: "Part des points dont l'indicateur est renseigné"}))
    + carte("Points par catégorie", barresEmpilees(cat, [["Activé", "#2e8b57"], ["Non activé ou sans statut", "#c9ced6"]], {titre: "Nombre de points"})) + "</div>";
  var mois = d3.rollups(pts.filter(function (p) { return p.act; }), function (g) { return g.length; }, function (p) { return p.act.slice(0, 7); }).sort(function (x, y) { return x[0] < y[0] ? -1 : 1; });
  var ptf = d3.rollups(pts.filter(function (p) { return p.ptf; }), function (g) { return g.length; }, function (p) { return p.ptf.toUpperCase(); }).map(function (r) { return {k: r[0], v: r[1]}; }).sort(function (x, y) { return y.v - x.v; });
  h += '<div class="vm-grid2">' + carte("Activations par mois", mois.length ? barresH(mois.map(function (m) { return {k: moisFr(m[0]), v: m[1]}; }), {titre: "Points dont la date d'activation est renseignée (" + nf(d3.sum(mois, function (m) { return m[1]; })) + ")"})
        : note("Aucune date d'activation renseignée dans la sélection."))
    + carte("Partenaires d'appui", ptf.length ? barresH(ptf, {titre: "Points dont le partenaire est renseigné"}) : note("Aucun partenaire renseigné dans la sélection.")) + "</div>";
  var on = function (v) { return v == null ? null : v ? "oui" : "non"; };
  h += carte("Tableau du registre des points", tableau("pc_registre", [["Province"], ["Zone de santé"], ["Aire de santé"], ["Point"], ["Catégorie"], ["Nature"], ["Activé"], ["Cabane"], ["Briefing"], ["Kit"], ["Tablette"], ["Starlink"], ["Photovoltaïque"],
      ["Date d'activation"], ["Partenaire"], ["Coordonnées"], ["Dans la synthèse"]],
    pts.map(function (p) { return [p.p, (p.zn || "non renseignée") + (p.z ? "" : " (non retrouvée)"), p.as, p.n, p.cat, p.nat, on(p.st), on(p.cab), on(p.bri), on(p.kit), on(p.tab), on(p.sl), on(p.sol), p.act ? dateFr(p.act) : p.actn, p.ptf,
      p.lon == null ? (p.cs === "illisible" ? "illisibles" : null) : (p.pc || "lues"), on(p.syn)]; }), 80)
    + '<p class="vm-kpi-d">Coordonnées : « dans la zone déclarée » ou « dans une autre zone » d\'après les limites des zones de santé ; « — » quand le classeur n\'en donne pas.</p>');
  return h;
}
function pcVueAlertes(D, st) {
  var C = D.checkpoints, A = C.alerts;
  if (!A) return note("Liste des alertes aux points non trouvée (fichier « LISTE LINEAIRE ALERTE… ») : la déposer dans data/, puis lancer python -m src.surveillance.control_points.");
  var a = pcAlertes(D, st), t = a.tot, sem = a.sem, idx = d3.range(sem.w0, sem.w1 + 1), isos = idx.map(function (i) { return C.weeks[i]; }), z0 = function (v) { return v || 0; }, q = A.quality || {};
  var de = function (v) { return t.alerts ? nf(100 * z0(v) / t.alerts, 1) + " % des alertes" : ""; };
  var h = kpis([
    {l: "Alertes aux points", v: nf(z0(t.alerts)), d: "personnes vivantes ou décédées signalées", k: "#8a2f14"},
    {l: "Vivantes", v: nf(z0(t.alive)), d: de(t.alive)},
    {l: "Décédées", v: nf(z0(t.deceased)), d: de(t.deceased), k: "#1c2330"},
    {l: "Validées au dépistage secondaire", v: nf(z0(t.validated)), d: de(t.validated)},
    {l: "Référées", v: nf(z0(t.referred)), d: de(t.referred)},
    {l: "Prélevées", v: nf(z0(t.sampled)), d: de(t.sampled)},
    {l: "Résultats positifs", v: nf(z0(t.positive)), d: t.sampled ? nf(100 * z0(t.positive) / t.sampled, 1) + " % des prélevées" : "", k: "#c1272d"},
    {l: "Résultats négatifs", v: nf(z0(t.negative)), d: t.sampled ? nf(100 * z0(t.negative) / t.sampled, 1) + " % des prélevées" : "", k: "#2e8b57"},
    {l: "Résultats en attente", v: nf(z0(t.pending)), d: t.sampled ? nf(100 * z0(t.pending) / t.sampled, 1) + " % des prélevées" : "", k: "#5b6675"},
    {l: "Trafic international", v: nf(z0(t.international)), d: de(t.international), k: "#5b6675"}
  ]);
  h += note("Alertes détectées aux points d'entrée et de contrôle, " + pcPeriode(C, sem) + ". Source : " + pcSources({files: {alerts: C.files.alerts}}) + ". La liste est nominative : seuls des comptes sont repris ici, "
    + "aucun nom, téléphone, identifiant ni lieu de résidence. " + nf(q.identical_rows_dropped) + " ligne(s) strictement répétée(s) ne sont comptées qu'une fois. Les résultats « en attente » sont ceux du fichier à sa date. "
    + "Cette liste est distincte de la liste linéaire des alertes exportée de DHIS2 : les deux ne s'additionnent pas.");
  var serie = function (c) { return idx.map(function (i) { var s = a.parSem[i]; return s ? z0(s[c]) : 0; }); };
  h += '<div class="vm-grid2">' + carte("Alertes par semaine", courbesHebdo(isos, [{nom: "Vivantes", couleur: "#1f4e9e", v: serie("alive")}, {nom: "Décédées", couleur: "#1c2330", v: serie("deceased")}], {titre: "Alertes par semaine, selon l'état de la personne"}))
    + carte("Prélèvements et résultats par semaine", courbesHebdo(isos, [{nom: "Prélevées", couleur: "#5b6675", v: serie("sampled")}, {nom: "Positifs", couleur: "#c1272d", v: serie("positive")}, {nom: "Négatifs", couleur: "#2e8b57", v: serie("negative")}],
        {titre: "Alertes prélevées et résultats rendus"})) + "</div>";
  var zonesP = zoneIds(D, {province: st.province, zone: ""}), aP = pcAlertes(D, {province: st.province, zone: "", pcW0: st.pcW0, pcW1: st.pcW1}), vue = st.pcAlerte || "alerts", valeurs = {};
  zonesP.forEach(function (id) { var z = aP.parZone[id]; valeurs[id] = z ? z0(z[vue]) : 0; });
  var symboles = C.registry ? pcSymboles(pcRegistre(D, {province: st.province, zone: ""}), st) : [];
  h += '<div class="vm-grid32">' + carte("Carte des alertes par zone de santé", choix("pcAlerte", vue, [["alerts", "Alertes"], ["deceased", "Décédées"], ["positive", "Positifs"]])
      + carteZones(D, {ids: zonesP, valeurs: valeurs, libelle: {alerts: "Alertes aux points", deceased: "Alertes décédées", positive: "Résultats positifs"}[vue], accent: st.zone || null, points: symboles})
      + (q.unmatched_zones && q.unmatched_zones.length ? '<p class="vm-kpi-d">' + nf(d3.sum(q.unmatched_zones, function (u) { return u[2]; })) + " alerte(s) dont la zone n'est pas retrouvée dans le référentiel ne sont sur aucune zone ; elles restent dans les totaux.</p>" : "")
      + pcFicheSous(D, st))
    + carte("Alertes par province", barresEmpilees(Object.keys(a.parProv).map(function (p) { return {k: p, v: [z0(a.parProv[p].alive), z0(a.parProv[p].deceased), z0(a.parProv[p].alerts) - z0(a.parProv[p].alive) - z0(a.parProv[p].deceased)]}; })
        .sort(function (x, y) { return somme(y.v, function (v) { return v; }) - somme(x.v, function (v) { return v; }); }), [["Vivantes", "#1f4e9e"], ["Décédées", "#1c2330"], ["État non renseigné", "#c9ced6"]], {titre: "Nombre d'alertes"})) + "</div>";
  var points = Object.keys(a.parPoint).map(function (k) { return a.parPoint[k]; }), zones = Object.keys(a.parZone).map(function (k) { return a.parZone[k]; });
  h += carte("Points qui ont signalé le plus d'alertes", barresEmpilees(points.slice().sort(function (x, y) { return z0(y.alerts) - z0(x.alerts); }).slice(0, 15)
      .map(function (p) { return {k: p.nom || "point non nommé", v: [z0(p.alive), z0(p.deceased), z0(p.alerts) - z0(p.alive) - z0(p.deceased)]}; }), [["Vivantes", "#1f4e9e"], ["Décédées", "#1c2330"], ["État non renseigné", "#c9ced6"]], {titre: "Alertes, 15 premiers points"}));
  // répartitions : ensemble du fichier ou province, jamais une zone seule (effectifs trop faibles)
  var R = st.province ? (A.distributions.by_province || {})[st.province] : A.distributions.all;
  if (st.zone || !sem.tout) h += note("Les répartitions par âge, sexe, signes et résultats ne sont présentées que pour toutes les semaines, à l'échelle d'une province ou de l'ensemble : à l'échelle d'une zone ou de quelques semaines, les effectifs sont trop faibles.");
  else if (R) {
    var sy = R.symptoms.map(function (s) { return {k: PC_SYMPTOMES[s[0]] || s[0], n: s[1], d: s[1] + s[2]}; }).sort(function (x, y) { return y.n / (y.d || 1) - x.n / (x.d || 1); });
    var paires = function (l) { return (l || []).map(function (x) { return {k: x[0], v: x[1]}; }); }, T = R.temperature || {};
    h += '<div class="vm-grid2">' + carte("Alertes par âge et par sexe", pyramide(R.age_groups)
        + '<p class="vm-kpi-d">Âge médian : ' + nf(R.age_median, 0) + " ans (" + nf(R.age_known) + " âges renseignés). Sexe : " + nf(pcCompte(R.sex, "M")) + " hommes, " + nf(pcCompte(R.sex, "F")) + " femmes.</p>")
      + carte("Signes relevés", barresPct(sy, {titre: "Part des alertes où le signe est renseigné", couleur: "#8a2f14"})
        + '<p class="vm-kpi-d">Température mesurée pour ' + nf(T.measured) + " alertes : " + nf(T.at_or_above_threshold) + " à " + nf(T.fever_threshold, 1) + " °C ou plus, médiane " + nf(T.median, 1) + " °C.</p>") + "</div>";
    h += '<div class="vm-grid2">' + carte("Résultat selon l'état de la personne", barresEmpilees((R.result_by_vital || []).map(function (l) { return {k: l[0], v: [l[1], l[2], l[3], l[4]]}; }),
          [["Positif", "#c1272d"], ["Négatif", "#2e8b57"], ["En attente", "#d9b92e"], ["Non prélevée ou sans résultat", "#c9ced6"]], {titre: "Nombre d'alertes"})
        + '<h2 style="margin-top:14px">Suites données</h2>' + barresPct([["Isolée", R.isolated], ["Validée au dépistage secondaire", R.validated], ["Référée", R.referred], ["Prélevée", R.sampled]]
          .map(function (c) { return {k: c[0], n: pcCompte(c[1], "oui"), d: pcCompte(c[1], "oui") + pcCompte(c[1], "non")}; }), {titre: "Part des alertes où la suite est renseignée"}))
      + carte("Mouvement, trafic et transport", barresH(paires(R.movement).concat(paires(R.traffic)).filter(function (x) { return x.k !== "non renseigné"; }), {titre: "Sens du passage et type de trafic"})
        + '<h2 style="margin-top:14px">Moyen de transport</h2>' + barresH(paires(R.transport).filter(function (x) { return x.k !== "non renseigné"; }), {titre: "Alertes où le moyen de transport est renseigné"})
        + '<p class="vm-kpi-d">Moyen de transport non renseigné pour ' + nf(pcCompte(R.transport, "non renseigné")) + " alertes sur " + nf(R.alerts) + ".</p>") + "</div>";
    var libre = function (o, titre) { return carte(titre, (o.values.length ? barresH(o.values.slice(0, 12).map(function (x) { return {k: x[0], v: x[1]}; }), {titre: "Nombre d'alertes"}) : note("Aucune valeur citée au moins " + nf(C.small_count) + " fois."))
      + '<p class="vm-kpi-d">Texte libre : seules les valeurs citées au moins ' + nf(C.small_count) + " fois sont montrées ; " + nf(o.others) + " alerte(s) portent " + nf(o.distinct_others) + " autres valeurs, " + nf(o.missing) + " ne sont pas renseignées.</p>"); };
    h += '<div class="vm-grid2">' + libre(R.origins, "Provenances les plus citées") + libre(R.destinations, "Destinations les plus citées") + "</div>" + libre(R.referral_places, "Lieux de référence les plus cités");
  }
  h += carte("Tableau des alertes par zone de santé", tableau("pc_alertes_zones", [["Province"], ["Zone de santé"], ["Alertes", 1], ["Vivantes", 1], ["Décédées", 1], ["Validées", 1], ["Référées", 1], ["Prélevées", 1], ["Positifs", 1], ["Négatifs", 1], ["En attente", 1]],
    zones.map(function (z) { return [z.prov, (z.nom || "zone non renseignée") + (z.id ? "" : " (non retrouvée dans le référentiel)"), z0(z.alerts), z0(z.alive), z0(z.deceased), z0(z.validated), z0(z.referred), z0(z.sampled), z0(z.positive), z0(z.negative), z0(z.pending)]; })
      .sort(decroissant(function (r) { return r[2]; }))));
  h += carte("Tableau des alertes par point", tableau("pc_alertes_points", [["Province"], ["Zone de santé"], ["Point"], ["Nature"], ["Alertes", 1], ["Vivantes", 1], ["Décédées", 1], ["Validées", 1], ["Prélevées", 1], ["Positifs", 1], ["En attente", 1]],
    points.map(function (p) { return [p.prov, p.zone, p.nom, p.nature, z0(p.alerts), z0(p.alive), z0(p.deceased), z0(p.validated), z0(p.sampled), z0(p.positive), z0(p.pending)]; }).sort(decroissant(function (r) { return r[4]; })), 60));
  return h;
}
function pcVueQualite(D) {
  var C = D.checkpoints, R = C.registry, A = C.activity, L = C.alerts, h = "", paires = function (o) { return Object.keys(o || {}).map(function (k) { return [PC_ZONES[k] || k, o[k]]; }); };
  h += carte("Fichiers lus", tableau("pc_fichiers", [["Contenu"], ["Fichier"], ["Date du fichier"]], [["Registre des points", "registry"], ["Activité quotidienne", "activity"], ["Alertes aux points", "alerts"]]
      .map(function (f) { var x = (C.files || {})[f[1]]; return [f[0], x ? x.file : "non trouvé", x ? dateFr(x.modified) : null]; }), 0, true)
    + '<p class="vm-kpi-d">Les classeurs sont lus là où ils ont été déposés ; ils ne sont ni déplacés ni modifiés. Import : python -m src.surveillance.control_points (dernier passage le ' + esc(momentFr(C.generated_at)) + ").</p>");
  if (A) {
    var q = A.quality || {};
    h += carte("Activité quotidienne : lecture des feuilles", tableau("pc_q_feuilles", [["Feuille"], ["Forme"], ["Lignes datées", 1], ["Cellules de texte dans une colonne de nombres", 1], ["Total écrit différent du détail", 1], ["Total sans détail, non repris", 1], ["Erreur"]], A.sheets, 0, true)
      + '<p class="vm-kpi-d">Un texte dans une colonne de nombres (« ND », « RAS », tiret) reste manquant. Quand un total écrit diffère de la somme des hommes et des femmes, le détail fait foi.</p>');
    h += carte("Activité quotidienne : contrôles", tableau("pc_q_activite", [["Contrôle"], ["Lignes", 1]], [
      ["Lignes datées lues, toutes feuilles", q.rows_read], ["Lignes strictement répétées dans une feuille, comptées une fois", q.identical_rows_dropped],
      ["Lignes des feuilles provinciales à partir du " + dateFr(q.unified_from) + ", mises de côté au profit de la base commune", q.provincial_rows_set_aside],
      ["Lignes retenues dans les totaux", q.rows_in_totals], ["Même jour et même point écrits deux fois avec des valeurs différentes (gardées, à vérifier)", q.same_day_same_point_different_values],
      ["Lignes sans nom de point", q.rows_without_point], ["Lignes rangées dans la feuille d'une autre province que celle de leur zone", (q.misplaced_rows || {}).total],
      ["Passages repris du total écrit, faute de détail hommes et femmes", (q.rows_using_declared_total || {}).passed], ["Points distincts", q.points], ["Points retrouvés dans le registre (même province, même nom)", q.points_found_in_registry]], 0, true));
    h += carte("Base commune et feuilles provinciales : mêmes journées, mêmes points", tableau("pc_q_recouvrement", [["Province"], ["Journées de point dans les deux", 1], ["Total de passages identique", 1], ["Passages, base commune", 1], ["Passages, feuille provinciale", 1]],
      Object.keys(q.overlap || {}).map(function (p) { var o = q.overlap[p]; return [p, o.point_days_in_both, o.same_passed_total, o.passed_unified, o.passed_provincial_sheet]; }), 0, true)
      + '<p class="vm-kpi-d">Sur les journées présentes dans les deux sources, les valeurs sont le plus souvent les mêmes ; là où elles diffèrent, la base commune est retenue.</p>');
  }
  var zonesT = [];
  if (R) paires(R.zone_match).forEach(function (l) { zonesT.push(["Registre des points"].concat(l)); });
  if (A) paires((A.quality || {}).zone_match).forEach(function (l) { zonesT.push(["Activité (lignes)"].concat(l)); });
  if (L) paires((L.quality || {}).zone_match).forEach(function (l) { zonesT.push(["Alertes"].concat(l)); });
  h += carte("Rapprochement des zones de santé avec le référentiel", tableau("pc_q_zones", [["Source"], ["Situation"], ["Lignes", 1]], zonesT, 0, true));
  var non = [];
  if (A) ((A.quality || {}).unmatched_zones || []).forEach(function (u) { non.push(["Activité", u[0], u[1] === "nan" ? "zone non renseignée" : u[1], u[2]]); });
  if (L) ((L.quality || {}).unmatched_zones || []).forEach(function (u) { non.push(["Alertes", u[0], u[1] === "nan" ? "zone non renseignée" : u[1], u[2]]); });
  if (R) R.points.filter(function (p) { return !p.z; }).forEach(function (p) { non.push(["Registre", p.p, p.zn || "zone non renseignée", 1]); });
  if (non.length) h += carte("Zones non retrouvées", tableau("pc_q_non_retrouvees", [["Source"], ["Province"], ["Zone écrite dans le fichier"], ["Lignes", 1]], non.sort(function (x, y) { return y[3] - x[3]; }), 40)
    + '<p class="vm-kpi-d">Ces lignes restent dans les totaux de leur province ; elles ne sont sur aucune zone des cartes.</p>');
  var al = C.aliases || {};
  if ((al.applied || []).length) h += carte("Correspondances d'écriture appliquées", '<p class="vm-alerte"><b>À confirmer.</b> Ces correspondances entre un nom de zone des fichiers et le référentiel ont été ' + esc(al.status || "proposées")
    + ". Elles sont listées dans config/" + esc(al.file || "") + " : supprimer une ligne annule le rapprochement.</p>"
    + tableau("pc_q_alias", [["Province"], ["Écriture du fichier"], ["Lignes", 1]], al.applied, 0, true));
  if (R) {
    var c = R.coordinates || {}, pos = c.position_check || {};
    h += carte("Registre : coordonnées", tableau("pc_q_coord", [["Situation"], ["Points", 1]], [["Coordonnées lues dans le classeur", c.from_file], ["dont lues après échange des colonnes longitude et latitude", c.swapped_columns],
      ["Coordonnées illisibles", c.unreadable], ["Coordonnées absentes", c.missing], ["Reprises de la couche de points déjà déposée", c.from_point_layer], ["Position dans la zone déclarée", pos["dans la zone déclarée"] || 0],
      ["Position dans une autre zone", pos["dans une autre zone"] || 0], ["Position hors des zones suivies", pos["hors des zones suivies"] || 0]], 0, true)
      + '<p class="vm-kpi-d">Les colonnes « longitude » et « latitude » du classeur sont souvent interverties ; la lettre N, S, E ou O fait foi, sinon l\'emprise du pays. Une position hors des zones suivies n\'est pas tracée.</p>');
    h += carte("Registre : feuilles lues", tableau("pc_q_registre", [["Feuille"], ["Province"], ["Points lus", 1], ["Colonnes sans en-tête non reprises", 1], ["Erreur"]], R.sheets, 0, true));
  }
  if (L) {
    var ql = L.quality || {};
    h += carte("Alertes : contrôles", tableau("pc_q_alertes", [["Contrôle"], ["Lignes", 1]], [["Lignes lues", ql.rows_read], ["Lignes strictement répétées, comptées une fois", ql.identical_rows_dropped], ["Alertes retenues", ql.alerts],
      ["Alertes d'une province non suivie", ql.alerts_outside_study_area], ["Date d'une autre année : semaine déclarée reprise", ql.dated_by_declared_week], ["Semaine déclarée différente de celle de la date (la date fait foi)", ql.week_differs_from_date],
      ["Sans date ni semaine", ql.without_date], ["Température illisible ou hors de l'intervalle plausible", ql.temperature_unreadable]], 0, true));
  }
  return h;
}
/* ---------------------------------------------------------------- un seul bloc affiché à la fois : découpage d'une vue en blocs, liste déroulante par rubrique */
function bloc(titre, html) { return '<div class="vm-bloc" data-titre="' + esc(titre) + '">' + html + "</div><!--/bloc-->"; }   // plusieurs cartes à garder ensemble sous un seul titre
function texteBrut(t) { return String(t).replace(/&lt;/g, "<").replace(/&gt;/g, ">").replace(/&quot;/g, '"').replace(/&amp;/g, "&"); }
function decouper(html) {                      // une vue -> ses blocs : « Chiffres clés » (ce qui précède la première carte, et les notes), puis chaque carte ou bloc nommé
  var blocs = [], vus = {}, premier = html.search(/<div class="vm-bloc"|<div class="vm-grid(?:2|32)">|<section class="vm-card">/);
  var tete = premier < 0 ? html : html.slice(0, premier), reste = premier < 0 ? "" : html.slice(premier);
  var ajoute = function (titre, contenu) { var id = norme(titre) || "bloc", k = id, n = 2; while (vus[k]) k = id + (n++); vus[k] = 1; blocs.push({id: k, titre: titre, html: contenu}); };
  var re = /<div class="vm-bloc" data-titre="([^"]*)">([\s\S]*?)<\/div><!--\/bloc-->|<section class="vm-card">(?:<h2>([\s\S]*?)<\/h2>)?[\s\S]*?<\/section>/g, m, hors = "", fin = 0;
  while ((m = re.exec(reste))) {
    hors += reste.slice(fin, m.index); fin = re.lastIndex;
    if (m[1] != null) ajoute(texteBrut(m[1]), m[2]); else ajoute(texteBrut(m[3] || "Bloc " + (blocs.length + 1)), m[0]);
  }
  hors = (hors + reste.slice(fin)).replace(/<div class="vm-grid(?:2|32)">|<\/div>/g, "").trim();
  if (tete.trim() || hors) blocs.unshift({id: "chiffres", titre: "Chiffres clés", html: tete + hors});
  return blocs;
}
function selecteurGroupes(cle, libelle, valeur, groupes) {   // groupes : [{nom, options: [[valeur, libellé]]}]
  return "<label>" + esc(libelle) + '<select data-etat="' + cle + '">' + groupes.map(function (g) {
    return '<optgroup label="' + esc(g.nom) + '">' + g.options.map(function (o) { return '<option value="' + esc(o[0]) + '"' + (o[0] === valeur ? " selected" : "") + ">" + esc(o[1]) + "</option>"; }).join("") + "</optgroup>"; }).join("") + "</select></label>";
}
/* ---------------------------------------------------------------- points de contrôle : dotation de chaque point et niveau de rapportage */
var PC_DOTATION = [["cab", "Cabane construite", "Cabane", "cabane", "construite", "non construite"], ["bri", "Briefing réalisé", "Briefing", "briefing", "réalisé", "non réalisé"],      // clé, libellé long, libellé court, nom courant, mots du classeur (présent, absent)
  ["kit", "Kit d'activation doté", "Kit d'activation", "kit d'activation", "doté", "non doté"], ["tab", "Tablette", "Tablette", "tablette", "équipé", "non équipé"], ["sl", "Starlink", "Starlink", "Starlink", "équipé", "non équipé"],
  ["sol", "Kit photovoltaïque", "Photovoltaïque", "kit photovoltaïque", "équipé", "non équipé"]];
var PC_TEINTES_DOTATION = ["#c1272d", "#e08a3c", "#d9b92e", "#2e8b57"];      // aucun élément présent, 1 ou 2, 3 ou 4, 5 ou 6
function pcDotation(p) {                        // éléments de dotation présents, parmi ceux que le classeur renseigne
  var oui = 0, renseignes = 0;
  PC_DOTATION.forEach(function (c) { if (p[c[0]] != null) renseignes++; if (p[c[0]] === true) oui++; });
  return {oui: oui, renseignes: renseignes, classe: !renseignes ? -1 : oui === 0 ? 0 : oui <= 2 ? 1 : oui <= 4 ? 2 : 3};
}
function pcCle(p) { return p.p + "|" + (p.k || norme(p.n)); }                 // rapprochement registre - activité : même province, même nom sans casse, accents ni « PoC »
function pcRapportage(D, st) {                 // par point (province|clé) : journées et semaines rapportées dans les semaines choisies
  var C = D.checkpoints, A = C.activity;
  if (!A) return null;
  var sem = pcSemaines(C, st), cles = A.keys || {}, iP = A.columns.indexOf("passed"), iS = A.columns.indexOf("screened"), r = {};
  var nSem = C.weeks.length ? Math.round((jour(C.weeks[sem.w1]) - jour(C.weeks[sem.w0])) / 6048e5) + 1 : 0;      // semaines du calendrier entre la première et la dernière choisies, même si certaines n'ont aucun rapport
  A.rows.forEach(function (l) {
    if (l[4] == null || l[4] < sem.w0 || l[4] > sem.w1) return;
    var k = l[0] + "|" + (cles[l[3]] || norme(l[3])), x = r[k] || (r[k] = {jours: 0, sems: {}, w0: l[4], w1: l[4], passed: null, screened: null});
    x.jours += l[5] || 0; x.sems[l[4]] = 1; x.w0 = Math.min(x.w0, l[4]); x.w1 = Math.max(x.w1, l[4]);
    if (iP >= 0 && l[7 + iP] != null) x.passed = (x.passed || 0) + l[7 + iP];
    if (iS >= 0 && l[7 + iS] != null) x.screened = (x.screened || 0) + l[7 + iS];
  });
  Object.keys(r).forEach(function (k) { var x = r[k]; x.nSem = Object.keys(x.sems).length; x.part = nSem ? Math.min(100, 100 * x.jours / (7 * nSem)) : null; });
  return {parPoint: r, semaines: nSem, sem: sem};
}
function pcId(p) { return pcCle(p) + "|" + (p.hors ? "hors" : p.z || ""); }         // identifiant d'un point dans la page (état pcPoint) ; « hors » : point absent de la cartographie
function pcLocalise(p) { return p.lon != null && p.lat != null && p.pc !== "hors des zones suivies"; }
var PC_ETATS = [["st", "Activé"], ["bri", "Briefé"], ["sl", "Starlink"], ["tab", "Tablette"], ["kit", "Kit d'activation"], ["cab", "Cabane"], ["sol", "Kit photovoltaïque"]];
function pcEtats(p) {                           // état du point, élément par élément : « oui », « non » ou « non renseigné » (jamais « non » par défaut)
  return '<div class="vm-etats">' + PC_ETATS.map(function (c) {
    var v = p[c[0]];
    return '<span class="vm-etat vm-etat-' + (v == null ? "inconnu" : v ? "oui" : "non") + '"><b>' + esc(c[1]) + "</b> : " + (v == null ? "non renseigné" : v ? "oui" : "non") + "</span>"; }).join("") + "</div>";
}
function pcQualite(p) {                         // dotation d'un point d'après le classeur : éléments présents, absents, non renseignés (un élément vide n'est jamais compté absent)
  var q = {presents: [], absents: [], inconnus: [], total: PC_DOTATION.length, classe: pcDotation(p).classe};
  PC_DOTATION.forEach(function (c) { (p[c[0]] == null ? q.inconnus : p[c[0]] ? q.presents : q.absents).push(c[3]); });
  var oui = q.presents.length, rens = q.total - q.inconnus.length;
  q.titre = !rens ? "Dotation non renseignée dans le classeur"
    : oui === q.total ? "Dotation complète : " + oui + " éléments présents sur " + q.total
    : oui && !q.absents.length ? "Dotation : " + oui + " élément" + (oui > 1 ? "s présents" : " présent") + ", les autres non renseignés"
    : oui ? "Dotation partielle : " + oui + " élément" + (oui > 1 ? "s présents" : " présent") + " sur " + q.total
    : "Aucun élément de dotation présent" + (rens === 1 ? " (un seul élément renseigné)" : rens < q.total ? " parmi les " + rens + " renseignés" : "");
  return q;
}
function pcEquipement(p) {                      // résumé de l'équipement du point : jauge (une case par élément du classeur), ce qui manque, ce qui n'est pas renseigné
  var q = pcQualite(p), rens = q.total - q.inconnus.length;
  var cases = PC_DOTATION.map(function (c) { var v = p[c[0]];
    return '<i class="' + (v == null ? "inconnu" : v ? "oui" : "non") + '" title="' + esc(c[3].charAt(0).toUpperCase() + c[3].slice(1) + " : " + (v == null ? "non renseigné dans le classeur" : v ? c[4] : c[5])) + '"></i>'; }).join("");
  return '<div class="vm-qualite"><div class="vm-qualite-t"><span class="vm-jauge" role="img" aria-label="' + esc(q.titre) + '">' + cases + "</span><b>" + esc(q.titre) + "</b></div>"
    + '<p class="vm-kpi-d">' + (q.absents.length ? "Manque : " + esc(q.absents.join(", ")) + ". " : "") + (rens && q.inconnus.length ? "Non renseigné : " + esc(q.inconnus.join(", ")) + ". " : "")
    + "Un point complet a les six éléments suivis par le classeur des points de contrôle : cabane, briefing, kit d'activation et équipement de gestion des données (Starlink, tablette, kit photovoltaïque).</p></div>";
}
function pcCleNom(nom) {                        // clé d'un nom de point, comme à l'import : sans casse, accents ni ponctuation, sans « PoC » ou « PoE » en tête
  return norme(String(nom == null ? "" : nom).replace(/^\s*(po[ce]s?)\b[\s:\/-]*/i, ""));
}
function pcIndex(D) {                           // tous les points nommés dans les trois classeurs, par clé « province|nom » : cartographie, base d'activité, liste des alertes (calculé une fois)
  if (D._pcIndex) return D._pcIndex;
  var C = D.checkpoints, parCle = {}, ordre = [];
  var entree = function (k) { if (!parCle[k]) { parCle[k] = {cle: k, registre: [], activite: null, alertes: null}; ordre.push(k); } return parCle[k]; };
  var noter = function (o, l, poids) { var nom = l[3] == null ? "" : String(l[3]); o.noms[nom] = (o.noms[nom] || 0) + poids; if (l[2]) o.zones[l[2]] = 1; if (l[1]) o.zid[l[1]] = 1; };
  if (C.registry) C.registry.points.forEach(function (q) { entree(pcCle(q)).registre.push(q); });
  if (C.activity) { var cles = C.activity.keys || {};
    C.activity.rows.forEach(function (l) { var e = entree(l[0] + "|" + (cles[l[3]] != null ? cles[l[3]] : pcCleNom(l[3]))); noter(e.activite || (e.activite = {noms: {}, zones: {}, zid: {}}), l, (l[5] || 0) + 1); }); }
  if (C.alerts) C.alerts.rows.forEach(function (l) { var e = entree(l[0] + "|" + pcCleNom(l[3])); noter(e.alertes || (e.alertes = {noms: {}, zones: {}, zid: {}, nature: l[4]}), l, (l[6] || 0) + 1); });
  return (D._pcIndex = {parCle: parCle, ordre: ordre});
}
function pcHorsRegistre(e) {                    // point nommé dans la base d'activité ou la liste des alertes, absent du classeur de cartographie : ni statut, ni équipement, ni coordonnées
  var noms = {}, zones = {}, zid = {};
  [e.activite, e.alertes].forEach(function (o) { if (!o) return; Object.keys(o.noms).forEach(function (k) { noms[k] = (noms[k] || 0) + o.noms[k]; }); Object.keys(o.zones).forEach(function (k) { zones[k] = 1; }); Object.keys(o.zid).forEach(function (k) { zid[k] = 1; }); });
  var ecrits = Object.keys(noms).sort(function (a, b) { return noms[b] - noms[a] || a.localeCompare(b, "fr"); }), ids = Object.keys(zid), i = e.cle.indexOf("|");
  return {hors: true, p: e.cle.slice(0, i), k: e.cle.slice(i + 1), n: ecrits[0] || null, noms: ecrits, zn: Object.keys(zones).sort(function (a, b) { return a.localeCompare(b, "fr"); }).join(" / ") || null, z: ids.length === 1 ? ids[0] : "", zids: ids,
    nat: e.alertes ? e.alertes.nature : null, sources: (e.activite ? ["base d'activité"] : []).concat(e.alertes ? ["liste des alertes"] : [])};
}
function pcListe(D, st) {                       // points proposés au choix : ceux de la cartographie (filtres du haut), puis ceux que seuls la base d'activité ou la liste des alertes nomment
  var I = pcIndex(D), reg = D.checkpoints.registry ? pcRegistre(D, st) : [];
  var hors = I.ordre.map(function (k) { return I.parCle[k]; }).filter(function (e) { return !e.registre.length && e.cle.slice(e.cle.indexOf("|") + 1); }).map(pcHorsRegistre)
    .filter(function (q) { return (!st.province || q.p === st.province) && (!st.zone || q.zids.indexOf(st.zone) >= 0); });
  return {registre: reg, hors: hors};
}
function pcChoisi(D, st) {                      // point choisi par un clic sur une carte ou dans une liste : point de la cartographie, ou point que seuls les autres classeurs nomment ; null s'il n'y en a pas
  var C = D.checkpoints;
  if (!C || !st.pcPoint) return null;
  if (/\|hors$/.test(st.pcPoint)) { var e = pcIndex(D).parCle[st.pcPoint.slice(0, -5)]; return e && !e.registre.length && (e.activite || e.alertes) ? pcHorsRegistre(e) : null; }
  return C.registry ? C.registry.points.filter(function (p) { return pcId(p) === st.pcPoint; })[0] || null : null;
}
function pcDuPoint(D, st, p) {                  // ce que les classeurs disent d'un point dans les semaines choisies : activité (total, par semaine), rapportage, alertes ; une mesure jamais renseignée reste absente
  var C = D.checkpoints, sem = pcSemaines(C, st), cle = pcCle(p), e = pcIndex(D).parCle[cle];
  var r = {cle: cle, sem: sem, act: null, parSem: {}, jours: 0, w0: null, w1: null, sems: 0, part: null, al: null, alSansDate: 0, memeNom: e ? e.registre.length : 0};
  if (C.activity) {
    var A = C.activity, cles = A.keys || {};
    A.rows.forEach(function (l) {
      if (l[4] == null || l[4] < sem.w0 || l[4] > sem.w1 || l[0] + "|" + (cles[l[3]] != null ? cles[l[3]] : pcCleNom(l[3])) !== cle) return;
      pcAjoute(r.act || (r.act = {}), l, A.columns, 7); pcAjoute(r.parSem[l[4]] || (r.parSem[l[4]] = {}), l, A.columns, 7);
      r.jours += l[5] || 0; r.w0 = r.w0 == null ? l[4] : Math.min(r.w0, l[4]); r.w1 = r.w1 == null ? l[4] : Math.max(r.w1, l[4]);
    });
    r.sems = Object.keys(r.parSem).length;
    var nSem = C.weeks.length ? Math.round((jour(C.weeks[sem.w1]) - jour(C.weeks[sem.w0])) / 6048e5) + 1 : 0;      // semaines du calendrier de la période, comme pour le rapportage de tous les points
    r.part = r.act && nSem ? Math.min(100, 100 * r.jours / (7 * nSem)) : null;
  }
  if (C.alerts) {
    var L = C.alerts;
    L.rows.forEach(function (l) {
      if (l[0] + "|" + pcCleNom(l[3]) !== cle) return;
      if (l[5] == null) { if (!sem.tout) return; r.alSansDate += l[6] || 0; } else if (l[5] < sem.w0 || l[5] > sem.w1) return;
      pcAjoute(r.al || (r.al = {}), l, L.columns, 6);
    });
  }
  return r;
}
function pcSituation(p) {                       // situation d'un point de la cartographie : lignes « information, valeur »
  return [["Province", p.p], ["Zone de santé", (p.zn || "non renseignée") + (p.z ? "" : " (non retrouvée dans le référentiel)")], ["Aire de santé", p.as], ["Nature", p.nat], ["Catégorie", p.cat],
    ["Date d'activation", p.act ? dateFr(p.act) : p.actn], ["Partenaire d'appui", p.ptf],
    ["Coordonnées", p.lon != null && p.lat != null ? nf(p.lat, 5) + " ; " + nf(p.lon, 5) + (p.pc ? " (" + p.pc + ")" : "") : p.cs === "illisible" ? "illisibles dans le classeur" : "absentes du classeur"]];
}
function pcFicheCorps(D, st, p, idTableau) {    // fiche d'un point, sous une carte : équipement d'après le classeur, états, situation, puis activité et alertes du point
  var C = D.checkpoints, x = pcDuPoint(D, st, p), t = x.act, v = function (c) { return t && t[c] != null ? nf(t[c]) : null; };
  return pcEquipement(p) + pcEtats(p) + tableau(idTableau, [["Information"], ["Valeur"]], pcSituation(p).concat([
    ["Journées de rapport", t ? nf(x.jours) : "aucun rapport retrouvé sous ce nom"], ["Rapportage sur la période", t && x.part != null ? nf(x.part, 0) + " % des journées" : null],
    ["Dernier rapport, semaine du", t ? dateFr(C.weeks[x.w1]) : null], ["Personnes passées", v("passed")], ["Personnes screenées", v("screened")], ["Refus de screening", v("refused_screening")],
    ["Alertes remontées (liste des alertes)", !C.alerts ? null : x.al ? nf(x.al.alerts || 0) : "aucune sous ce nom"]]), 0, true);
}
function pcFicheSous(D, st) {                   // sous une carte : fiche du point de contrôle cliqué ; rien tant qu'aucun point n'est choisi
  var p = pcChoisi(D, st);
  if (!p || p.hors) return "";
  return '<div class="vm-fiche" id="fiche-point"><div class="vm-fiche-t"><h3>Fiche du point : ' + esc(p.n || "point non nommé") + '</h3><button type="button" class="vm-btn" data-etat="pcPoint" data-valeur="">Fermer la fiche</button></div>'
    + pcFicheCorps(D, st, p, "pc_fiche_carte") + "</div>";
}
var PC_ECLAIR = [["cab", "bri", "kit"], ["sl", "tab", "sol"]];      // ordre et groupes du classeur : cabane, briefing, kit d'activation, puis l'équipement de gestion des données
function pcEclair(D, st) {                      // panneau posé sur la carte au clic sur un point : son équipement, élément par élément, dans les mots du classeur ; rien sans point choisi
  var p = pcChoisi(D, st);
  if (!p || p.hors) return "";
  var q = pcQualite(p), parCle = {}, etat = p.st == null ? "statut non renseigné" : p.st ? "activé" + (p.act ? " le " + dateFr(p.act) : "") : "non activé";
  PC_DOTATION.forEach(function (c) { parCle[c[0]] = c; });
  var ligne = function (k) { var c = parCle[k], v = p[k];
    return '<li class="' + (v == null ? "inconnu" : v ? "oui" : "non") + '"><span>' + esc(c[3].charAt(0).toUpperCase() + c[3].slice(1)) + "</span><b>" + (v == null ? "non renseigné" : v ? c[4] : c[5]) + "</b></li>"; };
  return '<div class="vm-eclair-t"><b>' + esc(p.n || "point non nommé") + '</b><button type="button" data-etat="pcPoint" data-valeur="" aria-label="Fermer" title="Fermer">×</button></div>'
    + '<div class="vm-eclair-s">' + esc([p.nat, p.zn, etat].filter(Boolean).join(" · ")) + "</div>"
    + '<div class="vm-eclair-q">' + esc(q.titre) + "</div><ul>" + PC_ECLAIR[0].map(ligne).join("") + '<li class="vm-eclair-g">Gestion des données</li>' + PC_ECLAIR[1].map(ligne).join("") + "</ul>"
    + '<div class="vm-eclair-n">D\'après le classeur des points de contrôle. Fiche complète sous la carte.</div>';
}
function pcDuRegistre(D, q) {                   // point du registre qui porte le même nom qu'un point de l'ancienne couche (nom sans casse ni accents ; à noms égaux, mêmes coordonnées) ; null sinon
  var reg = D.checkpoints && D.checkpoints.registry;
  if (!reg) return null;
  if (!D._pcNoms) { D._pcNoms = {}; reg.points.forEach(function (p) { var k = norme(p.n); if (k) (D._pcNoms[k] || (D._pcNoms[k] = [])).push(p); }); }
  var c = D._pcNoms[norme(q.nom)] || [];
  if (c.length > 1) c = c.filter(function (p) { return p.lon != null && p.lat != null && Math.abs(p.lon - q.lon) < 1e-4 && Math.abs(p.lat - q.lat) < 1e-4; });
  return c.length === 1 ? c[0] : null;
}
function pcCliquables(D, pts, st) {             // points de l'ancienne couche : ceux retrouvés dans le registre ouvrent sa fiche au clic
  return pts.map(function (q) {
    var p = pcDuRegistre(D, q);
    if (!p) return q;
    var id = pcId(p), moi = st.pcPoint === id;
    return Object.assign({}, q, {clic: ["pcPoint", id], accent: moi, titre: q.nom + " — " + q.categorie + ", " + q.nature + " — " + q.statut + " — cliquer pour voir l'équipement"});
  });
}
function pcIndicateursPoint(D, st, p) {         // indicateurs liés au point choisi : activité rapportée, alertes remontées, rapportage, et la série par semaine
  var C = D.checkpoints, x = pcDuPoint(D, st, p), t = x.act, al = x.al, sem = x.sem, nom = p.n || "point non nommé", z0 = function (v) { return v || 0; };
  var val = function (o, c) { return o && o[c] != null ? nf(o[c]) : null; }, brut = function (o, c) { return o && o[c] != null ? o[c] : null; };
  var part = function (m) { var q = pcTaux(t, m); return q == null ? null : nf(q, 1) + " % des personnes passées"; };
  var sansA = C.activity ? "Aucun rapport sous ce nom" : "Base d'activité non trouvée", depuis = C.activity && C.activity.quality && C.activity.quality.unified_from ? "renseigné depuis le " + dateFr(C.activity.quality.unified_from) : null;
  var h = kpis([
    {l: "Personnes passées", v: val(t, "passed"), vide: t ? "Non renseigné" : sansA, d: t && t.passed_m != null ? nf(t.passed_m) + " hommes, " + nf(t.passed_f) + " femmes" : ""},
    {l: "Personnes screenées", v: val(t, "screened"), vide: t ? "Non renseigné" : sansA, d: t ? part("screened") || "" : ""},
    {l: "Refus de screening", v: val(t, "refused_screening"), vide: t ? "Non renseigné" : sansA, d: t ? part("refused_screening") || "" : "", k: "#8a2f14"},
    {l: "Alertes remontées", v: !C.alerts ? null : al ? nf(z0(al.alerts)) : "Aucune", vide: "Liste des alertes non trouvée",
      d: al ? nf(z0(al.alive)) + " vivantes · " + nf(z0(al.deceased)) + " décédées · " + nf(z0(al.positive)) + " positifs" : C.alerts ? "sous ce nom dans la liste des alertes" : "", k: "#8a2f14"},
    {l: "Journées de rapport", v: t ? nf(x.jours) : null, vide: sansA, d: t && x.part != null ? nf(x.part, 0) + " % des journées de la période" : "", k: "#5b6675"},
    {l: "Dernier rapport, semaine du", v: t ? dateFr(C.weeks[x.w1]) : null, vide: sansA, d: t ? "premier rapport : semaine du " + dateFr(C.weeks[x.w0]) : "", k: "#5b6675"}
  ]);
  var idx = d3.range(sem.w0, sem.w1 + 1), isos = idx.map(function (i) { return C.weeks[i]; }), serie = function (c) { return idx.map(function (i) { var s = x.parSem[i]; return s && s[c] != null ? s[c] : null; }); };
  var courbe = t ? courbesHebdo(isos, [{nom: "Personnes passées", couleur: "#1f4e9e", v: serie("passed")}, {nom: "Personnes screenées", couleur: "#e08a3c", v: serie("screened")}], {titre: "Personnes passées et screenées par semaine au point " + nom})
    : note(C.activity ? "Aucun rapport n'est écrit sous ce nom dans la base d'activité, pour les semaines choisies : le point peut y figurer sous une autre écriture, ou n'avoir pas rapporté." : "Base d'activité des points non trouvée.");
  var deA = function (c) { return al && al.alerts ? nf(100 * z0(al[c]) / al.alerts, 1) + " % des alertes" : null; }, deP = function (c) { return al && al.sampled ? nf(100 * z0(al[c]) / al.sampled, 1) + " % des prélevées" : null; };
  var activite = [["Personnes passées", brut(t, "passed"), null], ["dont hommes", brut(t, "passed_m"), null], ["dont femmes", brut(t, "passed_f"), null],
    ["Personnes screenées", brut(t, "screened"), part("screened")], ["Refus de screening", brut(t, "refused_screening"), part("refused_screening")],
    ["Personnes ayant lavé les mains", brut(t, "washed"), part("washed")], ["Refus du lavage des mains", brut(t, "refused_washing"), part("refused_washing")],
    ["Personnes sensibilisées", brut(t, "sensitized"), part("sensitized")], ["Alertes vivantes détectées", brut(t, "alerts_alive"), depuis], ["Corps sans vie", brut(t, "bodies"), depuis],
    ["Journées de rapport", t ? x.jours : null, t && x.part != null ? nf(x.part, 0) + " % des journées de la période" : null],
    ["Semaines avec rapport", t ? x.sems : null, t ? "de la semaine du " + dateFr(C.weeks[x.w0]) + " à celle du " + dateFr(C.weeks[x.w1]) : null]];
  var alertes = !C.alerts ? null : [["Alertes remontées", al ? z0(al.alerts) : 0, al ? null : "aucune sous ce nom"], ["Personnes vivantes", brut(al, "alive"), deA("alive")], ["Personnes décédées", brut(al, "deceased"), deA("deceased")],
    ["Validées au dépistage secondaire", brut(al, "validated"), deA("validated")], ["Référées", brut(al, "referred"), deA("referred")], ["Prélevées", brut(al, "sampled"), deA("sampled")],
    ["Résultats positifs", brut(al, "positive"), deP("positive")], ["Résultats négatifs", brut(al, "negative"), deP("negative")], ["Résultats en attente", brut(al, "pending"), deP("pending")],
    ["Voyageurs internationaux", brut(al, "international"), deA("international")]];
  var entetes = [["Indicateur"], ["Valeur", 1], ["Précision"]];
  var notes = "Rapports et alertes sont rattachés au point par son nom écrit dans chaque classeur (même province ; sans casse, accents ni « PoC » ou « PoE »). Une case vide du classeur reste « — » : elle n'est jamais comptée zéro."
    + (x.memeNom > 1 ? " <b>" + nf(x.memeNom) + " points de la cartographie portent ce nom dans la province : ces chiffres sont ceux du nom et ne peuvent pas être répartis entre eux.</b>" : "");
  return '<div class="vm-point">' + carte("Indicateurs du point : " + nom + " — " + pcPeriode(C, sem, C.activity && C.activity.quality ? C.activity.quality.period : null), h
      + '<div class="vm-grid2"><div><h3 class="vm-h3">Personnes passées et screenées par semaine</h3>' + courbe
      + '<h3 class="vm-h3">Alertes remontées par le point (liste des alertes)</h3>' + (alertes ? tableau("pc_point_alertes", entetes, alertes, 0, true) : note("Liste des alertes aux points non trouvée.")) + "</div>"
      + '<div><h3 class="vm-h3">Activité rapportée par le point (rapports quotidiens)</h3>' + tableau("pc_point_activite", entetes, activite, 0, true) + "</div></div>"
      + '<p class="vm-kpi-d">' + notes + "</p>") + "</div>";
}
function pcVueGenerale(D, st) {                 // tête de l'onglet : indicateurs phares, carte des points, et — pour le point choisi dans la liste ou cliqué sur la carte — sa fiche et ses indicateurs
  var C = D.checkpoints, reg = C && C.registry;
  if (!C) return "";
  var liste = pcListe(D, st), pts = liste.registre, tous = reg ? pcRegistre(D, {province: st.province, zone: ""}) : [], zonesP = zoneIds(D, {province: st.province, zone: ""});
  var n = function (f) { return pts.filter(f).length; }, oui = function (c) { return n(function (p) { return p[c] === true; }); }, connu = function (c) { return n(function (p) { return p[c] != null; }); };
  var part = function (c) { return connu(c) ? nf(100 * oui(c) / connu(c), 0) + " % des " + nf(connu(c)) + " renseignés" : "non renseigné"; };
  var a = C.activity ? pcActivite(D, st) : null, al = C.alerts ? pcAlertes(D, st) : null, taux = a ? pcTaux(a.tot, "screened") : null, z0 = function (v) { return v || 0; };
  var choisi = pcChoisi(D, st), sansReg = "Cartographie non trouvée", sansAct = "Base d'activité non trouvée";
  var h = kpis([
    {l: "Points recensés", v: reg ? nf(pts.length) : null, vide: sansReg, d: reg ? nf(n(function (p) { return p.nat === "PoE"; })) + " PoE · " + nf(n(function (p) { return p.nat === "PoC"; })) + " PoC" : ""},
    {l: "Points activés", v: reg ? nf(oui("st")) : null, vide: sansReg, d: reg ? part("st") : ""},
    {l: "Personnes passées", v: a && a.tot.passed != null ? nf(a.tot.passed) : null, vide: a ? "Non renseigné" : sansAct, d: a && a.tot.passed_m != null ? nf(a.tot.passed_m) + " hommes, " + nf(a.tot.passed_f) + " femmes" : ""},
    {l: "Personnes screenées", v: a && a.tot.screened != null ? nf(a.tot.screened) : null, vide: a ? "Non renseigné" : sansAct, d: taux == null ? "" : nf(taux, 1) + " % des personnes passées"},
    {l: "Alertes remontées", v: al ? nf(z0(al.tot.alerts)) : null, vide: "Liste des alertes non trouvée", d: al ? nf(z0(al.tot.alive)) + " vivantes · " + nf(z0(al.tot.deceased)) + " décédées · " + nf(z0(al.tot.positive)) + " positifs" : "", k: "#8a2f14"},
    {l: "Points ayant rapporté", v: a ? nf(a.nPoints) : null, vide: sansAct, d: a ? nf(a.jours) + " journées de rapport" : "", k: "#5b6675"}
  ]);
  if (a) h += '<p class="vm-kpi-d">Personnes passées et screenées : rapports quotidiens des points, ' + esc(pcPeriode(C, a.sem, C.activity.quality ? C.activity.quality.period : null)) + ". Alertes remontées : liste des alertes aux points."
    + " Pour les indicateurs d'un point, le choisir dans la liste ou cliquer dessus sur la carte.</p>";
  var etat = function (p) { return p.st == null ? "statut non renseigné" : p.st ? "activé" : "non activé"; };
  var symboles = tous.filter(pcLocalise).map(function (p) {
    var moi = !!choisi && pcId(p) === pcId(choisi);
    return {lon: p.lon, lat: p.lat, c: p.st == null ? "#c9ced6" : p.st ? "#f2c200" : "#fff", forme: p.st === true ? "rond" : "carre", accent: moi, r: moi ? 6.5 : 5.5, clic: ["pcPoint", pcId(p)],
      titre: (p.n || "point non nommé") + " (" + (p.zn || "zone non renseignée") + ") — " + etat(p) + " — cliquer pour voir ses informations et ses indicateurs"};
  });
  var tri = function (x, y) { return String(x.n).localeCompare(String(y.n), "fr"); }, libelle = function (p) { return (p.n || "point non nommé") + " — " + (p.zn || "zone non renseignée") + (p.hors || pcLocalise(p) ? "" : " (sans coordonnées)"); };
  var option = function (p) { return [pcId(p), libelle(p)]; };
  var groupes = [{nom: "Vue générale", options: [["", "Tous les points"]]}];
  if (pts.length) groupes.push({nom: "Points de la cartographie (" + nf(pts.length) + ")", options: pts.slice().sort(tri).map(option)});
  if (liste.hors.length) groupes.push({nom: "Autres points nommés dans la base d'activité ou la liste des alertes (" + nf(liste.hors.length) + ")", options: liste.hors.slice().sort(tri).map(option)});
  if (choisi && !groupes.some(function (g) { return g.options.some(function (o) { return o[0] === pcId(choisi); }); })) groupes.push({nom: "Point choisi, hors des filtres du haut", options: [option(choisi)]});      // point cliqué hors de la zone du filtre
  var gauche = carte("Carte des points de contrôle", (reg ? carteZones(D, {ids: zonesP, largeur: 760, hauteur: 520, cadre: st.zone ? new Set([st.zone]) : null,      // la vue ne bouge pas au clic : seuls les filtres du haut la cadrent
      accent: choisi && choisi.z ? choisi.z : st.zone || null, points: symboles,
      legendePoints: [["#f2c200", "activé"], ["#fff", "non activé", "carre"], ["#c9ced6", "statut non renseigné", "carre"]]}) : note("Cartographie des points non trouvée : la carte ne peut pas être tracée."))
    + (reg ? '<p class="vm-kpi-d">Cliquer sur un point pour voir ses informations et ses indicateurs. ' + nf(symboles.length) + " points sur " + nf(tous.length) + " ont des coordonnées lisibles et sont sur la carte ; les autres se choisissent dans la liste « Point de contrôle »."
    + (choisi && !choisi.hors && !pcLocalise(choisi) ? " <b>" + esc(choisi.n) + " n'a pas de coordonnées lisibles : il ne peut pas être placé.</b>" : "") + (choisi && choisi.hors ? " <b>" + esc(choisi.n) + " n'est pas dans la cartographie : il ne peut pas être placé.</b>" : "") + "</p>" : ""));
  var droite;
  if (choisi && choisi.hors) {
    droite = carte("Fiche du point : " + (choisi.n || "point non nommé"), '<p class="vm-kpi-d">Ce point est nommé dans la ' + esc(choisi.sources.join(" et la ")) + ", mais pas dans le classeur de cartographie des points : son statut, son équipement et ses coordonnées ne sont pas renseignés.</p>"
      + tableau("pc_fiche_phare", [["Information"], ["Valeur"]], [["Province", choisi.p], ["Zone de santé", choisi.zn], ["Nature", choisi.nat], ["Écrit dans les classeurs", choisi.noms.join(" ; ")]], 0, true));
  } else if (choisi) {
    droite = carte("Fiche du point : " + (choisi.n || "point non nommé"), pcEquipement(choisi) + pcEtats(choisi) + tableau("pc_fiche_phare", [["Information"], ["Valeur"]], pcSituation(choisi), 0, true));
  } else {
    droite = carte("État des points" + (st.zone || st.province ? " de la sélection" : ""), (reg ? barresPct(PC_ETATS.map(function (c) { return {k: c[1], n: oui(c[0]), d: connu(c[0])}; }),
        {titre: "Part des points où l'élément est présent, parmi ceux où il est renseigné", couleur: "#2e8b57"}) : note("Cartographie des points non trouvée."))
      + '<p class="vm-kpi-d">Choisir un point dans la liste « Point de contrôle », ou cliquer dessus sur la carte, pour voir ses informations (statut, équipement) et ses indicateurs (personnes passées, screenées, alertes remontées, rapportage).</p>');
  }
  return h + '<div class="vm-od">' + selecteurGroupes("pcPoint", "Point de contrôle", choisi ? pcId(choisi) : "", groupes) + '</div><div class="vm-grid32">' + gauche + droite + "</div>" + (choisi ? pcIndicateursPoint(D, st, choisi) : "");
}
function pcBlocEquipement(D, st, pts) {        // carte des points localisés et, à côté, tableau de la dotation et du rapportage (ou fiche du point choisi)
  var C = D.checkpoints, R = pcRapportage(D, st), tous = pcRegistre(D, {province: st.province, zone: ""}), zonesP = zoneIds(D, {province: st.province, zone: ""});
  var id = function (p) { return pcCle(p) + "|" + (p.z || ""); }, choisi = pts.filter(function (p) { return id(p) === st.pcPoint; })[0] || null;
  var rap = function (p) { return R ? R.parPoint[pcCle(p)] || null : null; }, on = function (v) { return v == null ? "—" : v ? "oui" : "non"; };
  var dot = function (d) { return d.renseignes ? d.oui + " sur " + d.renseignes : "non renseignée"; }, localise = function (p) { return p.lon != null && p.lat != null && p.pc !== "hors des zones suivies"; };
  var symboles = tous.filter(localise).map(function (p) {
    var d = pcDotation(p), x = rap(p), moi = !!choisi && id(p) === id(choisi);
    return {lon: p.lon, lat: p.lat, c: d.classe < 0 ? "#c9ced6" : PC_TEINTES_DOTATION[d.classe], forme: x ? "rond" : "carre", accent: moi, r: moi ? 6 : 4.5, clic: ["pcPoint", id(p)],
      titre: p.n + " (" + (p.zn || "zone non renseignée") + ") — dotation : " + (d.renseignes ? d.oui + " élément(s) présent(s) sur " + d.renseignes + " renseigné(s)" : "non renseignée") + " — "
        + (x ? nf(x.jours) + " journées de rapport, " + nf(x.part, 0) + " % des journées de la période" : "aucun rapport retrouvé sous ce nom") + " — cliquer pour voir l'équipement"};
  });
  var options = [["", "Tous les points (" + nf(pts.length) + ")"]].concat(pts.slice().sort(function (a, b) { return String(a.n).localeCompare(String(b.n), "fr"); })
    .map(function (p) { return [id(p), (p.n || "point non nommé") + " — " + (p.zn || "zone non renseignée") + (localise(p) ? "" : " (sans coordonnées)")]; }));
  var periode = R ? pcPeriode(C, R.sem, ((C.activity || {}).quality || {}).period) : "";
  var gauche = carte("Carte des points : dotation et rapportage", carteZones(D, {ids: zonesP, cadre: choisi && choisi.z && st.pcDepuis !== "carte" ? new Set([choisi.z]) : st.zone ? new Set([st.zone]) : null, accent: choisi ? choisi.z : st.zone || null,      // choisi dans la liste : la carte se cadre sur sa zone ; cliqué sur la carte : la vue ne bouge pas
      points: symboles, legendePoints: [[PC_TEINTES_DOTATION[3], "5 ou 6 éléments de dotation"], [PC_TEINTES_DOTATION[2], "3 ou 4"], [PC_TEINTES_DOTATION[1], "1 ou 2"], [PC_TEINTES_DOTATION[0], "aucun"],
        ["#c9ced6", "dotation non renseignée"], ["#fff", "rond : a rapporté dans la période ; carré : aucun rapport retrouvé", "carre"]]})
    + '<p class="vm-kpi-d">' + nf(symboles.length) + " points sur " + nf(tous.length) + " ont des coordonnées lisibles dans le classeur et sont placés sur la carte ; les autres figurent dans le tableau. "
    + (choisi && !localise(choisi) ? "<b>" + esc(choisi.n) + " n'a pas de coordonnées lisibles : il ne peut pas être placé.</b> " : "") + "Éléments de dotation : "
    + esc(PC_DOTATION.map(function (c) { return c[1].toLowerCase(); }).join(", ")) + ".</p>");
  var droite;
  if (choisi) {
    var d0 = pcDotation(choisi), x0 = rap(choisi);
    droite = carte("Fiche du point : " + (choisi.n || "point non nommé"), pcEquipement(choisi) + tableau("pc_fiche", [["Information"], ["Valeur"]], [
        ["Province", choisi.p], ["Zone de santé", (choisi.zn || "non renseignée") + (choisi.z ? "" : " (non retrouvée dans le référentiel)")], ["Aire de santé", choisi.as], ["Catégorie", choisi.cat], ["Nature", choisi.nat],
        ["Statut", choisi.st == null ? "non renseigné" : choisi.st ? "activé" : "non activé"], ["Date d'activation", choisi.act ? dateFr(choisi.act) : choisi.actn], ["Partenaire d'appui", choisi.ptf],
        ["Dotation", d0.renseignes ? d0.oui + " élément(s) présent(s) sur " + d0.renseignes + " renseigné(s)" : "non renseignée"]]
        .concat(PC_DOTATION.map(function (c) { return [c[1], choisi[c[0]] == null ? "non renseigné" : choisi[c[0]] ? "oui" : "non"]; }), [
        ["Coordonnées", localise(choisi) ? nf(choisi.lat, 5) + " ; " + nf(choisi.lon, 5) + (choisi.pc ? " (" + choisi.pc + ")" : "") : choisi.cs === "illisible" ? "illisibles dans le classeur" : "absentes du classeur"],
        ["Journées de rapport", x0 ? nf(x0.jours) : "aucun rapport retrouvé sous ce nom"], ["Semaines avec rapport", x0 ? nf(x0.nSem) + " sur " + nf(R.semaines) : null],
        ["Rapportage sur la période", x0 ? nf(x0.part, 0) + " % des journées" : null], ["Premier rapport, semaine du", x0 ? dateFr(C.weeks[x0.w0]) : null], ["Dernier rapport, semaine du", x0 ? dateFr(C.weeks[x0.w1]) : null],
        ["Voyageurs passés", x0 && x0.passed != null ? nf(x0.passed) : null], ["Voyageurs dépistés", x0 && x0.screened != null ? nf(x0.screened) : null]]), 0, true)
      + '<p class="vm-kpi-d">Rapportage : journées rapportées dans la base d\'activité, ' + esc(periode) + ", rapportées au nombre de jours de la période. Un point activé en cours de période a donc un taux plus bas.</p>");
  } else {
    var lignes = pts.map(function (p) { var d = pcDotation(p), x = rap(p); return [p.n, (p.zn || "non renseignée"), dot(d), x ? x.part : null, x ? x.jours : null, x ? dateFr(C.weeks[x.w1]) : null, on(p.st), p.nat]
        .concat(PC_DOTATION.map(function (c) { return on(p[c[0]]); }), [x ? x.nSem : null, localise(p) ? "oui" : "non"]); })
      .sort(function (a, b) { return (b[4] || 0) - (a[4] || 0) || String(a[0]).localeCompare(String(b[0]), "fr"); });
    var avecRapport = pts.filter(function (p) { return rap(p); }).length;
    droite = carte("Dotation et rapportage par point", tableau("pc_dotation", [["Point"], ["Zone de santé"], ["Dotation"], ["Rapportage (%)", 1, 0], ["Journées de rapport", 1], ["Dernier rapport"], ["Activé"], ["Nature"]]
        .concat(PC_DOTATION.map(function (c) { return [c[2]]; }), [["Semaines avec rapport", 1], ["Sur la carte"]]), lignes, 0, false, true)
      + '<p class="vm-kpi-d">' + nf(pts.length) + " points ; " + nf(avecRapport) + " ont au moins un rapport retrouvé sous leur nom dans la base d'activité, " + esc(periode) + ". Dotation : éléments présents sur éléments renseignés. "
      + "Rapportage : journées rapportées sur les " + nf(R ? 7 * R.semaines : null) + " jours de la période. « — » : non renseigné, ou aucun rapport retrouvé (le nom du point peut être écrit autrement dans la base d'activité).</p>");
  }
  return bloc("Équipement et rapportage des points (carte et tableau)", '<div class="vm-od">' + selecteur("pcPoint", "Point à localiser", choisi ? id(choisi) : "", options) + '</div><div class="vm-grid2">' + gauche + droite + "</div>");
}
/* ---------------------------------------------------------------- emplacements proposés pour des points de contrôle, d'après les flux portés sur le réseau */
function courbeCaptage(S, I, nb) {             // part du flux porté captée selon le nombre de points : minimum certain et maximum possible
  var W = 620, H = 270, m = {g: 50, d: 14, h: 12, b: 38}, n = S.sites.length, porte = S.volumes.routed;
  var x = d3.scaleLinear().domain([0, n]).range([m.g, W - m.d]), y = d3.scaleLinear().domain([0, 100]).range([H - m.b, m.h]);
  var bas = S.sites.map(function (l, i) { return [i + 1, 100 * l[I.captured_cumulative_min] / porte]; }), haut = S.sites.map(function (l, i) { return [i + 1, 100 * l[I.captured_cumulative_max] / porte]; });
  var ligne = d3.line().x(function (p) { return x(p[0]); }).y(function (p) { return y(p[1]); });
  var s = '<svg viewBox="0 0 ' + W + " " + H + '" role="img" aria-label="Part du flux captée selon le nombre de points" style="width:100%;max-width:820px;height:auto;display:block">';
  [0, 20, 40, 60, 80, 100].forEach(function (k) { s += '<line x1="' + m.g + '" x2="' + (W - m.d) + '" y1="' + y(k) + '" y2="' + y(k) + '" stroke="#e3e7ee"/><text x="' + (m.g - 6) + '" y="' + (y(k) + 4) + '" text-anchor="end" font-size="11" fill="#5b6675">' + k + " %</text>"; });
  x.ticks(10).forEach(function (k) { if (k > 0) s += '<text x="' + x(k) + '" y="' + (H - m.b + 16) + '" text-anchor="middle" font-size="11" fill="#5b6675">' + k + "</text>"; });
  s += '<path d="' + ligne([[0, 0]].concat(haut)) + "L" + bas.slice().reverse().map(function (p) { return x(p[0]) + "," + y(p[1]); }).join("L") + "L" + x(0) + "," + y(0) + 'Z" fill="#f8c5ae" fill-opacity=".45"/>'
    + '<path d="' + ligne([[0, 0]].concat(haut)) + '" fill="none" stroke="#e08a3c" stroke-width="1.6" stroke-dasharray="5 3"/><path d="' + ligne([[0, 0]].concat(bas)) + '" fill="none" stroke="#b8301f" stroke-width="2.2"/>';
  if (nb >= 1 && nb <= n) s += '<line x1="' + x(nb) + '" x2="' + x(nb) + '" y1="' + y(0) + '" y2="' + y(bas[nb - 1][1]) + '" stroke="#1c2330" stroke-dasharray="3 3"/><circle cx="' + x(nb) + '" cy="' + y(bas[nb - 1][1]) + '" r="4" fill="#b8301f" stroke="#fff"/>'
    + '<text x="' + (x(nb) + 7) + '" y="' + (y(bas[nb - 1][1]) + 14) + '" font-size="11.5" fill="#1c2330">' + nf(nb) + " points : au moins " + nf(bas[nb - 1][1], 1) + " %</text>";
  return s + '<text x="' + m.g + '" y="' + (H - 4) + '" font-size="11" fill="#5b6675">Nombre de points, dans l\'ordre proposé</text></svg>'
    + '<div class="vm-leg"><span><i style="background:#b8301f"></i>minimum certain (sans double compte)</span><span><i style="background:#e08a3c"></i>maximum possible</span></div>';
}
function emplContexte(D, st) {                 // emplacements proposés retenus selon le nombre de points choisi et les filtres ; null s'ils ne sont pas calculés
  var S = D.siting;
  if (!S || !S.sites.length) return null;
  var I = {}; S.columns.forEach(function (c, i) { I[c] = i; });
  var n = S.sites.length, choixNb = [10, 20, 30, 50, 100].filter(function (k) { return k < n; }).concat([n]), nb = choixNb.indexOf(parseInt(st.pcNb, 10)) >= 0 ? parseInt(st.pcNb, 10) : Math.min(20, n);
  var retenus = S.sites.slice(0, nb), ici = retenus.filter(function (l) { return (!st.province || l[I.province_name] === st.province) && (!st.zone || l[I.zs_id] === st.zone); });
  var V = S.volumes, dernier = retenus[nb - 1], bas = 100 * dernier[I.captured_cumulative_min] / V.routed, haut = 100 * dernier[I.captured_cumulative_max] / V.routed, ou = st.zone || st.province;
  return {S: S, I: I, n: n, choixNb: choixNb, nb: nb, retenus: retenus, ici: ici, V: V, dernier: dernier, bas: bas, haut: haut, ou: ou};
}
function emplKpis(c) {
  var S = c.S, I = c.I, n = c.n, nb = c.nb, ici = c.ici, V = c.V, dernier = c.dernier, bas = c.bas, haut = c.haut, ou = c.ou;
  return kpis([
    {l: "Flux porté sur le réseau", v: nf(V.routed), d: "sur " + nf(V.published) + " publiés entre zones suivies"},
    {l: "Capté par " + nf(nb) + " points, au moins", v: nf(bas, 1) + " %", d: nf(dernier[I.captured_cumulative_min]) + " ; " + nf(100 * dernier[I.captured_cumulative_min] / V.published, 1) + " % du flux publié", k: "#8a2f14"},
    {l: "Capté par " + nf(nb) + " points, au plus", v: nf(haut, 1) + " %", d: "si aucun voyageur ne passe devant deux points", k: "#5b6675"},
    {l: ou ? "Points dans la sélection" : "Points proposés", v: nf(ici.length), d: ou ? "parmi les " + nf(nb) + " premiers" : nf(n) + " emplacements classés au total"},
    {l: "Flux devant le premier point", v: nfFlux(S.sites[0][I.flow_through]), d: (S.sites[0][I.zs_name] || "") + (S.sites[0][I.as_name] ? ", aire " + S.sites[0][I.as_name] : ""), k: "#5b6675"}
  ]);
}
function emplCarteTableau(D, st, c) {           // nombre de points au choix, carte des emplacements numérotés par rang et tableau
  var S = c.S, I = c.I, choixNb = c.choixNb, nb = c.nb, retenus = c.retenus, ici = c.ici, V = c.V, bas = c.bas, haut = c.haut, ou = c.ou;
  var zonesP = zoneIds(D, {province: st.province, zone: ""}), existants = D.checkpoints && D.checkpoints.registry ? pcSymboles(pcRegistre(D, {province: st.province, zone: ""}), st) : [];
  var surCarte = retenus.filter(function (l) { return !st.province || l[I.province_name] === st.province; }), traces = [];
  surCarte.forEach(function (l) { (S.geometry[String(l[I.rank])] || []).forEach(function (xy) { traces.push({xy: xy, c: "#7a1410", w: 3.5}); }); });
  var gauche = carte("Carte des emplacements proposés", carteZones(D, {ids: zonesP, largeur: 760, hauteur: 520, cadre: st.zone ? new Set([st.zone]) : null, accent: st.zone || null, traces: traces, points: existants,
      reperes: surCarte.map(function (l) { return {lon: l[I.lon], lat: l[I.lat], n: l[I.rank], titre: "Rang " + l[I.rank] + " — " + (l[I.zs_name] || l[I.province_name]) + (l[I.as_name] ? ", aire " + l[I.as_name] : "")
        + " — flux passant : " + nfFlux(l[I.flow_through]) + " — ajoute " + nfFlux(l[I.captured_gain])}; }), legendeReperes: "emplacement proposé (numéro = rang)"})
    + '<p class="vm-kpi-d">Le numéro est le rang de l\'emplacement : le rang 1 est le tronçon qui voit passer le plus de flux. '
    + (existants.length ? "Les ronds jaunes (activés) et les carrés blancs (non activés) sont les " + nf(existants.length) + " points existants qui ont des coordonnées dans le registre ; cliquer sur l'un d'eux pour voir son équipement." : "Points existants : aucun n'a de coordonnées dans la sélection, ou le registre n'est pas importé.") + "</p>"
    + pcFicheSous(D, st));
  var droite = carte("Tableau des emplacements proposés", tableau("pc_emplacements", [["Rang", 1], ["Zone de santé"], ["Aire de santé"], ["Village le plus proche"], ["À (km)", 1, 1], ["Flux passant", 1, 0, nfFlux],
        ["Flux ajouté", 1, 0, nfFlux], ["Cumul capté, au moins (%)", 1, 1], ["Cumul, au plus (%)", 1, 1], ["Province"], ["Voie"], ["Point existant le plus proche"], ["À (km)", 1, 1], ["Latitude", 1, 5], ["Longitude", 1, 5], ["Principaux échanges captés"]],
      ici.map(function (l) { return [l[I.rank], l[I.zs_name], l[I.as_name], l[I.nearest_village], l[I.nearest_village_km], l[I.flow_through], l[I.captured_gain],
        100 * l[I.captured_cumulative_min] / V.routed, 100 * l[I.captured_cumulative_max] / V.routed, l[I.province_name], l[I.road_class],
        l[I.nearest_existing_point] ? l[I.nearest_existing_point] + (l[I.nearest_existing_activated] == null ? "" : l[I.nearest_existing_activated] ? " (activé)" : " (non activé)") : null, l[I.nearest_existing_km], l[I.lat], l[I.lon], l[I.main_exchanges]]; }),
      0, false, true)
    + '<p class="vm-kpi-d">Flux passant : tous les flux portés par le tronçon, les deux sens réunis. Flux ajouté : ce que le point apporte en plus des points de rang inférieur. Cumul : part du flux porté sur le réseau captée par les points de rang 1 à ce rang, '
    + "sur l'ensemble des provinces. Point existant le plus proche : à vol d'oiseau, parmi les " + nf(S.existing_points_located || 0) + " points du registre qui ont des coordonnées.</p>");
  return '<div class="vm-od"><div><div class="vm-kpi-l" style="margin-bottom:5px">Nombre de points</div>' + choix("pcNb", String(nb), choixNb.map(function (k) { return [String(k), nf(k)]; }))
    + '</div></div><p class="vm-kpi-d" style="margin:0 0 10px">Avec les ' + nf(nb) + " premiers emplacements : au moins <b>" + nf(bas, 1) + " %</b> du flux porté sur le réseau passe devant un point (au plus " + nf(haut, 1) + " %)."
    + (ou ? " " + nf(ici.length) + " de ces points sont dans la sélection." : "") + '</p><div class="vm-grid2">' + gauche + droite + "</div>";
}
function pcVueEmplacements(D, st) {
  var c = emplContexte(D, st);
  if (!c) return note("Emplacements proposés non calculés : lancer python -m src.mobility.flow_assignment, puis python -m src.surveillance.service_location et python -m src.monitoring.dashboard_export.");
  var S = c.S, I = c.I, n = c.n, nb = c.nb, retenus = c.retenus, V = c.V, h = emplKpis(c);
  h += note("Où placer des points de contrôle pour voir passer le plus de voyageurs ? Les flux publiés entre zones de santé (matrice de référence) sont portés sur le réseau routier ; les emplacements sont choisis un par un, "
    + "en prenant à chaque fois le tronçon qui ajoute le plus de flux non encore capté. Un voyageur qui passe devant deux points n'est compté qu'une fois : le pourcentage « au moins » est un minimum certain. "
    + "Ce sont des propositions à vérifier sur place (sécurité, accès, personnel) ; les voies d'eau, les flux non publiés (moins de 15) et les déplacements à l'intérieur d'une zone ne sont pas comptés.");
  h += bloc("Emplacements proposés (carte et tableau)", emplCarteTableau(D, st, c));
  h += carte("Part du flux captée selon le nombre de points", courbeCaptage(S, I, nb)
    + '<p class="vm-kpi-d">Chaque point ajouté capte moins que le précédent : les dix premiers captent au moins ' + nf(100 * S.sites[Math.min(9, n - 1)][I.captured_cumulative_min] / V.routed, 1) + " % du flux porté, les "
    + nf(n) + " premiers au moins " + nf(100 * S.sites[n - 1][I.captured_cumulative_min] / V.routed, 1) + " %. L'écart entre les deux courbes vient des paires de zones dont les voyageurs se partagent entre plusieurs routes.</p>");
  var parProv = d3.rollups(retenus, function (g) { return g.length; }, function (l) { return l[I.province_name]; }).map(function (r) { return {k: r[0], v: r[1]}; }).sort(function (a, b) { return b.v - a.v; });
  h += carte("Emplacements proposés par province", barresH(parProv, {titre: "Nombre d'emplacements parmi les " + nf(nb) + " premiers", couleur: "#b8301f"}));
  h += carte("Méthode et limites des emplacements proposés", "<ul style=\"margin:0;padding-left:20px\">" + ["Méthode : " + (S.method || "")].concat(S.limits || []).map(function (t) { return "<li>" + esc(t) + "</li>"; }).join("") + "</ul>"
    + '<p class="vm-kpi-d">' + nf((S.input || {}).pairs_with_route) + " paires de zones reliées par le réseau, " + nf((S.input || {}).candidate_edges) + " tronçons candidats. Calcul du " + esc(momentFr(S.generated_at)) + ".</p>");
  return h;
}
function pcVueCourante(st) { return st.pcBloc ? st.pcBloc.split("/")[0] : (st.pcVue || "activite"); }
function controle(D, st) {
  var C = D.checkpoints, S = D.siting;
  if (!C && !S) return nonCalcule(D, ["Points recensés", "Personnes passées", "Personnes screenées", "Alertes remontées"], ["7"],
    "<b>Points de contrôle non importés.</b> Déposer les classeurs (cartographie des PoE et PoC, base de mobilité des coordinations, liste des alertes aux points) dans le dossier data, puis lancer "
    + "<code>python -m src.surveillance.control_points</code> et <code>python -m src.monitoring.dashboard_export</code>. Aucun chiffre n'est affiché ici tant que cet import n'a pas tourné.");
  var h = emplContexte(D, st || {}) ? "<div>" + choix("pcMode", pcMode(D, st), PC_MODES) + "</div>" : "";      // sous-boutons, seulement quand des emplacements proposés sont calculés
  if (pcMode(D, st) === "proposes") return h + pointsProposes(D, st);
  if (C && C.not_found && C.not_found.length) h += '<p class="vm-alerte"><b>Fichier(s) non trouvé(s) au dernier import :</b> ' + esc(C.not_found.map(function (k) { return {registry: "cartographie des points", activity: "base d'activité", alerts: "liste des alertes"}[k] || k; }).join(", ")) + ".</p>";
  h += pcVueGenerale(D, st);
  // tableaux et graphiques détaillés : repliés en bas de l'onglet, ouverts par leur bouton (ou par un bloc demandé) ; rien n'est calculé tant qu'ils sont fermés
  var ouvert = st.pcDetail === "1" || !!st.pcBloc || !!st.pcVue || !C;
  h += '<section class="vm-card vm-repli"><button type="button" class="vm-repli-b" data-etat="pcDetail" data-valeur="1" aria-expanded="' + ouvert + '">Tableaux et graphiques détaillés (par province, zone, semaine et point)</button></section>';
  if (!ouvert) return h;
  var vues = {activite: pcVueActivite, dispositif: pcVueDispositif, alertes: pcVueAlertes, emplacements: pcVueEmplacements, qualite: pcVueQualite};
  // seule la rubrique affichée est recalculée à chaque affichage ; les titres des autres rubriques sont gardés tant que les filtres ne changent pas
  var vue = pcVueCourante(st), filtre = [st.province, st.zone, st.pcW0, st.pcW1].join("|"), memo = D._pcTitres && D._pcTitres.filtre === filtre ? D._pcTitres : (D._pcTitres = {filtre: filtre, par: {}});
  var groupes = PC_VUES.filter(function (v) { return v[0] === "emplacements" || !!C; }).map(function (v, i) {
    var courant = v[0] === vue || (i === 0 && !vues[vue]), blocs = courant || !memo.par[v[0]] ? decouper(vues[v[0]](D, st)) : memo.par[v[0]];
    memo.par[v[0]] = blocs.map(function (b) { return {id: b.id, titre: b.titre}; });
    return {id: v[0], nom: v[1], blocs: blocs};
  }).filter(function (g) { return g.blocs.length; });
  if (!groupes.length) return h;
  var groupe = groupes.filter(function (g) { return g.id === vue; })[0] || groupes[0], idBloc = st.pcBloc ? st.pcBloc.split("/")[1] : "";
  var choisi = groupe.blocs.filter(function (b) { return b.id === idBloc; })[0] || groupe.blocs[0];
  if (choisi.html == null) choisi = decouper(vues[groupe.id](D, st)).filter(function (b) { return b.id === choisi.id; })[0] || decouper(vues[groupe.id](D, st))[0];
  h += '<div class="vm-od">' + selecteurGroupes("pcBloc", "Afficher", groupe.id + "/" + choisi.id, groupes.map(function (g) { return {nom: g.nom, options: g.blocs.map(function (b) { return [g.id + "/" + b.id, b.titre]; })}; })) + "</div>";
  return h + choisi.html;
}
/* ---------------------------------------------------------------- onglet Méthodes (demande du 20/12/2026)
   Une méthode affichée à la fois. Les réglages cités sont lus dans les résultats des modules (D) ; quand un module n'a pas
   tourné, le réglage est annoncé « non disponible », jamais remplacé par une valeur supposée. */
var MET_STATUTS = {decision: "décision de l'utilisateur", convention: "convention", defaut: "par défaut, à confirmer", source: "règle de la source", controle: "contrôle : ne corrige aucune valeur",
  mesure: "réglage justifié par une mesure", constat: "constaté dans les données", modele: "donnée du modèle de friction", sans: "aucun coefficient réglé",
  afixer: "à fixer par l'utilisateur", aconfirmer: "appliqué, à confirmer par l'utilisateur"};
function metDispo(v, f) { return v == null ? "non disponible : module non lancé" : (f ? f(v) : String(v)); }
function metListe(D) {
  var R = D.network || null, V = (R && R.villages) || {}, W = (R && R.weights) || {}, F = (R && R.flows) || null, FM = (F && F.matrix) || {}, FV = (F && F.volumes) || {}, DI = (R && R.distances) || null, AX = (R && R.axes && R.axes.ids ? R.axes : null),
      M = D.mobility_info || {}, K = D.risk || null, H = D.hubs || null, P = D.population || null, C = D.checkpoints || null, S = D.siting || null, SE = D.siting_epi || null;
  var seuil = M.threshold != null ? M.threshold : FM.redaction_threshold, refLabel = M.reference_label || FM.period_label || null;
  var pct = function (v) { return nf(100 * v, 1) + " %"; }, metres = function (v) { return nf(v) + " m"; }, poids = function (v) { return nf(v, v === Math.round(v) ? 0 : 2); };
  var sens = FM.orientation_status === "confirmee" ? "confirmé par la comparaison des fichiers" : FM.orientation_status === "contredite" ? "contredit par la comparaison des fichiers" : "déclaré par le nom du fichier, non vérifié";
  var poidsRisque = K && K.weights ? "local " + poids(K.weights.local) + " · importation " + poids(K.weights.importation) + " · diffusion " + poids(K.weights.diffusion) : null;
  var statutPoids = !K ? "defaut" : K.weights_status === "par_defaut_a_confirmer" ? "defaut" : K.weights_status === "convention" ? "convention" : K.weights_status === "decision_utilisateur" ? "decision" : "defaut";
  var fichiersPoints = C && C.files ? ["registry", "activity", "alerts"].map(function (k) { return C.files[k] ? C.files[k].file : null; }).filter(Boolean) : [];
  return [
    {id: "principes", bouton: "Principes communs", titre: "Principes communs à tous les calculs",
     quoi: "Les règles que chaque méthode de l'outil respecte. Elles viennent du cahier des charges et des décisions prises au fil du travail.",
     voir: "Partout dans l'outil.", onglets: [],
     blocs: [
       ["Unités et positions", "liste", [
         "Les unités d'analyse sont la zone de santé et l'aire de santé. Une province est la réunion de ses zones de santé.",
         "Aucun centroïde n'est utilisé. Un village est pris à ses coordonnées réelles ; une aire est représentée par tous ses villages rattachés au réseau, pesés par leur population.",
         "Trois grandeurs ne sont jamais confondues : le temps de trajet d'un tronçon (un coût), la population desservie par un tronçon (une charge), le flux qui l'emprunte (un volume)."]],
       ["Nature des valeurs", "liste", [
         "Chaque valeur porte sa nature : observée (lue dans un fichier fourni), estimée (issue d'un modèle ou d'une maille), calculée (dérivée par l'outil), imputée (remplacée par une règle écrite, pour un calcul précis), manquante.",
         "Une valeur manquante n'est jamais remplacée par zéro : elle s'affiche « — » ou « Non calculé » et n'entre dans aucune somme.",
         "Aucune valeur n'est inventée. Aucun coefficient n'est présenté comme validé s'il ne l'est pas : chaque réglage porte son statut (décision de l'utilisateur, convention, par défaut à confirmer).",
         "La page ne fait aucun calcul d'analyse : elle additionne, filtre et classe les résultats des modules."]],
       ["Temps", "liste", [
         "Les semaines sont les semaines ISO, du lundi au dimanche.",
         "Une semaine qui s'achève après la date du fichier est incomplète : elle est dessinée en creux et écartée des comparaisons."]],
       ["Confidentialité", "liste", [
         "Seuls des comptes par unité et par semaine sortent des listes linéaires. Les noms, téléphones, adresses et identifiants ne sont écrits dans aucun résultat.",
         "Les petits effectifs ne sont pas publiés : flux de mobilité inférieurs à " + metDispo(seuil) + " (règle de Flowminder)"
           + (C && C.small_count != null ? ", valeurs de texte libre des alertes aux points citées moins de " + nf(C.small_count) + " fois" : "") + ".",
         "Les fichiers bruts restent sur l'ordinateur ; chaque import est journalisé."]],
       ["Ce que l'outil ne calcule pas encore", "liste", [
         "Flux estimés pour les paires de zones sans flux publié (modèle gravitaire) : non construit. Les flux affichés sont les seuls flux publiés.",
         "Taux de reproduction (Rt) : non estimé.",
         "Voies d'eau, bacs et liaisons lacustres : absents du réseau.",
         (P && P.sex ? "Population par sexe : calculée à partir des mailles hommes et femmes." : "Population par sexe : non calculée tant que les mailles hommes et femmes ne sont pas traitées."),
         (H && H.composite && H.composite.weights ? "Indice composite des zones carrefours : calculé avec les poids inscrits dans les réglages." : "Indice composite des zones carrefours : non calculé, ses poids ne sont pas fixés.")]]
     ], commandes: []},

    {id: "population", bouton: "Population", titre: "Population des villages, des aires, des zones et des provinces",
     quoi: "Combien de personnes vivent dans chaque unité. La population est reconstituée de bas en haut, à partir d'une maille de population : ce sont des estimations.",
     voir: "Onglet « " + nomOnglet("reseau") + " », sous-bouton « Population ».", onglets: ["reseau"],
     blocs: [
       ["Données utilisées", "liste", [
         "Maille de population : " + (P ? P.provider + (P.period ? ", période " + P.period : "") : "non disponible : module non lancé") + ".",
         "Limites des aires et des zones de santé, et villages : GRID3."]],
       ["Calcul, pas à pas", "etapes", [
         "Chaque cellule peuplée de la maille est rattachée à l'aire de santé qui contient son centre.",
         "La population d'une aire est la somme de ses cellules ; celle d'une zone, la somme de ses aires ; celle d'une province, la somme de ses zones.",
         "Dans chaque aire, chaque cellule est attribuée au village le plus proche parmi les villages de cette aire : c'est la population du village, qui sert à peser les villages dans les calculs de réseau.",
         "Contrôle : la population des villages, plus la population des aires sans village, redonne la population des aires.",
         "Vraisemblance : pour chaque zone, le nombre d'habitants par cellule peuplée est comparé à la médiane des zones. Une zone qui s'en écarte trop est marquée « à vérifier »."]],
       ["Réglages et conventions", "reglages", [
         ["Source de la maille", P ? P.provider : null, "constat"],
         ["Règle de vraisemblance", P && P.plausibility ? P.plausibility.rule : null, "controle"],
         ["Projection à une autre année", "aucune", "convention"]]],
       ["Limites", "liste", [
         "Les chiffres valent pour la période de la maille ; aucune projection à l'année en cours n'est appliquée.",
         "La maille répartit des totaux administratifs sur le bâti détecté : ce n'est pas un recensement des villages.",
         "Une zone « à vérifier » peut avoir reçu un total qui n'est pas le sien ; un centre-ville dense peut aussi dépasser le seuil à bon droit. Le signalement appelle une vérification, il ne corrige rien.",
         "Un village très proche d'un autre peut ne recevoir aucune cellule : cela ne veut pas dire qu'il est inhabité."]]
     ], commandes: ["python -m src.spatial.population_analysis", "python -m src.spatial.population_by_sex"]},

    {id: "reseau", bouton: "Réseau et temps de trajet", titre: "Réseau routier, rattachement des villages et temps de trajet",
     quoi: "Par où l'on peut passer et combien de temps il faut : le graphe des routes, la place de chaque village sur ce réseau, le temps de parcours de chaque tronçon.",
     voir: "Onglet « " + nomOnglet("reseau") + " », sous-bouton « Réseau et flux par tronçon ».", onglets: ["reseau"],
     blocs: [
       ["Données utilisées", "liste", [
         "Voies d'OpenStreetMap (export HOT) des provinces suivies.",
         "Villages GRID3, à leurs coordonnées réelles.",
         "Surface de friction GRID3 : le temps qu'il faut pour franchir un mètre, en chaque point" + (W.raster ? " (fichier " + W.raster + ")" : "") + "."]],
       ["Calcul, pas à pas", "etapes", [
         "Toutes les classes de voies sont gardées, sentiers compris ; seuls sont écartés les objets qui ne sont pas des voies praticables (projets, chantiers, voies abandonnées).",
         "Le graphe a un nœud à chaque extrémité de voie et à chaque croisement, et un tronçon entre deux nœuds. Aucun raccord n'est ajouté entre deux voies proches qui ne se touchent pas dans OpenStreetMap.",
         "Les longueurs sont mesurées en mètres sur l'ellipsoïde terrestre.",
         "Chaque village est accroché au point le plus proche du tracé d'une voie. À " + metDispo(V.max_snap_distance_m, metres) + " au plus, il est « rattaché » ; au-delà, il est « non rattachable » : signalé et conservé, jamais supprimé.",
         "Le temps de trajet d'un tronçon est la somme, le long de son tracé, de la friction multipliée par la longueur parcourue (lecture tous les 30 m au plus). La vitesse équivalente est la longueur divisée par le temps.",
         "Sur une barrière (eau), les mètres concernés reçoivent la friction moyenne du reste du tronçon ; un tronçon entièrement sur une barrière n'a pas de temps.",
         "La population desservie par un tronçon est celle des villages qui y sont accrochés."]],
       ["Réglages et conventions", "reglages", [
         ["Distance maximale de rattachement d'un village", V.max_snap_distance_m == null ? null : metres(V.max_snap_distance_m), "decision"],
         ["Tolérance de position entre la route et la surface de friction", W.tolerance_px == null ? null : nf(W.tolerance_px) + " pixel", "mesure"],
         ["Seuil d'une barrière", "100 minutes par mètre ou plus", "modele"]]],
       ["Limites", "liste", [
         "Le réseau est routier : ni voie d'eau, ni bac, ni liaison lacustre. Les provinces où l'on circule beaucoup par l'eau sont pénalisées.",
         "Seules les voies des provinces suivies sont lues : une liaison qui passe par une province voisine manque.",
         "Des morceaux de réseau séparés peuvent venir d'une cartographie incomplète, et non d'une absence de route.",
         "Les temps viennent d'une surface de friction (un modèle), pas de mesures faites sur la route."
           + (W.share_of_km_with_time != null ? " Part de la longueur du réseau qui a un temps : " + pct(W.share_of_km_with_time) + "." : "")]]
     ], commandes: ["python -m src.network.road_network", "python -m src.network.edge_weights"]},

    {id: "mobilite", bouton: "Mobilité observée", titre: "Mobilité observée entre zones de santé (Flowminder)",
     quoi: "Combien de personnes ont changé de zone de résidence d'un mois au suivant, pour chaque paire de zones. Ce sont les seules données de mobilité de l'outil.",
     voir: "Onglet Mobilité.", onglets: ["mobilite"],
     blocs: [
       ["Données utilisées", "liste", [
         "Matrices Flowminder, zones de santé en lignes et en colonnes" + (D.mobility && D.mobility.length ? " : " + D.mobility.map(function (m) { return m.name; }).join(" ; ") : "") + ".",
         "D'après le rapport méthodologique de Flowminder, la résidence est déduite de l'activité téléphonique et les effectifs sont pondérés pour représenter la population."]],
       ["Lecture des matrices", "etapes", [
         "Les zones de la matrice sont reconnues par leur nom dans le référentiel ; aucun rapprochement par ressemblance n'est fait sans correspondance écrite.",
         "Une valeur de " + metDispo(seuil) + " ou plus est un flux publié : elle est gardée telle quelle.",
         "Une cellule vide est un flux non publié (inférieur à " + metDispo(seuil) + ") : elle reste manquante, jamais remplacée par zéro.",
         "Un zéro, dans un fichier qui a aussi des cellules vides, signifie qu'aucun flux n'a été observé.",
         "Une matrice sert de référence à tous les calculs (flux sur les routes, zones carrefours, risque, emplacements)."]],
       ["Réglages et conventions", "reglages", [
         ["Matrice de référence", refLabel ? refLabel + (FM.file ? " — " + FM.file : "") : null, "decision"],
         ["Seuil de publication", seuil == null ? null : nf(seuil), "source"],
         ["Sens de lecture (ligne = zone de départ pour un fichier de sorties)", sens, FM.orientation_status === "confirmee" ? "constat" : "defaut"]]],
       ["Limites", "liste", [
         "Ce sont des changements de résidence d'un mois sur l'autre, pas des trajets : les allers-retours courts (marché, soins, visites) n'y figurent pas.",
         "Les flux inférieurs au seuil sont inconnus : les volumes affichés sont des minimums.",
         "Les déplacements à l'intérieur d'une zone, vers les autres provinces et vers les pays voisins ne sont pas comptés.",
         "Si le sens de lecture était inversé, départs et arrivées s'échangeraient."]]
     ], commandes: ["python -m src.mobility.observed_flows"]},

    {id: "flux", bouton: "Flux sur les routes", titre: "Flux par tronçon : les déplacements observés portés sur le réseau",
     quoi: "Par quelles routes passent les déplacements observés entre zones, et quelle charge chaque tronçon porte.",
     voir: "Onglet « " + nomOnglet("reseau") + " », sous-boutons « Réseau et flux par tronçon » et « Départ et arrivée ».", onglets: ["reseau"],
     blocs: [
       ["Données utilisées", "liste", [
         "Flux publiés de la matrice de référence" + (refLabel ? " : " + refLabel : "") + ".",
         "Population des villages rattachés au réseau.",
         "Temps de trajet des tronçons."]],
       ["Calcul, pas à pas", "etapes", [
         "Le flux entre deux zones est réparti entre leurs villages rattachés, au prorata de la population : chaque village reçoit la part qu'il pèse dans sa zone.",
         "Chaque couple de villages emprunte le chemin le plus rapide ; tout son flux passe par ce seul chemin.",
         "Les deux sens sont réunis sur chaque tronçon.",
         "Un tronçon sans temps reçoit, pour le calcul du chemin seulement, la vitesse médiane des tronçons de même province et de même classe (valeur imputée).",
         "Le flux qui ne peut pas être porté (villages sans rattachement, ou séparés par un morceau de réseau non relié) est compté à part ; il n'est ni ignoré ni forcé sur une route."]],
       ["Réglages et conventions", "reglages", [
         ["Répartition entre villages", "au prorata de la population", "convention"],
         ["Choix du chemin", "le plus rapide, un seul par couple de villages", "convention"],
         ["Part du flux publié portée sur le réseau", FV.routed_share == null ? null : pct(FV.routed_share), "constat"]]],
       ["Limites", "liste", [
         "La répartition entre villages suit la population, pas des comptages sur la route.",
         "Un seul chemin par couple de villages : aucun itinéraire de rechange.",
         "Les flux non publiés ne sont pas remplacés : les charges affichées sont des minimums.",
         "Ni voie d'eau ni bac."]]
     ], commandes: ["python -m src.mobility.flow_assignment"]},

    {id: "distances", bouton: "Distances entre zones", titre: "Distance et temps par la route entre deux zones de santé",
     quoi: "À quelle distance et à combien de temps de route se trouvent deux zones, qu'un déplacement ait été observé entre elles ou non.",
     voir: AX ? "Onglet « " + nomOnglet("reseau") + " », sous-bouton « Départ et arrivée », affichage « Flux » : indicateurs de la paire choisie. L'affichage « Distance » montre l'axe le plus court (méthode suivante)."
       : "Onglet « " + nomOnglet("reseau") + " », sous-bouton « Départ et arrivée », affichage « Distance ».", onglets: ["reseau"],
     blocs: [
       ["Données utilisées", "liste", ["Points d'accroche des villages rattachés et leur population.", "Temps de trajet des tronçons."]],
       ["Calcul, pas à pas", "etapes", [
         "Entre un village de la première zone et un village de la seconde, le chemin retenu est le plus rapide ; la distance est la longueur de ce chemin.",
         "La distance et le temps entre les deux zones sont la moyenne sur tous les couples de villages reliés, chaque couple pesant le produit des parts de population de ses deux villages dans leur zone.",
         "La part des couples reliés est donnée à côté de la distance.",
         "Deux zones qu'aucun chemin ne relie n'ont ni distance ni temps : la valeur reste manquante."]],
       ["Réglages et conventions", "reglages", [
         ["Points de départ et d'arrivée", "villages rattachés ; aucun centroïde", "convention"],
         ["Paires de zones reliées", DI && DI.pairs ? nf(DI.pairs.connected) + " sur " + nf(DI.pairs.pairs) : null, "constat"]]],
       ["Limites", "liste", [
         "La moyenne ne porte que sur les couples de villages reliés : lire la distance avec la part reliée.",
         "Ni voie d'eau ni bac : deux zones séparées par un fleuve sans pont cartographié peuvent n'avoir aucune distance.",
         "Une distance ne dit pas qu'un déplacement a été observé entre les deux zones."]]
     ], commandes: ["python -m src.network.zone_distances"]},

    {id: "axes", bouton: "Axe le plus court", titre: "Axe le plus court entre deux zones : distance parcourue, ponts et rivières",
     quoi: "Par où passe la route la plus rapide entre deux zones, quelle distance on parcourt réellement, combien de ponts on emprunte et quelles rivières on traverse. Ce n'est pas une distance à vol d'oiseau.",
     voir: "Onglet « " + nomOnglet("reseau") + " », sous-bouton « Départ et arrivée », affichage « Distance ».", onglets: ["reseau"],
     blocs: [
       ["Données utilisées", "liste", [
         "Réseau routier d'OpenStreetMap et temps de trajet de chaque tronçon (surface de friction).",
         "Localités rattachées au réseau et leur population (maille de population).",
         "Voies d'OpenStreetMap qui portent l'attribut « bridge » (pont) et lignes d'eau de type « river » (rivière)."]],
       ["Calcul, pas à pas", "etapes", [
         "Chaque zone est prise à sa localité la plus peuplée, à l'endroit exact où elle s'accroche à la route. Aucun centroïde.",
         "Quand le réseau d'une zone est en plusieurs morceaux, la localité est choisie sur le morceau qui dessert le plus d'habitants de la zone : une localité posée sur un bout de route isolé couperait toute la zone des autres.",
         "Quand les localités de deux zones ne sont reliées par aucune route, repli : sur le morceau de réseau commun aux deux zones qui dessert la plus grande part d'habitants de la zone la moins bien servie, l'axe relie la localité la plus peuplée de chaque zone. La page le signale et donne la part de la zone que dessert la localité prise.",
         "L'axe est le chemin le plus rapide entre les deux localités, d'après le temps de trajet des tronçons.",
         "La distance parcourue est la longueur de ce chemin ; le temps de trajet est la somme des temps de ses tronçons.",
         "Ponts : tronçons de l'axe dont la voie porte l'attribut « bridge ». Des tronçons de pont qui se suivent comptent pour un pont.",
         "Rivières : lignes d'eau de type « river » que l'axe coupe. Deux lignes du même nom comptent pour une rivière ; une ligne sans nom compte pour une rivière. Les franchissements comptent chaque croisement.",
         "Deux localités qu'aucune route continue ne relie n'ont ni distance, ni temps, ni pont, ni rivière : tout reste manquant, jamais zéro."]],
       ["Réglages et conventions", "reglages", [
         ["Lieu de départ et d'arrivée", "localité la plus peuplée de la zone", "decision"],
         ["Morceau de réseau retenu dans une zone", "celui qui dessert le plus d'habitants de la zone", "convention"],
         ["Zones dont la localité retenue n'est pas la plus peuplée", !AX ? null : AX.anchors && AX.anchors.changed ? nf(AX.anchors.changed.length) + (AX.anchors.changed.length ? " : " + AX.anchors.changed.map(function (z) { return z.zone; }).join(", ") : "") : null, "constat"],
         ["Paires de zones reliées par un axe", AX && AX.pairs ? nf(AX.pairs.connected) + " sur " + nf(AX.pairs.total) : null, "constat"],
         ["Dont paires reliées par une localité de repli", AX && AX.pairs && AX.pairs.by_fallback != null ? nf(AX.pairs.by_fallback) + (AX.fallback && AX.fallback.under_1_percent != null ? " ; dans " + nf(AX.fallback.under_1_percent) + " d'entre elles, une localité dessert moins de 1 % de sa zone" : "") : null, "constat"],
         ["Zones dont la localité est hors du réseau principal", !AX ? null : AX.anchors && AX.anchors.cut_off ? nf(AX.anchors.cut_off.length) + (AX.anchors.cut_off.length ? " : " + AX.anchors.cut_off.map(function (z) { return z.zone; }).join(", ") : "") : null, "constat"],
         ["Voies de pont relevées dans le réseau", AX && AX.osm && AX.osm.bridge_ways != null ? nf(AX.osm.bridge_ways) : null, "constat"],
         ["Rivières lues", AX && AX.osm && AX.osm.rivers != null ? nf(AX.osm.rivers) + (AX.osm.rivers_named != null ? ", dont " + nf(AX.osm.rivers_named) + " nommées" : "") : null, "constat"],
         ["Types de cours d'eau comptés", AX && AX.osm && AX.osm.river_kinds ? AX.osm.river_kinds.join(", ") + " ; les ruisseaux ne sont pas comptés" : null, "convention"],
         ["Tronçons de départ ou d'arrivée portant un pont ou une rivière (parcourus en partie, non comptés)", AX && AX.network && AX.network.anchor_edges_with_bridge_or_river != null ? nf(AX.network.anchor_edges_with_bridge_or_river) : null, "constat"]]],
       ["Limites", "liste", AX && AX.limits && AX.limits.length ? AX.limits : [
         "Les ponts sont ceux qu'OpenStreetMap a relevés : leur nombre est un minimum.",
         "Les rivières sont les lignes de type « river » ; les ruisseaux ne sont pas comptés.",
         "Ni voie d'eau ni bac : deux localités séparées par un fleuve sans pont cartographié n'ont aucun axe."]]
     ], commandes: ["python -m src.network.osm_crossings", "python -m src.network.zone_axes"]},

    {id: "carrefours", bouton: "Zones carrefours", titre: "Zones carrefours : le poids de chaque zone dans les déplacements",
     quoi: "Quelles zones comptent le plus dans les déplacements. Les zones forment un graphe : un point par zone, un lien par flux publié entre deux zones.",
     voir: "Onglet « " + nomOnglet("hubs") + " » ; dégradé de la carte de l'onglet Mobilité.", onglets: ["hubs", "mobilite"],
     blocs: [
       ["Données utilisées", "liste", ["Flux publiés d'une matrice Flowminder, entre les zones suivies."]],
       ["Mesures, en clair", "liste", [      // un seul nom par mesure dans l'outil (demande du 21/12/2026) ; le terme du calcul n'est donné qu'ici, en fin de ligne, pour qui veut le retrouver
         "Fréquentation : part du temps qu'un voyageur passerait dans la zone s'il suivait les flux au hasard. Calcul : PageRank.",
         "Zone de passage : part des chemins les plus courts entre deux autres zones qui passent par la zone. Deux zones sont d'autant plus proches que leur flux est fort (longueur d'un lien : inverse du flux). Calcul : intermédiarité.",
         "Volume des déplacements : somme des flux publiés entrants et sortants de la zone. Calcul : degré pondéré.",
         "Nombre de liaisons : nombre de zones avec lesquelles la zone a un flux publié. Calcul : degré.",
         "Facilité d'accès : inverse de la distance moyenne depuis les zones qui peuvent atteindre la zone. Calcul : proximité.",
         "Lien avec les zones importantes : une zone compte davantage si elle reçoit des flux de zones qui comptent. Calcul : vecteur propre.",
         "Grande zone de départ et grande zone d'arrivée : une bonne zone de départ envoie vers de bonnes zones d'arrivée, et inversement. Calcul : scores HITS."]],
       ["Réglages et conventions", "reglages", [
         ["Amortissement du calcul de la fréquentation", H && H.pagerank_damping != null ? nf(H.pagerank_damping, 2) : null, "convention"],
         ["Indice composite", H ? (H.composite && H.composite.weights ? "calculé avec les poids inscrits" : "non calculé : poids non fixés") : null, H && H.composite && H.composite.weights ? "defaut" : "afixer"]]],
       ["Limites", "liste", [
         "Le graphe est incomplet : les flux sous le seuil de publication manquent, comme les liens avec les zones hors des provinces suivies.",
         "Une zone absente de la matrice n'a pas de mesure : valeur manquante, pas zéro.",
         "Le niveau est la zone de santé ; il n'y a pas de flux observé entre villages.",
         "Aucune zone n'est classée « hub » d'office : les règles de classement ne sont pas fixées."]]
     ], commandes: ["python -m src.network.hub_detection"]},

    {id: "epidemio", bouton: "Alertes et cas", titre: "Alertes, cas confirmés et prise en charge",
     quoi: "Combien d'alertes, de cas confirmés, d'admissions et de sorties, par unité et par semaine.",
     voir: "Onglets Vue d'ensemble et Suivi ; qualité de l'import dans l'onglet Données.", onglets: ["apercu", "suivi", "donnees"],
     blocs: [
       ["Données utilisées", "liste", [
         "Liste linéaire des alertes exportée de DHIS2, une ligne par alerte" + (D.epi && D.epi.file ? " (fichier " + D.epi.file + ")" : "") + ". L'export le plus récent, d'après la date de son nom, remplace le précédent."]],
       ["Calcul, pas à pas", "etapes", [
         "Le fichier est lu sur l'ordinateur. Six colonnes servent : l'unité, la date de rapportage, la classification, les dates d'admission et de sortie, et le numéro d'alerte (pour compter les répétitions, jamais écrit).",
         "Une ligne strictement répétée n'est comptée qu'une fois ; un numéro d'alerte répété est conservé et signalé.",
         "Un cas est une alerte dont la classification finale est « confirmé ». Les probables et les suspects sont comptés dans leurs propres colonnes, jamais ajoutés aux cas.",
         "Le lieu est l'unité DHIS2 de l'alerte. Son nom est reconnu s'il est celui du référentiel (sans tenir compte de la casse, des accents ni de la ponctuation) ou s'il figure dans la table des correspondances validées ; les homonymes sont départagés par la province.",
         "La date est la date de rapportage ; la semaine est la semaine ISO.",
         "Les cas sont comptés par aire de santé, puis additionnés par zone. Les admissions et les sorties sont comptées par zone, à leur propre date."]],
       ["Réglages et conventions", "reglages", [
         ["Définition du cas", "classification « confirmé » seule", "aconfirmer"],
         ["Niveau des cas", "aire de santé, puis zone", "decision"],
         ["Prise en charge (CTE)", "par zone de santé", "decision"],
         ["Lieu de l'alerte", "unité de notification DHIS2", "defaut"],
         ["Date de l'alerte", "date de rapportage", "defaut"]]],
       ["Limites", "liste", [
         "Le lieu est celui de la notification, pas celui de la résidence, rarement renseignée.",
         "Une alerte dont l'unité n'est pas retrouvée dans le référentiel reste comptée à part, dans l'onglet Données ; elle n'est placée sur aucune zone.",
         "Une zone sans alerte peut être une zone sans surveillance plutôt qu'une zone sans cas.",
         "Les alertes non classées ne sont pas des cas : le nombre de cas est un minimum.",
         "Les probables et les suspects ne sont pas comptés comme cas. Si la définition doit les inclure, le réglage « case_classes » se change dans config/epidemiology.yaml, puis l'import est relancé."]]
     ], commandes: ["python -m src.epidemiology.alerts_import"]},

    {id: "risque", bouton: "Risque", titre: "Indices de risque par zone de santé",
     quoi: "Un classement des zones selon trois dimensions gardées séparées : le risque local, la pression d'importation, le potentiel de diffusion. Ce ne sont ni des probabilités d'infection ni des prévisions.",
     voir: "Onglet Risque, sous-bouton « Indices de risque ».", onglets: ["risque"],
     blocs: [
       ["Données utilisées", "liste", ["Cas confirmés par zone et par semaine.", "Population reconstituée par zone.", "Flux publiés de la matrice de référence" + (refLabel ? " : " + refLabel : "") + "."]],
       ["Calcul, pas à pas", "etapes", [
         "Fenêtre : les " + metDispo(K && K.window_weeks, nf) + " dernières semaines complètes, comparées aux " + metDispo(K && K.window_weeks, nf) + " précédentes.",
         "Risque local : cas confirmés de la fenêtre pour 100 000 habitants. Tendance : hausse, baisse ou stable ; des cas récents sans cas dans la fenêtre précédente sont un « nouveau foyer » si la zone n'avait jamais eu de cas, une « reprise » sinon.",
         "Pression d'importation d'une zone : pour chaque zone de départ, le flux publié vers la zone multiplié par les cas récents par habitant de la zone de départ ; puis la somme sur toutes les zones de départ.",
         "Potentiel de diffusion : flux publiés qui sortent de la zone vers les autres zones suivies.",
         "Chaque dimension est ramenée à une note de 0 à 100 : 0 pour une valeur nulle ; sinon le rang de la zone parmi les zones à valeur positive.",
         "Indice combiné : moyenne des trois notes, pondérée par les poids des réglages.",
         "Sensibilité : le classement est recalculé pour " + metDispo(K && K.sensitivity && K.sensitivity.weight_sets, nf) + " jeux de poids ; chaque zone reçoit son meilleur et son plus mauvais rang.",
         "Groupes : « élevé » désigne les " + metDispo(K && K.high_class_share, function (v) { return nf(100 * v) + " %"; }) + " de zones les plus hautes ; « surveillance à renforcer », une pression d'importation élevée sans cas confirmé sur la fenêtre."]],
       ["Formules", "formules", [
         "Pression d'importation (i) = somme sur j de [ flux (j → i) × cas récents de j ÷ population de j ]",
         "Indice combiné = (w1 × note locale + w2 × note d'importation + w3 × note de diffusion) ÷ (w1 + w2 + w3)"]],
       ["Réglages et conventions", "reglages", [
         ["Fenêtre", K ? nf(K.window_weeks) + " semaines complètes (couvre les 21 jours d'incubation maximale)" : null, "convention"],
         ["Poids de l'indice combiné", poidsRisque, statutPoids],
         ["Part du groupe « élevé »", K && K.high_class_share != null ? nf(100 * K.high_class_share) + " % des zones classées" : null, "convention"]]],
       ["Limites", "liste", [
         "Les poids de l'indice combiné ne sont ni calés sur des données ni validés : lire d'abord les trois dimensions, et le rang de la zone sur tous les jeux de poids.",
         "Une zone absente de la matrice de mobilité n'a ni pression d'importation, ni potentiel de diffusion, ni indice combiné : valeurs manquantes.",
         "Par aire de santé, seul le risque local est calculé : la mobilité n'est connue qu'entre zones.",
         "L'incidence d'une zone dont la population est « à vérifier » est à lire avec prudence.",
         "Le taux de reproduction (Rt) n'est pas estimé. Le seuil du groupe « élevé » est une convention de classement, pas un seuil épidémiologique."]]
     ], commandes: ["python -m src.epidemiology.risk_index"]},

    {id: "points", bouton: "Points de contrôle", titre: "Points d'entrée et de contrôle : dispositif, activité, alertes",
     quoi: "L'état du dispositif (quels points existent, sont activés, sont équipés), l'activité de dépistage et les alertes détectées aux points.",
     voir: "Onglets Points de contrôle et Surveillance.", onglets: ["controle", "surveillance"],
     blocs: [
       ["Données utilisées", "liste", (fichiersPoints.length ? fichiersPoints.map(function (f, i) { return ["Registre des points : ", "Activité par jour et par point : ", "Alertes détectées aux points (liste nominative) : "][i] + f + "."; })
         : ["Trois classeurs : le registre des points, l'activité par jour et par point, la liste des alertes détectées aux points."])
         .concat(["Les classeurs sont lus là où ils se trouvent ; ils ne sont ni déplacés ni modifiés."])],
       ["Calcul, pas à pas", "etapes", [
         "Registre : une ligne par point (province, zone, nom). Le rôle de chaque colonne est reconnu par son contenu, car les en-têtes varient d'une feuille à l'autre ; un point écrit plusieurs fois est réuni en une ligne.",
         "Coordonnées : formats décimaux et degrés-minutes-secondes. Quand longitude et latitude sont interverties, la lettre N, S, E ou O fait foi, sinon l'emprise du pays. La position est comparée aux limites des zones de santé.",
         "Équipement : chaque élément (activé, briefé, Starlink, tablette, kit d'activation, cabane, kit photovoltaïque) vaut « oui », « non » ou « non renseigné ». La dotation d'un point est le nombre d'éléments présents sur le nombre d'éléments renseignés.",
         "Activité : les journées rapportées sont regroupées par semaine ISO. Le rapportage est le nombre de journées rapportées sur le nombre de jours de la période choisie.",
         "Alertes aux points : seuls des comptes sortent de la liste nominative. Les répartitions (âge, sexe, signes, résultats) ne sont produites que pour l'ensemble et par province.",
         "Les zones écrites dans les classeurs sont rapprochées du référentiel par écriture identique ; les variantes passent par une table de correspondances."]],
       ["Réglages et conventions", "reglages", [
         ["Correspondances de noms de zones", "proposées par l'outil ; supprimer une ligne annule le rapprochement", "defaut"],
         ["Seuil de publication d'un texte libre", C && C.small_count != null ? "cité au moins " + nf(C.small_count) + " fois" : null, "convention"],
         ["Cellule vide ou illisible", "manquante, jamais zéro ni « non »", "convention"]]],
       ["Limites", "liste", [
         "Seuls les points aux coordonnées lisibles sont sur la carte ; les autres se choisissent dans la liste.",
         "Un point sans rapport d'activité retrouvé sous son nom peut être écrit autrement dans la base d'activité.",
         "Une zone non retrouvée reste dans les totaux de sa province, sur aucune zone.",
         "Le registre décrit l'état déclaré à la date du classeur, pas un contrôle fait sur place."]]
     ], commandes: ["python -m src.surveillance.control_points"]},

    {id: "emplacements", bouton: "Emplacements proposés", titre: "Où placer des points de contrôle : captage des flux, puis flux pesés par l'épidémiologie",
     quoi: "Sur quels tronçons placer des points pour voir passer la plus grande part des déplacements — d'après le mouvement seul, puis en donnant plus de poids aux déplacements qui partent des zones touchées.",
     voir: "Onglet Points de contrôle, sous-bouton « Points de contrôle proposés » ; onglet Risque, sous-bouton « Où placer les points de contrôle ».",
     onglets: ["controle", "risque"],
     blocs: [
       ["Données utilisées", "liste", [
         "Itinéraires par paire de zones, issus des flux portés sur le réseau : pour chaque paire et chaque tronçon, la part des déplacements de la paire qui y passe.",
         "Pour la version pesée par l'épidémiologie : cas confirmés récents et population de chaque zone.",
         "Registre des points existants, pour donner le point existant le plus proche."]],
       ["Calcul, pas à pas", "etapes", [
         "Un point placé sur un tronçon capte, pour chaque paire de zones, la part de la paire qui y passe.",
         "Avec plusieurs points, une paire est comptée à hauteur de son meilleur point : c'est un minimum certain, sans double compte (un voyageur qui passe devant deux points n'est compté qu'une fois). Le maximum possible est écrit à côté.",
         "Les points sont choisis un par un : à chaque pas, le tronçon qui ajoute le plus au minimum capté. Tous les tronçons empruntés sont candidats.",
         "La position proposée est le milieu du plus long morceau du tronçon retenu, avec ses repères : province, zone, aire, classe de la voie, village le plus proche, point existant le plus proche.",
         "Version pesée par l'épidémiologie : chaque flux est multiplié par les cas confirmés récents par habitant de sa zone de départ, puis le même choix pas à pas est appliqué à ce flux « à risque ».",
         "Les deux classements sont comparés : ce que chacun capte du flux total et du flux à risque."]],
       ["Formules", "formules", [
         "Flux à risque (i, j) = flux (i → j) × cas récents de i ÷ population de i + flux (j → i) × cas récents de j ÷ population de j"]],
       ["Réglages et conventions", "reglages", [
         ["Coefficients du modèle", "aucun", "sans"],
         ["Nombre d'emplacements calculés", S && S.sites ? nf(S.sites.length) + " (la page en affiche 10 à 100)" : null, "convention"],
         ["Fenêtre des cas récents", SE && SE.window ? nf(SE.window.window_weeks) + " semaines complètes" : null, "convention"]]],
       ["Limites", "liste", [
         "Le choix pas à pas donne une bonne solution, pas forcément la meilleure combinaison de points.",
         "La position est une proposition sur la route : sa faisabilité (sécurité, accès, personnel) reste à juger sur place.",
         "Le flux à risque est un indice de classement des routes : ni un nombre de cas attendus, ni une probabilité.",
         "Les flux sont des changements de résidence publiés ; ni voie d'eau ni bac ; les déplacements à l'intérieur d'une zone ne sont pas comptés.",
         "Si le sens de lecture de la matrice était inversé, les flux pesés seraient ceux qui arrivent dans les zones touchées."]]
     ], commandes: ["python -m src.surveillance.service_location", "python -m src.surveillance.risk_siting"]}
  ];
}
function metBloc(b) {
  var corps = "";
  if (b[1] === "liste") corps = '<ul class="vm-met-l">' + b[2].map(function (t) { return "<li>" + esc(t) + "</li>"; }).join("") + "</ul>";
  else if (b[1] === "etapes") corps = '<ol class="vm-met-l">' + b[2].map(function (t) { return "<li>" + esc(t) + "</li>"; }).join("") + "</ol>";
  else if (b[1] === "formules") corps = b[2].map(function (t) { return '<p class="vm-met-f">' + esc(t) + "</p>"; }).join("");
  else if (b[1] === "reglages") corps = '<div class="vm-scroll" style="max-height:none"><table class="vm-t"><thead><tr><th>Réglage</th><th>Valeur</th><th>Statut</th></tr></thead><tbody>'
    + b[2].map(function (r) { return "<tr><td>" + esc(r[0]) + '</td><td' + (r[1] == null ? ' class="vm-vide"' : "") + ">" + esc(metDispo(r[1])) + '</td><td><span class="vm-met-s vm-met-s-' + r[2] + '">' + esc(MET_STATUTS[r[2]] || r[2]) + "</span></td></tr>"; }).join("")
    + "</tbody></table></div>";
  return carte(b[0], corps);
}
function methodes(D, st) {
  var liste = metListe(D), choisi = liste.filter(function (m) { return m.id === (st || {}).metVue; })[0] || liste[0];
  var menu = '<nav class="vm-met-menu" aria-label="Méthodes">' + liste.map(function (m, i) {
    return '<button type="button" data-etat="metVue" data-valeur="' + m.id + '" aria-pressed="' + (m.id === choisi.id) + '"><span class="vm-met-n">' + (i ? i : "•") + "</span>" + esc(m.bouton) + "</button>"; }).join("") + "</nav>";
  var tete = '<section class="vm-card vm-met-tete"><h2>' + esc(choisi.titre) + '</h2><p class="vm-met-quoi">' + esc(choisi.quoi) + '</p><p class="vm-met-voir"><b>Où le voir dans l\'outil :</b> ' + esc(choisi.voir)
    + choisi.onglets.map(function (o) { return ' <button type="button" class="vm-btn" data-tab="' + o + '">Ouvrir ' + esc(nomOnglet(o)) + "</button>"; }).join("") + "</p></section>";
  var blocs = choisi.blocs.map(metBloc).join("");
  var commandes = choisi.commandes.length ? carte("Pour refaire le calcul", '<p class="vm-kpi-d">Sur l\'ordinateur qui héberge l\'outil, dans le terminal, depuis le dossier du projet ; puis <code>python -m src.monitoring.dashboard_export</code> pour mettre la page à jour.</p>'
    + choisi.commandes.map(function (c) { return '<p class="vm-met-f"><code>' + esc(c) + "</code></p>"; }).join("")) : "";
  return note("Une méthode à la fois : ce qu'elle mesure, les données qu'elle utilise, le calcul pas à pas, ses réglages avec leur statut, et ses limites. Les valeurs des réglages sont lues dans les résultats de l'outil.")
    + '<div class="vm-met">' + menu + '<div class="vm-met-corps">' + tete + blocs + commandes + "</div></div>";
}
/* Onglet « Analyses » (demande du 23/12/2026) : les treize analyses du protocole « Système intégré d'analyse de la mobilité humaine ».
   Le protocole interdit de lancer une analyse avant l'examen des données et la validation de l'utilisateur : l'onglet montre donc le diagnostic
   (config/analyses.yaml : ce que les données de l'outil permettent, ce qui manque, la prochaine étape) et AUCUN résultat tant qu'une analyse n'est pas faite. */
var ANA_ETATS = {realisable: "Réalisable avec les données actuelles", partiel: "Réalisable en partie", non_realisable: "Non réalisable avec les données actuelles"};
function anaListe(D) { var A = D.analyses; return A && A.items && A.items.length ? A.items : []; }
function anaResultats(D, st, a) {             // résultats d'une analyse faite : indicateurs d'ensemble, carte et tableau par zone de santé, limites, fichiers
  var R = a.results, inds = R.indicators, ind = inds.filter(function (i) { return i.key === (st || {}).anaInd; })[0] || inds[0];
  var dec = function (i) { return i.unit === "%" ? 1 : 0; }, unite = function (i) { return i.unit ? " (" + i.unit + ")" : ""; };
  var zs = (D.population ? D.population.zones : []).filter(function (z) { return R.zones[z[0]]; }), valeurs = {};
  zs.forEach(function (z) { var v = R.zones[z[0]][ind.key]; if (v != null) valeurs[z[0]] = v; });
  return carte("Résultats" + (R.date ? " — analyse faite le " + dateFr(R.date) : ""), (R.summary ? '<p class="vm-met-quoi">' + esc(R.summary) + "</p>" : "")
      + kpis(R.kpis.map(function (k) { return {l: k.label, v: k.value, d: k.note, vide: "Non disponible"}; })))
    + (zs.length ? carte("Carte par zone de santé", choix("anaInd", ind.key, inds.map(function (i) { return [i.key, i.label]; }))
        + choroplethe(D, valeurs, new Set(zs.map(function (z) { return z[0]; })), ind.label + unite(ind), function (v) { return nf(v, dec(ind)); }))
      + carte("Tableau par zone de santé", tableau("analyse_" + a.code, [["Province"], ["Zone de santé"]].concat(inds.map(function (i) { return [i.label + unite(i), true, dec(i)]; })),
          zs.map(function (z) { return [z[2], z[1]].concat(inds.map(function (i) { return R.zones[z[0]][i.key]; })); }), 30)) : "")
    + (R.limits.length ? metBloc(["Limites à connaître", "liste", R.limits]) : "") + (R.files.length ? metBloc(["Fichiers de l'analyse", "liste", R.files]) : "");
}
function analyses(D, st) {
  var liste = anaListe(D), A = D.analyses || {};
  if (!liste.length) return note("Le diagnostic des analyses n'a pas été lu (config/analyses.yaml) : relancer python -m src.monitoring.dashboard_export.");
  var choisi = liste.filter(function (a) { return a.code === (st || {}).anaVue; })[0] || null;
  var etat = function (a) { return '<span class="vm-ana-etat vm-ana-' + esc(a.status) + '">' + esc(ANA_ETATS[a.status] || a.status) + "</span>"; };
  var menu = '<nav class="vm-met-menu" aria-label="Analyses"><button type="button" data-etat="anaVue" data-valeur="" aria-pressed="' + !choisi + '"><span class="vm-met-n">•</span>Les treize analyses</button>'
    + liste.map(function (a, i) { return '<button type="button" data-etat="anaVue" data-valeur="' + esc(a.code) + '" aria-pressed="' + (!!choisi && a.code === choisi.code) + '"><span class="vm-met-n">' + (i + 1) + "</span>" + esc(a.short) + "</button>"; }).join("") + "</nav>";
  var corps;
  if (!choisi) {
    var combien = function (s) { return liste.filter(function (a) { return a.status === s; }).length; };
    corps = kpis([{l: "Analyses prévues", v: nf(liste.length), d: "protocole d'analyse de la mobilité humaine"},
                  {l: "Réalisables", v: nf(combien("realisable")), d: "avec les données actuelles de l'outil", k: "#2e7d4f"},
                  {l: "Réalisables en partie", v: nf(combien("partiel")), d: "une donnée ou un choix manque", k: "#d99a00"},
                  {l: "Non réalisables", v: nf(combien("non_realisable")), d: "sans flux de mobilité datés sur plusieurs périodes", k: "#b8301f"},
                  {l: "Analyses lancées", v: nf(liste.filter(function (a) { return !!a.results; }).length), d: liste.some(function (a) { return !!a.results; }) ? liste.filter(function (a) { return !!a.results; }).map(function (a) { return a.code; }).join(", ") + " ; les autres attendent la validation des données et des méthodes" : "aucune avant la validation des données et des méthodes", k: "#5b6675"}])
      + carte("Les treize analyses et leur état", '<div class="vm-ana-liste">' + liste.map(function (a) {
          return '<button type="button" class="vm-ana-ligne" data-etat="anaVue" data-valeur="' + esc(a.code) + '"><span class="vm-ana-code">' + esc(a.code) + "</span><span class=\"vm-ana-nom\"><b>" + esc(a.model) + "</b><small>"
            + esc(a.dimension) + " · " + esc(a.question) + '</small></span><span class="vm-ana-mot">' + esc(a.keyword) + "</span>" + etat(a) + (a.results ? '<span class="vm-ana-etat vm-ana-realisable">Analyse faite</span>' : "") + "</button>"; }).join("") + "</div>"
        + '<p class="vm-kpi-d">' + esc((A.status_note || "") + " Cliquer sur une analyse pour voir les données disponibles, ce qui manque et la prochaine étape. Aucun résultat n'est affiché tant qu'une analyse n'est pas faite.") + "</p>");
  } else {
    corps = '<section class="vm-card vm-met-tete"><h2>' + esc(choisi.code + " — " + choisi.model) + '</h2><p class="vm-met-quoi">' + esc(choisi.question) + "</p><p>" + etat(choisi)
      + ' <span class="vm-ana-mot">Mot-clé du résultat : ' + esc(choisi.keyword) + '</span> <span class="vm-ana-dim">' + esc(choisi.dimension) + "</span></p></section>"
      + metBloc(["Données disponibles dans l'outil", "liste", choisi.available]) + metBloc(["Ce qui manque", "liste", choisi.missing])
      + metBloc(["Prochaine étape", "liste", [choisi.next]]) + (choisi.alternative ? metBloc(["Ce qui peut être fait en attendant", "liste", [choisi.alternative]]) : "")
      + (choisi.results ? anaResultats(D, st, choisi) : carte("Résultats", '<p class="vm-note">Analyse non lancée : aucun résultat n\'est affiché tant que les données et la méthode ne sont pas validées.</p>'));
  }
  return note("Diagnostic des treize analyses du protocole d'analyse de la mobilité humaine" + (A.diagnostic_date ? " (" + dateFr(A.diagnostic_date) + ")" : "") + " : ce que les données de l'outil permettent, ce qui manque, la prochaine étape.")
    + '<div class="vm-met">' + menu + '<div class="vm-met-corps">' + corps + "</div></div>";
}
var SECTIONS = {analyses: analyses, controle: controle, apercu: apercu, population: population, reseau: reseau, mobilite: mobilite, hubs: hubs, risque: risque, surveillance: surveillance, suivi: suivi, donnees: donnees, methodes: methodes};
function nomOnglet(cle) { var t = TABS.filter(function (x) { return x[0] === cle; })[0]; return t ? t[1] : cle; }      // nom affiché d'un onglet
function etatInitial() { return {tab: "apercu", province: "", zone: "", w0: null, w1: null, popMeasure: "population", popBloc: "", epiMeasure: "cases", mobZone: "", aire: "", resMesure: "", mobMesure: "", mobLiens: "", mobNb: "", pcMode: "", hubMesure: "", resVue: "", suiviMesure: "alerts", pcVue: "", pcBloc: "", pcDetail: "", pcPoint: "", pcDepuis: "", pcNb: "", pcW0: null, pcW1: null, pcMesure: "", pcCarte: "", pcAlerte: "", resMode: "", odA: "", odB: "", odSens: "", odAff: "", risVue: "", risCouches: "", fond: "", fondAide: "", odPA: "", odPB: "", resOuverts: "", risMesure: "", risBloc: "", metVue: "", anaVue: "", anaInd: "", j0: "", j1: "", pcJ0: "", pcJ1: ""}; }
/* Bas de page (demande du 21/12/2026, 10 h 08) : bloc institutionnel affiché sous chaque onglet, sur le modèle du bas de page d'E-Mapping DRC.
   Tous ses textes viennent de config/settings.yaml (`interface.footer`), par `meta.footer` ; sans ce bloc, aucun bas de page.
   L'ancien pied de page (date de préparation, lieu de l'outil, sources) a été retiré le même jour à 7 h 41 et n'est pas revenu. */
function pied(D) {
  var b = D.meta && D.meta.footer;
  if (!b || !b.name) return "";
  var ligne = function (classe, t) { return t ? '<div class="' + classe + '">' + esc(t) + "</div>" : ""; };
  var fin = (b.contacts || []).map(function (c) { return '<a href="mailto:' + esc(c) + '">' + esc(c) + "</a>"; });
  if (b.licence) fin.push(b.licence_url ? '<a href="' + esc(b.licence_url) + '" target="_blank" rel="noopener">' + esc(b.licence) + "</a>" : "<span>" + esc(b.licence) + "</span>");
  fin.push("<span>" + esc(b.name + (b.version ? " " + b.version : "")) + "</span>");
  return '<div class="vm-bas">'
    + (D.meta.logo ? '<img class="vm-bas-logo" src="' + esc(D.meta.logo) + '" alt="Sceau de la Présidence de la République">' : "")
    + ligne("vm-bas-nom", b.name) + ligne("vm-bas-sys", b.system) + ligne("vm-bas-devise", b.motto) + '<hr class="vm-bas-trait">'
    + (b.developers || b.team ? '<div class="vm-bas-dev">' + (b.developers ? 'Développé par <span class="vm-bas-noms">' + esc(b.developers) + "</span>" : "")
        + (b.developers && b.team ? '<span class="vm-bas-sep" aria-hidden="true">│</span>' : "") + esc(b.team || "") + "</div>" : "")
    + ligne("vm-bas-l", b.unit) + ligne("vm-bas-l", b.institutions)
    + '<div class="vm-bas-bar" aria-hidden="true"><span></span><span></span><span></span></div>'
    + '<div class="vm-bas-fin">' + fin.join(" · ") + "</div></div>";
}
function rendre(D, st) {
  if (st.tab === "epidemio") st.tab = "apercu";      // onglet Épidémiologie retiré (demande du 21/12/2026) : son ancienne adresse conduit à la Vue d'ensemble
  if (st.tab === "population") { st.tab = "reseau"; st.resMode = "population"; }      // ancienne adresse de l'onglet Population : il est devenu un sous-bouton de l'onglet Réseau
  for (var k in EXPORTS) delete EXPORTS[k];
  return {entete: enTete(D), onglets: onglets(st), filtres: filtres(D, st), page: aideFond(st) + (SECTIONS[st.tab] || apercu)(D, st), pied: pied(D)};
}

/* ---------------------------------------------------------------- navigateur */
function demarrer() {
  var D = root.EMIP_DATA, doc = root.document, page = doc.getElementById("page");
  if (!D) {
    page.innerHTML = '<p class="vm-alerte"><b>Données absentes.</b> Dans le terminal, depuis le dossier du projet, lancer <code>python -m src.monitoring.dashboard_export</code> : la commande prépare les données et rouvre cette page.</p>';
    return;
  }
  var st = etatInitial(), depuis = (root.location.hash || "").slice(1);
  if (SECTIONS[depuis]) st.tab = depuis;
  try { st.fond = root.localStorage.getItem("emip_fond"); } catch (e) { st.fond = null; }      // dernier fond choisi sur cet ordinateur
  if (pageFichier()) (function () {              // ouverte par double-clic : si le lanceur sert déjà ce dossier, la page se rouvre à son adresse, où les fonds de carte s'affichent
    var dossier = decodeURIComponent(root.location.pathname).replace(/\/[^\/]*$/, ""), trouve = false;
    SONDES.forEach(function (port) {            // tous les ports à la fois : un port muet ne retarde pas les autres
      var image = new root.Image();
      image.onload = function () { if (trouve) return; trouve = true; root.location.replace("http://127.0.0.1:" + port + "/index.html" + (root.location.hash || "")); };
      image.src = "http://127.0.0.1:" + port + "/emip_local.gif?d=" + cleDossier(dossier);      // seule une empreinte du dossier est envoyée, à cet ordinateur seulement
    });
  })();
  if (st.fond == null) st.fond = root.location.protocol === "file:" ? "" : "osm";               // premier affichage : fond OpenStreetMap si la page est servie par le lanceur, aucun si elle est ouverte par double-clic
  function afficher(garderFocus) {
    var r = rendre(D, st);
    doc.getElementById("entete").innerHTML = r.entete; doc.getElementById("onglets").innerHTML = r.onglets;
    var barre = doc.getElementById("filtres"), actif = doc.activeElement, cal = actif && actif.matches && actif.matches('#filtres input[type="date"][data-etat]') ? actif : null, gardee = false;
    if (cal) {                                 // un calendrier est en cours d'usage : la barre n'est pas remplacée, pour que la saisie du jour, du mois et de l'année au clavier ne soit pas interrompue
      var neuf = doc.createElement("div"); neuf.innerHTML = r.filtres;
      var memes = function (x) { return Array.prototype.map.call(x.querySelectorAll("[data-etat]"), function (e) { return e.getAttribute("data-etat"); }).join(","); };
      var jumeau = neuf.querySelector('input[type="date"][data-etat="' + cal.getAttribute("data-etat") + '"]');
      if (jumeau && jumeau.value === cal.value && memes(neuf) === memes(barre)) {      // même barre, et le jour saisi est bien celui retenu : seuls l'autre calendrier et le rappel de la période changent
        Array.prototype.forEach.call(neuf.querySelectorAll('input[type="date"][data-etat]'), function (n) {
          var e = barre.querySelector('input[type="date"][data-etat="' + n.getAttribute("data-etat") + '"]'); if (e && e !== cal) e.value = n.value; });
        var note = barre.querySelector(".vm-filtre-note"), noteN = neuf.querySelector(".vm-filtre-note"); if (note && noteN) note.innerHTML = noteN.innerHTML;
        gardee = true;
      }
    }
    if (!gardee) barre.innerHTML = r.filtres;
    page.innerHTML = r.page; var bas = doc.getElementById("pied"); if (bas) bas.innerHTML = r.pied;
    doc.title = "EMIP · " + TABS.filter(function (t) { return t[0] === st.tab; })[0][1];
    if (garderFocus) { var e = doc.querySelector('[data-etat="' + garderFocus + '"]'); if (e && e.tagName === "SELECT") e.focus(); }
    if (st.tab === "reseau" || st.tab === "epidemio" || st.tab === "population") chargerZone();
    if (st.tab === "reseau") { chargerFlux(); chargerOD(); chargerAxes(); }
    if (st.tab === "risque") chargerFlux();
    CARTES.fond = fondCourant(st);
    tracerCanevas(); activerCartes();
    monterAjouts();
  }
  /* ---- ajout de données : les deux emplacements de l'onglet Données parlent au lanceur local (127.0.0.1) */
  var AJOUT = {minuteur: null, suivi: false, envoi: false};
  function monterAjouts() {
    if (AJOUT.minuteur) { root.clearTimeout(AJOUT.minuteur); AJOUT.minuteur = null; }
    var bloc = doc.getElementById("ajouts");
    if (!bloc) return;
    var suivi = doc.getElementById("ajout-suivi"), formulaires = Array.prototype.slice.call(bloc.querySelectorAll("form[data-ajout]"));
    function dire(classe, texte) { suivi.innerHTML = '<p class="' + classe + '">' + texte + "</p>"; }
    if (pageFichier()) {
      dire("vm-note", "Pour ajouter des données, ouvrir l'outil par un double-clic sur « Ouvrir EMIP.command » (ou <code>python scripts/serveur_local.py</code>) : c'est le lanceur qui range le fichier et refait les calculs.");
      return;
    }
    function boutons(etat) {
      var libre = etat && etat.possibles.ajout && !(etat.travail && etat.travail.statut === "en_cours") && !AJOUT.envoi;
      formulaires.forEach(function (f) {
        var fichier = f.querySelector('input[type="file"]'), ref = f.querySelector('input[type="checkbox"]');
        f.querySelector("button").disabled = !(libre && fichier.files && fichier.files.length);
        fichier.disabled = !libre;
        if (ref && etat && etat.possibles.ajout) { ref.disabled = !etat.possibles.reference; if (!etat.possibles.reference) { ref.checked = false; ref.parentNode.title = etat.possibles.raison_reference || ""; } }
      });
    }
    function peindre(etat) {
      AJOUT.etat = etat;
      (etat.emplacements || []).forEach(function (e) { var p = bloc.querySelector('[data-en-place="' + e.cle + '"]'); if (p) p.innerHTML = etat.possibles.ajout ? ajoutEnPlace(e) : ""; });
      if (!AJOUT.envoi) suivi.innerHTML = (etat.possibles.ajout ? "" : '<p class="vm-alerte">' + esc(etat.possibles.raison) + "</p>") + ajoutSuivi(etat.travail);
      boutons(etat);
      var t = etat.travail;
      if (t && t.statut === "en_cours") { AJOUT.suivi = true; AJOUT.minuteur = root.setTimeout(rafraichir, 1500); }
      else if (AJOUT.suivi) {                     // l'ajout suivi vient de finir : la page se recharge pour lire les nouvelles données
        AJOUT.suivi = false;
        if (t && t.statut !== "echec") AJOUT.minuteur = root.setTimeout(function () { root.location.hash = "donnees"; root.location.reload(); }, 2500);
      }
    }
    function rafraichir() {
      root.fetch("/api/etat", {cache: "no-store"}).then(function (r) { if (!r.ok) throw new Error("réponse " + r.status); return r.json(); }).then(peindre)
        .catch(function () {
          if (AJOUT.suivi) { AJOUT.minuteur = root.setTimeout(rafraichir, 3000); return; }      // lanceur occupé ou relancé : nouvel essai
          boutons(null);
          dire("vm-note", "L'ajout de données n'est pas proposé par ce lanceur. Fermer sa fenêtre, puis rouvrir l'outil par « Ouvrir EMIP.command ».");
        });
    }
    formulaires.forEach(function (f) {
      var fichier = f.querySelector('input[type="file"]'), date = f.querySelector('input[type="date"]'), ref = f.querySelector('input[type="checkbox"]');
      fichier.addEventListener("change", function () {
        var nom = fichier.files && fichier.files[0] ? fichier.files[0].name : "", m = /(^|\D)(\d{8})(\D|$)/.exec(nom);
        if (date && m) {                         // date du nom : JJMMAAAA ou AAAAMMJJ
          var c = m[2], a = /^(19|20)\d\d(0[1-9]|1[0-2])/.test(c) ? [c.slice(0, 4), c.slice(4, 6), c.slice(6)] : [c.slice(4), c.slice(2, 4), c.slice(0, 2)];
          date.value = a.join("-");
        }
        boutons(AJOUT.etat);
      });
      f.addEventListener("submit", function (ev) {
        ev.preventDefault();
        var choisi = fichier.files && fichier.files[0];
        if (!choisi || AJOUT.envoi) return;
        if (date && !date.value) { dire("vm-alerte", "Indiquer la date de l'export avant d'ajouter la liste linéaire."); return; }
        var x = new root.XMLHttpRequest(), adresse = "/api/ajouter?emplacement=" + encodeURIComponent(f.getAttribute("data-ajout")) + "&nom=" + encodeURIComponent(choisi.name)
          + (date ? "&date=" + encodeURIComponent(date.value) : "") + (ref && ref.checked ? "&reference=1" : "");
        AJOUT.envoi = true; boutons(AJOUT.etat);
        dire("vm-note vm-ajout-cours", "Envoi du fichier au lanceur de cet ordinateur…");
        x.open("POST", adresse);
        x.setRequestHeader("X-EMIP-Ajout", "1"); x.setRequestHeader("Content-Type", "application/octet-stream");
        x.upload.onprogress = function (e) { if (e.lengthComputable) dire("vm-note vm-ajout-cours", "Envoi du fichier au lanceur de cet ordinateur : " + Math.round(100 * e.loaded / e.total) + " %"); };
        x.onload = function () {
          var j = null;
          try { j = JSON.parse(x.responseText); } catch (e) { j = null; }
          AJOUT.envoi = false;
          if (j && j.ok) { fichier.value = ""; AJOUT.suivi = true; rafraichir(); }
          else { dire("vm-alerte", "<b>Fichier refusé.</b> " + esc(j && j.message ? j.message : "Le lanceur a répondu " + x.status + ".")); boutons(AJOUT.etat); }
        };
        x.onerror = function () { AJOUT.envoi = false; dire("vm-alerte", "Le lanceur ne répond pas : vérifier que sa fenêtre est toujours ouverte."); boutons(AJOUT.etat); };
        x.send(choisi);
      });
    });
    rafraichir();
  }
  function tracerFlux() { dessinerFlux(D, modeReseau(D, st) === "od" ? odVue() : st); }      // carte d'ensemble : celle de l'onglet, ou celle de « Départ et arrivée » tant que rien n'est choisi
  /* ---- cartes dynamiques : zoom, déplacement, fonds de carte (navigateur seulement) */
  var NS = "http://www.w3.org/2000/svg", sessions = {};
  var DESSINS = {"carte-reseau": function () { dessinerReseau(D, st); }, "carte-flux": tracerFlux, "carte-od": function () { dessinerOD(D, st); }, "carte-couches": function () { dessinerCouches(D, st); }};
  function tracerCanevas() { Object.keys(DESSINS).forEach(function (id) { if (doc.getElementById(id)) DESSINS[id](); }); }
  function typeGoogle(f) { return f === "google_sat" ? "satellite" : "roadmap"; }
  function sessionGoogle(f) {                  // jeton de session de l'API Map Tiles de Google, demandé une fois par type de fond
    var s = sessions[f];
    if (s) return s;
    s = sessions[f] = {demande: true};
    root.fetch("https://tile.googleapis.com/v1/createSession?key=" + encodeURIComponent(cleGoogle()), {method: "POST", headers: {"Content-Type": "application/json"},
        body: JSON.stringify({mapType: typeGoogle(f), language: "fr-FR", region: "CD"})})
      .then(function (r) { if (!r.ok) throw new Error("réponse " + r.status); return r.json(); })
      .then(function (j) { s.demande = false; s.jeton = j.session; poserFonds(); })
      .catch(function (e) { s.demande = false; s.erreur = String((e && e.message) || e); poserFonds(); });
    return s;
  }
  function urlTuile(f, t) {
    var u = FOND_URL[f === "osm" ? "osm" : "google"].replace("{z}", t.z).replace("{x}", t.x).replace("{y}", t.y);
    return f === "osm" ? u : u + "?session=" + encodeURIComponent(sessions[f].jeton) + "&key=" + encodeURIComponent(cleGoogle());
  }
  function poserTuiles(conteneur, vue, svg) {    // conteneur : <g> d'une carte SVG, ou <div> placé sous un canevas ; les tuiles déjà posées sont gardées
    var f = CARTES.fond, garde = {}, anciennes = conteneur._t || {};
    if (f && vue && (f === "osm" || sessionGoogle(f).jeton)) tuilesVisibles(vue, FOND_ZMAX[f === "osm" ? "osm" : "google"]).forEach(function (t) {
      var cle = f + "/" + t.z + "/" + t.x + "/" + t.y, e = anciennes[cle];
      if (!e) {
        e = svg ? doc.createElementNS(NS, "image") : doc.createElement("img");
        if (svg) { e.setAttribute("preserveAspectRatio", "none"); e.setAttribute("href", urlTuile(f, t)); } else { e.alt = ""; e.draggable = false; e.referrerPolicy = "strict-origin-when-cross-origin"; e.src = urlTuile(f, t); }
        e.addEventListener("error", function () { e.style.display = "none"; });
        conteneur.appendChild(e);
      }
      if (svg) { e.setAttribute("x", t.gauche.toFixed(2)); e.setAttribute("y", t.haut.toFixed(2)); e.setAttribute("width", (t.cote + 0.3).toFixed(2)); e.setAttribute("height", (t.cote + 0.3).toFixed(2)); }
      else { e.style.left = t.gauche.toFixed(1) + "px"; e.style.top = t.haut.toFixed(1) + "px"; e.style.width = (t.cote + 0.5).toFixed(1) + "px"; e.style.height = (t.cote + 0.5).toFixed(1) + "px"; }
      garde[cle] = e;
    });
    Object.keys(anciennes).forEach(function (cle) { if (!garde[cle]) anciennes[cle].remove(); });
    conteneur._t = garde;
  }
  function credit(cadreEl) {                    // mention obligatoire du fond de carte, en bas à droite de la carte
    var e = cadreEl.querySelector(".vm-credit"), f = CARTES.fond, s = f && f !== "osm" ? sessions[f] : null;
    if (!e) { e = doc.createElement("div"); e.className = "vm-credit"; cadreEl.appendChild(e); }
    e.style.display = f ? "" : "none";
    if (f === "osm") e.innerHTML = '© les contributeurs d\'<a href="https://www.openstreetmap.org/copyright" target="_blank" rel="noopener">OpenStreetMap</a>';
    else if (f) e.innerHTML = '<img src="assets/google_logo.png" alt="Google" onerror="this.replaceWith(document.createTextNode(\'Google\'))"><span>' + esc(s && s.erreur ? "fond Google indisponible (" + s.erreur + ")" : (s && s.droits) || "Données cartographiques © Google") + "</span>";
  }
  var droitsPrevus = null;
  function droitsGoogle(vue) {                  // mention de droits propre à la zone affichée, demandée à Google après chaque déplacement
    var f = CARTES.fond, s = sessions[f];
    if (!f || f === "osm" || !s || !s.jeton || !vue) return;
    clearTimeout(droitsPrevus);
    droitsPrevus = setTimeout(function () {
      var inv = function (x, y) { return [(x - vue.a) / vue.b, 360 / Math.PI * Math.atan(Math.exp((vue.c - y) / vue.b * Math.PI / 180)) - 90]; }, hg = inv(0, 0), bd = inv(vue.L, vue.H);
      var z = Math.max(0, Math.min(FOND_ZMAX.google, Math.round(Math.log(360 * vue.b / 256) / Math.LN2)));
      root.fetch("https://tile.googleapis.com/tile/v1/viewport?session=" + encodeURIComponent(s.jeton) + "&key=" + encodeURIComponent(cleGoogle()) + "&zoom=" + z + "&north=" + hg[1].toFixed(5) + "&south=" + bd[1].toFixed(5)
          + "&west=" + hg[0].toFixed(5) + "&east=" + bd[0].toFixed(5))
        .then(function (r) { return r.ok ? r.json() : null; }).then(function (j) { if (j && j.copyright) { s.droits = j.copyright; doc.querySelectorAll(".vm-carte-cadre").forEach(credit); } }).catch(function () { /* la mention générale reste affichée */ });
    }, 900);
  }
  function envelopper(el) {                     // cadre placé autour de la carte : il porte les boutons de zoom, la mention du fond et, pour un canevas, les tuiles
    var d = doc.createElement("div");
    d.className = "vm-carte-cadre"; el.parentNode.insertBefore(d, el); d.appendChild(el);
    return d;
  }
  function poserEclair(cadreEl) {               // équipement du point choisi, posé dans le coin de la carte quand sa fiche complète est juste dessous
    var f = doc.getElementById("fiche-point");
    if (!f || f.closest(".vm-card") !== cadreEl.closest(".vm-card")) return;
    var h = pcEclair(D, st);
    if (!h) return;
    var e = doc.createElement("div");
    e.className = "vm-eclair"; e.innerHTML = h; cadreEl.appendChild(e);
  }
  function boutonsZoom(cadreEl, agir) {
    var b = doc.createElement("div");
    b.className = "vm-zoom-b";
    [["+", "Zoomer", 1.7], ["−", "Dézoomer", 1 / 1.7], ["⟲", "Revenir à la vue d'ensemble", 0]].forEach(function (q) {
      var e = doc.createElement("button");
      e.type = "button"; e.textContent = q[0]; e.title = q[1]; e.setAttribute("aria-label", q[1]); e.addEventListener("click", function (ev) { ev.stopPropagation(); agir(q[2]); });
      b.appendChild(e);
    });
    cadreEl.appendChild(b);
  }
  function filtreZoom(el, cle) {                // la molette ne zoome qu'après un clic sur la carte (ou avec Ctrl, ou par pincement) : sinon elle fait défiler la page
    el._actif = !!cle && CARTES.active === cle;  // un clic sur un point réaffiche la page : la carte cliquée reste celle que la molette zoome
    el.addEventListener("pointerdown", function () { el._actif = true; CARTES.active = cle; });
    el.addEventListener("mouseleave", function () { el._actif = false; if (CARTES.active === cle) CARTES.active = null; });
    return function (ev) { return ev.type === "wheel" ? !!el._actif || ev.ctrlKey || ev.metaKey : !ev.button; };
  }
  function activerSVG(svg, rang) {
    var g = svg.querySelector("g.vm-zoom"), m = (svg.getAttribute("data-merc") || "").split(",").map(Number);
    if (!g || m.length !== 3 || m.some(isNaN)) return;
    var vb = svg.viewBox.baseVal, W = vb.width, H = vb.height, cle = [st.tab, rang, svg.getAttribute("aria-label"), svg.getAttribute("data-merc")].join("|");
    var cadreEl = envelopper(svg), fond = doc.createElementNS(NS, "g");
    fond.setAttribute("class", "vm-fond"); svg.insertBefore(fond, g);
    svg.classList.toggle("vm-avec-fond", !!CARTES.fond);
    var vue = function (t) { return {a: t.x + t.k * m[1], b: t.k * m[0], c: t.y + t.k * m[2], L: W, H: H, densite: Math.min(2, root.devicePixelRatio || 1) * (svg.clientWidth || W) / W}; };
    var appliquer = function (t) {
      g.setAttribute("transform", "translate(" + t.x + "," + t.y + ") scale(" + t.k + ")");
      svg.style.setProperty("--ik", 1 / t.k);
      CARTES.vues[cle] = {k: t.k, x: t.x, y: t.y};
      svg._vue = vue(t); poserTuiles(fond, svg._vue, true); droitsGoogle(svg._vue);
    };
    var zoom = d3.zoom().scaleExtent([1, 120]).translateExtent([[-W * 0.6, -H * 0.6], [W * 1.6, H * 1.6]]).filter(filtreZoom(svg, cle)).on("zoom", function (ev) { appliquer(ev.transform); });
    var sel = d3.select(svg).call(zoom), v = CARTES.vues[cle];
    svg._fond = fond;
    sel.call(zoom.transform, v ? d3.zoomIdentity.translate(v.x, v.y).scale(v.k) : d3.zoomIdentity);
    boutonsZoom(cadreEl, function (f) { if (f) sel.transition().duration(180).call(zoom.scaleBy, f); else sel.transition().duration(180).call(zoom.transform, d3.zoomIdentity); });
    credit(cadreEl); poserEclair(cadreEl);
  }
  function activerCanevas(toile) {
    var id = toile.id, cadreEl = envelopper(toile), fond = doc.createElement("div"), bulle = doc.createElement("div"), prevu = null;
    fond.className = "vm-tuiles"; cadreEl.insertBefore(fond, toile); bulle.className = "vm-bulle"; cadreEl.appendChild(bulle);
    toile.classList.add("vm-carte"); toile.style.position = "relative"; toile.style.background = CARTES.fond ? "transparent" : "#fbfcfd"; toile._fond = fond;
    var L = toile.clientWidth, H = toile.clientHeight;
    var retracer = function () { var t0 = root.performance ? root.performance.now() : 0; prevu = null; DESSINS[id](); toile._ms = root.performance ? root.performance.now() - t0 : null; poserTuiles(fond, toile._vue, false); droitsGoogle(toile._vue); };
    var zoom = d3.zoom().scaleExtent([1, 600]).translateExtent([[-L, -H], [2 * L, 2 * H]]).filter(filtreZoom(toile, id)).on("zoom", function (ev) {
      var v = CARTES.vues[id];
      if (!v) return;
      v.k = ev.transform.k; v.x = ev.transform.x; v.y = ev.transform.y; bulle.style.display = "none";
      if (!prevu) prevu = root.requestAnimationFrame(retracer);
    });
    var sel = d3.select(toile).call(zoom), v = CARTES.vues[id];
    if (v) toile.__zoom = d3.zoomIdentity.translate(v.x, v.y).scale(v.k);      // la vue gardée est reprise sans retracer : la carte vient de l'être
    boutonsZoom(cadreEl, function (f) { if (f) sel.transition().duration(180).call(zoom.scaleBy, f); else sel.transition().duration(180).call(zoom.transform, d3.zoomIdentity); });
    toile.addEventListener("mousemove", function (ev) {
      if (!toile._survol || ev.buttons) { bulle.style.display = "none"; return; }
      var r = toile.getBoundingClientRect(), x = ev.clientX - r.left, y = ev.clientY - r.top, t = toile._survol(x, y);
      bulle.textContent = t || ""; bulle.style.display = t ? "block" : "none"; toile.style.cursor = toile._clic && toile._clic(x, y) ? "pointer" : "";
      if (t) { bulle.style.left = Math.min(x + 14, Math.max(0, r.width - 330)) + "px"; bulle.style.top = (y + 16) + "px"; }
    });
    toile.addEventListener("mouseleave", function () { bulle.style.display = "none"; });
    toile.addEventListener("click", function (ev) {       // clic sans déplacement sur un point existant : sa fiche s'ouvre (un second clic la referme)
      if (!toile._clic) return;
      var r = toile.getBoundingClientRect(), q = toile._clic(ev.clientX - r.left, ev.clientY - r.top);
      if (q) choisirSurCarte(q[0], q[1]);
    });
    poserTuiles(fond, toile._vue, false); credit(cadreEl); droitsGoogle(toile._vue); poserEclair(cadreEl);
  }
  function poserFonds() {                       // après l'arrivée d'un jeton Google : tuiles et mentions de toutes les cartes affichées
    doc.querySelectorAll("svg.vm-carte").forEach(function (svg) { if (svg._fond) poserTuiles(svg._fond, svg._vue, true); });
    Object.keys(DESSINS).forEach(function (id) { var t = doc.getElementById(id); if (t && t._fond) poserTuiles(t._fond, t._vue, false); });
    doc.querySelectorAll(".vm-carte-cadre").forEach(credit);
  }
  function activerCartes() {
    doc.querySelectorAll("svg.vm-carte").forEach(activerSVG);
    Object.keys(DESSINS).forEach(function (id) { var t = doc.getElementById(id); if (t) activerCanevas(t); });
  }
  var demandes = {};
  function chargerZone() {                     // un fichier par zone de santé, lu seulement quand la zone est affichée
    var cartes = D.network && D.network.maps, z = st.zone;
    if (!z || !cartes || !cartes[z] || (root.EMIP_RESEAU && root.EMIP_RESEAU[z]) || demandes[z]) return;
    demandes[z] = true;
    var s = doc.createElement("script");
    s.src = "data/reseau/" + cartes[z].file;
    s.onload = function () { afficher(); };
    s.onerror = function () { var a = doc.getElementById("reseau-attente"); if (a) a.textContent = "Carte introuvable (data/reseau/" + cartes[z].file + ") : relancer python -m src.monitoring.dashboard_export."; };
    doc.head.appendChild(s);
  }
  function chargerFlux() {                     // carte d'ensemble des flux, lue seulement quand elle est affichée
    var o = fluxCalcules(D) && D.network.flows.overview;
    var itineraires = modeReseau(D, st) === "od";
    var reseauOnglet = st.tab === "reseau" && (itineraires || (modeReseau(D, st) === "carte" && !st.zone && vueReseau(D, st) === "flux"));
    var couche = st.tab === "risque" && st.risVue === "placer" && !!D.siting_epi && couches(st).indexOf("reseau") >= 0;      // couche « réseau chargé » de la carte à couches
    if (!o || root.EMIP_FLUX || demandes._flux || !(reseauOnglet || couche)) return;
    demandes._flux = true;
    var s = doc.createElement("script");
    s.src = "data/reseau/" + o.file;
    s.onload = function () { afficher(); };
    s.onerror = function () { var a = doc.getElementById("flux-attente") || doc.getElementById("od-attente"); if (a) a.textContent = "Carte introuvable (data/reseau/" + o.file + ") : relancer python -m src.monitoring.dashboard_export."; };
    doc.head.appendChild(s);
  }
  function chargerOD() {                       // itinéraires des zones lues pour la sélection (une zone, ou toutes celles d'une province), lus seulement quand ils servent
    var od = odDisponible(D);
    if (!od || modeReseau(D, st) !== "od") return;
    odLecture(D, st).ids.forEach(function (a) {
      if ((root.EMIP_OD && root.EMIP_OD[a]) || demandes["od:" + a]) return;
      demandes["od:" + a] = true;
      var s = doc.createElement("script");
      s.src = "data/od/" + od[a].file;
      s.onload = function () {                 // la page est refaite quand tout est lu ; d'ici là, seul le décompte avance
        var ids = odLecture(D, st).ids, lues = ids.filter(function (id) { return root.EMIP_OD && root.EMIP_OD[id]; }).length, e = doc.getElementById("od-attente");
        if (lues < ids.length && e) e.textContent = "Chargement des itinéraires : " + nf(lues) + " zones lues sur " + nf(ids.length) + "…"; else afficher();
      };
      s.onerror = function () { var e = doc.getElementById("od-attente"); if (e) e.textContent = "Itinéraires introuvables (data/od/" + od[a].file + ") : relancer python -m src.monitoring.dashboard_export."; };
      doc.head.appendChild(s);
    });
  }
  function chargerAxes() {                     // tracé de l'axe de la paire choisie : le réseau des axes (une fois) et l'arbre de la zone de départ, lus seulement quand ils servent
    var X = axeSelection(D, st), A = axes(D);
    if (!X || !X.p.relie || !A.files || !A.files[X.p.de.cle]) return;
    var lire = function (cle, fichier, deja) {
      if (deja || demandes[cle]) return;
      demandes[cle] = true;
      var s = doc.createElement("script");
      s.src = "data/axes/" + fichier;
      s.onload = function () { var Y = axeSelection(D, st); if (root.EMIP_AXES && Y && root.EMIP_AXE && root.EMIP_AXE[Y.p.de.cle]) afficher(); };
      s.onerror = function () { var e = doc.getElementById("axe-attente"); if (e) e.textContent = "Tracé introuvable (data/axes/" + fichier + ") : relancer python -m src.monitoring.dashboard_export."; };
      doc.head.appendChild(s);
    };
    lire("axes", A.index, !!root.EMIP_AXES);
    lire("axe:" + X.p.de.cle, A.files[X.p.de.cle], !!(root.EMIP_AXE && root.EMIP_AXE[X.p.de.cle]));
  }
  var attente = null;
  root.addEventListener("resize", function () { clearTimeout(attente); attente = setTimeout(function () { tracerCanevas(); poserFonds(); }, 150); });
  function regler(cle, valeur) {
    if (cle === "w0" || cle === "w1" || cle === "pcW0" || cle === "pcW1") valeur = parseInt(valeur, 10);
    if (cle === "j0" || cle === "j1" || cle === "pcJ0" || cle === "pcJ1") valeur = choisirJour(D, st, cle, valeur);
    if (cle === "resOuverts") valeur = basculer(st.resOuverts, valeur);
    if (cle === "pcDetail") { valeur = st.pcDetail === "1" || st.pcBloc || st.pcVue ? "" : "1"; if (!valeur) { st.pcBloc = ""; st.pcVue = ""; } }      // bouton des tableaux détaillés : ouvre, ou referme et oublie le bloc affiché
    st[cle] = valeur;
    if (cle === "fond") { try { root.localStorage.setItem("emip_fond", valeur); } catch (e) { /* le choix vaut pour cette session */ } }
    if (cle === "province") { st.zone = ""; st.mobZone = ""; st.aire = ""; }
    if (cle === "province" || cle === "zone") { st.odA = ""; st.odB = ""; st.odPA = ""; st.odPB = ""; st.pcPoint = ""; }
    if (cle === "odA" && !valeur && st.zone && !st.odPA) st.odPA = (odNoms(D)[st.zone] || [])[1] || "";      // « toutes les zones » demandé alors que le filtre du haut porte une zone : sa province reste, la zone n'est plus imposée
    if (cle === "odPA") st.odA = "";
    if (cle === "odPB") st.odB = "";
    if (cle === "zone" || cle === "matrix") st.mobZone = "";
    if (cle === "zone") st.aire = "";
    afficher(cle);
  }
  function choisirSurCarte(cle, val) {           // point cliqué sur une carte : la vue de la carte ne bouge pas ; l'équipement du point s'affiche sur la carte, sa fiche complète dessous
    if (cle === "pcPoint") st.pcDepuis = "carte";
    if (cle === "mobZone") { regler(cle, mobZoneAffichee(D, st) === val ? "ensemble" : val); return; }      // zone de la carte de l'onglet Mobilité : un second clic sur la zone affichée revient à l'ensemble des flux
    regler(cle, st[cle] === val ? "" : val);
  }
  doc.addEventListener("click", function (ev) {
    var t = ev.target.closest("[data-tab],[data-export],button[data-etat],[data-clic]");
    if (!t && ev.target.closest("svg.vm-carte") && doc.elementsFromPoint) {      // clic sur un lien tracé par-dessus une zone ou un point cliquable : c'est l'élément cliquable situé dessous qui est choisi
      t = doc.elementsFromPoint(ev.clientX, ev.clientY).filter(function (e) { return e.hasAttribute && e.hasAttribute("data-clic"); })[0] || null;
    }
    if (!t) return;
    if (t.dataset.tab) { st.tab = t.dataset.tab; try { root.history.replaceState(null, "", "#" + st.tab); } catch (e) { /* adresse inchangée */ } afficher(); root.scrollTo(0, 0); }
    else if (t.dataset.export) {
      var a = doc.createElement("a"), url = root.URL.createObjectURL(new root.Blob([csv(t.dataset.export)], {type: "text/csv;charset=utf-8"}));
      a.href = url; a.download = "emip_" + t.dataset.export.replace(/[^\w-]+/g, "_") + "_" + (D.meta.data_date || "") + ".csv";
      doc.body.appendChild(a); a.click(); a.remove(); setTimeout(function () { root.URL.revokeObjectURL(url); }, 2000);
    } else if (t.hasAttribute("data-clic")) choisirSurCarte(t.getAttribute("data-etat"), t.getAttribute("data-valeur"));      // point d'une carte : un second clic le désélectionne
    else regler(t.dataset.etat, t.dataset.valeur);
  });
  /* Calendriers : un jour cliqué dans le calendrier est appliqué aussitôt. Un jour tapé au clavier passe par des dates incomplètes (le jour, puis le mois, puis
     l'année) : il n'est appliqué qu'à la touche Entrée ou à la sortie du champ. Si le champ est quitté par un clic, le clic est servi d'abord. */
  var calSaisi = null, calAttente = null, sourisBas = false;
  function appliquerCal() { if (!calAttente) return; var c = calAttente; calAttente = null; regler(c[0], c[1]); }
  doc.addEventListener("mousedown", function () { sourisBas = true; }, true);
  doc.addEventListener("mouseup", function () { sourisBas = false; if (calAttente) setTimeout(appliquerCal, 0); }, true);
  doc.addEventListener("keydown", function (ev) {
    var c = ev.target;
    if (!(c.matches && c.matches('input[type="date"][data-etat]'))) return;
    if (ev.key === "Enter") { calSaisi = null; regler(c.dataset.etat, c.value); }
    else if (ev.key !== "Tab" && ev.key !== "Shift" && ev.key !== "Escape") calSaisi = c;
  });
  doc.addEventListener("focusout", function (ev) {
    if (!calSaisi || ev.target !== calSaisi) return;
    calAttente = [calSaisi.dataset.etat, calSaisi.value]; calSaisi = null;
    if (!sourisBas) appliquerCal();
  });
  doc.addEventListener("change", function (ev) {
    if (ev.target.matches("select[data-etat]")) { if (ev.target.dataset.etat === "pcPoint") st.pcDepuis = "liste"; regler(ev.target.dataset.etat, ev.target.value); }
    else if (ev.target.matches('input[type="date"][data-etat]')) { if (ev.target !== calSaisi) regler(ev.target.dataset.etat, ev.target.value); }      // jour choisi dans le calendrier : appliqué tout de suite ; saisi au clavier : voir plus bas
    else if (ev.target.matches("input[data-couche]")) {       // couche cochée ou décochée : seule la carte est retracée, sa vue ne bouge pas
      var cochees = Array.prototype.filter.call(doc.querySelectorAll("input[data-couche]"), function (e) { return e.checked; }).map(function (e) { return e.getAttribute("data-couche"); });
      st.risCouches = cochees.length ? cochees.join(",") : "aucune";
      chargerFlux(); dessinerCouches(D, st);
    }
  });
  afficher();
}

var api = {anaListe: anaListe, analyses: analyses, ANA_ETATS: ANA_ETATS, axes: axes, axeLieu: axeLieu, axePaire: axePaire, axeSelection: axeSelection, axeTrace: axeTrace, axeRivieres: axeRivieres, mobZoneAffichee: mobZoneAffichee, pcMode: pcMode, pointsProposes: pointsProposes, choisirJour: choisirJour, semaineDuJour: semaineDuJour, bornesCalendrier: bornesCalendrier, calendriers: calendriers, finSemaine: finSemaine, estJour: estJour, nomOnglet: nomOnglet, methodes: methodes, metListe: metListe, metStatuts: MET_STATUTS, tableModules: tableModules, lieuPage: lieuPage, pied: pied, epidemio: epidemio, ajouts: ajouts, ajoutEnPlace: ajoutEnPlace, ajoutSuivi: ajoutSuivi, odChoix: odChoix, odInverse: odInverse, odPoids: odPoids, basculer: basculer, tableauxReseau: tableauxReseau, ligneReseau: ligneReseau, trajetsSelection: trajetsSelection, risZones: risZones, risCategories: risCategories, decouper: decouper, pcDotation: pcDotation, pcRapportage: pcRapportage, centralites: centralites, rangCentralite: rangCentralite, mercLat: mercLat, planMercator: planMercator, tuilesVisibles: tuilesVisibles, fondCourant: fondCourant, couches: couches, epiContexte: epiContexte, classesCas: classesCas, CARTES: CARTES, pcVueGenerale: pcVueGenerale, empreinte: empreinte, cleDossier: cleDossier, aideFond: aideFond, SONDES: SONDES, pcId: pcId, pcQualite: pcQualite, pcEquipement: pcEquipement, pcEclair: pcEclair, pcCleNom: pcCleNom, pcIndex: pcIndex, pcListe: pcListe, pcDuPoint: pcDuPoint, pcCle: pcCle, pcChoisi: pcChoisi, pcDuRegistre: pcDuRegistre, pcSymboles: pcSymboles, emplContexte: emplContexte, odCalcul: odCalcul, odLignes: odLignes, odLecture: odLecture, odEnsembles: odEnsembles, distPaire: distPaire, distances: distances, fluxEnsemble: fluxEnsemble, pcActivite: pcActivite, pcAlertes: pcAlertes, pcRegistre: pcRegistre, chargeAires: chargeAires, decoder: decoder, decoderFlux: decoderFlux, classesFlux: classesFlux, selectionFlux: selectionFlux, rendre: rendre, etatInitial: etatInitial, epiAgg: epiAgg, airesAgg: airesAgg, comparaison: comparaison, zonesSel: zonesSel, pointsLocalises: pointsLocalises, csv: csv, EXPORTS: EXPORTS, TABS: TABS, nf: nf, dateFr: dateFr};
root.EMIP_PAGE = api;
if (typeof module !== "undefined" && module.exports) module.exports = api;
if (root.document) { if (root.document.readyState === "loading") root.document.addEventListener("DOMContentLoaded", demarrer); else demarrer(); }
})(typeof window !== "undefined" ? window : globalThis);
