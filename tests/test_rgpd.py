"""
=====================================================================================
 TEST_RGPD.PY : données personnelles
=====================================================================================
  1. page publique « Données personnelles » (mentions d'information) ;
  2. recherche d'une personne (nom, téléphone écrit autrement, e-mail, commentaire) ;
  3. export de ses données (droit d'accès) ;
  4. effacement (droit à l'effacement) : coordonnées retirées, montants gardés, et les
     anciennes valeurs disparaissent AUSSI du fichier de la base (pas seulement de l'écran) ;
  5. fin de campagne : tout effacer d'un coup, mot de passe de l'administrateur exigé ;
  6. entretien automatique : IP du journal effacées après 6 mois, vieilles copies supprimées ;
  7. rien de personnel dans le journal ni dans les messages d'erreur.

Lancer : python tests/test_rgpd.py
"""
import json
import os
import sqlite3
import sys
import tempfile
import time

os.environ["CAL_DATA"] = tempfile.mkdtemp(prefix="calendrier-rgpd-")
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import serveur_simule as S  # noqa: E402
from serveur_simule import verifier as ok, bilan  # noqa: E402

A = S.A
A.app.config["RECUS_SYNCHRONES"] = True
ENVOYES = []


class FauxSMTP:
    def __init__(self, *a, **k):
        pass

    def __enter__(self):
        return self

    def __exit__(self, *a):
        pass

    def starttls(self, context=None):
        pass

    def login(self, *a):
        pass

    def send_message(self, m):
        ENVOYES.append(m)


A.smtplib.SMTP = FauxSMTP


def octets_base():
    """Tout le contenu brut de la base sur le disque (fichier principal + journal WAL)."""
    contenu = b""
    for suffixe in ("", "-wal"):
        if os.path.exists(A.DB + suffixe):
            contenu += open(A.DB + suffixe, "rb").read()
    return contenu


c = S.client()
ok(c.get("/confidentialite").status_code == 302, "avant l'installation : page publique pas encore là (assistant)")
code = open(A.CODE_INSTALLATION).read().strip()
c.post("/api/installation/code", json={"code": code})
inst = c.post("/api/installation/terminer", json=dict(
    caserne="Sapeurs-pompiers de Bourg-Essai", titre="", communes=["99001"], pompiers="DURAND A",
    paiements=["espèces", "carte"], admin=dict(S.ADMIN)))
c.post("/api/communes/99001/importer")
aid = c.get("/api/adresses").json[0]["id"]
p = S.pompier(inst, "DURAND A")

# ---------------------------------------------------------------------------------
print("— 1. Page publique « Données personnelles » —")
# ---------------------------------------------------------------------------------
v = S.client()                                         # un acheteur, sans mot de passe
r = v.get("/confidentialite")
page = r.data.decode()
ok(r.status_code == 200 and "Sapeurs-pompiers de Bourg-Essai" in page, "lisible sans mot de passe, nom de la caserne")
ok("CNIL" in page and "3 mois" in page, "droits, CNIL et durée de conservation par défaut (3 mois)")
ok("Content-Security-Policy" in r.headers, "page protégée par la CSP comme les autres")
ok("/confidentialite" in v.get("/login").data.decode(), "lien depuis la page de connexion")
ok(p.post("/api/reglages", json={"contact_rgpd": "x"}).status_code == 403, "contact : réservé à l'administrateur")
ok(c.post("/api/reglages", json={"conservation_mois": 30}).status_code == 400, "durée hors limites refusée")
r = c.post("/api/reglages", json={"contact_rgpd": "amicale@exemple.fr", "conservation_mois": 2})
ok(r.status_code == 200 and r.json["contact_rgpd"] == "amicale@exemple.fr", "contact réglé par l'administrateur")
page = v.get("/confidentialite").data.decode()
ok("amicale@exemple.fr" in page and "2 mois" in page, "page publique : contact et durée affichés")

# ---------------------------------------------------------------------------------
print("— 2. Recherche d'une personne —")
# ---------------------------------------------------------------------------------
# Reçus actifs, pour vérifier que l'e-mail des reçus est trouvé et effacé aussi
c.post("/api/reglages/courriel", json=dict(actif=True, serveur="smtp.exemple.fr", port=587, securite="starttls",
                                           identifiant="", expediteur="amicale@exemple.fr", nom_expediteur=""))
p.post("/api/externe", json=dict(nom="Zéphyrin", prenom="Hortense", telephone="06 12 34 56 78",
                                 email="hortense.z@exemple.fr", adresse="3 rue Lointaine, Ailleurs",
                                 calendriers=2, montant="25", paiement="carte", vendeur="DURAND A",
                                 envoyer_recu=True))
ok(len(ENVOYES) == 1 and "amicale@exemple.fr" in ENVOYES[0].get_body(("plain",)).get_content(), "reçu : contact pour les données personnelles")
p.post("/api/passage", json=dict(adresse_id=aid, statut="vendu", calendriers=1, montant="10", paiement="espèces",
                                 vendeur="DURAND A", email="hortense.z@exemple.fr",
                                 commentaire="Mme Zéphyrin, sonner deux fois"))
p.post("/api/entreprise", json=dict(adresse="Zone Est", nom="Garage", statut="vendu", calendriers=1, montant="15",
                                    paiement="carte", vendeur="DURAND A", contact_nom="Zéphyrin",
                                    contact_prenom="Hortense", contact_tel="0612345678"))
p.post("/api/externe", json=dict(nom="Autre", prenom="Personne", calendriers=1, montant="5", paiement="carte",
                                 vendeur="DURAND A"))
ok(p.post("/api/rgpd/recherche", json={"q": "zephyrin"}).status_code == 403, "recherche : réservée à l'administrateur")
ok(c.post("/api/rgpd/recherche", json={"q": "ab"}).status_code == 400, "au moins 3 caractères")
res = c.post("/api/rgpd/recherche", json={"q": "zephyrin hortense"}).json["resultats"]
types = sorted(x["type"] for x in res)
ok(types == ["entreprise", "externe", "passage"],
   f"nom + prénom (sans accent) : achat, contact d'entreprise, passage avec son e-mail et un commentaire ({types})")
res = c.post("/api/rgpd/recherche", json={"q": "06.12.34.56.78"}).json["resultats"]
ok(sorted(x["type"] for x in res) == ["entreprise", "externe"], "téléphone écrit autrement : retrouvé")
res = c.post("/api/rgpd/recherche", json={"q": "hortense.z@exemple.fr"}).json["resultats"]
ok(sorted(x["type"] for x in res) == ["externe", "passage"], "e-mail : achat et passage (avec reçu)")
res = c.post("/api/rgpd/recherche", json={"q": "Zéphyrin"}).json["resultats"]
ok(len(res) == 3, "commentaire qui cite la personne : trouvé aussi")

# ---------------------------------------------------------------------------------
print("— 3. Export (droit d'accès) —")
# ---------------------------------------------------------------------------------
ok(p.post("/api/rgpd/export", json={"q": "zephyrin"}).status_code == 403, "export : réservé à l'administrateur")
r = c.post("/api/rgpd/export", json={"q": "zephyrin"})
d = json.loads(r.data)
ok(r.status_code == 200 and r.headers["Content-Disposition"].startswith("attachment"), "fichier JSON téléchargé")
ok(d["responsable_du_traitement"] == "Sapeurs-pompiers de Bourg-Essai" and len(d["donnees"]) == 3
   and any(x.get("telephone") == "06 12 34 56 78" for x in d["donnees"]), "toutes ses données, avec le responsable")

# ---------------------------------------------------------------------------------
print("— 4. Effacement d'une personne —")
# ---------------------------------------------------------------------------------
ok(b"Hortense" in octets_base(), "avant : le prénom est dans le fichier de la base")
res = c.post("/api/rgpd/recherche", json={"q": "zephyrin"}).json["resultats"]
ok(p.post("/api/rgpd/effacer", json={"elements": res}).status_code == 403, "effacer : réservé à l'administrateur")
r = c.post("/api/rgpd/effacer", json={"elements": [{"type": x["type"], "id": x["id"]} for x in res]
                                      + [{"type": "inconnu", "id": 1}, {"type": "externe", "id": "x"}, "n'importe quoi"]})
ok(r.status_code == 200 and r.json["effaces"] == 3, "3 éléments effacés (éléments invalides ignorés)")
ok(c.post("/api/rgpd/recherche", json={"q": "zephyrin"}).json["resultats"] == [], "plus rien ne correspond")
ok(c.post("/api/rgpd/recherche", json={"q": "hortense.z@exemple.fr"}).json["resultats"] == [], "e-mail du reçu effacé aussi")
ext = p.get("/api/externes").json
ok(any(x["nom"] == "(effacé)" and x["montant"] == 25 and x["telephone"] == "" for x in ext),
   "achat gardé pour les comptes (25 €), sans nom ni téléphone")
ok(any(x["nom"] == "Autre" for x in ext), "les autres personnes ne sont pas touchées")
ok(p.get("/api/adresses").json[0]["commentaire"] == "", "commentaire de l'adresse recalculé (vide)")
brut = octets_base()
ok(b"Hortense" not in brut and b"hortense.z" not in brut and "Zéphyrin".encode() not in brut,
   "après : plus aucune trace dans le fichier de la base (base compactée)")
j = sqlite3.connect(A.DB).execute("SELECT detail FROM journal WHERE action LIKE 'effacement RGPD%'").fetchone()[0]
ok("Hortense" not in j and json.loads(j) == {"éléments effacés": 3}, "journal : l'effacement, sans dire de qui")

# ---------------------------------------------------------------------------------
print("— 5. Fin de campagne —")
# ---------------------------------------------------------------------------------
p.post("/api/passage", json=dict(adresse_id=aid, statut="repasser", vendeur="DURAND A",
                                 commentaire="code portail 1234", conviviale=True))
open(os.path.join(A.DATA, "avant_effacement_20260101_000000.db"), "w").write("x")
ok(p.post("/api/rgpd/fin-campagne", json={"mot_de_passe": S.ADMIN["mot_de_passe"]}).status_code == 403,
   "fin de campagne : réservé à l'administrateur")
ok(c.post("/api/rgpd/fin-campagne", json={"mot_de_passe": "mauvais"}).status_code == 403, "mauvais code : rien d'effacé")
r = c.post("/api/rgpd/fin-campagne", json={"mot_de_passe": S.ADMIN["mot_de_passe"]})
ok(r.status_code == 200, f"coordonnées effacées : {r.json['effaces']}")
ext = p.get("/api/externes").json
ok(all(x["nom"] == "(effacé)" and not x["telephone"] and not x["email"] for x in ext), "plus aucun acheteur nommé")
ok(sum(x["montant"] for x in ext) == 30, "montants gardés")
ok(p.get("/api/adresses").json[0]["commentaire"] != "", "sans la case : commentaires gardés (utiles l'an prochain)")
ok(not os.path.exists(os.path.join(A.DATA, "avant_effacement_20260101_000000.db")), "copie « avant effacement » supprimée")
r = c.post("/api/rgpd/fin-campagne", json={"mot_de_passe": S.ADMIN["mot_de_passe"], "commentaires": True})
a = p.get("/api/adresses").json[0]
ok(a["commentaire"] == "" and a["conviviale"] == 0, "avec la case : commentaires et maisons conviviales effacés")
ok(b"portail 1234" not in octets_base(), "commentaire disparu du fichier de la base")
ok(sqlite3.connect(A.DB).execute("SELECT action FROM journal WHERE ip<>''").fetchall()
   == [("fin de campagne : données personnelles effacées",)],
   "adresses IP du journal effacées (seule reste celle de l'effacement lui-même)")

# ---------------------------------------------------------------------------------
print("— 6. Entretien automatique —")
# ---------------------------------------------------------------------------------
con = sqlite3.connect(A.DB)
con.execute("INSERT INTO journal(date, action, detail, ip) VALUES ('2020-01-01 10:00:00', 'test', '{}', '203.0.113.9')")
con.execute("INSERT INTO journal(date, action, detail, ip) VALUES (datetime('now', 'localtime'), 'récent', '{}', '203.0.113.10')")
con.commit()
vieille = os.path.join(A.DATA, "avant_effacement_20200101_000000.db")
recente = os.path.join(A.DATA, "avant_effacement_29990101_000000.db")
for f in (vieille, recente):
    open(f, "w").write("x")
os.utime(vieille, (time.time() - 40 * 86400,) * 2)
A.entretien(con)
ips = dict(con.execute("SELECT action, ip FROM journal WHERE action IN ('test', 'récent')").fetchall())
ok(ips == {"test": "", "récent": "203.0.113.10"}, "IP de plus de 6 mois effacées, récentes gardées")
ok(not os.path.exists(vieille) and os.path.exists(recente), "copie de plus de 30 jours supprimée, récente gardée")
con.close()

# ---------------------------------------------------------------------------------
print("— 7. Rien de personnel dans le journal ni les messages —")
# ---------------------------------------------------------------------------------
vid = p.post("/api/externe", json=dict(nom="Tartempion", prenom="Jules", telephone="0699999999",
                                       calendriers=1, montant="5", paiement="carte", vendeur="DURAND A")).json["vente"]["id"]
p.delete(f"/api/externe/{vid}")
pid = p.post("/api/passage", json=dict(adresse_id=aid, statut="repasser", vendeur="DURAND A",
                                       commentaire="M. Tartempion absent")).json["passages"][0]["id"]
p.delete(f"/api/passage/{pid}")
journal = " ".join(r_[0] for r_ in sqlite3.connect(A.DB).execute("SELECT detail FROM journal"))
ok("Tartempion" not in journal and "0699999999" not in journal, "suppressions tracées sans nom, téléphone ni commentaire")


class SMTPRefus(FauxSMTP):
    def send_message(self, m):
        raise A.smtplib.SMTPRecipientsRefused({"secret.client@exemple.fr": (550, b"inconnu")})


A.smtplib.SMTP = SMTPRefus
messages = []
A.app.logger.warning = lambda *a: messages.append(a[0] % a[1:])
p.post("/api/passage", json=dict(adresse_id=aid, statut="vendu", calendriers=1, montant="10", paiement="carte",
                                 vendeur="DURAND A", email="secret.client@exemple.fr"))
ok(messages and not any("secret.client" in m for m in messages), f"journal du serveur sans l'e-mail : {messages}")

bilan()
