# Contribuer à PMSI+

Ces règles valent pour toute modification du dépôt, qu'elle soit faite à la main
ou par un agent. Le reste (architecture, mise à jour des référentiels) est dans
le [README](README.md).

## Une entrée de nouveauté par modification visible

La page d'accueil affiche les 5 dernières mises à jour du champ choisi. Elles
viennent de `docs/assets/data/nouveautes/nouveautes.json`.

Toute modification visible par l'utilisateur du site (référentiel mis à jour,
code corrigé, nouveau thème, changement d'affichage) ajoute une entrée **en tête**
de ce fichier, **dans le même commit** :

```json
{ "date": "2026-12-11", "champ": "mco", "theme": "complications", "texte": "Liste des codes de complication mise à jour." }
```

- `date` : jour de la modification, `AAAA-MM-JJ`. Les entrées restent triées de la
  plus récente à la plus ancienne.
- `theme` : facultatif, le `slug` du thème dans `docs/assets/js/registry.js`. La page
  d'accueil en fait un lien.
- `champ` : `mco` ou `smr` pour un thème propre à un champ ; absent pour un thème
  commun ou une modification générale. Une entrée sans champ s'affiche dans les deux.
- `texte` : une phrase pour le codeur, pas pour le développeur. Dire ce qui change
  pour lui (« Bartonella henselae : code du germe B96.88 »), pas comment on l'a fait
  (« JSON régénéré »).

Plusieurs commits sur un même sujet donnent une seule entrée.

Une modification invisible pour l'utilisateur (refactorisation, script, test,
documentation) n'ajoute pas d'entrée.

## Vérification

Sur chaque pull request, l'action `.github/workflows/nouveautes.yml` :

1. lance les tests du site (`node --test`), dont un qui vérifie
   le format de `nouveautes.json` (dates, ordre, thèmes existants) ;
2. échoue si la PR modifie `data/` ou `docs/` sans modifier `nouveautes.json`.

Pour une PR qui touche `data/` ou `docs/` sans changement visible, ajouter le label
`sans-nouveaute` : la seconde vérification est alors levée.
