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
    builtin_default_names = {
        "标题": "title",
        "标题 1": "heading1",
        "标题 2": "heading2",
        "标题 3": "heading3",
        "正文": "body",
        "题注": "caption_figure",
    }
    if style_name and builtin_default_names.get(str(style_name)) not in (None, role):
        try:
            return retry(lambda: doc.Styles(style_name), timeout=3, action="查找样式")
        except Exception:
            pass
    if style_name and not style_name in ("正文", "标题", "标题 1", "标题 2", "标题 3", "题注"):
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

    try:
        styles = doc.Styles
        count = int(styles.Count)
        for index in range(1, count + 1):
            try:
                item = styles(index)
                local = str(item.NameLocal)
                if local in local_candidates:
                    return item
            except Exception:
                continue
    except Exception:
        pass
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
        safe("font_en", lambda: str(rng.Font.Name or rng.Font.NameAscii))
    if "size_pt" in spec or not spec:
        safe("size_pt", lambda: float(rng.Font.Size) if rng.Font.Size > 0 else None)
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
            if rule == 0:
                return {"type": "single"}
            return {"type": "multiple", "value": round(value / 12.0, 2)} if rule == 1 else {"type": "exact", "pt": round(value, 2)}
        safe("line_spacing", read_ls)

    size = state.get("size_pt") or (float(rng.Font.Size) if getattr(rng.Font, "Size", 0) > 0 else 12.0)
    if "first_line_chars" in spec or not spec:
        def read_first_chars():
            try:
                return round(float(pf.CharacterUnitFirstLineIndent), 2)
            except Exception:
                return round(float(pf.FirstLineIndent) / max(size, 1.0), 2)
        safe("first_line_chars", read_first_chars)
    if "hanging_chars" in spec or not spec:
        def read_hanging():
            try:
                unit = float(pf.CharacterUnitFirstLineIndent)
                if unit < 0:
                    return round(-unit, 2)
            except Exception:
                pass
            indent = float(pf.FirstLineIndent)
            return round(-indent / max(size, 1.0), 2) if indent < 0 else 0
        safe("hanging_chars", read_hanging)
    if "left_chars" in spec or not spec:
        def read_left_chars():
            try:
                return round(float(pf.CharacterUnitLeftIndent), 2)
            except Exception:
                return round(float(pf.LeftIndent) / max(size, 1.0), 2)
        safe("left_chars", read_left_chars)
    if "right_chars" in spec or not spec:
        def read_right_chars():
            try:
                return round(float(pf.CharacterUnitRightIndent), 2)
            except Exception:
                return round(float(pf.RightIndent) / max(size, 1.0), 2)
        safe("right_chars", read_right_chars)
    if "space_before_pt" in spec or not spec:
        safe("space_before_pt", lambda: round(float(pf.SpaceBefore), 2))
    if "space_after_pt" in spec or not spec:
        safe("space_after_pt", lambda: round(float(pf.SpaceAfter), 2))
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
        infos.append(
            {
                "para_index": index,
                "text": text,
                "style_name": style_name_of(para),
                "in_table": is_in_table(para),
                "current": read_para_state(para, union_spec),
            }
        )
    return infos
