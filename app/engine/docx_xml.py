from __future__ import annotations

import os
from typing import Any

from lxml import etree

W_NS = "http://schemas.openxmlformats.org/wordprocessingml/2006/main"
R_NS = "http://schemas.openxmlformats.org/officeDocument/2006/relationships"
REL_NS = "http://schemas.openxmlformats.org/package/2006/relationships"
CT_NS = "http://schemas.openxmlformats.org/package/2006/content-types"
XML_NS = "http://www.w3.org/XML/1998/namespace"
W = f"{{{W_NS}}}"
R = f"{{{R_NS}}}"

NS = {"w": W_NS, "r": R_NS}

HEADER_REL_TYPE = "http://schemas.openxmlformats.org/officeDocument/2006/relationships/header"
FOOTER_REL_TYPE = "http://schemas.openxmlformats.org/officeDocument/2006/relationships/footer"
HEADER_CONTENT_TYPE = "application/vnd.openxmlformats-officedocument.wordprocessingml.header+xml"
FOOTER_CONTENT_TYPE = "application/vnd.openxmlformats-officedocument.wordprocessingml.footer+xml"
NUMBERING_REL_TYPE = "http://schemas.openxmlformats.org/officeDocument/2006/relationships/numbering"
NUMBERING_CONTENT_TYPE = "application/vnd.openxmlformats-officedocument.wordprocessingml.numbering+xml"

PAPER_TWIPS = {
    "A4": (11906, 16838),
    "A3": (16838, 23811),
    "Letter": (12240, 15840),
}

MARGIN_FIELDS = [
    ("margin_top_mm", "top", "上边距"),
    ("margin_bottom_mm", "bottom", "下边距"),
    ("margin_left_mm", "left", "左边距"),
    ("margin_right_mm", "right", "右边距"),
    ("header_mm", "header", "页眉距边界"),
    ("footer_mm", "footer", "页脚距边界"),
]

ALIGN_TO_JC = {"left": "left", "center": "center", "right": "right", "justify": "both"}
JC_TO_ALIGN = {
    "left": "left",
    "start": "left",
    "center": "center",
    "right": "right",
    "end": "right",
    "both": "justify",
    "distribute": "justify",
}

PPR_ORDER = (
    "pStyle",
    "keepNext",
    "keepLines",
    "pageBreakBefore",
    "framePr",
    "widowControl",
    "numPr",
    "suppressLineNumbers",
    "pBdr",
    "shd",
    "tabs",
    "suppressAutoHyphens",
    "kinsoku",
    "wordWrap",
    "overflowPunct",
    "topLinePunct",
    "autoSpaceDE",
    "autoSpaceDN",
    "bidi",
    "adjustRightInd",
    "snapToGrid",
    "spacing",
    "ind",
    "contextualSpacing",
    "mirrorIndents",
    "suppressOverlap",
    "jc",
    "textDirection",
    "textAlignment",
    "textboxTightWrap",
    "outlineLvl",
    "divId",
    "cnfStyle",
    "rPr",
    "sectPr",
    "pPrChange",
)

RPR_ORDER = (
    "rStyle",
    "rFonts",
    "b",
    "bCs",
    "i",
    "iCs",
    "caps",
    "smallCaps",
    "strike",
    "dstrike",
    "outline",
    "shadow",
    "emboss",
    "imprint",
    "noProof",
    "snapToGrid",
    "vanish",
    "webHidden",
    "color",
    "spacing",
    "w",
    "kern",
    "position",
    "sz",
    "szCs",
    "highlight",
    "u",
    "effect",
    "bdr",
    "shd",
    "fitText",
    "vertAlign",
    "rtl",
    "cs",
    "em",
    "lang",
    "eastAsianLayout",
    "specVanish",
    "oMath",
)

SECTPR_ORDER = (
    "headerReference",
    "footerReference",
    "footnotePr",
    "endnotePr",
    "type",
    "pgSz",
    "pgMar",
    "paperSrc",
    "pgBorders",
    "lnNumType",
    "pgNumType",
    "cols",
    "formProt",
    "vAlign",
    "noEndnote",
    "titlePg",
    "textDirection",
    "bidi",
    "rtlGutter",
    "docGrid",
    "printerSettings",
    "sectPrChange",
)

TBLPR_ORDER = (
    "tblStyle",
    "tblpPr",
    "tblOverlap",
    "bidiVisual",
    "tblStyleRowBandSize",
    "tblStyleColBandSize",
    "tblW",
    "jc",
    "tblCellSpacing",
    "tblInd",
    "tblBorders",
    "shd",
    "tblLayout",
    "tblCellMar",
    "tblLook",
    "tblCaption",
    "tblDescription",
    "tblPrChange",
)

TBLBORDERS_ORDER = ("top", "left", "bottom", "right", "insideH", "insideV")
TCBORDERS_ORDER = ("top", "left", "bottom", "right", "insideH", "insideV", "tl2br", "tr2bl")
TCPR_ORDER = (
    "cnfStyle",
    "tcW",
    "gridSpan",
    "hMerge",
    "vMerge",
    "tcBorders",
    "shd",
    "noWrap",
    "tcMar",
    "textDirection",
    "tcFitText",
    "vAlign",
    "hideMark",
    "headers",
    "cellIns",
    "cellDel",
    "cellMerge",
    "tcPrChange",
)
TRPR_ORDER = (
    "cnfStyle",
    "divId",
    "gridBefore",
    "gridAfter",
    "wBefore",
    "wAfter",
    "cantSplit",
    "trHeight",
    "tblHeader",
    "tblCellSpacing",
    "jc",
    "hidden",
    "ins",
    "del",
    "trPrChange",
)

PARA_DEFAULTS: dict[str, Any] = {
    "align": "left",
    "line_spacing": {"type": "single"},
    "first_line_chars": 0.0,
    "hanging_chars": 0.0,
    "left_chars": 0.0,
    "right_chars": 0.0,
    "num_id": None,
    "left_cm": 0.0,
    "hanging_cm": 0.0,
    "space_before_pt": 0.0,
    "space_after_pt": 0.0,
    "outline_level": 10,
}

_TEXT_RUN_CHILD_TAGS = {
    W + "t",
    W + "tab",
    W + "br",
    W + "cr",
    W + "noBreakHyphen",
}


class FileApplyError(ValueError):
    pass

def _norm_path(value: str | os.PathLike[str]) -> str:
    return os.path.normcase(os.path.abspath(os.path.expanduser(os.fspath(value))))


def _xml_bytes(root: etree._Element) -> bytes:
    return etree.tostring(root, xml_declaration=True, encoding="UTF-8", standalone=True)


def _local_name(element: etree._Element) -> str:
    if not isinstance(element.tag, str):
        return ""
    try:
        return etree.QName(element).localname
    except ValueError:
        return ""


def _insert_ordered(parent: etree._Element, child: etree._Element, order: tuple[str, ...]) -> None:
    rank = order.index(_local_name(child)) if _local_name(child) in order else len(order)
    position = len(parent)
    for index, existing in enumerate(parent):
        local = _local_name(existing)
        if local in order and order.index(local) > rank:
            position = index
            break
    parent.insert(position, child)


def _ensure_child(parent: etree._Element, local: str, order: tuple[str, ...] | None = None) -> etree._Element:
    for child in parent:
        if _local_name(child) == local:
            return child
    child = etree.Element(W + local)
    if order is None:
        parent.append(child)
    else:
        _insert_ordered(parent, child, order)
    return child


def _ensure_ppr(paragraph: etree._Element) -> etree._Element:
    ppr = paragraph.find(W + "pPr")
    if ppr is None:
        ppr = etree.Element(W + "pPr")
        paragraph.insert(0, ppr)
    return ppr


def _ensure_rpr(run: etree._Element) -> etree._Element:
    rpr = run.find(W + "rPr")
    if rpr is None:
        rpr = etree.Element(W + "rPr")
        run.insert(0, rpr)
    return rpr


def _ensure_tblpr(table: etree._Element) -> etree._Element:
    tblpr = table.find(W + "tblPr")
    if tblpr is None:
        tblpr = etree.Element(W + "tblPr")
        table.insert(0, tblpr)
    return tblpr


def _ensure_trpr(row: etree._Element) -> etree._Element:
    trpr = row.find(W + "trPr")
    if trpr is None:
        trpr = etree.Element(W + "trPr")
        row.insert(0, trpr)
    return trpr


def _ensure_tcpr(cell: etree._Element) -> etree._Element:
    tcpr = cell.find(W + "tcPr")
    if tcpr is None:
        tcpr = etree.Element(W + "tcPr")
        cell.insert(0, tcpr)
    return tcpr


def _wattr(local: str) -> str:
    return W + local


def _nearest_paragraph(element: etree._Element) -> etree._Element | None:
    for ancestor in element.iterancestors(W + "p"):
        return ancestor
    return None


def _cm_to_twips(value: float) -> int:
    return int(round(float(value) / 2.54 * 1440.0))

