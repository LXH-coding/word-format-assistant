from __future__ import annotations

import re
from typing import Any

from app.com.connect import retry
from app.engine.para_state import ParagraphInfo
from app.rules.citations import CITATION_RE
from app.rules.roles import ReferenceSectionTracker

WD_COLOR_AUTOMATIC = -16777216

BUILTIN_STYLE_IDS = {
    "title": -63,
    "heading1": -2,
    "heading2": -3,
    "heading3": -4,
    "body": -1,
    "caption_figure": -35,
    "caption_table": -35,
}

STYLE_LOCAL_NAMES = {
    "title": ["标题"],
    "heading1": ["标题 1"],
    "heading2": ["标题 2"],
    "heading3": ["标题 3"],
    "body": ["正文"],
    "caption_figure": ["题注"],
    "caption_table": ["题注"],
}

ALIGN_TO_WD = {"left": 0, "center": 1, "right": 2, "justify": 3}
WD_TO_ALIGN = {0: "left", 1: "center", 2: "right", 3: "justify", 4: "justify"}


def resolve_style(doc: Any, role: str, style_name: str | None = None) -> Any | None:
    english_builtin = {"normal", "heading 1", "heading 2", "heading 3", "title", "caption"}
    is_builtin_name = (
        style_name in ("正文", "标题", "标题 1", "标题 2", "标题 3", "题注")
        or (isinstance(style_name, str) and style_name.strip().lower() in english_builtin)
    )
    if style_name and not is_builtin_name:
        try:
            return retry(lambda: doc.Styles(style_name), timeout=3, action="查找自定义样式")
        except Exception:
            pass

    builtin_id = BUILTIN_STYLE_IDS.get(role)
    if builtin_id is not None:
        try:
            return retry(lambda: doc.Styles(builtin_id), timeout=3, action="查找内置样式")
        except Exception:
            pass

    local_candidates = list(STYLE_LOCAL_NAMES.get(role, []))
    if style_name and style_name not in local_candidates:
        local_candidates.append(style_name)
    for name in local_candidates:
        try:
            return retry(lambda n=name: doc.Styles(n), timeout=3, action="按名称查找样式")
        except Exception:
            continue
    return None


def style_name_of(para: Any) -> str:
    try:
        style = para.Style
        try:
            return str(style.NameLocal)
        except Exception:
            return str(style)
    except Exception:
        return ""


def para_text(para: Any) -> str:
    try:
        raw = str(para.Range.Text or "")
    except Exception:
        return ""
    return raw.rstrip("\r\x07\x0b\x0c")


def citation_ranges(doc: Any, rng: Any) -> list[tuple[int, int]]:
    """Return actual COM ranges for citations in a paragraph range.

    Range.Text omits hidden field-code characters while Range positions include
    them, so string offsets are wrong for paragraphs containing fields such as
    REF cross-references. Find searches the visible text and returns the exact
    range of the matching text, including a field result.
    """
    try:
        text = str(rng.Text or "").rstrip("\r\x07\x0b\x0c")
    except Exception:
        return []
    matches = list(CITATION_RE.finditer(text))
    if not matches:
        return []

    doc_range = getattr(doc, "Range", None) if doc is not None else None
    if callable(doc_range):
        try:
            search_end = int(rng.End)
            cursor = int(rng.Start)
        except Exception:
            search_end = 0
            cursor = 0
        found: list[tuple[int, int]] = []
        ok = True
        for match in matches:
            needle = match.group(0)
            try:
                search = doc_range(cursor, search_end)
                find = search.Find
                try:
                    find.ClearFormatting()
                except Exception:
                    pass
                try:
                    find.MatchWildcards = False
                except Exception:
                    pass
                hit = find.Execute(FindText=needle, Forward=True, Wrap=0)
                matched_text = str(search.Text or "").rstrip("\r\x07\x0b\x0c")
            except Exception:
                ok = False
                break
            if not hit or matched_text != needle:
                ok = False
                break
            found.append((int(search.Start), int(search.End)))
            cursor = int(search.End)
        if ok:
            return found

    base = int(rng.Start)
    return [(base + match.start(), base + match.end()) for match in matches]


def is_in_table(para: Any) -> bool:
    try:
        return bool(para.Range.Information(12))
    except Exception:
        return False


def read_para_state(para: Any, spec: dict[str, Any] | None = None) -> dict[str, Any]:
    spec = spec or {}
    rng = para.Range
    state: dict[str, Any] = {}

    def safe(key: str, fn):
        try:
            state[key] = fn()
        except Exception:
            state[key] = None

    if "font_cn" in spec or not spec:
        safe("font_cn", lambda: str(rng.Font.NameFarEast or rng.Font.Name))
    if "font_en" in spec or not spec:
        def read_font_en():
            name_ascii = rng.Font.NameAscii
            return str(name_ascii or rng.Font.Name)
        safe("font_en", read_font_en)
    def read_size():
        value = float(rng.Font.Size)
        return round(value, 2) if 0 < value < 1000 else None

    if "size_pt" in spec or not spec:
        safe("size_pt", read_size)
    if "bold" in spec or not spec:
        safe("bold", lambda: bool(rng.Font.Bold) if rng.Font.Bold in (-1, 0, 1, True, False) else None)

    pf = para.Format
    if "align" in spec or not spec:
        safe("align", lambda: WD_TO_ALIGN.get(int(pf.Alignment), "left"))
    if "line_spacing" in spec or not spec:
        def read_ls():
            rule = int(pf.LineSpacingRule)
            value = float(pf.LineSpacing)
            if rule == 4:
                return {"type": "exact", "pt": round(value, 2)}
            if rule == 5:
                return {"type": "multiple", "value": round(value / 12.0, 2)}
            if rule == 2:
                return {"type": "multiple", "value": 2.0}
            if rule == 0:
                return {"type": "single"}
            return {"type": "multiple", "value": round(value / 12.0, 2)} if rule == 1 else {"type": "exact", "pt": round(value, 2)}
        safe("line_spacing", read_ls)

    size = state.get("size_pt") or 12.0

    def unit_indent(char_attr: str, point_attr: str) -> float:
        try:
            unit = float(getattr(pf, char_attr))
            if abs(unit) < 100000:
                return round(unit, 2)
        except Exception:
            pass
        return round(float(getattr(pf, point_attr)) / max(size, 1.0), 2)

    if "first_line_chars" in spec or not spec:
        safe("first_line_chars", lambda: unit_indent("CharacterUnitFirstLineIndent", "FirstLineIndent"))
    if "hanging_chars" in spec or not spec:
        def read_hanging():
            val = unit_indent("CharacterUnitFirstLineIndent", "FirstLineIndent")
            return round(-val, 2) if val < 0 else 0
        safe("hanging_chars", read_hanging)
    if "left_chars" in spec or not spec:
        safe("left_chars", lambda: unit_indent("CharacterUnitLeftIndent", "LeftIndent"))
    if "left_cm" in spec or not spec:
        def read_left_cm():
            value = float(pf.LeftIndent)
            if abs(value) >= 100000:
                return None
            return round(value * 2.54 / 72.0, 2)

        safe("left_cm", read_left_cm)
    if "hanging_cm" in spec or not spec:
        def read_hanging_cm():
            value = float(pf.FirstLineIndent)
            if abs(value) >= 100000:
                return None
            if value >= 0:
                return 0.0
            return round(abs(value) * 2.54 / 72.0, 2)

        safe("hanging_cm", read_hanging_cm)
    if "auto_number" in spec or not spec:
        def read_auto_number():
            list_format = rng.ListFormat
            try:
                if int(list_format.ListType) == 0:
                    return None
            except Exception:
                pass
            try:
                level = list_format.ListTemplate.ListLevels(1)
                format_text = str(level.NumberFormat or "")
                if "%1" in format_text:
                    return format_text
            except Exception:
                pass
            list_string = str(list_format.ListString or "")
            if not list_string:
                return None
            normalized = re.sub(r"\d+", "%1", list_string)
            return normalized or None

        safe("auto_number", read_auto_number)
    if "right_chars" in spec or not spec:
        safe("right_chars", lambda: unit_indent("CharacterUnitRightIndent", "RightIndent"))
    if "space_before_pt" in spec or not spec:
        safe("space_before_pt", lambda: round(float(pf.SpaceBefore), 2))
    if "space_after_pt" in spec or not spec:
        safe("space_after_pt", lambda: round(float(pf.SpaceAfter), 2))
    if "space_before_lines" in spec or not spec:
        def read_before_lines():
            for attr in ("LineUnitBefore", "SpaceBeforeLines"):
                try:
                    raw = float(getattr(pf, attr))
                    if abs(raw) < 100000:
                        return round(raw, 2)
                except Exception:
                    pass
            return round(float(pf.SpaceBefore) / 12.0, 2)
        safe("space_before_lines", read_before_lines)
    if "space_after_lines" in spec or not spec:
        def read_after_lines():
            for attr in ("LineUnitAfter", "SpaceAfterLines"):
                try:
                    raw = float(getattr(pf, attr))
                    if abs(raw) < 100000:
                        return round(raw, 2)
                except Exception:
                    pass
            return round(float(pf.SpaceAfter) / 12.0, 2)
        safe("space_after_lines", read_after_lines)
    if "page_break_before" in spec or not spec:
        safe("page_break_before", lambda: bool(pf.PageBreakBefore))
    if "outline_level" in spec or not spec:
        safe("outline_level", lambda: int(pf.OutlineLevel))
    return state


def collect_para_infos(
    doc: Any,
    preset_roles: dict[str, Any],
    citations: dict | None = None,
) -> list[dict[str, Any]]:
    paragraphs = doc.Paragraphs
    total = int(paragraphs.Count)
    union_spec: dict[str, Any] = {}
    for spec in preset_roles.values():
        if isinstance(spec, dict) and spec:
            union_spec.update(spec)
    union_spec.setdefault("outline_level", True)
    reference_spec = preset_roles.get("reference_item")
    track_reference_numbering = isinstance(reference_spec, dict) and isinstance(
        reference_spec.get("numbering"), dict
    )
    infos: list[dict[str, Any]] = []
    reference_tracker = ReferenceSectionTracker()
    for index in range(1, total + 1):
        para = retry(lambda i=index: paragraphs(i), action="读取段落")
        text = para_text(para)
        style_name = style_name_of(para)
        current = read_para_state(para, union_spec)
        in_references, _ = reference_tracker.feed(
            text,
            style_name=style_name,
            outline_level=current.get("outline_level"),
        )
        if track_reference_numbering and in_references:
            current.update(read_para_state(para, {"auto_number": True}))
        info_item: dict[str, Any] = {
            "para_index": index,
            "text": text,
            "style_name": style_name,
            "in_table": is_in_table(para),
            "current": current,
        }
        if isinstance(citations, dict) and citations.get("superscript"):
            rng = para.Range
            ranges = citation_ranges(doc, rng)
            if ranges:
                all_superscript = True
                try:
                    for start, end in ranges:
                        sub = rng.Duplicate
                        sub.SetRange(start, end)
                        value = sub.Font.Superscript
                        if not (value is True or value == -1):
                            all_superscript = False
                            break
                except Exception:
                    all_superscript = False
                info_item["citation_superscript"] = all_superscript
                info_item["current"]["citation_superscript"] = all_superscript
        import re as _re
        m = _re.match(r"\s*(关键词|关键字|Keywords?|KEYWORDS?\s*)\s*[:：]?", text)
        if m:
            try:
                n_chars = len(m.group(0))
                rng = para.Range
                sub = rng.Duplicate
                sub.SetRange(rng.Start, min(int(rng.Start) + n_chars, int(rng.End)))
                sz_val = float(sub.Font.Size)
                info_item["keyword_label_info"] = {
                    "size_pt": round(sz_val, 2) if 0 < sz_val < 1000 else None,
                    "bold": bool(sub.Font.Bold) if sub.Font.Bold in (-1, 0, 1, True, False) else None,
                    "label_chars": n_chars,
                }
            except Exception:
                pass
        infos.append(
            info_item
        )
    return infos


class ComParagraphStateReader:
    """COM 段落状态 adapter（读数口径见 app.engine.para_state）。"""

    def __init__(self, doc: Any, preset_roles: dict[str, Any], citations: dict | None = None) -> None:
        self._doc = doc
        self._preset_roles = preset_roles
        self._citations = citations

    def read(self) -> list[ParagraphInfo]:
        return collect_para_infos(self._doc, self._preset_roles, citations=self._citations)
