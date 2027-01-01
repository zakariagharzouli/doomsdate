# Résultats mesurés

Tout ce qui suit a été exécuté. Les programmes de mesure sont dans
[`bench/`](../bench), leurs sorties brutes dans [`bench/results/`](../bench/results).

Une règle partout : **la vérité vient d'exécutions sans l'outil**. Soit un
processus qui ne charge jamais `ephemerides` et dont l'horloge est réglée par
`time-machine`, soit la suite de tests d'origine avec l'horloge du système
décalée.

## 1. Aurait-il prévu des pannes qui ont vraiment eu lieu ?

J'ai cherché, dans l'historique de projets libres, des réparations dont l'auteur
dit qu'elles corrigent des tests devenus faux à cause de la date. Pour chacune, on
reprend le projet **juste avant la réparation**, on fait comme si l'on était
**180 jours plus tôt**, on lance `ephemerides scan`, et l'on compare avec ce que
l'auteur a écrit.

Deux autres méthodes passent sur les mêmes projets :

- **+16 ans** : une exécution seize ans plus tard, comme le font les
  constructions reproductibles d'openSUSE ;
- **Dates régulières** : autant d'exécutions que l'outil en a utilisées (100 au
  plus), à des dates également espacées sur dix ans. Ce sont des exécutions de
  toute la suite, alors que la plupart de celles de l'outil ne portent que sur
  quelques tests. Elles disent qu'un test échouera, pas quand.

Les deux dernières colonnes de méthode comptent les tests fautifs trouvés. Les
exécutions sont notées « observées + sans instrument ».

@@RETRO@@

**Ce que ce tableau ne prouve pas.**

- **Ces cas ont servi à mettre l'outil au point.** Le tableau montre la version
  finale. À leur premier passage, `parsedatetime`, `pysaml2` et `arrow` étaient
  manqués, mal datés ou accompagnés de fausses alertes, et chacun a fait corriger un
  défaut (partie 7). Il ne dit donc pas quel serait le résultat sur un projet
  jamais vu.
- Une seule exécution « seize ans plus tard » trouve déjà des tests fautifs dans la
  plupart de ces projets, pour bien moins cher. Ce que le calcul ajoute : l'instant,
  la condition, la ligne, et les cas que cette exécution ne voit pas.
- Les cas viennent de réparations dont l'auteur **parle de la date**. Ce sont les
  pannes les plus faciles à reconnaître après coup.

**Deux écarts à la règle des 180 jours.** `khal` part 104 jours avant la réparation :
180 jours avant, c'est l'heure d'été, et ses deux tests échouent déjà. `dulwich` part 30
jours avant, car la clé en cause a été créée entre-temps.

### Une panne qui n'a pas encore eu lieu

Dépôt de `dateparser` dans son état du 28 décembre 2026 (commit `cd349a2`), parcours
lancé comme si l'on était le 17 décembre :

@@DATEPARSER@@

## 2. Se trompe-t-il sur des projets sains ?

La suite de tests de projets libres, prise telle quelle, est parcourue sur dix
ans. Ensuite la suite d'origine est relancée **sans l'outil** à des instants tirés
au hasard. On compte, pour chaque test, si le résultat annoncé est le bon.

@@CORPUS@@

« Déjà en échec » : le test échoue dès aujourd'hui dans ma machine, avec ou sans
l'outil (données ou service manquants) ; il est laissé de côté. « Hors date » : le test
ne regarde jamais l'horloge. « Calculés » : couvert par le
calcul sur les dix ans. « Essayés » : l'heure part vers du code qu'on ne suit pas,
le test n'est essayé qu'à quelques dates.

### Des tests exposés à un instant malheureux

@@CROSSINGS@@

Ces projets ont été choisis parce qu'ils manipulent des dates ; ils ne
représentent pas l'ensemble des projets Python.

## 3. Les fonctions qui utilisent de vraies bibliothèques

Chaque fonction est mise en table sur deux ans, puis exécutée pour de vrai au
début, à la fin et au milieu des périodes annoncées. Trois campagnes
(`python bench/libraries.py`, puis `--unseen`, puis `--third`), les deux
dernières avec des bibliothèques presque toutes nouvelles pour l'outil.

@@LIBRARIES@@

« Table finie » veut dire que les deux ans sont couverts en moins de 10 secondes
(60 pour la première campagne). Sinon l'outil rend le début de la table et dit
qu'elle est incomplète.

**Ces zéros sont ceux de la version finale.** À leur première exécution, les
campagnes 2 et 3 ont chacune trouvé de vraies erreurs, racontées dans
[comment ça marche](mecanisme.md#le-point-délicat--les-frontières). C'est à cela
qu'elles servaient, et c'est pourquoi une quatrième pourrait en trouver encore.

## 4. En cache : contre une durée de vie choisie à la main

Une requête par seconde pendant 30 jours, à partir du 20 décembre 2026, soit
2 592 000 requêtes par fonction. Pour chaque façon de garder le résultat : le
nombre de **réponses fausses** servies, et le nombre de calculs.

@@TTL@@

Le tableau montre aussi où l'outil n'apporte rien : quand la réponse ne change
qu'à minuit, heure du serveur, « tout expire à minuit » est aussi juste et plus
simple. Il se trompe en revanche dès qu'un fuseau ou une heure de la journée
intervient (`croniter`, `arrow_in_paris`).

### Ce que ça coûte

@@COSTS@@

Sur une boucle de calcul serrée, une fonction observée tourne environ 7 fois plus
lentement, et 2,2 fois plus lentement quand elle est appelée directement ensuite.

Un cache qui sert une réponse en 1 µs n'intéresse que des fonctions plus lentes
que cela, et dont la réponse dure plus longtemps que l'intervalle entre deux
demandes.

## 5. Programmes tirés au hasard

`bench/fuzz.py` fabrique des programmes qui combinent dates, fuseaux, chaînes,
conteneurs, boucles, exceptions, classes. Chaque table annoncée est comparée à la
vérité, en particulier de part et d'autre de chaque changement.

@@FUZZ@@

## 6. Des pannes tirées au hasard

Les projets de la partie 1 ont servi à mettre l'outil au point. `bench/bombs.py` fabrique
donc des tests neufs, par centaines. Chacun échoue quand une, deux ou trois circonstances
tirées au hasard se rencontrent : un jour de la semaine, un jour du mois, une heure, une
date butoir, une semaine 53, une liste de jours fériés… La vérité ne vient pas de l'outil :
les mêmes circonstances sont évaluées heure par heure pendant dix ans, sur des dates
ordinaires.

@@BOMBS@@

**Ce que cette mesure ne dit pas.** J'ai écrit le générateur, et ses circonstances sont
toutes du Python que l'outil sait suivre. Elle mesure la recherche des dates, pas la
rencontre avec du code inconnu. Et elle a servi, elle aussi, à la mise au
point : la version précédente trouvait 141 pannes sur 145 au premier tirage, et les tirages
suivants en ont montré cinq manquées sur 756. Le rapport les signalait toutes comme
possibles. Le tableau vient de tirages faits après ces corrections.

## 7. Ce qui n'a pas marché

L'outil a été faux plusieurs fois pendant sa mise au point. Voici ce qui a été
trouvé, et surtout **par quoi**, car cela dit quelle confiance accorder aux
chiffres ci-dessus.

| Défaut | Gravité | Trouvé par |
|---|---|---|
| Des nombres suivis lus en silence par du code C : 68 fonctions sur 227 fuyaient | fausses promesses | la 1ʳᵉ campagne de bibliothèques |
| Extensions qui demandent l'heure elles-mêmes, curseurs `sqlite3`, fils d'exécution | fausses promesses | la 2ᵉ campagne |
| Horloge gardée d'avance (`now=time.time`), propriétés et `lambda` non réécrites | fausses promesses | relecture hostile |
| Dates créées avant le premier appel (`EPOCH + (now - EPOCH)`) : « pour toujours » | fausses promesses | la 3ᵉ campagne |
| `orjson` et `sqlite3` refusaient les dates après le premier appel | gênait le programme | la 3ᵉ campagne |
| Lecture de fichiers dans une boucle `asyncio` (deux fois) ; `__del__` en échec à la fermeture ; extensions SWIG en échec | gênait le programme | les suites d'`aiohttp` et de `dulwich` |
| Calcul interrompu par une date qui n'existe pas tous les mois | plantage | la suite de `dateparser` |
| Un fichier de tests qui ne se charge plus du tout était essayé en boucle, puis déclaré sans changement | panne manquée | la suite de `pysaml2` |
| `exec` appelé sous un autre nom (`six.raise_from`) : introuvable pendant l'observation | tests perturbés | la suite de `pysaml2` |
| Heure lue par un autre programme pendant le chargement des tests : ignorée | fausse assurance | la recherche de cas voisins du précédent |
| Panne qui demande deux circonstances à la fois (le 30 juin **et** après midi) : chacune avait été vue séparément, l'outil s'arrêtait là | panne manquée | la suite de `parsedatetime` |
| `isinstance` réveille les objets paresseux ; fonction C dont le `__module__` n'est pas un texte | plantage | la suite de `celery`, qui utilise `psutil` |
| Dans une boucle, la condition citée était la première au lieu de celle qui bascule | explication fausse, date juste | la suite de `khal` |
| Test en échec chaque nuit de 0 h à 1 h : annoncé, mais avec une première date trop tardive et une fin fausse | date fausse | la suite d'`arrow` |
| Test qui échoue parfois au hasard **et** toujours à partir d'une date : mis de côté comme douteux | panne manquée | la suite de `pysaml2` |
| Test qui a besoin de ce qu'un autre a laissé derrière lui : relancé sans lui, il échouait à toutes les dates, et l'outil accusait le calendrier | fausse alerte, qui pouvait cacher une vraie panne | la relecture du tableau de la partie 1 : un même test y « échouait » en 2019 et passait en 2021 |
| Test qui ne casse que si minuit tombe entre deux de ses lectures de l'heure : le rapport disait « chaque instant est couvert » | fausse assurance de `scan` | la lecture de la réparation de `sqlglot` |
| Première version de cet essai de minuit : l'instant était visé au chronomètre et manquait les lectures rapprochées. « 0 test trouvé » dans 23 projets ne voulait rien dire | panne manquée | la vérification, à la main, d'un « 0 » trop beau sur `schedule` |
| Test qui échoue à une date quand tous tournent ensemble, et passe seul : déclaré « au hasard » | panne manquée | un petit essai écrit pour autre chose |
| `pytest-timeout` et `pytest-cov` suivis comme s'ils faisaient partie des tests ; commande `file` prise pour une lecture de l'heure : des suites entières passaient de « calculé » à « essayé » | promesses perdues, rien de faux | les suites de `werkzeug`, d'`arrow` et de `croniter` |
| Un seul test très lent quand il est suivi faisait abandonner toute la suite | plantage | la suite de `dateutil` |
| Un test interrompu parce que le suivre prenait trop de temps était compté comme un échec. Le rapport le mettait à part, car les exécutions sans instrument le démentaient | fausse alerte, écartée | la suite de `dateparser` |
| La même interruption pouvait arrêter `pytest` tout entier, une fois sur vingt environ, sous Python 3.11 seulement | plantage | nos propres tests, sur une machine chargée |
| « Est-ce récent, à quelques secondes près ? » (deux lectures arrondies à la seconde) n'était garanti que pour quelques heures | promesse trop courte, rien de faux | la suite d'`apscheduler`, dont aucun test n'était couvert par le calcul |
| Test qui tire des valeurs au hasard (`hypothesis`) : « chaque instant est couvert », alors que ce n'était vrai que pour les valeurs tirées. Sa vraie panne était mise sur le compte d'une « erreur de l'outil » | fausse assurance de `scan`, panne manquée | un essai avec les extensions courantes de `pytest` |
| Trois circonstances sur une même ligne (un vendredi, un 13, en juin) prises pour une seule : la panne du 13 juin 2031 n'était pas vue. Le rapport disait que le test n'était couvert qu'à 99,56 % | panne manquée, et signalée comme possible | un petit projet écrit pour surprendre l'outil |
| Tests impossibles à suivre : certaines fois, plus aucun essai après le milieu de la période | panne manquée | le même essai |
| `strftime('%-d')` pris pour un texte qui change à chaque microseconde | promesse trop courte, rien de faux | la suite de `dateutil`, pour la même raison |
| En corrigeant l'avant-dernier point : l'heure qui revient deux fois à l'automne, oubliée | fausse promesse, jamais livrée | des conditions tirées au hasard, une fois ce test assez sévère pour voir des erreurs glissées exprès |
| Pays qui ne change plus d'heure : une exécution faite après le dernier changement parlait aussi pour les années d'avant | fausse assurance de `scan` | les programmes aléatoires, quand on leur a fait vérifier aussi les calculs de `scan` |

Presque tout a été trouvé en confrontant l'outil à du code qu'il n'avait jamais
vu, et presque rien par ses propres tests. Chaque défaut a reçu un test permanent
et, quand c'était possible, le générateur aléatoire a appris à le produire. Mais
la règle vaut pour la suite : **du code nouveau peut encore révéler un défaut.**

Ce qui reste hors de portée est dans [les limites](limites.md).
