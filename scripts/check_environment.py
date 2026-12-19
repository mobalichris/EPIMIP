"""Diagnostic de l'environnement de développement EMIP.

    python scripts/check_environment.py

Ne modifie rien : interroge Python, les bibliothèques, PostgreSQL/PostGIS,
les pilotes GDAL et l'espace disque, puis écrit logs/environment_report.json.
"""
from __future__ import annotations

import datetime as dt
import importlib.metadata as md
import json
import os
import platform
import shutil
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]

PACKAGES = {
    "socle": ["requests", "PyYAML", "numpy", "pandas", "geopandas", "pyogrio", "shapely",
              "pyproj", "rasterio", "networkx", "scipy", "python-dotenv", "pytest"],
    "base_de_donnees": ["SQLAlchemy", "GeoAlchemy2", "psycopg"],
    "analyses": ["scikit-learn", "statsmodels", "pyarrow", "openpyxl"],
    "api": ["fastapi", "uvicorn"],
}
POSTGRES_APP_BIN = Path("/Applications/Postgres.app/Contents/Versions/latest/bin")


def run(cmd, timeout=15, env=None):
    """(code, sortie) d'une commande ; (None, message) si elle ne peut pas s'exécuter."""
    try:
        p = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout,
                           env={**os.environ, **(env or {})})
        return p.returncode, (p.stdout or p.stderr).strip()
    except (OSError, subprocess.TimeoutExpired) as e:
        return None, f"{type(e).__name__}: {e}"


def find(tool):
    chemin = shutil.which(tool)
    if not chemin and (POSTGRES_APP_BIN / tool).exists():
        chemin = str(POSTGRES_APP_BIN / tool)
    return chemin


def check_python():
    return {"version": platform.python_version(), "executable": sys.executable,
            "virtualenv": sys.prefix != getattr(sys, "base_prefix", sys.prefix),
            "platform": platform.platform(), "machine": platform.machine()}


def check_packages():
    resultat = {}
    for groupe, noms in PACKAGES.items():
        resultat[groupe] = {}
        for nom in noms:
            try:
                resultat[groupe][nom] = md.version(nom)
            except md.PackageNotFoundError:
                resultat[groupe][nom] = None
    return resultat


def check_gdal():
    info = {}
    try:
        import pyogrio
        pilotes = pyogrio.list_drivers()
        info["gdal_pyogrio"] = getattr(pyogrio, "__gdal_version_string__", None)
        info["drivers"] = {d: pilotes.get(d) for d in ("GPKG", "GeoJSON", "ESRI Shapefile", "OpenFileGDB", "OSM")}
    except Exception as e:
        info["pyogrio_error"] = f"{type(e).__name__}: {e}"
    try:
        import rasterio
        info["gdal_rasterio"] = rasterio.__gdal_version__
    except Exception as e:
        info["rasterio_error"] = f"{type(e).__name__}: {e}"
    return info


def check_postgres():
    info = {"postgres_app": Path("/Applications/Postgres.app").exists(), "tools": {}}
    for outil in ("psql", "pg_isready", "postgres", "pg_config"):
        info["tools"][outil] = find(outil)
    if info["tools"]["psql"]:
        info["psql_version"] = run([info["tools"]["psql"], "--version"])[1]
    if info["tools"]["pg_isready"]:
        code, sortie = run([info["tools"]["pg_isready"], "-h", "localhost", "-p", "5432"])
        info["server_localhost_5432"] = {"running": code == 0, "message": sortie}
    if info["tools"]["psql"] and info.get("server_localhost_5432", {}).get("running"):
        requete = ("select name || ' ' || coalesce(default_version, '') || ' installed=' || "
                   "coalesce(installed_version, 'non') from pg_available_extensions "
                   "where name in ('postgis', 'postgis_topology', 'pgrouting')")
        code, sortie = run([info["tools"]["psql"], "-h", "localhost", "-p", "5432", "-d", "postgres",
                            "-w", "-Atc", requete], env={"PGCONNECT_TIMEOUT": "5"})
        info["extensions_query"] = {"ok": code == 0, "output": sortie}
    brew = shutil.which("brew")
    info["homebrew"] = brew
    if brew:
        code, sortie = run([brew, "list", "--versions"], timeout=40)
        if code == 0:
            info["homebrew_packages"] = [l for l in sortie.splitlines()
                                         if l.split(" ")[0].startswith(("postgresql", "postgis", "libpq", "gdal"))]
    info["docker"] = shutil.which("docker")
    return info


def check_database_url():
    """Teste la connexion si EMIP_DATABASE_URL est définie (environnement ou fichier .env)."""
    url = os.environ.get("EMIP_DATABASE_URL")
    env = ROOT / ".env"
    if not url and env.exists():
        for ligne in env.read_text(encoding="utf-8").splitlines():
            if ligne.strip().startswith("EMIP_DATABASE_URL="):
                url = ligne.split("=", 1)[1].strip().strip('"').strip("'")
    if not url:
        return {"defined": False}
    info = {"defined": True}
    try:
        import sqlalchemy as sa
        with sa.create_engine(url).connect() as cx:
            info["server_version"] = cx.execute(sa.text("select version()")).scalar()
            try:
                info["postgis"] = cx.execute(sa.text("select postgis_full_version()")).scalar()
            except Exception as e:
                info["postgis_error"] = f"{type(e).__name__}"
    except Exception as e:
        info["connection_error"] = f"{type(e).__name__}: {str(e)[:200]}"
    return info


def check_project():
    libre = shutil.disk_usage(ROOT).free
    raw = ROOT / "data" / "raw"
    fichiers = [p for p in raw.rglob("*") if p.is_file()] if raw.exists() else []
    return {"root": str(ROOT), "disk_free_gb": round(libre / 1e9, 1),
            "config_files": sorted(p.name for p in (ROOT / "config").glob("*.yaml")),
            "raw_files": len(fichiers), "raw_size_mb": round(sum(p.stat().st_size for p in fichiers) / 1e6, 1),
            "manifest": (raw / "manifest.json").exists(), "inventory": (raw / "inventory.json").exists(),
            "env_file": (ROOT / ".env").exists()}


def main():
    rapport = {"generated_at": dt.datetime.now().astimezone().isoformat(timespec="seconds")}
    for nom, fonction in (("python", check_python), ("packages", check_packages), ("gdal", check_gdal),
                          ("postgres", check_postgres), ("database_url", check_database_url),
                          ("project", check_project)):
        try:
            rapport[nom] = fonction()
        except Exception as e:  # le diagnostic ne doit jamais s'arrêter en erreur
            rapport[nom] = {"error": f"{type(e).__name__}: {e}"}

    py = rapport["python"]
    print(f"Python {py.get('version')} ({py.get('machine')}), environnement virtuel : "
          f"{'oui' if py.get('virtualenv') else 'non'}")
    for groupe, paquets in rapport["packages"].items():
        manquants = [n for n, v in paquets.items() if v is None]
        print(f"Bibliothèques « {groupe} » : {len(paquets) - len(manquants)}/{len(paquets)}"
              + (f"  (manquent : {', '.join(manquants)})" if manquants else ""))
    pg = rapport["postgres"]
    print("PostgreSQL : " + (pg.get("psql_version") or "psql introuvable")
          + ("  [Postgres.app]" if pg.get("postgres_app") else ""))
    if "server_localhost_5432" in pg:
        print("  serveur local (port 5432) : " + ("en marche" if pg["server_localhost_5432"]["running"] else "arrêté"))
    if "extensions_query" in pg:
        print("  extensions : " + (pg["extensions_query"]["output"].replace("\n", " ; ") or "PostGIS non disponible"))
    print(f"Homebrew : {'oui' if pg.get('homebrew') else 'non'} ; Docker : {'oui' if pg.get('docker') else 'non'}")
    print(f"Espace disque libre : {rapport['project'].get('disk_free_gb')} Go")

    dest = ROOT / "logs" / "environment_report.json"
    dest.parent.mkdir(parents=True, exist_ok=True)
    dest.write_text(json.dumps(rapport, ensure_ascii=False, indent=2, default=str), encoding="utf-8")
    print(f"Rapport écrit : {dest}")


if __name__ == "__main__":
    main()
