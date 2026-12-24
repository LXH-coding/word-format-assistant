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
