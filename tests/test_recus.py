"""
=====================================================================================
 TEST_RECUS.PY : les reçus par e-mail
=====================================================================================
Le vrai envoi (smtplib) est remplacé par un faux serveur d'e-mail qui garde les messages
en mémoire : aucun e-mail ne part vraiment. Les envois sont faits tout de suite
(RECUS_SYNCHRONES) au lieu d'en arrière-plan, pour pouvoir vérifier le résultat.

Lancer : python tests/test_recus.py
"""
import io
import os
import sqlite3
import sys
import tempfile

os.environ["CAL_DATA"] = tempfile.mkdtemp(prefix="calendrier-recus-")
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import serveur_simule as S  # noqa: E402
from serveur_simule import verifier as ok  # noqa: E402

A = S.A
A.app.config["RECUS_SYNCHRONES"] = True
ENVOYES, CONNEXIONS = [], []


class FauxSMTP:
    """Imite smtplib.SMTP : accepte le mot de passe « mdp-appli » seulement."""
    def __init__(self, hote, port, timeout=None, context=None):
        CONNEXIONS.append((hote, port))
        self.tls = False

    def __enter__(self):
        return self

    def __exit__(self, *a):
        pass

    def starttls(self, context=None):
        self.tls = True

    def login(self, identifiant, mdp):
        if mdp != "mdp-appli":
            raise A.smtplib.SMTPAuthenticationError(535, b"refuse")

    def send_message(self, m):
        assert self.tls, "jamais d'envoi sans chiffrement"
        ENVOYES.append(m)


A.smtplib.SMTP = FauxSMTP

c = S.client()
code = open(A.CODE_INSTALLATION).read().strip()
c.post("/api/installation/code", json={"code": code})
inst = c.post("/api/installation/terminer", json=dict(
    caserne="Sapeurs-pompiers de Bourg-Essai", titre="", communes=["99001"], pompiers="DURAND A",
    paiements=["espèces", "carte"], admin=dict(S.ADMIN)))
c.post("/api/communes/99001/importer")
aid = c.get("/api/adresses").json[0]["id"]
vente = dict(adresse_id=aid, statut="vendu", calendriers=2, montant="20", paiement="espèces",
             vendeur="DURAND A")

print("— Désactivés par défaut —")
ok(c.get("/api/reglages").json["courriel"]["actif"] is False, "reçus désactivés au départ")
ok('id="email-recu"' not in c.get("/").data.decode(), "pas de champ e-mail tant que c'est désactivé")
r = c.post("/api/passage", json={**vente, "email": "client@exemple.fr"})
ok(r.status_code == 200 and not ENVOYES, "e-mail saisi mais reçus désactivés : rien n'est envoyé")

print("— Réglage de la boîte d'envoi —")
p = S.pompier(inst, "DURAND A")
ok(p.post("/api/reglages/courriel", json={"actif": True}).status_code == 403, "un simple pompier ne peut pas régler la boîte mail")
base = dict(actif=True, serveur="smtp.exemple.fr", port=587, securite="starttls",
            identifiant="amicale@exemple.fr", mot_de_passe="mdp-appli",
            expediteur="amicale@exemple.fr", nom_expediteur="Amicale", message="Belle année !")
for k, v, att in [("serveur", "smtp exemple;rm", "Serveur"), ("expediteur", "pas-un-mail", "expéditeur"),
                  ("port", "99999", "Port"), ("serveur", "", "au moins")]:
    r = c.post("/api/reglages/courriel", json={**base, k: v})
    ok(r.status_code == 400 and att in r.json["erreur"], f"refus si {k}={v!r} : {r.json['erreur']}")
r = c.post("/api/reglages/courriel", json=base)
ok(r.status_code == 200 and r.json["courriel"]["mdp_enregistre"] and "mot_de_passe" not in r.json["courriel"]
   and "mdp_chiffre" not in r.json["courriel"], "enregistré ; le mot de passe n'est jamais renvoyé")
brut = sqlite3.connect(A.DB).execute("SELECT valeur FROM parametres WHERE cle='courriel'").fetchone()[0]
ok("mdp-appli" not in brut, "mot de passe chiffré dans la base (pas en clair)")
ok("mdp-appli" not in str(c.get("/api/reglages").json), "ni dans la lecture des réglages")
c.post("/api/reglages/courriel", json={**base, "mot_de_passe": ""})
ok(A.dechiffrer(A.config_courriel(A.lire_reglages(sqlite3.connect(A.DB)))["mdp_chiffre"]) == "mdp-appli",
   "mot de passe vide = on garde celui enregistré")
ok('id="email-recu"' in c.get("/").data.decode(), "champ « E-mail pour le reçu » affiché une fois activé")

print("— Envoi d'un reçu —")
r = c.post("/api/passage", json={**vente, "email": "pas-un-mail"})
ok(r.status_code == 400 and "e-mail" in r.json["erreur"], "adresse invalide refusée")
r = c.post("/api/passage", json={**vente, "email": "client@exemple.fr", "uid": "uid-recu-0001"})
ok(r.status_code == 200 and len(ENVOYES) == 1, "vente avec e-mail → 1 reçu envoyé")
m = ENVOYES[-1]
corps = m.get_body(("plain",)).get_content()
ok(m["To"] == "client@exemple.fr" and "Amicale" in m["From"] and "R20" in m["Subject"], f"en-têtes : {m['Subject']}")
ok("20,00 €" in corps and "Calendrier(s) : 2" in corps and "Belle année !" in corps, "contenu : montant, calendriers, message")
ok("pas un reçu fiscal" in corps, "mention « pas un reçu fiscal »")
ok(c.get(f"/api/adresse/{aid}/passages").json[0]["recu"] == "envoyé", "historique : reçu « envoyé »")
c.post("/api/passage", json={**vente, "email": "client@exemple.fr", "uid": "uid-recu-0001"})
ok(len(ENVOYES) == 1, "saisie renvoyée (hors ligne) : pas de second reçu")
c.post("/api/passage", json={**vente, "statut": "repasser", "email": "x@exemple.fr"})
ok(len(ENVOYES) == 1, "pas de reçu pour un passage non vendu")

print("— Vente hors secteur —")
r = c.post("/api/externe", json=dict(nom="Martin", prenom="Léa", email="lea@exemple.fr", calendriers=1,
                                     montant="10", paiement="carte", vendeur="DURAND A", envoyer_recu=True))
ok(r.json["vente"]["recu"] == "envoyé" and ENVOYES[-1]["To"] == "lea@exemple.fr"
   and "Bonjour Léa" in ENVOYES[-1].get_body(("plain",)).get_content(), "reçu envoyé, avec le prénom")
r = c.post("/api/externe", json=dict(nom="Sans", prenom="Contact", calendriers=1, montant="10",
                                     paiement="carte", vendeur="DURAND A"))
ok(r.status_code == 200, "vente hors secteur sans téléphone ni e-mail acceptée (contact facultatif)")
n = len(ENVOYES)
c.post("/api/externe", json=dict(nom="Non", prenom="Merci", email="non@exemple.fr", calendriers=1,
                                 montant="10", paiement="carte", vendeur="DURAND A", envoyer_recu=False))
ok(len(ENVOYES) == n, "case « envoyer le reçu » décochée : rien n'est envoyé")

print("— Erreurs et renvoi —")
c.post("/api/reglages/courriel", json={**base, "mot_de_passe": "mauvais"})
r = c.post("/api/passage", json={**vente, "email": "client2@exemple.fr"})
recus = c.get("/api/recus").json
ok(recus[0]["statut"] == "échec" and "mot de passe d'application" in recus[0]["erreur"], f"mot de passe refusé → échec expliqué : {recus[0]['erreur'][:60]}…")
ok(c.get(f"/api/adresse/{aid}/passages").json[0]["recu"] == "échec", "historique : reçu « échec »")
ok(p.get("/api/recus").status_code == 403, "liste des reçus réservée à l'administrateur")
c.post("/api/reglages/courriel", json={**base, "mot_de_passe": "mdp-appli"})
r = c.post(f"/api/recus/{recus[0]['id']}/renvoyer", json={"email": "corrige@exemple.fr"})
ok(r.json["recu"]["statut"] == "envoyé" and ENVOYES[-1]["To"] == "corrige@exemple.fr", "renvoyé à une adresse corrigée")
r = c.post("/api/reglages/courriel/test", json={"email": "essai@exemple.fr"})
ok(r.status_code == 200 and ENVOYES[-1]["Subject"].startswith("[ESSAI]"), "e-mail d'essai")
c.post("/api/reglages/courriel", json={**base, "mot_de_passe": "mauvais"})
r = c.post("/api/reglages/courriel/test", json={"email": "essai@exemple.fr"})
ok(r.status_code == 502 and "mot de passe" in r.json["erreur"], "essai en échec : message clair")

print("— Injection d'en-tête —")
r = c.post("/api/passage", json={**vente, "email": "a@b.fr\nBcc: victime@exemple.fr"})
ok(r.status_code == 400, "retour à la ligne dans l'adresse (injection d'en-tête) refusé")

print("— Export et effacement —")
import openpyxl  # noqa: E402
wb = openpyxl.load_workbook(io.BytesIO(c.get("/export.xlsx").data))
ok("Reçus" in wb.sheetnames and wb["Reçus"].max_row >= 4, "feuille « Reçus » dans l'export")
c.post("/api/vider", json={"mot_de_passe": S.ADMIN["mot_de_passe"]})
ok(sqlite3.connect(A.DB).execute("SELECT COUNT(*) FROM recus").fetchone()[0] == 0, "« Tout effacer » efface aussi les reçus")

S.bilan()
