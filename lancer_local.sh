#!/bin/bash
# Essai en local : ouvrez http://127.0.0.1:8000 dans le navigateur.
# Au premier lancement, le code d'installation s'affiche ci-dessous.
# Pour essayer une autre caserne sans effacer la première :
#   CAL_DATA=data_essai2 ./lancer_local.sh
cd "$(dirname "$0")"
CAL_HTTP_LOCAL=1 venv/bin/python app.py
