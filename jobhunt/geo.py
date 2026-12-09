"""Country presets for the location filter. Postings often name only the city ("Munich", "München")."""
from __future__ import annotations

GERMANY = [
    "germany", "deutschland", "bundesweit",
    "berlin", "hamburg", "munich", "münchen", "muenchen", "cologne", "köln", "koeln", "frankfurt",
    "stuttgart", "düsseldorf", "duesseldorf", "dusseldorf", "leipzig", "dortmund", "essen", "bremen", "dresden",
    "hanover", "hannover", "nuremberg", "nürnberg", "nuernberg", "duisburg", "bochum", "wuppertal", "bielefeld",
    "bonn", "münster", "muenster", "mannheim", "karlsruhe", "augsburg", "wiesbaden", "aachen", "kiel",
    "freiburg", "heidelberg", "darmstadt", "regensburg", "ingolstadt", "würzburg", "wuerzburg", "ulm",
    "wolfsburg", "göttingen", "goettingen", "erlangen", "potsdam", "jena", "mainz", "saarbrücken", "saarbruecken",
    "magdeburg", "rostock", "kassel", "braunschweig", "chemnitz", "halle", "lübeck", "luebeck", "oldenburg",
    "osnabrück", "osnabrueck", "paderborn", "heilbronn", "walldorf", "garching", "ilmenau", "kaiserslautern",
    "bayern", "bavaria", "baden-württemberg", "baden-wuerttemberg", "nordrhein-westfalen", "nrw", "hessen",
    "niedersachsen", "sachsen", "saxony", "thüringen", "thueringen", "brandenburg", "schleswig-holstein",
    "rheinland-pfalz", "saarland", "mecklenburg-vorpommern", "sachsen-anhalt",
]

COUNTRY_TERMS: dict[str, list[str]] = {"germany": GERMANY}


def location_terms(countries: list[str], extra: list[str]) -> list[str]:
    terms = list(extra)
    for c in countries:
        terms += COUNTRY_TERMS[c.lower()]
    return terms
