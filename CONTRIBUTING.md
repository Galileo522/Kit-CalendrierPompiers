# Contribuer

Merci de votre intérêt pour ce projet ! Ce logiciel aide les casernes à suivre la
vente des calendriers sur le terrain. Vos retours et vos idées sont précieux.

## Pour signaler un problème ou proposer une idée

Ouvrez un ticket (*Issue*) avec :
- ce que vous faisiez ;
- ce qui s'est passé ;
- ce que vous attendiez ;
- votre téléphone et votre navigateur, si c'est un souci d'affichage.

**Ne mettez jamais de données réelles dans un ticket** : pas d'adresses d'habitants, de
noms, de captures d'écran avec des coordonnées, ni de fichier `data/`.

Pour une faille de sécurité, voir [SECURITY.md](SECURITY.md).

## Pour proposer une modification du code

- Lancez les tests avant d'envoyer : `venv/bin/python tests/lancer_tests.py` (ils tournent
  aussi automatiquement sur GitHub).
- Les fins de ligne sont toujours LF (fichier `.gitattributes`), même sous Windows : ne
  désactivez pas ce réglage, sinon les scripts du Pi et la carte ne fonctionnent plus.
- Ne modifiez pas les fichiers de `static/vendor/` : ce sont des copies exactes des
  bibliothèques officielles, vérifiées par leur empreinte (SRI).
