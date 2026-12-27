from __future__ import annotations

import io
import re
import zipfile
from typing import Any

from lxml import etree

from app.com.connect import OfficeError, retry
from app.com.doc import collect_para_infos, para_text
from app.engine.snapshot import flat_opc_to_docx_bytes
from app.rules.citations import CITATION_RE
from app.rules.roles import classify_paragraphs
from app.rules.spec import ROLE_LABELS, get_installed_fonts, resolve_fonts

W_NS = "http://schemas.openxmlformats.org/wordprocessingml/2006/main"
W_NSMAP = {"w": W_NS}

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
    infos: list[dict[str, Any]],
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
    infos = collect_para_infos(
        doc,
        resolved_preset.get("roles") or {},
        citations=resolved_preset.get("citations"),
    )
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
