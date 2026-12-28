from __future__ import annotations

from typing import Any

# 两条 apply 路径共享的动作范围判定
PARAGRAPH_SCOPES = ("all", "font", "paragraph", "heading", "table")
FONT_SCOPES = ("all", "font")
TABLE_SCOPES = ("all", "table")
HEADER_FOOTER_SCOPES = ("all", "header_footer")


def reference_prefix_policy(item: dict[str, Any]) -> dict[str, bool] | None:
    """参考文献条目重排前是否需要剥离手工前缀，以及是否允许 `n.` / `n、` 形式。"""
    target = item.get("target") or {}
    if item.get("role") != "reference_item" or not target.get("auto_number"):
        return None
    current = item.get("current") or {}
    current_auto = current.get("auto_number") if isinstance(current, dict) else None
    if current_auto == target.get("auto_number"):
        return None
    return {"allow_numeric": not bool(current_auto)}


def reference_blocks(items: list[dict[str, Any]]) -> list[list[dict[str, Any]]]:
    """按 para_index 连续性切分需要自动编号的参考文献条目块。"""
    blocks: list[list[dict[str, Any]]] = []
    current: list[dict[str, Any]] = []
    previous_index: int | None = None
    for item in items:
        target = item.get("target") or {}
        if item.get("role") != "reference_item" or not target.get("auto_number"):
            continue
        try:
            para_index = int(item["para_index"])
        except (KeyError, TypeError, ValueError):
            continue
        if current and previous_index is not None and para_index != previous_index + 1:
            blocks.append(current)
            current = []
        current.append(item)
        previous_index = para_index
    if current:
        blocks.append(current)
    return blocks


def reference_numbering_intents(
    plan_result: dict[str, Any],
    preset: dict[str, Any],
) -> list[dict[str, Any]]:
    """与载体无关的参考文献自动编号意图（连续块、是否需要改动、编号定义）。"""
    blocks = reference_blocks(plan_result.get("items") or [])
    role_specs = preset.get("roles") or {}
    role_spec = role_specs.get("reference_item") if isinstance(role_specs, dict) else None
    role_spec = role_spec if isinstance(role_spec, dict) else {}
    numbering = role_spec.get("numbering")
    numbering = numbering if isinstance(numbering, dict) else {}
    intents: list[dict[str, Any]] = []
    for block in blocks:
        first_target = block[0].get("target") or {}
        needs_change = not all(
            (item.get("current") or {}).get("auto_number") == (item.get("target") or {}).get("auto_number")
            for item in block
        )
        intents.append(
            {
                "items": block,
                "needs_change": needs_change,
                "format": str(first_target.get("auto_number") or "[%1]"),
                "level_text": str(numbering.get("format") or first_target.get("auto_number")),
                "start": int(numbering.get("start") or 1),
                "left_cm": first_target.get("left_cm"),
                "hanging_cm": first_target.get("hanging_cm"),
                "has_left_cm": "left_cm" in first_target,
                "has_hanging_cm": "hanging_cm" in first_target,
                "role_left_cm": role_spec.get("left_cm", 0.0),
                "role_hanging_cm": role_spec.get("hanging_cm", 0.0),
            }
        )
    return intents


def paragraph_font_size(target: dict[str, Any], current: Any) -> float:
    """段落字号：目标字号优先，其次当前状态字号，最后回退 12pt。"""
    current_size = current.get("size_pt") if isinstance(current, dict) else getattr(current, "size_pt", None)
    return float(target.get("size_pt") or current_size or 12)


def paragraph_intents(
    plan_result: dict[str, Any],
    preset: dict[str, Any],
    scope: str,
) -> list[dict[str, Any]]:
    """逐段描述字体/段落/关键词/引用上标/参考文献前缀等载体无关意图。"""
    if scope not in PARAGRAPH_SCOPES:
        return []
    role_specs = preset.get("roles") or {}
    intents: list[dict[str, Any]] = []
    for item in plan_result.get("items") or []:
        target = item.get("target") or {}
        role = item.get("role") or ""
        if not target or role == "skip":
            continue
        style_role = "reference_item" if role == "reference_continuation" else role
        role_spec = role_specs.get(style_role) if isinstance(role_specs, dict) else None
        role_spec = role_spec if isinstance(role_spec, dict) else {}
        current = item.get("current") or {}
        keyword_spans = item.get("keyword_spans") if scope in FONT_SCOPES else None
        intents.append(
            {
                "para_index": int(item["para_index"]),
                "role": role,
                "action": item.get("action"),
                "target": target,
                "current": current,
                "style_role": style_role,
                "style_name": role_spec.get("style_name"),
                "apply_style": bool(role_spec.get("apply_style", True)),
                "keyword_spans": keyword_spans or None,
                "citation_superscript": bool(target.get("citation_superscript")),
                "reference_prefix": reference_prefix_policy(item),
                "is_auto_reference": role == "reference_item" and bool(target.get("auto_number")),
            }
        )
    return intents


def table_intent(preset: dict[str, Any], scope: str) -> dict[str, Any] | None:
    """表格规范化意图：范围命中且预设声明非空 table 时返回该 spec。"""
    if scope not in TABLE_SCOPES:
        return None
    spec = preset.get("table") or {}
    if not isinstance(spec, dict) or not spec:
        return None
    return spec


def header_footer_intent(preset: dict[str, Any], scope: str) -> dict[str, Any]:
    """页面/页眉/页脚页码的载体无关意图描述。"""
    page = preset.get("page") or {}
    page = page if isinstance(page, dict) else {}
    header = preset.get("header")
    header = header if isinstance(header, dict) else None
    pn = preset.get("page_number")
    pn = pn if isinstance(pn, dict) and pn else None
    header_text = str(header.get("text") or "") if header is not None else ""
    header_font = (
        {k: header[k] for k in ("font_cn", "font_en", "size_pt", "bold") if k in header}
        if header is not None
        else {}
    )
    header_active = bool(
        header is not None
        and (
            header.get("text")
            or header.get("font_cn")
            or header.get("font_en")
            or (header.get("size_pt") is not None)
            or ("bold" in header and header.get("bold") is not None)
            or header.get("align")
        )
    )
    return {
        "page": page,
        "page_setup": bool(scope == "all" and page),
        "header": header,
        "header_active": header_active,
        "header_text": header_text,
        "header_font": header_font,
        "header_align": header.get("align") if header is not None else None,
        "page_number": pn,
        "page_number_position": str(pn.get("position") or "center") if pn is not None else "center",
        "page_number_font_en": pn.get("font_en") if pn is not None else None,
        "page_number_size_pt": pn.get("size_pt") if pn is not None else None,
        "page_number_format": str(pn.get("format") or "{PAGE}") if pn is not None else "{PAGE}",
        "process_header_footer": scope in HEADER_FOOTER_SCOPES,
    }
