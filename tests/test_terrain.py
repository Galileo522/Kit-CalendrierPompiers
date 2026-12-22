"""
=====================================================================================
 TEST_TERRAIN.PY : entreprises, tournées, remerciements, maisons conviviales
=====================================================================================
Les fonctions nées sur le terrain, vérifiées côté serveur (sans navigateur) :
  1. passages en entreprise : une ou plusieurs entreprises par adresse, contact facultatif,
     doublons hors ligne, couleur de l'adresse, reçu au contact, suppression tracée ;
  2. maison conviviale ;
  3. tournées : réservées à l'administrateur, rues repérées par commune ET nom (deux communes
     peuvent avoir une « Rue de Paris »), adresses précises prioritaires sur la rue ;
  4. remerciements : seuil fixé par l'administrateur, liste par type ;
  5. export Excel : nouvelles feuilles, totaux, aucune formule ;
  6. « Tout effacer » garde les tournées.

Lancer : python tests/test_terrain.py
"""
import io
import json
import os
import sqlite3
import sys
import tempfile

os.environ["CAL_DATA"] = tempfile.mkdtemp(prefix="calendrier-terrain-")
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import serveur_simule as S  # noqa: E402
from serveur_simule import verifier as ok, bilan  # noqa: E402
from openpyxl import load_workbook  # noqa: E402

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

c = S.client()
code = open(A.CODE_INSTALLATION).read().strip()
c.post("/api/installation/code", json={"code": code})
r = c.post("/api/installation/terminer", json=dict(
    caserne="Sapeurs-pompiers de Bourg-Essai", titre="", communes=["99001", "99002"],
    pompiers="DURAND A\nMOREAU B", paiements=["espèces", "carte"], admin=dict(S.ADMIN)))
inst = r
ok(r.status_code == 200, "installation (2 communes)")
for cc in ("99001", "99002"):
    c.post(f"/api/communes/{cc}/importer")
adresses = c.get("/api/adresses").json
bourg = [a for a in adresses if a["commune"] == "Bourg-Essai"]
maison, maison2 = bourg[0], bourg[1]
# Une « Rue de Paris » dans chaque commune : même nom, deux rues différentes
r = c.post("/api/adresse", json={"voie": "Rue de Paris", "numero": "1", "commune": "99001"})
paris_bourg = r.json["adresse"]
paris_val = next(a for a in adresses if a["commune"] == "Val-Fictif" and a["voie"] == "Rue de Paris")

# Un pompier ordinaire 
p = S.pompier(inst, "DURAND A")
q = S.pompier(inst, "MOREAU B")

# ---------------------------------------------------------------------------------
print("— 1. Passages en entreprise —")
# ---------------------------------------------------------------------------------
base = dict(statut="vendu", calendriers=2, montant="30", paiement="carte")    # vendeur : la personne connectée
ok(p.post("/api/entreprise", json={**base, "statut": "pas fait", "adresse": "x"}).status_code == 400,
   "« pas fait » refusé pour une entreprise")
ok(p.post("/api/entreprise", json={**base}).status_code == 400, "adresse obligatoire")
ok(p.post("/api/entreprise", json={**base, "adresse": "x", "contact_tel": "abc"}).status_code == 400,
   "téléphone du contact invalide refusé")
ok(p.post("/api/entreprise", json={**base, "adresse": "x", "contact_email": "a@b"}).status_code == 400,
   "e-mail du contact invalide refusé")
ok(p.post("/api/entreprise", json={**base, "adresse_id": maison["id"], "plusieurs": True}).status_code == 400,
   "plusieurs entreprises à l'adresse : nom obligatoire")
r = p.post("/api/entreprise", json={**base, "adresse_id": maison["id"], "nom": "Boulangerie  MARTIN",
                                    "uid": "ent-0001-aaaa"})
e1 = r.json["entreprise"]
ok(r.status_code == 200 and e1["cle_nom"] == "boulangerie martin", "entreprise enregistrée, nom comparable")
ok(r.json["adresse"]["statut"] == "vendu" and r.json["adresse"]["montant"] == 30,
   "son adresse du secteur passe au vert, montant compté")
r = p.post("/api/entreprise", json={**base, "adresse_id": maison["id"], "nom": "Boulangerie  MARTIN",
                                    "uid": "ent-0001-aaaa"})
ok(r.json["deja"] and len(p.get("/api/entreprises").json) == 1, "même saisie renvoyée (hors ligne) : pas de doublon")
r = p.post("/api/entreprise", json={**base, "statut": "repasser", "adresse_id": maison["id"],
                                    "nom": "Garage Petit", "plusieurs": True})
ok(r.json["adresse"]["statut"] == "repasser", "2 entreprises, l'une à repasser → adresse orange (comme un immeuble)")
ok(r.json["entreprise"]["calendriers"] == 0 and r.json["entreprise"]["paiement"] == "",
   "pas de vente : calendriers et paiement remis à zéro")
r = p.post("/api/entreprise", json={**base, "adresse": "5 rue de l'Industrie, Zone Est", "nom": "Usine",
                                    "contact_nom": "Lefèvre", "contact_tel": "06 11 22 33 44"})
ok(r.json["adresse"] is None and r.json["entreprise"]["adresse_id"] is None, "adresse hors liste : pas de point sur la carte")
hist = p.get(f"/api/adresse/{maison['id']}/passages").json
ok(len(hist) == 2 and all(h["ent"] == 1 for h in hist), "historique de l'adresse : les passages en entreprise")
ok(any(h["nom_entreprise"] == "Garage Petit" for h in hist), "historique : nom de l'entreprise")
st = p.get("/api/stats").json
ok(sum(x["montant"] or 0 for x in st["par_pompier"]) == 60, "stats par pompier : ventes en entreprise comptées")

# Suppression : tracée au journal, sans les coordonnées du contact
eid = r.json["entreprise"]["id"]
ok(p.delete(f"/api/entreprise/{eid}").status_code == 200, "suppression d'un passage en entreprise")
con = sqlite3.connect(A.DB)
detail = con.execute("SELECT detail FROM journal WHERE action='suppression passage entreprise'").fetchone()[0]
ok("Usine" in detail and "Lefèvre" not in detail and "06 11" not in detail,
   "journal : l'entreprise et le montant, sans le nom ni le téléphone du contact")
ok(p.delete(f"/api/adresse/{maison['id']}").status_code == 403, "adresse avec une vente en entreprise : pas supprimable")

# ---------------------------------------------------------------------------------
print("— 2. Maison conviviale —")
# ---------------------------------------------------------------------------------
r = p.post("/api/passage", json={"adresse_id": maison2["id"], "statut": "repasser", "vendeur": "MOREAU B",
                                 "conviviale": True})
ok(r.json["adresse"]["conviviale"] == 1, "case cochée lors d'un passage : maison conviviale")
r = p.post("/api/passage", json={"adresse_id": maison2["id"], "statut": "ne veux pas", "vendeur": "MOREAU B"})
ok(r.json["adresse"]["conviviale"] == 1, "un passage sans la case ne la décoche pas")
r = p.post("/api/passage", json={"adresse_id": maison2["id"], "statut": "ne veux pas", "vendeur": "MOREAU B",
                                 "conviviale": False})
ok(r.json["adresse"]["conviviale"] == 0, "case décochée : plus conviviale")

# ---------------------------------------------------------------------------------
print("— 3. Tournées —")
# ---------------------------------------------------------------------------------
ok(p.post("/api/tournees", json={"nom": "Centre"}).status_code == 403, "créer une tournée : réservé à l'administrateur")
ok(p.get("/api/tournees").json == [], "les pompiers voient les tournées (aucune pour l'instant)")
# c est l'installateur : il sort de l'assistant en administrateur
r = c.post("/api/tournees", json={"nom": "Centre"})
ok(r.status_code == 200, "l'administrateur crée une tournée")
tid = r.json["id"]
ok(c.post("/api/tournees", json={"nom": "centre"}).status_code == 409, "deux tournées du même nom refusées")
ok(c.post("/api/tournees", json={"nom": "  "}).status_code == 400, "nom vide refusé")
tid2 = c.post("/api/tournees", json={"nom": "Val"}).json["id"]
r = c.post(f"/api/tournees/{tid}", json={"voies": [{"commune": "Bourg-Essai", "voie": "Rue de Paris"},
                                                    {"commune": "Bourg-Essai", "voie": "Rue inventée"},
                                                    "n'importe quoi"]})
t = next(x for x in r.json["tournees"] if x["id"] == tid)
ok(t["voies"] == [{"commune": "Bourg-Essai", "voie": "Rue de Paris"}], "rues inconnues ignorées")
c.post(f"/api/tournees/{tid2}", json={"voies": [{"commune": "Val-Fictif", "voie": "Rue de Paris"}]})
ts = {x["id"]: x for x in c.get("/api/tournees").json}
ok(ts[tid]["voies"] == [{"commune": "Bourg-Essai", "voie": "Rue de Paris"}]
   and ts[tid2]["voies"] == [{"commune": "Val-Fictif", "voie": "Rue de Paris"}],
   "« Rue de Paris » de chaque commune dans sa propre tournée (pas de mélange)")
# Une rue ne peut être que dans une tournée : la mettre dans « Centre » la retire de « Val »
c.post(f"/api/tournees/{tid}", json={"voies": [{"commune": "Bourg-Essai", "voie": "Rue de Paris"},
                                               {"commune": "Val-Fictif", "voie": "Rue de Paris"}]})
ts = {x["id"]: x for x in c.get("/api/tournees").json}
ok(len(ts[tid]["voies"]) == 2 and ts[tid2]["voies"] == [], "une rue ajoutée ailleurs quitte son ancienne tournée")
# Adresse précise : prioritaire sur la rue
r = c.post(f"/api/tournees/{tid2}", json={"adresses": [paris_val["id"], 999999, True, "abc"]})
ts = {x["id"]: x for x in r.json["tournees"]}
ok(ts[tid2]["adresses"] == [paris_val["id"]], "adresse précise ajoutée (ids invalides ignorés)")
r = c.post(f"/api/tournees/{tid}", json={"nom": "Centre-ville"})
ok(any(x["nom"] == "Centre-ville" for x in r.json["tournees"]), "tournée renommée")
ok(p.delete(f"/api/tournees/{tid2}").status_code == 403, "supprimer : réservé à l'administrateur")
j = json.loads(sqlite3.connect(A.DB).execute(
    "SELECT detail FROM journal WHERE action='tournée modifiée' ORDER BY id DESC LIMIT 1").fetchone()[0])
ok(j.get("nouveau nom") == "Centre-ville", "modifications des tournées tracées au journal")

# ---------------------------------------------------------------------------------
print("— 4. Remerciements —")
# ---------------------------------------------------------------------------------
ok(p.get("/api/remerciements").json == {"seuil": None, "lignes": []}, "pas de seuil au départ")
ok(p.post("/api/remerciements/seuil", json={"seuil": 30}).status_code == 403, "seuil : réservé à l'administrateur")
ok(c.post("/api/remerciements/seuil", json={"seuil": 0}).status_code == 400, "seuil hors limites refusé")
ok(c.post("/api/remerciements/seuil", json={"seuil": "25,5"}).json["seuil"] == 25.5, "seuil réglé (virgule acceptée)")
p.post("/api/externe", json=dict(nom="Bernard", prenom="Lucie", calendriers=1, montant="20", paiement="carte",
                                 vendeur="DURAND A"))
p.post("/api/externe", json=dict(nom="BERNARD", prenom="lucie", calendriers=1, montant="10", paiement="espèces",
                                 vendeur="DURAND A"))
p.post("/api/passage", json={"adresse_id": paris_bourg["id"], "statut": "vendu", "calendriers": 1, "montant": "40",
                             "paiement": "carte", "vendeur": "DURAND A"})
ok(p.get("/api/remerciements").json["lignes"] == [], "liste « à remercier » : réservée à l'administrateur")
lignes = c.get("/api/remerciements").json["lignes"]
types = sorted({x["type"] for x in lignes})
ok(types == ["Entreprise", "Habitant", "Hors secteur"], f"à remercier : habitants, entreprises, hors secteur ({types})")
lucie = [x for x in lignes if x["type"] == "Hors secteur"]
ok(len(lucie) == 1 and lucie[0]["montant"] == 30, "même personne (casse différente) : achats additionnés")
ok(any(x["type"] == "Habitant" and x["commune"] == "Bourg-Essai" and x["adresse"] == "1 Rue de Paris" for x in lignes),
   "habitant à remercier, avec sa commune (pour le courrier)")

# ---------------------------------------------------------------------------------
print("— 5. Export Excel —")
# ---------------------------------------------------------------------------------
c.post("/api/entreprise", json={**base, "adresse": "=HYPERLINK(\"http://x\")", "nom": "=1+1"})
ok(p.get("/export.xlsx").status_code == 403, "export : réservé à l'administrateur")
r = c.get("/export.xlsx")
wb = load_workbook(io.BytesIO(r.data))
noms = wb.sheetnames
ok(all(any(n.startswith(x) for n in noms) for x in ("Entreprises", "Par tournée", "Remerciements")),
   f"feuilles Entreprises, Par tournée, Remerciements ({len(noms)} feuilles)")
formules = [c_.coordinate for ws in wb.worksheets for row in ws.iter_rows() for c_ in row if c_.data_type == "f"]
ok(not formules, "aucune formule dans l'export (« =1+1 » reste du texte)")
tour = {row[0].value: row for row in wb["Par tournée"].iter_rows(min_row=2)}
n_paris = sum(1 for a in p.get("/api/adresses").json if a["voie"] == "Rue de Paris")
ok("Centre-ville" in tour and tour["Centre-ville"][2].value == n_paris - 1,
   f"par tournée : les {n_paris - 1} adresses des deux « Rue de Paris » dans « Centre-ville », sauf l'adresse précise")
ok("Val" in tour and tour["Val"][2].value == 1, "par tournée : l'adresse précise compte dans « Val »")
resume = {row[0].value: row for row in wb["Résumé"].iter_rows()}
ok("Entreprises hors liste (nb de ventes)" in resume, "résumé : entreprises hors liste")
ok(not os.path.exists(os.path.join(A.DATA, "dernier_export.xlsx")), "aucune copie de l'export gardée sur la machine")

# ---------------------------------------------------------------------------------
print("— 6. « Tout effacer » —")
# ---------------------------------------------------------------------------------
r = c.post("/api/vider", json={"mot_de_passe": S.ADMIN["mot_de_passe"]})
ok(r.status_code == 200 and p.get("/api/entreprises").json == [], "tout effacé, entreprises comprises")
ts = {x["nom"]: x for x in p.get("/api/tournees").json}
ok(len(ts["Centre-ville"]["voies"]) == 2, "les tournées (rues) sont gardées pour l'année suivante")

bilan()
