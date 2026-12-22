# Installation à la caserne

Ce guide part d'un Raspberry Pi neuf et va jusqu'au premier passage enregistré. Comptez environ
une heure d'installation. Aucune connaissance particulière n'est nécessaire.

## 1. Le matériel

- Un Raspberry Pi 3, 4 ou 5, avec son alimentation officielle. Une alimentation trop faible
  provoque des lenteurs.
- Une carte microSD de 16 Go ou plus, **de bonne qualité**. Une carte ou une clé lente fait
  attendre chaque enregistrement plusieurs secondes.
- Conseillé (facultatif) : une clé USB, réservée aux sauvegardes.
- Le Pi doit rester allumé et connecté à Internet pendant toute la campagne, en Wi-Fi ou
  par câble.

## 2. Préparer le Pi

1. Sur votre ordinateur, installez **Raspberry Pi Imager** (raspberrypi.com/software).
2. Choisissez **Raspberry Pi OS Lite (64 bits)** et votre carte microSD.
3. Dans les réglages de l'Imager (roue dentée) :
   - donnez un nom au Pi, par exemple `calendrier` ;
   - créez un compte, par exemple `pompiers`, avec un mot de passe solide ;
   - activez **SSH** ;
   - renseignez le Wi-Fi si besoin.
4. Écrivez la carte, mettez-la dans le Pi et allumez-le.
5. Depuis votre ordinateur, connectez-vous :
   ```
   ssh pompiers@calendrier.local
   ```
6. Mettez le système à jour :
   ```
   sudo apt update && sudo apt full-upgrade -y
   ```

## 3. Copier le logiciel et l'installer

Sur le Pi :

```
sudo apt install -y git
git clone https://github.com/Galileo522/Kit-CalendrierPompiers.git calendrier
cd calendrier
bash pi/installer.sh
```

Sans git, copiez le dossier depuis votre ordinateur avec
`scp -r calendrier pompiers@calendrier.local:`, puis lancez `bash pi/installer.sh` sur le Pi.

Le script installe ce qu'il faut et crée le service `calendrier`, qui démarre tout seul
avec le Pi. Il affiche ensuite le **code d'installation** : notez-le.

À ce stade, le logiciel ne répond qu'au Pi lui-même. Il reste à le rendre accessible aux
téléphones.

## 4. L'accès depuis les téléphones (HTTPS)

Les téléphones doivent passer par une adresse en **https://**. Sans elle, ni la
géolocalisation (« Proches ») ni le mode hors ligne ne fonctionnent, et la connexion est
refusée. Deux solutions gratuites existent.

### Solution A : Tailscale Funnel (la plus simple)

Tailscale donne au Pi une adresse publique en HTTPS, sans toucher à la box. Les pompiers
n'installent rien : ils ouvrent l'adresse dans leur navigateur.

```
curl -fsSL https://tailscale.com/install.sh | sh
sudo tailscale up
sudo tailscale funnel --bg 8000
```

- `tailscale up` affiche un lien pour vous connecter. Créez le compte avec l'adresse e-mail
  de l'amicale, pas une adresse personnelle.
- La dernière commande affiche l'adresse du site, de la forme
  `https://calendrier.xxxx.ts.net`. Le réglage reste actif après un redémarrage.
- L'offre gratuite de Tailscale est prévue pour un usage personnel. Lisez ses conditions : si
  elles ne conviennent pas à votre usage, prenez la solution B.

### Solution B : votre nom de domaine, avec Caddy

Caddy est un serveur web libre. Il obtient et renouvelle tout seul le certificat HTTPS (Let's
Encrypt, gratuit) et transmet les visites au logiciel. Il faut pouvoir ouvrir des ports sur la
box : certains abonnements (4G/5G, IP partagée) ne le permettent pas.

1. **Un nom de domaine** qui pointe vers l'adresse IP publique de la box. Un sous-domaine
   gratuit suffit, par exemple chez DuckDNS (duckdns.org), avec l'adresse e-mail de l'amicale.
   Si l'IP de votre box change, suivez la page « install » de DuckDNS pour la mettre à jour
   automatiquement depuis le Pi.
2. **Dans les réglages de la box** : donnez au Pi une adresse locale fixe, puis redirigez les
   ports **80** et **443** (TCP) vers lui. N'ouvrez jamais le port 8000 ni le port SSH (22).
3. **Sur le Pi**, installez Caddy :
   ```
   sudo apt install -y caddy
   sudo nano /etc/caddy/Caddyfile
   ```
   Remplacez tout le contenu du fichier par ces lignes, avec votre adresse :
   ```
   calendrier.exemple.fr {
       reverse_proxy 127.0.0.1:8000
   }
   ```
   Puis rechargez-le :
   ```
   sudo systemctl reload caddy
   ```
4. Depuis un téléphone **en 4G** (pas en Wi-Fi), ouvrez `https://calendrier.exemple.fr`. En cas
   de souci : `sudo journalctl -u caddy -n 50`.

Le Pi est alors directement visible depuis Internet : gardez-le à jour
(`sudo apt update && sudo apt full-upgrade`).


### Si les enregistrements sont refusés

Le message est « Requête refusée : elle ne vient pas de ce site ». Il faut indiquer
l'adresse exacte du site au logiciel :

```
sudo systemctl edit calendrier
```

Ajoutez ces lignes, puis faites `sudo systemctl restart calendrier` :

```
[Service]
Environment=CAL_ORIGINE=https://calendrier.xxxx.ts.net
```

## 5. L'assistant d'installation

1. Ouvrez l'adresse du site et saisissez le code d'installation.
2. Choisissez le secteur : des communes entières, ou un périmètre tracé sur la carte.
3. Entrez la liste des pompiers, un nom par ligne (par exemple « DUPONT Jean »).
4. Cochez les moyens de paiement.
5. Créez **votre compte administrateur** : votre nom, un identifiant (proposé à partir du
   nom) et un mot de passe d'au moins 10 caractères. Le plus simple est une petite phrase.
6. Validez : les adresses se téléchargent depuis la Base Adresse Nationale, et le logiciel
   affiche la **liste des comptes** de l'équipe avec leur mot de passe **provisoire**.
   Imprimez-la ou notez-la : elle n'est affichée qu'une fois. Remettez à chacun son
   identifiant et son mot de passe provisoire en main propre ; il choisira le sien à sa
   première connexion.

Ensuite, dans l'onglet **Réglages** :

- indiquez le **contact pour les données personnelles** : l'adresse e-mail de l'amicale.
  Il apparaît sur la page publique « Données personnelles » et dans les reçus. Lisez
  [RGPD.md](RGPD.md) ;
- activez si vous le souhaitez les **reçus par e-mail**, avec la boîte mail de l'amicale.
  Pour Gmail, il faut un « mot de passe d'application ».

Dans l'onglet **Adresses**, créez les **tournées** et le seuil de remerciement. Pour chaque
tournée, cochez les pompiers qui la font (un binôme, une équipe) et une date prévue :

- chacun la retrouve à l'ouverture de l'appli (« Mes tournées ») ;
- seuls ses membres y saisissent des passages ; les autres la voient sur la carte. Une
  tournée sans membre reste ouverte à tous ;
- ceux qui ont activé les notifications sont prévenus sur leur téléphone ; le bouton
  « Prévenir l'équipe » envoie un rappel.

### Les comptes

Réglages › **Comptes** : créer un compte (un mot de passe provisoire s'affiche), donner un
nouveau mot de passe provisoire à qui a oublié le sien, déconnecter un téléphone perdu,
désactiver le compte de quelqu'un qui quitte la caserne (ses ventes gardent son nom), donner
les droits d'administrateur. Il reste toujours au moins un administrateur. Prévoyez-en deux,
pour ne pas dépendre d'une seule personne.

### La version installable et les notifications

Sur le téléphone, ouvrez le site puis :

- **Android (Chrome)** : menu ⋮ › « Ajouter à l'écran d'accueil » (ou « Installer l'appli ») ;
- **iPhone (Safari)** : bouton Partager › « Sur l'écran d'accueil ».

L'appli s'ouvre ensuite depuis son icône, en plein écran. Pour être prévenu des tournées :
Réglages › Mon compte › « Activer les notifications ». Sur iPhone, il faut iOS 16.4 ou plus
récent et ouvrir l'appli **depuis l'icône** de l'écran d'accueil (pas depuis Safari).
Les notifications passent par le service de notification du téléphone (Google, Apple ou
Mozilla), qui ne peut pas lire leur contenu (chiffré de bout en bout). Le Pi doit pouvoir
joindre ces services (Internet ordinaire suffit).

### Le plan des rues (facultatif, conseillé)

Il sert à la tournée des « à repasser » (bouton en haut de la carte) : les adresses à revoir
sont reliées par les **vrais chemins à pied**, avec la distance et le temps de marche. Sans
lui, les distances sont à vol d'oiseau.

Dans l'onglet **Adresses**, bloc « Plan des rues », touchez **Télécharger le plan des rues**.
Le Pi le demande à OpenStreetMap, ou à l'IGN si OpenStreetMap est saturé. Cela prend de
quelques secondes à une ou deux minutes. Ensuite, le plan est gardé sur le Pi et chaque
téléphone le garde aussi : les chemins se calculent sur place, même sans réseau. Seul le
rectangle qui entoure les adresses est envoyé, jamais une adresse ni un passage.

On peut aussi le lancer depuis le Pi : `venv/bin/python app.py reseau`. Mettez-le à jour une
fois par campagne (nouvelles rues).

Le Pi doit pouvoir joindre `overpass-api.de`, `overpass.private.coffee` et `data.geopf.fr`.
Pour d'autres serveurs, voir `CAL_OVERPASS` et `CAL_WFS_IGN` dans `pi/calendrier.service`.

## 6. Les sauvegardes (à ne pas oublier)

Si la carte du Pi lâche en pleine campagne, tout est perdu sans sauvegarde. Le script
`pi/sauvegarde.sh` copie la base et les clés du dossier `data/` sur une clé USB toutes les
heures et garde 14 jours.

1. Branchez la clé et repérez-la avec `lsblk`, par exemple `sda1`.
2. Créez le point de montage, puis ajoutez la ligne de montage à `/etc/fstab`. L'option
   `nofail` permet au Pi de démarrer même sans la clé.
   ```
   sudo mkdir -p /media/sauvegarde
   echo "/dev/sda1 /media/sauvegarde auto defaults,nofail,uid=$(id -u) 0 0" | sudo tee -a /etc/fstab
   sudo mount -a
   ```
3. Programmez la sauvegarde horaire :
   ```
   crontab -e
   ```
   Ajoutez cette ligne, en adaptant le chemin :
   ```
   0 * * * * sh /home/pompiers/calendrier/pi/sauvegarde.sh
   ```
4. Le lendemain, vérifiez avec `ls /media/sauvegarde/calendrier`.
5. Conseillé : **chiffrez les sauvegardes** (une clé USB se perd). Installez `age` sur le Pi
   (`sudo apt install age`) et sur votre ordinateur. Sur votre ordinateur :
   `age-keygen -o cle-calendrier.txt`. Copiez la ligne `age1…` qu'il affiche dans le fichier
   `pi/destinataire_age.txt` sur le Pi. Gardez `cle-calendrier.txt` en lieu sûr, **hors du
   Pi** : c'est elle qui ouvre les sauvegardes (`age -d -i cle-calendrier.txt cal_….tar.age | tar x`).

Faites aussi, de temps en temps, une copie sur un ordinateur de l'amicale. Elle protège en
cas de vol ou de dégât qui emporterait le Pi et la clé ensemble.

## 7. Les mises à jour

- **Avec git**, sur le Pi :
  ```
  cd ~/calendrier
  git pull
  bash pi/installer.sh
  ```
- **Depuis un ordinateur**, avec `pi/deployer.sh`. Réglez d'abord `pi/reglages.sh` : nom du
  Pi, compte et dossier. Le script sauvegarde la base, garde la version en ligne, envoie la
  nouvelle et vérifie que le site répond. En cas de problème, `pi/revenir.sh` remet la
  version précédente.

Les données (dossier `data/`) ne sont jamais touchées par une mise à jour. La base se met à
jour toute seule au démarrage.

Avec `pi/installer.sh`, le service est réécrit à chaque fois (vos ajouts faits avec
`systemctl edit` sont gardés). Avec `pi/deployer.sh`, recopiez aussi `pi/calendrier.service`
s'il a changé (voir l'en-tête du fichier).

### Plusieurs casernes sur le même Pi

Chaque caserne a son dossier, son service (port différent, par exemple 8001) et sa variable
`CAL_INSTANCE` (par exemple `Environment=CAL_INSTANCE=caserne2` dans son service) : sans
elle, les cookies de connexion des deux sites se mélangeraient (ils ne sont pas séparés par
port) et chacun déconnecterait l'autre.

### Compte dédié (conseillé)

Le service tourne sous le compte qui a lancé `installer.sh`. Pour qu'une faille éventuelle
ne donne accès à rien d'autre sur le Pi (vos autres services, vos clés SSH), faites-le
tourner sous un compte réservé, sans mot de passe ni shell :

```
sudo useradd --system --home-dir /opt/calendrier --shell /usr/sbin/nologin calendrier
sudo mv ~/calendrier /opt/calendrier && sudo chown -R calendrier: /opt/calendrier
```

puis, dans `/etc/systemd/system/calendrier.service`, `User=calendrier` et les chemins
`/opt/calendrier`, et `sudo systemctl daemon-reload && sudo systemctl restart calendrier`.
Le service est de toute façon enfermé dans un bac à sable (voir la fin du fichier) :
`systemd-analyze security calendrier` en donne la note.

## 8. En cas de souci

| Problème | Que faire |
|---|---|
| Le site ne répond pas | `sudo systemctl status calendrier`, puis `sudo journalctl -u calendrier -n 50` |
| Les enregistrements sont lents | `sh pi/diagnostic.sh` sur le Pi : il teste l'alimentation, la carte et le réseau |
| « Requête refusée : elle ne vient pas de ce site » | voir `CAL_ORIGINE` à la partie 4 |
| Mot de passe oublié (pompier) | l'administrateur : Réglages › Comptes › « Nouveau provisoire » |
| « Trop d'essais » à la connexion | attendre 15 minutes (une heure au plus sur un nouveau téléphone) ; un téléphone déjà utilisé avec ce compte n'est pas bloqué par les erreurs des autres |
| Mot de passe oublié (dernier administrateur) | sur le Pi, avec le compte du logiciel : `venv/bin/python app.py provisoire <identifiant>` |
| Téléphone perdu ou volé | Réglages › Comptes › « Déconnecter » sur le compte concerné |
| Pas de notification | Réglages › Mon compte › « Envoyer un essai ». Sur iPhone, ouvrir l'appli depuis son icône de l'écran d'accueil ; vérifier que les notifications du site sont autorisées dans les réglages du téléphone |
| Fin de campagne | Réglages → Données personnelles → « Fin de campagne » (voir [RGPD.md](RGPD.md)) |
| Nouvelle campagne l'an prochain | Adresses → « Tout effacer » (avec votre mot de passe), puis Réglages → retéléchargez les adresses. Les tournées et les comptes sont gardés. |
| « Ni OpenStreetMap ni l'IGN n'ont répondu » (plan des rues) | les serveurs sont parfois saturés : réessayez plus tard. Le détail sous le bouton dit quel serveur a échoué ; vérifiez que le Pi accède à Internet. L'ancien plan reste utilisable. |
| Impression du bordereau | Stats → touchez un jour du calendrier → « Imprimer le bilan ». Sur téléphone, la fenêtre d'impression permet aussi d'enregistrer en PDF. |
