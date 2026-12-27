from __future__ import annotations

import re
from typing import Any

from app.engine.para_state import ParagraphInfo
from app.rules.citations import CITATION_RE
from app.rules.roles import classify_paragraphs
from app.rules.spec import ROLE_LABELS

SCOPES = {"all", "font", "paragraph", "heading", "header_footer", "table"}

SCOPE_LABELS = {
    "all": "全部格式",
    "font": "字体",
    "paragraph": "段落",
    "heading": "标题层级",
    "header_footer": "页眉页脚",
    "table": "表格",
}

FONT_KEYS = ("font_cn", "font_en", "size_pt", "bold")
PARA_KEYS = (
    "align",
    "line_spacing",
    "first_line_chars",
    "left_chars",
    "right_chars",
    "hanging_chars",
    "left_cm",
    "hanging_cm",
    "space_before_pt",
    "space_after_pt",
    "space_before_lines",
    "space_after_lines",
    "page_break_before",
)
HEADING_ROLES = {"title", "heading1", "heading2", "heading3"}

FIELD_LABELS = {
    "font_cn": "中文字体",
    "font_en": "西文字体",
    "size_pt": "字号(pt)",
    "bold": "加粗",
    "align": "对齐",
    "line_spacing": "行距",
    "first_line_chars": "首行缩进(字符)",
    "left_chars": "左缩进(字符)",
    "right_chars": "右缩进(字符)",
    "hanging_chars": "悬挂缩进(字符)",
    "left_cm": "文本之前(cm)",
    "hanging_cm": "悬挂缩进(cm)",
    "auto_number": "自动编号",
    "citation_superscript": "引用上标",
    "space_before_pt": "段前(pt)",
    "space_after_pt": "段后(pt)",
    "space_before_lines": "段前(行)",
    "space_after_lines": "段后(行)",
    "page_break_before": "段前分页",
    "outline_level": "大纲级别",
}

ALIGN_LABELS = {"left": "左对齐", "center": "居中", "right": "右对齐", "justify": "两端对齐"}


def _pick_keys(spec: dict[str, Any], keys: tuple[str, ...]) -> dict[str, Any]:
    out = {k: spec[k] for k in keys if k in spec}
    # 行单位段距优先于磅值，避免同时对比 beforeLines 与 beforePt 造成读数口径不一致
    if "space_before_lines" in out:
        out.pop("space_before_pt", None)
    if "space_after_lines" in out:
        out.pop("space_after_pt", None)
    return out


def target_for_scope(role: str, role_spec: dict[str, Any], scope: str, in_table: bool = False) -> dict[str, Any]:
    if scope not in SCOPES:
        raise ValueError(f"不支持的范围: {scope}")
    if role == "skip" or not role_spec:
        return {}
    if scope == "font":
        return {} if in_table else _pick_keys(role_spec, FONT_KEYS)
    if scope == "paragraph":
        return {} if in_table else _pick_keys(role_spec, PARA_KEYS)
    if scope == "heading":
        if in_table:
            return {}
        if role in HEADING_ROLES or role == "body":
            return _pick_keys(role_spec, ("outline_level",))
        return {}
    if scope in ("header_footer", "table"):
        if scope == "table" and in_table:
            return _pick_keys(role_spec, FONT_KEYS + PARA_KEYS)
        return {}
    if in_table:
        return _pick_keys(role_spec, FONT_KEYS + PARA_KEYS)
    return _pick_keys(role_spec, FONT_KEYS + PARA_KEYS + ("outline_level",))


def has_keyword_style(target: dict[str, Any], role_spec: dict[str, Any]) -> bool:
    return "keyword_label_size_pt" in role_spec and target.get("size_pt") is not None


def keyword_spans(role_spec: dict[str, Any]) -> dict[str, dict[str, Any]] | None:
    if "keyword_label_size_pt" not in role_spec:
        return None
    label_font: dict[str, Any] = {}
    body_font: dict[str, Any] = {}
    for k in FONT_KEYS:
        if k in role_spec:
            body_font[k] = role_spec[k]
    label_font["font_cn"] = role_spec.get("keyword_label_font_cn", body_font.get("font_cn", "宋体"))
    label_font["font_en"] = role_spec.get("keyword_label_font_en", body_font.get("font_en", "Times New Roman"))
    label_font["size_pt"] = role_spec["keyword_label_size_pt"]
    if "keyword_label_bold" in role_spec:
        label_font["bold"] = role_spec["keyword_label_bold"]
    body_font["font_cn"] = role_spec.get("keyword_body_font_cn", body_font.get("font_cn", "宋体"))
    body_font["font_en"] = role_spec.get("keyword_body_font_en", body_font.get("font_en", "Times New Roman"))
    if "keyword_body_size_pt" in role_spec:
        body_font["size_pt"] = role_spec["keyword_body_size_pt"]
    if "keyword_body_bold" in role_spec:
        body_font["bold"] = role_spec["keyword_body_bold"]
    return {"label": label_font, "body": body_font}


def kw_check_needed(info: dict[str, Any], spans: dict[str, Any], label_chars: int, text: str) -> bool:
    label_spec = spans.get("label") or {}
    ki = info.get("keyword_label_info")
    if isinstance(ki, dict) and ki.get("size_pt") is not None:
        target_sz = float(label_spec.get("size_pt", 14))
        sz_ok = abs(float(ki["size_pt"]) - target_sz) <= 0.2
        bold_ok = bool(ki.get("bold")) == bool(label_spec.get("bold", True))
        return not (sz_ok and bold_ok)
    return True


def _num_eq(a: Any, b: Any, tol: float = 0.15) -> bool:
    if a is None or b is None or isinstance(a, bool) or isinstance(b, bool):
        return False
    try:
        return abs(float(a) - float(b)) <= tol
    except (TypeError, ValueError):
        return False


def values_equal(key: str, current: Any, target: Any) -> bool:
    if current is None:
        return False
    if key == "line_spacing":
        if not isinstance(current, dict) or not isinstance(target, dict):
            return False
        if current.get("type") != target.get("type"):
            return False
        ttype = target.get("type")
        if ttype == "exact":
            return _num_eq(current.get("pt"), target.get("pt"), 0.2)
        if ttype == "multiple":
            return _num_eq(current.get("value"), target.get("value"), 0.03)
        return True
    if key in ("size_pt", "space_before_pt", "space_after_pt"):
        return _num_eq(current, target, 0.15)
    if key in ("space_before_lines", "space_after_lines"):
        return _num_eq(current, target, 0.03)
    if key == "page_break_before":
        return bool(current) == bool(target)
    if key in ("first_line_chars", "left_chars", "right_chars", "hanging_chars"):
        return _num_eq(current, target, 0.05)
    if key in ("left_cm", "hanging_cm"):
        return _num_eq(current, target, 0.02)
    if key == "citation_superscript":
        return bool(current) == bool(target)
    if key == "bold":
        return bool(current) == bool(target)
    if key == "outline_level":
        try:
            return int(current) == int(target)
        except (TypeError, ValueError):
            return False
    return str(current) == str(target)


def _fmt_value(key: str, value: Any) -> str:
    if key == "bold":
        return "加粗" if value else "不加粗"
    if key == "align":
        return ALIGN_LABELS.get(str(value), str(value))
    if key == "line_spacing" and isinstance(value, dict):
        t = value.get("type")
        if t == "exact":
            return f"固定值 {value.get('pt')} 磅"
        if t == "multiple":
            return f"{value.get('value')} 倍行距"
        return "单倍行距"
    if key == "outline_level":
        return "正文文本" if int(value) == 10 else f"{int(value)} 级"
    if key == "page_break_before":
        return "开启" if value else "关闭"
    if key in ("left_cm", "hanging_cm"):
        return f"{float(value):.2f}cm"
    if key == "citation_superscript":
        return "上标" if value else "非上标"
    return str(value)


def diff_states(current: dict[str, Any], target: dict[str, Any]) -> list[str]:
    diffs: list[str] = []
    for key, tval in target.items():
        cval = current.get(key)
        if not values_equal(key, cval, tval):
            label = FIELD_LABELS.get(key, key)
            cur_txt = "未知" if cval is None else _fmt_value(key, cval)
            diffs.append(f"{label}: {cur_txt} → {_fmt_value(key, tval)}")
    return diffs


def build_plan_items(
    infos: list[ParagraphInfo],
    preset: dict[str, Any],
    scope: str = "all",
    overrides: dict[Any, str] | None = None,
) -> dict[str, Any]:
    if scope not in SCOPES:
        raise ValueError(f"不支持的范围: {scope}")
    preset_roles = preset.get("roles") or {}
    citations = preset.get("citations") or {}
    citation_roles = set(citations.get("roles") or [])
    guesses = classify_paragraphs(infos)
    normalized_overrides: dict[int, str] = {}
    for k, v in (overrides or {}).items():
        try:
            normalized_overrides[int(k)] = str(v)
        except (TypeError, ValueError):
            continue

    items: list[dict[str, Any]] = []
    summary = {
        "para_total": len(infos),
        "to_change": 0,
        "already_ok": 0,
        "skipped": 0,
        "uncertain": 0,
        "scope": scope,
    }

    for info, guess in zip(infos, guesses):
        idx = int(info["para_index"])
        in_table = bool(info.get("in_table"))
        raw_text = info.get("text") or ""
        is_row_end_marker = in_table and not raw_text.replace("\r", "").replace("\x07", "").strip()
        uncertain = bool(guess["uncertain"])
        reason = guess["reason"]
        if in_table:
            role = "table_text"
            uncertain = False
            reason = "表格内段落"
        else:
            role = guess["role"]

        if idx in normalized_overrides:
            role = normalized_overrides[idx]
            uncertain = False
            reason = "用户手动指定角色"

        role_spec = preset_roles.get("reference_item" if role == "reference_continuation" else role)
        if not isinstance(role_spec, dict):
            role_spec = {}
        target = target_for_scope(role, role_spec, scope, in_table=in_table)
        if is_row_end_marker:
            target = {}
        if target and scope in ("all", "paragraph") and role == "reference_item":
            numbering = role_spec.get("numbering")
            if isinstance(numbering, dict) and numbering.get("format"):
                target["auto_number"] = str(numbering["format"])
        if (
            target
            and citations.get("superscript")
            and scope in ("all", "font")
            and role in citation_roles
            and role != "reference_continuation"
            and CITATION_RE.search(raw_text)
        ):
            target["citation_superscript"] = True

        if not target:
            action = "skip"
            diffs: list[str] = []
        else:
            diffs = diff_states(info.get("current") or {}, target)
            action = "apply" if diffs else "already_ok"

        spans = keyword_spans(role_spec) if target and scope in ("all", "font") and not in_table else None
        kw_label_len = 0
        text = info.get("text") or ""
        if spans:
            m = re.match(r"^\s*(关键词|关键字|Keywords?|KEYWORDS?\s*:?)\s*[:：]?", text)
            kw_label_len = len(m.group(0)) if m else (5 if role == "keywords_en" else 3)
            target = {k: v for k, v in target.items() if k not in ("size_pt", "bold")}
            diffs = diff_states(info.get("current") or {}, target)
            if kw_check_needed(info, spans, kw_label_len, text):
                diffs.append("关键词标签与词内容分段字号/加粗局部规范化")
            action = "apply" if diffs else "already_ok"
        item = {
            "para_index": idx,
            "text_preview": text[:40],
            "role": role,
            "role_label": ROLE_LABELS.get(role, role),
            "uncertain": uncertain,
            "reason": reason,
            "current": {k: (info.get("current") or {}).get(k) for k in target},
            "target": target,
            "diffs": diffs,
            "action": action,
            "fingerprint": [idx, text[:20]],
        }
        if spans:
            item["keyword_spans"] = {"spans": spans, "label_chars": kw_label_len}
        items.append(item)
        summary[{"apply": "to_change", "already_ok": "already_ok", "skip": "skipped"}[action]] += 1
        if uncertain:
            summary["uncertain"] += 1

    return {
        "scope": scope,
        "para_count": len(infos),
        "fingerprints": [it["fingerprint"] for it in items],
        "items": items,
        "summary": summary,
    }


