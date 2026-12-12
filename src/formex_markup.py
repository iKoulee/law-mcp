"""Text Formexu 4: řádky jednotky aktu EU s hloubkou ve stromu.

Bloky (odstavec, pododstavec, bod, položka seznamu…) dávají řádky, vložené prvky
(zvýraznění, datum, odkaz, uvozovky) zůstávají v řádku. Číslo odstavce nebo bodu
začíná řádek, který po něm následuje. Hloubka řádku je počet úrovní členění
(odstavec, položka, skupina bodů, citovaný text novely) nad ním, takže dělení
dlouhé jednotky (`unit_splitting`) zachází s řádky jako s fragmenty e-Sbírky.
Poznámka pod čarou je v textu značka ` 1)` a její text nese řádek, tabulka je
jeden uzel s řádkem textu na řádek tabulky. Instrukce zpracování (`<?CLG.MDFO?>`)
`xml.etree` vůbec nenačte.
"""

from __future__ import annotations

import re
from collections.abc import Callable, Iterable
from dataclasses import dataclass, replace
from xml.etree.ElementTree import Element


class FormexError(ValueError):
    """Soubor Formexu nemá tvar, kterému parser rozumí."""


@dataclass(frozen=True)
class FormexNode:
    """Řádek textu jednotky v pořadí dokumentu (tabulka je jeden uzel s více řádky).

    Pořadí v jednotce dělá uzly se stejným textem různými, jak dělení jednotky potřebuje.
    """

    position: int
    depth: int
    text: str
    footnotes: tuple[Footnote, ...] = ()
    header_lines: int = 0  # úvodní řádky textu, které tvoří záhlaví tabulky

    def with_text(self, text: str) -> FormexNode:
        """Týž uzel s jiným textem (kus tabulky rozdělené po řádcích)."""
        return replace(self, text=text)


@dataclass(frozen=True)
class Footnote:
    """Poznámka pod čarou: značka v textu a text poznámky."""

    mark: str
    text: str


_NOTE = "NOTE"
_NOTE_ID = "NOTE.ID"
_NOTE_REFERENCE = "NOTE.REF"
_ORIGINAL_MARK = "NUMBER.ORG"
# Poznámky tabulky stojí před ní a buňky na ně odkazují přes NOTE.REF.
_TABLE_NOTES = "GR.NOTES"
_LEADING_LETTERS_AND_ZEROS = re.compile(r"^[A-Z]*0*")


class FootnoteIndex:
    """Poznámky pod čarou jednoho souboru Formexu podle jejich ID."""

    def __init__(self, document: Element) -> None:
        self._footnotes = {
            note.attrib[_NOTE_ID]: _footnote(note)
            for note in document.iter(_NOTE)
            if _NOTE_ID in note.attrib
        }

    def footnote(self, note: Element) -> Footnote:
        """Poznámka, kterou prvek NOTE uvádí, nebo na kterou odkazuje."""
        note_id = note.get(_NOTE_ID) or note.get(_NOTE_REFERENCE, "")
        if note_id not in self._footnotes:
            raise FormexError(f"Poznámka pod čarou {note_id!r} v souboru není.")
        return self._footnotes[note_id]


def _footnote(note: Element) -> Footnote:
    """Značka je pořadí poznámky v souboru, které nese její ID (`E0012` → `12`).

    Poznámka citovaného předpisu (v textu novely) má vlastní značku, obvykle hvězdičku.
    """
    mark = note.get(_ORIGINAL_MARK) or _LEADING_LETTERS_AND_ZEROS.sub("", note.attrib[_NOTE_ID])
    paragraphs = [
        note.text or "",
        *(_render(child, _no_note) + (child.tail or "") for child in note),
    ]
    return Footnote(mark, _collapse(" ".join(paragraphs)))


def _no_note(note: Element) -> str:
    """Poznámka pod čarou v textu poznámky (Formex ji nedovoluje) se vynechá."""
    return ""


_QUOTATION_MARKS = frozenset({"QUOT.START", "QUOT.END"})
# Prvky, které text člení na řádky; ostatní prvky jsou součástí řádku (zvýraznění,
# datum, odkaz…), takže neznámý prvek text nerozdělí, jen ho připojí k řádku.
_BLOCKS = frozenset(
    {"ARTICLE", "ALINEA", "P", "PARAG", "LIST", "ITEM", "NP", "TXT", "GR.SEQ", "TITLE", "TI"}
    | {"STI", "QUOT.S", "CONTENTS", "CONSID", "CELL"}
)
# Úrovně členění: jejich řádky jsou o úroveň hlouběji než řádky nadřazeného prvku.
_LEVELS = frozenset({"PARAG", "ITEM", "GR.SEQ", "QUOT.S"})
# Číslo odstavce nebo bodu začíná první řádek, který po něm následuje.
_NUMBERS = frozenset({"NO.PARAG", "NO.P"})
_LIST = "LIST"
_TABLE = "TBL"
_ROW = "ROW"
_TYPE = "TYPE"
_HEADER = "HEADER"
_CELL = "CELL"
_CELL_SEPARATOR = " | "
_ROW_SEPARATOR = "\n"
# Položky pomlčkového seznamu číslo nemají, pomlčku doplní až sazba.
_DASH_LIST = "DASH"
_DASH = "—"


def unit_nodes(elements: Iterable[Element], notes: FootnoteIndex) -> list[FormexNode]:
    """Řádky textu prvků jednotky v pořadí dokumentu."""
    writer = _LineWriter(notes)
    for element in elements:
        writer.write(element)
    writer.flush()
    return writer.nodes


class _LineWriter:
    """Skládá řádky z bloků; vložené prvky a text mezi bloky tvoří jeden řádek."""

    def __init__(self, notes: FootnoteIndex) -> None:
        self._notes = notes
        self._footnotes: list[Footnote] = []
        self.nodes: list[FormexNode] = []
        self._number = ""
        self._run: list[str] = []
        self._depth = 0

    def write(self, element: Element) -> None:
        """Prvek jednotky: číslo, tabulka, blok, nebo vložený prvek do rozepsaného řádku."""
        if element.tag in _NUMBERS:
            self.flush()
            self._number = _collapse(_render(element, self._mark_note))
        elif element.tag == _TABLE:
            self.flush()
            self._table(element)
        elif element.tag in _BLOCKS:
            self.flush()
            self._block(element)
        else:
            self._run.append(_render_child(element, self._mark_note))

    def flush(self) -> None:
        """Rozepsaný řádek uzavře jako uzel; prázdný řádek nevznikne."""
        text = _collapse("".join(self._run))
        footnotes = tuple(self._footnotes)
        self._run = []
        self._footnotes = []
        if not text:
            return
        if self._number:
            text = f"{self._number} {text}"
            self._number = ""
        self.nodes.append(FormexNode(len(self.nodes), self._depth, text, footnotes))

    def _block(self, element: Element) -> None:
        level = 1 if element.tag in _LEVELS else 0
        self._depth += level
        self._run.append(element.text or "")
        for child in element:
            if _is_dash_list(element):
                self.flush()
                self._number = _DASH
            self.write(child)
            self._run.append(child.tail or "")
        self.flush()
        self._depth -= level

    def _table(self, table: Element) -> None:
        """Tabulka je jeden uzel: řádek tabulky na řádek textu, buňky oddělené svislítkem."""
        rows = list(table.iter(_ROW))
        cells = [[self._cell(cell) for cell in row.iter(_CELL)] for row in rows]
        lines = [_CELL_SEPARATOR.join(text for text, _ in row) for row in cells]
        footnotes = tuple(note for row in cells for _, notes in row for note in notes)
        node = FormexNode(
            len(self.nodes),
            self._depth,
            _ROW_SEPARATOR.join(lines),
            footnotes,
            header_lines=_header_rows(rows),
        )
        self.nodes.append(node)

    def _cell(self, cell: Element) -> tuple[str, tuple[Footnote, ...]]:
        """Text buňky na jednom řádku a poznámky, na které odkazuje."""
        writer = _LineWriter(self._notes)
        writer.write(cell)
        writer.flush()
        text = " ".join(node.text for node in writer.nodes)
        return text, tuple(note for node in writer.nodes for note in node.footnotes)

    def _mark_note(self, note: Element) -> str:
        footnote = self._notes.footnote(note)
        self._footnotes.append(footnote)
        return f" {footnote.mark})"


def _header_rows(rows: list[Element]) -> int:
    """Počet úvodních řádků tabulky, které jsou záhlavím."""
    count = 0
    for row in rows:
        if row.get(_TYPE) != _HEADER:
            break
        count += 1
    return count


def _is_dash_list(element: Element) -> bool:
    return element.tag == _LIST and element.get(_TYPE) == _DASH_LIST


type NoteMarker = Callable[[Element], str]


def _render(element: Element, mark_note: NoteMarker) -> str:
    """Text prvku i s vloženými prvky; poznámku pod čarou nahradí `mark_note`."""
    pieces = [element.text or ""]
    for child in element:
        pieces.append(_render_child(child, mark_note))
        pieces.append(child.tail or "")
    return "".join(pieces)


def _render_child(child: Element, mark_note: NoteMarker) -> str:
    if child.tag == _NOTE:
        return mark_note(child)
    if child.tag == _TABLE_NOTES:
        return ""
    if child.tag in _QUOTATION_MARKS:
        # Uvozovky jsou prázdný prvek s kódem znaku v šestnáctkové soustavě.
        return chr(int(child.attrib["CODE"], 16))
    return _render(child, mark_note)


def _collapse(text: str) -> str:
    """Mezery, zalomení i nezlomitelné mezery jako jedna mezera."""
    return " ".join(text.split())
