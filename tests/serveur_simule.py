"""
=====================================================================================
 SERVEUR_SIMULE.PY : le logiciel, mais avec de FAUX services Internet
=====================================================================================

POURQUOI CE FICHIER ?
  Le logiciel interroge deux services de l'État pendant l'installation :
    - l'API Géo (geo.api.gouv.fr) pour chercher une commune par nom ou code postal ;
    - la Base Adresse Nationale (adresse.data.gouv.fr) pour télécharger ses adresses.
  Pour les tests, on ne veut PAS dépendre d'Internet : les résultats doivent être
  toujours les mêmes, même sans réseau, même si l'État change ses données demain.
  On remplace donc ces deux fonctions du logiciel par des imitations (des « mocks »,
  ou « doublures » en français) qui répondent avec des données fixes.

COMMENT ?
  En Python, une fonction est une valeur comme une autre, rangée dans le module.
  Après « import app as A », écrire « A.appeler_json = ma_fausse_fonction » remplace la
  vraie pour tout le reste du programme : quand app.py appelle appeler_json(...), c'est
  la nôtre qui répond. Le code de app.py n'est pas modifié du tout.

DEUX FAÇONS DE S'EN SERVIR
  1. Importé par un test (test_installation.py, test_securite.py) : le test utilise
     client() pour parler au logiciel sans vrai navigateur ni vrai réseau.
  2. Lancé directement (python tests/serveur_simule.py) : démarre un vrai serveur web
     sur le port PORT (8001 par défaut), pour les tests dans le navigateur.

LES COMMUNES SIMULÉES
  99001 Bourg-Essai            → 2 171 adresses (adresses fictives) + 1 lieu-dit
  99002 Val-Fictif → 120 adresses inventées
  99003 Les Ormeaux           → 20 adresses inventées
  98001 Arceaux             → existe dans la recherche, mais son téléchargement ÉCHOUE
                             exprès, pour vérifier que le logiciel l'explique clairement.
  Les fichiers sont dans tests/donnees/ban_<code INSEE>.csv, au même format que les
  fichiers de la Base Adresse Nationale.
"""
import os
import sys
import shutil
import tempfile
import urllib.error
import urllib.parse

# Dossiers : ICI = le dossier tests/, PROJET = le dossier au-dessus (là où est app.py).
# os.path.abspath(__file__) = chemin complet de ce fichier, quel que soit le dossier
# depuis lequel on lance la commande.
ICI = os.path.dirname(os.path.abspath(__file__))
PROJET = os.path.dirname(ICI)
DONNEES = os.path.join(ICI, "donnees")

# Réglages AVANT d'importer app.py, car app.py les lit au moment où il est importé :
#  - CAL_HTTP_LOCAL=1 : cookie de session accepté en http:// (pas de https en local) ;
#  - CAL_DATA : dossier où mettre la base et le code d'installation. Si le test ne l'a
#    pas choisi, on crée un dossier temporaire neuf (base vide → installation à faire).
os.environ["CAL_HTTP_LOCAL"] = "1"
os.environ.setdefault("CAL_DATA", tempfile.mkdtemp(prefix="calendrier-test-"))

# sys.path = la liste des dossiers où Python cherche les modules à importer.
# On y ajoute le dossier du projet pour que « import app » trouve app.py.
sys.path.insert(0, PROJET)
import app as A  # noqa: E402  (import volontairement après les réglages ci-dessus)

# Réponses que donnerait l'API Géo pour chaque commune (même forme que la vraie :
# nom, code INSEE, codes postaux, département, centre en [longitude, latitude]).
COMMUNES = {
    "99001": {"nom": "Bourg-Essai", "code": "99001", "codesPostaux": ["99100"],
              "departement": {"code": "99"}, "centre": {"type": "Point", "coordinates": [3.1972, 46.3180]}},
    "99002": {"nom": "Val-Fictif", "code": "99002", "codesPostaux": ["99200"],
              "departement": {"code": "99"}, "centre": {"type": "Point", "coordinates": [3.2384, 46.2999]}},
    "99003": {"nom": "Les Ormeaux", "code": "99003", "codesPostaux": ["99300"],
              "departement": {"code": "99"}, "centre": {"type": "Point", "coordinates": [3.0127, 46.3051]}},
    "98001": {"nom": "Arceaux", "code": "98001", "codesPostaux": ["98100"],
              "departement": {"code": "98"}, "centre": {"type": "Point", "coordinates": [3.1239, 46.3874]}},
}

# Liste de toutes les adresses web « appelées » : utile pour vérifier ce que le logiciel
# a demandé (et prouver qu'il n'a rien demandé d'autre).
APPELS = []


# Étendue (rectangle) de chaque commune simulée, pour le périmètre tracé : [lon, lat] des
# coins, comme les renvoie l'API Géo avec geometry=bbox. Arceaux est loin, hors tracé.
ETENDUES = {"99001": (3.1717, 46.2943, 3.2277, 46.3403), "99002": (3.2297, 46.2943, 3.2457, 46.3063),
            "99003": (3.0033, 46.2984, 3.0163, 46.3084)}


def bbox_geojson(code):
    o, s_, e, n = ETENDUES[code]
    return {"type": "Polygon", "coordinates": [[[o, s_], [e, s_], [e, n], [o, n], [o, s_]]]}


def faux_appeler_json(url, timeout=8):
    """Imite appeler_json() de app.py : reçoit une adresse de l'API Géo, renvoie la réponse.

    Deux sortes d'adresses existent :
      .../communes/99001?...           → une commune précise (ou erreur 404 si inconnue)
      .../communes?nom=bourg&...       → une recherche par nom
      .../communes?codePostal=99200... → une recherche par code postal
    """
    APPELS.append(url)
    if "lat=" in url:                     # commune à un point donné (tracé du périmètre)
        return [{"code": "99001", "codeDepartement": "99"}]
    if "/departements/" in url:           # communes d'un département, avec leur étendue
        dep = url.split("/departements/")[1].split("/")[0]
        return {"type": "FeatureCollection", "features": [
            {"type": "Feature", "geometry": bbox_geojson(c["code"]),
             "properties": {"nom": c["nom"], "code": c["code"], "codesPostaux": c["codesPostaux"],
                            "codeDepartement": dep}}
            for c in COMMUNES.values() if c["code"] in ETENDUES and c["departement"]["code"] == dep]}
    if "/communes/" in url:
        code = url.split("/communes/")[1].split("?")[0]
        if code not in COMMUNES:
            # Même erreur que urllib lèverait pour une vraie réponse « 404 Not Found »
            raise urllib.error.HTTPError(url, 404, "Not Found", {}, None)
        return COMMUNES[code]
    # Recherche : on découpe l'adresse pour retrouver ce qui a été tapé.
    # (Dans une URL, les espaces deviennent « + », d'où le replace sur le nom.)
    q = url.split("nom=")[1].split("&")[0].lower() if "nom=" in url else ""
    cp = url.split("codePostal=")[1].split("&")[0] if "codePostal=" in url else ""
    return [c for c in COMMUNES.values()
            if (q and q in c["nom"].lower().replace(" ", "+")) or cp in c["codesPostaux"]]


def faux_telecharger(url, chemin):
    """Imite telecharger() de app.py : au lieu de télécharger le fichier de la Base
    Adresse Nationale, copie le faux fichier correspondant depuis tests/donnees/."""
    code = url.split("/communes/")[1].split("/")[0]
    if code == "98001":
        # Arceaux : panne simulée, comme si le site était injoignable
        raise OSError("connexion refusée (simulée)")
    shutil.copy(os.path.join(DONNEES, f"ban_{code}.csv"), chemin)


# Le remplacement lui-même : à partir d'ici, app.py utilise nos imitations.
A.appeler_json = faux_appeler_json
A.telecharger = faux_telecharger


# Plan des rues (chemins à pied) : au lieu d'OpenStreetMap, une grille de rues tous les
# 80 m environ sur le rectangle demandé, au format « out geom » d'Overpass. Le réglage
# FAUX_RESEAU=ign fait échouer OpenStreetMap (pour tester le plan de secours de l'IGN),
# FAUX_RESEAU=aucun fait tout échouer.
RESEAU_MODE = {"mode": os.environ.get("FAUX_RESEAU", "osm")}


def grille_rues(s, o, n, e, pas=0.0008):
    import math
    lignes_lat = [s + pas * k for k in range(int(math.ceil((n - s) / pas)) + 1)][:80]
    lignes_lon = [o + pas * k for k in range(int(math.ceil((e - o) / pas)) + 1)][:80]
    rues = [[(la, lo) for lo in lignes_lon] for la in lignes_lat]
    rues += [[(la, lo) for la in lignes_lat] for lo in lignes_lon]
    return rues


def faux_lire_json_reseau(req, timeout):
    url = req.full_url
    APPELS.append(url)
    mode = RESEAU_MODE["mode"]
    if "interpreter" in url:                                   # Overpass (OpenStreetMap)
        if mode != "osm":
            raise urllib.error.HTTPError(url, 504, "Gateway Timeout", {}, None)
        requete = urllib.parse.parse_qs(req.data.decode())["data"][0]
        s, o, n, e = map(float, requete.rsplit("(", 1)[1].split(")")[0].split(","))
        return {"elements": [{"type": "way", "id": i + 1, "tags": {"highway": "residential"},
                              "geometry": [{"lat": la, "lon": lo} for la, lo in r]}
                             for i, r in enumerate(grille_rues(s, o, n, e))]}
    if mode == "aucun":                                        # IGN (BD TOPO)
        raise urllib.error.HTTPError(url, 503, "Service Unavailable", {}, None)
    q = dict(urllib.parse.parse_qsl(urllib.parse.urlsplit(url).query))
    if int(q.get("STARTINDEX", 0)):
        return {"features": []}
    s, o, n, e = map(float, q["BBOX"].split(",")[:4])
    return {"features": [{"type": "Feature", "properties": {"nature": "Route à 1 chaussée"},
                          "geometry": {"type": "LineString", "coordinates": [[lo, la] for la, lo in r]}}
                         for r in grille_rues(s, o, n, e)]}


A.lire_json_reseau = faux_lire_json_reseau


def client():
    """Un « faux navigateur » fourni par Flask (test_client) : il envoie des requêtes au
    logiciel directement, sans réseau, et garde les cookies comme un vrai navigateur.

    On lui fait annoncer l'en-tête Origin « http://localhost », comme le ferait un vrai
    navigateur sur le site : sinon la protection contre les requêtes venues d'un autre
    site (verifier_origine dans app.py) refuserait tous ses POST avec une erreur 403.
    """
    c = A.app.test_client()
    c.environ_base["HTTP_ORIGIN"] = "http://localhost"
    return c


# ---------- Comptes : installer et se connecter en une ligne ----------
ADMIN = {"nom": "Responsable Test", "identifiant": "admin", "mot_de_passe": "la grande echelle rouge"}
MDP_POMPIER = "ma phrase de pompier"


def installer(c, communes=("99001",), pompiers=("Alice", "Bruno"), **autres):
    """Passe l'assistant (code + terminer). Le client c sort connecté en administrateur.
    Renvoie la réponse de /api/installation/terminer (json["comptes"] : comptes provisoires)."""
    c.post("/api/installation/code", json={"code": A.code_installation()})
    corps = dict(caserne="Sapeurs-pompiers de Bourg-Essai", titre="Calendrier 2027",
                 communes=list(communes), pompiers=list(pompiers), paiements=["espèces", "carte"],
                 admin=dict(ADMIN))
    corps.update(autres)
    return c.post("/api/installation/terminer", json=corps)


def connecter(c, identifiant, mdp, nouveau=None):
    """Connexion ; avec nouveau : choisit ce mot de passe (après un mot de passe provisoire)."""
    r = c.post("/login", data={"identifiant": identifiant, "mdp": mdp})
    if nouveau:
        c.post("/mot-de-passe", data={"nouveau": nouveau, "confirmation": nouveau})
    return r


def pompier(reponse_installation, nom, mdp=MDP_POMPIER):
    """Un client connecté avec le compte de ce pompier (mot de passe définitif choisi)."""
    compte = next(x for x in reponse_installation.json["comptes"] if x["nom"] == nom)
    p = client()
    connecter(p, compte["identifiant"], compte["mot_de_passe"], nouveau=mdp)
    return p


# Outil commun ✔/✖ (voir verif.py), réexporté pour que les tests l'importent d'ici.
from verif import verifier, bilan  # noqa: E402,F401


if __name__ == "__main__":
    # Lancé directement : vrai serveur web, pour les tests dans le navigateur.
    # threaded=True : plusieurs requêtes à la fois (la page en lance plusieurs au départ).
    print(f"Données de ce serveur de test : {A.DATA}")
    # CAL_RETARD=0.8 : chaque réponse de l'API attend 0,8 s, comme sur une machine lente. Sert à
    # vérifier que les tests navigateur attendent le bon moment, et pas une durée fixe.
    retard = float(os.environ.get("CAL_RETARD", "0"))
    if retard:
        import time
        A.app.before_request(lambda: time.sleep(retard) if "/api/" in A.request.path else None)
    A.app.run(host="127.0.0.1", port=int(os.environ.get("PORT", "8001")), threaded=True)
