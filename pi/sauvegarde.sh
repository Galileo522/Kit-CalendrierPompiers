#!/bin/sh
# =====================================================================================
#  SAUVEGARDE.SH : copie de la base sur une clé USB, toutes les heures
# =====================================================================================
#  S'exécute SUR LE PI, lancé automatiquement par « cron » (le planificateur de tâches
#  de Linux). Installation :
#    1. monter la clé USB de sauvegarde sur /media/sauvegarde (ligne dans /etc/fstab avec
#       l'option nofail, pour que le Pi démarre même sans la clé)
#    2. programmer : crontab -e   (avec le compte du logiciel, pas root) puis ajouter
#         0 * * * * /home/<compte>/calendrier/pi/sauvegarde.sh
#       (« 0 * * * * » = à la minute 0 de chaque heure, chaque jour ; chemin complet)
#    3. vérifier quelques heures plus tard : ls /media/sauvegarde/calendrier
#  Chaque sauvegarde contient la base ET les clés du dossier data/ (secret.key, qui déchiffre
#  le mot de passe de la boîte mail, et vapid.pem, qui signe les notifications) : sans elles,
#  une restauration perdrait ces réglages.
#  Chiffrement (conseillé : une clé USB se perd) : installez age (sudo apt install age),
#  créez une paire de clés SUR VOTRE ORDINATEUR (age-keygen -o cle-calendrier.txt), et copiez
#  la ligne « public key: age1… » dans pi/destinataire_age.txt sur le Pi. Les sauvegardes
#  sont alors chiffrées : seul le détenteur de cle-calendrier.txt (gardée HORS du Pi) peut
#  les ouvrir :   age -d -i cle-calendrier.txt cal_….tar.age | tar x
#  Garde 14 jours de sauvegardes.
#  RGPD : les sauvegardes contiennent les données personnelles ; elles disparaissent
#  d'elles-mêmes au bout de 14 jours, y compris après un effacement « fin de campagne ».

# -e : arrêt à la première erreur ; -u : erreur si on utilise une variable non définie.
set -eu
umask 077                          # fichiers lisibles par ce compte seulement

ICI="$(cd "$(dirname "$0")/.." && pwd)"
DATA="$ICI/data"
CLE_USB=/media/sauvegarde          # point de montage de la clé USB
DEST="$CLE_USB/calendrier"
DESTINATAIRE="$ICI/pi/destinataire_age.txt"

# Si la clé n'est pas montée, /media/sauvegarde est un simple dossier vide sur le disque
# du Pi : on s'arrête plutôt que d'y écrire. mountpoint -q vérifie que c'est un disque monté.
mountpoint -q "$CLE_USB" || { echo "Clé USB absente de $CLE_USB" >&2; exit 1; }
mkdir -p "$DEST"

TMP="$(mktemp -d)"
trap 'rm -rf "$TMP"' EXIT
# Copie propre avec la commande .backup de SQLite : sûre même pendant que le site écrit.
sqlite3 "$DATA/calendrier.db" ".backup '$TMP/calendrier.db'"
# On vérifie que la copie est saine : integrity_check répond « ok » si la base est intacte.
sqlite3 "$TMP/calendrier.db" "PRAGMA integrity_check" | grep -qx ok \
    || { echo "Sauvegarde corrompue" >&2; exit 1; }
for f in secret.key vapid.pem; do [ -f "$DATA/$f" ] && cp "$DATA/$f" "$TMP/"; done
NOM="cal_$(date +%Y%m%d_%H%M)"
if [ -s "$DESTINATAIRE" ] && command -v age >/dev/null; then
    tar cf - -C "$TMP" . | age -R "$DESTINATAIRE" > "$DEST/$NOM.tar.age"
else
    echo "Attention : sauvegarde NON chiffrée (voir l'en-tête de pi/sauvegarde.sh)" >&2
    tar cf "$DEST/$NOM.tar" -C "$TMP" .
fi

# On ne garde que 14 jours.
find "$DEST" \( -name 'cal_*.tar' -o -name 'cal_*.tar.age' \) -mtime +14 -delete
