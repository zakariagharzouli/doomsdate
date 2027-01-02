<p align="center">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="docs/images/wordmark-dark.svg">
    <img src="docs/images/wordmark-light.svg" width="420" alt="doomsdate">
  </picture>
</p>

<p align="center"><b>Calcule à quel instant exact vos tests Python vont se mettre à échouer.</b></p>

<p align="center"><a href="README.md">English version</a></p>

Un programme ne connaît pas l'avenir de ses entrées, sauf d'une : l'horloge. On
sait déjà ce qu'elle affichera dans trois ans. `doomsdate` suit l'heure à
travers du code Python ordinaire et en déduit, par calcul et non par essais, les
instants où ce code se comportera autrement. Il en tire deux outils.

**0.2.0** · [Tester Node.js et pytest à des dates futures, comparer deux versions Git et limiter les exécutions](docs/vnext.md).

## 1. Savoir quand vos tests vont casser

Un test qui passe aujourd'hui peut échouer dans huit mois : certificat périmé,
année écrite en dur, 29 février. D'habitude, on le découvre le jour où tout se
bloque.

```console
$ doomsdate scan -- pytest
```

Résultat réel sur [`examples/test_bombs.py`](examples/test_bombs.py), avec
`--from 2026-07-01` pour faire comme si l'on était le 1ᵉʳ juillet 2026 :

<img src="docs/images/report.png" width="860" alt="Rapport de doomsdate sur les tests d'exemple : trois tests échoueront, avec l'instant exact, la condition, la ligne et l'erreur ; un quatrième échoue si minuit tombe pendant qu'il tourne.">

Le rapport donne l'instant, la condition et la ligne. Chaque annonce est
**confirmée par des exécutions sans aucun instrument**, juste avant et juste
après, avec l'horloge du système décalée. Le rapport dit aussi sur quoi il
repose : quels tests ont été couverts par le calcul sur toute la période, et
lesquels ont seulement été essayés à quelques dates.

Il trouve aussi les tests qui n'échouent que si **minuit tombe pendant qu'ils
tournent**, entre deux lectures de l'heure. Essayer des dates ne montre pas ces
pannes-là ; l'outil calcule l'instant, puis le provoque.

## 2. Garder un résultat exactement aussi longtemps qu'il est vrai

```python
from doomsdate import cached, until, timeline

@cached
def etat_du_magasin():          # horaires, jours fériés, fuseau : aucune durée à choisir
    ...

r = until(etat_du_magasin)
r.value          # "ouvert jusqu'à 19 h"
r.valid_until    # 2026-12-31 19:00 à Paris
r.cause          # now.hour < 19  (magasin.py:32, in etat_du_magasin)

t = timeline(etat_du_magasin, debut, fin)   # tous les résultats futurs, sans trou
```

On met d'habitude en cache avec une durée de vie devinée. Trop longue, elle sert
des réponses fausses ; trop courte, elle recalcule pour rien. Ici la durée est
**déduite du code**, bibliothèques tierces non modifiées comprises.

`changes(f)` fait de même pour attendre : il dort jusqu'au prochain changement au
lieu d'interroger en boucle.

## Installation

Python 3.11 à 3.13, aucune dépendance.

```console
$ git clone https://github.com/zakariagharzouli/doomsdate && cd doomsdate
$ pip install . pytest
$ python examples/shop.py
$ doomsdate scan --from 2026-07-01 -- python -m pytest -q examples/test_bombs.py
```

`scan` demande Linux et un compilateur C (`gcc` ou `clang`) : il compile au
premier lancement la petite bibliothèque qui décale l'horloge du système. Le
paquet n'est pas publié sur PyPI.

L'outil existe aussi comme action GitHub : voir l'exemple dans la
[page en anglais](README.md#as-a-github-action).

## Est-ce que ça marche ?

- **23 vraies pannes de projets libres**, rejouées comme si l'on était 180 jours plus tôt :
  dans 22 cas, l'outil annonce la panne que l'auteur a réparée. Ces cas ont servi à le mettre
  au point ; ils ne disent pas ce qu'il vaudrait sur un projet jamais vu.
- **18 projets sains, 29 200 tests** : 108 121 prévisions vérifiées sans l'outil, aucune fausse.
  Les trois quarts sont faciles, car elles portent sur des tests qui ne regardent pas l'heure.
- **720 pannes tirées au hasard** : toutes trouvées, à la bonne heure, sans fausse alerte. Une exécution seize
  ans plus tard en trouve 60, cent dates régulières 383. Le générateur est de moi, et ne produit que du code que
  l'outil sait suivre.
- **À savoir** : une simple exécution seize ans plus tard trouve déjà des tests fautifs dans la
  plupart des vrais projets, pour bien moins cher. `scan` ajoute l'instant, la cause, et les cas
  qu'elle manque. Personne d'autre que son auteur ne l'a encore utilisé.

Détail, méthode et échecs : [docs/fr/resultats.md](docs/fr/resultats.md).

## Quand ne pas s'en servir

- Le résultat dépend aussi d'autre chose que l'heure (base de données, réseau) :
  `valid_until` n'en sait rien.
- Le résultat affiche l'heure à la seconde ou plus finement : il n'y a rien à
  garder.
- « Tout expire à minuit » suffit à votre cas : c'est plus simple, et aussi
  juste pour une fonction qui ne change qu'à minuit, heure du serveur.
- Vous utilisez `pendulum` ou `whenever` : réponses justes, mais aucune durée
  garantie.
- Une erreur coûterait cher et rien d'autre ne la rattraperait. L'outil est
  jeune ; plusieurs failles sérieuses y ont été trouvées et corrigées pendant sa
  mise au point ([récit](docs/fr/mecanisme.md#le-point-délicat--les-frontières)).

La liste complète est dans [docs/fr/limites.md](docs/fr/limites.md).

## Pour aller plus loin

- [Comment ça marche](docs/fr/mecanisme.md)
- [Résultats mesurés](docs/fr/resultats.md)
- [Limites](docs/fr/limites.md)
- [État de l'art, et ce qui est nouveau](docs/fr/art-anterieur.md)

```console
$ pip install -e '.[test]' && pytest        # environ dix minutes
$ python bench/fuzz.py --programs 200       # programmes aléatoires contre la vérité
```

Licence MIT. Ce projet a été écrit avec une intelligence artificielle, Claude.
