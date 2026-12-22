# Sécurité

## Signaler une faille

Merci de **ne pas** ouvrir de ticket public pour une faille de sécurité.

Utilisez le signalement privé de GitHub : onglet **Security** du dépôt, puis
**Report a vulnerability**. Décrivez le problème, comment le reproduire et ce qu'il permet.
Vous recevrez une réponse dès que possible.
Une correction sera publiée avec une mention
dans [CHANGELOG.md](CHANGELOG.md), et votre nom ou pseudo si vous le souhaitez.

Ce projet est tenu par un bénévole : comptez quelques jours.

## Versions suivies

Seule la dernière version publiée reçoit des corrections. Pour mettre à jour une
installation, voir [INSTALLATION.md](INSTALLATION.md), partie 7.

## Ce qui est en place

La plupart de ces protections sont vérifiées par des tests automatiques (`tests/`), lancés sur
GitHub à chaque modification.

| Domaine | Protection |
|---|---|
| Comptes | Un compte par personne, deux rôles (pompier, administrateur) ; mots de passe hachés (scrypt), 10 caractères minimum, mots de passe courants refusés ; mot de passe provisoire à remplacer à la première connexion |
| Connexion | Limite d'essais par compte et par adresse IP (par /64 en IPv6) : un pompier qui se trompe ne bloque pas la caserne, et des essais venus d'ailleurs ne bloquent pas un téléphone déjà utilisé ; au plus 2 vérifications de mot de passe en même temps ; même réponse pour un identifiant inconnu |
| Sessions | Gardées sur le serveur (seule l'empreinte du jeton est en base) : la déconnexion, un changement de mot de passe ou la désactivation d'un compte coupent vraiment l'accès ; « déconnecter mes autres appareils » ; cookie `__Host-`, `Secure`, `HttpOnly`, `SameSite`, un nom par instance |
| Droits | Saisie limitée aux tournées de la personne ; coordonnées des acheteurs, bilans, export et réglages réservés à l'administrateur ; une saisie s'annule par son auteur pendant 15 minutes, ensuite par l'administrateur seulement |
| Requêtes | Requêtes venues d'autres sites refusées (CSRF) ; déconnexion en POST |
| Page | Politique de sécurité du contenu (CSP) stricte avec *nonce* ; aucun script ni bibliothèque chargé depuis un site extérieur ; empreintes d'intégrité (SRI) |
| Saisies | Échappement systématique (XSS) ; requêtes SQL paramétrées ; tailles limitées ; heure de saisie plausible (48 h) et heure de réception gardée |
| Export Excel | Aucune formule exécutable |
| Messagerie | Mot de passe de la boîte mail chiffré (Fernet), jamais renvoyé au navigateur ; envoi toujours chiffré |
| Notifications | Envoi seulement vers les services de Google, Apple, Mozilla et Microsoft ; contenu chiffré de bout en bout (Web Push) ; clé VAPID lisible par le seul logiciel |
| Traçabilité | Journal des actions sensibles avec le nom de la personne, sans coordonnées personnelles |
| Serveur | Service systemd en bac à sable (système en lecture seule, dossiers personnels invisibles, aucun privilège) |
| Sauvegardes | Chiffrables avec `age` (la clé de déchiffrement reste hors du Pi) |
| Données de la caserne | Jamais dans le dépôt (`.gitignore`) : base, clés, code d'installation |

## Limites connues

- La **sécurité du Pi** dépend aussi de vous :
  - mises à jour du système (`sudo apt full-upgrade`) ;
  - mot de passe solide du compte ;
  - SSH par clé de préférence ;
  - le Pi rangé dans un endroit sûr.
- Le chiffrement du mot de passe de la boîte mail protège les **copies** de la base, pas
  un Pi déjà piraté. Utilisez un mot de passe d'application propre au logiciel, révocable
  à tout moment.
- Le bac à sable du service n'a pas été essayé sur toutes les versions de Raspberry Pi OS : s'il
  empêche le démarrage, `sudo journalctl -u calendrier` dit quelle protection gêne.
- Un administrateur voit tout : choisissez-en peu, et des personnes de confiance.
