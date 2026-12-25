from __future__ import annotations

from typing import Any

from app.com.connect import retry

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


def collect_para_infos(doc: Any, preset_roles: dict[str, Any]) -> list[dict[str, Any]]:
    paragraphs = doc.Paragraphs
    total = int(paragraphs.Count)
    union_spec: dict[str, Any] = {}
    for spec in preset_roles.values():
        if isinstance(spec, dict) and spec:
            union_spec.update(spec)
    infos: list[dict[str, Any]] = []
    for index in range(1, total + 1):
        para = retry(lambda i=index: paragraphs(i), action="读取段落")
        text = para_text(para)
        info_item: dict[str, Any] = {
            "para_index": index,
            "text": text,
            "style_name": style_name_of(para),
            "in_table": is_in_table(para),
            "current": read_para_state(para, union_spec),
        }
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
