"""
=====================================================================================
 TEST_XSS.PY : du HTML piégé partout, rien ne doit être interprété
=====================================================================================
Le « XSS » (cross-site scripting) : si quelqu'un tape du code HTML dans un champ (nom de
rue, commentaire, nom de pompier…) et que la page l'insère tel quel, le navigateur des
AUTRES pompiers l'exécuterait. Avec <script> ou <img onerror=…>, ça permet de faire
agir leur téléphone à leur place.

La méthode : on met partout le texte  <i class=pwn>X</i>  (inoffensif, mais repérable).
Si la page l'affiche comme du TEXTE, on voit les caractères « <i class=pwn>X</i> ».
Si elle l'interprète comme du HTML, un élément <i> de classe « pwn » apparaît dans la
page. On compte ces éléments dans chaque onglet : il doit y en avoir ZÉRO partout.
(La protection, dans index.html, est la fonction esc() qui transforme < > & " ' en
codes d'affichage avant toute insertion dans la page.)

Lancé par lancer_tests.py.
"""
import asyncio
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from playwright.async_api import async_playwright  # noqa: E402
from navigateur import URL as U, code_installation, ouvrir  # noqa: E402
from verif import verifier as ok, bilan  # noqa: E402

P = "<i class=pwn>X</i>"


# Le nom du compte administrateur est lui-même piégé : il apparaît comme « Pompier » partout
ADMIN = {"nom": P, "identifiant": "", "mot_de_passe": "la grande echelle rouge"}


async def main():
    async with async_playwright() as p:
        nav, ctx = await ouvrir(p)
        pg = await ctx.new_page()

        # Petit raccourci : envoyer une requête à l'API DEPUIS la page (donc avec ses
        # cookies et la bonne origine), et récupérer le code de réponse.
        async def api(methode, url, donnees=None):
            return await pg.evaluate(
                "([m,u,d]) => fetch(u,{method:m,headers:{'Content-Type':'application/json'},"
                "body:d?JSON.stringify(d):undefined}).then(r=>r.status)", [methode, url, donnees])

        # Installation par l'API (plus rapide que l'assistant, déjà testé ailleurs)
        await pg.goto(U + "/installation")
        ok(await api("POST", "/api/installation/code", {"code": code_installation()}) == 200, "code d'installation accepté")
        ok(await api("POST", "/api/installation/terminer", dict(
            caserne="Caserne test", titre="", communes=["99001"], pompiers="DURAND A", paiements=["espèces"],
            admin=ADMIN)) == 200, "installation")
        ok(await api("POST", "/api/communes/99001/importer") == 200, "adresses téléchargées")

        # Le piège, dans tous les champs qu'un utilisateur peut remplir
        ok(await api("POST", "/api/reglages", {"caserne": P, "titre": P,
                                               "paiements": [P, "espèces"]}) == 200, "réglages piégés acceptés (c'est du texte)")
        ok(await api("POST", "/api/adresse", {"voie": P, "numero": "1", "lat": 46.3183, "lon": 3.1977}) == 200, "adresse piégée")
        aid = await pg.evaluate("fetch('/api/adresses').then(r=>r.json()).then(l=>l.find(a=>a.voie.includes('pwn')).id)")
        ok(await api("POST", "/api/passage", {"adresse_id": aid, "statut": "vendu", "calendriers": 1, "montant": "5",
                                              "paiement": P, "vendeur": P, "commentaire": P}) == 200, "passage piégé")
        ok(await api("POST", "/api/externe", {"nom": P, "prenom": P, "telephone": "0611223344", "adresse": P,
                                              "calendriers": 1, "montant": 5, "paiement": P, "vendeur": P}) == 200,
           "vente hors secteur piégée")
        ok(await api("POST", "/api/entreprise", {"adresse_id": aid, "nom": P, "statut": "vendu", "calendriers": 1,
                                                 "montant": 30, "paiement": P, "vendeur": P, "commentaire": P,
                                                 "contact_nom": P, "contact_prenom": P}) == 200, "entreprise piégée")
        ok(await api("POST", "/api/entreprise", {"adresse": P, "nom": P, "statut": "repasser", "vendeur": P}) == 200,
           "entreprise hors liste piégée")
        ok(await api("POST", "/api/tournees", {"nom": P}) == 200, "tournée piégée (par l'administrateur)")
        tid = await pg.evaluate("fetch('/api/tournees').then(r=>r.json()).then(l=>l[0].id)")
        moi = await pg.evaluate("fetch('/api/moi').then(r=>r.json()).then(m=>m.id)")
        ok(await api("POST", "/api/comptes", {"nom": P + " 2"}) == 200, "compte piégé")
        autre = await pg.evaluate("fetch('/api/comptes').then(r=>r.json()).then(l=>l.find(c=>c.nom.endsWith(' 2')).id)")
        ok(await api("POST", f"/api/tournees/{tid}", {"voies": [{"commune": "Bourg-Essai", "voie": P}],
                                                       "adresses": [aid], "membres": [moi, autre],
                                                       "date_prevue": "2099-01-01"}) == 200,
           "rue piégée dans la tournée, membres piégés (fenêtre « Mes tournées » à l'ouverture)")
        ok(await api("POST", "/api/remerciements/seuil", {"seuil": 1}) == 200, "seuil de remerciement")
        ok(await api("POST", "/api/reglages", {"contact_rgpd": P}) == 200, "contact RGPD piégé")

        # Tour de tous les onglets, en ouvrant aussi la fiche et la bulle de la carte
        await pg.goto(U + "/")
        await pg.wait_for_timeout(1500)
        ok(await pg.is_visible("#fenetre-mes-tournees") and "pwn" in await pg.inner_text("#mt-liste")
           and await pg.evaluate("document.querySelectorAll('.pwn').length") == 0,
           "fenêtre « Mes tournées » : noms affichés comme du texte")
        await pg.click("#mt-fermer")
        for o in ["carte", "passage", "tableau", "stats", "adresses", "reglages"]:
            await pg.evaluate(f"onglet('{o}')")
            await pg.wait_for_timeout(700)
            if o == "passage":
                await pg.evaluate(f"choisir({aid})")
                await pg.wait_for_timeout(700)
                await pg.evaluate("document.querySelector('input[name=mode][value=externe]').click()")
                await pg.wait_for_timeout(400)
                await pg.evaluate("document.querySelector('input[name=mode][value=entreprise]').click()")
                await pg.wait_for_timeout(400)
                await pg.evaluate(f"choisirAdresseEntreprise(parId.get({aid})); $('ent-plusieurs').checked = true; majChoixEntreprise()")
                await pg.wait_for_timeout(300)
            if o == "tableau":
                for vue in ["entreprise", "remercier", ""]:
                    await pg.select_option("#f-type", vue)
                    await pg.wait_for_timeout(600)
                    n = await pg.evaluate("document.querySelectorAll('.pwn').length")
                    ok(n == 0, f"tableau, vue « {vue or 'adresses'} » : {n} élément piégé interprété")
                # Tout déplié, par tournée puis par rue : rues, adresses, logements, entreprises
                for groupe in ["tournee", "rue"]:
                    await pg.evaluate(f"""groupeTableau = '{groupe}'; document.getElementById('btn-tout-deplier').click();
                        adresses.forEach(a => ouverts.add('a:' + a.id)); groupesEntreprises().forEach(g => ouverts.add('e:' + g.dernier.id));
                        ouverts.add('h:'); afficherTableau()""")
                    await pg.wait_for_timeout(600)
                    n = await pg.evaluate("document.querySelectorAll('.pwn').length")
                    ok(n == 0 and "pwn" in await pg.inner_text("#tableau-groupes"),
                       f"tableau déplié par {groupe} : {n} élément piégé interprété (texte affiché tel quel)")
            if o == "stats":
                await pg.wait_for_timeout(800)
                await pg.click("#calendrier [data-jour]")
                await pg.click("#fj-imprimer")
                await pg.wait_for_timeout(400)
                n = await pg.evaluate("document.querySelectorAll('.pwn').length")
                ok(n == 0 and "pwn" in await pg.inner_text("#impression"),
                   f"bilan du jour et bordereau : {n} élément piégé interprété")
                await pg.evaluate("fermerImpression(); fermerJour()")
            if o == "adresses":
                await pg.evaluate("$('filtre-rues').value = ''; afficherRues()")
                await pg.wait_for_timeout(300)
            if o == "reglages":
                await pg.fill("#rgpd-q", "pwn")
                await pg.click("#btn-rgpd-chercher")
                await pg.wait_for_timeout(800)
            if o == "carte":
                # « ; 0 » : openPopup() renvoie un objet Leaflet que Playwright ne sait pas
                # renvoyer à Python ; on renvoie 0 à la place.
                await pg.evaluate(f"carte.setView([46.3183, 3.1977], 19); marqueurs.get({aid}).openPopup(); 0")
                await pg.wait_for_timeout(700)
                await pg.evaluate(f"ouvrirFiche({aid})")
                await pg.wait_for_timeout(500)
                ok(await pg.evaluate("document.querySelectorAll('#fiche .pwn').length") == 0, "fiche de l'adresse : rien d'interprété")
            n = await pg.evaluate("document.querySelectorAll('.pwn').length")
            ok(n == 0, f"onglet « {o} » : {n} élément piégé interprété comme du HTML")
        await pg.evaluate(f"onglet('carte'); $('choix-tournee').value = '{tid}'; $('choix-tournee').dispatchEvent(new Event('change'))")
        await pg.wait_for_timeout(500)
        ok(await pg.evaluate("document.querySelectorAll('.pwn').length") == 0, "menu des tournées : rien d'interprété")
        await pg.goto(U + "/login")
        ok(await pg.evaluate("document.querySelectorAll('.pwn').length") == 0, "page de connexion : rien d'interprété")
        await pg.goto(U + "/confidentialite")
        ok(await pg.evaluate("document.querySelectorAll('.pwn').length") == 0 and "pwn" in await pg.content(),
           "page « Données personnelles » : contact affiché comme du texte")
        await nav.close()


asyncio.run(main())
bilan()
