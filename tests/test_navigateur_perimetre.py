"""
=====================================================================================
 TEST_NAVIGATEUR_PERIMETRE.PY : installation en traçant le périmètre sur la carte
=====================================================================================
Comme un vrai installateur : choix « Tracer le périmètre », recherche de Bourg-Essai pour
centrer la carte, 4 appuis sur la carte pour poser le contour, « Trouver les communes »,
puis fin de l'installation. Seules les adresses à l'intérieur du tracé doivent être
téléchargées, et le contour doit apparaître en pointillés sur la carte du logiciel.

Lancé par lancer_tests.py.
"""
import asyncio
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from playwright.async_api import async_playwright  # noqa: E402
from navigateur import URL as U, code_installation, ouvrir  # noqa: E402
from verif import verifier as ok, bilan  # noqa: E402


async def main():
    async with async_playwright() as p:
        nav, ctx = await ouvrir(p, viewport={"width": 390, "height": 900})
        pg = await ctx.new_page()
        erreurs = []
        pg.on("pageerror", lambda e: erreurs.append(str(e)))
        pg.on("dialog", lambda d: asyncio.ensure_future(d.accept()))

        await pg.goto(U + "/")
        await pg.fill("#code", code_installation())
        await pg.press("#code", "Enter")
        await pg.wait_for_selector("[data-etape='1']:not([hidden])")

        await pg.check("input[name=mode-secteur][value=perimetre]")
        ok(not await pg.is_hidden("#carte-perimetre"), "mode « Tracer le périmètre » : carte affichée")
        await pg.click("[data-etape='1'] [data-suivant]")
        await pg.wait_for_timeout(200)
        ok("Tracez le périmètre" in await pg.text_content("#msg-1"), "impossible d'avancer sans tracé")

        # Centrer la carte sur Bourg-Essai (la recherche ne l'ajoute pas : elle centre)
        await pg.fill("#recherche-commune", "bourg")
        await pg.wait_for_selector("#resultats-communes .res")
        await pg.click("#resultats-communes .res")
        await pg.wait_for_timeout(400)
        ok(await pg.evaluate("carte.getZoom()") == 14, "carte centrée sur la commune choisie")

        # 4 appuis autour du centre de la carte : un carré d'environ 1 km de côté
        boite = await pg.locator("#carte-perimetre").bounding_box()
        cx, cy = boite["x"] + boite["width"] / 2, boite["y"] + boite["height"] / 2
        for dx, dy in [(-110, -110), (110, -110), (110, 110), (-110, 110)]:
            await pg.mouse.click(cx + dx, cy + dy)
            await pg.wait_for_timeout(150)
        ok(await pg.evaluate("points.length") == 4, "4 points posés")
        await pg.click("#pt-annuler")
        ok(await pg.evaluate("points.length") == 3, "« Dernier point » retire le dernier")
        await pg.mouse.click(cx - 110, cy + 110)
        await pg.wait_for_timeout(150)
        await pg.click("#pt-valider")
        await pg.wait_for_function("document.getElementById('msg-1').textContent.startsWith('✔')", timeout=10000)
        communes = await pg.evaluate("communes.map(c => c.nom)")
        ok("Bourg-Essai" in communes, f"communes du périmètre : {communes}")
        ok(await pg.input_value("#caserne") != "", "nom de la caserne proposé")
        await pg.screenshot(path=os.path.join(os.environ.get("CAL_DATA", "."), "perimetre.png"))
        pts = await pg.evaluate("points")

        await pg.click("[data-etape='1'] [data-suivant]")
        await pg.fill("#pompiers", "DURAND A")
        await pg.click("[data-etape='2'] [data-suivant]")
        await pg.click("[data-etape='3'] [data-suivant]")
        for s, v in [("#admin-nom", "DURAND A"), ("#mdp", "la grande echelle rouge"), ("#mdp2", "la grande echelle rouge")]:
            await pg.fill(s, v)
        await pg.click("[data-etape='4'] [data-suivant]")
        ok("Périmètre" in await pg.inner_text("#recap"), "récapitulatif : périmètre tracé")
        await pg.click("[data-etape='5'] [data-suivant]")
        await pg.wait_for_selector("#ouvrir:not([disabled])", timeout=30000)
        imports = await pg.inner_text("#imports")
        ok("hors du périmètre" in imports, f"téléchargement filtré : {imports.splitlines()[0]}")

        await pg.click("#ouvrir")
        await pg.wait_for_url(U + "/")
        await pg.wait_for_function("typeof adresses !== 'undefined' && adresses.length > 0", timeout=15000)
        n = await pg.evaluate("adresses.length")
        dedans = await pg.evaluate("""pts => adresses.every(a => {
            let d = false;
            for (let i = 0, j = pts.length - 1; i < pts.length; j = i++) {
              const [yi, xi] = pts[i], [yj, xj] = pts[j];
              if ((yi > a.lat) !== (yj > a.lat) && a.lon < (xj - xi) * (a.lat - yi) / (yj - yi) + xi) d = !d;
            }
            return d; })""", pts)
        ok(0 < n < 2171 and dedans, f"{n} adresses, toutes à l'intérieur du tracé (Bourg-Essai en compte 2171)")
        ok(await pg.evaluate("Object.values(carte._layers).some(l => l.options && l.options.dashArray)"),
           "contour du périmètre en pointillés sur la carte")
        ok(not erreurs, f"aucune erreur JavaScript {erreurs}")
        await nav.close()


asyncio.run(main())
bilan()
