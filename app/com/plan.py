from __future__ import annotations

import io
import re
import zipfile
from typing import Any

from lxml import etree

from app.com.connect import OfficeError, retry
from app.com.doc import ComParagraphStateReader, para_text
from app.engine.plan import build_plan_items
from app.engine.snapshot import flat_opc_to_docx_bytes
from app.rules.spec import get_installed_fonts, resolve_fonts

W_NS = "http://schemas.openxmlformats.org/wordprocessingml/2006/main"
W_NSMAP = {"w": W_NS}


def _table_needs_change(tbl: Any, table_spec: dict[str, Any]) -> bool:
    try:
        style = table_spec.get("style", "none")
        if style == "none":
            return False
        if table_spec.get("repeat_header", True) and not bool(tbl.Rows(1).HeadingFormat):
            return True
        b = tbl.Borders(-1)
        if int(b.LineStyle) == 0 and style in ("three_line", "grid"):
            return True
        if style == "three_line" and int(tbl.Borders(-6).LineStyle) != 0:
            return True
        if table_spec.get("row_height_min_mm"):
            target_pt = float(table_spec["row_height_min_mm"]) * 72.0 / 25.4
            for r in range(1, min(int(tbl.Rows.Count), 5) + 1):
                row = tbl.Rows(r)
                if abs(float(row.Height) - target_pt) > 1.5 or int(row.HeightRule) not in (0, 1):
                    return True
        return False
    except Exception:
        return False


def compute_plan(
    doc: Any,
    preset: dict[str, Any],
    scope: str = "all",
    overrides: dict[Any, str] | None = None,
    app: Any | None = None,
) -> dict[str, Any]:
    fonts = get_installed_fonts(app or doc.Application)
    resolved_preset, font_warnings = resolve_fonts(preset, fonts)
    infos = ComParagraphStateReader(
        doc,
        resolved_preset.get("roles") or {},
        citations=resolved_preset.get("citations"),
    ).read()
    result = build_plan_items(infos, resolved_preset, scope=scope, overrides=overrides)

    tables_total = 0
    tables_to_change = 0
    if scope in ("all", "table"):
        try:
            tables_total = int(doc.Tables.Count)
        except Exception:
            tables_total = 0
        table_spec = resolved_preset.get("table") or {}
        for i in range(1, tables_total + 1):
            try:
                tbl = retry(lambda idx=i: doc.Tables(idx), timeout=5, action="读取表格")
                if _table_needs_change(tbl, table_spec):
                    tables_to_change += 1
            except Exception:
                continue

    result["summary"]["tables_total"] = tables_total
    result["summary"]["tables_to_change"] = tables_to_change
    result["extra_changes"] = compute_extra_changes(doc, resolved_preset, scope)
    result["font_warnings"] = font_warnings
    return result


def _mm_to_pt(mm: float) -> float:
    return float(mm) * 72.0 / 25.4


def _pt_to_mm(pt: float) -> float:
    return float(pt) * 25.4 / 72.0


def compute_extra_changes(doc: Any, preset: dict[str, Any], scope: str) -> list[str]:
    if scope not in ("all", "header_footer"):
        return []
    changes: list[str] = []
    page = preset.get("page") or {}
    header = preset.get("header")
    pn = preset.get("page_number")

    xml_text = ""
    try:
        xml_text = str(doc.Content.WordOpenXML or "")
    except Exception:
        xml_text = ""
    if not xml_text:
        return changes

    try:
        docx_bytes = flat_opc_to_docx_bytes(xml_text)
    except Exception:
        return changes

    w_attr = lambda name: f"{{{W_NS}}}{name}"
    with zipfile.ZipFile(io.BytesIO(docx_bytes)) as zf:
        names = set(zf.namelist())
        try:
            root = etree.fromstring(zf.read("word/document.xml"))
        except Exception:
            return changes

        sect_prs = root.findall(".//w:sectPr", W_NSMAP)
        margin_map = [
            ("margin_top_mm", "top", "上边距"),
            ("margin_bottom_mm", "bottom", "下边距"),
            ("margin_left_mm", "left", "左边距"),
            ("margin_right_mm", "right", "右边距"),
            ("header_mm", "header", "页眉距边界"),
            ("footer_mm", "footer", "页脚距边界"),
        ]
        if sect_prs and scope == "all":
            pg_mar = sect_prs[0].find("w:pgMar", W_NSMAP)
            if pg_mar is not None:
                for key, attr, label in margin_map:
                    if key not in page:
                        continue
                    raw = pg_mar.get(w_attr(attr))
                    if raw is None:
                        continue
                    try:
                        cur_mm = int(raw) * 25.4 / 1440.0
                        if abs(cur_mm - float(page[key])) > 0.3:
                            changes.append(f"页面{label}: {cur_mm:.1f}mm → {float(page[key]):.1f}mm")
                    except (TypeError, ValueError):
                        continue

        if isinstance(header, dict) and header.get("text"):
            header_texts = []
            for name in sorted(names):
                if name.startswith("word/header") and name.endswith(".xml"):
                    try:
                        h_root = etree.fromstring(zf.read(name))
                        header_texts.append("".join(h_root.itertext()).strip())
                    except Exception:
                        continue
            cur_header = next((t for t in header_texts if t), "")
            if cur_header != str(header["text"]).strip():
                changes.append(f"页眉文字：{cur_header[:20] or '（空）'} → {str(header['text'])[:20]}")

        if isinstance(pn, dict) and pn:
            found_page = False
            for name in sorted(names):
                if name.startswith("word/footer") and name.endswith(".xml"):
                    try:
                        f_root = etree.fromstring(zf.read(name))
                    except Exception:
                        continue
                    instrs = [el.text or "" for el in f_root.findall(".//w:instrText", W_NSMAP)]
                    instrs += [el.get(w_attr("instr")) or "" for el in f_root.findall(".//w:fldSimple", W_NSMAP)]
                    for instr in instrs:
                        tokens = re.findall(r"[A-Za-z]+", instr.upper())
                        if "PAGE" in tokens:
                            found_page = True
                            break
                    if found_page:
                        break
            if not found_page:
                changes.append("页脚页码：未检测到页码域 → 插入页码域")
    return changes


def verify_fingerprints(doc: Any, plan_result: dict[str, Any]) -> None:
    expected_count = int(plan_result.get("para_count", -1))
    try:
        current_count = int(doc.Paragraphs.Count)
    except Exception as exc:
        raise OfficeError("无法读取当前段落数量进行指纹校验") from exc
    if expected_count >= 0 and current_count != expected_count:
        raise OfficeError(
            f"文档在生成清单后已被修改（段落数 {expected_count} → {current_count}），请重新生成清单后再应用"
        )

    paragraphs = doc.Paragraphs
    for idx, first20 in plan_result.get("fingerprints") or []:
        if int(idx) > current_count:
            raise OfficeError("文档段落位置已变化，请重新生成清单后再应用")
        para = retry(lambda i=int(idx): paragraphs(i), action="复核段落指纹")
        actual = para_text(para)[:20]
        if actual != first20:
            raise OfficeError(f"第 {idx} 段内容在生成清单后已变化，请重新生成清单后再应用")
