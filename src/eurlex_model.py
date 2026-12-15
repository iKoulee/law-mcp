"""Model aktů EU z EUR-Lex: identifikátory, citace a popis aktu.

Akt EU se v databázi jmenuje podle ELI svého díla: `http://data.europa.eu/eli/reg/2014/910/oj`
je `eu/reg/2014/910`.
"""

from __future__ import annotations

import re
from dataclasses import dataclass

from law_model import Act, ApplicationKind

SOURCE_SYSTEM = "eurlex"
ELI_PREFIX = "http://data.europa.eu/eli/"
# Dokument Cellaru podle čísla CELEX: akt, konsolidované znění i oprava.
CELEX_RESOURCE_PREFIX = "http://publications.europa.eu/resource/celex/"
JURISDICTION = "eu"
# Text v Úředním věstníku nemá den znění; jmenuje se jako v ELI.
OFFICIAL_JOURNAL_VERSION = "oj"
# ELI díla: druh aktu, rok, číslo a /oj (text v Úředním věstníku).
_WORK_ELI = re.compile(
    re.escape(ELI_PREFIX)
    + r"(?P<kind>[a-z_]+)/(?P<year>\d{4})/(?P<number>\d+)/"
    + OFFICIAL_JOURNAL_VERSION
)

# Znaky čísel CELEX aktů, znění (02014R0910-20241018) i oprav (32014R0910R(01)).
_CELEX = re.compile(r"[0-9A-Z()-]+")
# Poznámka na konci názvu, která o aktu samém nic neříká.
_EEA_RELEVANCE_NOTE = "(Text s významem pro EHP)"
# Číslo aktu, jak ho uvádí název: „(EU) č. 910/2014“, „(EU) 2016/679“, „2002/58/ES“.
_TITLE_NUMBER = re.compile(
    r"(?:\((?:EU|ES|EHS|Euratom)\) )?(?:č\. ?)?(?P<first>\d+)/(?P<second>\d+)"
    r"(?:/(?:EU|ES|EHS|Euratom))?"
)
# Druh aktu z ELI → jak ho česky jmenuje citace.
KIND_NAMES = {
    "reg": "nařízení",
    "reg_impl": "prováděcí nařízení",
    "reg_del": "nařízení v přenesené pravomoci",
    "dir": "směrnice",
    "dir_impl": "prováděcí směrnice",
    "dir_del": "směrnice v přenesené pravomoci",
    "dec": "rozhodnutí",
    "dec_impl": "prováděcí rozhodnutí",
    "dec_del": "rozhodnutí v přenesené pravomoci",
}


class CellarError(ValueError):
    """Údaje z Cellaru nepopisují akt EU tak, jak ho databáze potřebuje."""


@dataclass(frozen=True)
class CellarAct:
    """Akt EU, jak ho vede Cellar: číslo CELEX, ELI díla, český název a platnost.

    `end_of_validity` je None, dokud akt platí bez určeného konce.
    """

    celex: str
    eli: str
    title: str
    entered_into_force: str
    end_of_validity: str | None


@dataclass(frozen=True)
class CellarCorrection:
    """Oprava aktu s českým textem, jak ji vede Cellar: opravený akt, CELEX a ELI opravy."""

    act_celex: str
    celex: str  # "32024R1689R(03)"
    eli: str  # ELI opravy; bez něj dokument Cellaru podle CELEX
    published_on: str


@dataclass(frozen=True)
class CellarApplicationDay:
    """Den použitelnosti aktu nebo jeho části, případně den provedení směrnice."""

    act_celex: str
    day: str
    kind: ApplicationKind
    provision: str  # "čl. 113 písm. a)"; prázdné, když ho Cellar neuvádí


@dataclass(frozen=True)
class ConsolidatedResource:
    """Co konsolidované znění zapracovává: akt sám, novelu, opravu nebo předchozí znění."""

    celex: str
    eli: str | None


@dataclass(frozen=True)
class ConsolidatedVersion:
    """Konsolidované znění aktu v Cellaru: číslo CELEX, den, od kterého platí, a co zapracovává.

    Cellar vede u každého znění akt sám, jeho opravy, novely, které znění zapracovalo,
    a někdy i předchozí konsolidované znění.
    """

    celex: str
    valid_from: str
    consolidates: tuple[ConsolidatedResource, ...]


@dataclass(frozen=True)
class _WorkEli:
    kind: str
    year: int
    number: int


def describe_act(cellar_act: CellarAct) -> Act:
    work = _parse_eli(cellar_act.eli)
    return Act(
        act_id=act_id(cellar_act.eli),
        source_system=SOURCE_SYSTEM,
        source_key=cellar_act.celex,
        source_iri=cellar_act.eli,
        jurisdiction=JURISDICTION,
        collection=None,
        year=work.year,
        number=str(work.number),
        citation=citation_from_title(cellar_act.eli, cellar_act.title),
        title=_title(cellar_act.title),
    )


def _title(cellar_title: str) -> str:
    return _normalize_spaces(cellar_title).removesuffix(_EEA_RELEVANCE_NOTE).rstrip()


def is_work_eli(eli: str) -> bool:
    """ELI díla aktu, ne opravy, konsolidovaného znění ani jazykové verze."""
    return _WORK_ELI.fullmatch(eli) is not None


def act_id(eli: str) -> str:
    work = _parse_eli(eli)
    return f"{JURISDICTION}/{work.kind}/{work.year}/{work.number}"


def _parse_eli(eli: str) -> _WorkEli:
    match = _WORK_ELI.fullmatch(eli)
    if match is None:
        raise CellarError(f"{eli} není ELI aktu EU (…/eli/<druh>/<rok>/<číslo>/oj).")
    return _WorkEli(match["kind"], int(match["year"]), int(match["number"]))


def consolidated_version_id(act: str, valid_from: str) -> str:
    """Konsolidované znění aktu: den, od kterého platí (ISO datum)."""
    return f"{act}/{valid_from}"


def official_journal_version_id(act: str) -> str:
    """Text aktu, jak vyšel v Úředním věstníku."""
    return f"{act}/{OFFICIAL_JOURNAL_VERSION}"


def version_eli(version_id: str) -> str:
    """ELI znění: `eu/reg/2014/910/2024-10-18` → `http://data.europa.eu/eli/reg/2014/910/2024-10-18`.

    Text v Úředním věstníku (`…/oj`) má ELI díla.
    """
    return ELI_PREFIX + eli_path(version_id)


def eli_path(version_id: str) -> str:
    """Znění, jak ho jmenuje ELI za svým začátkem: `reg/2014/910/2024-10-18`."""
    return version_id.removeprefix(f"{JURISDICTION}/")


def require_celex(celex: str) -> str:
    """Číslo CELEX beze změny; jiné znaky (uvozovky, lomítka) jsou `CellarError`.

    Číslo jde do dotazů SPARQL i do jmen souborů, proto se ověřuje, než se použije.
    """
    if not _CELEX.fullmatch(celex):
        raise CellarError(f"{celex!r} není číslo CELEX.")
    return celex


def celex_resource(celex: str) -> str:
    """IRI dokumentu Cellaru s daným číslem CELEX."""
    return CELEX_RESOURCE_PREFIX + celex


def citation_from_title(eli: str, title: str) -> str:
    """Citace aktu: druh podle ELI a číslo aktu, jak ho uvádí jeho český název."""
    work = _parse_eli(eli)
    kind = KIND_NAMES.get(work.kind)
    if kind is None:
        raise CellarError(f"Druh aktu {work.kind} ({eli}) citace neumí pojmenovat.")
    for match in _TITLE_NUMBER.finditer(_normalize_spaces(title)):
        if {int(match["first"]), int(match["second"])} == {work.year, work.number}:
            return f"{kind} {match[0]}"
    raise CellarError(f"Název aktu {eli} neuvádí jeho číslo: {title}")


def _normalize_spaces(text: str) -> str:
    # Názvy z Cellaru dělí slova i nezlomitelnými mezerami.
    return " ".join(text.split())
