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
| Code C qui demande lui-même l'heure au système | `until` reconnaît les cas courants et ne promet alors rien : `SELECT date('now')` dans `sqlite3`, `numpy.datetime64("now")`, `pandas.Timestamp.now()`, tout lancement d'un autre programme. **Une extension C inconnue qui lirait l'heure en silence ne serait pas vue**, et la promesse serait fausse. `scan`, lui, compte ces lectures et passe à l'échantillonnage. Il en écarte six, sans effet sur un résultat : le générateur aléatoire d'OpenSSL, celui que `libxml2` amorce à son chargement, la recherche du fuseau local quand Python crée son module `time`, et les délais internes de `regex`, `readline` et `ncurses`. |
| Réponse d'un serveur (base de données, API) qui dépend de l'heure de ce serveur | Hors du contrat : c'est une autre entrée que l'horloge. |
| Fonction `async` | Refusée avec un message clair : l'appeler n'exécute rien. Suivre plutôt `lambda: asyncio.run(f())`. |
| Fonction dont le source est introuvable, ou modifié depuis son chargement | Aucune garantie. Les cellules d'un carnet Jupyter sont suivies, pas le code donné à `python -c`. |
| Fonction rencontrée pour la première fois hors d'un appel explicite (propriété, opérateur d'un module lointain) | Repérée par un gardien : ce premier appel ne promet rien, le suivant est suivi. |
| Valeur suivie rangée dans un objet Python que l'on donne ensuite à du code C | Cherchée jusqu'à trois objets de profondeur. Au-delà, un texte serait lu sans que ce soit noté. De même pour un attribut d'objet C rempli par une boucle ou un `with` (`for noeud.text in …`). |
| Journal (`logging`) | L'heure des messages est ignorée, puisqu'ils partent vers un fichier ou un écran. Elle est suivie si le journal est gardé en mémoire (`StringIO`, `MemoryHandler`), pas si c'est une classe `Handler` écrite par le programme. |
| **`pendulum`** et toute classe dérivée de `datetime` | L'heure y est lue en entier : aucune garantie, donc aucun intérêt à utiliser `cached`. `scan` fonctionne, par échantillonnage. `arrow`, qui enveloppe un `datetime` au lieu d'en dériver, est suivi. |
| `whenever`, `pydantic` (`default_factory=datetime.now`) et les autres bibliothèques écrites en Rust ou en C | Même chose : résultat juste, aucune garantie de durée. |
| Dates de modification des fichiers | Non décalées. |
| Fuseau local modifié en cours d'appel | Détecté : le résultat n'est pas garanti. |
| Fils d'exécution | Suivis s'ils sont lancés par la fonction ou passent par `concurrent.futures`. Pas s'ils sont créés avec le module bas niveau `_thread`. |
| `TypeError` rattrapée en silence par le programme | Un nombre suivi peut être refusé par du code C qui exige un vrai `int`. Si l'erreur sort de la fonction, l'appel est refait sans suivi ; si le programme l'avale, il peut prendre une autre branche. |

La liste des frontières avec le code C a été établie à la main puis vérifiée
par 351 petites fonctions. **Rien ne garantit qu'elle soit complète** ; voir
l'historique dans [comment ça marche](mecanisme.md#le-point-délicat--les-frontières).

## Ce que `scan` peut manquer

Un test compté comme « every instant of the period is accounted for » est couvert
par le calcul. Les autres ne sont **qu'essayés**, à des dates choisies avec soin
mais en nombre fini. Une panne qui ne dure que quelques heures, pour une
combinaison de circonstances que le rapport n'a pas essayée, passera au travers.
L'absence d'annonce n'est donc une preuve que pour la première catégorie, et le
rapport donne toujours le nombre de tests dans chacune.

Le calcul porte sur chaque test pris à part. Si un test réussit seulement parce
qu'un autre, avant lui, a choisi tel chemin à cause de la date, ce choix n'est pas
compté dans ses conditions. L'outil s'en aperçoit quand le résultat du test diffère
selon qu'il tourne seul ou avec les autres, à une des dates essayées ; pas dans les
autres cas.

Les pannes qui demandent que minuit (ou un autre instant) tombe pendant un test sont
calculées, puis essayées : trois conditions au plus par test, et douze instants
différents au plus pour toute la suite, chacun en douze relances au plus. Le rapport dit
combien de tests n'ont pas été essayés ainsi. Elles sont cherchées entre deux lectures
de l'horloge d'un même test, ou entre le chargement du fichier et le test. Un instant
qui passerait entre deux tests différents n'est pas examiné.

Un test qui tire des valeurs au hasard par un autre moyen que `hypothesis`, `random`,
`faker` ou `numpy.random` n'est pas reconnu comme tel. Il peut alors être compté comme
calculé, alors qu'il ne l'est que pour les valeurs tirées.

Un test beaucoup trop lent quand il est suivi (plus de vingt fois sa durée normale, et
au moins cinq secondes) n'est qu'essayé. Le rapport le dit.

## Coût

- Le premier appel coûte de 4 à 100 fois un appel normal, de 0,4 à 20 ms sur les
  exemples mesurés ; il faut ensuite moins de 2 µs par appel servi du cache. Une
  fonction dont la réponse change plus vite qu'elle n'est demandée n'a rien à y
  gagner.
- Une fois passée par `until`, une fonction reste instrumentée : appelée
  directement, elle tourne environ deux fois plus lentement sur des boucles
  serrées (de 7 à 8 fois pendant l'observation elle-même).
- `scan` est long. Sur les 18 projets sains, il prend de 2 à 150 fois la durée d'une
  exécution normale de la suite (une trentaine de fois pour un projet ordinaire) : de 3 secondes
  pour `itsdangerous` à 64 minutes pour `babel`, avec quatre parcours à la fois sur quatre cœurs.
  C'est un travail à lancer la nuit ou une fois par semaine, pas à chaque modification.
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
