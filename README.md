# ephemerides

**Calcule à quel instant futur un programme Python changera de comportement, ou
tombera en panne, à cause de la date.**

*([English version](README.en.md))*

Un programme ne connaît pas l'avenir de ses entrées, sauf d'une : l'horloge. On
sait déjà ce qu'elle affichera dans trois ans. `ephemerides` suit l'heure à
travers du code Python ordinaire et en déduit, par calcul et non par essais, les
instants où ce code se comportera autrement. Il en tire deux outils.

## 1. Savoir quand vos tests vont casser

Un test qui passe aujourd'hui peut échouer dans huit mois : certificat périmé,
année écrite en dur, 29 février. D'habitude, on le découvre le jour où tout se
bloque.

```console
$ ephemerides scan -- pytest
```

Extrait réel, sur [`examples/test_bombes.py`](examples/test_bombes.py), avec
`--from 2026-07-01` pour faire comme si l'on était le 1ᵉʳ juillet 2026 :

```text
3 of 6 tests will change outcome before 2036-06-30:

examples/test_bombes.py::test_abonnement
    passed now, FAILS from 2028-02-29 00:00:00 UTC until 2028-03-01 00:00:00 UTC, 3 such stretches
    because now.date().replace((now.date().year + 1))  (examples/test_bombes.py:14)
    error   examples/test_bombes.py:14: ValueError: day is out of range for month
    confirmed by untouched runs before and after

examples/test_bombes.py::test_jeton
    passed now, FAILS from 2030-03-17 17:46:40 UTC
    because now < 1900000000  (examples/test_bombes.py:33)
    …

1 test fails if the clock turns at the wrong moment, which trying dates would not show:

examples/test_bombes.py::test_recu
    seen to fail, untouched, when 2026-07-02 00:00:00 UTC falls between two clock readings of the test
    because now.date() == now.date()  (examples/test_bombes.py:52)
    …
    the two readings were 0.0102 s apart; such instants come every day on average: about one run in 8,500,000
```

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
from ephemerides import cached, until, timeline

@cached
def etat_du_magasin():          # horaires, jours fériés, fuseau : aucune durée à choisir
    ...

r = until(etat_du_magasin)
r.value          # "ouvert jusqu'à 19 h"
r.valid_until    # 2026-12-31 19:00 à Paris
r.cause          # now.hour < 19  (boutique.py:32, in etat)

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
$ git clone <ce dépôt> && cd ephemerides
$ pip install .
$ python examples/boutique.py
$ ephemerides scan --from 2026-07-01 -- python -m pytest -q examples/test_bombes.py
```

`scan` demande Linux et un compilateur C (`gcc` ou `clang`) : il compile au
premier lancement la petite bibliothèque qui décale l'horloge du système. Le
paquet n'est pas publié sur PyPI.

## Est-ce que ça marche ?

- **23 vraies pannes de projets libres**, rejouées comme si l'on était 180 jours plus tôt :
  dans 22 cas, l'outil annonce la panne que l'auteur a réparée. Ces cas ont servi à le mettre
  au point ; ils ne disent pas ce qu'il vaudrait sur un projet jamais vu.
- **18 projets sains, 29 200 tests** : 108 121 prévisions vérifiées sans l'outil, aucune fausse.
  Les trois quarts sont faciles, car elles portent sur des tests qui ne regardent pas l'heure.
- **819 pannes tirées au hasard** : toutes trouvées, à la bonne heure. Une exécution seize ans
  plus tard en trouve 84, cent dates régulières 453. Le générateur est de moi, et ne produit que
  du code que l'outil sait suivre.
- **À savoir** : une simple exécution seize ans plus tard trouve déjà des tests fautifs dans la
  plupart des vrais projets, pour bien moins cher. `scan` ajoute l'instant, la cause, et les cas
  qu'elle manque. Personne d'autre que son auteur ne l'a encore utilisé.

Détail, méthode et échecs : [docs/resultats.md](docs/resultats.md).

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
  mise au point ([récit](docs/mecanisme.md#le-point-délicat--les-frontières)).

La liste complète est dans [docs/limites.md](docs/limites.md).

## Pour aller plus loin

- [Comment ça marche](docs/mecanisme.md)
- [Résultats mesurés](docs/resultats.md)
- [Limites](docs/limites.md)
- [État de l'art, et ce qui est nouveau](docs/art-anterieur.md)

```console
$ pip install -e '.[test]' && pytest        # environ dix minutes
$ python bench/fuzz.py --programs 200       # programmes aléatoires contre la vérité
```

Licence MIT.
