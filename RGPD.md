# Données personnelles (RGPD) : guide pour l'amicale

Ce guide explique ce que le logiciel fait pour vous, ce qui reste à faire et comment
répondre à une demande. Il ne remplace pas un avis juridique. En cas de doute, le site de
la CNIL (cnil.fr) a des fiches pour les associations.

## Qui est responsable ?

**L'amicale (ou la caserne) qui utilise le logiciel** est le *responsable du traitement* :
c'est elle qui décide de collecter ces données et de ce qu'elle en fait. Les auteurs du
logiciel n'y ont jamais accès. Le logiciel tourne sur votre matériel, et rien n'est envoyé
aux auteurs ni à un tiers.

## Quelles données ?

| Données | Personnes | Obligatoire ? | À quoi ça sert |
|---|---|---|---|
| Adresses du secteur | habitants | — (données publiques de la Base Adresse Nationale) | la carte |
| Résultat du passage, montant, moyen de paiement | habitants | oui | la tournée, la comptabilité |
| Commentaire libre, « maison conviviale » | habitants | non | la tournée (« repasser après 18 h ») |
| Nom, prénom | acheteurs hors secteur | oui | savoir qui a acheté |
| Téléphone, e-mail, adresse | acheteurs hors secteur | **non** | recontacter, remercier |
| Nom de l'entreprise, contact (nom, téléphone, e-mail) | entreprises | contact **facultatif** | la tournée, les remerciements |
| E-mail pour le reçu | acheteurs qui en demandent un | non | envoyer le reçu |
| Noms des pompiers, ventes par pompier | membres de l'équipe | oui | l'organisation |
| Compte : identifiant, mot de passe haché, rôle, tournées affectées, dernière connexion, appareils connectés (type de navigateur) | membres de l'équipe | oui | l'accès au logiciel, la sécurité |
| Cookies techniques : connexion (30 jours), téléphone déjà utilisé avec ce compte (1 an) | membres de l'équipe | oui | rester connecté ; ne pas être bloqué par les essais d'un inconnu |
| Abonnement aux notifications (adresse technique fournie par le navigateur) | membres qui les activent | non | prévenir d'une tournée |
| Adresse IP et nom de la personne pour les actions sensibles (suppressions…) | membres de l'équipe | automatique | la sécurité ; IP effacée après 6 mois |

Le logiciel **ne collecte pas** de données sensibles. Veillez à ce que les commentaires
n'en contiennent pas non plus : santé, âge, absences, religion, opinions, vie privée… Un
commentaire doit rester pratique. Le formulaire le rappelle.

## Ce que le logiciel fait pour vous

- **Page d'information publique** : `https://<votre-site>/confidentialite`. Elle est
  lisible sans mot de passe et accessible depuis la page de connexion. Elle reprend le nom
  de la caserne, le contact et la durée de conservation choisis dans Réglages. Montrez-la
  aux acheteurs qui le demandent, par exemple avec un QR code sur la feuille de tournée.
- **Contact** affiché sur cette page et dans chaque reçu par e-mail : Réglages → Caserne.
- **Minimisation** : téléphone, e-mail, adresse et contact sont toujours facultatifs.
- **Droit d'accès et d'effacement** : dans Réglages → Données personnelles (compte
  administrateur), on cherche une personne par son nom, son téléphone (écrit n'importe comment)
  ou son e-mail. On peut alors :
  - **exporter** ses données dans un fichier à lui remettre ;
  - **effacer** ses coordonnées et les commentaires qui la concernent. Les montants restent,
    car la comptabilité en a besoin.

  L'effacement est réel : la base est réécrite, il ne reste pas de trace dans le fichier.
  La recherche, l'export et l'effacement portent aussi sur les copies gardées sur le Pi (copie faite avant « Tout effacer »,
  copies faites avant une mise à jour par `pi/deployer.sh`). Les sauvegardes de la clé USB
  s'effacent seules au bout de 14 jours.
- **Fin de campagne** : un bouton efface d'un coup toutes les coordonnées :
  - les acheteurs hors secteur ;
  - les contacts d'entreprise ;
  - les e-mails des reçus.

  Les commentaires et les « maisons conviviales » ne sont effacés que si vous cochez la case.
- **Journal sans coordonnées** : une suppression est tracée (date, montant, pompier, qui l'a
  faite) sans le nom, le téléphone ni l'e-mail de la personne.
- **Accès selon le rôle** : un pompier ne voit les coordonnées que de SES acheteurs et de
  SES contacts d'entreprise ; l'export Excel, les bilans et la liste « à remercier » sont
  réservés aux administrateurs.
- **Nettoyage automatique** :
  - les adresses IP du journal sont effacées après 6 mois ;
  - la copie faite avant « Tout effacer » est supprimée après 30 jours, comme les copies
    faites avant une mise à jour (`sauvegardes/`) ; la « Fin de campagne » les supprime
    toutes tout de suite ;
  - les sessions expirées sont supprimées ;
  - l'export Excel n'est jamais gardé sur le Pi.
- **Sécurité** : un compte par personne, données sur votre matériel, HTTPS, mot de passe de
  la boîte mail chiffré, sauvegardes chiffrables. Le détail est dans [SECURITY.md](SECURITY.md).
- **Aucun service tiers ne reçoit les données des acheteurs.** Seuls les téléphones des
  pompiers contactent l'IGN pour le fond de carte, et ils n'envoient que leur adresse IP.
  Pour le **plan des rues** (chemins à pied), c'est le Pi qui contacte OpenStreetMap ou
  l'IGN, une fois : il n'envoie que le rectangle qui entoure le secteur, jamais une adresse,
  un statut ou un nom. Les chemins sont ensuite calculés sur le téléphone.
- **Notifications** : elles passent par le service de notification du téléphone du pompier
  (Google, Apple ou Mozilla). Leur contenu (nom de la tournée, date, coéquipiers) est
  chiffré de bout en bout : ce service ne peut pas le lire. Aucune donnée d'acheteur n'y
  figure.
- **Bordereau imprimé** (Stats → un jour → « Imprimer le bilan ») : il contient les sommes
  encaissées, les noms des pompiers présents et leurs signatures, rien sur les acheteurs.
  Rangez-le avec les autres pièces de trésorerie.

## Ce qui reste à faire par l'amicale

1. **Renseigner le contact** dans Réglages : de préférence une adresse e-mail de
   l'amicale, pas une adresse personnelle.
2. **Choisir la durée de conservation**, dans Réglages. Proposition : coordonnées
   effacées **3 mois** après la fin de la tournée, une fois les comptes faits.
3. **Le jour venu, effacer** : Réglages → Données personnelles → « Fin de campagne ».
   Pensez aussi :
   - aux exports Excel téléchargés sur les ordinateurs ;
   - aux sauvegardes de la clé USB, effacées toutes seules au bout de 14 jours (chiffrez-les :
     voir INSTALLATION.md, partie 6).
4. **Inscrire le traitement au registre de l'amicale**. Toute association qui traite des
   données personnelles de façon régulière doit tenir un registre des traitements. La CNIL
   propose un modèle simplifié (cnil.fr, « registre simplifié »). La fiche ci-dessous est
   prête à recopier.
5. **Limiter la diffusion** : un compte par pompier de la tournée, les droits
   d'administrateur à une ou deux personnes, l'export Excel à la trésorerie. Désactivez le
   compte de quelqu'un qui quitte l'équipe.
6. **Répondre aux demandes** sous un mois (voir plus bas).

## Fiche pour le registre des traitements (modèle)

| Rubrique | Contenu proposé |
|---|---|
| Nom du traitement | Tournée des calendriers |
| Responsable | Amicale des sapeurs-pompiers de … (adresse, représentant légal) |
| Contact | (adresse e-mail de l'amicale) |
| Finalités | Organiser la tournée de vente des calendriers ; suivre les ventes et la comptabilité ; envoyer un reçu à la demande ; adresser un courrier de remerciement aux donateurs |
| Base légale | Intérêt légitime de l'amicale (organisation de sa collecte) ; exécution de la vente pour le reçu |
| Personnes concernées | Habitants du secteur visités ; acheteurs hors secteur ; contacts d'entreprises ; membres de l'équipe |
| Données | Adresse (publique), résultat du passage, montant, moyen de paiement, commentaire pratique ; pour les acheteurs hors secteur : nom, prénom, et si fournis téléphone, e-mail, adresse ; contact d'entreprise facultatif ; e-mail pour le reçu ; noms des pompiers |
| Données sensibles | Aucune |
| Destinataires | Membres de l'équipe de tournée (comptes individuels ; coordonnées des acheteurs : celui qui a fait la vente), administrateurs et trésorerie (export) |
| Transferts hors UE | Aucun pour les données des acheteurs. Si vous utilisez une messagerie ou Tailscale hors UE, indiquez-le ici. Notifications aux pompiers : services de Google/Apple/Mozilla, contenu chiffré de bout en bout. |
| Durée de conservation | Coordonnées (noms, téléphones, e-mails) : jusqu'à … mois après la tournée ; commentaires pratiques sur les adresses : jusqu'à la tournée suivante au plus (ou effacés en fin de campagne) ; montants : durée de conservation des pièces comptables de l'amicale |
| Sécurité | Serveur appartenant à l'amicale, comptes individuels et HTTPS, journal des actions, sauvegardes chiffrées (age), effacement de fin de campagne |

## Répondre à une demande

1. **Vérifier l'identité** de la personne, sans excès : une demande venant de l'e-mail
   enregistré suffit en général.
2. Avec un compte administrateur : Réglages → **Données personnelles**.
3. Chercher la personne par son nom, son téléphone ou son e-mail.
4. **Demande d'accès** : « Exporter » donne un fichier JSON lisible, à lui envoyer.
5. **Demande d'effacement ou d'opposition** : cocher les éléments puis « Effacer ». Pensez
   aux exports Excel déjà téléchargés.
6. **Demande de correction** : modifier ou supprimer le passage concerné, puis le saisir à
   nouveau.
7. Répondre dans le **mois** qui suit la demande.

Si la personne n'est pas satisfaite, elle peut saisir la CNIL. La page publique le lui
indique.
