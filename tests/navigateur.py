"""
=====================================================================================
 NAVIGATEUR.PY : outils communs aux tests qui pilotent un vrai navigateur
=====================================================================================
Les tests « navigateur » utilisent Playwright : une bibliothèque qui ouvre Chromium (la
base de Chrome), clique, tape au clavier et lit la page comme le ferait un pompier.
Ça teste ce que les tests serveur ne voient pas : le JavaScript de la page, l'affichage,
le mode hors ligne, l'assistant d'installation écran par écran.

Installation (une seule fois) :
    venv/bin/pip install playwright
    venv/bin/playwright install chromium

Ces tests ne se lancent pas seuls : ils ont besoin d'un serveur de test démarré.
lancer_tests.py s'occupe de tout (serveur neuf pour chaque test, puis arrêt).
Il transmet deux variables d'environnement :
    CAL_URL   adresse du serveur de test (ex. http://127.0.0.1:8101)
    CAL_DATA  son dossier de données (pour lire le code d'installation, la base)

Réglages facultatifs (utiles seulement dans un environnement sans Internet) :
    CAL_CHROME      chemin d'un Chrome déjà installé, à utiliser à la place de Chromium
    CAL_LIBS_LOCAL  dossier contenant leaflet.js, leaflet.css et chart.umd.js : la page
                    les charge normalement depuis unpkg.com / cdn.jsdelivr.net ; avec ce
                    réglage, le navigateur de test les sert depuis ce dossier.
"""
import os

URL = os.environ.get("CAL_URL", "http://127.0.0.1:8001")
DATA = os.environ.get("CAL_DATA", "")


def code_installation():
    """Le code affiché au premier démarrage du serveur de test (data/code_installation.txt)."""
    return open(os.path.join(DATA, "code_installation.txt")).read().strip()


async def ouvrir(p, respecter_csp=False, **options_contexte):
    """Ouvre un navigateur et un « contexte » (= une fenêtre de navigation privée neuve :
    pas de cookies, pas de localStorage). Renvoie (navigateur, contexte).

    options_contexte : par exemple viewport={"width": 390, "height": 900} pour avoir la
    taille d'écran d'un téléphone. respecter_csp=True : garder la politique de sécurité
    du contenu (test_navigateur_csp.py) ; sans ça, elle est levée pour Playwright.
    """
    reglages = {"args": ["--no-sandbox"]}
    if os.environ.get("CAL_CHROME"):
        reglages["executable_path"] = os.environ["CAL_CHROME"]
    nav = await p.chromium.launch(**reglages)
    # bypass_csp : la page interdit d'évaluer du texte comme du JavaScript (CSP, voir app.py),
    # or Playwright en a besoin pour ses vérifications (wait_for_function…). On lève donc
    # la CSP pour ces tests ; test_securite.py vérifie séparément qu'elle est bien envoyée.
    ctx = await nav.new_context(bypass_csp=not respecter_csp, **options_contexte)

    libs = os.environ.get("CAL_LIBS_LOCAL")
    if libs:
        # « route » intercepte les requêtes du navigateur vers ces adresses et répond à
        # leur place avec le fichier local du même nom. Le fichier doit être EXACTEMENT
        # le même que celui du CDN, sinon la vérification d'intégrité (SRI, attribut
        # integrity="sha384-…" dans index.html) le refuse : c'est fait pour.
        async def cdn(route):
            f = route.request.url.split("/dist/")[-1]
            await route.fulfill(path=os.path.join(libs, f),
                                headers={"Access-Control-Allow-Origin": "*",
                                         "Content-Type": "text/css" if f.endswith(".css") else "application/javascript"})
        await ctx.route("https://unpkg.com/**", cdn)
        await ctx.route("https://cdn.jsdelivr.net/**", cdn)

    # Les tuiles (les images du fond de carte, Plan IGN) ne servent à rien pour les tests :
    # on les bloque, ça va plus vite et on ne sollicite pas la Géoplateforme pour rien.
    await ctx.route("https://data.geopf.fr/**", lambda r: r.abort())
    return nav, ctx


async def cocher(pg, selecteur):
    """Coche un bouton radio ou une case. Le menu flotte en bas de l'écran : on amène d'abord
    l'élément au milieu de l'écran, sinon le clic tomberait sur le menu."""
    await pg.eval_on_selector(selecteur, "e => (e.closest('label') || e).scrollIntoView({block: 'center'})")
    await pg.check(selecteur, force=True)
