from __future__ import annotations

import hashlib
import json
import os
import re
import threading
import time
import zipfile
from pathlib import Path
from typing import Any

import pytest
from docx import Document
from docx.enum.section import WD_SECTION
from docx.shared import Pt
from lxml import etree

import app.main as main_module
from app.engine.apply_file import (
    OUTPUT_DIR_NAME,
    REPORT_FILE_NAME,
    WPS_PRIVATE_WARNING,
    is_file_in_use,
    process_batch,
)
from app.rules.spec import installed_fonts_from_registry, resolve_fonts
from tests.seed_fixtures import build_table_header

W_NS = "http://schemas.openxmlformats.org/wordprocessingml/2006/main"
R_NS = "http://schemas.openxmlformats.org/officeDocument/2006/relationships"
REL_NS = "http://schemas.openxmlformats.org/package/2006/relationships"
CT_NS = "http://schemas.openxmlformats.org/package/2006/content-types"
WPS_NS = "http://schemas.wps.cn/wps/2013/main"
W = f"{{{W_NS}}}"
R = f"{{{R_NS}}}"
NS = {"w": W_NS, "r": R_NS, "rel": REL_NS, "ct": CT_NS}


def _sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _mtime_ns(path: Path) -> int:
    return path.stat().st_mtime_ns


def _create_doc(path: Path, paragraphs: list[str], with_table: bool = False) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    doc = Document()
    for text in paragraphs:
        doc.add_paragraph(text)
    if with_table:
        table = doc.add_table(rows=3, cols=2)
        table.cell(0, 0).text = "列一"
        table.cell(0, 1).text = "列二"
        table.cell(1, 0).text = "数据一"
        table.cell(1, 1).text = "数据二"
        table.cell(2, 0).text = "汇总一"
        table.cell(2, 1).text = "汇总二"
    doc.save(str(path))
    return path


def _rewrite_zip(path: Path, replacements: dict[str, bytes] | None = None, additions: dict[str, bytes] | None = None) -> None:
    replacements = replacements or {}
    additions = additions or {}
    with zipfile.ZipFile(path, "r") as source:
        infos = source.infolist()
        contents = {info.filename: source.read(info.filename) for info in infos}
        names = [info.filename for info in infos]
    contents.update(replacements)
    tmp = path.with_name(f"{path.name}.rewrite.tmp")
    try:
        with zipfile.ZipFile(tmp, "w") as output:
            for info in infos:
                out_info = zipfile.ZipInfo(info.filename, date_time=info.date_time)
                out_info.compress_type = info.compress_type
                out_info.external_attr = info.external_attr
                output.writestr(out_info, contents[info.filename])
            for name, data in additions.items():
                if name not in names:
                    output.writestr(name, data, compress_type=zipfile.ZIP_DEFLATED)
        os.replace(tmp, path)
    finally:
        if tmp.exists():
            tmp.unlink(missing_ok=True)


def _inject_wps_namespace(path: Path) -> None:
    with zipfile.ZipFile(path, "r") as zf:
        root = etree.fromstring(zf.read("word/document.xml"))
    nsmap = {key: value for key, value in root.nsmap.items() if key}
    nsmap["wps"] = WPS_NS
    new_root = etree.Element(root.tag, nsmap=nsmap)
    new_root.attrib.update(root.attrib)
    new_root.text = root.text
    for child in list(root):
        new_root.append(child)
    new_root.set(f"{{{WPS_NS}}}privateFlag", "1")
    xml = etree.tostring(new_root, xml_declaration=True, encoding="UTF-8", standalone=True)
    _rewrite_zip(path, replacements={"word/document.xml": xml})


def _read_xml(path: Path, part: str) -> etree._Element:
    with zipfile.ZipFile(path, "r") as zf:
        return etree.fromstring(zf.read(part))


def _zip_names(path: Path) -> set[str]:
    with zipfile.ZipFile(path, "r") as zf:
        return set(zf.namelist())


def _base_preset() -> dict[str, Any]:
    return {
        "name": "批量测试预设",
        "roles": {
            "title": {
                "font_cn": "黑体",
                "font_en": "Times New Roman",
                "size_pt": 22,
                "bold": True,
                "align": "center",
                "line_spacing": {"type": "multiple", "value": 1.2},
                "space_before_pt": 6,
                "space_after_pt": 12,
                "first_line_chars": 0,
                "outline_level": 10,
            },
            "heading1": {
                "font_cn": "黑体",
                "font_en": "Times New Roman",
                "size_pt": 16,
                "bold": True,
                "align": "left",
                "outline_level": 1,
                "first_line_chars": 0,
                "space_before_pt": 12,
                "space_after_pt": 6,
                "line_spacing": {"type": "multiple", "value": 1.3},
            },
            "body": {
                "font_cn": "宋体",
                "font_en": "Times New Roman",
                "size_pt": 12,
                "bold": False,
                "align": "justify",
                "line_spacing": {"type": "multiple", "value": 1.3},
                "first_line_chars": 2,
                "left_chars": 0,
                "right_chars": 0,
                "space_before_pt": 0,
                "space_after_pt": 4,
                "outline_level": 10,
            },
            "table_text": {
                "font_cn": "宋体",
                "font_en": "Times New Roman",
                "size_pt": 10.5,
                "bold": False,
                "align": "center",
                "first_line_chars": 0,
                "line_spacing": {"type": "single"},
            },
            "skip": {},
        },
    }


def test_scan_filter_relative_output_occupancy_and_failure_continue(tmp_path: Path) -> None:
    source = tmp_path / "source"
    source.mkdir()
    preset = {
        "name": "字体测试",
        "roles": {"body": {"font_cn": "宋体", "size_pt": 16, "bold": False}},
    }
    body_text = "这是一个用于批量处理测试的正文段落。"
    ok_file = _create_doc(source / "nested" / "ok.docx", [body_text])
    open_file = _create_doc(source / "open.docx", [body_text])
    broken_file = source / "broken.docx"
    broken_file.write_bytes(b"this is not a zip package")
    temp_file = source / "nested" / "~$temp.docx"
    temp_file.write_bytes(ok_file.read_bytes())
    legacy_file = source / "legacy.doc"
    legacy_file.write_bytes(b"legacy doc")
    macro_file = source / "macro.docm"
    macro_file.write_bytes(b"macro docm")
    other_file = source / "notes.txt"
    other_file.write_text("not a document", encoding="utf-8")
    existing_out = source / OUTPUT_DIR_NAME / "old.docx"
    existing_out.parent.mkdir()
    existing_out.write_bytes(ok_file.read_bytes())

    tracked = [ok_file, open_file, broken_file, existing_out]
    before = {path: (_sha256(path), _mtime_ns(path)) for path in tracked}
    result = process_batch(
        source,
        preset,
        mode="apply",
        scope="font",
        open_paths=[{"full_name": str(open_file)}],
    )

    assert result["status"] == "done"
    assert result["total"] == 3
    assert result["success"] == 1
    assert result["skipped"] == 1
    assert result["failed"] == 1
    assert result["ignored"] == {
        "temporary": 1,
        "doc": 1,
        "docm": 1,
        "other_non_docx": 1,
    }
    reasons = {item["file"]: item for item in result["ignored_items"]}
    assert ".doc 旧格式" in reasons["legacy.doc"]["reason"]
    assert ".docm" in reasons["macro.docm"]["reason"]
    assert "临时文件" in reasons["nested\\~$temp.docx"]["reason"]

    by_path = {item["relative_path"]: item for item in result["results"]}
    assert by_path["nested\\ok.docx"]["status"] == "done"
    skipped = by_path["open.docx"]
    assert skipped["status"] == "skipped"
    assert "被 Word/WPS 占用" in skipped["reason"]
    failed = by_path["broken.docx"]
    assert failed["status"] == "failed"
    assert failed["error"]

    out_root = source / OUTPUT_DIR_NAME
    assert (out_root / "nested" / "ok.docx").is_file()
    assert not (out_root / "open.docx").exists()
    assert not (out_root / "broken.docx").exists()
    assert not (out_root / "legacy.doc").exists()
    assert not (out_root / "macro.docm").exists()
    assert _sha256(existing_out) == before[existing_out][0]

    for path in tracked:
        assert _sha256(path) == before[path][0]
        assert _mtime_ns(path) == before[path][1]
    assert is_file_in_use(ok_file, [str(ok_file)])
    assert not is_file_in_use(ok_file, [str(open_file)])


def test_font_scope_writes_rpr_without_changing_paragraph_spacing(tmp_path: Path) -> None:
    source = tmp_path / "source"
    source.mkdir()
    doc_path = source / "font_only.docx"
    doc = Document()
    paragraph = doc.add_paragraph("这是一个用于验证字体范围隔离的正文段落。")
    paragraph.paragraph_format.line_spacing = Pt(20)
    doc.save(str(doc_path))
    before_bytes = doc_path.read_bytes()
    before_mtime = _mtime_ns(doc_path)

    preset = {
        "name": "字体范围",
        "roles": {
            "body": {
                "font_cn": "宋体",
                "font_en": "Times New Roman",
                "size_pt": 16,
                "bold": True,
                "align": "center",
                "line_spacing": {"type": "exact", "pt": 32},
                "first_line_chars": 2,
            }
        },
    }
    resolved, _ = resolve_fonts(preset, installed_fonts_from_registry())
    result = process_batch(source, preset, mode="apply", scope="font", open_paths=set())
    assert result["success"] == 1
    output = Path(result["results"][0]["output_path"])

    root = _read_xml(output, "word/document.xml")
    para = root.find(".//w:body/w:p", NS)
    assert para is not None
    rpr = para.find("w:r/w:rPr", NS)
    assert rpr is not None
    rfonts = rpr.find("w:rFonts", NS)
    assert rfonts is not None
    assert rfonts.get(W + "eastAsia") == resolved["roles"]["body"]["font_cn"]
    assert rfonts.get(W + "ascii") == resolved["roles"]["body"]["font_en"]
    assert rfonts.get(W + "hAnsi") == resolved["roles"]["body"]["font_en"]
    assert rpr.find("w:sz", NS).get(W + "val") == "32"
    assert rpr.find("w:szCs", NS).get(W + "val") == "32"
    assert rpr.find("w:b", NS).get(W + "val") == "1"

    ppr = para.find("w:pPr", NS)
    assert ppr is not None
    spacing = ppr.find("w:spacing", NS)
    assert spacing is not None
    assert spacing.get(W + "line") == "400"
    assert spacing.get(W + "lineRule") == "exact"
    assert ppr.find("w:jc", NS) is None
    assert ppr.find("w:ind", NS) is None

    assert doc_path.read_bytes() == before_bytes
    assert _mtime_ns(doc_path) == before_mtime


def test_all_scope_page_header_footer_table_and_private_namespace(tmp_path: Path) -> None:
    source = tmp_path / "source"
    source.mkdir()
    doc_path = _create_doc(
        source / "nested" / "full.docx",
        [
            "年度工作总结报告",
            "一、总体情况",
            "这是用于验证完整批量规范化流程的正文段落。",
        ],
        with_table=True,
    )
    _inject_wps_namespace(doc_path)
    keep_bytes = b"\x00\x01wps-private-binary-keep\xff"
    _rewrite_zip(doc_path, additions={"customXml/keep.bin": keep_bytes})
    before_hash = _sha256(doc_path)
    before_mtime = _mtime_ns(doc_path)

    preset = _base_preset()
    preset["page"] = {
        "paper": "A3",
        "margin_top_mm": 30,
        "margin_bottom_mm": 25,
        "margin_left_mm": 28,
        "margin_right_mm": 26,
        "header_mm": 15,
        "footer_mm": 17.5,
    }
    preset["header"] = {"text": "内部资料 注意保存"}
    preset["page_number"] = {
        "format": "- {PAGE} -",
        "position": "center",
        "font_en": "Times New Roman",
        "size_pt": 10.5,
    }
    preset["table"] = {
        "style": "three_line",
        "top_pt": 1.5,
        "bottom_pt": 1.5,
        "header_line_pt": 0.75,
        "header_rows": 1,
        "align": "center",
        "cell_vertical_align": "center",
        "repeat_header": True,
        "width": "window",
    }
    resolved, _ = resolve_fonts(preset, installed_fonts_from_registry())
    result = process_batch(source, preset, mode="apply", scope="all", open_paths=set())
    assert result["status"] == "done"
    assert result["success"] == 1
    item = result["results"][0]
    assert item["status"] == "done"
    assert WPS_PRIVATE_WARNING in item["warnings"]
    assert WPS_PRIVATE_WARNING in result["warnings"]
    assert item["modified_tables"] == 1
    output = Path(item["output_path"])
    assert output == (source / OUTPUT_DIR_NAME / "nested" / "full.docx").resolve()

    names = _zip_names(output)
    assert "word/header1.xml" in names
    assert "word/footer1.xml" in names
    with zipfile.ZipFile(output, "r") as out_zip, zipfile.ZipFile(doc_path, "r") as src_zip:
        assert out_zip.read("customXml/keep.bin") == keep_bytes
        assert "wps" in out_zip.read("word/document.xml").decode("utf-8")
        rels_xml = etree.fromstring(out_zip.read("word/_rels/document.xml.rels"))
        ct_xml = etree.fromstring(out_zip.read("[Content_Types].xml"))
        header_xml = etree.fromstring(out_zip.read("word/header1.xml"))
        footer_xml = etree.fromstring(out_zip.read("word/footer1.xml"))
        assert out_zip.read("word/styles.xml") == src_zip.read("word/styles.xml")

    header_rel = next(
        rel
        for rel in rels_xml.findall(f"{{{REL_NS}}}Relationship")
        if rel.get("Type") == "http://schemas.openxmlformats.org/officeDocument/2006/relationships/header"
    )
    footer_rel = next(
        rel
        for rel in rels_xml.findall(f"{{{REL_NS}}}Relationship")
        if rel.get("Type") == "http://schemas.openxmlformats.org/officeDocument/2006/relationships/footer"
    )
    overrides = {
        ov.get("PartName"): ov.get("ContentType") for ov in ct_xml.findall(f"{{{CT_NS}}}Override")
    }
    assert overrides["/word/header1.xml"].endswith("header+xml")
    assert overrides["/word/footer1.xml"].endswith("footer+xml")
    assert "".join(header_xml.itertext()).strip() == "内部资料 注意保存"
    footer_instr = [el.get(W + "instr") or "" for el in footer_xml.findall(".//w:fldSimple", NS)]
    assert any("PAGE" in instr for instr in footer_instr)

    root = _read_xml(output, "word/document.xml")
    assert root.get(f"{{{WPS_NS}}}privateFlag") == "1"
    sect = root.find(".//w:sectPr", NS)
    assert sect is not None
    pg_sz = sect.find("w:pgSz", NS)
    assert pg_sz.get(W + "w") == "16838"
    assert pg_sz.get(W + "h") == "23811"
    pg_mar = sect.find("w:pgMar", NS)
    expected_margins = {
        "top": 30,
        "bottom": 25,
        "left": 28,
        "right": 26,
        "header": 15,
        "footer": 17.5,
    }
    for attr, mm_value in expected_margins.items():
        assert pg_mar.get(W + attr) == str(int(round(mm_value * 1440.0 / 25.4)))
    header_ref = sect.find("w:headerReference", NS)
    footer_ref = sect.find("w:footerReference", NS)
    assert header_ref is not None and header_ref.get(W + "type") == "default"
    assert header_ref.get(R + "id") == header_rel.get("Id")
    assert footer_ref is not None and footer_ref.get(W + "type") == "default"
    assert footer_ref.get(R + "id") == footer_rel.get("Id")

    body_paras = root.findall("w:body/w:p", NS)
    assert len(body_paras) == 3
    assert body_paras[0].find("w:pPr/w:outlineLvl", NS).get(W + "val") == "9"
    assert body_paras[1].find("w:pPr/w:outlineLvl", NS).get(W + "val") == "0"
    assert body_paras[2].find("w:pPr/w:outlineLvl", NS).get(W + "val") == "9"
    body_ind = body_paras[2].find("w:pPr/w:ind", NS)
    assert body_ind.get(W + "firstLineChars") == "200"
    body_spacing = body_paras[2].find("w:pPr/w:spacing", NS)
    assert body_spacing.get(W + "line") == "312"
    assert body_spacing.get(W + "lineRule") == "auto"
    assert body_spacing.get(W + "after") == "80"
    body_rpr = body_paras[2].find("w:r/w:rPr", NS)
    assert body_rpr.find("w:rFonts", NS).get(W + "eastAsia") == resolved["roles"]["body"]["font_cn"]

    table = root.find(".//w:tbl", NS)
    assert table is not None
    tbl_pr = table.find("w:tblPr", NS)
    assert tbl_pr.find("w:jc", NS).get(W + "val") == "center"
    tbl_borders = tbl_pr.find("w:tblBorders", NS)
    assert tbl_borders.find("w:top", NS).get(W + "val") == "single"
    assert tbl_borders.find("w:top", NS).get(W + "sz") == "12"
    assert tbl_borders.find("w:bottom", NS).get(W + "val") == "single"
    assert tbl_borders.find("w:bottom", NS).get(W + "sz") == "12"
    for side in ("left", "right", "insideH", "insideV"):
        assert tbl_borders.find(f"w:{side}", NS).get(W + "val") == "nil"
    rows = table.findall("w:tr", NS)
    assert rows[0].find("w:trPr/w:tblHeader", NS) is not None
    assert rows[1].find("w:trPr/w:tblHeader", NS) is None
    header_cell_border = rows[0].find("w:tc/w:tcPr/w:tcBorders", NS)
    assert header_cell_border.find("w:bottom", NS).get(W + "val") == "single"
    assert header_cell_border.find("w:bottom", NS).get(W + "sz") == "6"
    assert rows[1].find("w:tc/w:tcPr/w:tcBorders", NS) is None
    assert rows[1].find("w:tc/w:tcPr/w:vAlign", NS).get(W + "val") == "center"

    reopened = Document(str(output))
    assert reopened.sections[0].header.paragraphs[0].text == "内部资料 注意保存"
    assert reopened.sections[0].page_width.twips == 16838
    assert _sha256(doc_path) == before_hash
    assert _mtime_ns(doc_path) == before_mtime


def test_existing_header_footer_parts_are_updated_without_touching_document_xml(tmp_path: Path) -> None:
    source = tmp_path / "source"
    source.mkdir()
    doc_path = build_table_header(source / "existing.docx")
    preset = _base_preset()
    preset["header"] = {"text": "更新后的页眉"}
    preset["page_number"] = {"format": "{PAGE}", "position": "center", "font_en": "Times New Roman", "size_pt": 12}
    result = process_batch(source, preset, mode="apply", scope="header_footer", open_paths=set())
    assert result["success"] == 1
    output = Path(result["results"][0]["output_path"])
    out_names = _zip_names(output)
    assert {name for name in out_names if name.startswith("word/header") and name.endswith(".xml")} == {
        "word/header1.xml"
    }
    assert {name for name in out_names if name.startswith("word/footer") and name.endswith(".xml")} == {
        "word/footer1.xml"
    }
    with zipfile.ZipFile(output, "r") as out_zip, zipfile.ZipFile(doc_path, "r") as src_zip:
        assert out_zip.read("word/document.xml") == src_zip.read("word/document.xml")
        assert out_zip.read("word/styles.xml") == src_zip.read("word/styles.xml")
    header_xml = _read_xml(output, "word/header1.xml")
    assert "".join(header_xml.itertext()).strip() == "更新后的页眉"
    footer_xml = _read_xml(output, "word/footer1.xml")
    instrs = [el.get(W + "instr") or "" for el in footer_xml.findall(".//w:fldSimple", NS)]
    instrs += [el.text or "" for el in footer_xml.findall(".//w:instrText", NS)]
    assert sum(bool("PAGE" in re.findall(r"[A-Za-z]+", ins.upper())) for ins in instrs) == 1
    footer_p = footer_xml.find("w:p", NS)
    assert footer_p.find("w:pPr/w:jc", NS).get(W + "val") == "center"
    reopened = Document(str(output))
    assert reopened.sections[0].header.paragraphs[0].text == "更新后的页眉"


def test_header_is_added_to_first_section_when_only_later_section_has_reference(tmp_path: Path) -> None:
    source = tmp_path / "source"
    source.mkdir()
    doc_path = source / "sections.docx"
    doc = Document()
    doc.add_paragraph("第一节正文。")
    doc.add_section(WD_SECTION.NEW_PAGE)
    doc.add_paragraph("第二节正文。")
    second_header = doc.sections[1].header
    second_header.is_linked_to_previous = False
    second_header.paragraphs[0].text = "第二节页眉"
    doc.save(str(doc_path))

    preset = {"name": "分节页眉", "header": {"text": "统一页眉"}}
    check = process_batch(source, preset, mode="check", scope="header_footer", open_paths=set())
    check_report = json.loads(Path(check["report_path"]).read_text(encoding="utf-8"))
    assert any("页眉文字" in change for change in check_report["files"][0]["check"]["extra_changes"])

    result = process_batch(source, preset, mode="apply", scope="header_footer", open_paths=set())
    assert result["success"] == 1
    output = Path(result["results"][0]["output_path"])
    root = _read_xml(output, "word/document.xml")
    sections = root.findall(".//w:sectPr", NS)
    assert len(sections) == 2
    refs = [section.find("w:headerReference", NS) for section in sections]
    assert all(ref is not None and ref.get(W + "type") == "default" for ref in refs)
    assert refs[0].get(R + "id") == refs[1].get(R + "id")
    reopened = Document(str(output))
    assert reopened.sections[0].header.paragraphs[0].text == "统一页眉"
    assert reopened.sections[1].header.paragraphs[0].text == "统一页眉"


def test_grid_table_and_none_table_border_behavior(tmp_path: Path) -> None:
    source_grid = tmp_path / "grid"
    source_grid.mkdir()
    grid_doc = _create_doc(source_grid / "grid.docx", ["表格测试正文。"], with_table=True)
    grid_before = (_sha256(grid_doc), _mtime_ns(grid_doc))
    preset_grid = {
        "name": "全框线",
        "table": {
            "style": "grid",
            "top_pt": 1.5,
            "bottom_pt": 1.5,
            "header_line_pt": 0.75,
            "header_rows": 2,
            "align": "center",
            "repeat_header": True,
        },
    }
    result = process_batch(source_grid, preset_grid, mode="apply", scope="table", open_paths=set())
    assert result["success"] == 1
    grid_out = Path(result["results"][0]["output_path"])
    root = _read_xml(grid_out, "word/document.xml")
    borders = root.find(".//w:tbl/w:tblPr/w:tblBorders", NS)
    assert borders is not None
    for side in ("top", "left", "bottom", "right", "insideH", "insideV"):
        assert borders.find(f"w:{side}", NS).get(W + "val") == "single"
    assert borders.find("w:top", NS).get(W + "sz") == "12"
    assert borders.find("w:insideH", NS).get(W + "sz") == "6"
    rows = root.findall(".//w:tbl/w:tr", NS)
    assert len(rows) == 3
    assert rows[0].find("w:trPr/w:tblHeader", NS) is not None
    assert rows[1].find("w:trPr/w:tblHeader", NS) is not None
    assert rows[2].find("w:trPr/w:tblHeader", NS) is None
    assert _sha256(grid_doc) == grid_before[0]
    assert _mtime_ns(grid_doc) == grid_before[1]

    source_none = tmp_path / "none"
    source_none.mkdir()
    none_doc = _create_doc(source_none / "none.docx", ["不修改框线。"], with_table=True)
    root = _read_xml(none_doc, "word/document.xml")
    tbl_pr = root.find(".//w:tbl/w:tblPr", NS)
    custom_borders = etree.SubElement(tbl_pr, W + "tblBorders")
    custom_top = etree.SubElement(custom_borders, W + "top")
    custom_top.set(W + "val", "double")
    custom_top.set(W + "sz", "12")
    _rewrite_zip(
        none_doc,
        replacements={
            "word/document.xml": etree.tostring(root, xml_declaration=True, encoding="UTF-8", standalone=True)
        },
    )
    before_borders = _read_xml(none_doc, "word/document.xml").find(".//w:tbl/w:tblPr/w:tblBorders", NS)
    preset_none = {
        "name": "不处理框线",
        "table": {"style": "none", "align": "center", "repeat_header": True, "header_rows": 1},
    }
    result = process_batch(source_none, preset_none, mode="apply", scope="table", open_paths=set())
    assert result["success"] == 1
    none_out = Path(result["results"][0]["output_path"])
    out_root = _read_xml(none_out, "word/document.xml")
    after_borders = out_root.find(".//w:tbl/w:tblPr/w:tblBorders", NS)
    assert etree.tostring(before_borders, method="c14n") == etree.tostring(after_borders, method="c14n")
    assert out_root.find(".//w:tbl/w:tblPr/w:jc", NS).get(W + "val") == "center"
    assert out_root.find(".//w:tbl/w:tr/w:trPr/w:tblHeader", NS) is not None


def test_check_mode_writes_only_report_and_continues_on_failures(tmp_path: Path) -> None:
    source = tmp_path / "source"
    source.mkdir()
    valid_doc = _create_doc(
        source / "nested" / "valid.docx",
        [
            "这是检查模式下的正文段落，内容较长且以句号结束。",
            "1. 具体安排",
        ],
    )
    _inject_wps_namespace(valid_doc)
    occupied_doc = _create_doc(source / "occupied.docx", ["被占用的文档。"])
    broken_doc = source / "broken.docx"
    broken_doc.write_bytes(b"broken zip")

    preset = _base_preset()
    preset["page"] = {"paper": "A3", "margin_top_mm": 30}
    preset["header"] = {"text": "检查页眉"}
    preset["page_number"] = {"format": "{PAGE}", "position": "center"}
    tracked = [valid_doc, occupied_doc, broken_doc]
    before = {path: (_sha256(path), _mtime_ns(path)) for path in tracked}

    result = process_batch(
        source,
        preset,
        mode="check",
        scope="all",
        open_paths={str(occupied_doc)},
    )
    assert result["status"] == "done"
    assert result["report_path"]
    report_path = Path(result["report_path"])
    assert report_path.is_absolute()
    assert report_path == (source / OUTPUT_DIR_NAME / REPORT_FILE_NAME).resolve()
    out_root = source / OUTPUT_DIR_NAME
    produced = sorted(path.relative_to(out_root).as_posix() for path in out_root.rglob("*") if path.is_file())
    assert produced == [REPORT_FILE_NAME]
    assert not list(out_root.rglob("*.docx"))

    report = json.loads(report_path.read_text(encoding="utf-8"))
    assert report["summary"]["files_total"] == 3
    assert report["summary"]["files_ok"] == 1
    assert report["summary"]["files_skipped"] == 1
    assert report["summary"]["files_failed"] == 1
    assert report["summary"]["noncompliant_paras_total"] > 0
    assert report["summary"]["uncertain_paras_total"] >= 1
    assert WPS_PRIVATE_WARNING in report["warnings"]
    by_file = {item["file"]: item for item in report["files"]}
    valid_entry = by_file["nested\\valid.docx"]
    valid_check = valid_entry["check"]
    assert valid_check["summary"]["noncompliant_paras"] > 0
    assert valid_check["summary"]["uncertain_paras"] >= 1
    assert valid_check["noncompliant"]
    assert valid_check["extra_changes"]
    assert WPS_PRIVATE_WARNING in valid_check["warnings"]
    assert "被 Word/WPS 占用" in by_file["occupied.docx"]["reason"]
    assert by_file["broken.docx"]["status"] == "failed"
    assert by_file["broken.docx"]["reason"]

    for path in tracked:
        assert _sha256(path) == before[path][0]
        assert _mtime_ns(path) == before[path][1]


def test_cancel_event_stops_between_files(tmp_path: Path) -> None:
    source = tmp_path / "source"
    source.mkdir()
    for name in ("a.docx", "b.docx", "c.docx"):
        _create_doc(source / name, ["用于取消测试的正文段落。"])
    preset = {"name": "取消测试", "roles": {"body": {"font_cn": "宋体", "size_pt": 16}}}
    cancel = threading.Event()

    def on_progress(payload: dict[str, Any]) -> None:
        if payload["stage"] == "done" and payload["processed"] == 1:
            cancel.set()

    result = process_batch(
        source,
        preset,
        mode="apply",
        scope="font",
        open_paths=set(),
        cancel_event=cancel,
        progress_cb=on_progress,
    )
    assert result["status"] == "cancelled"
    assert result["total"] == 3
    assert result["processed"] == 1
    assert result["success"] == 1
    assert result["cancelled"] == 2
    out_root = source / OUTPUT_DIR_NAME
    outputs = sorted(path.name for path in out_root.rglob("*.docx"))
    assert outputs == ["a.docx"]
    for name in ("a.docx", "b.docx", "c.docx"):
        assert (source / name).is_file()


def test_output_dir_cannot_overwrite_source(tmp_path: Path) -> None:
    doc_path = _create_doc(tmp_path / "doc.docx", ["用于路径保护的正文段落。"])
    preset = {"name": "路径保护", "roles": {"body": {"font_cn": "宋体"}}}
    with pytest.raises(ValueError, match="输出目录"):
        process_batch(tmp_path, preset, mode="apply", open_paths=set(), out_dir=tmp_path)
    assert doc_path.is_file()


def test_api_batch_thread_cancel_and_write_guard(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    entered = threading.Event()
    seen: dict[str, Any] = {}

    def fake_process_batch(
        src_dir: Path,
        preset: dict[str, Any],
        mode: str = "apply",
        scope: str = "all",
        open_paths: Any = None,
        cancel_event: threading.Event | None = None,
        progress_cb: Any = None,
        out_dir: Any = None,
    ) -> dict[str, Any]:
        seen["open_paths"] = open_paths
        if progress_cb is not None:
            progress_cb(
                {
                    "processed": 0,
                    "total": 1,
                    "current_file": "a.docx",
                    "stage": "processing",
                    "success": 0,
                    "skipped": 0,
                    "failed": 0,
                }
            )
        entered.set()
        assert cancel_event is not None
        cancel_event.wait(3)
        cancelled = cancel_event.is_set()
        return {
            "status": "cancelled" if cancelled else "done",
            "mode": mode,
            "scope": scope,
            "source_dir": str(src_dir),
            "out_dir": str(Path(src_dir) / OUTPUT_DIR_NAME),
            "report_path": None,
            "total": 1,
            "processed": 1,
            "success": 0 if cancelled else 1,
            "skipped": 0,
            "failed": 0,
            "cancelled": 1 if cancelled else 0,
            "summary": {
                "total": 1,
                "processed": 1,
                "success": 0 if cancelled else 1,
                "skipped": 0,
                "failed": 0,
                "cancelled": 1 if cancelled else 0,
                "ignored": {"temporary": 0, "doc": 0, "docm": 0, "other_non_docx": 0},
            },
            "ignored": {"temporary": 0, "doc": 0, "docm": 0, "other_non_docx": 0},
            "ignored_items": [],
            "results": [],
            "warnings": [],
            "message": "fake",
        }

    monkeypatch.setattr("app.engine.apply_file.process_batch", fake_process_batch)
    api = main_module.Api()
    started = api.start_batch(str(tmp_path), "office_common", "apply", "all")
    assert started["ok"] is True
    batch_id = started["batch_id"]
    assert entered.wait(2)

    blocked = api.start_batch(str(tmp_path), "office_common", "apply", "all")
    assert blocked["ok"] is False
    assert "已有写批处理" in blocked["error"]

    running = api.get_batch_status(batch_id)
    assert running["ok"] is True
    assert running["status"] == "running"
    assert running["total"] == 1
    assert running["current_file"] == "a.docx"
    assert seen["open_paths"] is None

    cancelled = api.cancel_batch(batch_id)
    assert cancelled["ok"] is True
    assert cancelled["cancelled"] is True
    deadline = time.time() + 3
    final = api.get_batch_status(batch_id)
    while final["status"] == "running" and time.time() < deadline:
        time.sleep(0.02)
        final = api.get_batch_status(batch_id)
    assert final["status"] == "cancelled"
    assert final["cancel_requested"] is True
    assert final["result"]["status"] == "cancelled"


def _body_paragraph_with_preset(tmp_path: Path, preset: dict[str, Any]) -> tuple[Path, etree._Element]:
    source = tmp_path / "source"
    source.mkdir(parents=True, exist_ok=True)
    doc_path = _create_doc(
        source / "style_toggle.docx",
        ["这是用于验证套用样式开关的正文段落，内容足够长且以句号结束。"],
    )
    result = process_batch(source, preset, mode="apply", scope="all", open_paths=set())
    assert result["success"] == 1
    output = Path(result["results"][0]["output_path"])
    return output, _read_xml(output, "word/document.xml")


def test_apply_style_false_keeps_pstyle_but_still_applies_font_and_paragraph(tmp_path: Path) -> None:
    preset = {
        "name": "不套样式",
        "roles": {
            "body": {
                "font_cn": "宋体",
                "font_en": "Times New Roman",
                "size_pt": 14,
                "apply_style": False,
            }
        },
    }
    output, root = _body_paragraph_with_preset(tmp_path / "false", preset)
    para = root.find(".//w:body/w:p", NS)
    assert para is not None
    assert para.find("w:pPr/w:pStyle", NS) is None
    assert para.find("w:pPr/w:spacing", NS) is None
    rpr = para.find("w:r/w:rPr", NS)
    assert rpr.find("w:sz", NS).get(W + "val") == "28"
    assert rpr.find("w:rFonts", NS).get(W + "eastAsia") == "宋体"


def test_apply_style_default_and_true_write_pstyle(tmp_path: Path) -> None:
    base = {
        "name": "套样式",
        "roles": {
            "body": {
                "font_cn": "宋体",
                "font_en": "Times New Roman",
                "size_pt": 12,
            }
        },
    }
    _, root_default = _body_paragraph_with_preset(tmp_path / "default", base)
    para_default = root_default.find(".//w:body/w:p", NS)
    assert para_default is not None
    pstyle_default = para_default.find("w:pPr/w:pStyle", NS)
    assert pstyle_default is not None and pstyle_default.get(W + "val") == "Normal"

    explicit = {
        "name": "显式套样式",
        "roles": {
            "body": {
                "font_cn": "宋体",
                "font_en": "Times New Roman",
                "size_pt": 12,
                "apply_style": True,
            }
        },
    }
    _, root_true = _body_paragraph_with_preset(tmp_path / "true", explicit)
    para_true = root_true.find(".//w:body/w:p", NS)
    assert para_true is not None
    pstyle_true = para_true.find("w:pPr/w:pStyle", NS)
    assert pstyle_true is not None and pstyle_true.get(W + "val") == "Normal"


def test_header_bold_only_and_align_only_keep_existing_text(tmp_path: Path) -> None:
    for name, header_spec, check in (
        ("bold_only", {"bold": True}, "bold"),
        ("align_only", {"align": "center"}, "align"),
    ):
        base = tmp_path / name
        source = base / "source"
        source.mkdir(parents=True)
        doc_path = build_table_header(source / "header.docx")
        preset = {"name": f"页眉-{name}", "header": header_spec}
        result = process_batch(source, preset, mode="apply", scope="header_footer", open_paths=set())
        assert result["success"] == 1
        output = Path(result["results"][0]["output_path"])
        header_xml = _read_xml(output, "word/header1.xml")
        assert "".join(header_xml.itertext()).strip() == "内部资料 注意保存"
        if check == "bold":
            runs = header_xml.findall(".//w:r", NS)
            assert any(
                r.find("w:rPr/w:b", NS) is not None
                and r.find("w:rPr/w:b", NS).get(W + "val") == "1"
                for r in runs
            )
        else:
            jc = header_xml.find(".//w:pPr/w:jc", NS)
            assert jc is not None and jc.get(W + "val") == "center"


def test_header_text_and_bold_writes_bold_run(tmp_path: Path) -> None:
    source = tmp_path / "source"
    source.mkdir()
    build_table_header(source / "header.docx")
    preset = {"name": "新页眉加粗", "header": {"text": "新页眉文字", "bold": True}}
    result = process_batch(source, preset, mode="apply", scope="header_footer", open_paths=set())
    assert result["success"] == 1
    output = Path(result["results"][0]["output_path"])
    header_xml = _read_xml(output, "word/header1.xml")
    assert "".join(header_xml.itertext()).strip() == "新页眉文字"
    run = header_xml.find(".//w:r", NS)
    assert run is not None
    bold = run.find("w:rPr/w:b", NS)
    assert bold is not None and bold.get(W + "val") == "1"


def test_thesis_general_header_font_only_keeps_existing_school_text(tmp_path: Path) -> None:
    from app.rules.spec import load_preset

    source = tmp_path / "source"
    source.mkdir()
    build_table_header(source / "thesis_header.docx")
    preset = load_preset("thesis_general")
    result = process_batch(source, preset, mode="apply", scope="header_footer", open_paths=set())
    assert result["success"] == 1
    output = Path(result["results"][0]["output_path"])
    header_xml = _read_xml(output, "word/header1.xml")
    assert "".join(header_xml.itertext()).strip() == "内部资料 注意保存"
    jc = header_xml.find(".//w:pPr/w:jc", NS)
    assert jc is not None and jc.get(W + "val") == "center"
    run = header_xml.find(".//w:r", NS)
    assert run is not None
    rpr = run.find("w:rPr", NS)
    assert rpr is not None
    assert rpr.find("w:rFonts", NS).get(W + "eastAsia") == "楷体_GB2312"
    assert rpr.find("w:sz", NS).get(W + "val") == "28"
    assert rpr.find("w:b", NS) is not None
