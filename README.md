# Kit CalendrierPompiers

Ce logiciel est libre et gratuit. Il a pour but d'organiser la **tournée des calendriers** d'une caserne de
sapeurs-pompiers. Chaque équipe note ses passages depuis son téléphone, la carte se colorie au
fil des portes, et la trésorerie récupère tout dans un fichier Excel.

> **Projet non officiel.** Ce logiciel est une initiative personnelle et bénévole. Il n'est ni
> édité, ni approuvé, ni demandé par un SDIS, une caserne, une amicale ou une fédération de
> sapeurs-pompiers.

Pour le moment, il a pour objectif de s'installer sur un **Raspberry Pi** (ou n'importe quel petit serveur Linux) qui appartient à la caserne ou à l'un de ses membres : les données restent chez vous.

Version actuelle : **0.1.0**, une première version encore bébé. Essayez-la en local avant de l'utiliser
pour une vraie tournée ([changements](CHANGELOG.md)).

| Carte | Tableau | Statistiques |
|---|---|---|
| ![Carte des adresses, colorées selon le résultat du passage](docs/captures/carte.png) | ![Tableau des rues avec leur avancement](docs/captures/tableau.png) | ![Statistiques de la campagne](docs/captures/stats.png) |

*Captures faites avec des données inventées par IA ; de fait, le fond de carte n'y est pas affiché et c'est un peu le chaos.*

## Voilà ce que fait le logiciel

- **Carte du secteur** : toutes les adresses du secteur sont sur une carte. À l'installation, choisissez des communes entières ou tracez votre secteur à la main. (il peut parfois y avoir un refus à la prmière installation, il suffit de recommencer une fois et normalement cela devrait fonctionner).
- **Un compte par pompier** : l'administrateur crée les comptes (mot de passe provisoire, remplacé par chacun à sa première connexion) et affecte les tournées. Chaque pompier saisit dans ses tournées, voit les statistiques générales et ses propres chiffres ; le journal dit qui a fait quoi.
- **Passages aux portes** : trois résultats possibles : vendu, à repasser ou refus. On note aussi le nombre de calendriers, le montant et le moyen de paiement. Les immeubles se suivent appartement par appartement.
- **Tournée des « à repasser »** : quand la tournée a bien avancé, le logiciel propose un parcours à pied entre les adresses « à repasser » les plus proches, pour le nombre de maisons demandé.
- **Entreprises** : une adresse peut regrouper plusieurs entreprises, chacune avec un contact facultatif.
- **Achats hors secteur** : famille, collègues, voisins d'une autre commune.
- **Tournées** : l'administrateur découpe le secteur en tournées (rues entières ou adresses précises), les confie à un ou plusieurs pompiers (binômes) avec une date prévue. Chacun retrouve ses tournées à l'ouverture de l'appli, et les autres adresses restent consultables.
- **Notifications et version installable** : l'appli s'ajoute à l'écran d'accueil comme une vraie appli, et prévient sur le téléphone quand on vous affecte une tournée (sur iPhone : iOS 16.4 ou plus récent, une fois l'appli ajoutée à l'écran d'accueil). ((cette fonctionnalité semble, pour le moment, assez capricieuse.))
- **Mode hors ligne** : les saisies sont gardées sur le téléphone et partent toutes seules au retour du réseau.
- **Reçus par e-mail** (facultatif), envoyés depuis la boîte mail de l'amicale. Ce ne sont pas des reçus fiscaux !
- **Remerciements** : à partir d'un seuil choisi par l'administrateur, la liste des donateurs à remercier est prête dans les filtres du tableau et dans l'export.
- **Tableau** par tournée puis par rue (ou par rue seulement) : on déplie une rue pour voir ses maisons, immeubles et entreprises, et une adresse pour son détail.
- **Bilans jour par jour**  chaque jour a son bilan complet (remise de caisse par pompier, par tournée) et un **bordereau à imprimer** par tournée pour la trésorerie : les sommes de chaque moyen de paiement en colonnes de 5 avec leurs sous-totaux, les totaux, les agents présents et leurs signatures.

## Le matériel nécessaire

- Un **Raspberry Pi** 3, 4 ou 5 (ou un vieux PC sous Linux), avec une carte microSD de
  qualité. Une clé USB pour les sauvegardes est conseillée.
- Un **accès en HTTPS** pour les téléphones. Tout est expliqué dans [INSTALLATION.md](INSTALLATION.md).
- Une connexion Internet au moment de l'installation, pour télécharger les adresses.

Le logiciel, les bibliothèques et les services publics utilisés (Base Adresse Nationale,
API Géo, Plan IGN, OpenStreetMap pour le plan des rues) sont gratuits, sans clé ni abonnement.
Le seul coût est le matériel ci-dessus. Vérifiez toutefois que les conditions de l'offre
gratuite de Tailscale conviennent à votre usage, ou choisissez l'autre solution d'accès du guide.

## Essayer sur son ordinateur

Il faut Python 3.11 ou plus récent. Téléchargez le kit (bouton **Code › Download ZIP**),
décompressez-le, ouvrez un terminal dans son dossier, puis :

**Linux ou macOS**

```
python3 -m venv venv
venv/bin/pip install -r requirements.txt
bash lancer_local.sh
```

**Windows (PowerShell)**

```
python -m venv venv
venv\Scripts\python -m pip install -r requirements.txt
$env:CAL_HTTP_LOCAL = "1"
venv\Scripts\python app.py
```

Dans l'ancienne « Invite de commandes » (cmd), remplacez la troisième ligne par
`set CAL_HTTP_LOCAL=1`.

Le terminal affiche un **code d'installation**. Ouvrez http://127.0.0.1:8000, saisissez le
code et suivez l'assistant : il crée votre compte administrateur et un compte (avec un mot de
passe provisoire) pour chaque pompier de la liste.

Pour recommencer à zéro, arrêtez le logiciel (Ctrl+C dans le terminal) et supprimez le dossier `data/`.

## Mettre en service à la caserne

Suivez [INSTALLATION.md](INSTALLATION.md).

## Qui fait quoi

| | Pompier | Administrateur |
|---|---|---|
| Carte, recherche, tableau | ✔ toutes les adresses | ✔ |
| Passages, entreprises, achats hors secteur | dans ses tournées (et les adresses sans tournée) | partout |
| Annuler une saisie | les siennes, pendant 15 minutes | toutes |
| Ajouter une adresse | ✔ | ✔ |
| Statistiques | générales, et ses propres chiffres | tout, par pompier |
| Coordonnées des acheteurs | les siens | toutes |
| Tournées, seuil de remerciement | voir et choisir | créer, affecter, prévenir l'équipe |
| Bilans jour par jour, bordereau, export Excel | — | ✔ |
| Comptes, réglages, communes, import, reçus par e-mail | — | ✔ |
| Données personnelles (recherche, effacement), Tout effacer | — | ✔ |

Un pompier voit le montant des ventes de ses collègues, mais pas qui les a faites.

## Sécurité

Les protections en place et la façon de signaler une faille sont dans [SECURITY.md](SECURITY.md). Pour les données personnelles, voir [RGPD.md](RGPD.md).

## Tests

```
venv/bin/python tests/lancer_tests.py
```

Les tests fonctionnent sans Internet, car les services publics, la messagerie et les
notifications sont simulés. Les données de test sont **inventées**. Ils tournent aussi sur GitHub
à chaque modification. Pour les tests dans un vrai navigateur, il faut installer une fois :

```
venv/bin/pip install playwright
venv/bin/playwright install chromium
```

## Contribuer

Les suggestions et corrections sont les bienvenues : voir [CONTRIBUTING.md](CONTRIBUTING.md).

## Licence

Logiciel libre sous licence **GNU AGPL-3.0 ou ultérieure** (texte complet dans
[LICENSE](LICENSE)). Vous pouvez l'utiliser, l'étudier, le modifier et le redistribuer
gratuitement. Si vous mettez en ligne une **version modifiée**, vous devez en proposer le
code source pour ses utilisateurs : indiquez son adresse avec `CAL_CODE_SOURCE` (voir
`pi/calendrier.service`). Le logiciel est fourni **sans aucune garantie**.

Les bibliothèques et données d'autres auteurs sont listées dans
[LICENCES-TIERS.md](LICENCES-TIERS.md). Elles sont sous licences libres ou ouvertes
(BSD, MIT, Apache, MPL, Licence Ouverte, ODbL).
