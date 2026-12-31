# Limites

À lire avant de confier une décision à l'outil.

## Ce qui est supposé

- **La seule entrée qui change est l'horloge** (avec les arguments). Si la
  fonction lit aussi une base de données ou le hasard, `valid_until` ne dit rien
  de ces entrées-là. C'est la même hypothèse que pour tout cache mémoire.
- **Le temps s'écoule normalement pendant l'appel.** L'horloge est modélisée à
  la microseconde, et les durées mesurées *pendant* l'exécution sont supposées
  indépendantes de la date de lancement.
- **Les règles de fuseau horaire sont celles installées aujourd'hui.** Un pays
  qui change ses règles demain rend les prévisions fausses, comme pour n'importe
  quel calcul de date future.

## Ce que `valid_until` veut dire

C'est une **garantie**, pas l'annonce d'un changement. À partir de cet instant,
la fonction suivrait un autre chemin, qui peut donner la même valeur. Sur 60 fins
successives annoncées pour `arrow.humanize`, 39 changeaient réellement le texte.

Une fonction qui lit deux fois l'horloge peut voir la limite passer entre les
deux lectures ; la garantie s'arrête alors quelques millisecondes plus tôt.

## Ce qui n'est pas suivi

| Situation | Conséquence |
|---|---|
| Heure à la microseconde donnée à du code opaque ou affichée en entier (`json.dumps(time.time())`, `str(datetime.now())`) | Aucune garantie : `valid_until` vaut l'instant de l'appel, et `cached` recalcule à chaque fois. C'est la bonne réponse : ce résultat change à chaque instant. |
| Extensions C, `sqlite3`, sous-processus, réseau | Ce qui leur est donné est figé. S'ils lisent eux-mêmes l'horloge, `until` **ne le voit pas** ; `scan` le voit et passe à l'échantillonnage. |
| Tampon C rempli case par case (`array`, champ `ctypes`), fonctions appelées par du code C sans qu'aucun argument ne le trahisse (fonction SQL enregistrée dans `sqlite3`, par exemple), valeur suivie rangée dans l'attribut d'un objet donné à du code C | Le passage peut échapper au suivi. |
| Sous-classes de `datetime` écrites par l'utilisateur | Suivies pour les cas courants (celles d'`arrow` et de `pendulum` en Python), sans garantie générale. |
| Dates de modification des fichiers | Non décalées. |
| Fuseau local modifié en cours d'appel | Détecté : le résultat n'est pas garanti. |
| Fils d'exécution lancés par la fonction | Les valeurs qu'ils reçoivent sont figées ; leurs propres lectures de l'horloge ne sont pas vues par `until`. |
| `TypeError` rattrapée en silence par le programme | Un nombre suivi peut être refusé par du code C qui exige un vrai `int`. Si l'erreur sort de la fonction, l'appel est refait sans suivi ; si le programme l'avale, il peut prendre une autre branche. |

La liste des frontières avec le code C a été établie à la main puis vérifiée
par 310 petites fonctions. **Rien ne garantit qu'elle soit complète** ; voir
l'historique dans [comment ça marche](mecanisme.md#le-point-délicat--les-frontières).

## Coût

- Le premier appel coûte de 4 à 100 fois un appel normal, de 0,4 à 20 ms sur les
  exemples mesurés ; il faut ensuite moins de 2 µs par appel servi du cache. Une
  fonction dont la réponse change plus vite qu'elle n'est demandée n'a rien à y
  gagner.
- `timeline` est lent pour une fonction qui raisonne à la minute ou à la seconde
  sur des années : autant de comportements, autant d'exécutions. `max_runs` et
  `max_seconds` bornent le travail, et `complete=False` signale les trous.

## Portée

- Python 3.11 à 3.13 (CPython). Le parcours de tests demande Linux et un
  compilateur C ; les fonctions `until`, `timeline`, `cached` et `changes` n'en
  ont pas besoin, mais elles n'ont été essayées **que sous Linux**.
- Seulement Python : une page web ou un service en Go sont hors de portée.
- `scan` ne s'occupe que de pytest.
- Le projet est jeune et n'a jamais servi en production.
