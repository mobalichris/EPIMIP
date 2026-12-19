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
