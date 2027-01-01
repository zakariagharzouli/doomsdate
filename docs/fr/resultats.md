# Résultats mesurés

Tout ce qui suit a été exécuté. Les programmes de mesure sont dans
[`bench/`](../../bench), leurs sorties brutes dans [`bench/results/`](../../bench/results).

Une règle partout : **la vérité vient d'exécutions sans l'outil**. Soit un
processus qui ne charge jamais `doomsdate` et dont l'horloge est réglée par
`time-machine`, soit la suite de tests d'origine avec l'horloge du système
décalée.

Les parties 1 et 2 ont été mesurées avec le commit `2712e2a`, les autres avec `b4ffe69` ou un commit suivant. Ce qui a
changé entre-temps : le nom, les mots du rapport, et les deux défauts trouvés sur les machines de GitHub (partie 7).

## 1. Aurait-il prévu des pannes qui ont vraiment eu lieu ?

J'ai cherché, dans l'historique de projets libres, des réparations dont l'auteur
dit qu'elles corrigent des tests devenus faux à cause de la date. Pour chacune, on
reprend le projet **juste avant la réparation**, on fait comme si l'on était
**180 jours plus tôt**, on lance `doomsdate scan`, et l'on compare avec ce que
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

| Projet | Écrit par l'auteur de la réparation | Annoncé 180 jours plus tôt | Tests | Cause désignée | +16 ans | Dates régulières | Exécutions |
|---|---|---|---:|---|---:|---:|---:|
| aiohttp-2023 | Make tests pass after year 2039 | 2039-01-01 12:00:00 | 1 | `now >= 2039-01-01 12:00:00+00:00` | 0 | 0 | 3+22 |
| aiohttp-2026 | Make tests pass after year 2027 | 2027-05-31 10:00:06 | 2 | *trouvé par essais : heure lue par du code C* | 2 | 2 | 50+60 |
| arrow | Allow test failures on humanize month tests | 2020-07-07 00:00:00 | 2 | `abs(round((….replace(tzutc(), 0).replace(0) - combine(….date(), 00:00:` | 0 | 2 | 56+205 |
| botocore | Without this patch, at least 2 tests failed in 2020 | 2020-01-01 00:00:00 | 2 | `(now.replace(0, 0, 0, 0).replace(2020, 1, 1, 0, 0, 0, 0).replace(tzloc` | 2 | 2 | 13+383 |
| dateparser-january | use current year in test_search_dates_with_prepositions | 2026-01-01 00:00:00 | 243 | `now.replace(None).replace(1, 12, 0, 0, 0, 0, None, 0).replace(None).re` | 1 | 243 | 30+596 |
| dateparser-november | the test fails from 2027-01-01 | 2027-01-01 00:00:00 | 451 | `now.replace(9, 15, 0, 0, 0, 0, None, 0).replace(None).replace(zoneinfo` | 1 | 1 | 110+377 |
| dulwich | Make tests pass after 2023-03-30 | 2023-03-30 13:10:22 | 2 | *trouvé par essais : heure lue par un autre programme* | 2 | 2 | 42+58 |
| faker | ISSUE-1123 handle leap day year shifts | 2020-02-29 00:00:00 | 6 | `now.date().replace((now.date().year - 19))` | 0 | 0 | 19+221 |
| keystoneauth | Make tests pass in 2020 | 2019-12-31 23:58:10 | 2 | `now + 0:02:00 > 2020-01-01 00:00:10.000123` | 2 | 2 | 12+25 |
| keystonemiddleware | Make tests pass in 2022 | 2022-10-03 16:56:01 | 2 | `now + 0:02:00 > 2022-10-03 16:58:01` | 2 | 2 | 12+112 |
| khal | Make tests independent of current date | 2016-03-13 06:59:59 | 2 | `now < 2016-03-13 07:00:00` | 2 | 2 | 22+95 |
| mitmproxy | Fix tests after 2037 | 2037-07-15 00:00:00 | 1 | `now >= 2131228800` | 1 | 1 | 3+12 |
| parsedatetime | failed on June 30th after noon and […] on February 28th of a leap year | 2026-06-30 12:00:00 | 2 | `now < now.replace(6, 30, 12, 0, 0, 0, None, 0)` | 0 | 0 | 61+194 |
| PyGithub | Without this patch, tests fail after 2024-11-25 | 2024-11-25 00:59:42 | 1 | `now > 2024-11-25 00:59:42+00:00` | 1 | 1 | 12+40 |
| pysaml2-2020 | Allow tests to pass after 2020 | 2020-02-10 00:00:03 | 90 | `now.strftime('%Y-%m-%dT%H:%M:%SZ')` | 90 | 90 | 81+289 |
| pysaml2-2024 | Make tests pass after 2024 | 2020-02-10 09:59:30 | 2 | *trouvé par essais* | 2 | 6 | 85+122 |
| python-keystoneclient | Without this patch, build failed after 2019-12-31 | 2019-12-31 23:58:10 | 19 | `now + 0:02:00 > 2020-01-01 00:00:10.000123` | 19 | 19 | 11+101 |
| python3-saml-august | tests: make tests pass in 2020 | 2020-06-17 14:59:14 | 14 | `(now - 1970-01-01 00:00:00) // 0:00:01 >= 1592405954` | 14 | 14 | 108+134 |
| python3-saml-may | Make tests pass in 2020 | 2020-03-05 18:19:42 | 15 | *trouvé par essais* | 15 | 15 | 109+158 |
| tempora | Fix broken assumption for leap year | 2023-02-28 18:11:00 | 1 | `(now + 365 days, 5:49:00).replace(now.year)` | 0 | 0 | 14+77 |
| trustme | broke tests […] when running after 2038-01-01 | 2038-01-01 00:00:00 | 6 | `now <= 2038-01-01 00:00:00` | 6 | 6 | 16+17 |
| tuf-2026 | re-sign repository_data with an expiry in 2050 | 2030-01-01 00:00:00 | 28 | `now >= 2030-01-01 00:00:00+00:00` | 28 | 28 | 100+91 |
| urllib3 | expects the current date to be no more than two years in the future of RECENT_DATE | 2017-12-31 00:00:00 | 1 | `(now - 730 days, 0:00:00).date() < 2016-01-01` | 1 | 1 | 2+9 |

**Ce qu'on y lit.** 23 cas ont pu être rejoués.

- Dans 22 cas, la panne annoncée est celle que l'auteur a réparée : mêmes fichiers, ou
  tests qui lisent ces fichiers.
- Dans le 23ᵉ, `pysaml2-2024`, deux tests sont annoncés à juste titre, mais **pour une autre
  raison** (un fichier périmé le 10 février 2020). La panne de 2024 décrite par l'auteur ne se
  produit pas sur ma machine : l'exécution « +16 ans » ne la montre pas non plus.
- L'exécution « +16 ans » ne voit rien dans 5 cas (`aiohttp-2023`, `arrow`, `faker`,
  `parsedatetime`, `tempora`), et un seul test sur 243 et sur 451 dans les deux cas
  `dateparser`.
- Pour les dates régulières, c'est 4 cas sans rien, et un seul test sur 451 dans
  `dateparser-november`.

**Vérification.** Chaque annonce a été comparée aux exécutions à dates régulières, faites
sans l'outil : 32 813 comparaisons, 5 démenties. Les cinq viennent de trois tests de
`pysaml2-2020` qui échouent de temps en temps au hasard, quelle que soit la date. Relancés
40 fois sans l'outil à une même date, ils échouent de 1 à 3 fois
([`by_chance.txt`](../../bench/results/by_chance.txt)). À l'inverse, quatre tests de
`pysaml2-2024`, de la même famille, ont échoué à certaines de ces dates sans avoir été
annoncés. L'outil avait signalé l'un comme échouant au hasard et un autre comme douteux.

**Trois cas choisis n'ont pas pu être rejoués.** `aiosmtplib` demande Python 3.9,
`holidays-2019` Python 2, et la réparation de `celery` ne concernait finalement aucun test.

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

### Des pannes trouvées dans un projet actuel

Dépôt de `dateparser` dans son état du 28 décembre 2026 (commit `cd349a2`), parcours
lancé comme si l'on était le 17 décembre :

`tests/test_search.py` fabrique une date avec l'année en cours, le mois d'avril et **le jour d'aujourd'hui** (ligne
3949). Le 31 du mois, cela donne un 31 avril, et Python refuse : le fichier entier ne se charge plus, soit 733 tests
perdus. L'outil annonce le 31 décembre 2026 comme première date, confirmée par des exécutions sans instrument. Il trouve
ensuite un second défaut du même genre, ligne 678 : le 29 février 2028, le fichier demande un 29 février 2014.

Les deux défauts sont présents dans ce commit, et je ne les ai pas signalés au projet. Trois des 733 tests, parmi ceux que
le calcul ne couvre pas, ne sont annoncés qu'à partir de la seconde date, ce qui est trop tard. Le parcours a pris
46 minutes ([résultat brut](../../bench/results/dateparser-cd349a2.json)).

## 2. Se trompe-t-il sur des projets sains ?

La suite de tests de projets libres, prise telle quelle, est parcourue sur dix
ans. Ensuite la suite d'origine est relancée **sans l'outil** à des instants tirés
au hasard. On compte, pour chaque test, si le résultat annoncé est le bon.

| Projet | Tests | Déjà en échec | Hors date | Calculés | En partie | Essayés | Changements | Prévisions vérifiées | Fausses | Suite (s) | Parcours (s) |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| apscheduler3 | 441 | 0 | 0 | 421 | 0 | 20 | 0 | 1684 | 0 | 1 | 22 |
| arrow | 1904 | 0 | 1845 | 24 | 27 | 8 | 0 | 7481 | 0 | 19 | 584 |
| babel | 8308 | 0 | 7001 | 24 | 1265 | 18 | 0 | 28101 | 0 | 17 | 3845 |
| cachetools | 500 | 0 | 490 | 0 | 0 | 10 | 0 | 1960 | 0 | 1 | 9 |
| croniter | 314 | 0 | 307 | 0 | 2 | 5 | 0 | 1228 | 0 | 3 | 106 |
| dateparser | 2920 | 0 | 2104 | 11 | 717 | 88 | 0 | 9714 | 0 | 21 | 1919 |
| dateutil | 5349 | 4 | 0 | 5314 | 5 | 26 | 0 | 21259 | 0 | 22 | 776 |
| flask | 494 | 0 | 459 | 0 | 34 | 1 | 0 | 1836 | 0 | 2 | 186 |
| holidays | 1512 | 0 | 1088 | 412 | 9 | 3 | 0 | 6018 | 0 | 9 | 299 |
| humanize | 911 | 0 | 0 | 910 | 0 | 1 | 0 | 3640 | 0 | 8 | 133 |
| itsdangerous | 297 | 0 | 297 | 0 | 0 | 0 | 0 | 1188 | 0 | 1 | 3 |
| jinja | 911 | 0 | 904 | 0 | 0 | 7 | 0 | 3616 | 0 | 3 | 49 |
| parsedatetime | 1744 | 0 | 1723 | 0 | 20 | 1 | 0 | 6892 | 0 | 9 | 180 |
| pyjwt | 500 | 0 | 470 | 2 | 25 | 3 | 0 | 1888 | 0 | 6 | 99 |
| python-jose | 470 | 1 | 457 | 0 | 11 | 1 | 0 | 1828 | 0 | 26 | 188 |
| schedule | 81 | 0 | 53 | 15 | 10 | 3 | 0 | 276 | 0 | 0 | 77 |
| vobject | 1513 | 3 | 1377 | 8 | 112 | 13 | 0 | 5540 | 0 | 32 | 2375 |
| werkzeug | 1031 | 0 | 993 | 0 | 6 | 32 | 0 | 3972 | 0 | 9 | 301 |

**18 projets, 29 200 tests, 108 121 prévisions vérifiées, aucune fausse.** Aucun changement
n'est annoncé, et aucun n'a été vu aux dates d'essai.

À lire avec prudence. Les trois quarts de ces prévisions portent sur des tests « hors
date », pour lesquels dire « rien ne changera » est facile. Il en reste environ 30 000 sur
des tests qui regardent vraiment l'heure. Et la vérification se fait à quatre dates par
projet, toutes les mêmes pour tous ses tests.

« Déjà en échec » : le test échoue dès aujourd'hui dans ma machine, avec ou sans
l'outil (données ou service manquants) ; il est laissé de côté. « Hors date » : le test
ne regarde jamais l'horloge. « Calculés » : couvert par le
calcul sur les dix ans. « Essayés » : l'heure part vers du code qu'on ne suit pas,
le test n'est essayé qu'à quelques dates.

### Des tests exposés à un instant malheureux

Au cours des 41 parcours des parties 1 et 2, l'outil a trouvé, dans 6 projets, 28 tests qui
échouent si minuit, ou un autre instant, tombe entre deux de leurs lectures de l'heure. Chaque échec a été provoqué
deux fois sans instrument, et disparaît quand la même pause tombe dix minutes plus tôt ou
plus tard.

| Projet | Tests | Instant | Écart entre les deux lectures |
|---|---:|---|---|
| `dateparser` | 18 | minuit | environ 1 ms |
| `khal` | 1 | minuit, depuis le chargement du fichier | 0,16 s |
| `khal` | 3 | le Nouvel An | 0,05 ms |
| `arrow` | 3 | changement d'heure aux États-Unis | 0,2 ms |
| `babel` | 1 | le Nouvel An | 0,2 ms |
| `schedule` | 1 | retour à l'heure d'hiver | 0,05 ms |
| `tempora` | 1 | midi, entre autres | 0,4 ms |

**Aucun n'est urgent.** Le plus exposé, celui de `khal`, échouerait une fois sur 530 000
exécutions environ. C'est l'explication d'un échec rare et inexpliqué, pas une panne à
réparer toutes affaires cessantes.

Ces projets ont été choisis parce qu'ils manipulent des dates ; ils ne
représentent pas l'ensemble des projets Python.

## 3. Les fonctions qui utilisent de vraies bibliothèques

Chaque fonction est mise en table sur deux ans, puis exécutée pour de vrai au
début, à la fin et au milieu des périodes annoncées. Trois campagnes
(`python bench/libraries.py`, puis `--unseen`, puis `--third`), les deux
dernières avec des bibliothèques presque toutes nouvelles pour l'outil.

| Campagne | Fonctions mises en table | Table finie | Points vérifiés | Faux | Refusées |
|---|---:|---:|---:|---:|---:|
| 1. Connues | 14 | 14 | 1755 | 0 | 0 |
| 2. Inédites | 12 | 11 | 2601 | 0 | 4 |
| 3. Inédites | 31 | 22 | 8389 | 0 | 0 |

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

| Fonction | 1 minute | 1 heure | 1 jour | Jusqu'à minuit | `doomsdate` |
|---|---:|---:|---:|---:|---:|
| `holidays_working_day` | 266 / 43 200 | 16 196 / 720 | 388 796 / 30 | 0 / 31 | 0 / 12 |
| `croniter_next_run` | 59 / 43 200 | 3 599 / 720 | 86 399 / 30 | 126 000 / 31 | 0 / 13 |
| `dateutil_renewal` | 30 / 43 200 | 1 800 / 720 | 43 200 / 30 | 0 / 31 | 0 / 2 |
| `babel_date` | 885 / 43 200 | 53 985 / 720 | 1 295 985 / 30 | 0 / 31 | 0 / 31 |
| `arrow_in_paris` | 885 / 43 200 | 53 985 / 720 | 1 295 985 / 30 | 108 000 / 31 | 0 / 31 |
| `humanize_natural_day` | 0 / 43 200 | 0 / 720 | 0 / 30 | 0 / 31 | 0 / 1 |

Le tableau montre aussi où l'outil n'apporte rien : quand la réponse ne change
qu'à minuit, heure du serveur, « tout expire à minuit » est aussi juste et plus
simple. Il se trompe en revanche dès qu'un fuseau ou une heure de la journée
intervient (`croniter`, `arrow_in_paris`).

### Ce que ça coûte

| Fonction | Appel normal (µs) | Premier appel suivi (µs) | Réponse du cache (µs) |
|---|---:|---:|---:|
| `holidays_working_day` | 4.6 | 407.4 | 1.10 |
| `croniter_next_run` | 109.2 | 33516.0 | 1.07 |
| `dateutil_renewal` | 481.1 | 4376.4 | 1.12 |
| `babel_date` | 21.4 | 653.1 | 1.07 |
| `arrow_in_paris` | 19.1 | 836.2 | 1.07 |
| `humanize_natural_day` | 6.6 | 1101.4 | 1.09 |

Pour `croniter`, qui cherche la prochaine date jour après jour, le premier appel va de 5 à 60 ms selon le jour où
l'on demande.

Sur une boucle de calcul serrée, une fonction observée tourne environ 7 fois plus
lentement, et 2,2 fois plus lentement quand elle est appelée directement ensuite.

Un cache qui sert une réponse en 1 µs n'intéresse que des fonctions plus lentes
que cela, et dont la réponse dure plus longtemps que l'intervalle entre deux
demandes.

## 5. Programmes tirés au hasard

`bench/fuzz.py` fabrique des programmes qui combinent dates, fuseaux, chaînes,
conteneurs, boucles, exceptions, classes. Chaque table annoncée est comparée à la
vérité, en particulier de part et d'autre de chaque changement.

1 500 programmes sur les trois versions de Python (graines 800 à 802), 233 553 points comparés :
aucun faux, aucun plantage.

## 6. Des pannes tirées au hasard

Les projets de la partie 1 ont servi à mettre l'outil au point. `bench/bombs.py` fabrique
donc des tests neufs, par centaines. Chacun échoue quand une, deux ou trois circonstances
tirées au hasard se rencontrent : un jour de la semaine, un jour du mois, une heure, une
date butoir, une semaine 53, une liste de jours fériés… La vérité ne vient pas de l'outil :
les mêmes circonstances sont évaluées heure par heure pendant dix ans, sur des dates
ordinaires.

Dix tirages de 100 tests (graines 100 à 109), dont 720 échoueront un jour et 280 jamais :

| Le test échoue | Tests | `doomsdate` | Une exécution 16 ans plus tard | Jusqu'à 100 dates régulières |
|---|---:|---:|---:|---:|
| moins d'un jour par an | 262 | 262 | 0 | 19 |
| jusqu'à un mois par an | 305 | 305 | 10 | 213 |
| plus souvent | 153 | 153 | 50 | 151 |
| **Total** | **720** | **720** | **60** | **383** |

Les 720 sont annoncées à la bonne heure, sans fausse alerte.

**Ce que cette mesure ne dit pas.** J'ai écrit le générateur, et ses circonstances sont
toutes du Python que l'outil sait suivre. Elle mesure la recherche des dates, pas la
rencontre avec du code inconnu. Et elle a servi, elle aussi, à la mise au
point : la version précédente trouvait 141 pannes sur 145 au premier tirage, et les tirages
suivants en ont montré cinq manquées sur 756. Le rapport les signalait toutes comme
possibles. Le tableau vient de dix tirages faits
après ces corrections, avec des graines jamais utilisées.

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
| Test qui fixe sa graine, et pourtant classé « au hasard » : avec certaines compilations de Python 3.11, et partout avec `numpy`, l'état des générateurs ne pouvait pas se comparer d'un processus à l'autre | promesse perdue, rien de faux | le premier passage de nos tests sur les machines de GitHub |
| Sous Python 3.11, plusieurs fils d'exécution entrant dans l'outil en même temps : Python pouvait refuser, et le programme recevait une `RuntimeError` | plantage | le deuxième passage de nos tests sur les machines de GitHub |
| Pays qui ne change plus d'heure : une exécution faite après le dernier changement parlait aussi pour les années d'avant | fausse assurance de `scan` | les programmes aléatoires, quand on leur a fait vérifier aussi les calculs de `scan` |

Presque tout a été trouvé en confrontant l'outil à du code qu'il n'avait jamais
vu, et presque rien par ses propres tests. Chaque défaut a reçu un test permanent
et, quand c'était possible, le générateur aléatoire a appris à le produire. Mais
la règle vaut pour la suite : **du code nouveau peut encore révéler un défaut.**

Ce qui reste hors de portée est dans [les limites](limites.md).
