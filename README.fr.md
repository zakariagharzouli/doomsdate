<p align="center">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="docs/images/wordmark-dark.svg">
    <img src="docs/images/wordmark-light.svg" width="420" alt="doomsdate">
  </picture>
</p>

<p align="center"><b>Anticipez les pannes liées au temps avec Python et Node.js.</b></p>

<p align="center">Un outil gratuit de <b><a href="https://residual-labs.fr/doomsdate">Residual Labs</a></b> · <a href="README.md">English version</a></p>

Doomsdate calcule quand vos tests Python risquent d’échouer et vérifie vos suites Python ou Node.js à des dates futures.

## Nouveautés de la version 0.3.0

- `check --against main` vérifie la provenance des modules chargés par pytest, y compris après une installation éditable avec ou sans dossier `src/`. En cas de doute sur la référence, il renvoie `inconclusive`.
- Les tests ignorés et les échecs attendus à toutes les dates figurent dans `skipped`. Un changement de statut reste à examiner. Les pannes de collecte, de préparation et de nettoyage des fixtures portent la date et la phase de l’échec.
- Le calendrier par défaut atteint la fin des dix ans demandés. Le rapport affiche le dernier échantillon vérifié et les contrôles manquants. Le solveur Python vérifie son budget de temps jusque dans ses boucles coûteuses.
- Jest, Vitest et JUnit Platform rejoignent pytest et le lanceur intégré de Node. Le [guide des adaptateurs expérimentaux](docs/release-0.3.md) donne les commandes et les limites.

| Question | Commande | Résultat |
| --- | --- | --- |
| Quand un test Python risque-t-il d’échouer ? | `doomsdate scan -- pytest` | Intervalles calculés et essais de confirmation |
| Puis-je reproduire la panne à certaines dates ? | `doomsdate check` | Deux exécutions par date avec le lanceur choisi |
| Ma modification introduit-elle une panne ? | `doomsdate check --against main` | Même calendrier sur les deux versions |
| Que montrent deux rapports enregistrés ? | `doomsdate diff base.json candidate.json` | Comparaison hors ligne des observations communes |

Installez cette version depuis son dossier avec `python -m pip install .`.
Pour `scan` et `check`, prévoyez Linux, un compilateur C, Python 3.11 à 3.13 et les dépendances de vos tests.

### Tester le 29 février avec Node.js ou pytest

```sh
TZ=UTC doomsdate check --adapter node --from 2028-02-28T12:00 \
  --at 2028-02-29T12:00 --at 2028-03-01T12:00 -- node --test
TZ=UTC doomsdate check --from 2027-01-01 --samples 12 -- python -m pytest
```

L’adaptateur Node utilise le lanceur intégré `node:test`, testé avec Node 20, 22 et 24. Doomsdate vérifie
l’heure dans le processus de test. Un test qui installe ensuite sa propre horloge peut annuler le décalage.

Par défaut, `check` répartit jusqu’à 12 dates sur dix ans, point de départ compris. Il privilégie les
29 février et les changements d’année. Pour JavaScript, il cherche aussi les dates écrites dans le code
et les comparaisons simples avec `Date.now()`. Répétez `--at` pour remplacer ce calendrier par vos échéances.
Une panne observée le 29 février peut avoir commencé plus tôt. Une panne entre deux essais peut passer inaperçue.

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
qu’elle réussissait au même instant et `known` qu’elle échouait aussi. Un test absent, instable ou ignoré à certaines dates
peut rendre la comparaison `inconclusive`. Consultez `reasons` même lorsqu’une régression est prioritaire.
Régénérez les anciennes références pytest après la mise à jour. La 0.3.0 utilise les identifiants natifs de pytest.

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

L’exemple distant ci-dessous utilise la 0.2.0. Pour tester la 0.3.0 depuis une copie de ce dépôt, remplacez
la valeur de `uses` pour Doomsdate par `./`. Installez les dépendances de votre projet avant le contrôle.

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
restent disponibles. Ajoutez `credit: "false"` dans l’Action ou `--no-credit` dans la commande pour masquer la signature. Le JSON ne contient jamais cette ligne.

## Est-ce que ça marche ?

Lors d’un essai séparé sur dix projets avec la **0.1.0**, quatre analyses ont abouti sans rien signaler,
deux ont été arrêtées après 15 minutes, trois suites échouaient déjà au départ et une installation a échoué.
Le [cas de Sentry](https://github.com/getsentry/symx/issues/146) provient d’une recherche ciblée ultérieure.
Ces essais ne mesurent pas la fréquence des bugs de date sur de nouveaux projets. Les mesures historiques
ci-dessous portent sur d’autres jeux de tests.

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
