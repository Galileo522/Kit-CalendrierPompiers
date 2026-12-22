"""
=====================================================================================
 TEST_NAVIGATEUR_TERRAIN.PY : entreprises, tournées, remerciements, RGPD dans la page
=====================================================================================
Dans un vrai navigateur, AVEC la politique de sécurité du contenu (CSP) active :
  - passage en entreprise (une, puis une deuxième à la même adresse) ;
  - maison conviviale ;
  - tournée créée par l'administrateur, puis choisie en haut de l'écran : la carte, la
    recherche et le tableau n'affichent plus qu'elle ;
  - seuil de remerciement et filtre « À remercier » ;
  - position estimée d'une adresse ajoutée à la main ;
  - données personnelles : recherche et effacement d'une personne ;
  - simple pompier : la gestion des tournées est grisée.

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

        async def attendre(expr, essais=60):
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
            paiements=["espèces", "carte"], admin=ADMIN)) == 200, "installation")
        ok(await api("POST", "/api/communes/99001/importer") == 200, "adresses téléchargées")
        await pg.goto(U + "/")
        ok(await attendre("typeof adresses !== 'undefined' && adresses.length > 0"), "page chargée")
        total = await pg.evaluate("adresses.length")

        # ---------- Passage en entreprise ----------
        await pg.click("nav button[data-o=passage]")
        await cocher(pg, "input[name=mode][value=entreprise]")
        ok(await pg.is_visible("#form-entreprise") and not await pg.is_visible("#form-passage"),
           "mode « Entreprise » : son formulaire remplace celui des habitants")
        await pg.fill("#ent-recherche", "5 dahlias")
        await pg.wait_for_selector("#ent-resultats .res")
        await pg.click("#ent-resultats .res")
        aid = await pg.evaluate("entSelection.id")
        await pg.fill("#ent-nom", "Boulangerie du centre")
        await cocher(pg, "input[name=statut-ent][value=vendu]")
        await pg.fill("#ent-montant", "30")
        await cocher(pg, "input[name=paiement-ent][value=carte]")
        await pg.click("#form-entreprise button.principal")
        ok(await attendre("document.getElementById('msg-entreprise').textContent.startsWith('Envoyé')"),
           f"entreprise enregistrée : {await pg.text_content('#msg-entreprise')}")
        ok(await pg.evaluate(f"parId.get({aid}).statut") == "vendu", "son point passe au vert")
        # Deuxième entreprise à la même adresse : case « plusieurs »
        await pg.fill("#ent-recherche", "5 dahlias")
        await pg.wait_for_selector("#ent-resultats .res")
        await pg.click("#ent-resultats .res")
        await pg.check("#ent-plusieurs")
        await pg.select_option("#ent-choix", "+")
        await pg.fill("#ent-nom", "Garage")
        await cocher(pg, "input[name=statut-ent][value=repasser]")
        await pg.click("#form-entreprise button.principal")
        ok(await attendre(f"parId.get({aid}).statut === 'repasser'"), "deux entreprises, l'une à repasser : point orange")
        ok("Garage" in await pg.inner_text("#liste-entreprises"), "liste des entreprises à jour")

        # ---------- Maison conviviale ----------
        await cocher(pg, "input[name=mode][value=secteur]")
        autre = await pg.evaluate(f"adresses.find(a => a.id !== {aid} && a.lat != null && a.voie !== 'Allee des Dahlias').id")
        await pg.evaluate(f"choisir({autre})")
        await pg.wait_for_timeout(400)
        await pg.check("#conviviale")
        await cocher(pg, "input[name=statut][value=repasser]")
        await pg.click("#form-passage button.principal")
        ok(await attendre(f"parId.get({autre}).conviviale === 1"), "maison conviviale enregistrée")
        await pg.click("nav button[data-o=tableau]")
        # Le tableau est regroupé par tournée puis par rue (ou par rue seulement) : on déplie tout
        # (pas encore de tournée : le tableau est par rue, sans le choix Tournées / Rues)
        ok(await pg.is_hidden(".bascule"), "sans tournée : tableau par rue")
        await pg.select_option("#f-type", "conviviale")
        await pg.evaluate(f"ouverts.add('r:' + cleRue(parId.get({autre}).commune, parId.get({autre}).voie)); ouverts.add('a:{autre}'); afficherTableau()")
        ok("conviviale" in await pg.inner_text("#tableau-groupes") and "1 rue(s) · 1 adresse(s)" in await pg.text_content("#info-tableau"),
           f"tableau : filtre « Maisons conviviales » ({await pg.text_content('#info-tableau')})")
        ok(await pg.is_visible(f"[data-saisir='{autre}']"), "tableau : adresse dépliée, bouton « Saisir sur la carte »")
        await pg.select_option("#f-type", "entreprise")
        await pg.click("#btn-tout-deplier")
        ok("Boulangerie du centre" in await pg.inner_text("#tableau-groupes"), "tableau : vue « Entreprises »")
        await pg.select_option("#f-type", "")

        # ---------- Tournée (l'installateur est administrateur) ----------
        await pg.click("nav button[data-o=adresses]")
        await pg.wait_for_timeout(500)
        ok(not await pg.evaluate("document.getElementById('tournees-edition').classList.contains('verrouille')"),
           "administrateur : gestion des tournées accessible")
        await pg.fill("#nouvelle-tournee", "Nord")
        await pg.click("#btn-creer-tournee")
        ok(await attendre("tournees.length === 1"), "tournée « Nord » créée")
        await pg.fill("#filtre-rues", "dahlias")
        await pg.wait_for_selector("#liste-rues input[type=checkbox]")
        await pg.check("#liste-rues input[type=checkbox]")
        await pg.fill("#recherche-adresse-tournee", str(await pg.evaluate(f"libelle(parId.get({autre}))")))
        await pg.wait_for_selector("#resultats-adresse-tournee [data-ajouter-adr]")
        await pg.click(f"#resultats-adresse-tournee [data-ajouter-adr='{autre}']")
        await pg.click("#btn-enregistrer-tournee")
        ok(await attendre("tournees[0].voies.length === 1 && tournees[0].adresses.length === 1"),
           "rue entière + adresse précise enregistrées")
        n_dahlias = await pg.evaluate("adresses.filter(a => a.voie === 'Allee des Dahlias').length")
        ok(await pg.is_visible("#choix-tournee"), "choix de la tournée affiché en haut de l'écran")
        tid = await pg.evaluate("String(tournees[0].id)")
        await pg.select_option("#choix-tournee", tid)
        await pg.wait_for_timeout(300)
        visibles = await pg.evaluate("[...marqueurs.values()].filter(m => carte.hasLayer(m)).length")
        ok(visibles == n_dahlias + 1, f"carte : seulement la tournée ({visibles} points sur {total})")
        ok(f"/{n_dahlias + 1} adresses" in await pg.text_content("#resume"), "en-tête : avancement de la tournée")
        await pg.click("nav button[data-o=tableau]")
        await pg.select_option("#f-type", "")
        info = await pg.text_content("#info-tableau")
        # 2 rues : l'allée entière et la rue de l'adresse précise ; les 2 entreprises de l'allée en plus
        ok(info.startswith("2 rue(s)") and f"{n_dahlias + 1 + 2} adresse(s) et entreprise(s) dans « Nord »" in info,
           f"tableau : la tournée seulement ({info})")
        ok(await pg.evaluate("[...document.querySelectorAll('#tableau-groupes > .groupe.tournee')].length") == 1,
           "tableau : regroupé par tournée")
        await pg.click("nav button[data-o=stats]")
        await pg.wait_for_timeout(800)
        ok(await pg.is_visible("#bloc-stats-tournees") and "Nord" in await pg.text_content("#t-tournees"),
           "statistiques : avancement par tournée")
        await pg.select_option("#choix-tournee", "")

        # ---------- Remerciements ----------
        await pg.click("nav button[data-o=adresses]")
        await pg.fill("#seuil", "20")
        await pg.click("#btn-seuil")
        ok(await attendre("seuilRemerciement === 20"), "seuil de remerciement réglé")
        await pg.click("nav button[data-o=tableau]")
        await pg.select_option("#f-type", "remercier")
        ok(await attendre("document.getElementById('info-tableau').textContent.startsWith('1 à remercier')"),
           f"filtre « À remercier » : {await pg.text_content('#info-tableau')}")
        ok("Boulangerie du centre" in await pg.inner_text("#tableau"), "l'entreprise de 30 € est à remercier")
        await pg.select_option("#f-type", "")

        # ---------- Position estimée d'une adresse ajoutée à la main ----------
        await pg.click("nav button[data-o=adresses]")
        await pg.fill("#ajout-voie", "Allee des Dahlias")
        await pg.fill("#ajout-numero", "7")
        await pg.press("#ajout-numero", "Tab")
        ok("Position estimée" in await pg.text_content("#msg-ajout"), f"position estimée : {await pg.text_content('#msg-ajout')}")

        # ---------- Données personnelles ----------
        ok(await api("POST", "/api/externe", dict(nom="Zéphyrin", prenom="Hortense", telephone="0612345678",
                                                  calendriers=1, montant="10", paiement="carte",
                                                  vendeur="DURAND A")) == 200, "achat hors secteur nommé")
        await pg.click("nav button[data-o=reglages]")
        await pg.wait_for_timeout(500)
        await pg.fill("#rgpd-q", "06 12 34 56 78")
        await pg.click("#btn-rgpd-chercher")
        ok(await attendre("rgpdTrouves.length === 1"), "recherche par téléphone : 1 élément")
        ok("Hortense" in await pg.inner_text("#rgpd-resultats"), "résultat affiché")
        await pg.click("#btn-rgpd-effacer")
        ok(await attendre("document.getElementById('msg-rgpd').className === 'msg ok'"), "données effacées")
        await pg.click("#btn-rgpd-chercher")
        ok(await attendre("document.getElementById('msg-rgpd').textContent.startsWith('0 élément')"), "plus rien trouvé")

        # ---------- Un simple pompier : réglages réservés invisibles ----------
        await pg.click("nav button[data-o=reglages]")
        await pg.wait_for_timeout(500)
        await pg.fill("#nouveau-compte", "PETIT C")
        await pg.click("#btn-creer-compte")
        ok(await attendre("document.querySelector('#compte-provisoire code')"), "compte créé, mot de passe provisoire affiché")
        provisoire = await pg.evaluate("[...document.querySelectorAll('#compte-provisoire code')].map(c => c.textContent)")
        ok(provisoire[0] == "petit.c", f"identifiant proposé : {provisoire[0]}")
        await pg.click("#form-deconnexion button")
        await pg.wait_for_url("**/login")
        await pg.fill("#identifiant", provisoire[0])
        await pg.fill("#mdp", provisoire[1])
        await pg.click("form button")
        await pg.wait_for_url("**/mot-de-passe")
        ok(True, "mot de passe provisoire : page de choix du mot de passe")
        await pg.fill("#nouveau", "les camions rouges du samedi")
        await pg.fill("#confirmation", "les camions rouges du samedi")
        await pg.click("form button")
        await pg.wait_for_url(U + "/")
        ok(await attendre("typeof adresses !== 'undefined' && adresses.length > 0"), "pompier connecté")
        await pg.click("nav button[data-o=adresses]")
        await pg.wait_for_timeout(500)
        ok(not await pg.is_visible("#tournees-edition") and not await pg.is_visible("#btn-vider"),
           "pompier : gestion des tournées et « Tout effacer » invisibles")
        await pg.click("nav button[data-o=reglages]")
        await pg.wait_for_timeout(500)
        ok(not await pg.is_visible("#bloc-comptes") and await pg.is_visible("#bloc-compte"),
           "pompier : « Mon compte » visible, « Comptes » invisible")
        await pg.click("nav button[data-o=adresses]")
        await pg.wait_for_timeout(300)
        ok("Nord" in await pg.inner_text("#tournees-resume"), "verrouillé : le résumé des tournées reste visible")

        ok(not violations, f"aucune violation de la CSP {violations[:3]}")
        ok(not erreurs, f"aucune erreur JavaScript {erreurs}")
        await nav.close()


asyncio.run(main())
bilan()
