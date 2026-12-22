"""
=====================================================================================
 TEST_NAVIGATEUR_1COMMUNE.PY : une caserne d'une seule commune, et le mode hors ligne
=====================================================================================
  - Avec une seule commune, la page parle de « Bourg-Essai » (et pas de « Secteur ») ;
  - LE test du mode hors ligne : on coupe le réseau du navigateur, on enregistre un
    passage (il doit être gardé sur le téléphone), on rebranche le réseau, et le passage
    doit arriver tout seul dans la base du serveur.

Lancé par lancer_tests.py.
"""
import asyncio
import os
import sqlite3
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from playwright.async_api import async_playwright  # noqa: E402
from navigateur import URL as U, DATA, code_installation, ouvrir, cocher  # noqa: E402
from verif import verifier as ok, bilan  # noqa: E402

DB = os.path.join(DATA, "calendrier.db")   # la base du serveur de test, lue directement


async def main():
    async with async_playwright() as p:
        nav, ctx = await ouvrir(p, viewport={"width": 390, "height": 860})
        pg = await ctx.new_page()
        erreurs = []
        pg.on("pageerror", lambda e: erreurs.append(str(e)))

        # Installation express : une commune, deux pompiers, paiements par défaut
        await pg.goto(U + "/")
        await pg.fill("#code", code_installation())
        await pg.press("#code", "Enter")
        await pg.wait_for_selector("[data-etape='1']:not([hidden])")
        await pg.fill("#recherche-commune", "bourg-essai")
        await pg.wait_for_selector("#resultats-communes .res")
        await pg.click("#resultats-communes .res")
        await pg.click("[data-etape='1'] [data-suivant]")
        await pg.fill("#pompiers", "DURAND A\nMOREAU B")
        await pg.click("[data-etape='2'] [data-suivant]")
        await pg.click("[data-etape='3'] [data-suivant]")
        for s, v in [("#admin-nom", "DURAND A"), ("#mdp", "la grande echelle rouge"), ("#mdp2", "la grande echelle rouge")]:
            await pg.fill(s, v)
        await pg.click("[data-etape='4'] [data-suivant]")
        await pg.wait_for_selector("[data-etape='5']:not([hidden])")
        await pg.click("[data-etape='5'] [data-suivant]")
        await pg.wait_for_selector("#ouvrir:not([disabled])", timeout=30000)
        await pg.click("#ouvrir")
        await pg.wait_for_url(U + "/")
        await pg.wait_for_function("document.getElementById('resume').textContent.includes('adresses')", timeout=15000)

        # Libellés avec le nom de la commune
        ok((await pg.text_content("label:has(input[value=secteur]) span")).strip() == "Bourg-Essai", "1 commune : bouton « Bourg-Essai »")
        ok((await pg.text_content("label:has(input[value=externe]) span")).strip() == "Achat hors de Bourg-Essai", "« Achat hors de Bourg-Essai »")
        await pg.evaluate("onglet('passage')")
        await pg.fill("#recherche", "5 allee des dahlias")
        await pg.wait_for_timeout(300)
        lib = (await pg.text_content("#resultats .res")).strip()
        ok("·" not in lib, f"libellé sans le nom de la commune (inutile s'il n'y en a qu'une) : « {lib} »")
        await pg.click("#resultats .res")
        await pg.wait_for_timeout(300)

        # ---------------- Hors ligne ----------------
        await ctx.set_offline(True)              # comme passer en mode avion
        await cocher(pg, "input[name=statut][value='vendu']")
        await pg.fill("#montant", "10")
        await cocher(pg, "input[name=paiement][value='espèces']")
        await pg.click("#form-passage button.principal")
        await pg.wait_for_timeout(800)
        ok("Pas de réseau" in await pg.text_content("#msg-passage"), "hors ligne : passage gardé sur le téléphone")

        await ctx.set_offline(False)             # retour du réseau
        # Le navigateur prévient la page par l'évènement « online » ; on le déclenche
        # nous-mêmes pour ne pas dépendre du délai de détection de Chromium.
        await pg.evaluate("window.dispatchEvent(new Event('online'))")
        await pg.wait_for_timeout(1500)
        n = sqlite3.connect(DB).execute("select count(*) from passages").fetchone()[0]
        ok(n == 1, "retour du réseau : passage envoyé tout seul, une seule fois")

        await pg.evaluate("onglet('stats')")
        await pg.wait_for_timeout(800)
        ok("taux d'acceptation à Bourg-Essai" in await pg.inner_text("#kpi"), "stats : « taux d'acceptation à Bourg-Essai »")
        ok(not erreurs, f"aucune erreur JavaScript {erreurs}")
        await nav.close()


asyncio.run(main())
bilan()
