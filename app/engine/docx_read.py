from __future__ import annotations

import copy
import re
from typing import Any

from lxml import etree

from app.engine.docx_style import StyleResolver, _parse_ppr_element, _parse_rpr_element
from app.engine.docx_xml import (
    PARA_DEFAULTS,
    W,
    FileApplyError,
    _nearest_paragraph,
)
from app.engine.para_state import ParagraphInfo
from app.engine.plan import FONT_KEYS
from app.rules.citations import citation_spans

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
