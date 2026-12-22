"""
=====================================================================================
 TEST_SECURITE.PY : droits, export, relais, origine des requêtes
=====================================================================================
  1. Administrateur : seul un compte administrateur peut changer les réglages (comptes,
      communes, import). Chaque changement est noté au journal, avec l'avant/après et
      le nom de la personne.
  2. Export Excel : un texte qui commence par = + - @ ne doit JAMAIS devenir une formule
      exécutée par Excel (« injection de formule »).
  3. En-tête X-Forwarded-For : on ne le croit que s'il vient du relais local (Tailscale
      sur le Pi). Sinon un attaquant inventerait une nouvelle IP à chaque essai de mot de
      passe et ne serait jamais bloqué.
  4. Origine des requêtes : une action (POST/DELETE) venue d'un AUTRE site que le nôtre
      est refusée. Protège contre le « CSRF » : une page piégée qui ferait agir le
      téléphone d'un pompier connecté à son insu.

Lancer : python tests/test_securite.py
"""
import io
import json
import os
import sqlite3
import sys
import tempfile

os.environ["CAL_DATA"] = tempfile.mkdtemp(prefix="calendrier-securite-")
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import serveur_simule as S  # noqa: E402
from serveur_simule import verifier as ok  # noqa: E402

A = S.A


def journal():
    """Liste des actions notées dans la table « journal » de la base, dans l'ordre."""
    return [r[0] for r in sqlite3.connect(A.DB).execute("select action from journal order by id")]


# Préparation : installation rapide d'une caserne d'une commune, par l'API
c = S.client()
inst = S.installer(c, pompiers=["DURAND A", "MOREAU B"], caserne="Caserne test", titre="", paiements=["espèces"])
ok(c.post("/api/communes/99001/importer").status_code == 200,
   "installateur : sort de l'assistant en administrateur, télécharge les adresses")
ok(journal()[:2] == ["installation", "adresses téléchargées"], f"journal : {journal()[:2]}")

# ---------------------------------------------------------------------------------
print("— 1. administrateur —")
# ---------------------------------------------------------------------------------
p = S.pompier(inst, "DURAND A")                  # un simple pompier
ok(p.get("/api/moi").json["role"] == "pompier", "simple pompier : pas administrateur")
# Toutes les actions de réglage doivent lui être refusées (403 + indication « admin »)
for m, u, d in [("post", "/api/reglages", {"titre": "Piraté"}), ("post", "/api/reglages/communes", {"code": "99002"}),
                ("delete", "/api/reglages/communes/99001", None), ("post", "/api/communes/99001/importer", None),
                ("post", "/api/comptes", {"nom": "INTRUS X"}), ("post", "/api/comptes/1", {"role": "pompier"})]:
    # getattr(p, "post") = la méthode p.post : façon d'appeler post ou delete selon la ligne
    r = getattr(p, m)(u, json=d) if d is not None else getattr(p, m)(u)
    ok(r.status_code == 403 and r.json.get("admin"), f"pompier : {m.upper()} {u} → 403 « {r.json['erreur'][:45]}… »")
r = p.post("/api/import", data={"fichier": (io.BytesIO(b"numero;nom_voie\n1;Rue X\n"), "x.csv")}, content_type="multipart/form-data")
ok(r.status_code == 403, "pompier : import manuel de fichier → 403")
ok(p.get("/api/reglages").status_code == 200, "pompier : peut toujours LIRE les réglages")
ok(p.post("/api/passage", json={"adresse_id": 1, "statut": "repasser"}).status_code == 200,
   "pompier : peut toujours saisir ses passages")
ok(c.post("/api/reglages", json={"caserne": "Caserne test 2", "titre": "Calendrier 2028"}).status_code == 200,
   "administrateur : modifie les réglages")
d = json.loads(sqlite3.connect(A.DB).execute("select detail from journal where action='réglages modifiés'").fetchone()[0])
ok(d["caserne"]["avant"] == "Caserne test" and d["caserne"]["apres"] == "Caserne test 2" and "titre" in d,
   "journal : chaque changement avec l'avant et l'après")
qui = sqlite3.connect(A.DB).execute("select utilisateur from journal where action='réglages modifiés'").fetchone()[0]
ok(qui == S.ADMIN["nom"], f"journal : et qui l'a fait ({qui})")
c.post("/api/reglages", json={"titre": "Calendrier 2028"})
ok(journal().count("réglages modifiés") == 1, "enregistrer sans rien changer n'encombre pas le journal")
c.post("/api/reglages/communes", json={"code": "99002"})
c.delete("/api/reglages/communes/99002")
ok(journal()[-2:] == ["commune ajoutée", "commune retirée"], f"journal : {journal()[-2:]}")

# Le cookie ne contient qu'un jeton de session, signé. Un pirate qui n'a PAS la clé du
# serveur fabrique un cookie signé avec une autre clé : le serveur doit le rejeter.
from flask.sessions import SecureCookieSessionInterface  # noqa: E402
faux = A.app.test_client()
faux.environ_base["HTTP_ORIGIN"] = "http://localhost"
autre = A.Flask("autre")
autre.secret_key = "pas-la-bonne-cle"
jeton = SecureCookieSessionInterface().get_signing_serializer(autre).dumps({"sid": "x" * 43})
faux.set_cookie(A.app.config["SESSION_COOKIE_NAME"], jeton)
ok(faux.post("/api/reglages", json={"titre": "X"}).status_code == 401, "cookie forgé sans la clé du serveur → rejeté")
# Même avec la bonne clé, un jeton inventé ne correspond à aucune session
vrai = SecureCookieSessionInterface().get_signing_serializer(A.app).dumps({"sid": "jeton-invente-par-le-pirate"})
faux.set_cookie(A.app.config["SESSION_COOKIE_NAME"], vrai)
ok(faux.get("/api/moi").status_code == 401, "jeton de session inventé → rejeté")
ok(not sqlite3.connect(A.DB).execute("select 1 from sessions where jeton like '%jeton%'").fetchone(),
   "la base ne garde que l'empreinte des jetons, jamais le jeton lui-même")

# ---------------------------------------------------------------------------------
print("— 2. export Excel —")
# ---------------------------------------------------------------------------------
# Des textes piégés partout où un utilisateur peut écrire
c.post("/api/reglages", json={"caserne": '=HYPERLINK("https://exemple.invalid","clic")'})
p.post("/api/externe", json={"nom": "=1+1", "prenom": "@SUM(A1)", "telephone": "0611223344", "calendriers": 1,
                             "montant": 5, "paiement": "espèces"})
import openpyxl  # noqa: E402
wb = openpyxl.load_workbook(io.BytesIO(c.get("/export.xlsx").data))
# data_type "f" = formule, "s" = texte (string), "n" = nombre
formules = [(ws.title, cel.coordinate, cel.value) for ws in wb.worksheets for row in ws.iter_rows() for cel in row if cel.data_type == "f"]
nb = sum(1 for ws in wb.worksheets for row in ws.iter_rows() for _ in row)
ok(not formules, f"aucune formule dans tout le classeur ({nb} cellules vérifiées) {formules}")
cel = [row for row in wb["Résumé"].iter_rows() if row[0].value == "Caserne"][0][1]
ok(cel.value.startswith("=HYPERLINK") and cel.data_type == "s", "le nom piégé est affiché comme simple texte")

# ---------------------------------------------------------------------------------
print("— 3. X-Forwarded-For —")
# ---------------------------------------------------------------------------------
A.ECHECS.clear()
cf = S.client()
for i in range(6):
    r = cf.post("/login", data={"identifiant": "durand.a", "mdp": "faux"}, headers={"X-Forwarded-For": f"10.0.{i}.1"})
ok(r.status_code == 429, f"sans relais déclaré : IP inventée à chaque essai → quand même bloqué au 6e ({r.status_code})")

# Avec CAL_DERRIERE_PROXY=1, app.py enveloppe l'appli dans ProxyLocal. Pour le tester
# sans redémarrer, on enveloppe une mini-appli « écho » qui renvoie l'IP qu'elle voit.
def echo(environ, start_response):
    start_response("200 OK", [("Content-Type", "text/plain")])
    return [environ["REMOTE_ADDR"].encode()]


from werkzeug.test import Client  # noqa: E402
vu = {}
pl = A.ProxyLocal(echo)
for source, xff in [("127.0.0.1", "203.0.113.7"), ("::1", "203.0.113.8"), ("198.51.100.4", "10.9.9.9")]:
    rep = Client(pl).get("/_ip", environ_base={"REMOTE_ADDR": source}, headers={"X-Forwarded-For": xff})
    vu[source] = rep.get_data(as_text=True)
ok(vu["127.0.0.1"] == "203.0.113.7" and vu["::1"] == "203.0.113.8",
   f"avec relais local : IP du visiteur lue dans l'en-tête ({vu['127.0.0.1']})")
ok(vu["198.51.100.4"] == "198.51.100.4", "connexion directe depuis Internet : en-tête ignoré, vraie IP gardée")

# ---------------------------------------------------------------------------------
print("— 4. origine des requêtes —")
# ---------------------------------------------------------------------------------
A.ECHECS.clear()
n = S.client()
S.connecter(n, "durand.a", S.MDP_POMPIER)
for nom, h in [("autre site", {"Origin": "https://site-malveillant.example"}),
               ("même nom, autre port", {"Origin": "http://localhost:9999"}),
               ("sans Origin ni Referer", {"Origin": ""}),
               ("Origin null, Referer d'un autre site", {"Origin": "null", "Referer": "https://site-malveillant.example/x"})]:
    r = n.post("/api/passage", json={"adresse_id": 1, "statut": "repasser"}, headers=h)
    ok(r.status_code == 403, f"{nom} → {r.status_code}")
r = n.post("/api/passage", json={"adresse_id": 1, "statut": "repasser"},
           headers={"Origin": "", "Referer": "http://localhost/"})
ok(r.status_code == 200, "Referer du site lui-même (navigateur qui n'envoie pas Origin) → accepté")
ok(n.get("/api/adresses").status_code == 200, "lectures (GET) non concernées")
r = S.client().post("/login", data={"identifiant": "durand.a", "mdp": "x"}, headers={"Origin": "https://site-malveillant.example"})
ok(r.status_code == 403, "connexion forcée depuis un autre site → 403")

# ---------------------------------------------------------------------------------
print("— Page : CSP, bibliothèques, en-têtes, calculs limités —")
# ---------------------------------------------------------------------------------
import re  # noqa: E402
page = n.get("/")
csp = page.headers.get("Content-Security-Policy", "")
nonce = re.search(r"'nonce-([^']+)'", csp)
ok(nonce and f'<script nonce="{nonce.group(1)}">' in page.data.decode(),
   "CSP avec un nonce tiré pour la page, porté par son script")
ok("unsafe-inline" not in csp.split("script-src")[1].split(";")[0] and "unsafe-eval" not in csp,
   "aucun script en ligne ni eval autorisé en dehors du nonce")
ok(n.get("/").headers["Content-Security-Policy"] != csp, "nonce différent à chaque page")
html = page.data.decode()
ok("unpkg.com" not in html and "jsdelivr" not in html and "tile.openstreetmap.org" not in html,
   "pas de CDN ni de tuiles OpenStreetMap dans la page")
ok("onclick=" not in html, "aucun gestionnaire onclick=… (bloqué par la CSP)")
ok(S.client().get("/static/vendor/leaflet/leaflet.js").status_code == 200, "bibliothèques servies par le logiciel")
ok(page.headers.get("Referrer-Policy") == "same-origin", "l'adresse du site n'est pas envoyée aux autres sites")
# Tous les « jetons » de calcul pris : la vérification répond « occupé » au lieu de s'empiler
pris = [A.CALCULS_MDP.acquire() for _ in range(2)]
ancien = A.CALCULS_MDP.acquire
A.CALCULS_MDP.acquire = lambda timeout=None: False
r = S.client().post("/login", data={"identifiant": "durand.a", "mdp": S.MDP_POMPIER})
A.CALCULS_MDP.acquire = ancien
for _ in pris:
    A.CALCULS_MDP.release()
ok(r.status_code == 503, "calculs de mot de passe saturés → 503 « serveur occupé »")
ok(S.client().post("/login", data={"identifiant": "durand.a", "mdp": S.MDP_POMPIER}).status_code == 302, "et ça repart ensuite")

S.bilan()
