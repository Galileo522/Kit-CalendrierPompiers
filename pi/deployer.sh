#!/bin/bash
# =====================================================================================
#  DEPLOYER.SH : mettre en ligne une nouvelle version du logiciel sur le Pi
# =====================================================================================
#  À lancer depuis ton PC, dans le dossier du projet :   ./pi/deployer.sh
#  Ce qu'il fait, dans l'ordre :
#    1. vérifie que app.py n'a pas d'erreur de syntaxe (on n'envoie pas un code cassé)
#    2. fait une copie datée de la base de données sur le Pi
#    3. garde une copie de la version actuellement en ligne (pour ./pi/revenir.sh)
#    4. envoie les nouveaux fichiers (app.py, templates/, static/, requirements.txt)
#    5. redémarre le service et vérifie que le site répond
#  Pré-requis : pouvoir se connecter au Pi en ssh (idéalement avec une clé, sans mot de
#  passe), et que le compte du Pi puisse faire « sudo systemctl restart ».
#  Première installation : copiez le dossier sur le Pi et lancez-y ./pi/installer.sh
#  (voir INSTALLATION.md) ; ce script sert ensuite aux mises à jour.

# set -e : le script s'arrête à la première commande qui échoue, au lieu de continuer
# (par exemple, on ne veut pas redémarrer le site si l'envoi des fichiers a échoué).
set -e

# On se place dans le dossier du projet, quel que soit l'endroit d'où on lance le script :
# $0 = chemin de ce script, dirname = son dossier (pi/), « /.. » = le dossier au-dessus.
cd "$(dirname "$0")/.."
# On charge les réglages communs (PI, DOSSIER, SERVICE, LOCAL).
source pi/reglages.sh

echo "1/5 Vérification du code..."
# py_compile lit app.py comme le ferait Python, sans l'exécuter : une faute de frappe
# (parenthèse oubliée...) est détectée ici, avant d'atteindre le Pi.
# On prend le Python du venv s'il existe, sinon celui du système.
PYTHON=venv/bin/python
[ -x "$PYTHON" ] || PYTHON=python3
"$PYTHON" -m py_compile app.py

echo "2/5 Sauvegarde de la base de données (copie datée sur le Pi)..."
# Tout ce qui est entre apostrophes s'exécute SUR LE PI (ssh "$PI" '...').
#   sqlite3 base ".backup fichier"  copie propre de la base, même si le site tourne
#                                   (une simple copie du fichier pourrait être incohérente
#                                   si une écriture a lieu au même moment)
#   $(date +%Y%m%d_%H%M%S)          date et heure dans le nom : 20261108_143000
#   find ... -mtime +30 -delete     supprime les copies de plus de 30 jours
# « [ -f ... ] || exit 0 » : s'il n'y a pas encore de base (premier déploiement), on passe.
ssh "$PI" "mkdir -p $DOSSIER/sauvegardes && cd $DOSSIER && { [ -f data/calendrier.db ] || exit 0; } \
  && sqlite3 data/calendrier.db \".backup sauvegardes/avant_deploiement_\$(date +%Y%m%d_%H%M%S).db\" \
  && find sauvegardes -name 'avant_deploiement_*.db' -mtime +30 -delete"

echo "3/5 Sauvegarde de la version en ligne (pour revenir en arrière si besoin)..."
# Toute la version en ligne (code, pages, bibliothèques) est rangée dans une archive.
# « 2>/dev/null || true » : pas d'erreur au premier déploiement (rien à sauvegarder).
ssh "$PI" "cd $DOSSIER && tar czf version_precedente.tgz app.py requirements.txt templates static 2>/dev/null || true"

echo "4/5 Envoi du code et des bibliothèques..."
# tar emballe les fichiers ici et les déballe sur le Pi, en une seule connexion ssh.
# Les données (data/), l'environnement Python (venv/) et les tests ne sont pas envoyés.
tar czf - app.py requirements.txt templates static | ssh "$PI" "mkdir -p $DOSSIER && cd $DOSSIER && tar xzf -"
# Nouvelles bibliothèques Python éventuelles (requirements.txt)
ssh "$PI" "cd $DOSSIER && { [ -x venv/bin/pip ] || python3 -m venv venv; } && venv/bin/pip install -q -r requirements.txt"

echo "5/5 Redémarrage du site (jusqu'à 30 s de démarrage)..."
# On redémarre le service, puis on interroge la page de connexion chaque seconde pendant
# 30 s. curl -w "%{http_code}" affiche le code HTTP de la réponse.
#   200  la page de connexion répond : c'est bon
#   302  le site répond en redirigeant vers l'assistant (logiciel pas encore installé) :
#        c'est bon aussi
# « && ... || ... » : si la commande réussit, on affiche le premier message, sinon le second.
ssh "$PI" "sudo systemctl restart $SERVICE; for i in \$(seq 1 30); do sleep 1; c=\$(curl -s -o /dev/null -w '%{http_code}' $LOCAL/login); [ \"\$c\" = 200 ] || [ \"\$c\" = 302 ] && exit 0; done; exit 1" \
  && echo "✔ Mise en ligne réussie" \
  || echo "✖ Le site ne répond pas après 30 s ! Lancez ./pi/revenir.sh pour remettre l'ancienne version (diagnostic : ssh $PI 'sudo journalctl -u $SERVICE -n 30')"
