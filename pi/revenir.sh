#!/bin/bash
# =====================================================================================
#  REVENIR.SH : remettre en ligne la version d'avant le dernier déploiement
# =====================================================================================
#  À lancer depuis ton PC :   ./pi/revenir.sh
#  Utilise l'archive version_precedente.tgz faite par deployer.sh (étape 3). Attention :
#  il n'y a qu'UN niveau de retour en arrière. Si tu déploies deux fois de suite une
#  version cassée, l'archive contient la version cassée : reprends alors une version
#  précédente du dépôt git et déploie-la.
#  La base de données n'est pas touchée : seuls les fichiers du code reviennent en arrière.

cd "$(dirname "$0")/.."
source pi/reglages.sh

# On déballe l'archive par-dessus la version en ligne, puis on redémarre.
ssh "$PI" "cd $DOSSIER && [ -f version_precedente.tgz ] && tar xzf version_precedente.tgz && sudo systemctl restart $SERVICE" \
  && ssh "$PI" "for i in \$(seq 1 30); do sleep 1; c=\$(curl -s -o /dev/null -w '%{http_code}' $LOCAL/login); [ \"\$c\" = 200 ] || [ \"\$c\" = 302 ] && exit 0; done; exit 1" \
  && echo "✔ Ancienne version remise en ligne" \
  || echo "✖ Le site ne répond toujours pas. Diagnostic : ssh $PI 'sudo journalctl -u $SERVICE -n 30'"
