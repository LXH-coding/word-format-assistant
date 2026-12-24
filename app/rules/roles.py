from __future__ import annotations

import re
from typing import Any

from app.rules.spec import ROLES, ROLE_LABELS

__all__ = ["ROLES", "ROLE_LABELS", "classify_paragraphs", "classify_text"]

_RE_CN_H1 = re.compile(r"^[一二三四五六七八九十百]+、")
_RE_CN_H2 = re.compile(r"^[（(][一二三四五六七八九十百]+[）)]")
_RE_NUM_H3 = re.compile(r"^\d{1,2}[\.、](?!\d)\s*")
_RE_LIST_NUM = re.compile(r"^[（(]\d+[）)]\s*")
_RE_CHAPTER = re.compile(r"^第[一二三四五六七八九十百零\d]+[章节篇]")
_RE_DEC3 = re.compile(r"^\d+\.\d+\.\d+(?:\s|$|[^\d.])")
_RE_DEC2 = re.compile(r"^\d+\.\d+(?:\s|$|[^\d.])")
_RE_FIG_CAP = re.compile(r"^(图|Figure|FIG\.?)\s*\d+", re.IGNORECASE)
_RE_TBL_CAP = re.compile(r"^(表|Table)\s*\d+", re.IGNORECASE)
_RE_REF_ITEM = re.compile(r"^\s*\[\d+\]")
_RE_DATE = re.compile(r"^\d{4}年\s*\d{1,2}月\s*\d{1,2}日$")
_RE_ATTACH = re.compile(r"^附件\s*[:：]?\s*\d*")
_RE_BULLET = re.compile(r"^[•●○▪◆·]\s+")
_RE_HEADING_STYLE = re.compile(r"^(?:heading|标题)\s*([1-3])$", re.IGNORECASE)


def _clean(text: str) -> str:
    return (text or "").replace("\r", "").replace("\x07", "").strip()


def classify_text(
    text: str,
    *,
    is_first_nonempty: bool = False,
    in_references: bool = False,
    style_name: str = "",
    align: str = "",
    near_end: bool = False,
) -> tuple[str, bool, str]:
    t = _clean(text)
    if not t:
        return "skip", False, "空段落"

    if in_references and _RE_REF_ITEM.match(t):
        return "reference_item", False, "参考文献编号"

    if _RE_CHAPTER.match(t) and len(t) <= 60:
        return "heading1", False, "「第X章」章节编号"
    if _RE_DEC3.match(t) and len(t) <= 60:
        return "heading3", len(t) > 45 or t.endswith("。"), "三级数字编号"
    if _RE_DEC2.match(t) and len(t) <= 60 and not t.endswith("。"):
        return "heading2", len(t) > 40, "二级数字编号"
    if _RE_CN_H1.match(t) and len(t) <= 60:
        return "heading1", t.endswith("。") or len(t) > 40, "公文一级编号「一、」"
    if _RE_CN_H2.match(t) and len(t) <= 60:
        return "heading2", t.endswith("。") or len(t) > 40, "公文二级编号「（一）」"
    if _RE_LIST_NUM.match(t):
        return "list_item", False, "带括号数字列表编号"
    if _RE_NUM_H3.match(t):
        if len(t) <= 40 and not t.endswith("。"):
            return "heading3", True, "「1.」短行：可能是三级标题或列表项"
        return "list_item", True, "数字编号长句，按列表项处理"
    if _RE_BULLET.match(t):
        return "list_item", True, "项目符号开头"

    if _RE_FIG_CAP.match(t) and len(t) <= 90:
        return "caption_figure", False, "图题编号"
    if _RE_TBL_CAP.match(t) and len(t) <= 90:
        return "caption_table", False, "表题编号"

    if t in ("参考文献", "References", "REFERENCES") or _RE_CN_H1.match(t) and "参考文献" in t and len(t) <= 12:
        return "heading1", False, "参考文献标题"

    if _RE_DATE.match(t):
        return "date", False, "成文日期格式"
    if _RE_ATTACH.match(t) and len(t) <= 50 and not t.endswith("。"):
        return "attachment", len(t) > 20, "附件说明"

    hs = _RE_HEADING_STYLE.match(style_name.strip()) if style_name else None
    if hs:
        return f"heading{hs.group(1)}", False, f"当前样式为 {style_name}"
    if style_name in ("Title", "标题"):
        return "title", False, "当前样式为标题样式"
    if style_name in ("Caption", "题注"):
        return "caption_table", True, "当前样式为题注（图题/表题待确认）"

    if is_first_nonempty and len(t) <= 45 and not t.endswith("。"):
        return "title", False, "首个短行且无句号"

    if align == "right" and near_end and len(t) <= 30 and not t.endswith("。"):
        return "signature", True, "文末居右短行，可能是落款"
    if near_end and len(t) <= 26 and not t.endswith(("。", "；", "，")) and re.search(r"(公司|单位|部门|中心|大学|学院|委员会|集团)$", t):
        return "signature", True, "文末单位名称短行，可能是落款"

    if len(t) <= 24 and not t.endswith("。") and align == "center":
        return "heading1", True, "居中的短行，可能是标题"

    return "body", False, "默认正文"


def classify_paragraphs(items: list[dict[str, Any]]) -> list[dict[str, Any]]:
    nonempty_indices = [i for i, it in enumerate(items) if _clean(it.get("text", ""))]
    first_nonempty = nonempty_indices[0] if nonempty_indices else -1
    last_few = set(nonempty_indices[-4:])
    in_refs = False
    out: list[dict[str, Any]] = []
    for i, it in enumerate(items):
        text = it.get("text", "")
        t = _clean(text)
        if in_refs and (_RE_CHAPTER.match(t) or (_RE_CN_H1.match(t) and "参考文献" not in t) or _RE_DEC2.match(t) and "参考文献" not in t):
            in_refs = False
        role, uncertain, reason = classify_text(
            text,
            is_first_nonempty=(i == first_nonempty),
            in_references=in_refs,
            style_name=it.get("style_name", "") or "",
            align=(it.get("current") or {}).get("align") or "",
            near_end=(i in last_few),
        )
        if role == "heading1" and t.strip() in ("参考文献", "References", "REFERENCES"):
            in_refs = True
        elif in_refs and role in ("body", "list_item") and t and not t.endswith(".") and len(t) < 40:
            uncertain = True
            role = "reference_item"
            reason = "参考文献区块内的条目"
        out.append({"role": role, "uncertain": bool(uncertain), "reason": reason})
    return out
