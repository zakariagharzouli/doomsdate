"""Des tests qui passent aujourd'hui.  Jusqu'à quand ?

    ephemerides scan --from 2026-07-01 -- python -m pytest -q examples/test_bombes.py

``--from`` fait comme si l'on était à cette date ; sans lui, c'est maintenant.
"""

import time
from datetime import date, datetime, timedelta


def renouveler(jour: date) -> date:
    """Un an d'abonnement de plus."""
    return jour.replace(year=jour.year + 1)


def age(naissance: date) -> int:
    t = date.today()
    return t.year - naissance.year - ((t.month, t.day) < (naissance.month, naissance.day))


def test_sans_date():
    assert sorted([3, 1, 2]) == [1, 2, 3]


def test_abonnement():
    """Le défaut est dans le programme : il casse un 29 février."""
    assert renouveler(date.today()) > date.today()


def test_jeton():
    """Un jeton « qui n'expire jamais », écrit il y a longtemps."""
    assert time.time() < 1_900_000_000


def test_tarif_jeune():
    assert age(date(2002, 11, 3)) < 26


def test_rappel_sous_trois_jours():
    """Juste quel que soit le jour : l'outil doit le reconnaître et le dire."""
    assert datetime.now() + timedelta(days=3) - datetime.now() > timedelta(days=2)


def recu() -> dict:
    jour = date.today()
    time.sleep(0.01)  # l'impression
    return {"jour": jour}


def test_recu():
    assert recu()["jour"] == date.today()
