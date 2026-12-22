"""
=====================================================================================
 LANCER_TESTS.PY : lancer TOUS les tests d'un coup
=====================================================================================
Depuis le dossier du projet :
    venv/bin/python tests/lancer_tests.py

Ce que fait ce script :
  1. lance les tests « serveur » (rapides, sans navigateur) ;
  2. si Playwright est installé, lance les tests « navigateur ». Pour chacun il
     démarre un serveur de test NEUF (base vide, dossier temporaire, port libre), lance
     le test, puis arrête le serveur. Chaque test part donc d'une caserne non installée.
  3. affiche un bilan, et renvoie le code de sortie 1 si quelque chose a échoué.

Rien n'est écrit dans ton dossier data/ : tout se passe dans des dossiers temporaires,
supprimés à la fin.
"""
import os
import shutil
import socket
import subprocess
import sys
import tempfile
import time
import urllib.request

ICI = os.path.dirname(os.path.abspath(__file__))
PY = sys.executable          # le Python qui exécute ce script (celui du venv, normalement)

TESTS_SERVEUR = ["test_installation.py", "test_comptes.py", "test_securite.py", "test_recus.py", "test_perimetre.py",
                 "test_terrain.py", "test_rgpd.py", "test_refonte.py"]
TESTS_NAVIGATEUR = ["test_navigateur_2communes.py", "test_navigateur_1commune.py", "test_xss.py",
                    "test_navigateur_csp.py", "test_navigateur_perimetre.py", "test_navigateur_terrain.py",
                    "test_navigateur_refonte.py"]
# « python tests/lancer_tests.py terrain » : seulement les tests dont le nom contient « terrain »
if len(sys.argv) > 1:
    TESTS_SERVEUR = [t for t in TESTS_SERVEUR if sys.argv[1] in t]
    TESTS_NAVIGATEUR = [t for t in TESTS_NAVIGATEUR if sys.argv[1] in t]


def port_libre():
    """Demande au système un port réseau inutilisé (bind sur le port 0 = « choisis-en un »)."""
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def attendre(url, delai=20):
    """Attend que le serveur de test réponde (il met une ou deux secondes à démarrer)."""
    fin = time.time() + delai
    while time.time() < fin:
        try:
            urllib.request.urlopen(url, timeout=1)
            return True
        except urllib.error.HTTPError:
            return True          # une erreur HTTP veut dire que le serveur répond
        except OSError:
            time.sleep(0.2)      # pas encore prêt : on réessaie
    return False


def lancer(nom, env=None):
    """Exécute un fichier de test dans un processus séparé ; renvoie True s'il a réussi."""
    print(f"\n{'=' * 70}\n {nom}\n{'=' * 70}", flush=True)
    return subprocess.run([PY, os.path.join(ICI, nom)], env=env).returncode == 0


resultats = {}
for nom in TESTS_SERVEUR:
    resultats[nom] = lancer(nom)

try:
    import playwright  # noqa: F401  (on vérifie seulement qu'il est installé)
    avec_navigateur = True
except ImportError:
    avec_navigateur = False
    print("\n⚠️  Playwright n'est pas installé : tests navigateur ignorés.\n"
          "    Pour les activer : venv/bin/pip install playwright && venv/bin/playwright install chromium")

if avec_navigateur:
    for nom in TESTS_NAVIGATEUR:
        dossier = tempfile.mkdtemp(prefix="calendrier-nav-")
        port = port_libre()
        # os.environ | {...} = une copie des variables d'environnement, avec les nôtres en plus
        env = os.environ | {"CAL_DATA": dossier, "PORT": str(port), "CAL_URL": f"http://127.0.0.1:{port}"}
        journal = open(os.path.join(dossier, "serveur.log"), "w")
        # Popen démarre le serveur EN ARRIÈRE-PLAN (sans attendre qu'il se termine) ;
        # ses messages vont dans serveur.log pour ne pas mélanger l'affichage.
        serveur = subprocess.Popen([PY, os.path.join(ICI, "serveur_simule.py")], env=env,
                                   stdout=journal, stderr=subprocess.STDOUT)
        try:
            if not attendre(env["CAL_URL"] + "/installation"):
                print(f"✖ Le serveur de test n'a pas démarré (voir {dossier}/serveur.log)")
                resultats[nom] = False
                continue
            resultats[nom] = lancer(nom, env)
        finally:
            serveur.terminate()          # arrêt propre du serveur de test
            serveur.wait()
            journal.close()
            if resultats.get(nom):
                shutil.rmtree(dossier, ignore_errors=True)   # on garde le dossier en cas d'échec, pour enquêter
            else:
                print(f"   (données et journal du serveur gardés pour enquête : {dossier})")

print(f"\n{'=' * 70}\n BILAN\n{'=' * 70}")
for nom, ok in resultats.items():
    print(f"{'✔' if ok else '✖'} {nom}")
sys.exit(0 if all(resultats.values()) else 1)
