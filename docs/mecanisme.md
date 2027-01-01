# Comment ça marche

## L'idée

Un programme reçoit des entrées : fichiers, réseau, clavier, hasard. On ne peut
pas connaître leur avenir. L'horloge fait exception : on sait exactement ce
qu'elle affichera demain à 14 h 03. Le comportement futur d'un programme
*vis-à-vis de l'horloge* peut donc se **calculer**, alors que l'usage est de le
deviner (durée de vie d'un cache) ou de l'échantillonner (relancer les tests à
quelques dates).

## Une exécution vaut pour beaucoup d'instants

Prenons :

```python
def etat():
    n = datetime.now()
    return "ouvert" if 9 <= n.hour < 19 else "fermé"
```

Exécutée à 10 h 12, elle a posé deux questions à l'horloge : `n.hour >= 9` ?
oui ; `n.hour < 19` ? oui. Toute exécution lancée à un instant où ces deux
réponses sont les mêmes suivra **le même chemin** et donnera **le même
résultat**. Une seule exécution renseigne donc sur tout l'intervalle
`[9 h, 19 h)` de chaque jour. L'outil :

1. exécute vraiment la fonction, en faisant porter à chaque valeur issue de
   l'horloge la formule qui la relie à l'instant de lancement ;
2. note chaque question dont dépend la suite (une comparaison, une clé cherchée
   dans un dictionnaire, un texte affiché…) avec sa réponse ;
3. calcule, pour chaque question, **l'ensemble des instants de lancement** qui
   donnent la même réponse, puis l'intersection de ces ensembles ;
4. ne relance la fonction que dans le temps encore inexpliqué.

Le nombre d'exécutions suit donc le nombre de *comportements*, pas le nombre de
dates. Dix ans d'un programme qui a trois comportements demandent environ trois
exécutions, et rien ne s'est glissé entre deux essais, puisqu'il n'y a pas
d'essais.

## Les pièces

| Fichier | Rôle |
|---|---|
| `clock.py` | Répond à la place de `time.time()`, `datetime.now()`, `date.today()`… par des valeurs qui se souviennent d'où elles viennent. Fuseaux et heure locale compris. Retrouve aussi les horloges gardées d'avance (`def f(now=time.time)`). |
| `values.py` | Les valeurs suivies : nombres, textes, durées, dates. |
| `nodes.py` | La formule attachée à une valeur : elle rejoue la *vraie* opération Python pour un autre instant ; rien n'est approché ni réécrit en logique. |
| `trace.py` | Une exécution observée, et ses questions. |
| `solver.py` | Résout une question : quels instants donnent la même réponse ? |
| `pace.py` | Dit à quelle allure une expression avance, pour sauter d'un coup les années où il ne peut rien se passer. |
| `spans.py` | Unions d'intervalles, en microsecondes entières. |
| `rewrite.py` | Réécrit l'arbre syntaxique des fonctions pour suivre les valeurs là où Python les confierait à du code C (`f"{x}"`, `x in d`, `return`…). |
| `watch.py` | Le gardien : repère toute fonction qui tourne sans avoir été réécrite, et interdit alors toute promesse. |
| `api.py` | `until`, `timeline`, `cached`, `changes`. |
| `scan.py`, `plugin.py`, `record.py`, `shim.c` | Le parcours d'une suite pytest. |

### Résoudre une question

On ne teste pas chaque seconde. Entre deux « remises à zéro » (minuit pour
`n.hour`, le 1ᵉʳ janvier pour `n.month`, un changement d'heure pour l'heure
locale), beaucoup d'expressions ne vont que dans un sens. Une comparaison y
bascule donc au plus une fois, et une recherche par dichotomie trouve l'instant
à la microseconde. Ce qui se répète à l'identique (chaque jour, chaque semaine)
est résolu une fois puis recopié entre deux changements d'heure. C'est aussi le cas
de l'écart entre deux dates qui avancent ensemble : « il y a combien de temps que
minuit est passé ? » se répète tous les jours, quoi qu'en disent les années.

Certaines questions portent sur une somme de remises à zéro
(`jours * 86400 + secondes > 1e9`) : il faudrait les examiner jour par jour. On
encadre alors l'expression entre deux droites de même pente, et l'on saute
directement à l'instant où l'encadrement touche le seuil. Le même encadrement règle une
question que les programmes posent sans cesse : « est-ce récent ? »
(`int(time.time()) - debut < 5`, où `debut` est une autre lecture arrondie à la seconde).
Chacun des deux nombres saute toutes les secondes, mais leur différence reste entre deux
bornes connues, et la réponse vaut pour toujours.

Quand le nombre de morceaux dépasse un plafond, le calcul s'arrête et le dit :
`exact=False` (la valeur est valable **au moins** jusque-là) ou
`complete=False` (il reste des trous).

### Ce qu'on ne sait pas suivre

Le principe est de **promettre moins plutôt que promettre faux**. Une valeur
donnée à du code qu'on ne suit pas (extension C, `sqlite3`, sous-processus) est
*figée* : le résultat n'est garanti que tant que cette valeur reste la même. Si
c'est l'heure à la microseconde près, la garantie est nulle, et l'outil
l'annonce au lieu de se taire.

### Réécrire la bonne fonction

La réécriture remplace le bytecode de chaque fonction par une version qui suit
les valeurs. Il faut être sûr de donner à chacune *la sienne* : deux `lambda`
sur la même ligne ont le même nom et le même numéro de ligne. Elles sont donc
reconnues à une empreinte de leur contenu. Si l'empreinte ne correspond à rien
(source modifié depuis le chargement, code fabriqué en mémoire), ou si deux
fonctions différentes ont la même, l'outil renonce et le dit.

Python lance aussi des fonctions de lui-même : propriétés, opérateurs, `__enter__`.
Le gardien (`watch.py`) est prévenu par l'interpréteur de chaque fonction qui
démarre pendant un appel suivi. S'il en voit passer une qui n'est pas réécrite,
l'appel ne promet rien.

## Le parcours d'une suite de tests

`ephemerides scan -- pytest` :

1. lance la suite telle quelle : les tests déjà en échec sont mis de côté ;
2. la relance en l'observant, et résout les questions de chaque test ;
3. la relance en l'observant **dans le temps inexpliqué seulement**, avec une
   horloge décalée ;
4. essaie **sans instrument**, à d'autres dates, les tests que le calcul n'a pas
   entièrement couverts (voir plus bas) ;
5. affine la date de chaque changement jusqu'à l'instant exact, et désigne la
   condition et la ligne ;
6. **confirme par des exécutions sans aucun instrument** : juste avant, juste
   après. L'horloge du système y est décalée par une petite bibliothèque
   préchargée (`LD_PRELOAD`), donc valable aussi pour le code C et les
   sous-processus ;
7. fait tomber minuit, ou un autre instant sensible, **au milieu** des tests qui
   regardent l'heure deux fois (voir plus bas).

**Quelles dates essayer.** Un test qui lit les secondes ne peut pas être couvert
entièrement : trop de comportements. Mais une panne ne peut commencer qu'à
l'instant où une de ses conditions bascule, et ces instants-là sont calculés. On
les trie donc par rareté des circonstances : le 30 juin après midi passe avant un
mardi quelconque, et une même combinaison de réponses n'est jamais essayée deux
fois. S'y ajoutent les dates qui piègent souvent les programmes (fins de mois,
29 février et veille, changements d'heure), puis chaque jour d'une année à des
heures variées. Ce balayage dure au plus autant que le reste.

**Des circonstances qui doivent se rencontrer.** « Un vendredi », puis « un 13 », puis
« en juin » : la deuxième question n'est posée que le vendredi, la troisième que le
vendredi 13. Pour voir l'autre réponse à une question, l'outil calcule donc les instants où
les questions **précédentes** gardent leur réponse et où celle-ci change. Trois exécutions
bien placées mènent au vendredi 13 juin 2031, que des essais au hasard ont une chance sur
mille huit cents de rencontrer.

Les tests dont le temps part vers du code qu'on ne suit pas du tout n'ont que ces
essais-là. Quand l'un échoue, son début est encadré en essayant d'abord les
instants les plus probables (début d'une année, d'un mois, d'un jour, d'une
heure), puis par dichotomie. **Un échec qui commence et finit entre deux essais
n'est pas vu.** Le rapport compte séparément ce qui est *calculé* et ce qui est
seulement *essayé*.

**Les tests qui échouent au hasard.** Un échec n'est cru que s'il se répète à chaque
fois à la même date. Un test qui passe ou échoue selon les fois est mis à part, puis
essayé quand même : il peut, à partir d'un certain jour, échouer *toujours* (un
certificat périmé, par exemple). Le rapport le dit alors dans ces termes.

**Les tests qui tirent des valeurs au hasard** (`hypothesis`, `random`, `faker`, `numpy`).
Une exécution observée ne parle que pour les valeurs tirées ce jour-là. L'outil les
reconnaît en comparant l'état des générateurs après deux exécutions : il reste le même si
le test fixe sa graine. Sinon le test n'est jamais compté comme calculé, et l'outil cherche
la date à partir de laquelle il échoue dix fois sur dix.

**Les tests qui comptent sur d'autres.** Relancer quelques tests au lieu de tous fait
gagner beaucoup de temps, mais certains ne passent qu'après un autre, dont ils
utilisent le travail. Seuls, ils échouent à toutes les dates. Avant d'attribuer un
échec au calendrier, l'outil vérifie donc que la même sélection, ou une plus petite,
passe **aujourd'hui**. Sinon le test est toujours relancé avec ceux de son fichier,
ou avec toute la suite, et il est compté comme seulement *essayé*. L'inverse existe
aussi : un test qui échoue à une date quand tous tournent ensemble, et passe quand il
tourne seul. Avant de conclure au hasard, l'outil alterne trois fois les deux
situations, et annonce l'échec s'il suit la présence des autres.

**Minuit au milieu d'un test.** `assert date_du_fichier() == date.today()` passe tous
les jours, sauf si minuit tombe entre les deux lectures de l'horloge. Essayer des
dates ne montre jamais cette panne : il faudrait tomber sur la bonne milliseconde. Ici,
l'outil connaît toutes les lectures et la condition qu'elles forment. Il calcule donc
les instants qui, glissés entre deux lectures, changeraient la réponse. Puis il relance
le test **sans instrument**, avec une horloge du système qui franchit l'un de ces
instants exactement à la lecture voulue (la sixième, par exemple), comme si le programme
avait été suspendu juste ce qu'il faut. Deux lectures séparées d'un millionième de
seconde sont donc atteintes du premier coup.

N'est annoncé qu'un échec réellement obtenu, obtenu deux fois, et qui disparaît quand la
même pause tombe à un instant ordinaire, dix minutes plus tôt ou plus tard. Le rapport
met ces tests à part, car ils ne dépendent pas d'une date mais d'une malchance. Il donne
l'écart entre les deux lectures et la fréquence de ces instants, pour juger si cela vaut
une réparation.

**La première fois.** Trouver un échec ne dit pas que c'est le premier. L'outil
revient donc essayer les moments encore inconnus qui précèdent, en commençant par le
plus proche d'aujourd'hui. De même, il n'annonce une fin (« jusqu'au… ») que si rien
n'est resté inconnu entre-temps.

## Le point délicat : les frontières

Le risque d'une telle méthode n'est pas de se tromper dans un calcul, mais de
**ne pas voir passer** une valeur. Une première version représentait les nombres
suivis par des sous-classes de `int` et `float`. C'était commode, et faux : le
code C de Python lit directement l'entier contenu dans une sous-classe, sans
prévenir. Ainsi `[0] * jours`, `sum([0.5, jours])` ou la valeur rendue par une
fonction donnée à `re.sub` échappaient au suivi, et `until` pouvait promettre
trop. La fonction `arrow` qui met une heure en toutes lettres était annoncée
constante pour deux ans.

La faille a été trouvée en confrontant l'outil à de vraies bibliothèques. Les
tests aléatoires de l'époque ne la voyaient pas, car ils ne produisaient pas ce
genre de code. Il a fallu alors :

- écrire une petite fonction par façon connue d'entrer dans du code C ou d'en
  sortir : **68 des 227 premières fuyaient** ;
- reconstruire la représentation des nombres. Ils ne sont plus des sous-classes
  de `int`/`float` : le code C est obligé d'appeler `__index__` ou `__float__`,
  où la lecture est notée ;
- noter aussi ce que du code Python rend à du code C ;
- garder cette batterie dans les tests permanents (`tests/doors.py`), et
  apprendre ces constructions au générateur aléatoire. Sur 60 programmes tirés
  au hasard, il en trouve maintenant 9 faux avec l'ancienne version, 0 avec la
  nouvelle.

Une seconde campagne, sur des bibliothèques jamais utilisées pendant le
développement (Django, `pendulum`, `astral`, `workalendar`, `whenever`…), a
révélé un autre trou : une extension écrite en Rust qui demande l'heure
elle-même. En cherchant ses semblables, j'en ai trouvé quatre autres (itération
sur un curseur `sqlite3` ou un `csv.reader`, fils d'exécution, réserves de fils).
Tous sont corrigés et la batterie compte 327 fonctions.

Une relecture hostile, à la fin, a trouvé trois autres familles de fausses
promesses :

- l'horloge **gardée d'avance** (`def f(now=time.time)`, une table de fonctions),
  ou demandée **en toutes lettres** (`select date('now')`, `datetime64("now")`) ;
- les fonctions que l'outil **n'avait pas réécrites** sans s'en rendre compte :
  propriétés, constructeurs hérités, deux `lambda` sur une même ligne ;
- les dates **créées avant le premier appel**. `EPOCH + (now - EPOCH)`, avec
  `EPOCH` défini en tête de module, était promis « pour toujours ». C'était la
  plus grave, car cette écriture est très courante.

La dernière a été trouvée par une troisième campagne : 31 fonctions sur 27
bibliothèques, la plupart encore jamais essayées. Elle a aussi montré que l'outil
gênait le reste du programme : il remplaçait la classe `datetime` par la
sienne, et `orjson` ou `sqlite3` refusaient ensuite toutes les dates. Ces deux
défauts avaient la même cause. Les dates suivies ont donc été reconstruites comme
les nombres : le code C ne peut pas les lire sans qu'on le sache, et la classe
`datetime` de Python reste en place.

La batterie compte maintenant 351 fonctions.

Le parcours des suites de tests avait ses propres angles morts. Un fichier qui ne
se charge **plus du tout** à partir d'une date ne lance aucun test : l'outil
n'apprenait rien et recommençait. Une heure lue par un autre programme
**pendant le chargement** n'était pas comptée. Les deux ont été trouvés en
rejouant de vraies pannes, et corrigés. Un troisième, le minuit entre deux lectures,
a été trouvé en lisant la réparation d'un projet que je n'avais pas encore rejoué. Le
rapport affirmait alors que « chaque instant est couvert », ce qui était faux dans ce
cas précis.

**Rien ne prouve que la liste est complète.** Chaque campagne sur des
bibliothèques nouvelles a trouvé quelque chose ; la suivante le ferait peut-être
encore. C'est la principale réserve à garder en tête ; voir
[les limites](limites.md).
