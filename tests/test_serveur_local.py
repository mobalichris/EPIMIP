"""Lanceur local : la page est servie sur 127.0.0.1 seulement, sans mise en cache, sur le premier port libre."""
import threading
import urllib.error
import urllib.request

import pytest

from scripts import serveur_local as L


def test_page_servie_en_local_sans_cache(tmp_path):
    (tmp_path / "index.html").write_text("<p>EMIP</p>", encoding="utf-8")
    serveur = L.demarrer(tmp_path, range(8790, 8795))
    threading.Thread(target=serveur.serve_forever, daemon=True).start()
    try:
        assert serveur.server_address[0] == "127.0.0.1"                          # aucun autre appareil du réseau ne peut l'atteindre
        port = serveur.server_address[1]
        with urllib.request.urlopen(f"http://127.0.0.1:{port}/index.html", timeout=5) as r:
            assert r.status == 200 and r.read().decode() == "<p>EMIP</p>" and r.headers["Cache-Control"] == "no-store"
        second = L.demarrer(tmp_path, range(8790, 8795))                         # port déjà pris : le suivant
        assert second.server_address[1] != port
        second.server_close()
    finally:
        serveur.shutdown()
        serveur.server_close()


def test_le_lanceur_se_fait_reconnaitre_du_dossier_qu_il_sert(tmp_path):
    """La page ouverte par double-clic, et dashboard_export, retrouvent le lanceur : il ne répond « oui » que pour son propre dossier."""
    ici, ailleurs = tmp_path / "projet" / "app", tmp_path / "autre" / "app"
    for dossier in (ici, ailleurs):
        dossier.mkdir(parents=True)
        (dossier / "index.html").write_text("<p>EMIP</p>", encoding="utf-8")
    ports = range(8800, 8803)
    assert L.en_service(ici, ports, 0.3) is None                                 # rien ne tourne : pas d'adresse inventée
    serveur = L.demarrer(ici, ports)
    threading.Thread(target=serveur.serve_forever, daemon=True).start()
    try:
        port = serveur.server_address[1]
        adresse = f"http://127.0.0.1:{port}"
        with urllib.request.urlopen(f"{adresse}/emip_local.gif?d={L.cle_dossier(ici)}", timeout=5) as r:
            assert r.status == 200 and r.read() == L.PIXEL and r.headers["Content-Type"] == "image/gif"
            assert r.headers["Referrer-Policy"] == "strict-origin-when-cross-origin"                    # les fonds de carte reçoivent l'adresse d'origine, qu'ils exigent
        for requete in ("d=" + L.cle_dossier(ailleurs), "d=", "", "x=" + L.cle_dossier(ici)):
            with pytest.raises(urllib.error.HTTPError) as refus:
                urllib.request.urlopen(f"{adresse}/emip_local.gif?{requete}", timeout=5)
            assert refus.value.code == 404
        assert L.en_service(ici, ports, 0.5) == f"{adresse}/index.html" and L.en_service(ailleurs, ports, 0.5) is None
        assert L.cle_dossier(ici) == L.cle_dossier(str(ici) + "/") and L.cle_dossier(ici) != L.cle_dossier(ailleurs) and len(L.cle_dossier(ici)) == 8
    finally:
        serveur.shutdown()
        serveur.server_close()
    assert L.en_service(ici, ports, 0.3) is None


def test_aucun_port_libre(tmp_path):
    occupe = L.demarrer(tmp_path, range(8796, 8797))
    try:
        with pytest.raises(OSError, match="aucun port libre"):
            L.demarrer(tmp_path, range(8796, 8797))
    finally:
        occupe.server_close()


# ------------------------------------------------------------------ partage sur le réseau de l'ordinateur
def _demande(port, chemin, temoin=None, methode="GET"):
    """Requête sans suivi de redirection ni témoin automatique : (statut, en-têtes, corps)."""
    import http.client
    liaison = http.client.HTTPConnection("127.0.0.1", port, timeout=5)
    try:
        liaison.request(methode, chemin, headers={"Cookie": temoin} if temoin else {})
        reponse = liaison.getresponse()
        return reponse.status, dict(reponse.getheaders()), reponse.read()
    finally:
        liaison.close()


def _dossier_app(tmp_path):
    app = tmp_path / "projet" / "app"
    (app / "data" / "od").mkdir(parents=True)
    (app / "index.html").write_text("<p>EMIP</p>", encoding="utf-8")
    (app / "data" / "emip_data.js").write_text("window.EMIP_DATA = {};", encoding="utf-8")
    (app / "data" / "od" / "zone.js").write_text("x", encoding="utf-8")
    (app / "carte_cles.js").write_text('window.EMIP_CLES = { google: "CLE-DE-L-UTILISATEUR" };', encoding="utf-8")
    return app


def test_partage_un_autre_appareil_n_entre_qu_avec_le_code(tmp_path, capsys):
    app = _dossier_app(tmp_path)
    code = "abcdefgh2345"
    with pytest.raises(ValueError):
        L.demarrer(app, range(8810, 8813), partage=True)                          # jamais de partage sans code
    serveur = L.demarrer(app, range(8810, 8813), partage=True, code=code, locaux=())   # locaux=() : ce test joue le rôle d'un autre appareil
    threading.Thread(target=serveur.serve_forever, daemon=True).start()
    try:
        assert serveur.server_address[0] == "0.0.0.0"                             # écoute le réseau de l'ordinateur
        port = serveur.server_address[1]
        # sans le code : rien, pas même de quoi reconnaître le dossier
        for chemin in ("/", "/index.html", "/data/emip_data.js", "/data/od/zone.js", "/carte_cles.js", "/index.html?acces=", "/index.html?acces=mauvaiscode1",
                       "/index.html?acces=" + code.upper(), "/index.html?acces=%C3%A9", "/emip_local.gif?d=" + L.cle_dossier(app)):
            statut, entetes, corps = _demande(port, chemin)
            assert statut == 403 and "Accès réservé" in corps.decode("utf-8") and "Set-Cookie" not in entetes, chemin
            assert b"EMIP_DATA" not in corps and code.encode() not in corps
        assert _demande(port, "/index.html", methode="HEAD")[::2] == (403, b"")
        assert _demande(port, "/index.html", temoin=f"{L.TEMOIN}=mauvaiscode1")[0] == 403
        assert _demande(port, "/index.html", temoin="témoin mal formé ;;; =")[0] == 403
        # avec le lien complet : le code passe dans un témoin et quitte l'adresse
        statut, entetes, corps = _demande(port, "/index.html?acces=" + code)
        assert statut == 302 and entetes["Location"] == "/index.html" and corps == b""
        assert entetes["Set-Cookie"].startswith(f"{L.TEMOIN}={code}; Path=/") and "HttpOnly" in entetes["Set-Cookie"]
        assert _demande(port, "//ailleurs.example/x?acces=" + code)[1]["Location"] == "/ailleurs.example/x"      # jamais de renvoi vers un autre site
        temoin = f"{L.TEMOIN}={code}"
        statut, entetes, corps = _demande(port, "/index.html", temoin=temoin)
        assert statut == 200 and corps == b"<p>EMIP</p>" and entetes["Cache-Control"] == "no-store"
        assert _demande(port, "/data/emip_data.js", temoin=temoin)[2] == b"window.EMIP_DATA = {};"
        assert _demande(port, "/data/od/zone.js", temoin="autre=1; " + temoin)[0] == 200
        # la clé Google de l'utilisateur ne part jamais vers un autre appareil
        statut, entetes, corps = _demande(port, "/carte_cles.js", temoin=temoin)
        assert statut == 200 and corps == L.CLES_VIDES and b"CLE-DE-L-UTILISATEUR" not in corps and b'google: ""' in corps
        statut, entetes, corps = _demande(port, "/carte_cles.js", temoin=temoin, methode="HEAD")
        assert statut == 200 and corps == b"" and entetes["Content-Length"] == str(len(L.CLES_VIDES))
        # pas de liste du contenu des dossiers, pas de sortie du dossier app/
        assert _demande(port, "/data/", temoin=temoin)[0] == 404 and _demande(port, "/data/od/", temoin=temoin)[0] == 404
        assert _demande(port, "/../../etc/passwd", temoin=temoin)[0] == 404
        (tmp_path / "projet" / "secret.txt").write_text("hors de app", encoding="utf-8")
        assert _demande(port, "/../secret.txt", temoin=temoin)[0] == 404 and _demande(port, "/%2e%2e/secret.txt", temoin=temoin)[0] == 404
    finally:
        serveur.shutdown()
        serveur.server_close()
    vu = capsys.readouterr().out
    assert vu.count("Accès ouvert à un collègue : 127.0.0.1") == 1 and vu.count("Accès refusé (lien sans le code) : 127.0.0.1") == 1   # une ligne par appareil, pas par requête
    assert code not in vu


def test_partage_cet_ordinateur_entre_sans_code_et_garde_sa_cle(tmp_path):
    app = _dossier_app(tmp_path)
    ports = range(8814, 8817)
    serveur = L.demarrer(app, ports, partage=True, code="abcdefgh2345")
    threading.Thread(target=serveur.serve_forever, daemon=True).start()
    try:
        port = serveur.server_address[1]
        assert _demande(port, "/index.html")[0] == 200
        assert b"CLE-DE-L-UTILISATEUR" in _demande(port, "/carte_cles.js")[2]
        assert _demande(port, "/data/")[0] == 404
        assert L.etat_service(app, ports, 0.5) == (f"http://127.0.0.1:{port}/index.html", True) and L.en_service(app, ports, 0.5) == f"http://127.0.0.1:{port}/index.html"
        second = L.demarrer(app, ports, partage=True, code="abcdefgh2345")       # le port tenu par une autre fenêtre n'est pas repris
        assert second.server_address[1] != port
        second.server_close()
    finally:
        serveur.shutdown()
        serveur.server_close()


def test_sans_partage_rien_ne_change(tmp_path):
    app = _dossier_app(tmp_path)
    ports = range(8818, 8821)
    serveur = L.demarrer(app, ports)
    threading.Thread(target=serveur.serve_forever, daemon=True).start()
    try:
        port = serveur.server_address[1]
        assert serveur.server_address[0] == "127.0.0.1" and L.etat_service(app, ports, 0.5) == (f"http://127.0.0.1:{port}/index.html", False)
        assert _demande(port, "/index.html")[0] == 200 and _demande(port, "/index.html?acces=nimporte")[0] == 200       # aucun code demandé, aucun témoin posé
        assert "Set-Cookie" not in _demande(port, "/index.html?acces=nimporte")[1]
        assert b"CLE-DE-L-UTILISATEUR" in _demande(port, "/carte_cles.js")[2] and _demande(port, "/data/")[0] == 404
    finally:
        serveur.shutdown()
        serveur.server_close()


def test_code_d_acces_garde_d_un_lancement_a_l_autre(tmp_path):
    logs = tmp_path / "logs"
    code = L.code_acces(logs)
    assert len(code) == 12 and set(code) <= set(L.ALPHABET) and (logs / L.FICHIER_CODE).read_text(encoding="utf-8") == code + "\n"
    assert L.code_acces(logs) == code                                              # même lien demain
    autre = L.code_acces(logs, nouveau=True)
    assert autre != code and L.code_acces(logs) == autre                           # --nouveau-code : l'ancien lien ne marche plus
    (logs / L.FICHIER_CODE).write_text("trop court\n", encoding="utf-8")
    assert L.code_acces(logs) not in ("trop court", autre)                         # fichier abîmé : un code neuf, jamais un code faible


def test_lien_et_annonce_du_partage():
    assert L.lien_partage("192.168.1.20", 8765, "abcdefgh2345") == "http://192.168.1.20:8765/index.html?acces=abcdefgh2345"
    assert L.lien_partage(None, 8765, "abcdefgh2345") is None
    texte = L.annonce_partage("http://192.168.1.20:8765/index.html?acces=abcdefgh2345", "http://127.0.0.1:8765/index.html")
    assert "http://192.168.1.20:8765/index.html?acces=abcdefgh2345" in texte and "même réseau" in texte and "personnes autorisées" in texte
    sans = L.annonce_partage(None, "http://127.0.0.1:8765/index.html")
    assert "aucun réseau n'est détecté" in sans and "acces=" not in sans           # pas de lien inventé
    adresse = L.adresse_reseau()
    assert adresse is None or (adresse.count(".") == 3 and not adresse.startswith("127."))


def test_partage_refuse_si_une_fenetre_sans_partage_tourne(tmp_path, monkeypatch, capsys):
    app = _dossier_app(tmp_path)
    racine = app.parent
    monkeypatch.setattr(L, "SONDES", range(8822, 8825))
    monkeypatch.setattr(L, "etat_service", lambda dossier, ports=range(8822, 8825), delai=0.5: ("http://127.0.0.1:8822/index.html", False))
    assert L.main(["--partage", "--no-open"], racine=racine) == 1
    vu = capsys.readouterr().out
    assert "déjà ouvert sans partage" in vu and "Fermer cette autre fenêtre" in vu and not (racine / "logs").exists()      # aucun code créé pour rien
    monkeypatch.setattr(L, "etat_service", lambda dossier, ports=range(8822, 8825), delai=0.5: ("http://127.0.0.1:8822/index.html", True))
    monkeypatch.setattr(L, "adresse_reseau", lambda: "192.168.1.20")
    assert L.main(["--partage", "--no-open"], racine=racine) == 0                  # déjà partagé : le même lien est redonné
    vu = capsys.readouterr().out
    code = (racine / "logs" / L.FICHIER_CODE).read_text(encoding="utf-8").strip()
    assert f"http://192.168.1.20:8822/index.html?acces={code}" in vu
    assert L.main(["--partage", "--nouveau-code", "--no-open"], racine=racine) == 1 and (racine / "logs" / L.FICHIER_CODE).read_text(encoding="utf-8").strip() == code
