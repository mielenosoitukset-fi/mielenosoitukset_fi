"""Version history of the public guides at ``/ohjeet``.

Every change to the wording or the facts of the public guides adds a new first
entry here, in the same pull request. The guide page shows the newest version
and the full list, so readers can see what changed and when. Dates are ISO
dates (Helsinki time); the page shows them in Finnish form.
"""
from datetime import date

# Newest first. ``changes`` are plain-language sentences for readers.
GUIDE_VERSIONS = (
    {
        "version": 2,
        "date": "2026-11-29",
        "changes": (
            "Ohjeisiin lisättiin versionumero ja muutoshistoria.",
            "Tekstit kirjoitettiin selkeämmiksi: vähemmän teknisiä sanoja ja suurempi tekstikoko.",
            "Sivun rakenne korjattiin ruudunlukijalle sopivammaksi.",
        ),
    },
    {
        "version": 1,
        "date": "2026-04-29",
        "changes": (
            "Ensimmäinen julkinen ohjekeskus: ilmoituksen teko, tarkistuslista, "
            "ongelmatilanteet, tapahtumakuva ja organisaatiotilit.",
        ),
    },
)


def current_version():
    return GUIDE_VERSIONS[0]


def finnish_date(iso):
    year, month, day = (int(part) for part in iso.split("-"))
    date(year, month, day)  # raises ValueError for an impossible date
    return f"{day}.{month}.{year}"


def versions_for_page():
    return [
        {**entry, "date_fi": finnish_date(entry["date"]), "iso": entry["date"]}
        for entry in GUIDE_VERSIONS
    ]
