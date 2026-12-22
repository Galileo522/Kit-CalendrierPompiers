"""
VERIF.PY : le petit outil commun à tous les tests pour afficher ✔ / ✖ et compter les échecs.
(Fichier séparé pour que les tests navigateur puissent s'en servir sans importer app.py.)
"""
import sys

ECHECS = []


def verifier(condition, texte):
    """Affiche « ✔ texte » si la condition est vraie, « ✖ ÉCHEC texte » sinon."""
    print(("✔ " if condition else "✖ ÉCHEC ") + texte, flush=True)
    if not condition:
        ECHECS.append(texte)


def bilan():
    """À appeler à la fin d'un test : résume et quitte avec le code 1 en cas d'échec.
    Le « code de sortie » d'un programme (0 = tout va bien, autre = problème) permet à
    lancer_tests.py de savoir si le test a réussi sans lire son texte."""
    if ECHECS:
        print(f"\n✖ {len(ECHECS)} vérification(s) en échec")
        sys.exit(1)
    print("\n✔ Toutes les vérifications sont passées")
