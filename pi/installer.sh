#!/bin/bash
# =====================================================================================
#  INSTALLER.SH : première installation sur un Raspberry Pi (ou tout Linux Debian/Ubuntu)
# =====================================================================================
#  S'exécute SUR LE PI, une seule fois, depuis le dossier du logiciel :
#      cd ~/calendrier && ./pi/installer.sh
#  Ce qu'il fait :
#    1. installe Python (venv) et sqlite3 s'ils manquent ;
#    2. crée l'environnement Python du logiciel (venv) et y installe ses bibliothèques ;
#    3. crée le service « calendrier » (démarrage automatique, relance en cas d'arrêt),
#       qui fait tourner le logiciel avec le compte qui lance ce script (jamais root) ;
#    4. affiche le code d'installation à saisir dans l'assistant.
#  On peut le relancer sans risque : il ne touche pas aux données (dossier data/).

set -eu

DOSSIER="$(cd "$(dirname "$0")/.." && pwd)"
SERVICE=calendrier
COMPTE="$(id -un)"
PORT=8000

if [ "$(id -u)" = 0 ]; then
    echo "✖ Ne lancez pas ce script en root (ni avec sudo) : il le demandera quand il faut." >&2
    exit 1
fi
cd "$DOSSIER"
[ -f app.py ] && [ -f requirements.txt ] || { echo "✖ app.py introuvable dans $DOSSIER" >&2; exit 1; }

echo "1/4 Logiciels du système (Python, sqlite3)..."
if ! python3 -c "import venv, ensurepip" 2>/dev/null || ! command -v sqlite3 >/dev/null; then
    sudo apt-get update -q
    sudo apt-get install -y -q python3-venv python3-pip sqlite3 curl
fi

echo "2/4 Environnement Python du logiciel (venv)..."
[ -d venv ] || python3 -m venv venv
venv/bin/pip install -q --upgrade pip
venv/bin/pip install -q -r requirements.txt
venv/bin/python -m py_compile app.py

echo "3/4 Service « $SERVICE » (compte $COMPTE, dossier $DOSSIER)..."
# Le modèle pi/calendrier.service est écrit pour le compte « pi » dans /home/pi/calendrier :
# on remplace ces deux valeurs par celles de cette machine.
mkdir -p data sauvegardes
sed -e "s|^User=.*|User=$COMPTE|" \
    -e "s|/home/pi/calendrier|$DOSSIER|g" \
    pi/calendrier.service | sudo tee /etc/systemd/system/$SERVICE.service >/dev/null
sudo systemctl daemon-reload
sudo systemctl enable --now $SERVICE
sudo systemctl restart $SERVICE

echo "4/4 Démarrage..."
for _ in $(seq 1 30); do
    c=$(curl -s -o /dev/null -w '%{http_code}' "http://127.0.0.1:$PORT/login" || true)
    [ "$c" = 200 ] || [ "$c" = 302 ] && break
    sleep 1
done
if [ "$c" != 200 ] && [ "$c" != 302 ]; then
    echo "✖ Le logiciel ne répond pas. Messages : sudo journalctl -u $SERVICE -n 30" >&2
    exit 1
fi

echo
echo "✔ Le logiciel tourne sur ce Pi (http://127.0.0.1:$PORT, invisible depuis l'extérieur)."
if [ -f data/code_installation.txt ]; then
    echo "  Code d'installation : $(cat data/code_installation.txt)"
fi
cat <<FIN

Il reste à le rendre accessible aux téléphones des pompiers, en HTTPS (obligatoire pour la
géolocalisation et le mode hors ligne). Deux possibilités, détaillées dans INSTALLATION.md :

  A. Tailscale Funnel (le plus simple, gratuit pour un usage non commercial) :
       curl -fsSL https://tailscale.com/install.sh | sh
       sudo tailscale up
       sudo tailscale funnel --bg $PORT
     L'adresse publique s'affiche (https://<nom-du-pi>.<votre-réseau>.ts.net).

  B. Votre propre nom de domaine, avec Caddy (certificat Let's Encrypt gratuit) et une
     redirection des ports 80 et 443 de votre box vers ce Pi.

Ouvrez ensuite cette adresse, saisissez le code d'installation et suivez l'assistant.
Pensez aux sauvegardes : pi/sauvegarde.sh (voir INSTALLATION.md).
FIN
