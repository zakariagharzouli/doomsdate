"""Une boutique : horaires, jours fériés, fuseau horaire.  Rien n'y parle d'échéance.

    python examples/boutique.py
"""

from datetime import date, datetime, timedelta, timezone
from zoneinfo import ZoneInfo

import ephemerides

PARIS = ZoneInfo("Europe/Paris")


def paques(annee: int) -> date:
    a, b, c = annee % 19, annee // 100, annee % 100
    d = (19 * a + b - b // 4 - (b - (b + 8) // 25 + 1) // 3 + 15) % 30
    e = (32 + 2 * (b % 4) + 2 * (c // 4) - d - c % 4) % 7
    f = d + e - 7 * ((a + 11 * d + 22 * e) // 451) + 114
    return date(annee, f // 31, f % 31 + 1)


def etat() -> str:
    """Ce que le site affiche : aucune durée de validité n'est déclarée nulle part."""
    ici = datetime.now(PARIS)
    if ici.date() == paques(ici.year) + timedelta(days=1):
        return "fermé (lundi de Pâques)"
    if (ici.month, ici.day) in {(1, 1), (5, 1), (12, 25)}:
        return "fermé (jour férié)"
    if ici.weekday() == 6:
        return "fermé (dimanche)"
    ferme = 17 if ici.weekday() == 5 else 19
    return f"ouvert jusqu'à {ferme} h" if 9 <= ici.hour < ferme else "fermé"


if __name__ == "__main__":
    r = ephemerides.until(etat)
    print("Maintenant :", r.value)
    print("Garanti jusqu'à :", r.valid_until.astimezone(PARIS))
    print("À cause de :", r.cause)

    # Le week-end du changement d'heure et celui de Pâques 2027.
    print("\nDu 26 au 31 mars 2027 :")
    debut = datetime(2027, 3, 26, tzinfo=PARIS)
    t = ephemerides.timeline(etat, debut, debut + timedelta(days=5))
    for p in t:
        print(f"    {p.start.astimezone(PARIS):%a %d %H:%M %Z} -> {p.end.astimezone(PARIS):%a %d %H:%M %Z}  {p.value}")
    print(f"    ({len(t)} périodes, {t.runs} exécutions, couverture complète : {t.complete})")

    # Un cache sans durée de vie à choisir.
    etat_en_cache = ephemerides.cached(etat)
    for _ in range(10_000):
        etat_en_cache()
    print("\n10 000 appels :", etat_en_cache.cache_info())
    assert datetime.now(timezone.utc) < r.valid_until
