#!/bin/sh
# Diagnostic des lenteurs du Calendrier — à lancer sur le Pi :
#   scp diagnostic.sh pi@raspberrypi.local:calendrier/
#   ssh pi@raspberrypi.local 'sh calendrier/diagnostic.sh'
# =====================================================================================
#  DIAGNOSTIC.SH : trouver d'où vient une lenteur (s'exécute SUR LE PI, ne modifie rien)
# =====================================================================================
#  Il passe en
#  revue, dans l'ordre : le matériel, l'alimentation, la mémoire, la configuration du
#  service, la vitesse du disque, la vitesse de l'appli sans réseau, les requêtes lentes
#  notées par l'appli, et Tailscale.
#  « || exit 1 » : si le dossier n'existe pas, on s'arrête.
cd "$HOME/calendrier" || exit 1

echo "== Modèle"
tr -d '\0' < /proc/device-tree/model; echo

#  vcgencmd get_throttled : le Pi réduit sa vitesse si l'alimentation est trop faible ou
#  s'il chauffe trop. 0x0 = aucun problème. « 2>/dev/null » cache les messages d'erreur.
echo "== Alimentation et surchauffe (throttled=0x0 = tout va bien)"
vcgencmd get_throttled 2>/dev/null || echo "vcgencmd absent"
vcgencmd measure_temp 2>/dev/null

#  free -m : mémoire utilisée/libre en Mo. uptime : depuis quand le Pi tourne, et la
#  « charge » (load average). Une charge élevée sur un Pi qui ne fait rien signale souvent
#  des programmes bloqués en attente du disque.
echo "== Mémoire et charge"
free -m
uptime

#  Ligne de lancement du service : combien de processus (-w) et de fils (--threads).
echo "== Lancement du service (nombre de workers gunicorn)"
systemctl cat calendrier 2>/dev/null | grep -i ExecStart

#  Le test qui compte : 20 petits enregistrements confirmés un par un (exactement ce que
#  fait l'appli à chaque passage), dans une base de test supprimée ensuite. « médiane »
#  = temps habituel, « pire » = le plus long. Plusieurs secondes au pire = disque en cause.
#  (Le titre dit « carte SD » mais mesure le disque où se trouve le dossier data/.)
echo "== Vitesse d'écriture de la base sur la carte SD (20 enregistrements)"
python3 - <<'EOF'
import os, sqlite3, time
f = "data/_test_vitesse.db"
con = sqlite3.connect(f)
con.execute("PRAGMA journal_mode=WAL")
con.execute("CREATE TABLE t(x)")
d = []
for i in range(20):
    t = time.perf_counter()
    con.execute("INSERT INTO t VALUES (?)", (i,))
    con.commit()
    d.append((time.perf_counter() - t) * 1000)
con.close()
for s in ("", "-wal", "-shm"):
    try:
        os.remove(f + s)
    except FileNotFoundError:
        pass
d.sort()
print(f"médiane {d[10]:.0f} ms, pire {d[-1]:.0f} ms (normal : moins de 50 ms)")
EOF

#  curl interroge l'appli directement sur le Pi : si c'est rapide ici mais lent depuis un
#  téléphone, la lenteur vient du réseau, pas de l'appli.
echo "== Temps de réponse de l'appli sur le Pi lui-même (sans le réseau)"
for i in 1 2 3; do
    curl -s -o /dev/null -w "%{time_total} s\n" http://127.0.0.1:8000/login
done

#  L'appli note chaque requête de plus d'une seconde (voir arreter_chrono dans app.py),
#  avec la part due à l'écriture sur le disque. sudo : lire le journal demande les droits
#  d'administration (lancer avec « ssh -t » pour pouvoir taper le mot de passe).
echo "== Requêtes lentes notées dans le journal (2 derniers jours)"
sudo journalctl -u calendrier --since "-2 days" --no-pager | grep "Requête lente" | tail -10

#  Ce que Tailscale publie (Funnel = ouvert sur Internet, sinon réservé au réseau Tailscale)
#  et la qualité de la connexion (UDP disponible, serveur relais le plus proche).
echo "== Tailscale"
tailscale funnel status 2>/dev/null || sudo tailscale funnel status
tailscale netcheck 2>/dev/null | grep -iE "UDP|Nearest DERP|PreferredDERP"
