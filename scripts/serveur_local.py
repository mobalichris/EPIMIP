"""Ouvre le tableau de bord EMIP sur une adresse locale de cet ordinateur (http://127.0.0.1:…).

Pourquoi : les fonds de carte (OpenStreetMap, Google) refusent les pages ouvertes par double-clic sur un fichier, parce
qu'elles n'ont pas d'adresse d'origine. Servie par ce petit serveur, la page en a une.

Ce que fait le serveur : il lit les fichiers du dossier app/ et les donne au navigateur de cet ordinateur, rien d'autre.
Il n'écoute que 127.0.0.1 : aucun autre appareil du réseau ne peut l'atteindre, et aucune donnée de l'outil ne sort.
Seules les images du fond de carte choisi sont demandées à Internet par le navigateur.

Utilisation : double-clic sur « Ouvrir EMIP.command » à la racine du projet, ou
    python3 scripts/serveur_local.py            (Ctrl+C, ou fermer la fenêtre, pour arrêter)
    python3 scripts/serveur_local.py --no-open  (sans ouvrir le navigateur)

Tant que le serveur tourne, la page ouverte par double-clic sur app/index.html le retrouve et se rouvre à son adresse :
elle lui demande une image d'un pixel, accompagnée d'une empreinte du dossier (jamais du chemin), et le serveur ne répond
que si c'est bien ce dossier qu'il sert. La commande dashboard_export ouvre la page de la même façon.
"""
from __future__ import annotations

import argparse
import functools
import http.server
import sys
import unicodedata
import urllib.error
import urllib.request
import webbrowser
from pathlib import Path

PORTS = range(8765, 8785)
SONDES = range(8765, 8770)                    # ports où la page et les autres commandes cherchent un serveur déjà lancé (les mêmes que dans app/emip.js)
PIXEL = bytes.fromhex("47494638396101000100800000000000ffffff21f90401000000002c00000000010001000002024401003b")      # image GIF d'un pixel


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

    def end_headers(self):
        self.send_header("Cache-Control", "no-store")
        self.send_header("Referrer-Policy", "strict-origin-when-cross-origin")      # les serveurs de fonds de carte reçoivent l'adresse d'origine (http://127.0.0.1:port), qu'ils exigent, jamais le chemin de la page
        super().end_headers()

    def do_GET(self):
        chemin, _, requete = self.path.partition("?")
        if chemin == "/emip_local.gif":             # « est-ce bien ce dossier que vous servez ? » : oui (image d'un pixel) ou non (404)
            if requete == "d=" + cle_dossier(self.directory):
                self.send_response(200)
                self.send_header("Content-Type", "image/gif")
                self.send_header("Content-Length", str(len(PIXEL)))
                self.end_headers()
                self.wfile.write(PIXEL)
            else:
                self.send_error(404)
            return
        super().do_GET()

    def log_message(self, format, *args):      # pas de journal des requêtes dans la fenêtre
        pass


def demarrer(dossier: Path, ports=PORTS) -> http.server.ThreadingHTTPServer:
    """Serveur lié à 127.0.0.1 sur le premier port libre de la liste."""
    derniere = None
    for port in ports:
        try:
            return http.server.ThreadingHTTPServer(("127.0.0.1", port), functools.partial(SansCache, directory=str(dossier)))
        except OSError as erreur:               # port déjà pris : le suivant
            derniere = erreur
    raise OSError(f"aucun port libre entre {ports[0]} et {ports[-1]} : {derniere}")


def en_service(dossier, ports=SONDES, delai: float = 0.5) -> str | None:
    """Adresse de la page si un serveur EMIP sert déjà ce dossier sur cet ordinateur, sinon None."""
    ouvreur = urllib.request.build_opener(urllib.request.ProxyHandler({}))          # 127.0.0.1 : jamais par un serveur mandataire
    cle = cle_dossier(dossier)
    for port in ports:
        try:
            with ouvreur.open(f"http://127.0.0.1:{port}/emip_local.gif?d={cle}", timeout=delai) as reponse:
                if reponse.status == 200 and reponse.read() == PIXEL:
                    return f"http://127.0.0.1:{port}/index.html"
        except (urllib.error.URLError, OSError, ValueError):
            continue
    return None


def main(argv=None) -> int:
    options = argparse.ArgumentParser(description="EMIP : ouvre le tableau de bord sur une adresse locale").parse_known_args(argv)[1]
    app = Path(__file__).resolve().parents[1] / "app"
    if not (app / "index.html").exists():
        print(f"Page introuvable : {app / 'index.html'}")
        return 1
    deja = en_service(app)
    if deja:                                      # une autre fenêtre sert déjà ce dossier : on rouvre seulement la page
        print(f"EMIP est déjà ouvert à l'adresse {deja} (une autre fenêtre le sert).")
        if "--no-open" not in options:
            webbrowser.open(deja)
        return 0
    serveur = demarrer(app)
    adresse = f"http://127.0.0.1:{serveur.server_address[1]}/index.html"
    print(f"EMIP est ouvert à l'adresse {adresse}")
    print("Laisser cette fenêtre ouverte pendant l'utilisation ; la fermer (ou Ctrl+C) arrête l'outil.")
    if "--no-open" not in options:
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
