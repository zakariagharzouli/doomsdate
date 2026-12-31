# État de l'art, et ce qui est nouveau ici

La recherche a été faite avec l'intention de **réfuter** la nouveauté : articles,
dépôts, produits, brevets, et vocabulaires voisins (« bombe à retardement »,
validité temporelle, exécution symbolique, interprétation abstraite, structures
cinétiques, calcul incrémental). Pour chaque source, on dit si elle a été lue ou
seulement aperçue dans des résultats de recherche.

## Ce qui existait déjà, et dont l'idée générale est proche

| Travail | Ce qu'il fait | Ce qui le sépare d'`ephemerides` | Consulté |
|---|---|---|---|
| **Temporal Search**, Crandall, Wassermann, de Oliveira, Su, Wu, Chong, ASPLOS 2006 | Trouve à quelles dates un ver informatique se déclenchera, en faisant tourner une machine virtuelle à des vitesses de temps différentes et en extrayant les prédicats sur la date. Produit un « calendrier » du logiciel malveillant. **L'ancêtre le plus proche.** | Outil d'analyse de code hostile, au niveau machine. Le but est de savoir *quand* un déclencheur part. Pas de valeur rendue avec sa durée de validité, donc ni cache, ni table complète des résultats, ni suite de tests. | Extraits seulement |
| **Résultats de requête valides au fil du temps**, Mülle et Böhlen, ICDE 2020, arXiv 2001.05722 | Des requêtes SQL contenant `now` rendent des résultats qui restent vrais quand le temps passe. | Même principe, mais pour une algèbre relationnelle : chaque opérateur est redéfini à la main. Pas de programme quelconque. | Lu |
| **Filtres temporels** de Materialize et RisingWave (`mz_now()`) ; `Incremental.Clock` de Jane Street | Mettent à jour un résultat au moment exact où l'horloge le change. | Il faut écrire le calcul dans leur langage, avec des formes imposées. | Documentation lue |
| **Structures de données cinétiques**, Basch, Guibas, Hershberger, 1997 ; **recherche paramétrique**, Megiddo, 1983 | Un « certificat » reste vrai jusqu'à une date calculée ; exécuter un algorithme sur une entrée inconnue en résolvant ses comparaisons. **Les racines théoriques de la méthode.** | Algorithmes de géométrie et d'optimisation conçus un par un. | De mémoire |
| **Exécution concolique** (DART, SAGE, KLEE, CrossHair pour Python) | Suit un chemin, note ses conditions, en cherche d'autres avec un solveur. | Cherche *une* entrée qui atteint chaque chemin, pas **toutes** les dates qui donnent le même résultat. CrossHair traite les dates, mais simule `datetime` au lieu de suivre l'horloge réelle dans des bibliothèques non modifiées. | `timelib.py` de CrossHair lu |
| **Profilage de chemins pour l'an 2000**, Reps et al., 1997 | Compare les chemins suivis avant et après une date. | Compare deux dates choisies. | Résumé |
| Brevet **US 9 536 091** (détection de bombes à retardement) | Exécute un logiciel suspect avec un temps accéléré ou modifié. | Échantillonne. | Titre seulement |

## Ce que l'on utilise aujourd'hui

| Outil | Limite |
|---|---|
| `freezegun`, `time-machine`, `libfaketime` | Placent le programme à **une** date que vous choisissez. |
| Constructions « 16 ans plus tard » d'openSUSE (reproducible-builds) | Très efficaces, une seule date : un test qui échoue le 29 février ou seulement en décembre passe au travers, et l'on n'apprend pas *quand* il cassera. |
| Greffons pytest qui essaient quelques dates | Même remarque, avec plus de dates. Celui que j'ai repéré (« date bombs », sur dev.to) n'a pas pu être lu. |
| `cachetools.TLRUCache`, `expcache`, en-têtes HTTP `max-age` | La durée de vie est **déclarée** par le programmeur ; le but ici est de la déduire. |

## Ce qui paraît nouveau

Aucune des sources consultées ne réunit ces trois points :

1. **pour une fonction Python ordinaire, bibliothèques tierces non modifiées
   comprises, rendre avec la valeur l'intervalle exact d'instants d'appel où
   elle reste la même**, sans annotation ni langage particulier ;
2. en tirer **une table complète des résultats futurs avec autant d'exécutions
   que de comportements**, et savoir dire quand la table est incomplète ;
3. l'appliquer à **une suite de tests existante** : liste des échecs à venir avec
   l'instant exact, la condition et la ligne, confirmés par des exécutions sans
   instrument, et le décompte de ce qui est calculé ou seulement essayé.

L'apport est donc une **capacité** nouvelle, obtenue en rassemblant des idées
connues (certificats, exécution concolique, recherche temporelle) autour d'une
observation : l'horloge est la seule entrée dont l'avenir est connu. Je ne
revendique ni l'exécution guidée par contraintes, ni l'idée de chercher des
bombes à retardement, qui ont vingt ans.

## Ce qui n'est pas prouvé

Une recherche ne démontre pas une absence. Un outil interne à une entreprise, une
thèse non indexée ou un article sous un autre vocabulaire peuvent exister. Trois
sources proches n'ont pas pu être lues en entier : l'article Temporal Search, le
greffon « date bombs » et l'article ChaosAPI (ACM, 10.1145/3798265).
