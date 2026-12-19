#!/bin/bash
# Double-clic : ouvre le tableau de bord EMIP dans le navigateur, sur une adresse locale de cet ordinateur.
# Nécessaire pour les fonds de carte (OpenStreetMap, Google). Fermer cette fenêtre arrête l'outil.
cd "$(dirname "$0")" || exit 1
PYTHON=""
for candidat in python3 /usr/bin/python3 /opt/homebrew/bin/python3 /usr/local/bin/python3; do
  if command -v "$candidat" >/dev/null 2>&1; then PYTHON="$candidat"; break; fi
done
if [ -z "$PYTHON" ]; then
  echo "Python 3 est introuvable sur cet ordinateur : l'outil ne peut pas être ouvert de cette façon."
  echo "La page reste utilisable sans fond de carte par un double-clic sur app/index.html."
  read -r -p "Appuyer sur Entrée pour fermer."
  exit 1
fi
exec "$PYTHON" scripts/serveur_local.py
