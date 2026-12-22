"""
=====================================================================================
 TEST_COMPTES.PY : comptes nominatifs, droits, sessions, tournées affectées, notifications
=====================================================================================
Un compte par pompier, deux rôles.
  - l'assistant crée l'administrateur et un compte provisoire par pompier ;
  - mot de passe provisoire à remplacer à la première connexion ;
  - sessions gardées sur le serveur : déconnexion réelle, révocation, désactivation ;
  - limite d'essais par compte : un pompier qui se trompe ne bloque pas les autres ;
  - droits : un pompier saisit dans SES tournées, voit les stats générales et ses chiffres,
    annule ses saisies pendant 15 minutes ; export, bilans, comptes : administrateur ;
  - le vendeur est toujours la personne connectée ;
  - tournées : membres, date prévue, notification (Web Push simulé) ;
  - contrôles divers (plan des rues sans coordonnées, 48 h, positions, chiffrement, RGPD).

Lancer : python tests/test_comptes.py
"""
import io
import os
import sqlite3
import sys
import tempfile
import zipfile
from datetime import datetime, timedelta

os.environ["CAL_DATA"] = tempfile.mkdtemp(prefix="calendrier-comptes-")
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import serveur_simule as S  # noqa: E402
from serveur_simule import verifier as ok  # noqa: E402

A = S.A
A.app.config["PUSH_SYNCHRONE"] = True
ENVOIS = []                                    # notifications « envoyées » (imitation)
REPONSE_PUSH = [201]


def faux_envoyer_push(abonnement, donnees, contact):
    ENVOIS.append((abonnement["endpoint"], donnees, contact))
    return REPONSE_PUSH[0]


A.envoyer_push = faux_envoyer_push
base = lambda: sqlite3.connect(A.DB)  # noqa: E731

# ---------------------------------------------------------------------------------
print("— Installation : administrateur + un compte provisoire par pompier —")
# ---------------------------------------------------------------------------------
adm = S.client()
r = S.installer(adm, pompiers=["Alice Martin", "Bruno Petit", "Chloé Durand", "Responsable Test"])
ok(r.status_code == 200, f"installation ({r.status_code} {r.json})")
comptes = {c["nom"]: c for c in r.json["comptes"]}
ok(sorted(comptes) == ["Alice Martin", "Bruno Petit", "Chloé Durand"],
   "un compte par pompier, pas de doublon pour l'administrateur (dans la liste)")
ok(comptes["Chloé Durand"]["identifiant"] == "chloe.durand", "identifiant sans accents : chloe.durand")
ok(len(comptes["Alice Martin"]["mot_de_passe"]) == 14, "mot de passe provisoire de 12 caractères + 2 tirets")
ok(adm.get("/api/moi").json["role"] == "admin", "l'installateur sort connecté en administrateur")
ok(not os.path.exists(A.CODE_INSTALLATION), "code d'installation supprimé")
adm.post("/api/communes/99001/importer")
ok(adm.get("/installation").status_code == 302, "assistant fermé une fois installé")

# ---------------------------------------------------------------------------------
print("— Connexion, mot de passe provisoire —")
# ---------------------------------------------------------------------------------
alice = S.client()
r = S.connecter(alice, "alice.martin", "faux-mot-de-passe")
ok(r.status_code == 200 and "incorrect" in r.data.decode(), "mauvais mot de passe : refusé")
r = S.connecter(alice, "ALICE.MARTIN", comptes["Alice Martin"]["mot_de_passe"])
ok(r.status_code == 302, "identifiant insensible aux majuscules")
ok(alice.get("/").status_code == 302 and "/mot-de-passe" in alice.get("/").location,
   "mot de passe provisoire : la page renvoie vers le choix du mot de passe")
r = alice.get("/api/adresses")
ok(r.status_code == 403 and r.json.get("changer"), "…et l'API attend le changement")
for mdp, attendu in [("court", "10 caractères"), ("motdepasse123", "courant"), ("alice martin 2026", "nom"),
                     ("aaaaaaaaaaaa", "courant")]:
    r = alice.post("/mot-de-passe", data={"nouveau": mdp, "confirmation": mdp})
    ok(attendu in r.data.decode(), f"mot de passe refusé : « {mdp} » ({attendu})")
r = alice.post("/mot-de-passe", data={"nouveau": S.MDP_POMPIER, "confirmation": "autre chose encore"})
ok("identiques" in r.data.decode(), "confirmation différente : refusé")
r = alice.post("/mot-de-passe", data={"nouveau": S.MDP_POMPIER, "confirmation": S.MDP_POMPIER})
ok(r.status_code == 302 and alice.get("/api/adresses").status_code == 200, "mot de passe choisi : accès ouvert")
ok(base().execute("SELECT doit_changer FROM utilisateurs WHERE identifiant='alice.martin'").fetchone()[0] == 0,
   "plus de mot de passe provisoire")
class Installation:                      # même forme que la réponse de l'assistant
    json = {"comptes": list(comptes.values())}


bruno = S.pompier(Installation, "Bruno Petit")
ok(bruno.get("/api/moi").json["nom"] == "Bruno Petit", "Bruno connecté")

# ---------------------------------------------------------------------------------
print("— Cookie et sessions côté serveur —")
# ---------------------------------------------------------------------------------
nom_cookie = A.app.config["SESSION_COOKIE_NAME"]
ok(nom_cookie == "calendrier", f"nom du cookie en local : {nom_cookie} (en HTTPS : __Host-calendrier)")
copie = alice.get_cookie(nom_cookie).value
autre = S.client()
autre.set_cookie(nom_cookie, copie, domain="localhost")
ok(autre.get("/api/moi").status_code == 200, "cookie copié : valable tant que la session existe")
alice.post("/logout")
ok(autre.get("/api/moi").status_code == 401, "après déconnexion, le cookie copié ne sert plus")
ok(alice.get("/logout").status_code == 405, "déconnexion en GET refusée (lien piégé)")
S.connecter(alice, "alice.martin", S.MDP_POMPIER)
alice2 = S.client()
S.connecter(alice2, "alice.martin", S.MDP_POMPIER)
alice.post("/api/moi/deconnecter-partout")
ok(alice.get("/api/moi").status_code == 200 and alice2.get("/api/moi").status_code == 401,
   "« déconnecter mes autres appareils »")
S.connecter(alice2, "alice.martin", S.MDP_POMPIER)
r = alice.post("/api/moi/mot-de-passe", json={"ancien": "faux", "nouveau": "une autre phrase", "confirmation": "une autre phrase"})
ok(r.status_code == 400, "changement de mot de passe : l'ancien est vérifié")
r = alice.post("/api/moi/mot-de-passe", json={"ancien": S.MDP_POMPIER, "nouveau": "une autre phrase", "confirmation": "une autre phrase"})
ok(r.status_code == 200 and alice2.get("/api/moi").status_code == 401 and alice.get("/api/moi").status_code == 200,
   "nouveau mot de passe : les autres appareils sont déconnectés, pas celui-ci")

# ---------------------------------------------------------------------------------
print("— Limite d'essais par compte (Wi-Fi de la caserne) —")
# ---------------------------------------------------------------------------------
A.ECHECS.clear()
ip = {"REMOTE_ADDR": "203.0.113.7"}
for _ in range(5):
    S.client().post("/login", data={"identifiant": "chloe.durand", "mdp": "faux"}, environ_base=ip)
r = S.client().post("/login", data={"identifiant": "chloe.durand", "mdp": comptes["Chloé Durand"]["mot_de_passe"]}, environ_base=ip)
ok(r.status_code == 429, "5 erreurs sur un compte depuis une IP : ce compte est bloqué 15 min")
r = S.client().post("/login", data={"identifiant": "alice.martin", "mdp": "une autre phrase"}, environ_base=ip)
ok(r.status_code == 302, "mais un autre pompier de la même IP se connecte normalement")
r = S.client().post("/login", data={"identifiant": "inconnu", "mdp": "x"})
ok(r.status_code == 200 and "Identifiant ou mot de passe incorrect" in r.data.decode(),
   "identifiant inconnu : même message (on ne devine pas les identifiants)")
# Essais venus d'ailleurs sur le compte d'Alice : son téléphone habituel n'est pas bloqué
A.ECHECS.clear()
for i in range(4):
    for _ in range(5):
        S.client().post("/login", data={"identifiant": "alice.martin", "mdp": "faux"}, environ_base={"REMOTE_ADDR": f"198.51.100.{i}"})
ok(S.connecter(S.client(), "alice.martin", "une autre phrase").status_code == 429,
   "20 erreurs venues de plusieurs IP : appareil inconnu bloqué")
ok(S.connecter(alice, "alice.martin", "une autre phrase").status_code == 302, "…mais le téléphone habituel d'Alice se connecte")
voleur = S.client()
voleur.set_cookie(A.COOKIE_APPAREIL, alice.get_cookie(A.COOKIE_APPAREIL).value)
ok(voleur.get("/api/moi").status_code == 401, "le cookie d'appareil seul ne connecte pas")
ok(S.connecter(voleur, "bruno.petit", "x").status_code == 200, "…et ne vaut que pour son compte")
for _ in range(5):
    S.connecter(voleur, "alice.martin", "faux")
ok(S.connecter(voleur, "alice.martin", "une autre phrase").status_code == 429, "…avec 5 essais au plus")
faux = S.client()
faux.set_cookie(A.COOKIE_APPAREIL, "invente.par.un.pirate")
ok(S.connecter(faux, "alice.martin", "une autre phrase").status_code == 429, "cookie d'appareil inventé : ignoré")
A.ECHECS.clear()
for i in range(A.MAX_CLES_ECHECS + 5):
    A.noter_echec(f"x{i}")
A.noter_echec("cible")
ok(len(A.ECHECS) == A.MAX_CLES_ECHECS and "cible" in A.ECHECS and "x0" not in A.ECHECS,
   "mémoire bornée : les plus anciennes clés sont oubliées, jamais toutes d'un coup")
A.ECHECS.clear()
with A.app.test_request_context(environ_base={"REMOTE_ADDR": "2001:db8:1:2:3:4:5:6"}):
    ok(A.cle_ip() == "2001:db8:1:2::/64", "IPv6 : comptée par préfixe /64")

# ---------------------------------------------------------------------------------
print("— Droits : ce que voit et fait un pompier —")
# ---------------------------------------------------------------------------------
for m, u in [("get", "/export.xlsx"), ("get", "/api/bilan"), ("get", "/api/comptes"), ("post", "/api/comptes"),
             ("post", "/api/tournees"), ("post", "/api/reglages"), ("post", "/api/vider"), ("get", "/api/recus"),
             ("post", "/api/rgpd/recherche"), ("delete", "/api/adresse/1")]:
    r = getattr(bruno, m)(u, json={}) if m != "get" else bruno.get(u)
    ok(r.status_code == 403, f"pompier : {m.upper()} {u} → 403")
ok(adm.get("/export.xlsx").status_code == 200, "administrateur : export")
ok(bruno.get("/api/reglages").json["courriel"] is None, "pompier : réglages de la boîte mail non transmis")

# Le vendeur est toujours la personne connectée
r = bruno.post("/api/passage", json={"adresse_id": 1, "statut": "vendu", "calendriers": 1, "montant": 10,
                                     "paiement": "espèces", "vendeur": "Alice Martin"})
ok(r.status_code == 200 and r.json["passages"][0]["vendeur"] == "Bruno Petit",
   "« vendeur » envoyé par le téléphone ignoré : c'est Bruno")
pid_bruno = r.json["passages"][0]["id"]
r = alice.post("/api/externe", json={"nom": "Durand", "prenom": "Marie", "telephone": "0612345678", "calendriers": 1,
                                     "montant": 10, "paiement": "espèces"})
vid_alice = r.json["vente"]["id"]
v = next(x for x in bruno.get("/api/externes").json if x["id"] == vid_alice)
ok(v["telephone"] == "" and v["nom"] == "" and v["montant"] == 10 and v.get("masque"),
   "vente d'un collègue : montant visible, acheteur masqué")
ok(v["vendeur"] == A.COLLEGUE, "…et le nom du vendeur aussi (pas de total par collègue à refaire)")
ok(alice.get("/api/externes").json[0]["vendeur"] == "Alice Martin", "ses propres ventes gardent son nom")
rejeu = {"nom": "Durand", "prenom": "Marie", "calendriers": 1, "montant": 10, "paiement": "espèces", "uid": "rejeu-0001"}
alice.post("/api/externe", json=rejeu)
ok(alice.post("/api/externe", json=rejeu).json["deja"], "saisie renvoyée par son auteur : pas de doublon")
r = bruno.post("/api/externe", json={"uid": "rejeu-0001"})
ok(r.status_code == 409 and "Durand" not in r.get_data(as_text=True), "saisie d'une collègue rejouée : refusée, rien de révélé")
rejeu = {"statut": "vendu", "nom": "Atelier", "adresse": "ZA Sud", "calendriers": 1, "montant": 5, "paiement": "espèces",
         "contact_nom": "Lenoir", "uid": "rejeu-0002"}
alice.post("/api/entreprise", json=rejeu)
r = bruno.post("/api/entreprise", json={"uid": "rejeu-0002"})
ok(r.status_code == 409 and "Lenoir" not in r.get_data(as_text=True), "…pareil pour une entreprise")
for nom, corps in [("liste au lieu d'un objet", [1]), ("calendriers infinis", {"adresse_id": 1, "statut": "vendu", "calendriers": float("inf")}),
                   ("montant non numérique", {"adresse_id": 1, "statut": "vendu", "calendriers": 1, "montant": float("nan"), "paiement": "espèces"}),
                   ("numéro d'adresse immense", {"adresse_id": 10**30, "statut": "repasser"})]:
    ok(bruno.post("/api/passage", json=corps).status_code == 400, f"saisie anormale ({nom}) : message clair, pas d'erreur interne")
ok(bruno.post("/api/passage", json={"adresse_id": 5, "statut": "repasser", "commentaire": 12}).status_code == 200, "commentaire numérique : accepté")
ok(bruno.get(f"/api/adresse/{10**30}/passages").status_code == 400, "numéro immense dans l'adresse de la page : 400")
ok(alice.get("/api/externes").json[-1]["telephone"] == "0612345678", "…visible pour celle qui l'a faite")
ok(adm.get("/api/externes").json[-1]["telephone"] == "0612345678", "…et pour l'administrateur")
r = alice.post("/api/entreprise", json={"statut": "vendu", "nom": "Garage", "adresse": "ZA Nord", "calendriers": 1,
                                       "montant": 20, "paiement": "carte", "contact_tel": "0102030405"})
ok(next(x for x in bruno.get("/api/entreprises").json if x["nom"] == "Garage")["contact_tel"] == "",
   "contact d'entreprise d'un collègue masqué")
s = bruno.get("/api/stats").json
ok([x["pompier"] for x in s["par_pompier"]] == ["Bruno Petit"], "stats : un pompier ne voit que ses chiffres")
ok({x["pompier"] for x in adm.get("/api/stats").json["par_pompier"]} == {"Alice Martin", "Bruno Petit"},
   "l'administrateur voit tout le monde")
ok(bruno.get("/api/remerciements").json["lignes"] == [], "liste « à remercier » réservée à l'administrateur")

# Suppression : les siennes pendant 15 minutes
ok(bruno.delete(f"/api/externe/{vid_alice}").status_code == 403, "supprimer la vente d'une collègue : refusé")
ok(bruno.delete(f"/api/passage/{pid_bruno}").status_code == 200, "annuler sa propre saisie tout de suite : permis")
r = bruno.post("/api/passage", json={"adresse_id": 2, "statut": "vendu", "calendriers": 1, "montant": 10, "paiement": "espèces"})
pid = r.json["passages"][0]["id"]
vieux = (datetime.now() - timedelta(minutes=16)).strftime("%Y-%m-%d %H:%M:%S")
with base() as b:
    b.execute("UPDATE passages SET recu_le=? WHERE id=?", (vieux, pid))
ok(bruno.delete(f"/api/passage/{pid}").status_code == 403, "après 15 minutes : seul l'administrateur supprime")
ok(adm.delete(f"/api/passage/{pid}").status_code == 200, "…et il le peut")
j = [x for x in base().execute("SELECT action, utilisateur FROM journal WHERE action='suppression passage'")]
ok(("suppression passage", "Responsable Test") in j and ("suppression passage", "Bruno Petit") in j,
   "le journal dit qui a supprimé")

# ---------------------------------------------------------------------------------
print("— Tournées : membres, date prévue, saisie dans ses tournées —")
# ---------------------------------------------------------------------------------
ids = dict(base().execute("SELECT nom, id FROM utilisateurs"))
t1 = adm.post("/api/tournees", json={"nom": "Tournée Nord"}).json["id"]
a10 = base().execute("SELECT id, commune, voie FROM adresses WHERE id=10").fetchone()
adm.post(f"/api/tournees/{t1}", json={"voies": [{"commune": a10[1], "voie": a10[2]}]})
r = bruno.post("/api/passage", json={"adresse_id": 10, "statut": "repasser"})
ok(r.status_code == 200, "tournée sans membre : ouverte à tous")
# Bruno s'abonne aux notifications
r = bruno.post("/api/push/abonnement", json={"endpoint": "https://fcm.googleapis.com/fcm/send/abc", "keys": {
    "p256dh": "B" + "x" * 86, "auth": "y" * 22}})
ok(r.status_code == 200, "abonnement aux notifications enregistré")
ok(bruno.post("/api/push/abonnement", json={"endpoint": "http://pas-https/x", "keys": {"p256dh": "x" * 20, "auth": "y" * 20}}).status_code == 400,
   "abonnement invalide (pas en HTTPS) : refusé")
for u, permis in [("https://web.push.apple.com/QOx", 200), ("https://updates.push.services.mozilla.com/wpush/v2/x", 200),
                  ("https://192.168.1.1/admin", 400), ("https://127.0.0.1/x", 400), ("https://exemple.net/x", 400),
                  ("https://fcm.googleapis.com.exemple.net/x", 400), ("https://fcm.googleapis.com@exemple.net/x", 400),
                  ("https://fauxpush.apple.com.exemple.net/x", 400), ("https://fcm.googleapis.com:8443/x", 400)]:
    r = adm.post("/api/push/abonnement", json={"endpoint": u, "keys": {"p256dh": "B" + "x" * 86, "auth": "y" * 22}})
    ok(r.status_code == permis, f"notifications vers {u} : {'acceptées' if permis == 200 else 'refusées'}")
    adm.delete("/api/push/abonnement", json={"endpoint": u})
ENVOIS.clear()
r = adm.post(f"/api/tournees/{t1}", json={"membres": [ids["Alice Martin"], ids["Bruno Petit"]], "date_prevue": "2026-12-27"})
t = next(x for x in r.json["tournees"] if x["id"] == t1)
ok([m["nom"] for m in t["membres"]] == ["Alice Martin", "Bruno Petit"] and t["date_prevue"] == "2026-12-27",
   "membres et date prévue enregistrés")
ok(len(ENVOIS) == 1 and ENVOIS[0][1]["titre"] == "Votre tournée : Tournée Nord"
   and "dimanche 27/12" in ENVOIS[0][1]["corps"] and "Alice Martin" in ENVOIS[0][1]["corps"],
   f"notification au membre abonné : {ENVOIS[:1]}")
ok(ENVOIS[0][1]["url"] == f"/?tournee={t1}", "la notification ouvre la tournée")
ENVOIS.clear()
adm.post(f"/api/tournees/{t1}", json={"membres": [ids["Alice Martin"], ids["Bruno Petit"]]})
ok(not ENVOIS, "pas de nouvelle notification si rien ne change pour lui")
m = bruno.get("/api/moi").json
ok(m["tournees"] == [{"id": t1, "nom": "Tournée Nord", "date_prevue": "2026-12-27", "avec": ["Alice Martin"]}]
   and m["notifications"] == 1, "/api/moi : mes tournées, coéquipiers, notifications")
chloe = S.client()
S.connecter(chloe, "chloe.durand", comptes["Chloé Durand"]["mot_de_passe"], nouveau="la phrase de chloe")
r = chloe.post("/api/passage", json={"adresse_id": 10, "statut": "vendu", "calendriers": 1, "montant": 5, "paiement": "espèces"})
ok(r.status_code == 403 and "Tournée Nord" in r.json["erreur"], "pompier hors de la tournée : saisie refusée")
ok(chloe.post("/api/adresse/10/type", json={"type": "immeuble"}).status_code == 403, "…même pour changer le type")
ok(chloe.get("/api/adresse/10/passages").status_code == 200, "…mais il peut consulter")
ok(bruno.post("/api/passage", json={"adresse_id": 10, "statut": "ne veux pas"}).status_code == 200, "membre : saisie permise")
ok(adm.post("/api/passage", json={"adresse_id": 10, "statut": "repasser"}).status_code == 200, "administrateur : partout")
ENVOIS.clear()
r = adm.post(f"/api/tournees/{t1}/notifier")
ok(r.json == {"membres": 2, "abonnes": 1} and ENVOIS[0][1]["titre"].startswith("Rappel"), "« Prévenir l'équipe »")
REPONSE_PUSH[0] = 410
adm.post(f"/api/tournees/{t1}/notifier")
ok(base().execute("SELECT COUNT(*) FROM abonnements_push").fetchone()[0] == 0,
   "abonnement expiré (410) : supprimé")
REPONSE_PUSH[0] = 201

# ---------------------------------------------------------------------------------
print("— Gestion des comptes (administrateur) —")
# ---------------------------------------------------------------------------------
r = adm.post("/api/comptes", json={"nom": "Damien Roux"})
ok(r.status_code == 200 and r.json["compte"]["identifiant"] == "damien.roux" and r.json["compte"]["mot_de_passe"],
   "créer un compte : identifiant et mot de passe provisoire")
ok(adm.post("/api/comptes", json={"nom": "damien roux"}).status_code == 400, "nom déjà pris (majuscules ignorées)")
r = adm.post(f"/api/comptes/{ids['Bruno Petit']}/provisoire")
ok(r.status_code == 200 and bruno.get("/api/moi").status_code == 401, "nouveau provisoire : Bruno déconnecté partout")
S.connecter(bruno, "bruno.petit", r.json["compte"]["mot_de_passe"], nouveau="bruno nouvelle phrase")
ok(bruno.get("/api/adresses").status_code == 200, "Bruno repart avec son nouveau mot de passe")
r = adm.post(f"/api/comptes/{ids['Bruno Petit']}", json={"actif": False})
ok(r.status_code == 200 and bruno.get("/api/moi").status_code == 401, "compte désactivé : déconnecté")
ok(S.connecter(S.client(), "bruno.petit", "bruno nouvelle phrase").status_code == 200, "…et ne peut plus se connecter")
ok("Bruno Petit" not in adm.get("/api/reglages").json["pompiers"], "…ni apparaître parmi les pompiers actifs")
r = adm.post(f"/api/comptes/{ids['Responsable Test']}", json={"role": "pompier"})
ok(r.status_code == 409, "on ne retire pas le dernier administrateur")
adm.post(f"/api/comptes/{ids['Alice Martin']}", json={"role": "admin"})
ok(alice.get("/api/comptes").status_code == 200, "Alice devient administratrice (effet immédiat)")
adm.post(f"/api/comptes/{ids['Alice Martin']}", json={"role": "pompier"})

# ---------------------------------------------------------------------------------
print("— Actions lourdes : mot de passe de l'administrateur —")
# ---------------------------------------------------------------------------------
ok(adm.post("/api/vider", json={"mot_de_passe": "faux"}).status_code == 403, "Tout effacer : mauvais mot de passe")
ok(adm.post("/api/rgpd/fin-campagne", json={"mot_de_passe": "faux"}).status_code == 403, "Fin de campagne : idem")

# ---------------------------------------------------------------------------------
print("— Contrôles divers —")
# ---------------------------------------------------------------------------------
con = sqlite3.connect(A.DB)
ok(len(A.zone_reseau(con)) == 4, "zone du plan des rues : ok")
con.close()
with A.app.app_context():
    vide = sqlite3.connect(":memory:")
    vide.execute("CREATE TABLE adresses(lat, lon)")
    vide.execute("CREATE TABLE parametres(cle, valeur)")
    ok(len(A.zone_reseau(vide)) == 4, "plan des rues sans adresse géolocalisée")
il_y_a = (datetime.now() - timedelta(days=3)).strftime("%Y-%m-%d %H:%M")
r = adm.post("/api/passage", json={"adresse_id": 3, "statut": "repasser", "date": il_y_a})
ok(r.json["passages"][0]["date"] != il_y_a, "saisie datée d'il y a 3 jours : heure du serveur")
hier = (datetime.now() - timedelta(hours=20)).strftime("%Y-%m-%d %H:%M")
r = adm.post("/api/passage", json={"adresse_id": 4, "statut": "repasser", "date": hier})
ok(r.json["passages"][0]["date"] == hier, "saisie hors ligne d'hier (moins de 48 h) : gardée")
r = alice.post("/api/adresse", json={"voie": "Rue piégée", "numero": "1", "lat": 43.3, "lon": 5.4})
ok(r.status_code == 400 and "loin" in r.json["erreur"], "adresse placée à 300 km : refusée")
lat, lon = base().execute("SELECT lat, lon FROM adresses WHERE lat IS NOT NULL LIMIT 1").fetchone()
r = alice.post("/api/adresse", json={"voie": "Rue Neuve", "numero": "1", "lat": lat + 0.001, "lon": lon})
ok(r.status_code == 200, "adresse ajoutée dans le secteur : acceptée")
with A.app.app_context():
    t = A.chiffrer("secret-smtp")
    ok("secret" not in t and A.dechiffrer(t) == "secret-smtp", "mot de passe SMTP chiffré avec Fernet")
r = S.client().get("/manifest.webmanifest")
ok(r.status_code == 200 and r.json["display"] == "standalone" and r.json["icons"], "manifeste de la version installable")
r = S.client().get("/sw.js")
ok(r.status_code == 200 and b"showNotification" in r.data and "javascript" in r.mimetype, "service worker servi à la racine")
ok(len(adm.get("/api/push/cle").json["cle"]) == 87, "clé publique VAPID (65 octets en base64url)")
ok(oct(os.stat(A.CLE_VAPID).st_mode & 0o777) == "0o600", "clé privée VAPID lisible par l'application seule")
x = zipfile.ZipFile(io.BytesIO(adm.get("/export.xlsx").data))
ok("Responsable Test" in "".join(x.read(n).decode() for n in x.namelist() if n.endswith(".xml")),
   "export : le journal dit qui")

A.app.config["RECUS_SYNCHRONES"] = True
A.envoyer_courriel = lambda *a, **k: None
with A.app.app_context():
    con = A.db()
    A.ecrire_reglages(con, courriel={**A.COURRIEL_DEFAUT, "actif": True, "serveur": "smtp.exemple.fr", "expediteur": "a@exemple.fr"})
    con.commit()
A.ECHECS.clear()
n_avant = base().execute("SELECT COUNT(*) FROM recus").fetchone()[0]
for i in range(A.RECUS_PAR_HEURE + 3):
    alice.post("/api/externe", json={"nom": "N", "prenom": f"P{i}", "email": f"x{i}@exemple.fr", "calendriers": 1,
                                     "montant": 1, "paiement": "espèces", "envoyer_recu": True})
ok(base().execute("SELECT COUNT(*) FROM recus").fetchone()[0] - n_avant == A.RECUS_PAR_HEURE,
   f"au plus {A.RECUS_PAR_HEURE} reçus par heure et par compte (ventes gardées)")

# ---------------------------------------------------------------------------------
print("— RGPD : l'effacement atteint aussi les copies locales —")
# ---------------------------------------------------------------------------------
r = adm.post("/api/vider", json={"mot_de_passe": S.ADMIN["mot_de_passe"]})
ok(r.status_code == 200, "Tout effacer avec le mot de passe de l'administrateur")
ok(base().execute("SELECT COUNT(*) FROM utilisateurs").fetchone()[0] == 5, "les comptes restent")
copie = next(os.path.join(A.DATA, f) for f in os.listdir(A.DATA) if f.startswith("avant_effacement_"))
vid = sqlite3.connect(copie).execute("SELECT id FROM ventes_externes WHERE telephone='0612345678'").fetchone()[0]
r = adm.post("/api/rgpd/recherche", json={"q": "0612345678"})
ok([(x["type"], x["id"]) for x in r.json["resultats"]] == [("externe", vid)] and "copie" in r.json["resultats"][0]["resume"],
   "acheteur d'avant « Tout effacer » : retrouvé dans la copie")
ok("Marie" in adm.post("/api/rgpd/export", json={"q": "0612345678"}).get_data(as_text=True), "…et dans l'export du droit d'accès")
r = alice.post("/api/externe", json={"nom": "Nouveau", "prenom": "Paul", "calendriers": 1, "montant": 5, "paiement": "espèces"})
nouvel = r.json["vente"]["id"]
ok(nouvel > vid, "les numéros ne repartent pas à 1 après « Tout effacer »")
avant = sqlite3.connect(copie).execute("SELECT COUNT(*) FROM ventes_externes WHERE nom<>?", (A.EFFACE,)).fetchone()[0]
adm.post("/api/rgpd/effacer", json={"elements": [{"type": "externe", "id": nouvel}]})
ok(sqlite3.connect(copie).execute("SELECT COUNT(*) FROM ventes_externes WHERE nom<>?", (A.EFFACE,)).fetchone()[0] == avant,
   "effacer un nouvel acheteur ne touche personne d'autre dans la copie")
r = adm.post("/api/rgpd/effacer", json={"elements": [{"type": "externe", "id": vid}]})
ok(r.json["effaces"] == 1, "effacement dans la copie : compté")
ok(sqlite3.connect(copie).execute("SELECT COUNT(*) FROM ventes_externes WHERE telephone='0612345678'").fetchone()[0] == 0,
   "acheteur effacé de la copie « avant effacement »")

# Copies de plus de 30 jours : supprimées, y compris celles faites avant une mise à jour
A.SAUVEGARDES_DEPLOIEMENT = tempfile.mkdtemp()
vieille, recente = (os.path.join(A.SAUVEGARDES_DEPLOIEMENT, f"avant_deploiement_{x}.db") for x in ("vieille", "recente"))
for x in (vieille, recente):
    sqlite3.connect(x).close()
    open(x, "a").close()
os.utime(vieille, (1, 1))
con = sqlite3.connect(A.DB)
A.entretien(con)
con.close()
ok(not os.path.exists(vieille) and os.path.exists(recente), "copie d'avant mise à jour : supprimée après 30 jours seulement")

S.bilan()
