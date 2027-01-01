# État de l'art, et ce qui est nouveau ici

La recherche a été faite avec l'intention de **réfuter** la nouveauté : articles,
dépôts, produits, brevets, et vocabulaires voisins (« bombe à retardement »,
validité temporelle, exécution symbolique, interprétation abstraite, structures
cinétiques, calcul incrémental). Pour chaque source, on dit si elle a été lue ou
seulement aperçue dans des résultats de recherche.

## Ce qui existait déjà, et dont l'idée générale est proche

| Travail | Ce qu'il fait | Ce qui le sépare d'`ephemerides` | Consulté |
|---|---|---|---|
| **Temporal Search**, Crandall, Wassermann, de Oliveira, Su, Wu, Chong, ASPLOS 2006 | Établit le « calendrier » d'un ver informatique. Repère les compteurs de temps dans une machine virtuelle, puis **formalise le principe même employé ici** : calculer par précondition la plage d'instants où un même chemin est suivi (exemple : du 20 au 28 février 2006 pour Code Red), reprendre juste après, recommencer. **L'ancêtre direct.** | L'article dit faire ces étapes « à la main », sur six vers, au niveau machine, sans savoir encore suivre une condition sur le mois ou l'année. Il date des *chemins*, pas des *valeurs rendues* ; ni cache, ni tests, ni bibliothèques ordinaires. | Introduction et partie formelle lues |
| **Résultats de requête valides au fil du temps**, Mülle et Böhlen, ICDE 2020, arXiv 2001.05722 | Des requêtes SQL contenant `now` rendent des résultats qui restent vrais quand le temps passe. | Même principe, mais pour une algèbre relationnelle : chaque opérateur est redéfini à la main. Pas de programme quelconque. | Lu |
| **Filtres temporels** de Materialize et RisingWave (`mz_now()`) ; `Incremental.Clock` de Jane Street | Mettent à jour un résultat au moment exact où l'horloge le change. | Il faut écrire le calcul dans leur langage, avec des formes imposées. | Documentation lue |
| **Structures de données cinétiques**, Basch, Guibas, Hershberger, 1997 ; **recherche paramétrique**, Megiddo, 1983 | Un « certificat » reste vrai jusqu'à une date calculée ; exécuter un algorithme sur une entrée inconnue en résolvant ses comparaisons. **Les racines théoriques de la méthode.** | Algorithmes de géométrie et d'optimisation conçus un par un. | De mémoire |
| **Exécution concolique** (DART, SAGE, KLEE, CrossHair pour Python) | Suit un chemin, note ses conditions, en cherche d'autres avec un solveur. | Cherche *une* entrée qui atteint chaque chemin, pas **toutes** les dates qui donnent le même résultat. CrossHair traite les dates, mais simule `datetime` au lieu de suivre l'horloge réelle dans des bibliothèques non modifiées. **Emprunt direct** : pour choisir les dates à essayer, `scan` garde les réponses déjà obtenues et change la suivante, comme le font DART et SAGE. | `timelib.py` de CrossHair lu |
| **Profilage de chemins pour l'an 2000**, Reps et al., 1997 | Compare les chemins suivis avant et après une date. | Compare deux dates choisies. | Résumé |
| **MineSweeper**, Brumley et al., 2008 | Trouve les conditions cachées (heure, réseau, clavier) qui déclenchent un logiciel hostile, par exécution mixte, et une entrée qui les satisfait. | Cherche *un* déclencheur, pas la durée pendant laquelle un résultat tient. | Résumé |
| Brevet **US 9 536 091** (détection de bombes à retardement) | Exécute un logiciel suspect avec un temps accéléré ou modifié. | Échantillonne. | Titre seulement |

## Ce que l'on utilise aujourd'hui

| Outil | Limite |
|---|---|
| `freezegun`, `time-machine`, `libfaketime` | Placent le programme à **une** date que vous choisissez. |
| Constructions « 16 ans plus tard » d'openSUSE (reproducible-builds) | Très efficaces, une seule date : un test qui échoue le 29 février ou seulement en décembre passe au travers, et l'on n'apprend pas *quand* il cassera. |
| Scripts qui essaient quelques dates, comme l'outil « date bombs » décrit sur dev.to (lu) : 1, 2, 3, 4, 5, 9, 30 et 100 jours plus tard | Même remarque, avec plus de dates. On sait *qu'*un test cassera, pas quand ni à cause de quelle condition. |
| **ChaosAPI**, Yuan, Lin, Shi, OOPSLA 2026 (résumé et passages sur l'heure lus) | Dérange l'horloge et d'autres fonctions de Java pour révéler des tests instables. Essaie des valeurs choisies d'avance, l'an 3000 par exemple. Même remarque. |
| Horloges factices que l'on avance entre deux lectures : [Quartz](https://coder.com/blog/introducing-quartz) de Coder pour Go, `AutoAdvanceAmount` de `FakeTimeProvider` pour .NET (aperçus dans des résultats de recherche) | Permettent d'**écrire** un test où minuit tombe entre deux lectures, à condition d'y avoir pensé et d'avoir conçu le programme pour recevoir cette horloge. Ne disent pas quels tests existants sont exposés, ni à quel instant. |
| Chercheurs de tests instables : [FlakeRake](https://people.cs.gmu.edu/~winglam/publications/2024/RahmanETAL24FlakeRake.pdf) (2024) insère des pauses, [Shaker](https://cin.ufpe.br/~damorim/publications/Silva_ETAL_ICSME20.pdf) (2020) charge la machine (aperçus dans des résultats de recherche) | Changent la **durée** entre deux lectures, pas l'heure qu'il est : une pause de plus ne montre l'effet de minuit que si l'on est près de minuit. |
| [Script de thoughtbot](https://thoughtbot.com/blog/your-flaky-tests-might-be-time-dependent) qui lance la suite à chaque heure de la journée (aperçu) | Vingt-quatre essais, pour trouver les tests qui dépendent de l'heure. Même remarque que pour les dates. |
| Simulation déterministe (FoundationDB, Antithesis ; de mémoire) | Peut faire sauter l'horloge au hasard pendant une exécution. Il faut tomber sur le bon instant entre les deux bonnes lectures. |
| `cachetools.TLRUCache`, [`temporal-cache`](https://temporal-cache.readthedocs.io/), `expcache`, en-têtes HTTP `max-age` | La durée de vie est **déclarée** par le programmeur ; le but ici est de la déduire. |

## Ce qui paraît nouveau

Le **principe** ne l'est pas : calculer jusqu'à quand un chemin reste suivi, puis
sauter au suivant, est écrit noir sur blanc dans *Temporal Search*, en 2006. Je l'ai
retrouvé par un autre raisonnement avant de pouvoir lire l'article en entier, ce
qui ne me donne aucun droit dessus.

Aucune des sources consultées ne réunit en revanche ces trois points, qui sont
l'apport revendiqué :

1. **pour une fonction Python ordinaire, bibliothèques tierces non modifiées
   comprises, rendre avec la valeur l'intervalle d'instants d'appel où elle
   reste la même**, automatiquement, sans annotation ni langage particulier ;
2. en tirer **une table des résultats futurs avec autant d'exécutions que de
   comportements**, et savoir dire quand la table est incomplète ;
3. l'appliquer à **une suite de tests existante** : liste des échecs à venir avec
   l'instant, la condition et la ligne, confirmés par des exécutions sans
   instrument, et le décompte de ce qui est calculé ou seulement essayé. S'y ajoutent
   les tests qui n'échouent que si un instant calculé (minuit, le plus souvent) tombe
   entre deux de leurs lectures de l'heure. Je n'ai pas trouvé d'outil qui les cherche
   de lui-même, mais ce point n'a fait l'objet que de cinq recherches ; les articles sur
   les tests instables citent l'heure parmi les causes.

Deux choix techniques rendent cela possible, et je ne les ai pas trouvés ailleurs pour l'horloge :

- **résoudre une condition en réexécutant les vraies opérations** de Python à
  d'autres instants, au lieu de les traduire en logique. Le calendrier, les
  fuseaux et leurs exceptions n'ont donc pas à être modélisés, ce qui était
  l'obstacle principal nommé par l'article de 2006 ;
- **des valeurs faites pour que le code C ne puisse pas les lire en silence** : dès que l'heure
  sort de ce qui est suivi, la promesse est réduite au lieu de devenir fausse.

C'est donc une **capacité** nouvelle construite sur une idée connue, et non une
idée nouvelle. Chercher des bombes à retardement a vingt ans ; l'exécution guidée
par contraintes, davantage.

## Ce qui n'est pas prouvé

Une recherche ne démontre pas une absence. Un outil interne à une entreprise, une
thèse non indexée ou un article sous un autre vocabulaire peuvent exister.
*MineSweeper* n'a été vu qu'en résumé et le brevet US 9 536 091 que par son titre ;
la thèse de Crandall (2007), qui prolonge l'article, n'est plus à l'adresse connue et
n'a pas pu être lue.

