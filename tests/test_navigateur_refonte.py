"""
=====================================================================================
 TEST_NAVIGATEUR_REFONTE.PY : la nouvelle présentation, dans un vrai navigateur
=====================================================================================
Téléphone, AVEC la politique de sécurité du contenu (CSP) active :
  - menu flottant : le camion roule jusqu'à l'onglet choisi ; aucun emoji dans la page ;
  - fiche de l'adresse sur la carte : passage enregistré sans quitter la carte ;
  - tableau : tournées d'abord, ou rues (choix retenu sur le téléphone) ;
  - statistiques : calendrier des bilans, fenêtre du jour, bordereau imprimable
    (sommes en colonnes de 5 par moyen de paiement) ;
  - plan des rues : téléchargé, puis tournée des « à repasser » en vrais chemins à pied.

Lancé par lancer_tests.py.
"""
import asyncio
import os
import re
import sqlite3
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from playwright.async_api import async_playwright  # noqa: E402
from navigateur import URL as U, DATA, code_installation, ouvrir, cocher  # noqa: E402
from verif import verifier as ok, bilan  # noqa: E402

EMOJI = re.compile("[\U0001F300-\U0001FAFF☀-➿⬀-⯿⏩-⏺️]")


ADMIN = {"nom": "DURAND A", "identifiant": "", "mot_de_passe": "la grande echelle rouge"}   # compte administrateur


async def main():
    async with async_playwright() as p:
        nav, ctx = await ouvrir(p, respecter_csp=True, viewport={"width": 390, "height": 860},
                                geolocation={"latitude": 46.3192, "longitude": 3.2026}, permissions=["geolocation"])
        pg = await ctx.new_page()
        erreurs, violations = [], []
        pg.on("pageerror", lambda e: erreurs.append(str(e)))
        pg.on("console", lambda m: violations.append(m.text) if "Content Security Policy" in m.text else None)
        pg.on("dialog", lambda d: asyncio.ensure_future(d.accept()))

        async def api(methode, url, donnees=None):
            return await pg.evaluate(
                "([m,u,d]) => fetch(u,{method:m,headers:{'Content-Type':'application/json'},"
                "body:d?JSON.stringify(d):undefined}).then(r=>r.status)", [methode, url, donnees])

        async def attendre(expr, essais=80):
            """wait_for_function est interdit par la CSP : on interroge la page en boucle."""
            for _ in range(essais):
                if await pg.evaluate(expr):
                    return True
                await pg.wait_for_timeout(250)
            return False

        await pg.goto(U + "/installation")
        ok(await api("POST", "/api/installation/code", {"code": code_installation()}) == 200, "code d'installation")
        ok(await api("POST", "/api/installation/terminer", dict(
            caserne="Caserne test", titre="", communes=["99001"], pompiers="DURAND A\nMOREAU B",
            paiements=["espèces", "carte", "chèque"], admin=ADMIN)) == 200, "installation")
        ok(await api("POST", "/api/communes/99001/importer") == 200, "adresses téléchargées")
        ok(await api("POST", "/api/tournees", {"nom": "Nord"}) == 200, "une tournée créée")
        await pg.goto(U + "/")
        ok(await attendre("typeof adresses !== 'undefined' && adresses.length > 0"), "page chargée")

        # ---------- Menu flottant et camion ----------
        x0 = await pg.evaluate("camionX")
        await pg.click("nav button[data-o=stats]")
        await pg.wait_for_timeout(700)
        x1, centre = await pg.evaluate("[camionX, (b => b.offsetLeft + b.offsetWidth / 2)(document.querySelector('nav button.actif'))]")
        ok(x1 > x0 and abs(x1 + 17 - centre) < 3, f"le camion roule jusqu'à l'onglet Stats ({x0} → {x1})")
        await pg.click("nav button[data-o=passage]")
        await pg.wait_for_timeout(700)
        ok(await pg.evaluate("document.getElementById('camion').classList.contains('gauche')"), "il se retourne pour repartir à gauche")
        for o in ("carte", "passage", "tableau", "stats", "adresses", "reglages"):
            await pg.click(f"nav button[data-o={o}]")
            await pg.wait_for_timeout(300)
            texte = await pg.evaluate("document.body.innerText")
            ok(not EMOJI.search(texte), f"onglet {o} : aucun emoji, des icônes au trait ({EMOJI.findall(texte)[:5]})")

        # ---------- Fiche de l'adresse sur la carte ----------
        await pg.click("nav button[data-o=carte]")
        aid = await pg.evaluate("adresses.find(a => a.statut === 'pas fait' && a.lat != null && a.type !== 'immeuble').id")
        await pg.evaluate(f"carte.setView([parId.get({aid}).lat, parId.get({aid}).lon], 18); marqueurs.get({aid}).fire('click'); 0")
        await pg.wait_for_selector("#fiche:not([hidden])")
        await cocher(pg, "#fiche input[name=f-statut][value=vendu]")
        await pg.fill("#f-montant", "12")
        await cocher(pg, "#fiche input[name=f-paiement][value=espèces]")
        await pg.click("#fiche [data-fiche=enregistrer]")
        ok(await attendre(f"parId.get({aid}).statut === 'vendu'"), "fiche : vente enregistrée sans quitter la carte")
        ok(await pg.evaluate("document.getElementById('sec-carte').classList.contains('actif')"), "on reste sur la carte")
        # Deux autres ventes, en chèque et en carte, et un refus
        autres = await pg.evaluate("adresses.filter(a => a.statut === 'pas fait' && a.type !== 'immeuble').slice(0, 7).map(a => a.id)")
        for i, (m, pai) in enumerate([("10", "chèque"), ("5", "carte"), ("10", "espèces"), ("10", "espèces"),
                                      ("15", "espèces"), ("20", "espèces")]):
            ok(await api("POST", "/api/passage", dict(adresse_id=autres[i], statut="vendu", calendriers=1, montant=m,
                                                      paiement=pai, vendeur="MOREAU B")) == 200, f"vente {m} € en {pai}")
        await api("POST", "/api/passage", dict(adresse_id=autres[6], statut="repasser", vendeur="MOREAU B"))
        # Ces ventes sont celles de MOREAU B (avec les comptes, le vendeur est la personne connectée :
        # on les lui attribue directement dans la base de ce serveur de test)
        with sqlite3.connect(os.path.join(DATA, "calendrier.db")) as b:
            b.execute(f"UPDATE passages SET vendeur='MOREAU B' WHERE adresse_id IN ({','.join(map(str, autres))})")
        await pg.evaluate("charger()")
        await pg.wait_for_timeout(800)

        # ---------- Tableau : tournées d'abord, ou rues ----------
        await pg.click("nav button[data-o=tableau]")
        await pg.wait_for_timeout(400)
        ok(await pg.text_content(".bascule button.actif") == "Tournées", "tableau : les tournées d'abord")
        await pg.click(".bascule button[data-groupe=rue]")
        await pg.wait_for_timeout(300)
        n_rues = await pg.locator("#tableau-groupes > .groupe").count()
        ok(n_rues > 10, f"tableau par rue : {n_rues} rues")
        await pg.click("#tableau-groupes > .groupe .groupe-tete >> nth=0")
        ok(await pg.locator("#tableau-groupes > .groupe.ouvert .item").count() > 0, "une rue se déplie : ses adresses")
        await pg.reload()
        await attendre("typeof adresses !== 'undefined' && adresses.length > 0")
        await pg.click("nav button[data-o=tableau]")
        await pg.wait_for_timeout(300)
        ok(await pg.text_content(".bascule button.actif") == "Rues", "le choix « Rues » est retenu sur le téléphone")

        # ---------- Statistiques : calendrier, bilan du jour, bordereau ----------
        await pg.click("nav button[data-o=stats]")
        ok(await attendre("document.querySelectorAll('#calendrier [data-jour]').length === 1"), "calendrier : le jour de tournée")
        cellule = await pg.inner_text("#calendrier [data-jour]")
        ok("82" in cellule and "7 cal" in cellule, f"case du jour : montant exact et calendriers ({cellule!r})")
        await pg.click("#calendrier [data-jour]")
        ok(await pg.is_visible("#fenetre-jour"), "fenêtre du bilan du jour")
        pompiers = await pg.evaluate("[...document.querySelectorAll('#fj-corps table')[0].tBodies[0].rows].map(r => r.cells[0].textContent)")
        ok(pompiers[:2] == ["DURAND A", "MOREAU B"], f"remise de caisse par pompier, par ordre alphabétique : {pompiers}")
        await pg.click("#fj-imprimer")
        ok(await pg.is_visible("#fenetre-impression"), "fenêtre « Imprimer le bilan »")
        feuille = await pg.inner_text("#impression .feuille")
        ok("Espèces :" in feuille and "CB :" in feuille and "Chèque :" in feuille and "Signature des agents" in feuille,
           "bordereau : espèces, CB, chèque, signatures")
        colonnes = await pg.evaluate("""[...document.querySelector('#impression .feuille table.colonnes').rows]
                                        .map(r => r.cells[0].textContent.trim())""")
        ok(len(colonnes) == 6 and colonnes[-1].startswith("= 67,00"), f"espèces : 5 sommes en colonne, puis le sous-total ({colonnes})")
        ok("Total espèces : 67,00 €" in feuille and "Total CB : 5,00 €" in feuille and "Total chèque : 10,00 €" in feuille,
           "totaux par moyen de paiement")
        await pg.click("#imp-fermer")
        await pg.click("#fj-fermer")

        # ---------- Plan des rues et tournée des « à repasser » à pied ----------
        await pg.click("nav button[data-o=adresses]")
        await pg.click("#btn-reseau")
        ok(await attendre("document.getElementById('msg-reseau').textContent.startsWith('Plan des rues téléchargé')"),
           f"plan des rues : {await pg.text_content('#msg-reseau')}")
        ok(await attendre("reseau !== null"), "plan des rues chargé sur le téléphone")
        await pg.click("nav button[data-o=carte]")
        await pg.click("#btn-temp")
        await pg.click("#temp-gps")
        ok(await attendre("/à pied/.test(document.getElementById('temp-total').textContent)"),
           f"tournée des « à repasser » : {await pg.text_content('#temp-total')}")
        ok(await pg.is_visible("#temp-effacer"), "bouton « Effacer » visible, au-dessus du menu")

        ok(not violations, f"aucune violation de la CSP {violations[:3]}")
        ok(not erreurs, f"aucune erreur JavaScript {erreurs}")
        await nav.close()


asyncio.run(main())
bilan()
