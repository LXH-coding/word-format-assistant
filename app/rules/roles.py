from __future__ import annotations

import re
from typing import Any

from app.rules.citations import CITATION_RE
from app.rules.spec import ROLES, ROLE_LABELS

__all__ = [
    "ROLES",
    "ROLE_LABELS",
    "REFERENCE_END_PREFIXES",
    "classify_paragraphs",
    "classify_paragraphs_detailed",
    "classify_text",
    "ReferenceSectionTracker",
    "is_reference_list_string",
    "is_reference_title",
    "match_reference_label_prefix",
    "reference_end_hit",
    "reference_section_exit_reason",
    "reference_title_variant",
]

_RE_CN_H1 = re.compile(r"^[一二三四五六七八九十百]+、")
_RE_CN_H2 = re.compile(r"^[（(][一二三四五六七八九十百]+[）)]")
_RE_NUM_H3 = re.compile(r"^\d{1,2}[\.、](?!\d)\s*")
_RE_LIST_NUM = re.compile(r"^[（(]\d+[）)]\s*")
_RE_CHAPTER = re.compile(r"^第[一二三四五六七八九十百零\d]+[章节篇]")
_RE_DEC3 = re.compile(r"^\d+\.\d+\.\d+(?:\s|$|[^\d.])")
_RE_DEC2 = re.compile(r"^\d+\.\d+(?:\s|$|[^\d.])")
_RE_FIG_CAP = re.compile(r"^(图|Figure|FIG\.?)\s*\d+", re.IGNORECASE)
_RE_TBL_CAP = re.compile(r"^(表|Table)\s*\d+", re.IGNORECASE)
_RE_REF_ITEM = re.compile(r"^\s*[\[［]\s*\d+\s*[\]］]")
_RE_REF_BRACKET = re.compile(r"^\s*[\[［]\s*(\d+)\s*[\]］]")
_RE_REF_NUM = re.compile(r"^\s*(\d+)\s*(?:[.．](?!\d)|、)\s*")
_RE_REF_LABEL_PREFIX = re.compile(r"^\s*[\[［]\s*\d+\s*[\]］][\s\u3000]*")
_RE_REF_NUM_PREFIX = re.compile(r"^\s*\d+\s*(?:[.．](?!\d)|、)[\s\u3000]*")
_RE_REF_TITLE_PREFIX = re.compile(
    r"^(?:第[一二三四五六七八九十百零〇\d]+[章节篇]"
    r"|[一二三四五六七八九十百]+[、.．]"
    r"|[（(][一二三四五六七八九十百\d]+[）)]"
    r"|\d+(?:[.．]\d+)*[、.．]?"
    r"|chapter\d+|section\d+)$",
    re.IGNORECASE,
)
_RE_HEADING1_STYLE = re.compile(r"^(?:heading|标题)\s*1$", re.IGNORECASE)
_RE_CITATION_TYPE = re.compile(r"\[(?:EB/OL|DB/OL|J/OL|M/OL|C/OL|D/OL|J|M|D|C|N|P|R|S|G|A|Z)\]", re.IGNORECASE)
_RE_DOI = re.compile(r"(?:^|[\s(（])10\.\d{4,9}/")
_RE_SENTENCE_END = re.compile(r"[.。．!?！？]\s*$")
_RE_REF_AUTHOR_START = re.compile(
    r"^(?:"
    r"[\u4e00-\u9fff]{2,8}(?:[，,、]\s*[\u4e00-\u9fff]{2,8})*\s*[.．]"
    r"|[A-Z][A-Za-z\u00C0-\u024F'’\-]+(?:\s*,?\s*(?:[A-Z]\.?|&|and|[A-Z][A-Za-z\u00C0-\u024F'’\-]+))*[.,]"
    r")"
)

REFERENCE_END_PREFIXES = (
    "致谢",
    "附录",
    "攻读学位期间",
    "Acknowledgements",
    "Acknowledgments",
    "Appendix",
)
_RE_DATE = re.compile(r"^\d{4}年\s*\d{1,2}月\s*\d{1,2}日$")
_RE_ATTACH = re.compile(r"^附件\s*[:：]?\s*\d*")
_RE_BULLET = re.compile(r"^[•●○▪◆·]\s+")
_RE_HEADING_STYLE = re.compile(r"^(?:heading|标题)\s*([1-3])$", re.IGNORECASE)
_RE_TOC_STYLE = re.compile(r"^(?:toc\s*[1-9]|目录\s*[1-9]?)$", re.IGNORECASE)
_RE_TOC_TEXT = re.compile(r"(?:\.{3,}|…{2,}|\t)\s*\d{1,4}$")
_RE_KW_CN = re.compile(r"^(关键词|关键字)\s*[:：]")
_RE_KW_EN = re.compile(r"^(Keywords?|KEYWORDS?)\s*[:：]")
_RE_SOURCE_NOTE = re.compile(r"^(数据来源|资料来源|注)\s*[:：]")
_RE_EN_CAPTION_FIG = re.compile(r"^(图|Figure|FIG\.?)\s*\d+[\.-]\d+", re.IGNORECASE)
_RE_EN_CAPTION_TBL = re.compile(r"^(表|Table)\s*\d+[\.-]\d+", re.IGNORECASE)

_H1_STANDALONE = {
    "摘要",
    "abstract",
    "目录",
    "绪论",
    "结论",
    "致谢",
    "附录",
    "引言",
    "前言",
}


def _clean(text: str) -> str:
    return (text or "").replace("\r", "").replace("\x07", "").strip()


def _strip_ws(text: str) -> str:
    return re.sub(r"\s+", "", text or "")


def _normalize_reference_title(text: str) -> str:
    return _strip_ws(text).rstrip(":：")


def is_reference_title(text: str) -> bool:
    s = _normalize_reference_title(text)
    if not s:
        return False
    low = s.casefold()
    if s == "参考文献" or low == "references":
        return True
    for tail in ("参考文献", "references"):
        tail_low = tail.casefold()
        if low.endswith(tail_low) and len(low) > len(tail_low):
            prefix = s[: len(s) - len(tail)]
            if _RE_REF_TITLE_PREFIX.match(prefix):
                return True
    return False


def reference_title_variant(text: str) -> bool:
    s = _normalize_reference_title(text)
    if not s or not is_reference_title(text):
        return False
    return s != "参考文献" and s.casefold() != "references"


def reference_end_hit(text: str) -> str | None:
    s = _strip_ws(text)
    if not s:
        return None
    low = s.casefold()
    for prefix in REFERENCE_END_PREFIXES:
        key = prefix.casefold()
        if low == key or low.startswith(key):
            return prefix
    return None


def _looks_like_reference_entry(text: str) -> bool:
    if _RE_CITATION_TYPE.search(text) or _RE_DOI.search(text) or _RE_REF_AUTHOR_START.match(text):
        return True
    # 以章节/公文编号或 x.y 开头的书目条目：含著录标点/年份时不当标题处理
    if _RE_CHAPTER.match(text) or _RE_CN_H1.match(text) or _RE_DEC2.match(text):
        if re.search(r"[.．,，:：;；\[\]［］]|(?:19|20)\d{2}", text):
            return True
    return False


def match_reference_label_prefix(text: str, *, allow_numeric: bool = True) -> str | None:
    """匹配段首参考文献手工编号前缀（含标记后的空白），返回原样前缀或 None。

    方括号形式 `[n]` / `［ n ］` 始终匹配；`n.` / `n、` 仅在 allow_numeric=True 时匹配，
    且 `2020.` 这类小数点后接数字的年份不当作编号。
    """
    raw = text or ""
    match = _RE_REF_LABEL_PREFIX.match(raw)
    if match is None and allow_numeric:
        match = _RE_REF_NUM_PREFIX.match(raw)
    return match.group(0) if match else None


def is_reference_list_string(text: str) -> bool:
    """判断 Word/WPS ListString 是否已是 `[n]` 形式的参考文献编号。"""
    return bool(_RE_REF_ITEM.match(text or ""))


def _parse_reference_marker(text: str) -> tuple[str, int, bool] | None:
    m = _RE_REF_BRACKET.match(text)
    if m:
        rest = text[m.end():]
        return "bracket", int(m.group(1)), not rest.strip(" \t\u3000.．。:：")
    m = _RE_REF_NUM.match(text)
    if m:
        rest = text[m.end():]
        return "num", int(m.group(1)), not rest.strip(" \t\u3000.．。:：")
    return None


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

    # 封面元信息标签（分类号/学校代码/密级/UDC）不作为论文标题或正文套用封面大标题
    if re.match(r"^(分类号|学校代码|密级|UDC)\b|^学校代码\s*\d|^密级\s*$", t) and len(t) <= 45:
        return "cover_cn_info", True, "封面分类号/学校代码等元信息行"

    if in_references and is_reference_list_string(t):
        return "reference_item", False, "参考文献编号"

    if is_reference_title(t):
        return "heading1", False, "参考文献标题（变体）" if reference_title_variant(t) else "参考文献标题"

    compact_t = t.replace(" ", "")
    if compact_t in _H1_STANDALONE and len(t) <= 20:
        return "heading1", False, "论文固定部分标题"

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

    if _RE_KW_CN.match(t) and len(t) <= 200:
        return "keywords_cn", False, "中文关键词行"
    if _RE_KW_EN.match(t) and len(t) <= 260:
        return "keywords_en", False, "英文关键词行"
    if _RE_SOURCE_NOTE.match(t) and len(t) <= 120:
        return "source_note", False, "图表来源/注释"

    if _RE_TOC_TEXT.search(t) and len(t) <= 120:
        return "toc_item", False, "含前导点/制表符与页码的目录条目"
    if _RE_FIG_CAP.match(t) and len(t) <= 90:
        return "caption_figure", False, "图题编号"
    if _RE_TBL_CAP.match(t) and len(t) <= 90:
        return "caption_table", False, "表题编号"

    if _RE_DATE.match(t):
        return "date", False, "成文日期格式"
    if _RE_ATTACH.match(t) and len(t) <= 50 and not t.endswith("。"):
        return "attachment", len(t) > 20, "附件说明"

    hs = _RE_HEADING_STYLE.match(style_name.strip()) if style_name else None
    if hs:
        return f"heading{hs.group(1)}", False, f"当前样式为 {style_name}"
    if style_name in ("Title", "标题") and not CITATION_RE.search(t):
        return "title", False, "当前样式为标题样式"
    if style_name in ("Caption", "题注"):
        return "caption_table", True, "当前样式为题注（图题/表题待确认）"
    if style_name == "图标题":
        return "caption_figure", False, "当前样式为图标题"
    if style_name == "表标题":
        return "caption_table", False, "当前样式为表标题"
    if style_name == "数据来源":
        return "source_note", False, "当前样式为数据来源"
    if _RE_TOC_STYLE.match(style_name.strip()):
        return "toc_item", False, f"当前样式为 {style_name}"

    if (
        is_first_nonempty
        and len(t) <= 45
        and not t.endswith("。")
        and not CITATION_RE.search(t)
    ):
        return "title", False, "首个短行且无句号"

    if align == "right" and near_end and len(t) <= 30 and not t.endswith("。"):
        return "signature", True, "文末居右短行，可能是落款"
    if near_end and len(t) <= 26 and not t.endswith(("。", "；", "，")) and re.search(r"(公司|单位|部门|中心|大学|学院|委员会|集团)$", t):
        return "signature", True, "文末单位名称短行，可能是落款"

    if len(t) <= 24 and not t.endswith("。") and align == "center":
        return "heading1", True, "居中的短行，可能是标题"

    return "body", False, "默认正文"


def reference_section_exit_reason(
    text: str,
    *,
    style_name: str = "",
    outline_level: Any = None,
) -> str | None:
    """参考文献区退出判定；不因 DOI / 第… / 一、 / x.y 开头本身退出。"""
    t = _clean(text)
    if not t:
        return None
    hit = reference_end_hit(t)
    if hit:
        return f"结束词「{hit}」"
    if style_name and _RE_HEADING1_STYLE.match(style_name.strip()):
        return f"Heading 1 样式（{style_name.strip()}）"
    if outline_level is not None:
        try:
            if int(outline_level) == 1:
                return "大纲级别 1"
        except (TypeError, ValueError):
            pass
    if is_reference_title(t):
        return None
    if _looks_like_reference_entry(t):
        return None
    role, _uncertain, _reason = classify_text(t, in_references=False, style_name="")
    if role == "heading1" and len(t) <= 30:
        return "一级标题"
    return None


class ReferenceSectionTracker:
    """参考文献区进入/退出状态机（唯一实现）。

    feed() 按段落顺序消费文本、样式名与大纲级别，返回 (是否处于参考文献区, 退出原因)：
    - 命中 is_reference_title() 时进入（或保持）区块；
    - 已在区块内、段落非空且命中 reference_section_exit_reason() 时退出；
    - ignore_in_table=True 时表格内段落不参与判定（批量链路跳过表格段落的口径）。
    """

    def __init__(self, *, ignore_in_table: bool = False) -> None:
        self.ignore_in_table = ignore_in_table
        self.in_section = False

    def feed(
        self,
        text: str,
        *,
        style_name: str = "",
        outline_level: Any = None,
        in_table: bool = False,
    ) -> tuple[bool, str | None]:
        if self.ignore_in_table and in_table:
            return self.in_section, None
        if is_reference_title(text):
            self.in_section = True
            return True, None
        if self.in_section and (text or "").strip():
            exit_reason = reference_section_exit_reason(
                text,
                style_name=style_name,
                outline_level=outline_level,
            )
            if exit_reason is not None:
                self.in_section = False
                return False, exit_reason
        return self.in_section, None


def _new_reference_state() -> dict[str, Any]:
    return {
        "numbered": False,
        "number_seen": False,
        "last_num": 0,
        "entry_started": False,
        "prev_text": "",
        "prev_marker_only": False,
    }


def _classify_reference_paragraph(
    t: str,
    it: dict[str, Any],
    index: int,
    state: dict[str, Any],
    meta: dict[str, Any],
    *,
    is_first_nonempty: bool,
    near_end: bool,
) -> dict[str, Any]:
    current = it.get("current") or {}
    style_name = (it.get("style_name") or "").strip()
    align = current.get("align") or ""
    auto_fmt = current.get("auto_number")
    marker = _parse_reference_marker(t)
    if marker is not None and marker[0] == "num" and not state["numbered"] and marker[1] != 1:
        # 编号区块尚未建立时，不把「2020.」这类年份/数字开头误当条目标记
        marker = None

    if marker is not None:
        kind, num, marker_only = marker
        if kind == "bracket":
            is_new = True
        elif state["numbered"]:
            is_new = num == state["last_num"] + 1
        else:
            is_new = num == 1
        if is_new:
            expected = state["last_num"] + 1
            if num != expected:
                if state["number_seen"]:
                    meta["jumps"].append(f"第 {index + 1} 段编号 {num} 不连续（前一条为 {state['last_num']}）")
                else:
                    meta["jumps"].append(f"第 {index + 1} 段编号 {num} 不是从 1 开始")
            state["numbered"] = True
            state["number_seen"] = True
            state["last_num"] = num
            state["entry_started"] = True
            state["prev_marker_only"] = marker_only
            state["prev_text"] = t
            meta["numbered"] = True
            meta["item_count"] += 1
            meta["numbered_item_count"] += 1
            meta["entries"].append(t)
            reason = "参考文献编号"
            if marker_only:
                reason += "（仅含编号，正文并入下一段）"
            return {"role": "reference_item", "uncertain": False, "reason": reason}
        # n. / n、 编号不连续：按续行并记为待核
        state["prev_marker_only"] = False
        state["prev_text"] = t
        meta["continuation_count"] += 1
        meta["suspect_continuations"].append(
            f"第 {index + 1} 段编号 {num} 与前一条不连续，按续行处理（待核）"
        )
        if meta["entries"]:
            meta["entries"][-1] = f"{meta['entries'][-1]} {t}".strip()
        return {
            "role": "reference_continuation",
            "uncertain": True,
            "reason": "参考文献续行（编号不连续，按续行处理）",
        }

    if isinstance(auto_fmt, str) and auto_fmt.strip():
        state["numbered"] = True
        state["number_seen"] = True
        state["last_num"] += 1
        state["entry_started"] = True
        state["prev_marker_only"] = False
        state["prev_text"] = t
        meta["numbered"] = True
        meta["item_count"] += 1
        meta["numbered_item_count"] += 1
        meta["entries"].append(t)
        return {"role": "reference_item", "uncertain": False, "reason": "参考文献编号（已有自动编号）"}

    if state["numbered"]:
        if state["prev_marker_only"]:
            meta["marker_only_merged"] += 1
        state["prev_marker_only"] = False
        state["prev_text"] = t
        meta["continuation_count"] += 1
        if meta["entries"]:
            meta["entries"][-1] = f"{meta['entries'][-1]} {t}".strip()
        return {"role": "reference_continuation", "uncertain": False, "reason": "参考文献续行（并入上一条）"}

    guessed_role, guessed_uncertain, guessed_reason = classify_text(
        t,
        is_first_nonempty=is_first_nonempty,
        in_references=False,
        style_name=style_name,
        align=align,
        near_end=near_end,
    )

    if not state["entry_started"]:
        if guessed_role in ("body", "list_item") and t and not t.endswith(".") and len(t) < 40:
            result = ("reference_item", True, "参考文献区块内的条目")
        elif guessed_role in ("body", "list_item") and t and len(t) >= 12:
            result = ("reference_item", True, "参考文献区块内的文献条目（未编号，含自动编号无前缀文本）")
        else:
            state["prev_text"] = t
            return {"role": guessed_role, "uncertain": bool(guessed_uncertain), "reason": guessed_reason}
        state["entry_started"] = True
        state["prev_marker_only"] = False
        state["prev_text"] = t
        meta["item_count"] += 1
        meta["unnumbered_item_count"] += 1
        meta["entries"].append(t)
        return {"role": result[0], "uncertain": result[1], "reason": result[2]}

    if _RE_SENTENCE_END.search(state["prev_text"]) and _RE_REF_AUTHOR_START.match(t):
        state["prev_marker_only"] = False
        state["prev_text"] = t
        meta["item_count"] += 1
        meta["unnumbered_item_count"] += 1
        meta["entries"].append(t)
        return {
            "role": "reference_item",
            "uncertain": True,
            "reason": "无编号参考文献条目（句末标点后作者样式开头）",
        }

    state["prev_marker_only"] = False
    state["prev_text"] = t
    meta["continuation_count"] += 1
    if meta["entries"]:
        meta["entries"][-1] = f"{meta['entries'][-1]} {t}".strip()
    return {"role": "reference_continuation", "uncertain": True, "reason": "无编号区块疑似续行（待核）"}


def classify_paragraphs_detailed(
    items: list[dict[str, Any]],
) -> tuple[list[dict[str, Any]], dict[str, Any]]:
    nonempty_indices = [i for i, it in enumerate(items) if _clean(it.get("text", ""))]
    # 封面预扫描：定位真正的中文论文主标题（避免分类号/学校代码成为 title）
    cover_prefix_blob = "".join(_clean(it.get("text", "")) for it in items[:25] if not it.get("in_table"))
    looks_like_cover = bool(
        re.search(r"(分类号|学校代码|密级\s*\n|硕士学位论文|博士学位论文|学位论文封面)", cover_prefix_blob)
    )
    cover_title_idx = -1
    cover_end_idx = 0
    if looks_like_cover:
        for idx, it in enumerate(items[:120]):
            t = _clean(it.get("text", ""))
            c = t.replace(" ", "")
            if not it.get("in_table") and (c == "摘要" or c == "目录" or _RE_CHAPTER.match(t) or c in ("绪论", "引言")):
                cover_end_idx = idx
                break
        if cover_end_idx <= 0 and items:
            cover_end_idx = min(40, len(items))
        best_score = 0
        for idx in nonempty_indices:
            if idx >= cover_end_idx:
                break
            it = items[idx]
            if it.get("in_table"):
                continue
            t = _clean(it.get("text", ""))
            c = t.replace(" ", "")
            if re.match(r"^(分类号|学校代码|密级|UDC)", t):
                continue
            if c in ("硕士学位论文", "博士学位论文", "专业学位", "全日制专业学位", "学位论文"):
                continue
            if re.search(r"[A-Za-z]{4,}", t):
                continue
            if t.endswith("。") or len(c) < 6 or len(c) > 48:
                continue
            score = len(c)
            if score > best_score:
                best_score = score
                cover_title_idx = idx

    first_nonempty = cover_title_idx if cover_title_idx >= 0 else (nonempty_indices[0] if nonempty_indices else -1)
    last_few = set(nonempty_indices[-4:])
    ref_tracker = ReferenceSectionTracker()
    in_cn_abstract = False
    in_en_abstract = False
    in_toc = False
    out: list[dict[str, Any]] = []
    ref_state = _new_reference_state()
    ref_info: dict[str, Any] = {
        "found": False,
        "title_index": None,
        "title_text": "",
        "title_variant": False,
        "end_index": None,
        "end_reason": "",
        "numbered": False,
        "item_count": 0,
        "numbered_item_count": 0,
        "unnumbered_item_count": 0,
        "continuation_count": 0,
        "marker_only_merged": 0,
        "jumps": [],
        "suspect_continuations": [],
        "entries": [],
    }
    for i, it in enumerate(items):
        text = it.get("text", "")
        t = _clean(text)
        compact_t = t.replace(" ", "")
        st_name = (it.get("style_name", "") or "").strip()
        in_table = bool(it.get("in_table"))
        current = it.get("current") or {}
        if not in_table and i < cover_end_idx and cover_end_idx > 0:
            if i == cover_title_idx:
                out.append({"role": "title", "uncertain": False, "reason": "封面中文主标题"})
                continue
            if t and not t.endswith("。"):
                # 封面固定标签行或封面居中/短字段行 → 封面学位信息，普通封面正文声明长句保持正文
                if compact_t in ("硕士学位论文", "博士学位论文", "全日制专业学位", "专业学位") or len(t) <= 32 or re.search(r"(导师|专业|学号|作者|日期|学院|代码|分类号|密级)", t):
                    out.append({"role": "cover_cn_info", "uncertain": True, "reason": "封面信息字段（可核对是否为英文信息或跳过）"})
                    continue

        was_in_refs = ref_tracker.in_section
        in_refs, exit_reason = ref_tracker.feed(
            text,
            style_name=st_name,
            outline_level=current.get("outline_level") if isinstance(current, dict) else None,
        )
        if was_in_refs:
            auto_fmt = current.get("auto_number") if isinstance(current, dict) else None
            has_auto_number = isinstance(auto_fmt, str) and bool(auto_fmt.strip())
            if exit_reason is not None:
                ref_info["end_index"] = i
                ref_info["end_reason"] = exit_reason
            elif t or has_auto_number:
                out.append(
                    _classify_reference_paragraph(
                        t,
                        it,
                        i,
                        ref_state,
                        ref_info,
                        is_first_nonempty=(i == first_nonempty),
                        near_end=(i in last_few),
                    )
                )
                continue

        # 目录区块优先处理，避免目录条目被识别成标题或正文
        if compact_t == "目录" and len(t) <= 6 and not in_table:
            in_toc = True
            in_cn_abstract = False
            in_en_abstract = False
            out.append({"role": "heading1", "uncertain": False, "reason": "目录标题"})
            continue
        if in_toc and not in_table and t:
            is_heading_leave = bool(_RE_CHAPTER.match(t) or st_name.lower() in ("heading 1", "标题 1", "heading 2", "标题 2"))
            has_page_no = bool(_RE_TOC_TEXT.search(t))
            is_toc_style = bool(_RE_TOC_STYLE.match(st_name))
            if is_toc_style or has_page_no or (not is_heading_leave and not t.endswith("。") and len(t) <= 50):
                if is_heading_leave and not (is_toc_style or has_page_no):
                    pass
                else:
                    out.append({"role": "toc_item", "uncertain": not (is_toc_style or has_page_no), "reason": "目录区块条目"})
                    continue
            in_toc = False

        role, uncertain, reason = classify_text(
            text,
            is_first_nonempty=(i == first_nonempty),
            in_references=in_refs,
            style_name=st_name,
            align=(current.get("align") or ""),
            near_end=(i in last_few),
        )
        if not in_table and role == "heading1" and compact_t == "摘要":
            in_cn_abstract = True
            in_en_abstract = False
        elif not in_table and role == "heading1" and compact_t.lower() == "abstract":
            in_cn_abstract = False
            in_en_abstract = True
        elif role == "heading1" or role == "title" or (role == "toc_item" and in_toc):
            if role != "toc_item":
                in_cn_abstract = False
                in_en_abstract = False

        if in_cn_abstract and t and role not in ("heading1", "title", "keywords_cn") and not it.get("in_table"):
            role, uncertain, reason = "abstract_cn_body", False, "中文摘要区块正文"
        elif in_en_abstract and t and role not in ("heading1", "title", "keywords_en") and not it.get("in_table"):
            role, uncertain, reason = "abstract_en_body", False, "英文摘要区块正文"

        if role == "heading1" and is_reference_title(t):
            ref_state = _new_reference_state()
            if not ref_info["found"]:
                ref_info["found"] = True
                ref_info["title_index"] = i
                ref_info["title_text"] = t
                ref_info["title_variant"] = reference_title_variant(t)
        out.append({"role": role, "uncertain": bool(uncertain), "reason": reason})

    if ref_tracker.in_section:
        ref_info["end_index"] = len(items)
        ref_info["end_reason"] = "文档末尾"
    return out, ref_info


def classify_paragraphs(items: list[dict[str, Any]]) -> list[dict[str, Any]]:
    return classify_paragraphs_detailed(items)[0]
