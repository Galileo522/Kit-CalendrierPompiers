"""
=====================================================================================
 TEST_NAVIGATEUR_2COMMUNES.PY : installation et utilisation, écran par écran
=====================================================================================
Une caserne qui couvre DEUX communes (Bourg-Essai + Val-Fictif), installée en
cliquant dans l'assistant comme le ferait un vrai administrateur, sur un écran de
téléphone (390 × 900 pixels). Puis : un passage, l'onglet Réglages (ajout d'une commune,
échec de téléchargement, retrait, nouveau pompier) et l'export Excel.

Lancé par lancer_tests.py (qui démarre un serveur de test neuf juste avant).

Vocabulaire Playwright utilisé :
  pg.goto(url)                 ouvrir une adresse
  pg.fill("#id", "texte")      remplir un champ (« #id » = l'élément qui a cet id)
  pg.click(sélecteur)          cliquer
  pg.wait_for_selector(...)    attendre qu'un élément apparaisse
  pg.text_content / inner_text lire le texte d'un élément
  pg.evaluate("js")            exécuter du JavaScript DANS la page et récupérer le résultat
  [data-etape='1']             sélecteur CSS : l'élément dont l'attribut data-etape vaut 1
  :not([hidden])               … qui n'est pas caché
"""
import asyncio
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from playwright.async_api import async_playwright  # noqa: E402
from navigateur import URL as U, code_installation, ouvrir, cocher  # noqa: E402
from verif import verifier as ok, bilan  # noqa: E402


async def main():
    async with async_playwright() as p:
        nav, ctx = await ouvrir(p, viewport={"width": 390, "height": 900})
        pg = await ctx.new_page()
        erreurs = []
        # Toute erreur JavaScript de la page est collectée : à la fin, il ne doit y en avoir aucune
        pg.on("pageerror", lambda e: erreurs.append(str(e)))
        # Les fenêtres « confirm() » (ex. « Retirer cette commune ? ») sont acceptées d'office
        pg.on("dialog", lambda d: asyncio.ensure_future(d.accept()))

        # ---------------- Assistant d'installation ----------------
        await pg.goto(U + "/")
        ok(pg.url.endswith("/installation"), "première visite → assistant d'installation")

        # Étape 0 : le code d'installation
        await pg.fill("#code", "MAUV-AISC-ODE0")
        await pg.click("[data-etape='0'] [data-suivant]")
        await pg.wait_for_timeout(300)
        ok("incorrect" in await pg.text_content("#msg-0"), "mauvais code refusé")
        await pg.fill("#code", code_installation())
        await pg.press("#code", "Enter")
        await pg.wait_for_selector("[data-etape='1']:not([hidden])")
        ok(True, "bon code → étape 1")

        # Étape 1 : les communes
        await pg.click("[data-etape='1'] [data-suivant]")
        await pg.wait_for_timeout(200)
        ok("au moins une commune" in await pg.text_content("#msg-1"), "impossible d'avancer sans commune")
        for q in ["bourg", "99200"]:          # une recherche par nom, une par code postal
            await pg.fill("#recherche-commune", q)
            await pg.wait_for_selector("#resultats-communes .res")
            await pg.click("#resultats-communes .res")
        ok(await pg.input_value("#caserne") == "Sapeurs-pompiers de Bourg-Essai",
           f"nom de caserne proposé d'après la 1re commune : {await pg.input_value('#caserne')}")
        await pg.click("[data-etape='1'] [data-suivant]")

        # Étape 2 : les pompiers (un par ligne)
        await pg.fill("#pompiers", "DUPONT J\nMARTIN C\nLEROY A\nBERNARD S")
        await pg.wait_for_timeout(100)
        ok(await pg.text_content("#nb-pompiers") == "4 pompier(s)", "compteur de pompiers")
        await pg.click("[data-etape='2'] [data-suivant]")

        # Étape 3 : moyens de paiement (on en ajoute un, on en retire un)
        await pg.fill("#paiement-autre", "virement")
        await pg.click("#ajouter-paiement")
        await pg.uncheck("#paiements input[value='chèque']")
        await pg.click("[data-etape='3'] [data-suivant]")

        # Étape 4 : le compte administrateur (avec une faute de frappe exprès)
        ok(await pg.evaluate("[...document.querySelectorAll('#noms-pompiers option')].map(o => o.value).length") == 4,
           "les noms de l'étape 2 sont proposés pour l'administrateur")
        await pg.fill("#admin-nom", "LEROY A")
        await pg.fill("#mdp", "la grande echelle rouge")
        await pg.fill("#mdp2", "la grande echelle rogue")
        await pg.click("[data-etape='4'] [data-suivant]")
        await pg.wait_for_timeout(200)
        ok("pas identiques" in await pg.text_content("#msg-4"), "mots de passe différents détectés")
        await pg.fill("#mdp2", "la grande echelle rouge")
        await pg.click("[data-etape='4'] [data-suivant]")

        # Étape 5 : récapitulatif, puis installation + téléchargement des adresses
        recap = await pg.inner_text("#recap")
        ok("Val-Fictif" in recap and "4 :" in recap and "virement" in recap, "récapitulatif complet")
        await pg.click("[data-etape='5'] [data-suivant]")
        await pg.wait_for_selector("#ouvrir:not([disabled])", timeout=30000)
        imports = await pg.inner_text("#imports")
        ok("✔ Bourg-Essai : 2171" in imports and "✔ Val-Fictif : 120" in imports,
           f"adresses téléchargées : {imports.replace(chr(10), ' | ')}")
        comptes = await pg.evaluate("[...document.querySelectorAll('#liste-comptes-crees tr')].map(r => r.cells[0].textContent)")
        ok(comptes == ["DUPONT J", "MARTIN C", "BERNARD S"], f"comptes provisoires de l'équipe affichés : {comptes}")

        # ---------------- Le logiciel ----------------
        await pg.click("#ouvrir")
        await pg.wait_for_url(U + "/")
        await pg.wait_for_function("document.getElementById('resume').textContent.includes('adresses')", timeout=15000)
        h = await pg.text_content("header h1")
        ok("Sapeurs-pompiers de Bourg-Essai" in h, f"en-tête : {h.strip()}")
        # « adresses » est une variable JavaScript de index.html : la liste chargée par la page
        ok(await pg.evaluate("adresses.length") == 2291, f"{await pg.evaluate('adresses.length')} adresses sur la carte")
        opts = await pg.evaluate("[...document.querySelectorAll('#vendeur option')].map(o=>o.textContent).filter(Boolean)")
        ok(opts == ["LEROY A"], f"le pompier est la personne connectée : {opts}")
        pai = await pg.evaluate("[...document.querySelectorAll('input[name=paiement]')].map(i=>i.value)")
        ok(pai == ["espèces", "carte", "virement"], f"paiements proposés : {pai}")

        # Un passage à Val-Fictif, trouvé par la recherche (sans accent, en minuscules)
        await pg.evaluate("onglet('passage')")
        await pg.fill("#recherche", "5 rue de paris")
        await pg.wait_for_timeout(300)
        lib = await pg.text_content("#resultats .res")
        ok("Val-Fictif" in lib, f"recherche : « {lib.strip()} » (commune affichée)")
        await pg.click("#resultats .res")
        await pg.wait_for_timeout(300)
        # force=True : les boutons radio sont cachés derrière de jolis boutons stylés
        await cocher(pg, "input[name=statut][value='vendu']")
        await pg.fill("#montant", "12")
        await cocher(pg, "input[name=paiement][value='virement']")
        await pg.click("#form-passage button.principal")
        await pg.wait_for_timeout(1200)
        m = await pg.text_content("#msg-passage")
        ok(m.startswith("Envoyé"), f"passage enregistré : {m}")
        ok((await pg.text_content("label:has(input[value=secteur]) span")).strip() == "Secteur", "bouton « Secteur » (2 communes)")

        # ---------------- Onglet Réglages ----------------
        # L'installateur est sorti de l'assistant connecté en administrateur : il peut tout modifier.
        await pg.evaluate("onglet('reglages')")
        await pg.wait_for_selector("#r-communes .commune")
        await pg.fill("#r-commune-recherche", "ormeaux")
        await pg.wait_for_selector("#r-commune-resultats .res")
        await pg.click("#r-commune-resultats .res")
        # (le message « Téléchargement… » cite déjà la commune : on attend le résultat final)
        await pg.wait_for_function("document.getElementById('msg-r-communes').textContent.startsWith('Les Ormeaux')")
        ok("20 adresse(s) ajoutée(s)" in await pg.text_content("#msg-r-communes"), "Réglages : Les Ormeaux ajoutée + adresses téléchargées")
        # La page se recharge seule pour afficher la nouvelle commune
        await pg.wait_for_load_state("load")
        await pg.wait_for_timeout(2500)
        ok(await pg.evaluate("COMMUNES.length") == 3, "page rechargée avec 3 communes")

        # Arceaux : le téléchargement échoue exprès (voir serveur_simule.py)
        await pg.evaluate("onglet('reglages')")
        await pg.wait_for_selector("#r-communes .commune")
        await pg.fill("#r-commune-recherche", "arceaux")
        await pg.wait_for_selector("#r-commune-resultats .res")
        await pg.click("#r-commune-resultats .res")
        await pg.wait_for_timeout(1500)
        ok("Téléchargement impossible" in await pg.text_content("#msg-r-communes"), "échec de téléchargement expliqué")
        await pg.goto(U + "/")
        await pg.evaluate("onglet('reglages')")
        await pg.wait_for_selector("#r-communes .commune")
        await pg.click("[data-retirer='98001']")
        await pg.wait_for_timeout(1500)
        ok(await pg.evaluate("COMMUNES.length") == 3, "commune vide retirée")

        # Un nouveau pompier : un nouveau compte
        await pg.evaluate("onglet('reglages')")
        await pg.wait_for_selector("#liste-comptes .compte-ligne")
        await pg.fill("#nouveau-compte", "NOUVEAU R")
        await pg.click("#btn-creer-compte")
        await pg.wait_for_timeout(1200)
        ok("nouveau.r" in await pg.inner_text("#compte-provisoire") and "NOUVEAU R" in await pg.inner_text("#liste-comptes"),
           "nouveau compte : identifiant et mot de passe provisoire affichés, compte dans la liste")

        # Export Excel (pg.request réutilise les cookies de la page, donc la connexion)
        r = await pg.request.get(U + "/export.xlsx")
        ok(r.status == 200, "export Excel")
        ok(not erreurs, f"aucune erreur JavaScript {erreurs}")
        await nav.close()


asyncio.run(main())
bilan()
