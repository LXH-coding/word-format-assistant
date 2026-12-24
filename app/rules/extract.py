from __future__ import annotations

import copy
import zipfile
from pathlib import Path
from typing import Any

import yaml
from lxml import etree

from app.rules.spec import ROLES, load_preset, validate_preset

W_NS = "http://schemas.openxmlformats.org/wordprocessingml/2006/main"
W = f"{{{W_NS}}}"
NS = {"w": W_NS}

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

_ALL_MISSING_CANDIDATES = [
    "表格线宽与框线样式（table.*，模板正文无法可靠表达）",
    "题注位置（table.caption_position）",
    "图片居中与题注同页（figure.*）",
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
    return {etree.QName(c).localname: c for c in parent}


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


def _parse_ppr(ppr: etree._Element | None, size_pt: float | None = None) -> dict[str, Any]:
    m = _child_map(ppr)
    spec: dict[str, Any] = {}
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
                if rule == "exact" and lv > 0:
                    spec["line_spacing"] = {"type": "exact", "pt": round(lv / 20.0, 2)}
                elif rule == "auto" and lv > 0:
                    mult = round(lv / 240.0, 2)
                    spec["line_spacing"] = {"type": "single"} if abs(mult - 1.0) < 0.01 else {"type": "multiple", "value": mult}
            except ValueError:
                pass
        for attr, key in (("before", "space_before_pt"), ("after", "space_after_pt")):
            raw = spacing.get(W + attr)
            if raw is not None:
                try:
                    spec[key] = round(float(raw) / 20.0, 2)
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
        if l_chars is not None:
            try:
                spec["left_chars"] = round(float(l_chars) / 100.0, 2)
            except ValueError:
                pass
        if r_chars is not None:
            try:
                spec["right_chars"] = round(float(r_chars) / 100.0, 2)
            except ValueError:
                pass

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
    return spec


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


def _extract_sect_pr(zf: zipfile.ZipFile) -> tuple[dict[str, Any], list[str], bool, bool]:
    page: dict[str, Any] = {}
    extracted: list[str] = []
    has_page_field = False
    header_text = ""

    try:
        root = etree.fromstring(zf.read("word/document.xml"))
    except Exception as exc:
        raise TemplateExtractError(f"模板缺少有效的 word/document.xml：{exc}") from exc

    sects = root.findall(".//w:sectPr", NS)
    sect = sects[-1] if sects else None
    if sect is not None:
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

    header_names = sorted(n for n in zf.namelist() if n.startswith("word/header") and n.endswith(".xml"))
    for name in header_names:
        try:
            h_root = etree.fromstring(zf.read(name))
            texts = []
            for p in h_root.findall(".//w:p", NS):
                t = "".join(p.itertext()).strip()
                if t:
                    texts.append(t)
            if texts:
                header_text = texts[0]
                break
        except Exception:
            continue

    footer_names = sorted(n for n in zf.namelist() if n.startswith("word/footer") and n.endswith(".xml"))
    for name in footer_names:
        try:
            f_root = etree.fromstring(zf.read(name))
            instrs = [el.text or "" for el in f_root.findall(".//w:instrText", NS)]
            instrs += [el.get(W + "instr") or "" for el in f_root.findall(".//w:fldSimple", NS)]
            for ins in instrs:
                tokens = [tok.upper() for tok in ins.replace("\\", " ").split() if tok.isalpha()]
                if "PAGE" in tokens:
                    has_page_field = True
                    break
            if has_page_field:
                break
        except Exception:
            continue

    return page, extracted, has_page_field, header_text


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

        raw_styles: dict[str, dict[str, Any]] = {}
        for st in styles_root.findall("w:style", NS):
            sid = st.get(W + "styleId") or ""
            if not sid or st.get(W + "type") != "paragraph":
                continue
            name = _wval(st.find("w:name", NS)) or sid
            based_on = _wval(st.find("w:basedOn", NS))
            rpr = st.find("w:rPr", NS)
            ppr = st.find("w:pPr", NS)
            raw_styles[sid] = {
                "style_id": sid,
                "name": name,
                "based_on": based_on,
                "rpr": rpr,
                "ppr": ppr,
            }

        def resolved_spec(sid: str, stack: tuple[str, ...] = ()) -> dict[str, Any]:
            if sid in stack or sid not in raw_styles:
                return {}
            item = raw_styles[sid]
            spec: dict[str, Any] = {}
            if item["based_on"]:
                spec = resolved_spec(item["based_on"], stack + (sid,))
            r_spec = _parse_rpr(item["rpr"])
            merged_font_size = r_spec.get("size_pt") or spec.get("size_pt")
            p_spec = _parse_ppr(item["ppr"], merged_font_size)
            spec = _merge_props(spec, r_spec)
            spec = _merge_props(spec, p_spec)
            return spec

        candidates: list[dict[str, Any]] = []
        specs_by_style: dict[str, dict[str, Any]] = {}
        for sid, item in raw_styles.items():
            spec = resolved_spec(sid)
            suggested = _suggest_role(item["name"], sid)
            is_builtin = sid.lower() in _BUILTIN_STYLE_IDS or (item["name"] or "").strip().lower() in _BUILTIN_NAME_TO_ROLE
            if not is_builtin:
                spec["style_name"] = item["name"]
            specs_by_style[sid] = spec
            candidates.append(
                {
                    "style_id": sid,
                    "name": item["name"],
                    "suggested_role": suggested,
                    "has_format": len(spec) > 1,
                }
            )

        default_roles = base.get("roles") or {}
        missing: list[str] = []
        extracted: list[str] = []

        def suggest_priority(c: dict[str, Any]) -> int:
            k = (c["name"] or "").strip().lower()
            sid = (c["style_id"] or "").strip().lower()
            if k in _BUILTIN_NAME_TO_ROLE or sid in _BUILTIN_NAME_TO_ROLE:
                return 1
            return 0

        ordered_for_default = sorted(candidates, key=suggest_priority)
        mapping = {c["style_id"]: c["suggested_role"] for c in ordered_for_default if c["suggested_role"]}
        mapped_roles = apply_mapping_to_roles(mapping, specs_by_style, candidates, default_roles)

    with zipfile.ZipFile(src) as zf:
        page, page_extracted, has_page_field, header_text = _extract_sect_pr(zf)
    extracted.extend(page_extracted)

    draft = copy.deepcopy(base)
    draft["extends"] = None
    draft["name"] = preset_name or f"{src.stem} 提取预设"
    draft["version"] = 1
    draft["roles"] = mapped_roles
    draft["page"] = {**(draft.get("page") or {}), **page}

    if header_text:
        draft["header"] = {"text": header_text}
        extracted.append(f"页眉文字：{header_text[:30]}")
    else:
        draft.pop("header", None)
        missing.append("页眉文字（模板未设置非空页眉）")

    if has_page_field:
        draft["page_number"] = draft.get("page_number") or {"format": "{PAGE}", "position": "center"}
        extracted.append("页脚包含页码域（PAGE）")
    else:
        draft.pop("page_number", None)
        missing.append("页码（模板页脚未检测到 PAGE 域）")

    covered_roles = set(mapping.values())
    important_roles = ["title", "heading1", "heading2", "heading3", "body", "caption_figure", "caption_table"]
    labels = {
        "title": "文档标题",
        "heading1": "一级标题",
        "heading2": "二级标题",
        "heading3": "三级标题",
        "body": "正文",
        "caption_figure": "图题",
        "caption_table": "表题",
    }
    for r in important_roles:
        if r not in covered_roles:
            missing.append(f"roles.{r}（{labels.get(r, r)}：模板未匹配到对应样式，暂沿用默认预设值）")

    missing.extend(_ALL_MISSING_CANDIDATES)
    for c in candidates:
        if c["suggested_role"] and c["suggested_role"] in covered_roles:
            extracted.append(f"样式「{c['name']}」→ 角色 {c['suggested_role']}")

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
    }


def apply_mapping_to_roles(
    mapping: dict[str, str],
    specs_by_style: dict[str, dict[str, Any]],
    candidates: list[dict[str, Any]],
    default_roles: dict[str, Any],
) -> dict[str, Any]:
    roles_out = copy.deepcopy(default_roles)
    by_role: dict[str, dict[str, Any]] = {}
    name_by_id = {c["style_id"]: c["name"] for c in candidates}
    for sid, role in mapping.items():
        if not role or role in ("skip", "") or role not in ROLES:
            continue
        if sid not in specs_by_style:
            continue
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
