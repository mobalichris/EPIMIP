"""Ouvre le tableau de bord EMIP sur une adresse locale de cet ordinateur (http://127.0.0.1:…).

Pourquoi : les fonds de carte (OpenStreetMap, Google) refusent les pages ouvertes par double-clic sur un fichier, parce
qu'elles n'ont pas d'adresse d'origine. Servie par ce petit serveur, la page en a une.

Ce que fait le serveur : il lit les fichiers du dossier app/ et les donne au navigateur de cet ordinateur, rien d'autre.
Sans option, il n'écoute que 127.0.0.1 : aucun autre appareil du réseau ne peut l'atteindre, et aucune donnée de l'outil
ne sort. Seules les images du fond de carte choisi sont demandées à Internet par le navigateur.

Utilisation : double-clic sur « Ouvrir EMIP.command » à la racine du projet, ou
    python3 scripts/serveur_local.py            (Ctrl+C, ou fermer la fenêtre, pour arrêter)
    python3 scripts/serveur_local.py --no-open  (sans ouvrir le navigateur)

Partage avec des collègues du même réseau (Wi-Fi ou câble) : double-clic sur « Partager EMIP.command », ou
    python3 scripts/serveur_local.py --partage                 (affiche le lien à leur donner)
    python3 scripts/serveur_local.py --partage --nouveau-code  (change le code : l'ancien lien ne marche plus)
Ajout de données depuis la page (onglet Données, sur cet ordinateur seulement) : le fichier choisi passe du navigateur à ce
lanceur, qui le range dans data/raw et relance les calculs concernés (scripts/ajout_donnees.py). Les demandes venues d'un autre
appareil, d'un autre site ou d'une autre adresse que celle de l'outil sont refusées.

Partage : le serveur écoute alors aussi le réseau de l'ordinateur. Un autre appareil n'entre qu'avec le code contenu dans le lien
(gardé dans logs/partage_acces.txt, qui ne quitte pas cet ordinateur) ; sans lui, il reçoit « Accès réservé ». Ce code
écarte les curieux du réseau, ce n'est pas une protection forte : la liaison n'est pas chiffrée. Les autres appareils ne
reçoivent jamais la clé Google de app/carte_cles.js. Le lien ne marche que sur le même réseau, tant que la fenêtre reste
ouverte ; hors de ce réseau, il ne mène nulle part.

Tant que le serveur tourne, la page ouverte par double-clic sur app/index.html le retrouve et se rouvre à son adresse :
elle lui demande une image d'un pixel, accompagnée d'une empreinte du dossier (jamais du chemin), et le serveur ne répond
que si c'est bien ce dossier qu'il sert. La commande dashboard_export ouvre la page de la même façon.
"""
from __future__ import annotations

import argparse
import functools
import hmac
import http.cookies
import http.server
import json
import re
import secrets
import socket
import sys
import unicodedata
import urllib.error
import urllib.parse
import urllib.request
import webbrowser
from pathlib import Path

PORTS = range(8765, 8785)
SONDES = range(8765, 8770)                    # ports où la page et les autres commandes cherchent un serveur déjà lancé (les mêmes que dans app/emip.js)
PIXEL = bytes.fromhex("47494638396101000100800000000000ffffff21f90401000000002c00000000010001000002024401003b")      # image GIF d'un pixel
LOCAUX = ("127.0.0.1", "::1")                 # adresses de cet ordinateur : jamais de code demandé
TEMOIN = "emip_acces"                         # témoin posé dans le navigateur d'un collègue après un premier passage par le lien complet
ALPHABET = "abcdefghjkmnpqrstuvwxyz23456789"  # sans 0, o, 1, l, i : le code se dicte ou se recopie sans erreur
FICHIER_CODE = "partage_acces.txt"
CLES_VIDES = '// Clés des fonds de carte : non transmises aux autres appareils.\nwindow.EMIP_CLES = { google: "" };\n'.encode("utf-8")
REFUS = ('<!doctype html><html lang="fr"><meta charset="utf-8"><title>EMIP</title>'
         '<body style="font-family:sans-serif;max-width:34em;margin:4em auto;line-height:1.5">'
         "<h1>Accès réservé</h1><p>Ce tableau de bord est partagé par un collègue. Ouvrez le lien complet qu'il vous a "
         "envoyé : il se termine par « ?acces= » suivi d'un code.</p></body></html>").encode("utf-8")


def empreinte(texte: str) -> str:
    """Empreinte courte d'un texte (FNV-1a, 32 bits) : la même que dans app/emip.js."""
    h = 0x811C9DC5
    for octet in texte.encode("utf-8"):
        h = ((h ^ octet) * 0x01000193) & 0xFFFFFFFF
    return f"{h:08x}"


def cle_dossier(dossier) -> str:
    """Empreinte du dossier servi : chemin réel, barres obliques, sans barre finale, en minuscules (comme la page le calcule pour elle-même)."""
    chemin = unicodedata.normalize("NFC", str(Path(dossier).resolve()).replace("\\", "/")).rstrip("/").lower()
    return empreinte(chemin)


class SansCache(http.server.SimpleHTTPRequestHandler):
    """Fichiers servis sans mise en cache : après une nouvelle préparation des données, la page affichée est toujours la dernière."""

    code = None                                 # code d'accès du mode partage ; None : pas de partage (le serveur n'écoute que 127.0.0.1)
    locaux = LOCAUX
    vus = None                                  # adresses déjà annoncées dans la fenêtre (mode partage)
    atelier = None                              # ajout de données depuis la page (scripts/ajout_donnees.py) ; None : non proposé

    def end_headers(self):
        self.send_header("Cache-Control", "no-store")
        self.send_header("Referrer-Policy", "strict-origin-when-cross-origin")      # les serveurs de fonds de carte reçoivent l'adresse d'origine (http://127.0.0.1:port), qu'ils exigent, jamais le chemin de la page
        super().end_headers()

    def distant(self) -> bool:
        """Vrai pour un autre appareil que cet ordinateur (ne se produit qu'en mode partage)."""
        return self.code is not None and self.client_address[0] not in self.locaux

    def annoncer(self, quoi: str) -> None:
        if self.vus is not None and (quoi, self.client_address[0]) not in self.vus:
            self.vus.add((quoi, self.client_address[0]))
            print(f"  {quoi} : {self.client_address[0]}", flush=True)

    def envoyer(self, statut: int, nature: str, corps: bytes, entetes=()) -> None:
        self.send_response(statut)
        self.send_header("Content-Type", nature)
        self.send_header("Content-Length", str(len(corps)))
        for nom, valeur in entetes:
            self.send_header(nom, valeur)
        self.end_headers()
        if self.command != "HEAD":
            self.wfile.write(corps)

    def arrete(self) -> bool:
        """Mode partage : un autre appareil doit présenter le code (dans le lien, puis par le témoin). Vrai si la réponse est déjà partie."""
        if not self.distant():
            return False
        chemin, _, requete = self.path.partition("?")
        attendu = self.code.encode("utf-8")
        try:
            temoin = http.cookies.SimpleCookie(self.headers.get("Cookie", "")).get(TEMOIN)
        except http.cookies.CookieError:
            temoin = None
        if temoin is not None and hmac.compare_digest(temoin.value.encode("utf-8"), attendu):
            return False
        donne = urllib.parse.parse_qs(requete).get("acces", [""])[0]
        if donne and hmac.compare_digest(donne.encode("utf-8"), attendu):       # premier passage par le lien complet : le code passe dans un témoin et quitte l'adresse
            self.envoyer(302, "text/plain; charset=utf-8", b"", (
                ("Location", "/" + chemin.lstrip("/")),
                ("Set-Cookie", f"{TEMOIN}={self.code}; Path=/; Max-Age=2592000; HttpOnly; SameSite=Lax")))
            self.annoncer("Accès ouvert à un collègue")
            return True
        self.envoyer(403, "text/html; charset=utf-8", REFUS)
        self.annoncer("Accès refusé (lien sans le code)")
        return True

    # ---- ajout de données : réservé à la page de l'outil ouverte sur cet ordinateur
    def json(self, statut: int, contenu: dict) -> None:
        self.envoyer(statut, "application/json; charset=utf-8", json.dumps(contenu, ensure_ascii=False).encode("utf-8"))

    def chez_soi(self, ecriture: bool = False) -> bool:
        """Vrai si la demande vient de la page de l'outil sur cet ordinateur : ni autre appareil, ni autre site, ni autre nom d'hôte."""
        port = self.server.server_address[1]
        if self.atelier is None or self.client_address[0] not in LOCAUX or self.client_address[0] not in self.locaux:
            return False
        if self.headers.get("Host", "") not in (f"127.0.0.1:{port}", f"localhost:{port}", f"[::1]:{port}"):       # un autre nom pointé vers cet ordinateur est refusé
            return False
        origine = self.headers.get("Origin")
        if origine is not None and origine not in (f"http://127.0.0.1:{port}", f"http://localhost:{port}", f"http://[::1]:{port}"):
            return False
        return not ecriture or self.headers.get("X-EMIP-Ajout") == "1"      # en-tête qu'un autre site ne peut pas poser

    def do_POST(self):
        if self.arrete():
            return
        chemin, _, requete = self.path.partition("?")
        if chemin != "/api/ajouter" or not self.chez_soi(ecriture=True):
            self.send_error(404)
            return
        champs = {k: v[0] for k, v in urllib.parse.parse_qs(requete).items()}
        try:
            longueur = int(self.headers.get("Content-Length", "0"))
        except ValueError:
            longueur = 0
        lu = [0]

        class Flux:                               # compte ce qui est lu, pour vider le reste de l'envoi en cas de refus
            def read(_, n):
                bloc = self.rfile.read(n)
                lu[0] += len(bloc)
                return bloc
        try:
            travail = self.atelier.recevoir(champs.get("emplacement", ""), champs.get("nom", ""), Flux(), longueur, champs)
            self.json(200, {"ok": True, "travail": travail})
        except Exception as erreur:
            reste = max(0, longueur - lu[0])
            while reste > 0:                      # le navigateur finit son envoi avant de lire la réponse
                bloc = self.rfile.read(min(1 << 20, reste))
                if not bloc:
                    break
                reste -= len(bloc)
            refus = type(erreur).__name__ == "Refus"
            self.json(400 if refus else 500, {"ok": False, "message": str(erreur) if refus else f"Erreur du lanceur : {type(erreur).__name__} : {erreur}"})

    def do_GET(self):
        if self.arrete():
            return
        chemin, _, requete = self.path.partition("?")
        if chemin == "/api/etat":
            if not self.chez_soi():
                self.send_error(404)
            else:
                self.json(200, self.atelier.etat())
            return
        if chemin == "/emip_local.gif":             # « est-ce bien ce dossier que vous servez ? » : oui (image d'un pixel) ou non (404)
            if requete == "d=" + cle_dossier(self.directory):
                self.envoyer(200, "image/gif", PIXEL, (("X-EMIP-Partage", "oui" if self.code is not None else "non"),))
            else:
                self.send_error(404)
            return
        if self.distant() and chemin == "/carte_cles.js":      # la clé Google de l'utilisateur ne quitte pas cet ordinateur
            self.envoyer(200, "text/javascript; charset=utf-8", CLES_VIDES)
            return
        super().do_GET()

    def do_HEAD(self):
        if self.arrete():
            return
        if self.distant() and self.path.partition("?")[0] == "/carte_cles.js":
            self.envoyer(200, "text/javascript; charset=utf-8", CLES_VIDES)
            return
        super().do_HEAD()

    def list_directory(self, path):               # jamais de liste du contenu d'un dossier
        self.send_error(404)
        return None

    def log_message(self, format, *args):      # pas de journal des requêtes dans la fenêtre
        pass


def _occupe(port: int) -> bool:
    """Vrai si un programme de cet ordinateur écoute déjà ce port."""
    try:
        with socket.create_connection(("127.0.0.1", port), timeout=0.3):
            return True
    except OSError:
        return False


def demarrer(dossier: Path, ports=PORTS, partage: bool = False, code: str | None = None, locaux=LOCAUX, atelier=None) -> http.server.ThreadingHTTPServer:
    """Serveur sur le premier port libre de la liste : lié à 127.0.0.1, ou à tout le réseau de l'ordinateur en mode partage (code obligatoire)."""
    if partage and not code:
        raise ValueError("le partage demande un code d'accès")
    classe = (type("Partage", (SansCache,), {"code": code, "locaux": tuple(locaux), "vus": set(), "atelier": atelier}) if partage
              else type("Local", (SansCache,), {"atelier": atelier}))
    derniere = None
    for port in ports:
        if partage and _occupe(port):           # une autre fenêtre tient ce port sur 127.0.0.1 : ne pas se poser par-dessus
            derniere = OSError(f"port {port} déjà pris")
            continue
        try:
            return http.server.ThreadingHTTPServer(("0.0.0.0" if partage else "127.0.0.1", port), functools.partial(classe, directory=str(dossier)))
        except OSError as erreur:               # port déjà pris : le suivant
            derniere = erreur
    raise OSError(f"aucun port libre entre {ports[0]} et {ports[-1]} : {derniere}")


def etat_service(dossier, ports=SONDES, delai: float = 0.5) -> tuple[str, bool] | None:
    """(adresse de la page, partagée ou non) si un serveur EMIP sert déjà ce dossier sur cet ordinateur, sinon None."""
    ouvreur = urllib.request.build_opener(urllib.request.ProxyHandler({}))          # 127.0.0.1 : jamais par un serveur mandataire
    cle = cle_dossier(dossier)
    for port in ports:
        try:
            with ouvreur.open(f"http://127.0.0.1:{port}/emip_local.gif?d={cle}", timeout=delai) as reponse:
                if reponse.status == 200 and reponse.read() == PIXEL:
                    return f"http://127.0.0.1:{port}/index.html", reponse.headers.get("X-EMIP-Partage") == "oui"
        except (urllib.error.URLError, OSError, ValueError):
            continue
    return None


def en_service(dossier, ports=SONDES, delai: float = 0.5) -> str | None:
    """Adresse de la page si un serveur EMIP sert déjà ce dossier sur cet ordinateur, sinon None."""
    etat = etat_service(dossier, ports, delai)
    return etat[0] if etat else None


def code_acces(dossier, nouveau: bool = False) -> str:
    """Code du lien de partage : lu dans le dossier indiqué (logs/), créé au premier partage ou sur demande. Il ne quitte pas cet ordinateur."""
    fichier = Path(dossier) / FICHIER_CODE
    if not nouveau and fichier.is_file():
        code = fichier.read_text(encoding="utf-8").strip()
        if re.fullmatch(f"[{ALPHABET}]{{12}}", code):
            return code
    code = "".join(secrets.choice(ALPHABET) for _ in range(12))
    fichier.parent.mkdir(parents=True, exist_ok=True)
    fichier.write_text(code + "\n", encoding="utf-8")
    try:
        fichier.chmod(0o600)
    except OSError:
        pass
    return code


def adresse_reseau() -> str | None:
    """Adresse de cet ordinateur sur son réseau (Wi-Fi ou câble), ou None s'il n'est relié à aucun."""
    candidates = []
    try:
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as prise:
            prise.connect(("192.0.2.1", 9))       # rien n'est envoyé : sert seulement à connaître l'adresse de sortie
            candidates.append(prise.getsockname()[0])
    except OSError:
        pass
    try:
        candidates.append(socket.gethostbyname(socket.gethostname()))
    except OSError:
        pass
    for adresse in candidates:
        if adresse and not adresse.startswith("127.") and adresse != "0.0.0.0":
            return adresse
    return None


def lien_partage(adresse: str | None, port: int, code: str) -> str | None:
    return f"http://{adresse}:{port}/index.html?acces={code}" if adresse else None


def annonce_partage(lien: str | None, locale: str) -> str:
    if not lien:
        return ("EMIP est ouvert sur cet ordinateur, mais aucun réseau n'est détecté : il n'y a pas de lien à donner.\n"
                f"Relier l'ordinateur au réseau (Wi-Fi ou câble), puis relancer le partage.\nSur cet ordinateur : {locale}")
    return ("EMIP est ouvert et partagé sur le réseau de cet ordinateur.\n\n"
            "Lien à donner aux collègues (ils doivent être sur le même réseau, Wi-Fi ou câble) :\n\n"
            f"    {lien}\n\n"
            f"Sur cet ordinateur : {locale}\n"
            "Qui a ce lien voit tout le tableau de bord (chiffres par zone, aire et semaine, points de contrôle) : ne le donner qu'aux personnes autorisées.\n"
            "Si macOS demande d'autoriser les connexions entrantes pour Python, répondre « Autoriser ».\n"
            "Le lien marche tant que cette fenêtre reste ouverte et que l'ordinateur reste sur ce réseau ; la fermer (ou Ctrl+C) arrête le partage.")


def main(argv=None, racine=None) -> int:
    lecteur = argparse.ArgumentParser(description="EMIP : ouvre le tableau de bord sur une adresse locale, ou le partage sur le réseau de cet ordinateur")
    lecteur.add_argument("--no-open", action="store_true", help="ne pas ouvrir le navigateur")
    lecteur.add_argument("--partage", action="store_true", help="partager avec les collègues du même réseau (affiche le lien à leur donner)")
    lecteur.add_argument("--nouveau-code", action="store_true", help="avec --partage : changer le code du lien (l'ancien lien ne marche plus)")
    choix = lecteur.parse_known_args(argv)[0]
    racine = Path(racine) if racine else Path(__file__).resolve().parents[1]
    app = racine / "app"
    if not (app / "index.html").exists():
        print(f"Page introuvable : {app / 'index.html'}")
        return 1
    deja = etat_service(app)
    if deja and choix.partage and not deja[1]:
        print(f"EMIP est déjà ouvert sans partage dans une autre fenêtre ({deja[0]}).")
        print("Fermer cette autre fenêtre, puis relancer le partage.")
        return 1
    if deja and choix.partage and choix.nouveau_code:
        print("EMIP est déjà partagé dans une autre fenêtre : la fermer d'abord, puis relancer pour changer le code.")
        return 1
    if deja:                                      # une autre fenêtre sert déjà ce dossier : on rouvre seulement la page
        if choix.partage:
            port = urllib.parse.urlsplit(deja[0]).port
            print("(Une autre fenêtre partage déjà EMIP ; voici son lien.)")
            print(annonce_partage(lien_partage(adresse_reseau(), port, code_acces(racine / "logs")), deja[0]))
        else:
            print(f"EMIP est déjà ouvert à l'adresse {deja[0]} (une autre fenêtre le sert).")
        if not choix.no_open:
            webbrowser.open(deja[0])
        return 0
    try:                                          # l'ajout de données depuis la page : proposé si le module est là
        try:
            from scripts.ajout_donnees import Atelier
        except ImportError:
            from ajout_donnees import Atelier     # lancé par « python scripts/serveur_local.py » : le dossier scripts/ est le premier cherché
        atelier = Atelier(racine)
    except Exception:
        atelier = None
    if choix.partage:
        code = code_acces(racine / "logs", choix.nouveau_code)
        serveur = demarrer(app, partage=True, code=code, atelier=atelier)
        adresse = f"http://127.0.0.1:{serveur.server_address[1]}/index.html"
        print(annonce_partage(lien_partage(adresse_reseau(), serveur.server_address[1], code), adresse), flush=True)
    else:
        serveur = demarrer(app, atelier=atelier)
        adresse = f"http://127.0.0.1:{serveur.server_address[1]}/index.html"
        print(f"EMIP est ouvert à l'adresse {adresse}")
        print("Laisser cette fenêtre ouverte pendant l'utilisation ; la fermer (ou Ctrl+C) arrête l'outil.")
    if not choix.no_open:
        webbrowser.open(adresse)
    try:
        serveur.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        serveur.server_close()
    return 0


if __name__ == "__main__":
    sys.exit(main())
