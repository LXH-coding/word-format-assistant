from __future__ import annotations

from docx import Document
from docx.enum.style import WD_STYLE_TYPE
from docx.oxml import OxmlElement
from docx.oxml.ns import qn
from docx.shared import Mm, Pt
import pytest

from app.rules.extract import TemplateExtractError, apply_mapping, extract_template


def _build_template(path) -> str:
    doc = Document()
    sec = doc.sections[0]
    sec.page_width = Mm(210)
    sec.page_height = Mm(297)
    sec.top_margin = Mm(37)
    sec.bottom_margin = Mm(35)
    sec.left_margin = Mm(28)
    sec.right_margin = Mm(26)
    sec.header_distance = Mm(15)
    sec.footer_distance = Mm(17)

    normal = doc.styles["Normal"]
    normal.font.name = "Times New Roman"
    normal.font.size = Pt(16)
    normal.element.get_or_add_rPr()
    rfonts = normal.element.rPr.find(qn("w:rFonts"))
    if rfonts is None:
        rfonts = OxmlElement("w:rFonts")
        normal.element.rPr.insert(0, rfonts)
    rfonts.set(qn("w:eastAsia"), "仿宋_GB2312")
    normal.paragraph_format.line_spacing = Pt(28)
    normal.paragraph_format.first_line_indent = Pt(32)

    h1 = doc.styles["Heading 1"]
    h1.font.size = Pt(16)
    h1.font.bold = True

    custom_name = "单位专用条款"
    custom = doc.styles.add_style(custom_name, WD_STYLE_TYPE.PARAGRAPH)
    custom.font.name = "Times New Roman"
    custom.font.size = Pt(15)
    crpr = custom.element.get_or_add_rPr()
    crfonts = crpr.find(qn("w:rFonts"))
    if crfonts is None:
        crfonts = OxmlElement("w:rFonts")
        crpr.insert(0, crfonts)
    crfonts.set(qn("w:eastAsia"), "楷体")
    custom.paragraph_format.alignment = 3

    sec.header.paragraphs[0].text = "内部资料"
    fp = sec.footer.paragraphs[0]
    fld = OxmlElement("w:fldSimple")
    fld.set(qn("w:instr"), " PAGE ")
    fp._p.append(fld)

    doc.add_paragraph("示例标题", style="Title")
    doc.add_paragraph("正文示例")
    doc.add_paragraph("条款示例", style=custom_name)
    doc.save(str(path))
    return custom_name


def test_extract_template_fields_and_builtin_style_names(tmp_path) -> None:
    tpl = tmp_path / "tpl.docx"
    custom_name = _build_template(tpl)
    ext = extract_template(tpl, preset_name="提取草稿")

    draft = ext["preset_draft"]
    assert draft["name"] == "提取草稿"
    assert draft["page"]["paper"] == "A4"
    assert abs(draft["page"]["margin_top_mm"] - 37.0) < 0.2
    assert abs(draft["page"]["margin_bottom_mm"] - 35.0) < 0.2
    assert draft["header"]["text"] == "内部资料"
    assert "page_number" in draft
    assert ext["extracted"]
    assert any("caption_position" in m or "表格" in m for m in ext["missing"])

    custom_candidates = [c for c in ext["style_candidates"] if c["name"] == custom_name]
    assert len(custom_candidates) == 1
    custom_sid = custom_candidates[0]["style_id"]
    custom_spec = ext["role_specs_by_style"][custom_sid]
    assert custom_spec["font_cn"] == "楷体"
    assert custom_spec["size_pt"] == 15
    assert custom_spec["style_name"] == custom_name

    for c in ext["style_candidates"]:
        if c["style_id"].lower() in ("normal", "heading1", "heading2", "heading3", "title"):
            assert "style_name" not in ext["role_specs_by_style"][c["style_id"]]


def test_apply_mapping_custom_role_and_unmapped(tmp_path) -> None:
    tpl = tmp_path / "tpl.docx"
    custom_name = _build_template(tpl)
    ext = extract_template(tpl)
    custom_sid = next(c["style_id"] for c in ext["style_candidates"] if c["name"] == custom_name)

    draft = apply_mapping(ext, {custom_sid: "heading2"}, name="我的单位模板")
    assert draft["name"] == "我的单位模板"
    assert draft["extends"] is None
    assert draft["roles"]["heading2"]["font_cn"] == "楷体"
    assert draft["roles"]["heading2"]["size_pt"] == 15
    assert draft["roles"]["heading2"]["style_name"] == custom_name

    draft_keep = apply_mapping(ext, {custom_sid: ""}, name="")
    assert draft_keep["name"] == ext["preset_draft"]["name"]
    assert draft_keep["roles"]["heading2"] == ext["default_roles"]["heading2"]


def test_extract_template_rejects_invalid_files(tmp_path) -> None:
    with pytest.raises(TemplateExtractError):
        extract_template(tmp_path / "missing.docx")

    txt = tmp_path / "a.txt"
    txt.write_text("hello", encoding="utf-8")
    with pytest.raises(TemplateExtractError):
        extract_template(txt)

    fake = tmp_path / "fake.docx"
    fake.write_bytes(b"not a zip archive")
    with pytest.raises(TemplateExtractError):
        extract_template(fake)


def _set_rpr(rpr, *, east_asia=None, ascii_font=None, size_pt=None, bold=None):
    if east_asia or ascii_font:
        rfonts = rpr.find(qn("w:rFonts"))
        if rfonts is None:
            rfonts = OxmlElement("w:rFonts")
            rpr.insert(0, rfonts)
        if east_asia:
            rfonts.set(qn("w:eastAsia"), east_asia)
        if ascii_font:
            rfonts.set(qn("w:ascii"), ascii_font)
            rfonts.set(qn("w:hAnsi"), ascii_font)
    if size_pt is not None:
        sz = OxmlElement("w:sz")
        sz.set(qn("w:val"), str(int(round(size_pt * 2))))
        rpr.append(sz)
    if bold is not None:
        b = OxmlElement("w:b")
        if not bold:
            b.set(qn("w:val"), "0")
        rpr.append(b)


def _run_with_rpr(paragraph, text: str, **kwargs):
    run = paragraph.add_run(text)
    rpr = run._r.get_or_add_rPr()
    _set_rpr(rpr, **kwargs)
    return run


def _set_style_rpr(style, **kwargs):
    rpr = style.element.get_or_add_rPr()
    _set_rpr(rpr, **kwargs)


def _install_doc_defaults(doc, *, east_asia="仿宋", ascii_font="Arial", size_pt=10.5):
    styles_el = doc.styles.element
    defaults = OxmlElement("w:docDefaults")
    rpr_default = OxmlElement("w:rPrDefault")
    rpr = OxmlElement("w:rPr")
    _set_rpr(rpr, east_asia=east_asia, ascii_font=ascii_font, size_pt=size_pt)
    rpr_default.append(rpr)
    defaults.append(rpr_default)
    styles_el.insert(0, defaults)


def test_extract_doc_defaults_basedon_chain_and_zero_usage(tmp_path) -> None:
    doc = Document()
    _install_doc_defaults(doc)
    base = doc.styles.add_style("链路基础", WD_STYLE_TYPE.PARAGRAPH)
    base.base_style = doc.styles["Normal"]
    _set_style_rpr(base, size_pt=15)
    mid = doc.styles.add_style("链路中间", WD_STYLE_TYPE.PARAGRAPH)
    mid.base_style = base
    mid.paragraph_format.alignment = 1  # center
    child = doc.styles.add_style("链路末端", WD_STYLE_TYPE.PARAGRAPH)
    child.base_style = mid
    _set_style_rpr(child, bold=True)
    unused = doc.styles.add_style("备用样式甲", WD_STYLE_TYPE.PARAGRAPH)
    _set_style_rpr(unused, size_pt=13)

    doc.add_paragraph("正文使用")
    tpl = tmp_path / "defaults.docx"
    doc.save(str(tpl))
    ext = extract_template(tpl)

    cand = {c["name"]: c for c in ext["style_candidates"]}
    assert cand["备用样式甲"]["usage_count"] == 0
    assert cand["备用样式甲"]["sample_text"] == ""
    spec = ext["role_specs_by_style"][cand["链路末端"]["style_id"]]
    assert spec["font_cn"] == "仿宋"
    assert spec["font_en"] == "Arial"
    assert spec["size_pt"] == 15
    assert spec["align"] == "center"
    assert spec["bold"] is True
    assert spec["style_name"] == "链路末端"


def test_extract_direct_format_mode_and_usage_count(tmp_path) -> None:
    doc = Document()
    _install_doc_defaults(doc, east_asia="仿宋", ascii_font="Arial", size_pt=12)
    custom = doc.styles.add_style("重点引文", WD_STYLE_TYPE.PARAGRAPH)
    _set_style_rpr(custom, size_pt=14)
    unused = doc.styles.add_style("从未使用样式", WD_STYLE_TYPE.PARAGRAPH)
    _set_style_rpr(unused, size_pt=12)

    p1 = doc.add_paragraph(style=custom)
    _run_with_rpr(p1, "第一段重点引文正文内容，直接改为十六磅字号。", size_pt=16, bold=False)
    p2 = doc.add_paragraph(style=custom)
    _run_with_rpr(p2, "第二段重点引文正文内容，同样直接改为十六磅字号。", size_pt=16, bold=False)
    # 第三段保留样式 14pt，并带一个短加粗强调词，不能把整段判为加粗
    p3 = doc.add_paragraph(style=custom)
    _run_with_rpr(p3, "第三段保留样式十四磅并且有一个较长的主文本片段用于测试众数口径。", size_pt=14, bold=False)
    _run_with_rpr(p3, "强调", size_pt=14, bold=True)
    # 表格内段落不计入正文使用次数与示例
    table = doc.add_table(rows=1, cols=1)
    tp = table.cell(0, 0).paragraphs[0]
    tp.style = custom
    _run_with_rpr(tp, "表格内文字不应计入使用次数", size_pt=9)

    tpl = tmp_path / "direct.docx"
    doc.save(str(tpl))
    ext = extract_template(tpl)

    cand = {c["name"]: c for c in ext["style_candidates"]}
    assert cand["重点引文"]["usage_count"] == 3
    assert cand["重点引文"]["sample_text"].startswith("第一段重点引文正文内容")
    assert len(cand["重点引文"]["sample_text"]) <= 40
    assert cand["从未使用样式"]["usage_count"] == 0
    spec = ext["role_specs_by_style"][cand["重点引文"]["style_id"]]
    assert spec["size_pt"] == 16
    assert spec.get("bold") is False


def test_extract_at_least_and_before_lines_are_safe(tmp_path) -> None:
    doc = Document()
    _install_doc_defaults(doc)
    style = doc.styles.add_style("最小值行距", WD_STYLE_TYPE.PARAGRAPH)
    _set_style_rpr(style, size_pt=12)
    ppr = style.element.get_or_add_pPr()
    spacing = OxmlElement("w:spacing")
    spacing.set(qn("w:line"), "360")
    spacing.set(qn("w:lineRule"), "atLeast")
    ppr.append(spacing)
    line_style = doc.styles.add_style("行单位段距", WD_STYLE_TYPE.PARAGRAPH)
    _set_style_rpr(line_style, size_pt=12)
    lppr = line_style.element.get_or_add_pPr()
    lspacing = OxmlElement("w:spacing")
    lspacing.set(qn("w:beforeLines"), "50")
    lspacing.set(qn("w:afterLines"), "25")
    lppr.append(lspacing)

    doc.add_paragraph("最小值行距段落实例", style=style)
    doc.add_paragraph("行单位段距段落实例", style=line_style)
    tpl = tmp_path / "spacing.docx"
    doc.save(str(tpl))
    ext = extract_template(tpl)

    cand = {c["name"]: c for c in ext["style_candidates"]}
    at_spec = ext["role_specs_by_style"][cand["最小值行距"]["style_id"]]
    assert "line_spacing" not in at_spec
    assert any("最小值" in item and "行距" in item for item in ext["missing"])
    line_spec = ext["role_specs_by_style"][cand["行单位段距"]["style_id"]]
    assert line_spec["space_before_lines"] == 0.5
    assert line_spec["space_after_lines"] == 0.25
    from app.rules.spec import validate_preset

    validate_preset(ext["preset_draft"])


def test_extract_header_with_format_and_footer_page_number(tmp_path) -> None:
    doc = Document()
    section = doc.sections[0]
    hp = section.header.paragraphs[0]
    _run_with_rpr(hp, "保密页眉", east_asia="黑体", ascii_font="Arial", size_pt=14, bold=True)
    hp.alignment = 1

    fp = section.footer.paragraphs[0]
    fp.alignment = 2
    fld = OxmlElement("w:fldSimple")
    fld.set(qn("w:instr"), " PAGE ")
    run = OxmlElement("w:r")
    rpr = OxmlElement("w:rPr")
    _set_rpr(rpr, east_asia="宋体", ascii_font="Arial", size_pt=12, bold=False)
    run.append(rpr)
    fld.append(run)
    fp._p.append(fld)
    doc.add_paragraph("正文")
    tpl = tmp_path / "hdr_ftr.docx"
    doc.save(str(tpl))
    ext = extract_template(tpl)

    header = ext["preset_draft"]["header"]
    assert header["text"] == "保密页眉"
    assert header["font_cn"] == "黑体"
    assert header["font_en"] == "Arial"
    assert header["size_pt"] == 14
    assert header["bold"] is True
    assert header["align"] == "center"
    pn = ext["preset_draft"]["page_number"]
    assert pn["position"] == "right"
    assert pn["size_pt"] == 12
    assert pn["font_en"] == "Arial"


def test_extract_header_format_only_and_footer_default_center(tmp_path) -> None:
    doc = Document()
    section = doc.sections[0]
    hp = section.header.paragraphs[0]
    hp.alignment = 1
    ppr = hp._p.get_or_add_pPr()
    rpr = OxmlElement("w:rPr")
    _set_rpr(rpr, size_pt=13, bold=True)
    ppr.append(rpr)

    fp = section.footer.paragraphs[0]
    fld = OxmlElement("w:fldSimple")
    fld.set(qn("w:instr"), " PAGE ")
    fp._p.append(fld)
    doc.add_paragraph("正文")
    tpl = tmp_path / "format_only.docx"
    doc.save(str(tpl))
    ext = extract_template(tpl)

    header = ext["preset_draft"]["header"]
    assert "text" not in header
    assert header["size_pt"] == 13
    assert header["bold"] is True
    assert header["align"] == "center"
    pn = ext["preset_draft"]["page_number"]
    assert pn["position"] == "center"
    assert pn["format"] == "{PAGE}"


def test_rebase_extraction_switches_default_roles_and_keeps_style_specs(tmp_path) -> None:
    from app.rules.extract import rebase_extraction
    from app.rules.spec import load_preset

    doc = Document()
    _install_doc_defaults(doc)
    normal = doc.styles["Normal"]
    _set_style_rpr(normal, size_pt=12)
    extra = doc.styles.add_style("正文补充", WD_STYLE_TYPE.PARAGRAPH)
    _set_style_rpr(extra, size_pt=11)
    doc.add_paragraph("第一段正文内容。")
    doc.add_paragraph("第二段正文内容。")
    doc.add_paragraph("第三段正文内容。")
    doc.add_paragraph("补充样式只用一次。", style=extra)
    tpl = tmp_path / "rebase.docx"
    doc.save(str(tpl))
    ext = extract_template(tpl)
    original_specs = ext["role_specs_by_style"]
    original_candidates = ext["style_candidates"]

    rebased = rebase_extraction(ext, "thesis_general")
    base = load_preset("thesis_general")
    assert rebased["default_roles"] == base["roles"]
    assert rebased["role_specs_by_style"] == original_specs
    assert rebased["style_candidates"] == original_candidates
    assert rebased["preset_draft"]["roles"]["keywords_cn"] == base["roles"]["keywords_cn"]
    # body 默认来源选择 usage_count 更大的 Normal 对应角色格式
    body_candidate = next(c for c in original_candidates if c["style_id"] == "Normal")
    assert rebased["preset_draft"]["roles"]["body"]["size_pt"] == original_specs["Normal"]["size_pt"]
    assert body_candidate["usage_count"] == 3
    assert rebased["preset_draft"]["table"] == base["table"]
    assert rebased["preset_draft"]["header"] == base["header"]
    assert rebased["preset_draft"]["page_number"] == base["page_number"]
    assert rebased["preset_draft"]["extends"] is None


def test_rebase_extraction_keeps_new_base_header_and_page_number_when_template_has_none(
    tmp_path: Path,
) -> None:
    from docx import Document

    from app.rules.extract import rebase_extraction
    from app.rules.spec import load_preset

    doc = Document()
    doc.add_paragraph("只有正文段落。")
    tpl = tmp_path / "no_header_footer.docx"
    doc.save(str(tpl))

    ext = extract_template(tpl)
    assert "header" not in ext["preset_draft"]
    assert "page_number" not in ext["preset_draft"]

    rebased = rebase_extraction(ext, "thesis_general")
    thesis = load_preset("thesis_general")
    assert rebased["preset_draft"]["header"] == thesis["header"]
    assert "text" not in rebased["preset_draft"]["header"]
    assert rebased["preset_draft"]["page_number"] == thesis["page_number"]
