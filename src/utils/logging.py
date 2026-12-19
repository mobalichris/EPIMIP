"""Journalisation commune : console et fichier horodaté dans logs/."""
from __future__ import annotations

import datetime as dt
import logging
import sys
from pathlib import Path

_FORMAT = "%(asctime)s  %(levelname)-7s %(message)s"


def get_logger(name: str = "emip", log_dir: Path | None = None, prefix: str | None = None):
    """Journal nommé ; ajoute un fichier <prefix>_<date>.log si log_dir est donné."""
    logger = logging.getLogger(name)
    logger.setLevel(logging.INFO)
    logger.propagate = False
    if not any(isinstance(h, logging.StreamHandler) and not isinstance(h, logging.FileHandler)
               for h in logger.handlers):
        console = logging.StreamHandler(sys.stdout)
        console.setFormatter(logging.Formatter(_FORMAT, datefmt="%H:%M:%S"))
        logger.addHandler(console)
    if log_dir is not None and not any(isinstance(h, logging.FileHandler) for h in logger.handlers):
        log_dir.mkdir(parents=True, exist_ok=True)
        horodatage = dt.datetime.now().strftime("%Y%m%d_%H%M%S")
        fichier = logging.FileHandler(log_dir / f"{prefix or name}_{horodatage}.log", encoding="utf-8")
        fichier.setFormatter(logging.Formatter(_FORMAT, datefmt="%Y-%m-%d %H:%M:%S"))
        logger.addHandler(fichier)
    return logger
