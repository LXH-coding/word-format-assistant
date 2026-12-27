from __future__ import annotations

import copy
import re
from typing import Any

from lxml import etree

from app.engine.docx_xml import JC_TO_ALIGN, W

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

