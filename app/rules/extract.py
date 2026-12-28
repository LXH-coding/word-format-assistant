from __future__ import annotations

import copy
import json
import posixpath
import re
import zipfile
from pathlib import Path
from typing import Any

import yaml
from lxml import etree

from app.rules.spec import (
    _ALIAS,
    ROLE_LABELS,
    ROLES,
    installed_fonts_from_registry,
    load_preset,
    validate_preset,
)

W_NS = "http://schemas.openxmlformats.org/wordprocessingml/2006/main"
W = f"{{{W_NS}}}"
NS = {"w": W_NS}
R_NS = "http://schemas.openxmlformats.org/officeDocument/2006/relationships"
R = f"{{{R_NS}}}"
PKG_REL_NS = "http://schemas.openxmlformats.org/package/2006/relationships"

_PAPER_TWIPS = {
    "A4": (11906, 16838),
    "A3": (16838, 23811),
    "Letter": (12240, 15840),
}

_BUILTIN_NAME_TO_ROLE = {
    "normal": "body",
    "正文": "body",
    "heading 1": "heading1",
    "标题 1": "heading1",
    "标题1": "heading1",
    "heading 2": "heading2",
    "标题 2": "heading2",
    "标题2": "heading2",
    "heading 3": "heading3",
    "标题 3": "heading3",
    "标题3": "heading3",
    "title": "title",
    "标题": "title",
    "caption": "caption_figure",
    "题注": "caption_figure",
}

_BUILTIN_STYLE_IDS = {
    "normal",
    "heading1",
    "heading2",
    "heading3",
    "title",
    "caption",
}

_ALIGN_MAP = {
    "left": "left",
    "start": "left",
    "center": "center",
    "right": "right",
    "end": "right",
    "both": "justify",
    "distribute": "justify",
}

_ROLE_SPEC_FIELDS = (
    "font_cn",
    "font_en",
    "size_pt",
    "bold",
    "align",
    "line_spacing",
    "first_line_chars",
    "hanging_chars",
    "left_chars",
    "right_chars",
    "space_before_pt",
    "space_after_pt",
    "space_before_lines",
    "space_after_lines",
    "page_break_before",
    "outline_level",
)

_ALL_MISSING_CANDIDATES = [
    "表格线宽与框线样式（table.*，模板正文无法可靠表达，沿用基础预设）",
    "题注位置（table.caption_position，沿用基础预设）",
    "图片居中与题注同页（figure.*，沿用基础预设）",
]


class TemplateExtractError(ValueError):
    pass


def _wval(el: etree._Element | None, attr: str = "val") -> str | None:
    if el is None:
        return None
    return el.get(W + attr)


def _is_on(el: etree._Element | None) -> bool | None:
    if el is None:
        return None
    val = (el.get(W + "val") or "").strip().lower()
    if val in ("0", "false", "off", "no"):
        return False
    return True


def _child_map(parent: etree._Element | None) -> dict[str, etree._Element]:
    if parent is None:
        return {}
    return {etree.QName(c).localname: c for c in parent if isinstance(c.tag, str)}


def _merge_props(base: dict[str, Any], extra: dict[str, Any]) -> dict[str, Any]:
    out = copy.deepcopy(base)
    for k, v in extra.items():
        if isinstance(v, dict) and isinstance(out.get(k), dict):
            out[k] = _merge_props(out[k], v)
        elif v is not None:
            out[k] = copy.deepcopy(v)
    return out


def _parse_rpr(rpr: etree._Element | None) -> dict[str, Any]:
    m = _child_map(rpr)
    spec: dict[str, Any] = {}
    rfonts = m.get("rFonts")
    if rfonts is not None:
        ea = rfonts.get(W + "eastAsia")
        ascii_f = rfonts.get(W + "ascii") or rfonts.get(W + "hAnsi")
        if ea:
            spec["font_cn"] = ea
        if ascii_f:
            spec["font_en"] = ascii_f
    sz = _wval(m.get("sz"))
    if sz is not None:
        try:
            val = float(sz) / 2.0
            if val > 0:
                spec["size_pt"] = round(val, 2)
        except ValueError:
            pass
    bold = _is_on(m.get("b"))
    if bold is not None:
        spec["bold"] = bold
    return spec


def _parse_ppr_full(
    ppr: etree._Element | None,
    size_pt: float | None = None,
) -> tuple[dict[str, Any], list[str], bool]:
    """解析 w:pPr；返回 (spec, 诊断说明, 是否遇到不支持的 atLeast 行距)。"""
    m = _child_map(ppr)
    spec: dict[str, Any] = {}
    notes: list[str] = []
    has_at_least = False
    jc = _wval(m.get("jc"))
    if jc in _ALIGN_MAP:
        spec["align"] = _ALIGN_MAP[jc]

    spacing = m.get("spacing")
    if spacing is not None:
        line = spacing.get(W + "line")
        rule = (spacing.get(W + "lineRule") or "auto").strip()
        if line is not None:
            try:
                lv = float(line)
                if rule == "atLeast":
                    if lv > 0:
                        has_at_least = True
                        notes.append(
                            f"模板行距为最小值 {round(lv / 20.0, 2)} 磅，引擎仅支持单倍/多倍/固定值行距，"
                            "已沿用基础预设行距，可在微调中手动指定"
                        )
                elif rule == "exact" and lv > 0:
                    spec["line_spacing"] = {"type": "exact", "pt": round(lv / 20.0, 2)}
                elif rule == "auto" and lv > 0:
                    mult = round(lv / 240.0, 2)
                    spec["line_spacing"] = (
                        {"type": "single"} if abs(mult - 1.0) < 0.01 else {"type": "multiple", "value": mult}
                    )
            except ValueError:
                pass
        for attr, key in (("before", "space_before_pt"), ("after", "space_after_pt")):
            raw = spacing.get(W + attr)
            if raw is not None:
                try:
                    spec[key] = round(float(raw) / 20.0, 2)
                except ValueError:
                    pass
        for attr, key in (("beforeLines", "space_before_lines"), ("afterLines", "space_after_lines")):
            raw = spacing.get(W + attr)
            if raw is not None:
                try:
                    spec[key] = round(float(raw) / 100.0, 2)
                except ValueError:
                    pass

    ind = m.get("ind")
    if ind is not None:
        fl_chars = ind.get(W + "firstLineChars")
        h_chars = ind.get(W + "hangingChars")
        l_chars = ind.get(W + "leftChars")
        r_chars = ind.get(W + "rightChars")
        if fl_chars is not None:
            try:
                spec["first_line_chars"] = round(float(fl_chars) / 100.0, 2)
            except ValueError:
                pass
        elif ind.get(W + "firstLine") is not None and size_pt:
            try:
                spec["first_line_chars"] = round(float(ind.get(W + "firstLine")) / 20.0 / size_pt, 2)
            except ValueError:
                pass
        if h_chars is not None:
            try:
                spec["hanging_chars"] = round(float(h_chars) / 100.0, 2)
            except ValueError:
                pass
        elif ind.get(W + "hanging") is not None and size_pt:
            try:
                spec["hanging_chars"] = round(float(ind.get(W + "hanging")) / 20.0 / size_pt, 2)
            except ValueError:
                pass
        if l_chars is not None:
            try:
                spec["left_chars"] = round(float(l_chars) / 100.0, 2)
            except ValueError:
                pass
        elif ind.get(W + "left") is not None and size_pt:
            try:
                spec["left_chars"] = round(float(ind.get(W + "left")) / 20.0 / size_pt, 2)
            except ValueError:
                pass
        if r_chars is not None:
            try:
                spec["right_chars"] = round(float(r_chars) / 100.0, 2)
            except ValueError:
                pass
        elif ind.get(W + "right") is not None and size_pt:
            try:
                spec["right_chars"] = round(float(ind.get(W + "right")) / 20.0 / size_pt, 2)
            except ValueError:
                pass

    pbb = m.get("pageBreakBefore")
    pbb_on = _is_on(pbb)
    if pbb_on is not None:
        spec["page_break_before"] = pbb_on

    ol = _wval(m.get("outlineLvl"))
    if ol is not None:
        try:
            v = int(ol)
            if 0 <= v <= 8:
                spec["outline_level"] = v + 1
            elif v == 9:
                spec["outline_level"] = 10
        except ValueError:
            pass
    return spec, notes, has_at_least


def _parse_ppr(ppr: etree._Element | None, size_pt: float | None = None) -> dict[str, Any]:
    return _parse_ppr_full(ppr, size_pt)[0]


def _suggest_role(name: str, style_id: str) -> str:
    for key in (name, style_id):
        k = (key or "").strip().lower()
        if k in _BUILTIN_NAME_TO_ROLE:
            return _BUILTIN_NAME_TO_ROLE[k]
        compact = k.replace(" ", "")
        if compact in ("正文", "normal"):
            return "body"
        if compact in ("标题", "title"):
            return "title"
        for level in (1, 2, 3):
            if compact in (f"标题{level}", f"heading{level}"):
                return f"heading{level}"
    low = (name or "").lower()
    if "题注" in name or "caption" in low:
        return "caption_figure"
    if "图" in name and len(name) <= 10:
        return "caption_figure"
    if "表" in name and len(name) <= 10:
        return "caption_table"
    if "参考文献" in name or "reference" in low:
        return "reference_item"
    if "正文" in name or "body" in low:
        return "body"
    return ""


def _match_paper(w_twips: int | None, h_twips: int | None) -> str | None:
    if not w_twips or not h_twips:
        return None
    lo, hi = min(w_twips, h_twips), max(w_twips, h_twips)
    for name, (pw, ph) in _PAPER_TWIPS.items():
        if abs(lo - pw) <= 90 and abs(hi - ph) <= 90:
            return name
    return None


def _extract_page_setup(doc_root: etree._Element) -> tuple[dict[str, Any], list[str]]:
    page: dict[str, Any] = {}
    extracted: list[str] = []
    sects = doc_root.findall(".//w:sectPr", NS)
    sect = sects[-1] if sects else None
    if sect is None:
        return page, extracted
    pg_sz = sect.find("w:pgSz", NS)
    paper = _match_paper(
        int(pg_sz.get(W + "w", "0") or 0) if pg_sz is not None else 0,
        int(pg_sz.get(W + "h", "0") or 0) if pg_sz is not None else 0,
    )
    if paper:
        page["paper"] = paper
        extracted.append(f"纸张大小：{paper}")
    pg_mar = sect.find("w:pgMar", NS)
    if pg_mar is not None:
        margin_fields = [
            ("top", "margin_top_mm", "上边距"),
            ("bottom", "margin_bottom_mm", "下边距"),
            ("left", "margin_left_mm", "左边距"),
            ("right", "margin_right_mm", "右边距"),
            ("header", "header_mm", "页眉距边界"),
            ("footer", "footer_mm", "页脚距边界"),
        ]
        for attr, key, label in margin_fields:
            raw = pg_mar.get(W + attr)
            if raw is None:
                continue
            try:
                mm = round(int(raw) * 25.4 / 1440.0, 1)
                page[key] = mm
                extracted.append(f"{label}：{mm} mm")
            except ValueError:
                pass
    return page, extracted


def _rels_map(zf: zipfile.ZipFile) -> dict[str, str]:
    result: dict[str, str] = {}
    if "word/_rels/document.xml.rels" not in zf.namelist():
        return result
    try:
        root = etree.fromstring(zf.read("word/_rels/document.xml.rels"))
    except Exception:
        return result
    for rel in root:
        if not isinstance(rel.tag, str):
            continue
        rid = rel.get("Id")
        target = rel.get("Target")
        if rid and target:
            result[rid] = target
    return result


def _resolve_word_target(target: str) -> str:
    target = (target or "").replace("\\", "/")
    if target.startswith("/"):
        return target.lstrip("/")
    return posixpath.normpath(posixpath.join("word", target))


def _ordered_hf_parts(
    zf: zipfile.ZipFile,
    doc_root: etree._Element,
    kind: str,
    ref_tag: str,
) -> list[str]:
    names_set = set(zf.namelist())
    rels = _rels_map(zf)
    refs = doc_root.findall(f".//w:{ref_tag}", NS)
    ordered_refs = [r for r in refs if (r.get(W + "type") or "default").casefold() == "default"] + [
        r for r in refs if (r.get(W + "type") or "default").casefold() != "default"
    ]
    parts: list[str] = []
    for ref in ordered_refs:
        rid = ref.get(R + "id") or ""
        target = rels.get(rid)
        if not target:
            continue
        part = _resolve_word_target(target)
        if part in names_set and part not in parts:
            parts.append(part)
    prefix = f"word/{kind}"
    for name in sorted(n for n in names_set if n.startswith(prefix) and n.endswith(".xml")):
        if name not in parts:
            parts.append(name)
    return parts


def _paragraph_text(p: etree._Element) -> str:
    return "".join(t.text or "" for t in p.iter(W + "t"))


def _clean_sample_text(text: str) -> str:
    cleaned = re.sub(r"\s+", " ", text or "").strip()
    return cleaned[:40]


def _direct_run_rpr_mode(p: etree._Element, size_hint: float | None = None) -> dict[str, Any]:
    """取文本非空 run 中字符数最多的 run 的直接 rPr（平票取先出现者）。"""
    best_spec: dict[str, Any] = {}
    best_len = 0
    for run in p.findall(".//w:r", NS):
        text = "".join(t.text or "" for t in run.findall(".//w:t", NS))
        if not text.strip():
            continue
        length = len(text)
        if length <= best_len:
            continue
        best_spec = _parse_rpr(run.find("w:rPr", NS))
        best_len = length
    return best_spec


def _paragraph_direct_format(
    p: etree._Element,
    style_spec: dict[str, Any],
) -> tuple[dict[str, Any], list[str], bool]:
    ppr = p.find("w:pPr", NS)
    ppr_rpr = ppr.find("w:rPr", NS) if ppr is not None else None
    ppr_rpr_spec = _parse_rpr(ppr_rpr)
    run_spec = _direct_run_rpr_mode(p, None)
    font_direct = _merge_props(run_spec, ppr_rpr_spec)
    size_hint = (
        font_direct.get("size_pt")
        or style_spec.get("size_pt")
        or 12.0
    )
    p_spec, notes, has_at_least = _parse_ppr_full(ppr, float(size_hint) if size_hint else 12.0)
    direct = _merge_props(font_direct, p_spec)
    return direct, notes, has_at_least


def _value_sort_key(value: Any) -> str:
    try:
        return json.dumps(value, ensure_ascii=False, sort_keys=True)
    except TypeError:
        return repr(value)


def _mode_value(values: list[Any]) -> Any:
    """众数：出现次数最多的值；平票取最先出现的值。"""
    counts: dict[str, list[Any]] = {}
    for idx, value in enumerate(values):
        key = _value_sort_key(value)
        if key not in counts:
            counts[key] = [1, idx, value]
        else:
            counts[key][0] += 1
    if not counts:
        return None
    best = min(counts.values(), key=lambda item: (-item[0], item[1]))
    return copy.deepcopy(best[2])


def _font_installed(font: str, installed_lower: set[str]) -> bool:
    key = (font or "").strip()
    if not key:
        return True
    low = key.casefold()
    if low in installed_lower:
        return True
    alias = _ALIAS.get(key)
    if alias and alias.casefold() in installed_lower:
        return True
    return False


def _missing_fonts_for_spec(spec: dict[str, Any], installed_lower: set[str]) -> list[str]:
    missing: list[str] = []
    fc = spec.get("font_cn")
    if fc:
        candidates = [fc] if isinstance(fc, str) else [str(x) for x in fc if isinstance(x, str)]
        if candidates and not any(_font_installed(c, installed_lower) for c in candidates):
            missing.append(candidates[0])
    fe = spec.get("font_en")
    if isinstance(fe, str) and fe.strip() and not _font_installed(fe, installed_lower):
        if fe not in missing:
            missing.append(fe)
    return missing


def _parse_header_paragraph(p: etree._Element) -> dict[str, Any]:
    ppr = p.find("w:pPr", NS)
    ppr_rpr = ppr.find("w:rPr", NS) if ppr is not None else None
    run_spec = _direct_run_rpr_mode(p, None)
    if not run_spec:
        for run in p.findall(".//w:r", NS):
            spec = _parse_rpr(run.find("w:rPr", NS))
            if spec:
                run_spec = spec
                break
    font_spec = _merge_props(run_spec, _parse_rpr(ppr_rpr))
    out: dict[str, Any] = {}
    for key in ("font_cn", "font_en", "size_pt", "bold"):
        if key in font_spec and font_spec[key] is not None:
            out[key] = font_spec[key]
    if ppr is not None:
        m = _child_map(ppr)
        jc = _wval(m.get("jc"))
        if jc in _ALIGN_MAP:
            out["align"] = _ALIGN_MAP[jc]
    return out


def _extract_header(
    zf: zipfile.ZipFile,
    doc_root: etree._Element,
) -> dict[str, Any] | None:
    format_only: dict[str, Any] | None = None
    for name in _ordered_hf_parts(zf, doc_root, "header", "headerReference"):
        try:
            root = etree.fromstring(zf.read(name))
        except Exception:
            continue
        for p in root.findall(".//w:p", NS):
            text = _paragraph_text(p).strip()
            fmt = _parse_header_paragraph(p)
            if text:
                header = dict(fmt)
                header["text"] = text
                return header
            if fmt and format_only is None:
                format_only = dict(fmt)
    return format_only


def _paragraph_has_page_field(p: etree._Element) -> tuple[bool, list[etree._Element]]:
    runs: list[etree._Element] = []
    found = False
    for field in p.iter(W + "fldSimple"):
        instr = field.get(W + "instr") or ""
        tokens = re.findall(r"[A-Za-z]+", instr.upper())
        if "PAGE" in tokens:
            found = True
            for run in field.findall(".//w:r", NS):
                if run not in runs:
                    runs.append(run)
    for instr_el in p.iter(W + "instrText"):
        tokens = re.findall(r"[A-Za-z]+", (instr_el.text or "").upper())
        if "PAGE" in tokens:
            found = True
            run = next((a for a in instr_el.iterancestors(W + "r")), None)
            if run is not None and run not in runs:
                runs.append(run)
    return found, runs


def _extract_page_number(
    zf: zipfile.ZipFile,
    doc_root: etree._Element,
) -> tuple[bool, dict[str, Any]]:
    for name in _ordered_hf_parts(zf, doc_root, "footer", "footerReference"):
        try:
            root = etree.fromstring(zf.read(name))
        except Exception:
            continue
        for p in root.findall(".//w:p", NS):
            found, page_runs = _paragraph_has_page_field(p)
            if not found:
                continue
            pn: dict[str, Any] = {}
            ppr = p.find("w:pPr", NS)
            jc = _wval(ppr.find("w:jc", NS)) if ppr is not None else None
            pn["position"] = {
                "left": "left",
                "start": "left",
                "right": "right",
                "end": "right",
                "center": "center",
            }.get((jc or "").strip(), "center")
            all_runs = p.findall(".//w:r", NS)
            ordered: list[etree._Element] = []
            for run in list(page_runs) + list(all_runs):
                if not any(run is existing for existing in ordered):
                    ordered.append(run)
            size_pt: float | None = None
            font_en: str | None = None
            for run in ordered:
                rpr = run.find("w:rPr", NS)
                if rpr is None:
                    continue
                spec = _parse_rpr(rpr)
                if size_pt is None and spec.get("size_pt"):
                    size_pt = float(spec["size_pt"])
                if font_en is None:
                    rfonts = rpr.find("w:rFonts", NS)
                    if rfonts is not None:
                        cand = (
                            rfonts.get(W + "ascii")
                            or rfonts.get(W + "hAnsi")
                            or rfonts.get(W + "eastAsia")
                        )
                        if cand:
                            font_en = cand
                if size_pt is not None and font_en is not None:
                    break
            if size_pt and size_pt > 0:
                pn["size_pt"] = round(size_pt, 2)
            if font_en:
                pn["font_en"] = font_en
            return True, pn
    return False, {}


def extract_template(
    path: str | Path,
    preset_name: str | None = None,
    base_preset: dict[str, Any] | None = None,
) -> dict[str, Any]:
    src = Path(path)
    if not src.is_file():
        raise TemplateExtractError(f"模板文件不存在：{src}")
    if src.suffix.lower() != ".docx":
        raise TemplateExtractError("模板提取仅支持 .docx 文件（不支持 .doc / .wps）")
    if not zipfile.is_zipfile(src):
        raise TemplateExtractError(f"文件不是有效的 .docx 压缩包：{src.name}")

    base = copy.deepcopy(base_preset) if base_preset is not None else load_preset("office_common")
    with zipfile.ZipFile(src) as zf:
        names = set(zf.namelist())
        if "word/styles.xml" not in names:
            raise TemplateExtractError("模板缺少 word/styles.xml，无法提取样式规则")
        styles_root = etree.fromstring(zf.read("word/styles.xml"))
        try:
            doc_root = etree.fromstring(zf.read("word/document.xml"))
        except Exception as exc:
            raise TemplateExtractError(f"模板缺少有效的 word/document.xml：{exc}") from exc

        # docDefaults：全局底层默认
        doc_rpr_spec: dict[str, Any] = {}
        doc_ppr_spec: dict[str, Any] = {}
        doc_default_notes: list[str] = []
        defaults = styles_root.find("w:docDefaults", NS)
        if defaults is not None:
            rpr_default = defaults.find("w:rPrDefault/w:rPr", NS)
            ppr_default = defaults.find("w:pPrDefault/w:pPr", NS)
            doc_rpr_spec = _parse_rpr(rpr_default)
            size_hint = doc_rpr_spec.get("size_pt") or 12.0
            doc_ppr_spec, doc_default_notes, _ = _parse_ppr_full(ppr_default, float(size_hint))
        doc_default_spec = _merge_props(doc_rpr_spec, doc_ppr_spec)

        raw_styles: dict[str, dict[str, Any]] = {}
        default_style_id = ""
        for st in styles_root.findall("w:style", NS):
            sid = st.get(W + "styleId") or ""
            if not sid or st.get(W + "type") != "paragraph":
                continue
            name = _wval(st.find("w:name", NS)) or sid
            based_on = _wval(st.find("w:basedOn", NS))
            is_default = (st.get(W + "default") or "").strip().lower() in ("1", "true", "on")
            if is_default and not default_style_id:
                default_style_id = sid
            raw_styles[sid] = {
                "style_id": sid,
                "name": name,
                "based_on": based_on,
                "rpr": st.find("w:rPr", NS),
                "ppr": st.find("w:pPr", NS),
                "is_default": is_default,
            }
        if not default_style_id:
            default_style_id = "Normal"

        def resolved_style_spec(
            sid: str,
            stack: tuple[str, ...] = (),
        ) -> tuple[dict[str, Any], list[str], bool]:
            if sid in stack or sid not in raw_styles:
                return copy.deepcopy(doc_default_spec), [], False
            item = raw_styles[sid]
            inherited = copy.deepcopy(doc_default_spec)
            notes: list[str] = []
            has_at_least = False
            if item["based_on"]:
                parent_spec, parent_notes, parent_at_least = resolved_style_spec(
                    item["based_on"], stack + (sid,)
                )
                inherited = parent_spec
                notes.extend(parent_notes)
                has_at_least = parent_at_least
            r_spec = _parse_rpr(item["rpr"])
            merged_size = r_spec.get("size_pt") or inherited.get("size_pt") or doc_rpr_spec.get("size_pt")
            p_spec, p_notes, own_at_least = _parse_ppr_full(
                item["ppr"], float(merged_size) if merged_size else None
            )
            notes.extend(p_notes)
            spec = _merge_props(inherited, r_spec)
            if own_at_least:
                has_at_least = True
                spec.pop("line_spacing", None)
            else:
                spec = _merge_props(spec, p_spec)
                if "line_spacing" in p_spec:
                    has_at_least = False
            if has_at_least:
                # 不把 atLeast 写成非法/不支持的 line_spacing，沿用基础预设行距
                spec.pop("line_spacing", None)
            return spec, notes, has_at_least

        resolved_cache: dict[str, tuple[dict[str, Any], list[str], bool]] = {}

        def get_resolved(sid: str) -> tuple[dict[str, Any], list[str], bool]:
            if sid not in resolved_cache:
                resolved_cache[sid] = resolved_style_spec(sid)
            return resolved_cache[sid]

        # 正文段落（排除 w:tbl 子树）
        body_paragraphs: list[etree._Element] = []
        for p in doc_root.findall(".//w:body//w:p", NS):
            if any(anc.tag == W + "tbl" for anc in p.iterancestors()):
                continue
            body_paragraphs.append(p)

        style_paragraphs: dict[str, list[dict[str, Any]]] = {}
        style_notes: dict[str, list[str]] = {}
        style_at_least: dict[str, bool] = {}
        style_samples: dict[str, str] = {}
        for p in body_paragraphs:
            ppr = p.find("w:pPr", NS)
            pstyle = ppr.find("w:pStyle", NS) if ppr is not None else None
            sid = _wval(pstyle) if pstyle is not None else None
            if not sid:
                sid = default_style_id
            if not sid:
                continue
            text = _clean_sample_text(_paragraph_text(p))
            if sid not in style_samples and text:
                style_samples[sid] = text
            if sid not in raw_styles:
                # 未定义样式稳健忽略，不计入候选也不报错
                continue
            style_spec, _, _ = get_resolved(sid)
            direct, notes, at_least = _paragraph_direct_format(p, style_spec)
            if notes:
                bucket = style_notes.setdefault(sid, [])
                for note in notes:
                    if note not in bucket:
                        bucket.append(note)
            if at_least:
                style_at_least[sid] = True
            style_paragraphs.setdefault(sid, []).append(direct)

        candidates: list[dict[str, Any]] = []
        specs_by_style: dict[str, dict[str, Any]] = {}
        installed = {name.casefold() for name in installed_fonts_from_registry()}
        installed_expanded = set(installed)
        for name in list(installed):
            for key, alias in _ALIAS.items():
                if key.casefold() == name:
                    installed_expanded.add(alias.casefold())
        missing_fonts_by_style: dict[str, list[str]] = {}
        for sid, item in raw_styles.items():
            style_fallback, inherited_notes, inherited_at_least = get_resolved(sid)
            paras = style_paragraphs.get(sid, [])
            merged: dict[str, Any] = {}
            for field in _ROLE_SPEC_FIELDS:
                direct_values = [direct[field] for direct in paras if field in direct]
                if direct_values:
                    merged[field] = _mode_value(direct_values)
                elif field in style_fallback:
                    merged[field] = copy.deepcopy(style_fallback[field])
            notes = list(style_notes.get(sid, []))
            for note in inherited_notes + list(doc_default_notes if not paras else []):
                if note not in notes:
                    notes.append(note)
            at_least = bool(style_at_least.get(sid) or inherited_at_least)
            if at_least:
                merged.pop("line_spacing", None)
            style_name = item["name"]
            is_builtin = (
                sid.lower() in _BUILTIN_STYLE_IDS
                or (style_name or "").strip().lower() in _BUILTIN_NAME_TO_ROLE
            )
            if not is_builtin and style_name:
                merged["style_name"] = style_name
            if notes:
                style_notes[sid] = notes
            suggested = _suggest_role(style_name, sid)
            specs_by_style[sid] = merged
            candidates.append(
                {
                    "style_id": sid,
                    "name": style_name,
                    "suggested_role": suggested,
                    "has_format": any(k in merged for k in _ROLE_SPEC_FIELDS),
                    "usage_count": len(paras),
                    "sample_text": style_samples.get(sid, ""),
                }
            )
            missing_fonts = _missing_fonts_for_spec(merged, installed_expanded)
            if missing_fonts:
                missing_fonts_by_style[sid] = missing_fonts

        # 若某样式自身未定义 atLeast，但继承链有 atLeast，确保校验不写入 line_spacing
        for sid in specs_by_style:
            if style_at_least.get(sid):
                specs_by_style[sid].pop("line_spacing", None)

        default_roles = copy.deepcopy(base.get("roles") or {})
        missing: list[str] = []
        extracted: list[str] = []
        for sid, notes in style_notes.items():
            for note in notes:
                if note not in missing:
                    missing.append(note)

        mapping = _suggested_mapping(candidates)
        mapped_roles = apply_mapping_to_roles(mapping, specs_by_style, candidates, default_roles)

        page, page_extracted = _extract_page_setup(doc_root)
        header = _extract_header(zf, doc_root)
        has_page_field, page_number_data = _extract_page_number(zf, doc_root)

    extracted.extend(page_extracted)
    extracted.append("已结合正文实际段落格式识别（含默认字体与正文直接格式覆盖）")

    draft = copy.deepcopy(base)
    draft["extends"] = None
    draft["name"] = preset_name or f"{src.stem} 提取预设"
    draft["version"] = 1
    draft["roles"] = mapped_roles
    draft["page"] = {**(draft.get("page") or {}), **page}

    template_header: dict[str, Any] | None = None
    if header:
        template_header = copy.deepcopy(header)
        draft["header"] = copy.deepcopy(header)
        if header.get("text"):
            extracted.append(f"页眉文字：{str(header['text'])[:30]}")
        fmt_bits: list[str] = []
        if header.get("font_cn"):
            fmt_bits.append(str(header["font_cn"]))
        if header.get("font_en"):
            fmt_bits.append(str(header["font_en"]))
        if header.get("size_pt"):
            fmt_bits.append(f"{header['size_pt']}pt")
        if header.get("bold") is True:
            fmt_bits.append("加粗")
        if header.get("align"):
            fmt_bits.append(str(header["align"]))
        if fmt_bits:
            extracted.append(f"页眉格式：{' / '.join(fmt_bits)}")
        if not header.get("text"):
            extracted.append("模板页眉无文字但识别到格式，将只规范已有页眉格式")
    else:
        draft.pop("header", None)
        missing.append("页眉（模板未设置页眉文字或可识别格式）")

    template_page_number: dict[str, Any] | None = None
    if has_page_field:
        pn = copy.deepcopy(draft.get("page_number") or {})
        if not isinstance(pn, dict):
            pn = {}
        pn.setdefault("format", "{PAGE}")
        pn.update(page_number_data)
        pn.setdefault("format", "{PAGE}")
        draft["page_number"] = pn
        template_page_number = copy.deepcopy(pn)
        extracted.append("页脚包含页码域（PAGE）")
        if page_number_data.get("position"):
            extracted.append(f"页码位置：{page_number_data['position']}")
        if page_number_data.get("size_pt"):
            extracted.append(f"页码字号：{page_number_data['size_pt']}pt")
        if page_number_data.get("font_en"):
            extracted.append(f"页码西文字体：{page_number_data['font_en']}")
    else:
        draft.pop("page_number", None)
        missing.append("页码（模板页脚未检测到 PAGE 域）")

    covered_roles = set(mapping.values())
    important_roles = ["title", "heading1", "heading2", "heading3", "body", "caption_figure", "caption_table"]
    for r in important_roles:
        if r not in covered_roles:
            missing.append(
                f"roles.{r}（{ROLE_LABELS.get(r, r)}：模板未匹配到对应样式，暂沿用默认预设值）"
            )

    missing.extend(_ALL_MISSING_CANDIDATES)
    for c in candidates:
        if c["suggested_role"] in mapping and mapping.get(c["style_id"]) == c["suggested_role"]:
            extracted.append(
                f"样式「{c['name']}」→ 角色 {ROLE_LABELS.get(c['suggested_role'], c['suggested_role'])}"
                f"（正文 {c['usage_count']} 段）"
            )

    validate_preset(draft)
    return {
        "source_file": str(src),
        "preset_draft": draft,
        "preset_yaml": yaml.safe_dump(draft, allow_unicode=True, sort_keys=False),
        "style_candidates": candidates,
        "role_specs_by_style": specs_by_style,
        "default_roles": default_roles,
        "extracted": extracted,
        "missing": missing,
        "style_notes": style_notes,
        "missing_fonts_by_style": missing_fonts_by_style,
        "template_fields": {
            "page": page,
            "header": template_header,
            "page_number": template_page_number,
        },
    }


def _suggested_mapping(candidates: list[dict[str, Any]]) -> dict[str, str]:
    """按建议角色选出唯一默认来源样式：usage_count 最大，平票取候选原顺序靠前者。"""
    best: dict[str, tuple[int, int, str]] = {}
    for idx, candidate in enumerate(candidates):
        role = str(candidate.get("suggested_role") or "")
        if not role or role == "skip":
            continue
        usage = int(candidate.get("usage_count") or 0)
        current = best.get(role)
        if current is None or (-usage, idx) < (-current[0], current[1]):
            best[role] = (usage, idx, str(candidate["style_id"]))
    return {style_id: role for role, (_, _, style_id) in best.items()}


def rebase_extraction(extraction: dict[str, Any], base_preset_id: str) -> dict[str, Any]:
    if not isinstance(extraction, dict):
        raise TemplateExtractError("模板识别结果格式无效")
    base = load_preset(base_preset_id)
    out = copy.deepcopy(extraction)
    old_draft = extraction.get("preset_draft") if isinstance(extraction.get("preset_draft"), dict) else {}
    candidates = extraction.get("style_candidates") or []
    specs = extraction.get("role_specs_by_style") or {}
    default_roles = copy.deepcopy(base.get("roles") or {})
    mapping = _suggested_mapping(candidates)
    roles = apply_mapping_to_roles(mapping, specs, candidates, default_roles)

    draft = copy.deepcopy(base)
    draft["extends"] = None
    draft["name"] = old_draft.get("name") or f"{Path(str(extraction.get('source_file') or '模板')).stem} 提取预设"
    draft["version"] = 1
    draft["roles"] = roles

    template_fields = extraction.get("template_fields")
    if isinstance(template_fields, dict):
        page = template_fields.get("page") if isinstance(template_fields.get("page"), dict) else {}
        draft["page"] = {**(draft.get("page") or {}), **copy.deepcopy(page)}
        header = template_fields.get("header")
        if isinstance(header, dict) and header:
            draft["header"] = copy.deepcopy(header)
        else:
            draft.pop("header", None)
        pn = template_fields.get("page_number")
        if isinstance(pn, dict) and pn:
            merged_pn = copy.deepcopy(draft.get("page_number") or {})
            if not isinstance(merged_pn, dict):
                merged_pn = {}
            merged_pn.setdefault("format", "{PAGE}")
            merged_pn.update(copy.deepcopy(pn))
            draft["page_number"] = merged_pn
        else:
            draft.pop("page_number", None)
    else:
        if isinstance(old_draft.get("page"), dict):
            draft["page"] = {**(draft.get("page") or {}), **copy.deepcopy(old_draft["page"])}
        if isinstance(old_draft.get("header"), dict) and old_draft["header"]:
            draft["header"] = copy.deepcopy(old_draft["header"])
        else:
            draft.pop("header", None)
        if isinstance(old_draft.get("page_number"), dict) and old_draft["page_number"]:
            draft["page_number"] = copy.deepcopy(old_draft["page_number"])
        else:
            draft.pop("page_number", None)

    validate_preset(draft)
    out["preset_draft"] = draft
    out["preset_yaml"] = yaml.safe_dump(draft, allow_unicode=True, sort_keys=False)
    out["default_roles"] = default_roles
    return out


def apply_mapping_to_roles(
    mapping: dict[str, str],
    specs_by_style: dict[str, dict[str, Any]],
    candidates: list[dict[str, Any]],
    default_roles: dict[str, Any],
) -> dict[str, Any]:
    roles_out = copy.deepcopy(default_roles)
    by_role: dict[str, dict[str, Any]] = {}
    order = {str(c.get("style_id")): idx for idx, c in enumerate(candidates)}
    usage = {str(c.get("style_id")): int(c.get("usage_count") or 0) for c in candidates}
    best: dict[str, tuple[int, int, str]] = {}
    for sid, role in mapping.items():
        if not role or role in ("skip", "") or role not in ROLES:
            continue
        if sid not in specs_by_style:
            continue
        idx = order.get(str(sid), len(order))
        count = usage.get(str(sid), 0)
        current = best.get(role)
        if current is None or (-count, idx) < (-current[0], current[1]):
            best[role] = (count, idx, str(sid))
    for role, (_, _, sid) in best.items():
        spec = copy.deepcopy(specs_by_style[sid])
        if "style_name" in spec and not spec["style_name"]:
            spec.pop("style_name", None)
        by_role[role] = spec
    roles_out.update(by_role)
    roles_out.setdefault("skip", {})
    return roles_out


def apply_mapping(extraction: dict[str, Any], mapping: dict[str, str], name: str | None = None) -> dict[str, Any]:
    draft = copy.deepcopy(extraction["preset_draft"])
    if name and name.strip():
        draft["name"] = name.strip()
    draft["roles"] = apply_mapping_to_roles(
        mapping or {},
        extraction.get("role_specs_by_style") or {},
        extraction.get("style_candidates") or [],
        extraction.get("default_roles") or {},
    )
    draft["extends"] = None
    validate_preset(draft)
    return draft
