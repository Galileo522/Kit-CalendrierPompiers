"""
=====================================================================================
 TEST_NAVIGATEUR_CSP.PY : la page fonctionne AVEC sa politique de sécurité (CSP)
=====================================================================================
La CSP interdit tout script qui ne vient pas du site ou qui n'a pas le « nonce » de la
page. Si un bout de la page en dépendait encore (onclick="…", bibliothèque sur un CDN…),
il serait bloqué et le pompier verrait un bouton mort. Ce test garde la CSP active (les
autres tests la lèvent pour Playwright) et vérifie que tout marche :
carte, bulle, onglets, graphiques, et les reçus par e-mail côté page.

Lancé par lancer_tests.py.
"""
import asyncio
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from playwright.async_api import async_playwright  # noqa: E402
from navigateur import URL as U, code_installation, ouvrir, cocher  # noqa: E402
from verif import verifier as ok, bilan  # noqa: E402


ADMIN = {"nom": "DURAND A", "identifiant": "", "mot_de_passe": "la grande echelle rouge"}   # compte administrateur


async def main():
    async with async_playwright() as p:
        nav, ctx = await ouvrir(p, respecter_csp=True, viewport={"width": 390, "height": 860})
        pg = await ctx.new_page()
        erreurs, violations = [], []
        pg.on("pageerror", lambda e: erreurs.append(str(e)))
        pg.on("console", lambda m: violations.append(m.text) if "Content Security Policy" in m.text else None)
        pg.on("dialog", lambda d: asyncio.ensure_future(d.accept()))

        async def api(methode, url, donnees=None):
            return await pg.evaluate(
                "([m,u,d]) => fetch(u,{method:m,headers:{'Content-Type':'application/json'},"
                "body:d?JSON.stringify(d):undefined}).then(r=>r.status)", [methode, url, donnees])

        await pg.goto(U + "/installation")
        await pg.wait_for_selector("#carte-perimetre .leaflet-pane", state="attached")
        ok(True, "assistant : carte du périmètre créée malgré la CSP (Leaflet local)")
        ok(await api("POST", "/api/installation/code", {"code": code_installation()}) == 200, "code d'installation")
        ok(await api("POST", "/api/installation/terminer", dict(
            caserne="Caserne test", titre="", communes=["99001"], pompiers="DURAND A", paiements=["espèces"],
            admin=ADMIN)) == 200, "installation")
        ok(await api("POST", "/api/communes/99001/importer") == 200, "adresses téléchargées")

        await pg.goto(U + "/")
        # (wait_for_function est interdit par la CSP : on interroge la page en boucle)
        for _ in range(60):
            if await pg.evaluate("typeof adresses !== 'undefined' && adresses.length > 0"):
                break
            await pg.wait_for_timeout(250)
        n = await pg.evaluate("adresses.length")
        ok(n == 2171, f"carte : {n} adresses")
        aid = await pg.evaluate("adresses[0].id")
        # Toucher un point ouvre la fiche de l'adresse sur la carte (boutons sans onclick)
        await pg.evaluate(f"carte.setView([adresses[0].lat, adresses[0].lon], 18); marqueurs.get({aid}).fire('click'); 0")
        await pg.wait_for_selector("#fiche:not([hidden]) [data-fiche=complet]")
        ok(await pg.is_visible("#fiche input[name=f-statut][value=vendu]"), "fiche de l'adresse ouverte sur la carte")
        await pg.click("#fiche [data-fiche=complet]")
        await pg.wait_for_timeout(600)
        ok(await pg.evaluate("document.getElementById('sec-passage').classList.contains('actif')"),
           "fiche : « formulaire complet » (sans onclick) → onglet Passage")
        await pg.evaluate("onglet('stats')")
        await pg.wait_for_timeout(1200)
        ok(await pg.evaluate("Object.keys(graphiques).length") > 0, "statistiques : graphiques dessinés (Chart.js local)")

        # Reçus : l'administrateur active l'envoi, le champ apparaît dans le formulaire
        await pg.evaluate("onglet('reglages')")
        await pg.wait_for_timeout(600)
        await pg.check("#c-actif")
        await pg.fill("#c-serveur", "smtp.invalid")
        await pg.fill("#c-identifiant", "amicale@exemple.fr")
        await pg.fill("#c-mdp", "mdp-appli")
        await pg.fill("#c-expediteur", "amicale@exemple.fr")
        await pg.click("#btn-c-enregistrer")
        await pg.wait_for_load_state("load")
        await pg.wait_for_timeout(2500)
        ok(await pg.locator("#email-recu").count() == 1, "reçus activés : champ « E-mail pour le reçu » dans le formulaire")
        await pg.evaluate("onglet('reglages')")
        await pg.wait_for_timeout(600)
        ok("mot de passe est enregistré" in await pg.text_content("#c-mdp-etat")
           and await pg.input_value("#c-mdp") == "", "mot de passe enregistré, jamais réaffiché")

        await pg.evaluate("onglet('passage')")
        await pg.evaluate(f"choisir({aid})")
        await pg.wait_for_timeout(500)
        await cocher(pg, "input[name=statut][value='vendu']")
        await pg.fill("#montant", "10")
        await cocher(pg, "input[name=paiement][value='espèces']")
        await pg.fill("#email-recu", "client@exemple.fr")
        await pg.click("#form-passage button.principal")
        await pg.wait_for_timeout(2500)
        ok("reçu envoyé à client@exemple.fr" in await pg.text_content("#msg-passage"), "message : reçu envoyé")
        # Le serveur d'e-mail « smtp.invalid » n'existe pas : le reçu passe en échec, et ça se voit
        await pg.wait_for_timeout(1500)
        await pg.evaluate(f"choisir({aid})")
        await pg.wait_for_timeout(1000)
        ok(await pg.locator("#historique [title^='Reçu'] use").count() > 0, "historique : icône de suivi du reçu")
        await pg.evaluate("onglet('reglages')")
        await pg.wait_for_timeout(800)
        ok("échec" in await pg.inner_text("#liste-recus") or "en attente" in await pg.inner_text("#liste-recus"),
           "Réglages : le reçu apparaît dans la liste, avec son statut")

        ok(not violations, f"aucune violation de la CSP {violations[:3]}")
        ok(not erreurs, f"aucune erreur JavaScript {erreurs}")
        await nav.close()


asyncio.run(main())
bilan()
