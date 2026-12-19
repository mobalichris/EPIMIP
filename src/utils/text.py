"""Normalisation de texte pour rapprocher des noms géographiques."""
from __future__ import annotations

import re
import unicodedata


def normalize(text) -> str:
    """Minuscules, sans accents ni ponctuation : « Bas-Uélé » -> « basuele »."""
    t = unicodedata.normalize("NFKD", "" if text is None else str(text))
    t = "".join(c for c in t if not unicodedata.combining(c))
    return re.sub(r"[^a-z0-9]", "", t.lower())


def safe_filename(name: str) -> str:
    """Nom de fichier sans caractères à risque (garde lettres, chiffres, . _ -)."""
    return re.sub(r"[^A-Za-z0-9._-]", "_", name) or "fichier"
