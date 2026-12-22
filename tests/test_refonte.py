"""
=====================================================================================
 TEST_REFONTE.PY : bilans jour par jour, bordereau, créneaux, plan des rues
=====================================================================================
Sans navigateur, avec les faux services Internet de serveur_simule.py :
  - /api/bilan : chaque jour, en tout, par tournée (rues repérées par commune + nom) et
    par pompier, avec chaque somme encaissée par moyen de paiement (bordereau 5 par 5) ;
  - /api/stats : les meilleurs créneaux (jour de la semaine × heure) ;
  - /api/reseau : plan des rues téléchargé en arrière-plan depuis OpenStreetMap, ou
    depuis l'IGN s'il ne répond pas ; seul le rectangle de la zone est envoyé ;
  - tout cela réservé aux pompiers connectés.

Lancer : python tests/test_refonte.py
"""
import os
import sqlite3
import sys
import tempfile
import time
import urllib.parse

os.environ["CAL_DATA"] = tempfile.mkdtemp(prefix="calendrier-refonte-")
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import serveur_simule as S  # noqa: E402
from serveur_simule import verifier as ok, bilan  # noqa: E402

A = S.A

c = S.client()
code = open(A.CODE_INSTALLATION).read().strip()
c.post("/api/installation/code", json={"code": code})
r = c.post("/api/installation/terminer", json=dict(
    caserne="Sapeurs-pompiers de Bourg-Essai", titre="", communes=["99001", "99002"],
    pompiers="DURAND A\nMOREAU B", paiements=["espèces", "carte", "chèque"], admin=dict(S.ADMIN)))
inst = r
ok(r.status_code == 200, "installation (2 communes)")
for cc in ("99001", "99002"):
    c.post(f"/api/communes/{cc}/importer")
adresses = c.get("/api/adresses").json
bourg = [a for a in adresses if a["commune"] == "Bourg-Essai"]
paris_val = next(a for a in adresses if a["commune"] == "Val-Fictif" and a["voie"] == "Rue de Paris")
# Une « Rue de Paris » aussi à Bourg-Essai : même nom de rue, deux tournées différentes
paris_bourg = c.post("/api/adresse", json={"voie": "Rue de Paris", "numero": "1", "commune": "99001"}).json["adresse"]

# ---------------------------------------------------------------------------------
print("— 1. Accès —")
# ---------------------------------------------------------------------------------
anonyme = S.client()
for url in ("/api/bilan", "/api/reseau", "/api/reseau/info"):
    ok(anonyme.get(url).status_code == 401, f"{url} : refusé sans connexion")
ok(anonyme.post("/api/reseau").status_code == 401, "téléchargement du plan : refusé sans connexion")

p = S.pompier(inst, "DURAND A")
q = S.pompier(inst, "MOREAU B")

# ---------------------------------------------------------------------------------
print("— 2. Bilan de chaque jour et bordereau —")
# ---------------------------------------------------------------------------------
t1 = c.post("/api/tournees", json={"nom": "Tournée 1 — Centre"}).json
t1 = t1.get("tournee", t1)["id"]
t2 = c.post("/api/tournees", json={"nom": "Tournée 2 — Val"}).json
t2 = t2.get("tournee", t2)["id"]
c.post(f"/api/tournees/{t1}", json={"voies": [{"commune": "Bourg-Essai", "voie": "Rue de Paris"}]})
c.post(f"/api/tournees/{t2}", json={"voies": [{"commune": "Val-Fictif", "voie": "Rue de Paris"}]})

vente = dict(statut="vendu", calendriers=1, vendeur="DURAND A")
sommes = [("10", "espèces"), ("15", "espèces"), ("5", "carte"), ("12", "espèces"), ("10", "espèces"),
          ("20", "espèces"), ("8", "chèque")]
for montant, paiement in sommes:          # 7 ventes à la même adresse de Bourg-Essai
    ok(p.post("/api/passage", json={**vente, "adresse_id": paris_bourg["id"], "montant": montant,
                                     "paiement": paiement}).status_code == 200, f"vente {montant} € ({paiement})")
# MOREAU B, avec son propre compte (le vendeur est toujours la personne connectée)
q.post("/api/passage", json={**vente, "adresse_id": paris_val["id"], "montant": "30", "paiement": "carte"})
q.post("/api/passage", json={"adresse_id": bourg[0]["id"], "statut": "repasser"})
q.post("/api/externe", json=dict(nom="Dupont", prenom="Marie", calendriers=1, montant="10", paiement="espèces"))
p.post("/api/entreprise", json={**vente, "adresse": "3 avenue de l'Europe", "nom": "Garage", "montant": "25",
                                "paiement": "chèque"})
# Un passage de la veille, pour avoir deux jours
con = sqlite3.connect(A.DB)
hier = con.execute("SELECT date(MAX(date), '-1 day') FROM passages").fetchone()[0]
con.execute("UPDATE passages SET date = ? || ' 18:30:00' WHERE adresse_id = ?", (hier, paris_val["id"]))
con.commit()

ok(p.get("/api/bilan").status_code == 403, "bilans (remise de caisse) : réservés à l'administrateur")
b = c.get("/api/bilan").json
ok(b["paiements"] == ["espèces", "carte", "chèque"], f"moyens de paiement dans l'ordre de l'installation : {b['paiements']}")
ok(len(b["jours"]) == 2 and b["jours"][0]["jour"] > b["jours"][1]["jour"], "deux jours, du plus récent au plus ancien")
jour = b["jours"][0]
noms = [t["nom"] for t in jour["tournees"]]
ok(noms[0] == "Tournée 1 — Centre" and noms[-1] == "Hors tournée", f"tournées du jour : {noms}")
ok("Tournée 2 — Val" not in noms, "la vente de Val-Fictif (même nom de rue, autre commune) est dans la tournée de la veille")
centre = jour["tournees"][0]
ok(centre["montants"]["espèces"] == [10, 15, 12, 10, 20] and centre["montants"]["carte"] == [5]
   and centre["montants"]["chèque"] == [8], f"chaque somme encaissée, dans l'ordre : {centre['montants']}")
ok(centre["montant"] == 80 and centre["paiements"]["espèces"] == 67, "totaux de la tournée")
ok(centre["noms"] == ["DURAND A"], "agents présents sur la tournée")
hors = jour["tournees"][-1]
ok(hors["montants"] == {"espèces": [10], "chèque": [25]}, "hors tournée : achat hors secteur et entreprise hors liste")
ok("montants" not in jour["total"] and "montants" not in jour["pompiers"][0],
   "le détail des sommes n'est donné que par tournée")
ok([x["nom"] for x in jour["pompiers"]] == ["DURAND A", "MOREAU B"], "pompiers par ordre alphabétique")
veille = b["jours"][1]
ok(veille["tournees"][0]["nom"] == "Tournée 2 — Val" and veille["total"]["montant"] == 30, "la veille : Tournée 2, 30 €")

# ---------------------------------------------------------------------------------
print("— 3. Meilleurs créneaux —")
# ---------------------------------------------------------------------------------
s = p.get("/api/stats").json
cr = s.get("par_creneau") or []
ok(cr and all({"jour_semaine", "heure", "passages", "ventes"} <= set(x) for x in cr), "créneaux jour × heure")
ok(sum(x["passages"] for x in cr) == 10, "les passages aux portes et en entreprise, pas les achats hors secteur")

# ---------------------------------------------------------------------------------
print("— 4. Plan des rues (chemins à pied) —")
# ---------------------------------------------------------------------------------
ok(p.get("/api/reseau").status_code == 404 and not p.get("/api/reseau/info").json["present"], "pas encore de plan")


def telecharger(client):
    r = client.post("/api/reseau")
    for _ in range(100):
        etat = client.get("/api/reseau/info").json.get("telechargement", {})
        if etat.get("etat") != "en cours":
            return r, etat
        time.sleep(0.1)
    return r, {"etat": "trop long"}


S.APPELS.clear()
r, etat = telecharger(p)
ok(r.status_code == 202 and etat.get("etat") == "ok", f"téléchargement en arrière-plan : {etat}")
info = p.get("/api/reseau/info").json
ok(info["present"] and info["source"].startswith("OpenStreetMap") and info["aretes"] > 100,
   f"plan enregistré : {info['noeuds']} points, {info['aretes']} tronçons ({info['source']})")
plan = p.get("/api/reseau").json
ok(len(plan["noeuds"]) == info["noeuds"] and all(len(a) == 2 for a in plan["aretes"][:50]), "plan servi au téléphone")
lats = [a["lat"] for a in adresses if a["lat"] is not None]
ok(plan["zone"][0] < min(lats) and plan["zone"][2] > max(lats), "la zone couvre toutes les communes du secteur")
envoye = " ".join(urllib.parse.unquote_plus(u) for u in S.APPELS)
ok(len(S.APPELS) == 1 and "Rue de Paris" not in envoye and "Bourg-Essai" not in envoye,
   "une seule requête, avec seulement le rectangle de la zone (aucune adresse)")
ok(p.post("/api/reseau").status_code == 429, "pas deux téléchargements en 5 minutes")
journal = con.execute("SELECT detail FROM journal WHERE action = 'plan des rues téléchargé'").fetchall()
ok(len(journal) == 1, "téléchargement noté dans le journal")

A.DERNIER_RESEAU[0] = 0
S.RESEAU_MODE["mode"] = "ign"
r, etat = telecharger(p)
ok(etat.get("etat") == "ok" and p.get("/api/reseau/info").json["source"].startswith("IGN"),
   "OpenStreetMap indisponible : plan de secours de l'IGN")

A.DERNIER_RESEAU[0] = 0
S.RESEAU_MODE["mode"] = "aucun"
r, etat = telecharger(p)
ok(etat.get("etat") == "erreur" and "IGN" in etat.get("message", ""), f"tout indisponible : erreur expliquée ({etat.get('message', '')[:60]}…)")
ok(p.get("/api/reseau/info").json["source"].startswith("IGN"), "l'ancien plan est gardé")

bilan()
