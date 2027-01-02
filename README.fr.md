<p align="center">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="docs/images/wordmark-dark.svg">
    <img src="docs/images/wordmark-light.svg" width="420" alt="doomsdate">
  </picture>
</p>

<p align="center"><b>Anticipez les pannes liées au temps avec Python et Node.js.</b></p>

<p align="center"><a href="README.md">English version</a></p>

Doomsdate calcule quand vos tests Python risquent d’échouer et vérifie vos suites Python ou Node.js à des dates futures.

## Nouveautés de la version 0.2.0

| Question | Commande | Résultat |
| --- | --- | --- |
| Quand un test Python risque-t-il d’échouer ? | `doomsdate scan -- pytest` | Intervalles calculés et essais de confirmation |
| Puis-je reproduire la panne à certaines dates ? | `doomsdate check` | Deux exécutions par date avec pytest ou Node.js |
| Ma modification introduit-elle une panne ? | `doomsdate check --against main` | Même calendrier sur les deux versions |
| Que montrent deux rapports enregistrés ? | `doomsdate diff base.json candidate.json` | Comparaison hors ligne des observations communes |

Installez Doomsdate avec `python -m pip install git+https://github.com/zakariagharzouli/doomsdate`.
Pour `scan` et `check`, prévoyez Linux, un compilateur C, Python 3.11 à 3.13 et les dépendances de vos tests.

### Tester le 29 février avec Node.js ou pytest

```sh
TZ=UTC doomsdate check --adapter node --from 2028-02-28T12:00 \
  --at 2028-02-29T12:00 --at 2028-03-01T12:00 -- node --test
TZ=UTC doomsdate check --from 2027-01-01 --samples 12 -- python -m pytest
```

L’adaptateur Node expérimental utilise le lanceur intégré `node:test`, testé avec Node 24.
Les deux adaptateurs lisent les résultats JUnit XML et vérifient l’heure au démarrage des processus de test
Node ou de la session pytest. Un test qui installe ensuite sa propre horloge peut annuler le décalage.

Par défaut, `check` choisit jusqu’à 12 dates, point de départ compris, en privilégiant les années bissextiles
et les fins de mois. Répétez `--at` pour choisir les dates futures. Si le test échoue le 29 février puis
réussit le 1ᵉʳ mars, le rapport conserve l’échec observé. Les heures exactes de début et de fin restent
inconnues. Une panne entre deux essais peut passer inaperçue.

### Comparer deux versions ou deux rapports

```sh
TZ=UTC doomsdate check --adapter node --against main --max-launches 48 --budget-seconds 180
```

Lancez cette commande depuis votre branche de travail. Doomsdate extrait la référence Git locale dans un
répertoire temporaire, puis teste vos fichiers actuels, modifications non commitées comprises. Les dépendances
doivent être accessibles aux deux versions. Exécutez uniquement du code de confiance, car les tests peuvent
modifier des ressources externes.

```sh
TZ=UTC doomsdate check --adapter node --json base.json
# Modifiez votre code ici.
TZ=UTC doomsdate check --adapter node --baseline base.json --json candidate.json
doomsdate diff base.json candidate.json
```

`--baseline` reprend les dates enregistrées. Conservez la même commande, le même environnement d’exécution,
le même adaptateur et le même fuseau horaire. `diff` accepte uniquement les rapports de `check`.
Chaque échec observé reçoit un identifiant stable dérivé de l’adaptateur, du test et de l’instant.
Un échec reproductible après une réussite initiale est `confirmed`. Avec une référence, `new` indique
qu’elle réussissait au même instant et `known` qu’elle échouait aussi. Un test absent, ignoré ou instable
peut rendre la comparaison `inconclusive`. Consultez `reasons` même lorsqu’une régression est prioritaire.

### Lire les preuves et limiter le coût en CI

- `scan --json rapport.json` conserve les intervalles d’échec distincts dans `windows`, les échecs observés
  par échantillonnage et les identifiants stables des tests. Chaque prédiction est confirmée (`confirmed`),
  contredite (`contradicted`) ou non vérifiée (`unverified`). Seul un passage confirmé de réussite à échec
  déclenche le code 1.
- `largest_gap_us` indique les lacunes de couverture, même inférieures à une seconde. `resolution_us` mesure
  l’incertitude entre les départs de test. `boundary_proven` indique si les intervalles se rejoignent.
  L’ancien champ `exact` utilise une tolérance.
- `--max-launches` compte les lancements sur les deux versions, confirmations comprises. `--budget-seconds`
  limite le temps disponible pour lancer les tests. `--max-runs` reste un objectif pondéré pour `scan`.
- Le code `0` signifie qu’aucune régression n’a été confirmée sur les scénarios vérifiés, `1` signale une
  régression, `2` une erreur et `3` une comparaison non concluante ou un scan interrompu. Le rapport JSON
  partiel reste disponible quand le budget est épuisé.

Le [guide technique en anglais](docs/vnext.md) détaille les règles de comparaison.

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

Quand le calcul le permet, le rapport indique l’instant, la condition et la ligne en cause.
Le scanner tente de confirmer la prédiction avant et après cet instant, sans instrumentation de suivi,
avec l’horloge décalée. Il distingue les périodes couvertes des dates simplement essayées.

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

## GitHub Action

Dans une branche de travail, ajoutez ces étapes au job Linux et installez les dépendances de votre projet avant le contrôle.

```yaml
- uses: actions/checkout@v4
  with:
    fetch-depth: 0
- uses: actions/setup-python@v5
  with:
    python-version: '3.12'
- uses: actions/setup-node@v4
  with:
    node-version: 24
- uses: zakariagharzouli/doomsdate@f07040f033c765c77a1a07ce72698d9a093f925b # 0.2.0
  with:
    mode: check
    adapter: node
    against: origin/main
    from: '2027-01-01'
    max-launches: '48'
    budget-seconds: '180'
```

Le mode par défaut reste `scan` avec pytest. Le résumé du job affiche les résultats. Les sorties sont
`verdict`, `report` (chemin du JSON) et `will-fail` pour les décisions concluantes. `fail: "false"`
transforme uniquement le code 1 en avertissement. Les options `years`, `max-runs` et `working-directory`
restent disponibles.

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
