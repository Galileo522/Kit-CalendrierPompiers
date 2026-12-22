"""
=====================================================================================
 TEST_PERIMETRE.PY : installation avec un périmètre tracé à la main
=====================================================================================
Le périmètre est un polygone de points [latitude, longitude]. Le logiciel doit :
  - refuser les tracés invalides (trop peu de points, trop grand, plat) ;
  - trouver les communes touchées (API Géo simulée, voir serveur_simule.py) ;
  - ne garder, au téléchargement, que les adresses À L'INTÉRIEUR du tracé ;
  - retirer une commune juste effleurée qui n'a aucune adresse dedans.

Lancer : python tests/test_perimetre.py
"""
import os
import sys
import tempfile

os.environ["CAL_DATA"] = tempfile.mkdtemp(prefix="calendrier-perimetre-")
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import serveur_simule as S  # noqa: E402
from serveur_simule import verifier as ok  # noqa: E402

A = S.A

print("— Géométrie —")
carre = [[0, 0], [0, 10], [10, 10], [10, 0]]
ok(A.dans_polygone(5, 5, carre) and not A.dans_polygone(15, 5, carre), "point dedans / dehors")
ok(A.rectangle_touche((8, 8, 12, 12), carre), "rectangle qui chevauche le bord : touche")
ok(A.rectangle_touche((2, 2, 3, 3), carre), "rectangle entièrement dedans : touche")
ok(A.rectangle_touche((-5, -5, 20, 20), carre), "rectangle qui englobe tout : touche")
ok(not A.rectangle_touche((20, 20, 30, 30), carre), "rectangle loin : ne touche pas")
triangle = [[0, 0], [10, 0], [0, 10]]
ok(not A.rectangle_touche((7, 7, 9, 9), triangle), "rectangle dans la boîte englobante mais hors du triangle : ne touche pas")

c = S.client()
code = open(A.CODE_INSTALLATION).read().strip()
ok(c.post("/api/installation/perimetre", json={"points": carre}).status_code == 401, "sans le code d'installation : refusé")
c.post("/api/installation/code", json={"code": code})

print("— Tracés refusés —")
for pts, att in [([[45.7, 3.3], [45.71, 3.31]], "entre 3"), ([[48, 2], [49, 2], [49, 3]], "trop grand"),
                 ([[45.7, 3.3], [45.71, 3.31], [45.72, 3.32]], "plat"), ([[45.7, "x"], [1, 2], [3, 4]], "invalide"),
                 ("pas une liste", "entre 3")]:
    r = c.post("/api/installation/perimetre", json={"points": pts})
    ok(r.status_code == 400 and att in r.json["erreur"], f"refus : {r.json['erreur']}")
r = c.post("/api/installation/perimetre", json={"points": [[45.0, 5.0], [45.01, 5.0], [45.01, 5.01]]})
ok(r.status_code == 400 and "Aucune commune" in r.json["erreur"], "tracé sans commune connue : expliqué")

print("— Communes trouvées —")
# Tracé à cheval sur l'est de Bourg-Essai et l'ouest de Val-Fictif
pts = [[46.3213, 3.2017], [46.3213, 3.2337], [46.2983, 3.2337], [46.2983, 3.2017]]
r = c.post("/api/installation/perimetre", json={"points": pts})
noms = [x["nom"] for x in r.json["communes"]]
ok(noms == ["Bourg-Essai", "Val-Fictif"], f"communes touchées : {noms} (Les Ormeaux et Arceaux, loin, exclues)")
ok(any("geometry=bbox" in u for u in S.APPELS), "étendue des communes demandée à l'API Géo (bbox, léger)")

print("— Installation et téléchargement filtré —")
codes = [x["code"] for x in r.json["communes"]]
base = dict(caserne="Caserne test", titre="", communes=codes, pompiers="DURAND A", paiements=["espèces"],
            admin=dict(S.ADMIN))
ok(c.post("/api/installation/terminer", json={**base, "perimetre": [[1, 2]]}).status_code == 400, "périmètre invalide à la fin : refusé")
ok(c.post("/api/installation/terminer", json={**base, "perimetre": pts}).status_code == 200, "installation avec périmètre")
ok(A.lire_reglages(A.sqlite3.connect(A.DB))["perimetre"]["points"] == pts, "périmètre enregistré dans les réglages")
total = 0
for cd in codes:
    j = c.post(f"/api/communes/{cd}/importer").json
    total += j["ajoutees"]
    ok(j["ajoutees"] > 0 and j["hors_perimetre"] > 0, f"{cd} : {j['ajoutees']} gardées, {j['hors_perimetre']} hors périmètre ignorées")
ads = c.get("/api/adresses").json
ok(len(ads) == total and all(A.dans_polygone(a["lat"], a["lon"], pts) for a in ads), f"{len(ads)} adresses, toutes dans le périmètre")
ok("const PERIMETRE = [[46.3213, 3.2017]" in c.get("/").data.decode(), "contour du périmètre transmis à la carte")

print("— Commune effleurée sans adresse —")
d2 = tempfile.mkdtemp(prefix="calendrier-perimetre2-")
# Deuxième installation, dans un autre dossier : on relance le module avec CAL_DATA neuf
import importlib  # noqa: E402
os.environ["CAL_DATA"] = d2
A2 = importlib.reload(A)
S.A = A2
A2.appeler_json, A2.telecharger = S.faux_appeler_json, S.faux_telecharger
c2 = A2.app.test_client()
c2.environ_base["HTTP_ORIGIN"] = "http://localhost"
c2.post("/api/installation/code", json={"code": open(A2.CODE_INSTALLATION).read().strip()})
# Tracé dans Bourg-Essai qui mord sur le rectangle de Val-Fictif sans contenir ses adresses
pts2 = [[46.3263, 3.1917], [46.3263, 3.2307], [46.3013, 3.2307], [46.3013, 3.1917]]
codes2 = [x["code"] for x in c2.post("/api/installation/perimetre", json={"points": pts2}).json["communes"]]
ok(set(codes2) == {"99001", "99002"}, "les deux communes sont touchées par le tracé")
c2.post("/api/installation/terminer", json={**base, "communes": codes2, "perimetre": pts2})
j = c2.post("/api/communes/99002/importer").json
ok(j.get("retiree") and j["ajoutees"] == 0, "Val-Fictif : aucune adresse dedans → retirée du secteur")
ok([x["code"] for x in c2.get("/api/reglages").json["communes"]] == ["99001"], "il ne reste que Bourg-Essai")

S.bilan()
