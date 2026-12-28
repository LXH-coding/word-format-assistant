from __future__ import annotations

import copy
import re
from typing import Any

from lxml import etree

from app.engine.docx_package import DocxPackage, PackageXml, _read_xml_part
from app.engine.docx_read import _paragraph_runs, _paragraph_text, _run_text
from app.engine.docx_xml import (
    ALIGN_TO_JC,
    FOOTER_CONTENT_TYPE,
    FOOTER_REL_TYPE,
    HEADER_CONTENT_TYPE,
    HEADER_REL_TYPE,
    MARGIN_FIELDS,
    NS,
    PAPER_TWIPS,
    PPR_ORDER,
    R,
    R_NS,
    RPR_ORDER,
    SECTPR_ORDER,
    TBLBORDERS_ORDER,
    TBLPR_ORDER,
    TCBORDERS_ORDER,
    TCPR_ORDER,
    TRPR_ORDER,
    W,
    W_NS,
    XML_NS,
    FileApplyError,
    _TEXT_RUN_CHILD_TAGS,
    _cm_to_twips,
    _ensure_child,
    _ensure_ppr,
    _ensure_rpr,
    _ensure_tblpr,
    _ensure_tcpr,
    _ensure_trpr,
    _insert_ordered,
    _local_name,
    _nearest_paragraph,
    _xml_bytes,
)
from app.engine.plan import FONT_KEYS
from app.rules.citations import citation_spans
from app.rules.roles import match_reference_label_prefix

_HF_PART_RE = re.compile(r"^word/(header|footer)(\d+)\.xml$", re.IGNORECASE)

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


def _apply_page_setup(document_root: etree._Element, page: dict[str, Any]) -> bool:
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


def _apply_header_part(root: etree._Element, intent: dict[str, Any]) -> None:
    desired = intent["header_text"].strip()
    for child in list(root):
        if isinstance(child.tag, str) and not child.tag.endswith("}extLst"):
            root.remove(child)
    paragraph = _append_hf_paragraph(root)
    align = str(intent["header_align"] or "")
    if align:
        _set_paragraph_alignment(paragraph, align)
    target: dict[str, Any] = {}
    header_font = intent["header_font"]
    for key in ("font_cn", "font_en", "size_pt", "bold"):
        if key in header_font and header_font[key] is not None:
            target[key] = header_font[key]
    _append_text_run(paragraph, desired, target)


def _apply_footer_part(root: etree._Element, intent: dict[str, Any]) -> None:
    position = intent["page_number_position"]
    align = {"left": "left", "center": "center", "right": "right", "outside": "right"}.get(position, "center")
    target: dict[str, Any] = {}
    if intent["page_number_font_en"]:
        target["font_en"] = intent["page_number_font_en"]
    if intent["page_number_size_pt"]:
        target["size_pt"] = intent["page_number_size_pt"]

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
    fmt = intent["page_number_format"]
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
    intent: dict[str, Any],
) -> tuple[int, bool]:
    touched = 0
    document_dirty = False
    header = intent["header"]
    if header is not None and intent["header_text"].strip():
        parts, dirty = _prepare_hf_parts(
            pkg, editor, document_root, "header", "headerReference", HEADER_REL_TYPE, HEADER_CONTENT_TYPE
        )
        document_dirty = document_dirty or dirty
        for part in parts:
            existing = _read_xml_part(pkg, part) if pkg.has(part) and part in pkg.name_set else None
            root = _hf_xml_root("hdr", existing)
            _apply_header_part(root, intent)
            pkg.set_part(part, _xml_bytes(root))
            touched += 1
    elif header is not None and (
        any(
            intent["header_font"].get(key) is not None
            for key in ("font_cn", "font_en", "size_pt", "bold")
        )
        or intent["header_align"]
    ):
        # 仅规范已有非空页眉的字体/加粗/对齐，不强行覆盖学校名称
        for part in sorted(n for n in pkg.name_set if n.startswith("word/header") and n.endswith(".xml")):
            existing = _read_xml_part(pkg, part)
            if existing is None:
                continue
            root = _hf_xml_root("hdr", existing)
            text_target = intent["header_font"]
            touched_part = False
            for p_el in root.findall(".//" + W + "p"):
                runs = _paragraph_runs(p_el)
                if not "".join(_run_text(r) for r in runs).strip():
                    continue
                if intent["header_align"]:
                    _set_paragraph_alignment(p_el, str(intent["header_align"]))
                for r in runs:
                    _apply_run_font(r, text_target)
                touched_part = True
            if touched_part:
                pkg.set_part(part, _xml_bytes(root))
                touched += 1
                document_dirty = True

    if intent["page_number"] is not None:
        parts, dirty = _prepare_hf_parts(
            pkg, editor, document_root, "footer", "footerReference", FOOTER_REL_TYPE, FOOTER_CONTENT_TYPE
        )
        document_dirty = document_dirty or dirty
        for part in parts:
            existing = _read_xml_part(pkg, part) if pkg.has(part) and part in pkg.name_set else None
            root = _hf_xml_root("ftr", existing)
            _apply_footer_part(root, intent)
            pkg.set_part(part, _xml_bytes(root))
            touched += 1
    return touched, document_dirty


def _inspect_page_changes(document_root: etree._Element, page: dict[str, Any]) -> list[str]:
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
    intent: dict[str, Any],
) -> list[str]:
    changes: list[str] = []
    header = intent["header"]
    if header is not None and intent["header_text"].strip():
        desired = intent["header_text"].strip()
        refs_ready = _hf_default_refs_ready(pkg, editor, document_root, "headerReference", HEADER_REL_TYPE)
        parts = _existing_hf_parts(pkg, editor, document_root, "header", "headerReference", HEADER_REL_TYPE)
        texts = [_hf_all_text(_read_xml_part(pkg, part)) for part in parts]
        if not refs_ready or not texts:
            changes.append(f"页眉文字：（空） → {desired[:20]}")
        elif not all(text == desired for text in texts):
            current = next((text for text in texts if text != desired), texts[0])
            changes.append(f"页眉文字：{current[:20] or '（空）'} → {desired[:20]}")

    if intent["page_number"] is not None:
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

