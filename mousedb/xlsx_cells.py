"""Change single cells of an .xlsx workbook and leave every other byte alone.

WHY
---
A tracking sheet is a person's workbook: formulas with their last calculated
results, conditional formatting, column widths, comments, add-in parts. Opening
it with openpyxl and saving it rewrites all of that -- and drops every
formula's calculated result, which the sheet importer reads. So a tool that has
to put values into a few cells does it here: the workbook is a zip of XML
parts, only the parts of the sheets that change are edited, as text, and every
other part is copied through unchanged.

WHAT IT DOES
------------
``Workbook(data)`` takes the file's bytes. ``set_cells(sheet, {ref: Write})``
puts a number, a date serial or a text into the named cells; ``to_bytes()``
gives the new file. A cell that holds a formula is never written: it comes back
in the list of refused cells, so the caller can tell a person.

A text is written as an inline string, so the shared-string table (which every
other sheet points into by position) is not touched. A cell that already
exists keeps its style; a new cell takes the style the caller names (usually a
neighbour's). A new row or cell is put in its place in row and column order,
the row's ``spans`` hint is dropped when a cell lands outside it, and the
sheet's ``dimension`` is widened to cover what was written.
``match_column_width`` widens a column to another's width, for a new column
whose date would otherwise not fit.

``force_recalculation()`` marks the workbook so Excel recalculates every
formula when it next opens it. WHY: a formula that reads a changed cell (an
average over a row that just got a new day) still carries its old calculated
result in the file; Excel only refreshes it when told the results are stale.
"""
from __future__ import annotations

import io
import re
import zipfile
from collections import OrderedDict
from dataclasses import dataclass
from typing import Dict, List, Optional, Tuple, Union
from xml.sax.saxutils import escape

_REF_RE = re.compile(r"^([A-Z]{1,3})(\d+)$")
_ROW_RE = re.compile(r'<row\b([^>]*?)(/>|>(.*?)</row>)', re.S)
_CELL_RE = re.compile(r'<c\b([^>]*?)(/>|>(.*?)</c>)', re.S)
_ATTR_RE = re.compile(r'(\w[\w:]*)="([^"]*)"')


def col_index(letters: str) -> int:
    """'A' -> 1, 'AB' -> 28."""
    n = 0
    for ch in letters:
        n = n * 26 + (ord(ch) - 64)
    return n


def col_letters(index: int) -> str:
    """1 -> 'A', 28 -> 'AB'."""
    out = ""
    while index:
        index, rem = divmod(index - 1, 26)
        out = chr(65 + rem) + out
    return out


def split_ref(ref: str) -> Tuple[int, int]:
    """'AB12' -> (row 12, column 28)."""
    m = _REF_RE.match(ref)
    if not m:
        raise ValueError("not a cell reference: %r" % (ref,))
    return int(m.group(2)), col_index(m.group(1))


def make_ref(row: int, col: int) -> str:
    return "%s%d" % (col_letters(col), row)


@dataclass
class Write:
    """What to put in one cell. ``value``: a number (int or float; a date is
    given as its serial number) or a text. ``style``: the style index for a
    cell that does not exist yet; an existing cell keeps its own, unless
    ``restyle`` is set, in which case it takes ``style`` too (None = no style
    of its own, i.e. the default look)."""
    value: Union[int, float, str]
    style: Optional[str] = None
    restyle: bool = False


def _number_text(v) -> str:
    if isinstance(v, bool):
        raise ValueError("a cell value must be a number or a text, not a bool")
    if isinstance(v, int):
        return str(v)
    if v == int(v) and abs(v) < 1e15:
        return str(int(v))
    return repr(float(v))


def _cell_xml(ref: str, style: Optional[str], value) -> str:
    s = ' s="%s"' % style if style not in (None, "") else ""
    if isinstance(value, str):
        keep = ' xml:space="preserve"' if value != value.strip() else ""
        return '<c r="%s"%s t="inlineStr"><is><t%s>%s</t></is></c>' % (ref, s, keep, escape(value))
    return '<c r="%s"%s><v>%s</v></c>' % (ref, s, _number_text(value))


class Workbook:
    """An .xlsx file held as its parts; see the module docstring."""

    def __init__(self, data: bytes):
        self._zip = zipfile.ZipFile(io.BytesIO(data))
        self._changed: Dict[str, bytes] = {}
        wb = self._text("xl/workbook.xml")
        rels = self._text("xl/_rels/workbook.xml.rels")
        targets = {}
        for m in re.finditer(r"<Relationship\b[^>]*>", rels):
            a = dict(_ATTR_RE.findall(m.group(0)))
            if "Id" in a and "Target" in a:
                t = a["Target"]
                targets[a["Id"]] = t[1:] if t.startswith("/") else "xl/" + t
        self._sheets: Dict[str, str] = {}
        for m in re.finditer(r"<sheet\b[^>]*>", wb):
            a = dict(_ATTR_RE.findall(m.group(0)))
            if a.get("r:id") in targets:
                self._sheets[_unescape(a.get("name", ""))] = targets[a["r:id"]]

    # -- parts ---------------------------------------------------------------
    def _text(self, part: str) -> str:
        if part in self._changed:
            return self._changed[part].decode("utf-8")
        return self._zip.read(part).decode("utf-8")

    def sheet_names(self) -> List[str]:
        return list(self._sheets)

    def sheet_xml(self, sheet: str) -> str:
        return self._text(self._sheets[sheet])

    # -- reading styles ------------------------------------------------------
    def cell_style(self, sheet: str, ref: str) -> Optional[str]:
        """The style index of an existing cell, or None."""
        row, _ = split_ref(ref)
        xml = self.sheet_xml(sheet)
        rm = _find_row(xml, row)
        if rm is None or rm.group(3) is None:
            return None
        for cm in _CELL_RE.finditer(rm.group(3)):
            a = dict(_ATTR_RE.findall(cm.group(1)))
            if a.get("r") == ref:
                return a.get("s")
        return None

    # -- writing -------------------------------------------------------------
    def set_cells(self, sheet: str, writes: Dict[str, Write]) -> List[str]:
        """Write the cells; return the references refused because the cell
        holds a formula (those are left exactly as they were)."""
        part = self._sheets[sheet]
        xml = self.sheet_xml(sheet)
        refused: List[str] = []
        by_row: Dict[int, Dict[int, Tuple[str, Write]]] = {}
        for ref, w in writes.items():
            r, c = split_ref(ref)
            by_row.setdefault(r, {})[c] = (ref, w)
        max_row = max_col = 0
        for r in sorted(by_row):
            xml, row_refused, wrote_cols = _write_row(xml, r, by_row[r])
            refused += row_refused
            if wrote_cols:
                max_row = max(max_row, r)
                max_col = max(max_col, max(wrote_cols))
        if max_row:
            xml = _widen_dimension(xml, max_row, max_col)
        self._changed[part] = xml.encode("utf-8")
        return refused

    def match_column_width(self, sheet: str, col: int, like: int) -> bool:
        """Give column ``col`` the width of column ``like`` if it is narrower
        (a date written into a narrow column shows as #####). Returns whether
        anything changed."""
        part = self._sheets[sheet]
        xml = self.sheet_xml(sheet)
        m = re.search(r"<cols>(.*?)</cols>", xml, re.S)
        if not m:
            return False
        entries = []
        for cm in re.finditer(r"<col\b([^>]*?)/>", m.group(1)):
            a = OrderedDict(_ATTR_RE.findall(cm.group(1)))
            entries.append(a)

        def covering(c):
            for a in entries:
                if int(a["min"]) <= c <= int(a["max"]):
                    return a
            return None

        src, dst = covering(like), covering(col)
        if src is None or "width" not in src:
            return False
        if dst is not None and float(dst.get("width", 0)) >= float(src["width"]):
            return False
        new = OrderedDict(dst or {})
        new.update(min=str(col), max=str(col), width=src["width"], customWidth="1")
        new.pop("bestFit", None)
        out = []
        for a in entries:
            if a is not dst:
                out.append(a)
                continue
            lo, hi = int(a["min"]), int(a["max"])
            if lo < col:
                out.append(OrderedDict(a, max=str(col - 1)))
            if hi > col:
                out.append(OrderedDict(a, min=str(col + 1)))
        out.append(new)
        out.sort(key=lambda a: int(a["min"]))
        cols = "<cols>%s</cols>" % "".join(
            "<col %s/>" % " ".join('%s="%s"' % kv for kv in a.items()) for a in out)
        self._changed[part] = (xml[:m.start()] + cols + xml[m.end():]).encode("utf-8")
        return True

    def force_recalculation(self) -> None:
        """Make Excel recalculate every formula when it next opens the file."""
        wb = self._text("xl/workbook.xml")
        m = re.search(r"<calcPr\b([^>]*?)/>", wb)
        if m:
            attrs = re.sub(r'\s*fullCalcOnLoad="[^"]*"', "", m.group(1))
            wb = wb[:m.start()] + '<calcPr%s fullCalcOnLoad="1"/>' % attrs + wb[m.end():]
        else:
            # calcPr comes after definedNames/sheets and before the parts Excel
            # writes last; directly after </sheets> (or </definedNames>) is valid.
            anchor = wb.find("</definedNames>")
            anchor = anchor + len("</definedNames>") if anchor >= 0 else wb.find("</sheets>") + len("</sheets>")
            wb = wb[:anchor] + '<calcPr fullCalcOnLoad="1"/>' + wb[anchor:]
        self._changed["xl/workbook.xml"] = wb.encode("utf-8")

    def to_bytes(self) -> bytes:
        """The workbook with the changed parts; every other part is copied
        through as it was, in the same order and with the same compression."""
        out = io.BytesIO()
        with zipfile.ZipFile(out, "w") as z:
            for info in self._zip.infolist():
                data = self._changed.get(info.filename)
                if data is None:
                    data = self._zip.read(info.filename)
                z.writestr(info, data, compress_type=info.compress_type)
        return out.getvalue()


def _unescape(s: str) -> str:
    return (s.replace("&lt;", "<").replace("&gt;", ">").replace("&quot;", '"')
             .replace("&apos;", "'").replace("&amp;", "&"))


def _find_row(xml: str, row: int):
    m = re.search(r'<row\b[^>]*?\br="%d"[^>]*?(/>|>(.*?)</row>)' % row, xml, re.S)
    if m is None:
        return None
    return _ROW_RE.match(xml, m.start())


def _write_row(xml: str, row: int, cells: Dict[int, Tuple[str, Write]]):
    """Put the given cells into one row. Returns (xml, refused refs, columns written)."""
    refused: List[str] = []
    rm = _find_row(xml, row)
    if rm is None:
        body = "".join(_cell_xml(ref, w.style, w.value) for c, (ref, w) in sorted(cells.items()))
        new_row = '<row r="%d">%s</row>' % (row, body)
        return _insert_row(xml, row, new_row), refused, list(cells)
    attrs, inner = rm.group(1), rm.group(3) or ""
    existing = []                       # (col, start, end, attrs, inner) within `inner`
    for cm in _CELL_RE.finditer(inner):
        a = dict(_ATTR_RE.findall(cm.group(1)))
        existing.append((split_ref(a["r"])[1], cm.start(), cm.end(), a, cm.group(3) or ""))
    have = {e[0]: e for e in existing}
    pieces: List[Tuple[int, str]] = []
    wrote: List[int] = []
    for col, start, end, a, cell_inner in existing:
        if col in cells:
            ref, w = cells[col]
            if "<f" in cell_inner:
                refused.append(ref)
                pieces.append((col, inner[start:end]))
            else:
                pieces.append((col, _cell_xml(ref, w.style if w.restyle else a.get("s"), w.value)))
                wrote.append(col)
        else:
            pieces.append((col, inner[start:end]))
    for col, (ref, w) in cells.items():
        if col not in have:
            pieces.append((col, _cell_xml(ref, w.style, w.value)))
            wrote.append(col)
    pieces.sort(key=lambda p: p[0])
    if wrote:
        sm = re.search(r'\sspans="(\d+):(\d+)"', attrs)
        if sm and (min(wrote) < int(sm.group(1)) or max(wrote) > int(sm.group(2))):
            attrs = attrs[:sm.start()] + attrs[sm.end():]
    new_row = "<row%s>%s</row>" % (attrs, "".join(p[1] for p in pieces))
    return xml[:rm.start()] + new_row + xml[rm.end():], refused, wrote


def _insert_row(xml: str, row: int, new_row: str) -> str:
    """Insert a row element in row order inside sheetData."""
    after = None
    for m in re.finditer(r'<row\b[^>]*?\br="(\d+)"', xml):
        if int(m.group(1)) > row:
            return xml[:m.start()] + new_row + xml[m.start():]
        after = m
    end = xml.find("</sheetData>")
    if end >= 0:
        return xml[:end] + new_row + xml[end:]
    empty = xml.find("<sheetData/>")
    if empty < 0:
        raise ValueError("the sheet has no sheetData element")
    return xml[:empty] + "<sheetData>" + new_row + "</sheetData>" + xml[empty + len("<sheetData/>"):]


def _widen_dimension(xml: str, max_row: int, max_col: int) -> str:
    m = re.search(r'<dimension ref="([A-Z]+)(\d+)(?::([A-Z]+)(\d+))?"/>', xml)
    if not m:
        return xml
    c1, r1 = m.group(1), int(m.group(2))
    c2 = col_index(m.group(3) or m.group(1))
    r2 = int(m.group(4) or m.group(2))
    if max_row <= r2 and max_col <= c2:
        return xml
    new = '<dimension ref="%s%d:%s%d"/>' % (c1, r1, col_letters(max(c2, max_col)), max(r2, max_row))
    return xml[:m.start()] + new + xml[m.end():]
