"""
=====================================================================================
 TEST_INSTALLATION.PY : le parcours complet côté serveur, sans navigateur
=====================================================================================
Ce que ce test vérifie, dans l'ordre où une caserne le vivrait :
  1. avant l'installation : tout est fermé, sauf l'assistant protégé par un code ;
  2. le code d'installation : généré, protégé, limité à 5 essais ;
  3. l'assistant : recherche de commune, refus des réglages incomplets, installation ;
  4. le téléchargement des adresses (Base Adresse Nationale simulée) ;
  5. l'utilisation : passages, ajout d'adresse, statistiques ;
  6. l'onglet Réglages : pompiers, communes, changement de mot de passe ;
  7. l'export Excel ;
  8. la grammaire des noms de commune (« de Bourg-Essai », « des Ormeaux », « d'Arceaux »…).

Lancer : python tests/test_installation.py  (ou tout d'un coup : python tests/lancer_tests.py)
Chaque lancement repart d'une base neuve dans un dossier temporaire.

Vocabulaire :
  c.get(...) / c.post(...)   envoient une requête GET (lire) / POST (agir) au logiciel ;
  r.status_code              le code de réponse HTTP (200 = OK, 302 = redirection,
                             400 = demande incorrecte, 401 = pas connecté, 403 = interdit,
                             404 = introuvable, 409 = conflit, 429 = trop d'essais,
                             502 = un service extérieur a échoué) ;
  r.json                     la réponse décodée quand le logiciel renvoie du JSON ;
  r.location                 l'adresse de destination d'une redirection.
"""
import io
import os
import re
import sqlite3
import sys
import tempfile

# Base neuve pour ce test (doit être réglé AVANT d'importer serveur_simule → app.py)
os.environ["CAL_DATA"] = tempfile.mkdtemp(prefix="calendrier-installation-")
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import serveur_simule as S  # noqa: E402
from serveur_simule import verifier as ok  # noqa: E402

A = S.A          # le module app.py lui-même, pour lire ses constantes (A.DB, A.ECHECS…)
c = S.client()   # notre « téléphone » de test (il garde ses cookies d'une requête à l'autre)

# ---------------------------------------------------------------------------------
print("— 1. Avant l'installation —")
# ---------------------------------------------------------------------------------
# Au premier démarrage, app.py génère un code et l'écrit dans data/code_installation.txt
code = open(A.CODE_INSTALLATION).read().strip()
ok(re.fullmatch(r"[A-Z2-9]{4}-[A-Z2-9]{4}-[A-Z2-9]{4}", code) is not None,
   f"code d'installation généré : {code} (sans 0/O ni 1/I, pour éviter les confusions)")
# Droits « 600 » : seul le compte qui fait tourner le logiciel peut lire le fichier
ok(oct(os.stat(A.CODE_INSTALLATION).st_mode)[-3:] == "600", "fichier du code lisible par le seul compte de l'appli")
r = c.get("/")
ok(r.status_code == 302 and r.location.endswith("/installation"), "avant installation : / → assistant")
r = c.get("/login")
ok(r.status_code == 302 and "/installation" in r.location, "avant installation : /login → assistant")
ok(c.get("/api/adresses").status_code == 409, "avant installation : API bloquée (409)")
# Sans le code, même la recherche de communes est refusée : un inconnu qui trouverait
# l'adresse du site ne peut ni installer la caserne à notre place, ni utiliser notre
# serveur comme relais vers l'API de l'État.
ok(c.get("/api/communes?q=bourg").status_code == 401, "recherche de communes refusée sans le code")
ok(c.post("/api/installation/terminer", json={}).status_code == 401, "terminer refusé sans le code")

# ---------------------------------------------------------------------------------
print("— 2. Le code d'installation —")
# ---------------------------------------------------------------------------------
for _ in range(5):
    c.post("/api/installation/code", json={"code": "AAAA-AAAA-AAAA"})
ok(c.post("/api/installation/code", json={"code": code}).status_code == 429,
   "5 mauvais codes → bloqué 15 min (même avec le bon)")
A.ECHECS.clear()   # on « attend » les 15 minutes en vidant le compteur d'échecs du logiciel
ok(c.post("/api/installation/code", json={"code": code.lower().replace("-", " ")}).status_code == 200,
   "bon code accepté (minuscules et espaces tolérés)")

# ---------------------------------------------------------------------------------
print("— 3. L'assistant —")
# ---------------------------------------------------------------------------------
r = c.get("/api/communes?q=bourg")
ok(r.json[0]["nom"] == "Bourg-Essai" and r.json[0]["codes_postaux"] == ["99100"], "recherche par nom")
r = c.get("/api/communes?q=99200")
ok(r.json[0]["nom"] == "Val-Fictif", "recherche par code postal")

# Réglages complets et corrects. Les pompiers sont volontairement mal saisis
# (espaces, ligne vide, doublon en minuscules) pour vérifier le nettoyage.
base = dict(caserne="Sapeurs-pompiers de Bourg-Essai", titre="", communes=["99001", "99002"],
            pompiers="DUPONT J\nMARTIN C\n dupont j \n\nLEROY A",
            paiements=["espèces", "carte"],
            admin={"nom": "CHEF B", "identifiant": "", "mot_de_passe": "la grande echelle rouge"})
# Chaque ligne : on abîme UN réglage et on vérifie le refus et son message.
# {**base, k: v} = une copie de base où la clé k vaut v.
for k, v, attendu in [("communes", [], "au moins une commune"),
                      ("communes", ["99999"], "inconnue"),
                      ("communes", ["abc"], "invalide"),
                      ("pompiers", "", "au moins un pompier"),
                      ("paiements", [], "moyen de paiement"),
                      ("admin", {"nom": "CHEF B", "mot_de_passe": "court"}, "10 caractères"),
                      ("admin", {"nom": "CHEF B", "mot_de_passe": "azertyuiop"}, "courant"),
                      ("admin", {"nom": "", "mot_de_passe": "la grande echelle rouge"}, "votre nom"),
                      ("admin", {"nom": "CHEF B", "identifiant": "é?", "mot_de_passe": "la grande echelle rouge"}, "Identifiant"),
                      ("caserne", " ", "nom de la caserne")]:
    r = c.post("/api/installation/terminer", json={**base, k: v})
    ok(r.status_code == 400 and attendu in r.json["erreur"], f"refus si {k}={v!r} → « {r.json.get('erreur')} »")

r = c.post("/api/installation/terminer", json=base)
ok(r.status_code == 200, "installation terminée")
comptes = {x["nom"]: x for x in r.json["comptes"]}
ok(sorted(comptes) == ["DUPONT J", "LEROY A", "MARTIN C"] and all(len(x["mot_de_passe"]) == 14 for x in comptes.values()),
   "un compte provisoire par pompier (nettoyé, sans doublon)")
ok(not os.path.exists(A.CODE_INSTALLATION), "code d'installation supprimé ensuite (il ne sert plus)")
ok(c.post("/api/installation/terminer", json=base).status_code == 409 and c.get("/installation").status_code == 302,
   "assistant fermé une fois installé")
reg = c.get("/api/reglages").json
ok(reg["pompiers"] == ["CHEF B", "DUPONT J", "LEROY A", "MARTIN C"], f"pompiers = comptes actifs : {reg['pompiers']}")
ok(reg["titre"].startswith("Calendrier 20"), f"titre par défaut : {reg['titre']}")

# On ouvre la base SQLite directement pour vérifier ce qui y est VRAIMENT stocké.
con = sqlite3.connect(A.DB)
mdp = con.execute("select mdp from utilisateurs where nom='CHEF B'").fetchone()[0]
ok(mdp.startswith(("scrypt:", "pbkdf2:")) and "echelle" not in mdp, "mot de passe stocké haché, jamais en clair")
ok(con.execute("select identifiant, role from utilisateurs where nom='CHEF B'").fetchone() == ("chef.b", "admin"),
   "administrateur : identifiant proposé à partir du nom")

# ---------------------------------------------------------------------------------
print("— 4. Téléchargement des adresses —")
# ---------------------------------------------------------------------------------
# Bourg-Essai : 2 172 lignes dans le fichier, dont un lieu-dit sans numéro (numéro 99999
# dans la BAN) que le logiciel ignore → 2 171 adresses.
for code_c, attendu in [("99001", 2171), ("99002", 120)]:
    r = c.post(f"/api/communes/{code_c}/importer")
    ok(r.json["ajoutees"] == attendu, f"import BAN {code_c} : {r.json['ajoutees']} adresses (lieux-dits ignorés : {r.json['sans_numero']})")
ok(c.post("/api/communes/99003/importer").status_code == 404, "import refusé pour une commune hors réglages")
ads = c.get("/api/adresses").json
ok({a["commune"] for a in ads} == {"Bourg-Essai", "Val-Fictif"}, "chaque adresse garde sa commune")

# ---------------------------------------------------------------------------------
print("— 5. Utilisation —")
# ---------------------------------------------------------------------------------
page = c.get("/").data.decode()
# Avec 2 communes, la page dit « Secteur » / « Achat hors secteur » au lieu du nom
ok(re.search(r"</svg> Secteur</span>", page) and "Achat hors secteur" in page and "Bourg-Essai" not in page.split("<script>")[0].split("<h1>")[0],
   "2 communes : libellés « Secteur » / « hors secteur »")
leroy = S.client()
S.connecter(leroy, "leroy.a", comptes["LEROY A"]["mot_de_passe"], nouveau="la phrase de leroy")
r = leroy.post("/api/passage", json={"adresse_id": ads[0]["id"], "statut": "vendu", "calendriers": 1, "montant": "10",
                                     "paiement": "carte"})
ok(r.status_code == 200 and r.json["passages"][0]["vendeur"] == "LEROY A", "passage enregistré par un pompier de la nouvelle caserne")
ok(c.post("/api/passage", json={"adresse_id": ads[0]["id"], "statut": "vendu", "calendriers": 1, "montant": "10",
                                "paiement": "chèque", "vendeur": "LEROY A"}).status_code == 400,
   "paiement non choisi à l'installation (chèque) refusé")
r = c.post("/api/adresse", json={"voie": "Rue Neuve", "numero": "3"})
ok(r.status_code == 400 and "commune" in r.json["erreur"], "ajout d'adresse : commune obligatoire s'il y en a plusieurs")
r = c.post("/api/adresse", json={"voie": "rue de paris", "numero": "999", "commune": "99002"})
ok(r.json["adresse"]["voie"] == "Rue de Paris" and r.json["adresse"]["commune"] == "Val-Fictif",
   "ajout dans Val-Fictif : orthographe de la rue existante reprise (« rue de paris » → « Rue de Paris »)")
st = c.get("/api/stats").json
ok(any(x["commune"] == "Val-Fictif" for x in st["par_rue"]), "stats par rue avec la commune")

# ---------------------------------------------------------------------------------
print("— 6. Onglet Réglages —")
# ---------------------------------------------------------------------------------
# (c est le téléphone de l'installateur : il est sorti de l'assistant en administrateur)
ok(c.post("/api/reglages", json={"titre": "Calendrier 2028"}).json["titre"] == "Calendrier 2028", "titre modifiable")
r = c.post("/api/comptes", json={"nom": "NOUVEAU B"})
ok(r.status_code == 200 and "NOUVEAU B" in c.get("/api/reglages").json["pompiers"], "nouveau pompier = nouveau compte")
ok(c.delete("/api/reglages/communes/99002").status_code == 409, "commune qui a des adresses : pas retirable")
ok(c.post("/api/reglages/communes", json={"code": "99003"}).json["commune"]["nom"] == "Les Ormeaux", "ajout d'une commune")
ok(c.post("/api/communes/99003/importer").json["ajoutees"] == 20, "téléchargement de ses adresses")
ok(c.post("/api/reglages/communes", json={"code": "98001"}).status_code == 200 and c.post("/api/communes/98001/importer").status_code == 502,
   "téléchargement en échec → message clair (502)")
ok(c.delete("/api/reglages/communes/98001").status_code == 200, "commune sans adresse retirable")

# Changer son mot de passe déconnecte ses autres téléphones
c2 = S.client()
S.connecter(c2, "chef.b", "la grande echelle rouge")
ok(c2.get("/api/adresses").status_code == 200, "2e téléphone de l'administrateur connecté")
ok(c.post("/api/moi/mot-de-passe", json={"ancien": "faux", "nouveau": "nouvelle phrase du chef", "confirmation": "nouvelle phrase du chef"}).status_code == 400,
   "changer son mot de passe sans le bon actuel : refusé")
ok(c.post("/api/moi/mot-de-passe", json={"ancien": "la grande echelle rouge", "nouveau": "nouvelle phrase du chef", "confirmation": "nouvelle phrase du chef"}).status_code == 200,
   "mot de passe changé")
ok(c.get("/api/adresses").status_code == 200 and c2.get("/api/adresses").status_code == 401,
   "celui qui change reste connecté, ses autres appareils sont déconnectés")
ok(S.connecter(c2, "chef.b", "la grande echelle rouge").status_code == 200 and S.connecter(c2, "chef.b", "nouvelle phrase du chef").status_code == 302,
   "ancien mot de passe refusé, nouveau accepté")
ok(c.post("/api/vider", json={"mot_de_passe": "mauvais"}).status_code == 403, "« Tout effacer » vérifie le mot de passe")

# ---------------------------------------------------------------------------------
print("— 7. Export Excel —")
# ---------------------------------------------------------------------------------
import openpyxl  # noqa: E402
x = c.get("/export.xlsx")
wb = openpyxl.load_workbook(io.BytesIO(x.data))   # on ouvre le fichier reçu, en mémoire
ok("Hors secteur" in wb.sheetnames and wb["Par rue"]["B1"].value == "Commune" and "calendrier_2028" in x.headers["Content-Disposition"],
   f"export : feuilles {wb.sheetnames[:3]}…, fichier {x.headers['Content-Disposition'].split('=')[1]}")

# ---------------------------------------------------------------------------------
print("— 8. Grammaire des noms de commune —")
# ---------------------------------------------------------------------------------
# A.de() et A.a() fabriquent « de Bourg-Essai » / « à Bourg-Essai » en tenant compte de l'article
for nom, d, a_ in [("Bourg-Essai", "de Bourg-Essai", "à Bourg-Essai"), ("Arceaux", "d'Arceaux", "à Arceaux"),
                   ("Les Ormeaux", "des Ormeaux", "aux Ormeaux"), ("Le Plessis-Robinson", "du Plessis-Robinson", "au Plessis-Robinson"),
                   ("La Verrière", "de La Verrière", "à La Verrière"), ("Évry-Courcouronnes", "d'Évry-Courcouronnes", "à Évry-Courcouronnes")]:
    ok(A.de(nom) == d and A.a(nom) == a_, f"{A.de(nom)} / {A.a(nom)}")

S.bilan()
