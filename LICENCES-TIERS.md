# Logiciels et données d'autres auteurs

Le kit utilise des bibliothèques et des données publiques. Leurs licences autorisent cet
usage, à condition de les citer : c'est l'objet de ce fichier.

## Bibliothèques incluses dans le dossier `static/vendor/`

| Bibliothèque | Version | Licence | Fichier de licence |
|---|---|---|---|
| [Leaflet](https://leafletjs.com) (cartes) | 1.9.4 | BSD 2 clauses | `static/vendor/leaflet/LICENSE` |
| [Chart.js](https://www.chartjs.org) (graphiques) | 4.4.1 | MIT | `static/vendor/chartjs/LICENSE.md` |

Ce sont les fichiers officiels, non modifiés. Leurs empreintes SHA-256 sont vérifiées par le
navigateur (attribut `integrity` dans les pages).

## Bibliothèques Python installées par `pip`

Elles ne sont pas incluses dans le kit : `pip install -r requirements.txt` les télécharge.

| Bibliothèque | Licence |
|---|---|
| Flask (et Werkzeug, Jinja2…) | BSD 3 clauses |
| openpyxl | MIT |
| gunicorn | MIT |
| Flask-Compress | MIT |
| cryptography | Apache 2.0 ou BSD 3 clauses |
| pywebpush, py-vapid | MPL 2.0 |

Elles installent à leur tour leurs propres dépendances, chacune sous sa licence.

## Données et services publics

| Source | Utilisée pour | Licence et conditions |
|---|---|---|
| **Base Adresse Nationale** (adresse.data.gouv.fr) | les adresses des communes | Licence Ouverte / Open Licence 2.0 (Etalab) : il faut citer la source et la date de mise à jour. Le kit l'affiche sur la carte et dans le Résumé de l'export Excel. |
| **API Découpage administratif** (geo.api.gouv.fr) | chercher une commune ; communes d'un périmètre | Service public ouvert, sans clé |
| **Géoplateforme IGN** (data.geopf.fr) : Plan IGN et géocodage | fond de carte ; position d'une adresse ajoutée à la main | Service public ouvert, sans clé ; données sous Licence Ouverte 2.0 ; mention « IGN » affichée sur la carte |
| **OpenStreetMap** (via les serveurs Overpass : overpass-api.de, overpass.private.coffee) | plan des rues et chemins piétons, pour les vrais chemins à pied de la tournée des « à repasser » | Données © les contributeurs d'OpenStreetMap, sous licence ODbL 1.0. Le kit affiche « Chemins : © contributeurs OpenStreetMap » sur la carte quand le plan est chargé. Le plan est téléchargé une seule fois (bouton de l'onglet Adresses ou `app.py reseau`), au plus une fois toutes les 5 minutes, avec un User-Agent qui identifie le logiciel, comme le demandent les règles d'usage des serveurs Overpass. |
| **BD TOPO de l'IGN** (Géoplateforme, service WFS) | plan des rues de secours, si OpenStreetMap ne répond pas | Licence Ouverte 2.0 ; le kit affiche « Chemins : IGN BD TOPO » sur la carte |

## Données de test

Les fichiers de `tests/donnees/` sont **inventés** (communes, rues, positions fictives),
au format de la Base Adresse Nationale.
