from __future__ import annotations

import copy
import ctypes
import json
import os
import posixpath
import re
import uuid
import zipfile
from datetime import datetime
from pathlib import Path
from typing import Any, Iterable

from lxml import etree

from app.engine.para_state import ParagraphInfo
from app.engine.plan import FONT_KEYS, SCOPES, build_plan_items
from app.rules.citations import citation_spans
from app.rules.roles import (
    ReferenceSectionTracker,
    is_reference_title,
    match_reference_label_prefix,
)
from app.rules.spec import (
    ROLE_LABELS,
    installed_fonts_from_registry,
    load_preset,
    resolve_fonts,
    validate_preset,
)

W_NS = "http://schemas.openxmlformats.org/wordprocessingml/2006/main"
R_NS = "http://schemas.openxmlformats.org/officeDocument/2006/relationships"
REL_NS = "http://schemas.openxmlformats.org/package/2006/relationships"
CT_NS = "http://schemas.openxmlformats.org/package/2006/content-types"
XML_NS = "http://www.w3.org/XML/1998/namespace"
W = f"{{{W_NS}}}"
R = f"{{{R_NS}}}"

NS = {"w": W_NS, "r": R_NS}

OUTPUT_DIR_NAME = "_格式化"
REPORT_FILE_NAME = "检查报告.json"
WPS_PRIVATE_WARNING = "该文件含 WPS 私有扩展，已按标准 OOXML 处理"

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

_ROLE_STYLE_NAMES = {
    "title": ("标题", "Title"),
    "heading1": ("标题 1", "Heading 1"),
    "heading2": ("标题 2", "Heading 2"),
    "heading3": ("标题 3", "Heading 3"),
    "body": ("正文", "Normal"),
    "caption_figure": ("题注", "Caption"),
    "caption_table": ("题注", "Caption"),
}

_BUILTIN_STYLE_NAMES = {
    "正文",
    "normal",
    "标题",
    "title",
    "标题 1",
    "标题1",
    "heading 1",
    "heading1",
    "标题 2",
    "标题2",
    "heading 2",
    "heading2",
    "标题 3",
    "标题3",
    "heading 3",
    "heading3",
    "题注",
    "caption",
}

_WPS_NS_RE = re.compile(
    rb"""xmlns(?::[A-Za-z_][\w.-]*)?\s*=\s*["']([^"']*(?:wps|kingsoft)[^"']*)["']""",
    re.IGNORECASE,
)
_HF_PART_RE = re.compile(r"^word/(header|footer)(\d+)\.xml$", re.IGNORECASE)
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


def normalize_open_paths(open_paths: Iterable[Any] | None) -> set[str]:
    if open_paths is None:
        return set()
    result: set[str] = set()
    for item in open_paths:
        if isinstance(item, dict):
            for key in ("full_name", "path"):
                value = item.get(key)
                if isinstance(value, str) and value.strip():
                    result.add(_norm_path(value))
            raw_key = item.get("key")
            if isinstance(raw_key, str) and raw_key.startswith("["):
                try:
                    parsed = json.loads(raw_key)
                    if isinstance(parsed, list) and parsed and isinstance(parsed[0], str) and parsed[0].strip():
                        result.add(_norm_path(parsed[0]))
                except (TypeError, ValueError, json.JSONDecodeError):
                    pass
        elif isinstance(item, (str, os.PathLike)):
            value = os.fspath(item)
            if value.strip():
                result.add(_norm_path(value))
    return result


def is_file_in_use(path: str | os.PathLike[str], open_paths: Iterable[Any] | None) -> bool:
    return _norm_path(path) in normalize_open_paths(open_paths)


def collect_open_paths() -> tuple[set[str], list[str]]:
    try:
        from app.com.connect import com_apartment, list_open_docs

        with com_apartment():
            docs = list_open_docs()
        return normalize_open_paths(docs), []
    except Exception as exc:
        return set(), [f"读取已打开文档列表失败，占用检测仅使用文件锁探测：{exc}"]


def _probe_windows_locked(path: Path) -> bool:
    if os.name != "nt":
        return False
    from ctypes import wintypes

    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    create_file = kernel32.CreateFileW
    create_file.argtypes = [
        wintypes.LPCWSTR,
        wintypes.DWORD,
        wintypes.DWORD,
        wintypes.LPVOID,
        wintypes.DWORD,
        wintypes.DWORD,
        wintypes.HANDLE,
    ]
    create_file.restype = wintypes.HANDLE
    close_handle = kernel32.CloseHandle
    close_handle.argtypes = [wintypes.HANDLE]
    close_handle.restype = wintypes.BOOL

    generic_read = 0x80000000
    share_read_write = 0x00000001 | 0x00000002
    open_existing = 3
    file_attribute_normal = 0x00000080
    invalid_handle = wintypes.HANDLE(-1).value
    handle = create_file(
        str(path),
        generic_read,
        share_read_write,
        None,
        open_existing,
        file_attribute_normal,
        None,
    )
    if handle == invalid_handle:
        return ctypes.get_last_error() in (32, 33)
    close_handle(handle)
    return False


def _scan_docx_files(src_root: Path, out_root: Path) -> dict[str, Any]:
    ignored = {
        "temporary": 0,
        "doc": 0,
        "docm": 0,
        "other_non_docx": 0,
    }
    ignored_items: list[dict[str, str]] = []
    files: list[tuple[Path, Path]] = []
    excluded_out = _norm_path(out_root)
    for dirpath, dirnames, filenames in os.walk(src_root, topdown=True, followlinks=False):
        current = Path(dirpath)
        kept_dirs: list[str] = []
        for dirname in sorted(dirnames, key=str.casefold):
            candidate = current / dirname
            if dirname.casefold() == OUTPUT_DIR_NAME.casefold():
                continue
            if _norm_path(candidate) == excluded_out:
                continue
            kept_dirs.append(dirname)
        dirnames[:] = kept_dirs

        for filename in sorted(filenames, key=str.casefold):
            path = current / filename
            rel = path.relative_to(src_root)
            if filename.startswith("~$"):
                ignored["temporary"] += 1
                ignored_items.append({"file": str(rel), "reason": "~$ 临时文件"})
                continue
            suffix = path.suffix.casefold()
            if suffix == ".docx":
                files.append((path, rel))
            elif suffix == ".doc":
                ignored["doc"] += 1
                ignored_items.append({"file": str(rel), "reason": ".doc 旧格式不支持，仅处理 .docx"})
            elif suffix == ".docm":
                ignored["docm"] += 1
                ignored_items.append({"file": str(rel), "reason": ".docm 含宏，不处理"})
            else:
                ignored["other_non_docx"] += 1
    return {"files": files, "ignored": ignored, "ignored_items": ignored_items}


def _is_cancelled(cancel_event: Any) -> bool:
    if cancel_event is None:
        return False
    if isinstance(cancel_event, bool):
        return cancel_event
    is_set = getattr(cancel_event, "is_set", None)
    if callable(is_set):
        return bool(is_set())
    if callable(cancel_event):
        return bool(cancel_event())
    return bool(cancel_event)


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


def _normalize_builtin_style_name(name: str | None) -> str:
    raw = re.sub(r"\s+", " ", (name or "").strip())
    key = raw.casefold()
    compact = key.replace(" ", "")
    aliases = {
        "normal": "正文",
        "正文": "正文",
        "title": "标题",
        "标题": "标题",
        "caption": "题注",
        "题注": "题注",
        "heading1": "标题 1",
        "标题1": "标题 1",
        "标题 1": "标题 1",
        "heading2": "标题 2",
        "标题2": "标题 2",
        "标题 2": "标题 2",
        "heading3": "标题 3",
        "标题3": "标题 3",
        "标题 3": "标题 3",
    }
    return aliases.get(key) or aliases.get(compact) or raw


def _is_builtin_style_name(name: str | None) -> bool:
    key = re.sub(r"\s+", " ", (name or "").strip()).casefold()
    return key in _BUILTIN_STYLE_NAMES or key.replace(" ", "") in _BUILTIN_STYLE_NAMES


def _parse_rpr_element(rpr: etree._Element | None) -> dict[str, Any]:
    if rpr is None:
        return {}
    props: dict[str, Any] = {}
    rfonts = rpr.find(W + "rFonts")
    if rfonts is not None:
        east_asia = rfonts.get(W + "eastAsia")
        latin = rfonts.get(W + "ascii") or rfonts.get(W + "hAnsi")
        if east_asia:
            props["font_cn"] = east_asia
        if latin:
            props["font_en"] = latin
    size_el = rpr.find(W + "sz")
    if size_el is None:
        size_el = rpr.find(W + "szCs")
    if size_el is not None:
        try:
            size = float(size_el.get(W + "val") or 0) / 2.0
            if size > 0:
                props["size_pt"] = round(size, 2)
        except (TypeError, ValueError):
            pass
    bold_el = rpr.find(W + "b")
    if bold_el is not None:
        raw = (bold_el.get(W + "val") or "").strip().casefold()
        props["bold"] = raw not in ("0", "false", "off", "no")
    vert_align = rpr.find(W + "vertAlign")
    if vert_align is not None:
        raw_val = (vert_align.get(W + "val") or "").strip().casefold()
        if raw_val == "superscript":
            props["superscript"] = True
        elif raw_val == "baseline":
            props["superscript"] = False
    return props


def _parse_ppr_element(ppr: etree._Element | None, size_pt: float | None = None) -> dict[str, Any]:
    if ppr is None:
        return {}
    props: dict[str, Any] = {}
    font_size = float(size_pt) if size_pt and float(size_pt) > 0 else 12.0

    jc = ppr.find(W + "jc")
    if jc is not None:
        value = (jc.get(W + "val") or "").strip().casefold()
        if value in JC_TO_ALIGN:
            props["align"] = JC_TO_ALIGN[value]

    spacing = ppr.find(W + "spacing")
    if spacing is not None:
        line = spacing.get(W + "line")
        if line is not None:
            try:
                line_value = float(line)
                rule = (spacing.get(W + "lineRule") or "auto").strip().casefold()
                if rule in ("exact", "atleast") and line_value > 0:
                    props["line_spacing"] = {"type": "exact", "pt": round(line_value / 20.0, 2)}
                elif rule == "auto" and line_value > 0:
                    multiple = round(line_value / 240.0, 2)
                    props["line_spacing"] = (
                        {"type": "single"} if abs(multiple - 1.0) < 0.01 else {"type": "multiple", "value": multiple}
                    )
            except (TypeError, ValueError):
                pass
        for attr, key in (("before", "space_before_pt"), ("after", "space_after_pt")):
            raw = spacing.get(W + attr)
            if raw is not None:
                try:
                    props[key] = round(float(raw) / 20.0, 2)
                except (TypeError, ValueError):
                    pass
        for attr, key in (("beforeLines", "space_before_lines"), ("afterLines", "space_after_lines")):
            raw = spacing.get(W + attr)
            if raw is not None:
                try:
                    val_lines = round(float(raw) / 100.0, 2)
                    props[key] = val_lines
                    # OOXML 中 beforeLines/afterLines 优先级高于磅值，避免 before 回读干扰比对
                    pt_key = "space_before_pt" if attr == "beforeLines" else "space_after_pt"
                    props.pop(pt_key, None)
                except (TypeError, ValueError):
                    pass

    pbb = ppr.find(W + "pageBreakBefore")
    if pbb is not None:
        raw_val = (pbb.get(W + "val") or "1").strip().casefold()
        props["page_break_before"] = raw_val not in ("0", "false", "off", "no")

    num_pr = ppr.find(W + "numPr")
    if num_pr is not None:
        num_id_el = num_pr.find(W + "numId")
        if num_id_el is not None:
            try:
                props["num_id"] = int(num_id_el.get(W + "val") or "")
            except (TypeError, ValueError):
                pass

    ind = ppr.find(W + "ind")
    if ind is not None:
        def char_or_twips(char_attr: str, twips_attr: str) -> float | None:
            raw_char = ind.get(W + char_attr)
            if raw_char is not None:
                try:
                    return round(float(raw_char) / 100.0, 2)
                except (TypeError, ValueError):
                    pass
            raw_twips = ind.get(W + twips_attr)
            if raw_twips is not None:
                try:
                    return round(float(raw_twips) / 20.0 / font_size, 2)
                except (TypeError, ValueError):
                    pass
            return None

        first_line = char_or_twips("firstLineChars", "firstLine")
        if first_line is not None:
            props["first_line_chars"] = first_line
        hanging = char_or_twips("hangingChars", "hanging")
        if hanging is not None:
            props["hanging_chars"] = hanging
            if hanging > 0 and first_line is None:
                props["first_line_chars"] = -hanging
        left = char_or_twips("leftChars", "left")
        if left is not None:
            props["left_chars"] = left
        right = char_or_twips("rightChars", "right")
        if right is not None:
            props["right_chars"] = right
        for twips_attr, cm_key in (("left", "left_cm"), ("hanging", "hanging_cm")):
            raw_twips = ind.get(W + twips_attr)
            if raw_twips is not None:
                try:
                    props[cm_key] = round(float(raw_twips) / 1440.0 * 2.54, 2)
                except (TypeError, ValueError):
                    pass

    outline = ppr.find(W + "outlineLvl")
    if outline is not None:
        try:
            value = int(outline.get(W + "val") or "")
            if 0 <= value <= 8:
                props["outline_level"] = value + 1
            elif value == 9:
                props["outline_level"] = 10
        except (TypeError, ValueError):
            pass
    return props


def _parse_numbering_formats(root: etree._Element) -> dict[int, str]:
    abstract_texts: dict[int, str] = {}
    for abstract in root.findall(W + "abstractNum"):
        raw_id = abstract.get(W + "abstractNumId")
        try:
            abstract_id = int(raw_id or "")
        except (TypeError, ValueError):
            continue
        for lvl in abstract.findall(W + "lvl"):
            ilvl = (lvl.get(W + "ilvl") or "").strip()
            if ilvl and ilvl != "0":
                continue
            lvl_text = lvl.find(W + "lvlText")
            num_fmt = lvl.find(W + "numFmt")
            if (
                lvl_text is not None
                and num_fmt is not None
                and (num_fmt.get(W + "val") or "").strip().casefold() == "decimal"
            ):
                value = lvl_text.get(W + "val")
                if value is not None:
                    abstract_texts[abstract_id] = value
            break

    formats: dict[int, str] = {}
    for num in root.findall(W + "num"):
        raw_num_id = num.get(W + "numId")
        try:
            num_id = int(raw_num_id or "")
        except (TypeError, ValueError):
            continue
        if num_id == 0:
            continue
        abstract_ref = num.find(W + "abstractNumId")
        if abstract_ref is None:
            continue
        try:
            abstract_id = int(abstract_ref.get(W + "val") or "")
        except (TypeError, ValueError):
            continue
        if abstract_id in abstract_texts:
            formats[num_id] = abstract_texts[abstract_id]
    return formats


class StyleResolver:
    def __init__(self, styles_root: etree._Element | None) -> None:
        self.paragraph_styles: dict[str, dict[str, Any]] = {}
        self.character_styles: dict[str, dict[str, Any]] = {}
        self.default_paragraph = ""
        self._paragraph_cache: dict[str, tuple[dict[str, Any], dict[str, Any]]] = {}
        doc_rpr = None
        doc_ppr = None
        if styles_root is not None:
            defaults = styles_root.find(W + "docDefaults")
            if defaults is not None:
                rpr_default = defaults.find(W + "rPrDefault")
                if rpr_default is not None:
                    doc_rpr = rpr_default.find(W + "rPr")
                ppr_default = defaults.find(W + "pPrDefault")
                if ppr_default is not None:
                    doc_ppr = ppr_default.find(W + "pPr")
        self.default_font = _parse_rpr_element(doc_rpr)
        self.default_para = _parse_ppr_element(doc_ppr, self.default_font.get("size_pt"))

        if styles_root is None:
            return
        for style in styles_root.findall(W + "style"):
            style_id = style.get(W + "styleId") or ""
            if not style_id:
                continue
            style_type = style.get(W + "type") or "paragraph"
            name_el = style.find(W + "name")
            name = (name_el.get(W + "val") if name_el is not None else "") or ""
            based_on_el = style.find(W + "basedOn")
            based_on = (based_on_el.get(W + "val") if based_on_el is not None else "") or ""
            record = {
                "style_id": style_id,
                "type": style_type,
                "name": name,
                "based_on": based_on,
                "is_default": (style.get(W + "default") or "").casefold() in ("1", "true", "on"),
                "ppr": style.find(W + "pPr"),
                "rpr": style.find(W + "rPr"),
            }
            if style_type == "paragraph":
                self.paragraph_styles[style_id] = record
                if record["is_default"]:
                    self.default_paragraph = style_id
            elif style_type == "character":
                self.character_styles[style_id] = record

    @staticmethod
    def _chain(styles: dict[str, dict[str, Any]], style_id: str) -> list[dict[str, Any]]:
        chain: list[dict[str, Any]] = []
        seen: set[str] = set()
        current = style_id
        while current and current not in seen:
            seen.add(current)
            record = styles.get(current)
            if record is None:
                break
            chain.append(record)
            current = str(record.get("based_on") or "")
        return chain

    def style_name(self, style_id: str | None) -> str:
        sid = style_id or self.default_paragraph
        if not sid:
            return "正文" if not self.paragraph_styles else ""
        record = self.paragraph_styles.get(sid)
        if record is None:
            return _normalize_builtin_style_name(sid) or "正文"
        raw = str(record.get("name") or sid)
        return _normalize_builtin_style_name(raw) or _normalize_builtin_style_name(sid) or sid

    def resolve_paragraph(self, style_id: str | None) -> tuple[dict[str, Any], dict[str, Any]]:
        sid = style_id or self.default_paragraph
        cache_key = sid or ""
        if cache_key in self._paragraph_cache:
            cached_font, cached_para = self._paragraph_cache[cache_key]
            return copy.deepcopy(cached_font), copy.deepcopy(cached_para)
        font = copy.deepcopy(self.default_font)
        para = copy.deepcopy(self.default_para)
        for record in reversed(self._chain(self.paragraph_styles, sid)):
            font.update(_parse_rpr_element(record.get("rpr")))
            para.update(_parse_ppr_element(record.get("ppr"), font.get("size_pt")))
        self._paragraph_cache[cache_key] = (copy.deepcopy(font), copy.deepcopy(para))
        return font, para

    def resolve_character(self, style_id: str | None, base_font: dict[str, Any]) -> dict[str, Any]:
        font = copy.deepcopy(base_font)
        if not style_id:
            return font
        for record in reversed(self._chain(self.character_styles, style_id)):
            font.update(_parse_rpr_element(record.get("rpr")))
        return font

    def find_paragraph_style_id(self, role: str, desired_name: str | None = None) -> str | None:
        desired = (desired_name or "").strip()
        if desired and not _is_builtin_style_name(desired):
            found = self._find_by_name(desired)
            if found:
                return found
        candidates = list(_ROLE_STYLE_NAMES.get(role, ()))
        if desired:
            candidates.append(desired)
        for candidate in candidates:
            found = self._find_by_name(candidate)
            if found:
                return found
        return None

    def _find_by_name(self, candidate: str) -> str | None:
        cand_key = candidate.strip().casefold()
        cand_norm = _normalize_builtin_style_name(candidate).casefold()
        for style_id, record in self.paragraph_styles.items():
            raw_name = str(record.get("name") or "").strip()
            if raw_name.casefold() == cand_key:
                return style_id
            if _normalize_builtin_style_name(raw_name).casefold() == cand_norm:
                return style_id
            if style_id.casefold() == cand_key or _normalize_builtin_style_name(style_id).casefold() == cand_norm:
                return style_id
        return None


def _nearest_paragraph(element: etree._Element) -> etree._Element | None:
    for ancestor in element.iterancestors(W + "p"):
        return ancestor
    return None


def _paragraph_runs(paragraph: etree._Element) -> list[etree._Element]:
    runs: list[etree._Element] = []
    for run in paragraph.iter(W + "r"):
        if _nearest_paragraph(run) is paragraph:
            runs.append(run)
    return runs


def _run_text(run: etree._Element) -> str:
    parts: list[str] = []
    for child in run:
        if not isinstance(child.tag, str):
            continue
        if child.tag == W + "t":
            parts.append(child.text or "")
        elif child.tag == W + "tab":
            parts.append("\t")
        elif child.tag in (W + "br", W + "cr"):
            parts.append("\n")
        elif child.tag == W + "noBreakHyphen":
            parts.append("-")
    return "".join(parts)


def _paragraph_text(paragraph: etree._Element) -> str:
    parts: list[str] = []
    for run in _paragraph_runs(paragraph):
        parts.append(_run_text(run))
    return "".join(parts).rstrip("\r\x07\x0b\x0c")


def _values_uniform(values: list[Any]) -> tuple[bool, Any]:
    if not values:
        return True, None
    first = values[0]
    for value in values[1:]:
        if isinstance(first, (int, float)) and not isinstance(first, bool) and isinstance(value, (int, float)) and not isinstance(value, bool):
            if abs(float(first) - float(value)) > 0.01:
                return False, None
        elif first != value:
            return False, None
    return True, first


def _read_paragraph_info(
    paragraph: etree._Element,
    para_index: int,
    in_table: bool,
    resolver: StyleResolver,
    numbering: dict[int, str] | None = None,
) -> dict[str, Any]:
    ppr = paragraph.find(W + "pPr")
    style_el = ppr.find(W + "pStyle") if ppr is not None else None
    style_id = (style_el.get(W + "val") if style_el is not None else "") or ""
    style_name = resolver.style_name(style_id)
    base_font, base_para = resolver.resolve_paragraph(style_id)
    base_font.setdefault("bold", False)

    text_runs = [run for run in _paragraph_runs(paragraph) if _run_text(run)]
    run_fonts: list[dict[str, Any]] = []
    for run in text_runs:
        font = copy.deepcopy(base_font)
        rpr = run.find(W + "rPr")
        if rpr is not None:
            rstyle_el = rpr.find(W + "rStyle")
            if rstyle_el is not None:
                font = resolver.resolve_character(rstyle_el.get(W + "val"), font)
            font.update(_parse_rpr_element(rpr))
        font.setdefault("bold", False)
        run_fonts.append(font)

    if not run_fonts:
        font = copy.deepcopy(base_font)
        if ppr is not None:
            font.update(_parse_rpr_element(ppr.find(W + "rPr")))
        font.setdefault("bold", False)
        run_fonts.append(font)

    size_values = [font.get("size_pt") for font in run_fonts if font.get("size_pt") is not None]
    size_hint = size_values[0] if size_values else (base_font.get("size_pt") or 12.0)
    direct_para = _parse_ppr_element(ppr, size_hint)
    para_state = copy.deepcopy(PARA_DEFAULTS)
    para_state.update(base_para)
    para_state.update(direct_para)

    current: dict[str, Any] = dict(para_state)
    for key in FONT_KEYS:
        if key == "bold":
            values = [bool(font.get("bold", False)) for font in run_fonts]
        else:
            values = [font.get(key) for font in run_fonts]
        uniform, value = _values_uniform(values)
        current[key] = value if uniform else None
    current.setdefault("bold", False)
    num_id = current.get("num_id")
    if num_id is not None:
        try:
            num_id = int(num_id)
        except (TypeError, ValueError):
            num_id = None
    if num_id is not None and num_id != 0:
        formats = numbering or {}
        current["auto_number"] = formats.get(num_id, f"numId={num_id}")

    paragraph_text = _paragraph_text(paragraph)
    spans = citation_spans(paragraph_text)
    if spans:
        run_positions: list[tuple[int, int, dict[str, Any]]] = []
        position = 0
        for run, font in zip(text_runs, run_fonts):
            run_text = _run_text(run)
            run_positions.append((position, position + len(run_text), font))
            position += len(run_text)
        all_superscript = True
        for start, end in spans:
            for char_index in range(start, end):
                font = next(
                    (
                        run_font
                        for run_start, run_end, run_font in run_positions
                        if run_start <= char_index < run_end
                    ),
                    None,
                )
                if font is None or not bool(font.get("superscript", False)):
                    all_superscript = False
                    break
            if not all_superscript:
                break
        current["citation_superscript"] = all_superscript

    out = {
        "para_index": para_index,
        "text": paragraph_text,
        "style_name": style_name,
        "in_table": in_table,
        "current": current,
    }
    # 计算首段标签字符（如「关键词：」）实际生效字号/加粗，用于局部混排幂等判断
    raw_txt = _paragraph_text(paragraph).lstrip()
    m = re.match(r"(关键词|关键字|Keywords?|KEYWORDS?\s*)\s*[:：]?", raw_txt)
    if m:
        label_len = len(m.group(0))
        pos = 0
        first_sizes: list[float] = []
        first_bolds: list[bool] = []
        for r in _paragraph_runs(paragraph):
            t_r = _run_text(r)
            if not t_r:
                continue
            if pos >= label_len:
                break
            rpr = r.find(W + "rPr")
            rp = _parse_rpr_element(rpr) if rpr is not None else {}
            sz = rp.get("size_pt") or base_font.get("size_pt") or font.get("size_pt")
            b = rp.get("bold")
            if b is None:
                b = base_font.get("bold", False)
            if sz:
                first_sizes.append(float(sz))
            first_bolds.append(bool(b))
            pos += len(t_r)
        if first_sizes:
            out["keyword_label_info"] = {"size_pt": sum(first_sizes) / len(first_sizes), "bold": all(first_bolds), "label_chars": label_len}
    return out


def _collect_document_blocks(
    container: etree._Element,
    in_table: bool,
    paragraphs: list[tuple[etree._Element, bool]],
    tables: list[etree._Element],
) -> None:
    for child in container:
        if not isinstance(child.tag, str):
            continue
        if child.tag == W + "p":
            paragraphs.append((child, in_table))
        elif child.tag == W + "tbl":
            tables.append(child)
            for row in child.findall(W + "tr"):
                for cell in row.findall(W + "tc"):
                    _collect_document_blocks(cell, True, paragraphs, tables)
        elif child.tag == W + "sdt":
            content = child.find(W + "sdtContent")
            if content is not None:
                _collect_document_blocks(content, in_table, paragraphs, tables)
        elif child.tag in (W + "customXml", W + "smartTag", W + "ins", W + "moveTo", W + "sdtContent"):
            _collect_document_blocks(child, in_table, paragraphs, tables)


class OoxmlParagraphStateReader:
    """OOXML 段落状态 adapter（读数口径见 app.engine.para_state）。"""

    def __init__(
        self,
        document_root: etree._Element,
        resolver: StyleResolver,
        numbering: dict[int, str] | None = None,
    ) -> None:
        self._document_root = document_root
        self._resolver = resolver
        self._numbering = numbering

    def read_with_blocks(
        self,
    ) -> tuple[list[ParagraphInfo], list[etree._Element], list[etree._Element]]:
        body = self._document_root.find(W + "body")
        if body is None:
            raise FileApplyError("word/document.xml 缺少 w:body")
        paragraph_pairs: list[tuple[etree._Element, bool]] = []
        tables: list[etree._Element] = []
        _collect_document_blocks(body, False, paragraph_pairs, tables)
        infos = [
            _read_paragraph_info(paragraph, index, in_table, self._resolver, numbering=self._numbering)
            for index, (paragraph, in_table) in enumerate(paragraph_pairs, start=1)
        ]
        paragraphs = [paragraph for paragraph, _ in paragraph_pairs]
        return infos, paragraphs, tables

    def read(self) -> list[ParagraphInfo]:
        infos, _, _ = self.read_with_blocks()
        return infos


def _analyze_document(
    document_root: etree._Element,
    resolver: StyleResolver,
    numbering: dict[int, str] | None = None,
) -> tuple[list[dict[str, Any]], list[etree._Element], list[etree._Element]]:
    return OoxmlParagraphStateReader(document_root, resolver, numbering).read_with_blocks()


def _reference_item_overrides(
    infos: list[dict[str, Any]],
    preset: dict[str, Any],
) -> dict[int, str]:
    role_spec = (preset.get("roles") or {}).get("reference_item") or {}
    numbering = role_spec.get("numbering") if isinstance(role_spec, dict) else None
    if not isinstance(numbering, dict):
        return {}
    level_text = str(numbering.get("format") or "")
    if not level_text:
        return {}

    overrides: dict[int, str] = {}
    reference_tracker = ReferenceSectionTracker(ignore_in_table=True)
    for info in infos:
        if info.get("in_table"):
            continue
        raw = str(info.get("text") or "")
        text = raw.strip()
        current = info.get("current") or {}
        if is_reference_title(raw):
            reference_tracker.feed(raw)
            continue
        in_references, _ = reference_tracker.feed(
            raw,
            style_name=str(info.get("style_name") or ""),
            outline_level=current.get("outline_level"),
        )
        if not in_references or not text:
            continue
        if current.get("auto_number") == level_text:
            try:
                overrides[int(info["para_index"])] = "reference_item"
            except (KeyError, TypeError, ValueError):
                continue
    return overrides


def _apply_font_to_rpr(rpr: etree._Element, target: dict[str, Any]) -> None:
    if "font_cn" in target or "font_en" in target:
        rfonts = _ensure_child(rpr, "rFonts", RPR_ORDER)
        if "font_cn" in target and target["font_cn"]:
            rfonts.set(W + "eastAsia", str(target["font_cn"]))
            rfonts.attrib.pop(W + "eastAsiaTheme", None)
        if "font_en" in target and target["font_en"]:
            value = str(target["font_en"])
            rfonts.set(W + "ascii", value)
            rfonts.set(W + "hAnsi", value)
            rfonts.attrib.pop(W + "asciiTheme", None)
            rfonts.attrib.pop(W + "hAnsiTheme", None)
    if "size_pt" in target and target["size_pt"] is not None:
        half_points = str(max(1, int(round(float(target["size_pt"]) * 2.0))))
        sz = _ensure_child(rpr, "sz", RPR_ORDER)
        sz.set(W + "val", half_points)
        szcs = _ensure_child(rpr, "szCs", RPR_ORDER)
        szcs.set(W + "val", half_points)
    if "bold" in target:
        bold = _ensure_child(rpr, "b", RPR_ORDER)
        bold.set(W + "val", "1" if target["bold"] else "0")


def _apply_run_font(run: etree._Element, target: dict[str, Any]) -> None:
    if not any(key in target for key in FONT_KEYS):
        return
    _apply_font_to_rpr(_ensure_rpr(run), target)


def _set_spacing(spacing: etree._Element, key: str, value: float) -> None:
    spacing.set(W + key, str(int(round(float(value) * 20.0))))


def _cm_to_twips(value: float) -> int:
    return int(round(float(value) / 2.54 * 1440.0))


def _apply_ppr_target(ppr: etree._Element, target: dict[str, Any], font_size: float) -> None:
    size = float(font_size) if font_size and float(font_size) > 0 else 12.0
    if "align" in target and target["align"] in ALIGN_TO_JC:
        jc = _ensure_child(ppr, "jc", PPR_ORDER)
        jc.set(W + "val", ALIGN_TO_JC[str(target["align"])])

    if "line_spacing" in target:
        spacing = _ensure_child(ppr, "spacing", PPR_ORDER)
        line_spacing = target.get("line_spacing") or {}
        spacing_type = line_spacing.get("type")
        if spacing_type == "exact":
            spacing.set(W + "line", str(int(round(float(line_spacing.get("pt", 0)) * 20.0))))
            spacing.set(W + "lineRule", "exact")
        elif spacing_type == "multiple":
            spacing.set(W + "line", str(int(round(float(line_spacing.get("value", 1)) * 240.0))))
            spacing.set(W + "lineRule", "auto")
        elif spacing_type == "single":
            spacing.set(W + "line", "240")
            spacing.set(W + "lineRule", "auto")

    if "space_before_pt" in target or "space_after_pt" in target:
        spacing = _ensure_child(ppr, "spacing", PPR_ORDER)
        if "space_before_pt" in target:
            _set_spacing(spacing, "before", float(target["space_before_pt"]))
            if "space_before_lines" not in target:
                spacing.attrib.pop(W + "beforeLines", None)
            spacing.attrib.pop(W + "beforeAutospacing", None)
        if "space_after_pt" in target:
            _set_spacing(spacing, "after", float(target["space_after_pt"]))
            if "space_after_lines" not in target:
                spacing.attrib.pop(W + "afterLines", None)
            spacing.attrib.pop(W + "afterAutospacing", None)

    for line_key, line_attr, pt_attr in (
        ("space_before_lines", "beforeLines", "before"),
        ("space_after_lines", "afterLines", "after"),
    ):
        if line_key in target:
            spacing = _ensure_child(ppr, "spacing", PPR_ORDER)
            lv = float(target[line_key])
            spacing.set(W + line_attr, str(int(round(lv * 100.0))))
            spacing.set(W + pt_attr, str(int(round(lv * 12.0 * 20.0))))
            spacing.attrib.pop(W + ("beforeAutospacing" if line_key == "space_before_lines" else "afterAutospacing"), None)

    if "page_break_before" in target:
        pbb = _ensure_child(ppr, "pageBreakBefore", PPR_ORDER)
        pbb.set(W + "val", "1" if target["page_break_before"] else "0")

    if any(
        key in target
        for key in ("first_line_chars", "hanging_chars", "left_chars", "right_chars", "left_cm", "hanging_cm")
    ):
        ind = _ensure_child(ppr, "ind", PPR_ORDER)
        first = target.get("first_line_chars")
        hanging = target.get("hanging_chars")
        if first is not None and not (hanging is not None and float(hanging) > 0):
            first_value = float(first)
            ind.set(W + "firstLineChars", str(int(round(first_value * 100.0))))
            ind.set(W + "firstLine", str(int(round(first_value * size * 20.0))))
            ind.attrib.pop(W + "hanging", None)
            ind.attrib.pop(W + "hangingChars", None)
        elif hanging is not None:
            hanging_value = float(hanging)
            ind.set(W + "hangingChars", str(int(round(hanging_value * 100.0))))
            ind.set(W + "hanging", str(int(round(hanging_value * size * 20.0))))
            ind.attrib.pop(W + "firstLine", None)
            ind.attrib.pop(W + "firstLineChars", None)
        for key, char_attr, twips_attr in (
            ("left_chars", "leftChars", "left"),
            ("right_chars", "rightChars", "right"),
        ):
            if key in target:
                value = float(target[key])
                ind.set(W + char_attr, str(int(round(value * 100.0))))
                ind.set(W + twips_attr, str(int(round(value * size * 20.0))))
        if "left_cm" in target:
            ind.set(W + "left", str(_cm_to_twips(target["left_cm"])))
            ind.set(W + "leftChars", "0")
        if "hanging_cm" in target:
            ind.set(W + "hanging", str(_cm_to_twips(target["hanging_cm"])))
            ind.set(W + "firstLineChars", "0")
            ind.attrib.pop(W + "firstLine", None)
            ind.attrib.pop(W + "hangingChars", None)

    if "outline_level" in target:
        outline = _ensure_child(ppr, "outlineLvl", PPR_ORDER)
        level = max(0, min(9, int(target["outline_level"]) - 1))
        outline.set(W + "val", str(level))


def _apply_paragraph_target(
    paragraph: etree._Element,
    target: dict[str, Any],
    style_id: str | None,
    font_size: float,
    num_id: int | None = None,
) -> bool:
    ppr = _ensure_ppr(paragraph)
    numbering_ok = True
    if style_id:
        pstyle = _ensure_child(ppr, "pStyle", PPR_ORDER)
        pstyle.set(W + "val", style_id)
    if any(key in target for key in FONT_KEYS):
        for run in _paragraph_runs(paragraph):
            _apply_run_font(run, target)
        if target.get("font_cn") or target.get("font_en") or "size_pt" in target or "bold" in target:
            _apply_font_to_rpr(_ensure_child(ppr, "rPr", PPR_ORDER), target)
    if any(key in target for key in ("align", "line_spacing", "space_before_pt", "space_after_pt", "space_before_lines", "space_after_lines", "page_break_before", "first_line_chars", "hanging_chars", "left_chars", "right_chars", "left_cm", "hanging_cm", "outline_level")):
        _apply_ppr_target(ppr, target, font_size)
    if target.get("auto_number"):
        if num_id is None:
            numbering_ok = False
        else:
            num_pr = _ensure_child(ppr, "numPr", PPR_ORDER)
            ilvl = _ensure_child(num_pr, "ilvl")
            ilvl.set(W + "val", "0")
            num_id_el = _ensure_child(num_pr, "numId")
            num_id_el.set(W + "val", str(int(num_id)))
    return numbering_ok


def _apply_keyword_runs(paragraph: etree._Element, spans: dict[str, Any], label_chars: int) -> None:
    label_spec = spans.get("label") or {}
    body_spec = spans.get("body") or {}
    pos = 0
    for run in _paragraph_runs(paragraph):
        txt = _run_text(run)
        if not txt:
            continue
        # 若 run 跨界且纯文本 run，直接按字符切分为 label/body 两个 run 保证混排准确
        r_start, r_end = pos, pos + len(txt)
        pos = r_end
        if label_chars <= r_start:
            _apply_run_font(run, body_spec)
        elif r_end <= label_chars:
            _apply_run_font(run, label_spec)
        elif run.find(W + "drawing") is None and run.find(W + "pict") is None:
            before = txt[: label_chars - r_start]
            after = txt[label_chars - r_start :]
            parent = run.getparent()
            if parent is not None:
                idx = parent.index(run)
                import copy as _copy
                r1 = _copy.deepcopy(run)
                for t_el in r1.findall(W + "t"):
                    r1.remove(t_el)
                t1 = etree.SubElement(r1, W + "t")
                t1.text = before
                r2 = _copy.deepcopy(run)
                for t_el in r2.findall(W + "t"):
                    r2.remove(t_el)
                t2 = etree.SubElement(r2, W + "t")
                t2.text = after
                parent.remove(run)
                parent.insert(idx, r1)
                parent.insert(idx + 1, r2)
                _apply_run_font(r1, label_spec)
                _apply_run_font(r2, body_spec)


def _text_child_length(child: etree._Element) -> int:
    if child.tag == W + "t":
        return len(child.text or "")
    if child.tag in _TEXT_RUN_CHILD_TAGS:
        return 1
    return 0


def _run_is_plain_text(run: etree._Element) -> bool:
    for child in run:
        if not isinstance(child.tag, str):
            continue
        if child.tag == W + "rPr":
            continue
        if child.tag not in _TEXT_RUN_CHILD_TAGS:
            return False
    return True


def _clone_run_shell(run: etree._Element) -> etree._Element:
    cloned = etree.Element(W + "r")
    for key, value in run.attrib.items():
        cloned.set(key, value)
    rpr = run.find(W + "rPr")
    if rpr is not None:
        cloned.append(copy.deepcopy(rpr))
    return cloned


def _set_run_superscript(run: etree._Element) -> None:
    rpr = _ensure_rpr(run)
    vert_align = _ensure_child(rpr, "vertAlign", RPR_ORDER)
    vert_align.set(W + "val", "superscript")


def _split_run_for_superscript(
    run: etree._Element,
    local_start: int,
    local_end: int,
) -> bool:
    run_text = _run_text(run)
    if local_start <= 0 and local_end >= len(run_text):
        _set_run_superscript(run)
        return True
    if not _run_is_plain_text(run):
        return False
    parent = run.getparent()
    if parent is None:
        return False
    try:
        run_index = parent.index(run)
    except ValueError:
        return False

    segments = (
        (0, local_start, False),
        (local_start, local_end, True),
        (local_end, len(run_text), False),
    )
    new_runs: list[etree._Element] = []
    for seg_start, seg_end, superscript in segments:
        if seg_start >= seg_end:
            continue
        shell = _clone_run_shell(run)
        offset = 0
        for child in run:
            if not isinstance(child.tag, str):
                continue
            child_len = _text_child_length(child)
            if child_len <= 0:
                continue
            overlap_start = max(seg_start, offset)
            overlap_end = min(seg_end, offset + child_len)
            if overlap_start < overlap_end:
                if child.tag == W + "t":
                    text = (child.text or "")[overlap_start - offset : overlap_end - offset]
                    text_el = etree.SubElement(shell, W + "t")
                    text_el.attrib.update(child.attrib)
                    text_el.text = text
                else:
                    shell.append(copy.deepcopy(child))
            offset += child_len
        if superscript:
            _set_run_superscript(shell)
        new_runs.append(shell)

    parent.remove(run)
    for offset, new_run in enumerate(new_runs):
        parent.insert(run_index + offset, new_run)
    return True


def _apply_citation_superscript(paragraph: etree._Element) -> bool:
    spans = citation_spans(_paragraph_text(paragraph))
    if not spans:
        return False
    changed = False
    for start, end in reversed(spans):
        position = 0
        targets: list[tuple[etree._Element, int, int]] = []
        for run in _paragraph_runs(paragraph):
            text = _run_text(run)
            if text:
                targets.append((run, position, position + len(text)))
                position += len(text)
        for run, run_start, run_end in targets:
            if run_end <= start or run_start >= end:
                continue
            local_start = max(start, run_start) - run_start
            local_end = min(end, run_end) - run_start
            if _split_run_for_superscript(run, local_start, local_end):
                changed = True
    return changed


def _strip_reference_prefix(paragraph: etree._Element, *, allow_numeric: bool = True) -> bool:
    text = _paragraph_text(paragraph)
    prefix = match_reference_label_prefix(text, allow_numeric=allow_numeric)
    if prefix is None:
        return False
    remaining = len(prefix)
    for run in _paragraph_runs(paragraph):
        if remaining <= 0:
            break
        for child in list(run):
            if not isinstance(child.tag, str):
                continue
            child_len = _text_child_length(child)
            if child_len <= 0:
                continue
            if remaining >= child_len:
                run.remove(child)
                remaining -= child_len
                if remaining == 0:
                    break
                continue
            if child.tag == W + "t":
                child.text = (child.text or "")[remaining:]
                if not child.text:
                    run.remove(child)
            remaining = 0
            break
    return True


def _border_value_absent(border: etree._Element | None) -> bool:
    if border is None:
        return True
    return (border.get(W + "val") or "").strip().casefold() in ("nil", "none", "0", "false", "off")


def _border_matches(border: etree._Element | None, pt: float) -> bool:
    if border is None:
        return False
    if (border.get(W + "val") or "").strip().casefold() != "single":
        return False
    try:
        return int(round(float(pt) * 8.0)) == int(border.get(W + "sz") or -1)
    except (TypeError, ValueError):
        return False


def _table_border_widths(spec: dict[str, Any]) -> tuple[float, float, float]:
    top = float(spec.get("top_pt", spec.get("bottom_pt", 0.5)))
    bottom = float(spec.get("bottom_pt", top))
    line = float(spec.get("header_line_pt", top))
    return top, bottom, line


def _direct_rows(table: etree._Element) -> list[etree._Element]:
    return [child for child in table if child.tag == W + "tr"]


def _direct_cells(row: etree._Element) -> list[etree._Element]:
    return [child for child in row if child.tag == W + "tc"]


def _get_border(parent: etree._Element | None, side: str) -> etree._Element | None:
    if parent is None:
        return None
    for child in parent:
        if _local_name(child) == side:
            return child
    return None


def _table_issues(table: etree._Element, spec: dict[str, Any]) -> list[str]:
    if not spec:
        return []
    issues: list[str] = []
    tblpr = table.find(W + "tblPr")
    style = spec.get("style", "none")
    top_pt, bottom_pt, line_pt = _table_border_widths(spec)

    if style in ("three_line", "grid"):
        borders = _get_border(tblpr, "tblBorders")
        if borders is None:
            issues.append("框线未设置")
        elif style == "three_line":
            if not _border_matches(_get_border(borders, "top"), top_pt):
                issues.append("顶线宽度或线型不符合三线表")
            if not _border_matches(_get_border(borders, "bottom"), bottom_pt):
                issues.append("底线宽度或线型不符合三线表")
            for side in ("left", "right", "insideH", "insideV"):
                if not _border_value_absent(_get_border(borders, side)):
                    issues.append(f"未清除 {side} 框线")
            rows = _direct_rows(table)
            header_rows = max(1, int(spec.get("header_rows", 1)))
            if len(rows) > header_rows:
                boundary_row = rows[min(header_rows, len(rows)) - 1]
                for cell in _direct_cells(boundary_row):
                    tcpr = cell.find(W + "tcPr")
                    tcborders = _get_border(tcpr, "tcBorders")
                    if not _border_matches(_get_border(tcborders, "bottom"), line_pt):
                        issues.append("表头下框线缺失或宽度不符")
                        break
        else:
            for side, expected, label in (
                ("top", top_pt, "上框线"),
                ("left", line_pt, "左框线"),
                ("bottom", bottom_pt, "下框线"),
                ("right", line_pt, "右框线"),
                ("insideH", line_pt, "内部横线"),
                ("insideV", line_pt, "内部竖线"),
            ):
                if not _border_matches(_get_border(borders, side), expected):
                    issues.append(f"{label}缺失或宽度不符")

    rows = _direct_rows(table)
    if spec.get("row_height_min_mm"):
        expected_twips = int(round(float(spec["row_height_min_mm"]) * 1440.0 / 25.4))
        for row in rows:
            trpr = row.find(W + "trPr")
            trh = trpr.find(W + "trHeight") if trpr is not None else None
            val = trh.get(W + "val") if trh is not None else None
            rule = trh.get(W + "hRule") if trh is not None else None
            try:
                if val is None or abs(int(val) - expected_twips) > 8 or rule not in ("atLeast", None):
                    issues.append("表格行高未设为最小值")
                    break
            except (TypeError, ValueError):
                issues.append("表格行高未设为最小值")
                break
    if "repeat_header" in spec:
        header_rows = max(1, int(spec.get("header_rows", 1)))
        repeat = bool(spec.get("repeat_header"))
        for index, row in enumerate(rows):
            trpr = row.find(W + "trPr")
            has_header = trpr is not None and _get_border(trpr, "tblHeader") is not None
            expected = repeat and index < header_rows
            if has_header != expected:
                issues.append("表头重复设置不符")
                break

    if "align" in spec:
        expected_align = str(spec.get("align") or "left")
        expected_jc = {"center": "center", "right": "right"}.get(expected_align, "left")
        jc = _get_border(tblpr, "jc")
        actual_jc = (jc.get(W + "val") if jc is not None else "left") or "left"
        actual_jc = {"start": "left", "end": "right"}.get(actual_jc.casefold(), actual_jc.casefold())
        if actual_jc != expected_jc:
            issues.append("表格对齐不符")

    vertical = spec.get("cell_vertical_align")
    if vertical in ("center", "top", "bottom"):
        for row in rows:
            for cell in _direct_cells(row):
                tcpr = cell.find(W + "tcPr")
                valign = _get_border(tcpr, "vAlign")
                actual = (valign.get(W + "val") if valign is not None else "top") or "top"
                if actual.casefold() != vertical:
                    issues.append("单元格垂直对齐不符")
                    break
            else:
                continue
            break
    return issues


def _set_border_element(parent: etree._Element, side: str, val: str, pt: float | None, order: tuple[str, ...]) -> None:
    border = _ensure_child(parent, side, order)
    border.attrib.clear()
    border.set(W + "val", val)
    if val != "nil" and pt is not None:
        border.set(W + "sz", str(max(2, int(round(float(pt) * 8.0)))))
        border.set(W + "space", "0")
        border.set(W + "color", "000000")


def _clear_cell_borders(table: etree._Element) -> None:
    for row in _direct_rows(table):
        for cell in _direct_cells(row):
            tcpr = cell.find(W + "tcPr")
            if tcpr is None:
                continue
            existing = _get_border(tcpr, "tcBorders")
            if existing is not None:
                tcpr.remove(existing)


def _set_cell_bottom_border(cell: etree._Element, pt: float) -> None:
    tcpr = _ensure_tcpr(cell)
    borders = _ensure_child(tcpr, "tcBorders", TCPR_ORDER)
    _set_border_element(borders, "bottom", "single", pt, TCBORDERS_ORDER)


def _apply_table_format(table: etree._Element, spec: dict[str, Any]) -> bool:
    if not spec:
        return False
    changed = False
    tblpr = _ensure_tblpr(table)
    rows = _direct_rows(table)
    style = spec.get("style", "none")
    top_pt, bottom_pt, line_pt = _table_border_widths(spec)

    if style in ("three_line", "grid"):
        _clear_cell_borders(table)
        borders = _ensure_child(tblpr, "tblBorders", TBLPR_ORDER)
        if style == "three_line":
            _set_border_element(borders, "top", "single", top_pt, TBLBORDERS_ORDER)
            _set_border_element(borders, "left", "nil", None, TBLBORDERS_ORDER)
            _set_border_element(borders, "bottom", "single", bottom_pt, TBLBORDERS_ORDER)
            _set_border_element(borders, "right", "nil", None, TBLBORDERS_ORDER)
            _set_border_element(borders, "insideH", "nil", None, TBLBORDERS_ORDER)
            _set_border_element(borders, "insideV", "nil", None, TBLBORDERS_ORDER)
            header_rows = max(1, int(spec.get("header_rows", 1)))
            if len(rows) > header_rows:
                boundary_row = rows[min(header_rows, len(rows)) - 1]
                for cell in _direct_cells(boundary_row):
                    _set_cell_bottom_border(cell, line_pt)
        else:
            _set_border_element(borders, "top", "single", top_pt, TBLBORDERS_ORDER)
            _set_border_element(borders, "left", "single", line_pt, TBLBORDERS_ORDER)
            _set_border_element(borders, "bottom", "single", bottom_pt, TBLBORDERS_ORDER)
            _set_border_element(borders, "right", "single", line_pt, TBLBORDERS_ORDER)
            _set_border_element(borders, "insideH", "single", line_pt, TBLBORDERS_ORDER)
            _set_border_element(borders, "insideV", "single", line_pt, TBLBORDERS_ORDER)
        changed = True

    if "repeat_header" in spec:
        header_rows = max(1, int(spec.get("header_rows", 1)))
        repeat = bool(spec.get("repeat_header"))
        for index, row in enumerate(rows):
            trpr = row.find(W + "trPr")
            if repeat and index < header_rows:
                trpr = _ensure_trpr(row)
                header = _ensure_child(trpr, "tblHeader", TRPR_ORDER)
                header.set(W + "val", "1")
                changed = True
            elif trpr is not None:
                existing = _get_border(trpr, "tblHeader")
                if existing is not None:
                    trpr.remove(existing)
                    changed = True

    if "align" in spec:
        jc = _ensure_child(tblpr, "jc", TBLPR_ORDER)
        jc.set(W + "val", {"center": "center", "right": "right"}.get(str(spec["align"]), "left"))
        changed = True

    if spec.get("width") == "window":
        tblw = _ensure_child(tblpr, "tblW", TBLPR_ORDER)
        tblw.set(W + "type", "pct")
        tblw.set(W + "w", "5000")
        changed = True

    vertical = spec.get("cell_vertical_align")
    if vertical in ("center", "top", "bottom"):
        for row in rows:
            for cell in _direct_cells(row):
                tcpr = _ensure_tcpr(cell)
                valign = _ensure_child(tcpr, "vAlign", TCPR_ORDER)
                valign.set(W + "val", vertical)
                changed = True
    if spec.get("row_height_min_mm"):
        twips = int(round(float(spec["row_height_min_mm"]) * 1440.0 / 25.4))
        for row in rows:
            trpr = _ensure_trpr(row)
            trh = _ensure_child(trpr, "trHeight", TRPR_ORDER)
            trh.set(W + "val", str(twips))
            trh.set(W + "hRule", "atLeast")
            changed = True
    return changed


class DocxPackage:
    def __init__(self, path: Path) -> None:
        self.path = path
        self.changed: dict[str, bytes] = {}
        try:
            self._zf = zipfile.ZipFile(path, "r")
        except (zipfile.BadZipFile, OSError) as exc:
            raise FileApplyError(f"不是有效的 .docx 压缩包：{exc}") from exc
        try:
            self.infolist = self._zf.infolist()
            self.names = [info.filename for info in self.infolist]
            self.name_set = set(self.names)
            if "word/document.xml" not in self.name_set:
                raise FileApplyError("缺少 word/document.xml")
        except Exception:
            self._zf.close()
            raise

    def has(self, name: str) -> bool:
        return name in self.name_set or name in self.changed

    def read(self, name: str) -> bytes:
        try:
            return self._zf.read(name)
        except KeyError as exc:
            raise FileApplyError(f"缺少部件 {name}") from exc
        except (zipfile.BadZipFile, OSError, RuntimeError) as exc:
            raise FileApplyError(f"读取部件 {name} 失败：{exc}") from exc

    def set_part(self, name: str, data: bytes) -> None:
        self.changed[name] = data

    def close(self) -> None:
        self._zf.close()

    def write_to(self, target: Path) -> None:
        target = target.resolve()
        if _norm_path(target) == _norm_path(self.path):
            raise FileApplyError("拒绝覆盖源文件")
        target.parent.mkdir(parents=True, exist_ok=True)
        tmp = target.with_name(f".{target.name}.{uuid.uuid4().hex}.tmp")
        try:
            with zipfile.ZipFile(tmp, "w") as output:
                for info in self.infolist:
                    data = self.changed.get(info.filename)
                    if data is None:
                        try:
                            data = self._zf.read(info.filename)
                        except Exception as exc:
                            raise FileApplyError(f"读取部件 {info.filename} 失败：{exc}") from exc
                    out_info = zipfile.ZipInfo(info.filename, date_time=info.date_time)
                    out_info.compress_type = info.compress_type
                    out_info.external_attr = info.external_attr
                    out_info.internal_attr = info.internal_attr
                    out_info.create_system = info.create_system
                    out_info.comment = info.comment
                    output.writestr(out_info, data)
                for name, data in self.changed.items():
                    if name in self.name_set:
                        continue
                    out_info = zipfile.ZipInfo(name, date_time=(1980, 1, 1, 0, 0, 0))
                    out_info.compress_type = zipfile.ZIP_DEFLATED
                    output.writestr(out_info, data)
            os.replace(tmp, target)
        finally:
            if tmp.exists():
                tmp.unlink(missing_ok=True)


def _read_xml_part(pkg: DocxPackage, name: str) -> etree._Element:
    try:
        return etree.fromstring(pkg.read(name))
    except etree.XMLSyntaxError as exc:
        raise FileApplyError(f"{name} 解析失败：{exc}") from exc


def _detect_wps_extensions(pkg: DocxPackage) -> bool:
    for name in pkg.names:
        lower = name.casefold()
        if not (lower.endswith(".xml") or lower.endswith(".rels")):
            continue
        try:
            data = pkg.read(name)
        except FileApplyError:
            raise
        if _WPS_NS_RE.search(data):
            return True
    return False


class PackageXml:
    def __init__(self, pkg: DocxPackage) -> None:
        self.pkg = pkg
        self._rels: etree._Element | None = None
        self._content_types: etree._Element | None = None
        self.rels_dirty = False
        self.content_types_dirty = False

    @property
    def rels(self) -> etree._Element:
        if self._rels is None:
            if self.pkg.has("word/_rels/document.xml.rels"):
                self._rels = _read_xml_part(self.pkg, "word/_rels/document.xml.rels")
            else:
                self._rels = etree.Element(f"{{{REL_NS}}}Relationships", nsmap={None: REL_NS})
        return self._rels

    @property
    def content_types(self) -> etree._Element:
        if self._content_types is None:
            if self.pkg.has("[Content_Types].xml"):
                self._content_types = _read_xml_part(self.pkg, "[Content_Types].xml")
            else:
                self._content_types = etree.Element(f"{{{CT_NS}}}Types", nsmap={None: CT_NS})
                for extension, content_type in (
                    ("rels", "application/vnd.openxmlformats-package.relationships+xml"),
                    ("xml", "application/xml"),
                ):
                    default = etree.SubElement(self._content_types, f"{{{CT_NS}}}Default")
                    default.set("Extension", extension)
                    default.set("ContentType", content_type)
                self.content_types_dirty = True
        return self._content_types

    def relationships(self) -> list[etree._Element]:
        return [child for child in self.rels if child.tag == f"{{{REL_NS}}}Relationship"]

    def rel_by_id(self, rel_id: str | None) -> etree._Element | None:
        if not rel_id:
            return None
        for rel in self.relationships():
            if rel.get("Id") == rel_id:
                return rel
        return None

    def rels_of_type(self, rel_type: str) -> list[etree._Element]:
        return [
            rel
            for rel in self.relationships()
            if rel.get("Type") == rel_type and (rel.get("TargetMode") or "").casefold() != "external"
        ]

    @staticmethod
    def part_for_rel(rel: etree._Element | None) -> str:
        if rel is None:
            return ""
        target = rel.get("Target") or ""
        if not target:
            return ""
        if target.startswith("/"):
            return posixpath.normpath(target.lstrip("/"))
        return posixpath.normpath(posixpath.join("word", target))

    def ensure_relationship(self, part: str, rel_type: str) -> str:
        for rel in self.relationships():
            if (
                rel.get("Type") == rel_type
                and (rel.get("TargetMode") or "").casefold() != "external"
                and self.part_for_rel(rel) == part
            ):
                return str(rel.get("Id") or "")
        used_ids = {rel.get("Id") for rel in self.relationships() if rel.get("Id")}
        index = 1
        while f"rId{index}" in used_ids:
            index += 1
        rel_id = f"rId{index}"
        rel = etree.SubElement(self.rels, f"{{{REL_NS}}}Relationship")
        rel.set("Id", rel_id)
        rel.set("Type", rel_type)
        rel.set("Target", posixpath.relpath(part, "word"))
        self.rels_dirty = True
        return rel_id

    def ensure_content_type(self, part: str, content_type: str) -> None:
        part_name = "/" + part.lstrip("/")
        for override in self.content_types.findall(f"{{{CT_NS}}}Override"):
            if (override.get("PartName") or "").casefold() == part_name.casefold():
                if override.get("ContentType") != content_type:
                    override.set("ContentType", content_type)
                    self.content_types_dirty = True
                return
        override = etree.SubElement(self.content_types, f"{{{CT_NS}}}Override")
        override.set("PartName", part_name)
        override.set("ContentType", content_type)
        self.content_types_dirty = True

    def flush(self) -> None:
        if self.rels_dirty and self._rels is not None:
            self.pkg.set_part("word/_rels/document.xml.rels", _xml_bytes(self._rels))
        if self.content_types_dirty and self._content_types is not None:
            self.pkg.set_part("[Content_Types].xml", _xml_bytes(self._content_types))


class NumberingManager:
    def __init__(self, pkg: DocxPackage, editor: PackageXml) -> None:
        self.pkg = pkg
        self.editor = editor
        self._exists = pkg.has("word/numbering.xml")
        if self._exists:
            self.root = _read_xml_part(pkg, "word/numbering.xml")
        else:
            self.root = etree.Element(W + "numbering", nsmap={"w": W_NS})
        self._dirty = not self._exists

    @staticmethod
    def _int_attr(element: etree._Element, attr: str) -> int | None:
        try:
            return int(element.get(W + attr) or "")
        except (TypeError, ValueError):
            return None

    @staticmethod
    def _level_zero(abstract: etree._Element) -> etree._Element | None:
        for level in abstract.findall(W + "lvl"):
            ilvl = (level.get(W + "ilvl") or "").strip()
            if not ilvl or ilvl == "0":
                return level
        return None

    def _matches(
        self,
        abstract: etree._Element,
        level_text: str,
        start: int,
        left_twips: int,
        hanging_twips: int,
    ) -> bool:
        level = self._level_zero(abstract)
        if level is None:
            return False
        num_fmt = level.find(W + "numFmt")
        lvl_text = level.find(W + "lvlText")
        if num_fmt is None or lvl_text is None:
            return False
        if (num_fmt.get(W + "val") or "").strip().casefold() != "decimal":
            return False
        if (lvl_text.get(W + "val") or "") != level_text:
            return False
        start_el = level.find(W + "start")
        try:
            existing_start = int(start_el.get(W + "val") or "1") if start_el is not None else 1
        except (TypeError, ValueError):
            existing_start = 1
        if existing_start != int(start):
            return False
        ppr = level.find(W + "pPr")
        ind = ppr.find(W + "ind") if ppr is not None else None
        left = self._int_attr(ind, "left") if ind is not None else None
        hanging = self._int_attr(ind, "hanging") if ind is not None else None
        return left == left_twips and hanging == hanging_twips

    def _num_for_abstract(self, abstract_id: int) -> int | None:
        for num in self.root.findall(W + "num"):
            num_id = self._int_attr(num, "numId")
            if num_id is None or num_id == 0:
                continue
            abstract_ref = num.find(W + "abstractNumId")
            if abstract_ref is None:
                continue
            try:
                ref_id = int(abstract_ref.get(W + "val") or "")
            except (TypeError, ValueError):
                continue
            if ref_id == abstract_id:
                return num_id
        return None

    def _next_abstract_id(self) -> int:
        values = [
            value
            for value in (self._int_attr(abstract, "abstractNumId") for abstract in self.root.findall(W + "abstractNum"))
            if value is not None
        ]
        return max(values, default=-1) + 1

    def _next_num_id(self) -> int:
        values = [
            value
            for value in (self._int_attr(num, "numId") for num in self.root.findall(W + "num"))
            if value is not None and value > 0
        ]
        return max(values, default=0) + 1

    def _append_num(self, abstract_id: int, num_id: int | None = None) -> int:
        if num_id is None:
            num_id = self._next_num_id()
        num = etree.SubElement(self.root, W + "num")
        num.set(W + "numId", str(num_id))
        abstract_ref = etree.SubElement(num, W + "abstractNumId")
        abstract_ref.set(W + "val", str(abstract_id))
        self._dirty = True
        return num_id

    def _append_abstract(
        self,
        abstract_id: int,
        level_text: str,
        start: int,
        left_twips: int,
        hanging_twips: int,
    ) -> None:
        abstract = etree.Element(W + "abstractNum")
        abstract.set(W + "abstractNumId", str(abstract_id))
        multi_level = etree.SubElement(abstract, W + "multiLevelType")
        multi_level.set(W + "val", "singleLevel")

        level = etree.SubElement(abstract, W + "lvl")
        level.set(W + "ilvl", "0")
        start_el = etree.SubElement(level, W + "start")
        start_el.set(W + "val", str(int(start)))
        num_fmt = etree.SubElement(level, W + "numFmt")
        num_fmt.set(W + "val", "decimal")
        lvl_text = etree.SubElement(level, W + "lvlText")
        lvl_text.set(W + "val", level_text)
        lvl_jc = etree.SubElement(level, W + "lvlJc")
        lvl_jc.set(W + "val", "left")
        ppr = etree.SubElement(level, W + "pPr")
        tabs = etree.SubElement(ppr, W + "tabs")
        tab = etree.SubElement(tabs, W + "tab")
        tab.set(W + "val", "left")
        tab.set(W + "pos", str(left_twips))
        ind = etree.SubElement(ppr, W + "ind")
        ind.set(W + "left", str(left_twips))
        ind.set(W + "hanging", str(hanging_twips))

        first_num = self.root.find(W + "num")
        if first_num is not None:
            self.root.insert(self.root.index(first_num), abstract)
        else:
            self.root.append(abstract)
        self._dirty = True

    def ensure_numbering(
        self,
        level_text: str,
        start: int = 1,
        left_cm: float = 0.0,
        hanging_cm: float = 0.0,
    ) -> int:
        left_twips = _cm_to_twips(left_cm)
        hanging_twips = _cm_to_twips(hanging_cm)
        for abstract in self.root.findall(W + "abstractNum"):
            if not self._matches(abstract, level_text, int(start), left_twips, hanging_twips):
                continue
            abstract_id = self._int_attr(abstract, "abstractNumId")
            if abstract_id is None:
                continue
            num_id = self._num_for_abstract(abstract_id)
            if num_id is None:
                num_id = self._append_num(abstract_id)
            self._ensure_package_entries()
            return num_id

        abstract_id = self._next_abstract_id()
        num_id = self._next_num_id()
        self._append_abstract(abstract_id, level_text, start, left_twips, hanging_twips)
        self._append_num(abstract_id, num_id)
        self._ensure_package_entries()
        return num_id

    def _ensure_package_entries(self) -> None:
        self.editor.ensure_relationship("word/numbering.xml", NUMBERING_REL_TYPE)
        self.editor.ensure_content_type("word/numbering.xml", NUMBERING_CONTENT_TYPE)
        if self._dirty:
            self.pkg.set_part("word/numbering.xml", _xml_bytes(self.root))
            self._dirty = False


def _sections(document_root: etree._Element, create: bool = False) -> list[etree._Element]:
    sections = [
        section
        for section in document_root.findall(".//w:sectPr", NS)
        if next(section.iterancestors(W + "sectPrChange"), None) is None
    ]
    if not sections and create:
        body = document_root.find(W + "body")
        if body is None:
            raise FileApplyError("word/document.xml 缺少 w:body")
        section = etree.SubElement(body, W + "sectPr")
        sections.append(section)
    return sections


def _match_paper_name(width: int | None, height: int | None) -> str | None:
    if not width or not height:
        return None
    low, high = min(width, height), max(width, height)
    for name, (paper_w, paper_h) in PAPER_TWIPS.items():
        if abs(low - paper_w) <= 90 and abs(high - paper_h) <= 90:
            return name
    return None


def _apply_page_setup(document_root: etree._Element, preset: dict[str, Any]) -> bool:
    page = preset.get("page") or {}
    if not page:
        return False
    sections = _sections(document_root, create=True)
    if not sections:
        return False
    for section in sections:
        if page.get("paper") in PAPER_TWIPS:
            width, height = PAPER_TWIPS[str(page["paper"])]
            pg_sz = _ensure_child(section, "pgSz", SECTPR_ORDER)
            orientation = (pg_sz.get(W + "orient") or "").casefold()
            if orientation == "landscape":
                width, height = height, width
            pg_sz.set(W + "w", str(width))
            pg_sz.set(W + "h", str(height))
        if any(key in page for key, _, _ in MARGIN_FIELDS):
            pg_mar = _ensure_child(section, "pgMar", SECTPR_ORDER)
            for key, attr, _ in MARGIN_FIELDS:
                if key in page:
                    pg_mar.set(W + attr, str(int(round(float(page[key]) * 1440.0 / 25.4))))
    return True


def _hf_all_text(root: etree._Element) -> str:
    return "".join(el.text or "" for el in root.iter(W + "t")).strip()


def _page_field_elements(root: etree._Element) -> list[etree._Element]:
    fields: list[etree._Element] = []
    for element in root.iter():
        if not isinstance(element.tag, str):
            continue
        if element.tag == W + "fldSimple":
            tokens = re.findall(r"[A-Za-z]+", (element.get(W + "instr") or "").upper())
            if "PAGE" in tokens:
                fields.append(element)
        elif element.tag == W + "instrText":
            tokens = re.findall(r"[A-Za-z]+", (element.text or "").upper())
            if "PAGE" in tokens:
                fields.append(element)
    return fields


def _hf_xml_root(kind: str, existing: etree._Element | None = None) -> etree._Element:
    if existing is not None:
        return existing
    return etree.Element(W + kind, nsmap={"w": W_NS, "r": R_NS})


def _append_text_run(paragraph: etree._Element, text: str, target: dict[str, Any]) -> etree._Element:
    run = etree.SubElement(paragraph, W + "r")
    _apply_run_font(run, target)
    text_el = etree.SubElement(run, W + "t")
    if text[:1].isspace() or text[-1:].isspace():
        text_el.set(f"{{{XML_NS}}}space", "preserve")
    text_el.text = text
    return run


def _append_page_field(paragraph: etree._Element, target: dict[str, Any]) -> etree._Element:
    field = etree.SubElement(paragraph, W + "fldSimple")
    field.set(W + "instr", " PAGE ")
    run = etree.SubElement(field, W + "r")
    _apply_run_font(run, target)
    text = etree.SubElement(run, W + "t")
    text.text = "1"
    return field


def _set_paragraph_alignment(paragraph: etree._Element, align: str) -> None:
    if align not in ALIGN_TO_JC:
        return
    ppr = _ensure_ppr(paragraph)
    jc = _ensure_child(ppr, "jc", PPR_ORDER)
    jc.set(W + "val", ALIGN_TO_JC[align])


def _append_hf_paragraph(root: etree._Element) -> etree._Element:
    paragraph = etree.Element(W + "p")
    for index, child in enumerate(root):
        if isinstance(child.tag, str) and child.tag.endswith("}extLst"):
            root.insert(index, paragraph)
            return paragraph
    root.append(paragraph)
    return paragraph


def _apply_header_part(root: etree._Element, header_spec: dict[str, Any]) -> None:
    desired = str(header_spec.get("text") or "").strip()
    for child in list(root):
        if isinstance(child.tag, str) and not child.tag.endswith("}extLst"):
            root.remove(child)
    paragraph = _append_hf_paragraph(root)
    align = str(header_spec.get("align") or "")
    if align:
        _set_paragraph_alignment(paragraph, align)
    target: dict[str, Any] = {}
    for key in ("font_cn", "font_en", "size_pt"):
        if key in header_spec and header_spec[key] is not None:
            target[key] = header_spec[key]
    _append_text_run(paragraph, desired, target)


def _apply_footer_part(root: etree._Element, page_number: dict[str, Any]) -> None:
    position = str(page_number.get("position") or "center")
    align = {"left": "left", "center": "center", "right": "right", "outside": "right"}.get(position, "center")
    target: dict[str, Any] = {}
    if page_number.get("font_en"):
        target["font_en"] = page_number["font_en"]
    if page_number.get("size_pt"):
        target["size_pt"] = page_number["size_pt"]

    page_fields = _page_field_elements(root)
    page_paragraphs: list[etree._Element] = []
    for field in page_fields:
        paragraph = field if field.tag == W + "p" else _nearest_paragraph(field)
        if paragraph is not None and paragraph not in page_paragraphs:
            page_paragraphs.append(paragraph)
    if page_paragraphs:
        for paragraph in page_paragraphs:
            _set_paragraph_alignment(paragraph, align)
            for run in _paragraph_runs(paragraph):
                _apply_run_font(run, target)
        return

    paragraphs = root.findall(W + "p")
    paragraph = paragraphs[-1] if paragraphs else _append_hf_paragraph(root)
    _set_paragraph_alignment(paragraph, align)
    fmt = str(page_number.get("format") or "{PAGE}")
    prefix = ""
    suffix = ""
    if "{PAGE}" in fmt:
        prefix, suffix = fmt.split("{PAGE}", 1)
    if prefix:
        _append_text_run(paragraph, prefix, target)
    _append_page_field(paragraph, target)
    if suffix:
        _append_text_run(paragraph, suffix, target)


def _next_hf_part(pkg: DocxPackage, editor: PackageXml, kind: str) -> str:
    used = set(pkg.name_set)
    for rel in editor.relationships():
        part = editor.part_for_rel(rel)
        if part:
            used.add(part)
    indices = set()
    for name in used:
        match = _HF_PART_RE.match(name)
        if match and match.group(1).casefold() == kind:
            indices.add(int(match.group(2)))
    index = 1
    while index in indices:
        index += 1
    return f"word/{kind}{index}.xml"


def _default_hf_references(
    document_root: etree._Element,
    tag: str,
) -> list[tuple[etree._Element, etree._Element]]:
    refs: list[tuple[etree._Element, etree._Element]] = []
    for section in _sections(document_root):
        for ref in section.findall(W + tag):
            ref_type = (ref.get(W + "type") or "default").casefold()
            if ref_type == "default":
                refs.append((section, ref))
    return refs


def _existing_hf_parts(
    pkg: DocxPackage,
    editor: PackageXml,
    document_root: etree._Element,
    kind: str,
    tag: str,
    rel_type: str,
) -> list[str]:
    parts: list[str] = []
    for _, ref in _default_hf_references(document_root, tag):
        rel = editor.rel_by_id(ref.get(R + "id"))
        if rel is None or rel.get("Type") != rel_type:
            continue
        part = editor.part_for_rel(rel)
        if part and pkg.has(part) and part not in parts:
            parts.append(part)
    if parts:
        return parts
    for rel in editor.rels_of_type(rel_type):
        part = editor.part_for_rel(rel)
        if part and pkg.has(part) and part not in parts:
            parts.append(part)
    if parts:
        return parts
    for name in sorted(pkg.names):
        match = _HF_PART_RE.match(name)
        if match and match.group(1).casefold() == kind:
            parts.append(name)
            break
    return parts


def _hf_default_refs_ready(
    pkg: DocxPackage,
    editor: PackageXml,
    document_root: etree._Element,
    tag: str,
    rel_type: str,
) -> bool:
    sections = _sections(document_root)
    if not sections:
        return False
    default_refs = _default_hf_references(document_root, tag)
    valid_sections: list[etree._Element] = []
    for section, ref in default_refs:
        rel = editor.rel_by_id(ref.get(R + "id"))
        if rel is None or rel.get("Type") != rel_type or (rel.get("TargetMode") or "").casefold() == "external":
            return False
        part = editor.part_for_rel(rel)
        if not part or not pkg.has(part):
            return False
        valid_sections.append(section)
    return any(section is sections[0] for section in valid_sections)


def _prepare_hf_parts(
    pkg: DocxPackage,
    editor: PackageXml,
    document_root: etree._Element,
    kind: str,
    tag: str,
    rel_type: str,
    content_type: str,
) -> tuple[list[str], bool]:
    sections = _sections(document_root, create=True)
    default_refs = _default_hf_references(document_root, tag)
    first_section = sections[0] if sections else None
    first_has_default_ref = any(section is first_section for section, _ in default_refs)
    parts: list[str] = []
    invalid_refs: list[etree._Element] = []
    for _, ref in default_refs:
        rel = editor.rel_by_id(ref.get(R + "id"))
        if rel is None or rel.get("Type") != rel_type or (rel.get("TargetMode") or "").casefold() == "external":
            invalid_refs.append(ref)
            continue
        part = editor.part_for_rel(rel)
        if part and pkg.has(part):
            if part not in parts:
                parts.append(part)
        else:
            invalid_refs.append(ref)

    if not parts:
        parts = _existing_hf_parts(pkg, editor, document_root, kind, tag, rel_type)
    if not parts:
        parts = [_next_hf_part(pkg, editor, kind)]

    first_rid = ""
    for part in parts:
        editor.ensure_content_type(part, content_type)
        rel_id = editor.ensure_relationship(part, rel_type)
        if not first_rid:
            first_rid = rel_id

    document_dirty = False
    for ref in invalid_refs:
        if ref.get(R + "id") != first_rid:
            ref.set(R + "id", first_rid)
            document_dirty = True

    if not first_has_default_ref:
        if first_section is None:
            raise FileApplyError("文档没有可用的分节属性")
        ref = etree.Element(W + tag)
        ref.set(W + "type", "default")
        ref.set(R + "id", first_rid)
        _insert_ordered(first_section, ref, SECTPR_ORDER)
        document_dirty = True
    elif invalid_refs:
        document_dirty = True
    return parts, document_dirty


def _apply_headers_footers(
    pkg: DocxPackage,
    editor: PackageXml,
    document_root: etree._Element,
    preset: dict[str, Any],
) -> tuple[int, bool]:
    touched = 0
    document_dirty = False
    header = preset.get("header")
    if isinstance(header, dict) and str(header.get("text") or "").strip():
        parts, dirty = _prepare_hf_parts(
            pkg, editor, document_root, "header", "headerReference", HEADER_REL_TYPE, HEADER_CONTENT_TYPE
        )
        document_dirty = document_dirty or dirty
        for part in parts:
            existing = _read_xml_part(pkg, part) if pkg.has(part) and part in pkg.name_set else None
            root = _hf_xml_root("hdr", existing)
            _apply_header_part(root, header)
            pkg.set_part(part, _xml_bytes(root))
            touched += 1
    elif isinstance(header, dict) and (header.get("font_cn") or header.get("size_pt")):
        # 仅规范已有非空页眉的字体/对齐，不强行覆盖学校名称
        for part in sorted(n for n in pkg.name_set if n.startswith("word/header") and n.endswith(".xml")):
            existing = _read_xml_part(pkg, part)
            if existing is None:
                continue
            root = _hf_xml_root("hdr", existing)
            text_target = {k: header[k] for k in ("font_cn", "font_en", "size_pt", "bold") if k in header}
            touched_part = False
            for p_el in root.findall(".//" + W + "p"):
                runs = _paragraph_runs(p_el)
                if not "".join(_run_text(r) for r in runs).strip():
                    continue
                if header.get("align"):
                    _set_paragraph_alignment(p_el, str(header["align"]))
                for r in runs:
                    _apply_run_font(r, text_target)
                touched_part = True
            if touched_part:
                pkg.set_part(part, _xml_bytes(root))
                touched += 1
                document_dirty = True

    page_number = preset.get("page_number")
    if isinstance(page_number, dict) and page_number:
        parts, dirty = _prepare_hf_parts(
            pkg, editor, document_root, "footer", "footerReference", FOOTER_REL_TYPE, FOOTER_CONTENT_TYPE
        )
        document_dirty = document_dirty or dirty
        for part in parts:
            existing = _read_xml_part(pkg, part) if pkg.has(part) and part in pkg.name_set else None
            root = _hf_xml_root("ftr", existing)
            _apply_footer_part(root, page_number)
            pkg.set_part(part, _xml_bytes(root))
            touched += 1
    return touched, document_dirty


def _inspect_page_changes(document_root: etree._Element, preset: dict[str, Any]) -> list[str]:
    page = preset.get("page") or {}
    if not page:
        return []
    sections = _sections(document_root)
    if not sections:
        return ["页面设置：缺少节属性 → 应用预设页面设置"]
    section = sections[0]
    changes: list[str] = []
    paper = page.get("paper")
    if paper in PAPER_TWIPS:
        pg_sz = section.find(W + "pgSz")
        width = height = None
        if pg_sz is not None:
            try:
                width = int(pg_sz.get(W + "w") or 0)
                height = int(pg_sz.get(W + "h") or 0)
            except (TypeError, ValueError):
                width = height = None
        current_paper = _match_paper_name(width, height)
        if current_paper != paper:
            current_label = current_paper or (f"{width}×{height} twips" if width and height else "未设置")
            changes.append(f"纸张大小: {current_label} → {paper}")
    pg_mar = section.find(W + "pgMar")
    for key, attr, label in MARGIN_FIELDS:
        if key not in page:
            continue
        if pg_mar is None:
            changes.append(f"页面{label}: 未设置 → {float(page[key]):.1f}mm")
            continue
        raw = pg_mar.get(W + attr)
        if raw is None:
            changes.append(f"页面{label}: 未设置 → {float(page[key]):.1f}mm")
            continue
        try:
            current_mm = int(raw) * 25.4 / 1440.0
        except (TypeError, ValueError):
            changes.append(f"页面{label}: 无法解析 → {float(page[key]):.1f}mm")
            continue
        if abs(current_mm - float(page[key])) > 0.3:
            changes.append(f"页面{label}: {current_mm:.1f}mm → {float(page[key]):.1f}mm")
    return changes


def _inspect_header_footer_changes(
    pkg: DocxPackage,
    editor: PackageXml,
    document_root: etree._Element,
    preset: dict[str, Any],
) -> list[str]:
    changes: list[str] = []
    header = preset.get("header")
    if isinstance(header, dict) and str(header.get("text") or "").strip():
        desired = str(header.get("text") or "").strip()
        refs_ready = _hf_default_refs_ready(pkg, editor, document_root, "headerReference", HEADER_REL_TYPE)
        parts = _existing_hf_parts(pkg, editor, document_root, "header", "headerReference", HEADER_REL_TYPE)
        texts = [_hf_all_text(_read_xml_part(pkg, part)) for part in parts]
        if not refs_ready or not texts:
            changes.append(f"页眉文字：（空） → {desired[:20]}")
        elif not all(text == desired for text in texts):
            current = next((text for text in texts if text != desired), texts[0])
            changes.append(f"页眉文字：{current[:20] or '（空）'} → {desired[:20]}")

    page_number = preset.get("page_number")
    if isinstance(page_number, dict) and page_number:
        refs_ready = _hf_default_refs_ready(pkg, editor, document_root, "footerReference", FOOTER_REL_TYPE)
        parts = _existing_hf_parts(pkg, editor, document_root, "footer", "footerReference", FOOTER_REL_TYPE)
        has_page = (
            refs_ready
            and bool(parts)
            and all(bool(_page_field_elements(_read_xml_part(pkg, part))) for part in parts)
        )
        if not has_page:
            changes.append("页脚页码：未检测到页码域 → 插入页码域")
    return changes


def _noncompliant_entries(plan_result: dict[str, Any]) -> list[dict[str, Any]]:
    return [
        {
            "para_index": item["para_index"],
            "role": item["role"],
            "role_label": ROLE_LABELS.get(item["role"], item["role"]),
            "text_preview": item["text_preview"],
            "diffs": list(item.get("diffs") or []),
            "uncertain": bool(item.get("uncertain")),
        }
        for item in plan_result["items"]
        if item.get("action") == "apply"
    ]


def _uncertain_entries(plan_result: dict[str, Any]) -> list[dict[str, Any]]:
    return [
        {
            "para_index": item["para_index"],
            "role": item["role"],
            "role_label": ROLE_LABELS.get(item["role"], item["role"]),
            "text_preview": item["text_preview"],
            "reason": item.get("reason", ""),
        }
        for item in plan_result["items"]
        if item.get("uncertain")
    ]


def _analyze_file(
    source: Path,
    preset: dict[str, Any],
    scope: str,
) -> tuple[DocxPackage, PackageXml, etree._Element, list[dict[str, Any]], list[etree._Element], list[etree._Element], dict[str, Any], list[str]]:
    pkg = DocxPackage(source)
    try:
        document_root = _read_xml_part(pkg, "word/document.xml")
        styles_root = _read_xml_part(pkg, "word/styles.xml") if pkg.has("word/styles.xml") else None
        resolver = StyleResolver(styles_root)
        numbering = (
            _parse_numbering_formats(_read_xml_part(pkg, "word/numbering.xml"))
            if pkg.has("word/numbering.xml")
            else {}
        )
        infos, paragraphs, tables = _analyze_document(document_root, resolver, numbering=numbering)
        plan_result = build_plan_items(
            infos,
            preset,
            scope=scope,
            overrides=_reference_item_overrides(infos, preset),
        )
        warnings = [WPS_PRIVATE_WARNING] if _detect_wps_extensions(pkg) else []
        return pkg, PackageXml(pkg), document_root, infos, paragraphs, tables, plan_result, warnings
    except Exception:
        pkg.close()
        raise


def _process_apply_file(
    source: Path,
    output_path: Path,
    preset: dict[str, Any],
    scope: str,
    font_warnings: list[str],
) -> dict[str, Any]:
    pkg, editor, doc_root, infos, paragraphs, tables, plan_result, file_warnings = _analyze_file(
        source, preset, scope
    )
    warnings = list(dict.fromkeys(font_warnings + file_warnings))
    try:
        resolver = StyleResolver(
            _read_xml_part(pkg, "word/styles.xml") if pkg.has("word/styles.xml") else None
        )
        document_dirty = False
        modified_paras = 0
        modified_tables = 0
        role_specs = preset.get("roles") or {}

        reference_numbering: dict[str, Any] | None = None
        for item in plan_result["items"]:
            item_target = item.get("target") or {}
            if item.get("role") != "reference_item" or not item_target.get("auto_number"):
                continue
            role_spec = role_specs.get("reference_item") or {}
            numbering = role_spec.get("numbering") or {}
            reference_numbering = {
                "level_text": str(numbering.get("format") or item_target["auto_number"]),
                "start": int(numbering.get("start") or 1),
                "left_cm": float(item_target.get("left_cm", role_spec.get("left_cm", 0.0)) or 0.0),
                "hanging_cm": float(item_target.get("hanging_cm", role_spec.get("hanging_cm", 0.0)) or 0.0),
            }
            break

        reference_num_id: int | None = None
        if reference_numbering is not None:
            reference_num_id = NumberingManager(pkg, editor).ensure_numbering(
                reference_numbering["level_text"],
                start=reference_numbering["start"],
                left_cm=reference_numbering["left_cm"],
                hanging_cm=reference_numbering["hanging_cm"],
            )

        if scope in ("all", "font", "paragraph", "heading", "table"):
            for info, paragraph, item in zip(infos, paragraphs, plan_result["items"]):
                item_target = item.get("target") or {}
                role = item.get("role") or ""
                if not item_target or role == "skip":
                    continue
                style_id = None
                if scope == "all" and not info.get("in_table"):
                    style_role = "reference_item" if role == "reference_continuation" else role
                    role_spec = role_specs.get(style_role) or {}
                    style_id = resolver.find_paragraph_style_id(style_role, role_spec.get("style_name"))
                size_pt = (
                    item_target.get("size_pt")
                    or (info.get("current") or {}).get("size_pt")
                    or 12.0
                )
                is_auto_reference = role == "reference_item" and bool(item_target.get("auto_number"))
                current_state = info.get("current") or {}
                already_numbered = current_state.get("auto_number") == item_target.get("auto_number")
                numbering_ok = _apply_paragraph_target(
                    paragraph,
                    item_target,
                    style_id,
                    float(size_pt),
                    num_id=reference_num_id if is_auto_reference else None,
                )
                if is_auto_reference and numbering_ok and reference_num_id is not None and not already_numbered:
                    _strip_reference_prefix(paragraph, allow_numeric=not bool(current_state.get("auto_number")))
                kw_cfg = item.get("keyword_spans")
                if kw_cfg and scope in ("all", "font"):
                    try:
                        _apply_keyword_runs(paragraph, kw_cfg["spans"], int(kw_cfg.get("label_chars") or 0))
                    except Exception:
                        pass
                if (
                    item_target.get("citation_superscript")
                    and scope in ("all", "font")
                    and role != "reference_continuation"
                ):
                    _apply_citation_superscript(paragraph)
                document_dirty = True
                if item.get("action") == "apply":
                    modified_paras += 1

        if scope in ("all", "table"):
            table_spec = preset.get("table") or {}
            if table_spec and tables:
                for table in tables:
                    if _table_issues(table, table_spec):
                        modified_tables += 1
                    if _apply_table_format(table, table_spec):
                        document_dirty = True

        if scope == "all":
            if _apply_page_setup(doc_root, preset):
                document_dirty = True

        if scope in ("all", "header_footer"):
            _, hf_dirty = _apply_headers_footers(pkg, editor, doc_root, preset)
            document_dirty = document_dirty or hf_dirty

        editor.flush()
        if document_dirty:
            pkg.set_part("word/document.xml", _xml_bytes(doc_root))
        pkg.write_to(output_path)
        return {
            "file": source.name,
            "relative_path": "",
            "source_path": str(source),
            "output_path": str(output_path),
            "status": "done",
            "modified_paras": modified_paras,
            "modified_tables": modified_tables,
            "warnings": warnings,
        }
    finally:
        pkg.close()


def _process_check_file(
    source: Path,
    relative_path: str,
    preset: dict[str, Any],
    scope: str,
    font_warnings: list[str],
) -> dict[str, Any]:
    pkg, editor, doc_root, infos, paragraphs, tables, plan_result, file_warnings = _analyze_file(
        source, preset, scope
    )
    warnings = list(dict.fromkeys(font_warnings + file_warnings))
    try:
        noncompliant = _noncompliant_entries(plan_result)
        uncertain = _uncertain_entries(plan_result)
        extra_changes = _inspect_page_changes(doc_root, preset) if scope == "all" else []
        if scope in ("all", "header_footer"):
            extra_changes.extend(_inspect_header_footer_changes(pkg, editor, doc_root, preset))
        table_diffs: list[str] = []
        if scope in ("all", "table"):
            table_spec = preset.get("table") or {}
            if table_spec:
                for index, table in enumerate(tables, start=1):
                    issues = _table_issues(table, table_spec)
                    if issues:
                        table_diffs.append(f"第 {index} 张表格：" + "；".join(issues))
        summary = {
            "para_total": int(plan_result["summary"]["para_total"]),
            "noncompliant_paras": len(noncompliant),
            "already_ok": int(plan_result["summary"]["already_ok"]),
            "uncertain_paras": len(uncertain),
            "tables_total": len(tables),
            "noncompliant_tables": len(table_diffs),
        }
        return {
            "file": relative_path,
            "relative_path": relative_path,
            "source_path": str(source),
            "output_path": None,
            "status": "done",
            "warnings": warnings,
            "check": {
                "doc_name": relative_path,
                "scope": scope,
                "summary": summary,
                "noncompliant": noncompliant,
                "uncertain": uncertain,
                "table_diffs": table_diffs,
                "extra_changes": list(dict.fromkeys(extra_changes)),
                "warnings": warnings,
            },
        }
    finally:
        pkg.close()


def _write_json_atomic(path: Path, data: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(f".{path.name}.{uuid.uuid4().hex}.tmp")
    try:
        tmp.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
        os.replace(tmp, path)
    finally:
        if tmp.exists():
            tmp.unlink(missing_ok=True)


def _validate_paths(src_dir: str | Path, out_dir: str | Path | None) -> tuple[Path, Path]:
    src = Path(src_dir).expanduser().resolve()
    if not src.exists():
        raise ValueError(f"源目录不存在：{src}")
    if not src.is_dir():
        raise ValueError(f"源路径不是文件夹：{src}")
    if out_dir is None:
        out = (src / OUTPUT_DIR_NAME).resolve()
    else:
        candidate = Path(out_dir).expanduser()
        out = (candidate if candidate.is_absolute() else src / candidate).resolve()
    try:
        common = os.path.commonpath([_norm_path(src), _norm_path(out)])
    except ValueError:
        common = ""
    if _norm_path(out) == _norm_path(src) or common == _norm_path(out):
        raise ValueError("输出目录不能是源目录或其上级目录，避免覆盖源文件")
    return src, out


def process_batch(
    src_dir: str | Path,
    preset: dict[str, Any] | str | Path,
    mode: str = "apply",
    scope: str = "all",
    open_paths: Iterable[Any] | None = None,
    cancel_event: Any = None,
    progress_cb: Any = None,
    out_dir: str | Path | None = None,
) -> dict[str, Any]:
    if mode not in ("apply", "check"):
        raise ValueError(f"不支持的批处理模式: {mode}")
    if scope not in SCOPES:
        raise ValueError(f"不支持的范围: {scope}")
    src, out_root = _validate_paths(src_dir, out_dir)
    preset_dict = validate_preset(copy.deepcopy(preset)) if isinstance(preset, dict) else load_preset(preset)
    resolved_preset, font_warnings = resolve_fonts(preset_dict, installed_fonts_from_registry())
    scan = _scan_docx_files(src, out_root)
    files: list[tuple[Path, Path]] = scan["files"]
    ignored: dict[str, int] = scan["ignored"]
    ignored_items: list[dict[str, str]] = scan["ignored_items"]

    occupancy_warnings: list[str] = []
    if open_paths is None:
        open_set, occupancy_warnings = collect_open_paths()
    else:
        raw_open = open_paths() if callable(open_paths) else open_paths
        open_set = normalize_open_paths(raw_open)

    out_root.mkdir(parents=True, exist_ok=True)
    total = len(files)
    processed = 0
    success = 0
    skipped = 0
    failed = 0
    results: list[dict[str, Any]] = []
    all_warnings: list[str] = list(dict.fromkeys(font_warnings + occupancy_warnings))
    cancelled = False

    def emit(current_file: str = "", stage: str = "processing") -> None:
        if progress_cb is None:
            return
        progress_cb(
            {
                "processed": processed,
                "total": total,
                "current_file": current_file,
                "stage": stage,
                "success": success,
                "skipped": skipped,
                "failed": failed,
                "cancelled": cancelled,
            }
        )

    emit("", "scanning")
    for source, rel in files:
        if _is_cancelled(cancel_event):
            cancelled = True
            break
        rel_text = str(rel)
        emit(rel_text, "processing")
        try:
            if is_file_in_use(source, open_set) or _probe_windows_locked(source):
                result = {
                    "file": rel_text,
                    "relative_path": rel_text,
                    "source_path": str(source),
                    "output_path": None,
                    "status": "skipped",
                    "reason": "被 Word/WPS 占用",
                    "warnings": [],
                }
                skipped += 1
            elif mode == "check":
                result = _process_check_file(source, rel_text, resolved_preset, scope, font_warnings)
                success += 1
            else:
                target = (out_root / rel).resolve()
                if _norm_path(target) == _norm_path(source):
                    raise FileApplyError("输出路径与源文件相同，已拒绝覆盖")
                result = _process_apply_file(source, target, resolved_preset, scope, font_warnings)
                result["file"] = rel_text
                result["relative_path"] = rel_text
                success += 1
        except Exception as exc:
            reason = str(exc) if isinstance(exc, FileApplyError) else f"{type(exc).__name__}: {exc}"
            result = {
                "file": rel_text,
                "relative_path": rel_text,
                "source_path": str(source),
                "output_path": None,
                "status": "failed",
                "reason": reason,
                "error": reason,
                "warnings": [],
            }
            failed += 1
        results.append(result)
        processed += 1
        for warning in result.get("warnings") or []:
            if warning not in all_warnings:
                all_warnings.append(warning)
        emit(rel_text, "done")

    if not cancelled and _is_cancelled(cancel_event):
        cancelled = True

    cancelled_count = max(0, total - processed) if cancelled else 0
    summary = {
        "total": total,
        "processed": processed,
        "success": success,
        "skipped": skipped,
        "failed": failed,
        "cancelled": cancelled_count,
        "ignored": ignored,
    }
    report_path: str | None = None
    if mode == "check":
        report_file = (out_root / REPORT_FILE_NAME).resolve()
        files_payload = []
        for result in results:
            entry = {
                "file": result["file"],
                "relative_path": result["relative_path"],
                "source_path": result["source_path"],
                "status": result["status"],
            }
            if result["status"] == "done":
                entry["check"] = result["check"]
            else:
                entry["reason"] = result.get("reason", "")
            entry["warnings"] = result.get("warnings") or []
            files_payload.append(entry)
        noncompliant_total = sum(
            int((result.get("check") or {}).get("summary", {}).get("noncompliant_paras", 0))
            for result in results
        )
        uncertain_total = sum(
            int((result.get("check") or {}).get("summary", {}).get("uncertain_paras", 0))
            for result in results
        )
        table_total = sum(
            int((result.get("check") or {}).get("summary", {}).get("noncompliant_tables", 0))
            for result in results
        )
        report = {
            "generated_at": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
            "mode": "check",
            "status": "cancelled" if cancelled else "done",
            "source_dir": str(src),
            "out_dir": str(out_root),
            "preset": resolved_preset.get("name", ""),
            "scope": scope,
            "summary": {
                "files_total": total,
                "files_processed": processed,
                "files_ok": success,
                "files_skipped": skipped,
                "files_failed": failed,
                "files_cancelled": cancelled_count,
                "noncompliant_paras_total": noncompliant_total,
                "uncertain_paras_total": uncertain_total,
                "noncompliant_tables_total": table_total,
                "ignored": ignored,
            },
            "ignored": ignored,
            "ignored_items": ignored_items,
            "files": files_payload,
            "warnings": all_warnings,
        }
        _write_json_atomic(report_file, report)
        report_path = str(report_file)

    status = "cancelled" if cancelled else "done"
    if mode == "apply":
        message = (
            f"批量规范化{'已取消' if cancelled else '完成'}：成功 {success}，跳过 {skipped}，失败 {failed}；"
            f"输出目录：{out_root}"
        )
    else:
        message = (
            f"批量检查{'已取消' if cancelled else '完成'}：成功 {success}，跳过 {skipped}，失败 {failed}；"
            f"报告：{report_path}"
        )
    return {
        "status": status,
        "mode": mode,
        "scope": scope,
        "preset_name": resolved_preset.get("name", ""),
        "source_dir": str(src),
        "out_dir": str(out_root),
        "report_path": report_path,
        "total": total,
        "processed": processed,
        "success": success,
        "skipped": skipped,
        "failed": failed,
        "cancelled": cancelled_count,
        "summary": summary,
        "ignored": ignored,
        "ignored_items": ignored_items,
        "results": results,
        "warnings": all_warnings,
        "message": message,
    }
