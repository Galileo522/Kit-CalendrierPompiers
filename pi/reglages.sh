#!/bin/bash
# =====================================================================================
#  REGLAGES.SH : les réglages communs à tous les scripts du dossier pi/
# =====================================================================================
#  Les autres scripts « chargent » ce fichier (commande « source ») pour connaître ces
#  valeurs. Si ton Pi change de nom ou si tu installes le logiciel ailleurs, il suffit de
#  modifier ce fichier, pas chaque script.

# Le compte et le nom du Raspberry Pi sur le réseau local, tels qu'on les tape après « ssh ».
# « .local » : le nom est trouvé automatiquement sur le réseau de la maison (protocole mDNS).
PI=pi@raspberrypi.local

# Le dossier du logiciel sur le Pi, relatif au dossier personnel du compte ci-dessus
# (donc /home/pi/calendrier).
DOSSIER=calendrier

# Le nom du service systemd qui fait tourner le logiciel sur le Pi (voir calendrier.service).
SERVICE=calendrier

# L'adresse où le logiciel répond SUR LE PI LUI-MÊME (gunicorn écoute ici, seul Tailscale
# y accède). Sert à vérifier que le site répond après une mise en ligne.
LOCAL=http://127.0.0.1:8000
