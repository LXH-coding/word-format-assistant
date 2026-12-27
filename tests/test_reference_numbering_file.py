from __future__ import annotations

import json
import shutil
import zipfile
from pathlib import Path

from docx import Document
from docx.oxml import OxmlElement
from docx.oxml.ns import qn
from lxml import etree

from app.engine.apply_file import process_batch

W_NS = "http://schemas.openxmlformats.org/wordprocessingml/2006/main"
W = f"{{{W_NS}}}"
NS = {"w": W_NS}


def _create_thesis_doc(path: Path) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    doc = Document()
    doc.add_paragraph("基于OOXML的论文格式研究")
    doc.add_paragraph("已有研究[1]表明，规范化处理能够显著提高效率。")
    doc.add_paragraph("相关研究[1-3]对此进行了进一步讨论。")
    doc.add_paragraph("参考文献")

    first = doc.add_paragraph()
    first.add_run("[1]")
    first.add_run(" ")
    first_content = first.add_run("张三. 中国图书馆分类法研究[J]. 图书情报工作, 2020.")
    first_content.italic = True

    doc.add_paragraph("[2] 李四. 数字图书馆服务研究[J]. 情报学报, 2021.")
    doc.save(str(path))
    return path


def _add_ref_field(paragraph, instruction: str, result: str) -> None:
    begin_run = paragraph.add_run()
    begin = OxmlElement("w:fldChar")
    begin.set(qn("w:fldCharType"), "begin")
    begin_run._r.append(begin)

    code_run = paragraph.add_run()
    instr = OxmlElement("w:instrText")
    instr.set(qn("xml:space"), "preserve")
    instr.text = instruction
    code_run._r.append(instr)

    separate_run = paragraph.add_run()
    separate = OxmlElement("w:fldChar")
    separate.set(qn("w:fldCharType"), "separate")
    separate_run._r.append(separate)

    paragraph.add_run(result)

    end_run = paragraph.add_run()
    end = OxmlElement("w:fldChar")
    end.set(qn("w:fldCharType"), "end")
    end_run._r.append(end)


def _read_xml(path: Path, part: str) -> etree._Element:
    with zipfile.ZipFile(path, "r") as archive:
        return etree.fromstring(archive.read(part))


def _paragraph_text(paragraph: etree._Element) -> str:
    return "".join(node.text or "" for node in paragraph.findall(".//w:t", NS))


def _body_paragraphs(root: etree._Element) -> list[etree._Element]:
    return root.findall(".//w:body/w:p", NS)


def _run_text(run: etree._Element) -> str:
    parts: list[str] = []
    for child in run:
        if child.tag == W + "t":
            parts.append(child.text or "")
        elif child.tag == W + "tab":
            parts.append("\t")
    return "".join(parts)


def _apply(source: Path, out_dir: Path | None = None) -> tuple[dict, Path]:
    result = process_batch(
        source,
        "thesis_general",
        mode="apply",
        scope="all",
        open_paths=[],
        out_dir=out_dir,
    )
    assert result["status"] == "done"
    assert result["success"] == 1
    assert result["failed"] == 0
    return result, Path(result["results"][0]["output_path"])


def _check(source: Path, out_dir: Path) -> dict:
    result = process_batch(
        source,
        "thesis_general",
        mode="check",
        scope="all",
        open_paths=[],
        out_dir=out_dir,
    )
    assert result["status"] == "done"
    assert result["success"] == 1
    return result["results"][0]["check"]


def _abstract_count(path: Path, level_text: str) -> int:
    numbering = _read_xml(path, "word/numbering.xml")
    count = 0
    for abstract in numbering.findall("w:abstractNum", NS):
        for level in abstract.findall("w:lvl", NS):
            ilvl = (level.get(W + "ilvl") or "").strip()
            if ilvl and ilvl != "0":
                continue
            lvl_text = level.find("w:lvlText", NS)
            if lvl_text is not None and lvl_text.get(W + "val") == level_text:
                count += 1
            break
    return count


def test_thesis_general_reference_numbering_and_citation_superscript(tmp_path: Path) -> None:
    source = tmp_path / "source"
    source.mkdir()
    _create_thesis_doc(source / "thesis.docx")

    _, output = _apply(source)
    root = _read_xml(output, "word/document.xml")
    paragraphs = _body_paragraphs(root)
    texts = [_paragraph_text(paragraph) for paragraph in paragraphs]
    assert texts[1] == "已有研究[1]表明，规范化处理能够显著提高效率。"
    assert texts[2] == "相关研究[1-3]对此进行了进一步讨论。"
    assert texts[3] == "参考文献"
    assert texts[4] == "张三. 中国图书馆分类法研究[J]. 图书情报工作, 2020."
    assert texts[5] == "李四. 数字图书馆服务研究[J]. 情报学报, 2021."

    numbering = _read_xml(output, "word/numbering.xml")
    nums_by_id = {num.get(W + "numId"): num for num in numbering.findall("w:num", NS)}
    reference_num_ids: list[str] = []
    for paragraph, text in zip(paragraphs[4:], texts[4:]):
        assert not text.startswith("[1]")
        assert not text.startswith("[2]")
        ppr = paragraph.find("w:pPr", NS)
        assert ppr is not None
        num_pr = ppr.find("w:numPr", NS)
        assert num_pr is not None
        ilvl = num_pr.find("w:ilvl", NS)
        assert ilvl is not None and ilvl.get(W + "val") == "0"
        num_id = num_pr.find("w:numId", NS)
        assert num_id is not None
        reference_num_ids.append(num_id.get(W + "val") or "")
        ind = ppr.find("w:ind", NS)
        assert ind is not None
        assert ind.get(W + "left") == "420"
        assert ind.get(W + "hanging") == "420"

    assert reference_num_ids[0] == reference_num_ids[1]
    num_entry = nums_by_id[reference_num_ids[0]]
    abstract_id = num_entry.find("w:abstractNumId", NS)
    assert abstract_id is not None
    abstract = next(
        item
        for item in numbering.findall("w:abstractNum", NS)
        if item.get(W + "abstractNumId") == abstract_id.get(W + "val")
    )
    level = next(
        item
        for item in abstract.findall("w:lvl", NS)
        if (item.get(W + "ilvl") or "").strip() == "0"
    )
    assert level.find("w:start", NS).get(W + "val") == "1"
    assert level.find("w:numFmt", NS).get(W + "val") == "decimal"
    assert level.find("w:lvlText", NS).get(W + "val") == "[%1]"
    assert level.find("w:lvlJc", NS).get(W + "val") == "left"
    tab = level.find("w:pPr/w:tabs/w:tab", NS)
    assert tab is not None and tab.get(W + "pos") == "420"
    level_ind = level.find("w:pPr/w:ind", NS)
    assert level_ind is not None
    assert level_ind.get(W + "left") == "420"
    assert level_ind.get(W + "hanging") == "420"

    superscript_texts: list[str] = []
    for paragraph in paragraphs[1:3]:
        for run in paragraph.findall(".//w:r", NS):
            rpr = run.find("w:rPr", NS)
            vert_align = rpr.find("w:vertAlign", NS) if rpr is not None else None
            if vert_align is not None and vert_align.get(W + "val") == "superscript":
                superscript_texts.append(_run_text(run))
    assert "[1]" in superscript_texts
    assert "[1-3]" in superscript_texts

    first_content_run = next(
        run for run in paragraphs[4].findall(".//w:r", NS) if _run_text(run).startswith("张三.")
    )
    first_content_rpr = first_content_run.find("w:rPr", NS)
    assert first_content_rpr is not None
    assert first_content_rpr.find("w:i", NS) is not None

    check_source = tmp_path / "check_source"
    check_source.mkdir()
    shutil.copy2(output, check_source / "thesis.docx")
    check = _check(check_source, tmp_path / "check_out")
    assert check["summary"]["noncompliant_paras"] == 0, json.dumps(
        check["noncompliant"], ensure_ascii=False, indent=2
    )

    second_source = tmp_path / "second_source"
    second_source.mkdir()
    shutil.copy2(output, second_source / "thesis.docx")
    _, second_output = _apply(second_source)
    assert _abstract_count(output, "[%1]") == 1
    assert _abstract_count(second_output, "[%1]") == 1

    second_root = _read_xml(second_output, "word/document.xml")
    second_paragraphs = _body_paragraphs(second_root)
    assert _paragraph_text(second_paragraphs[4]) == "张三. 中国图书馆分类法研究[J]. 图书情报工作, 2020."
    assert _paragraph_text(second_paragraphs[5]) == "李四. 数字图书馆服务研究[J]. 情报学报, 2021."
    second_text = _paragraph_text(second_paragraphs[1])
    assert second_text == "已有研究[1]表明，规范化处理能够显著提高效率。"


def test_reference_prefix_is_removed_across_runs_without_losing_run_format(tmp_path: Path) -> None:
    source = tmp_path / "source"
    source.mkdir()
    path = source / "cross_runs.docx"
    doc = Document()
    doc.add_paragraph("论文题目")
    doc.add_paragraph("参考文献")
    paragraph = doc.add_paragraph()
    paragraph.add_run("[3]")
    paragraph.add_run("\t")
    content = paragraph.add_run("王五. 跨 run 前缀清理研究[J]. 测试学报, 2022.")
    content.bold = True
    doc.save(str(path))

    _, output = _apply(source)
    root = _read_xml(output, "word/document.xml")
    reference = _body_paragraphs(root)[2]
    assert _paragraph_text(reference) == "王五. 跨 run 前缀清理研究[J]. 测试学报, 2022."
    content_run = next(
        run for run in reference.findall(".//w:r", NS) if _run_text(run).startswith("王五.")
    )
    content_rpr = content_run.find("w:rPr", NS)
    assert content_rpr is not None
    assert content_rpr.find("w:b", NS) is not None


def test_short_reference_items_stay_reference_items_in_check(tmp_path: Path) -> None:
    source = tmp_path / "source"
    source.mkdir()
    path = source / "short_refs.docx"
    doc = Document()
    doc.add_paragraph("论文题目")
    doc.add_paragraph("正文引用[1]。")
    doc.add_paragraph("参考文献")
    doc.add_paragraph("[1] 张三. 文献.")
    doc.add_paragraph("[2] 李四. 文献.")
    doc.save(str(path))

    _, output = _apply(source)
    check_source = tmp_path / "check_source"
    check_source.mkdir()
    shutil.copy2(output, check_source / "short_refs.docx")
    check = _check(check_source, tmp_path / "check_out")
    assert check["summary"]["noncompliant_paras"] == 0, json.dumps(
        check["noncompliant"], ensure_ascii=False, indent=2
    )


def test_citation_superscript_preserves_ref_field_and_formats_result(tmp_path: Path) -> None:
    source = tmp_path / "source"
    source.mkdir()
    path = source / "field_citation.docx"
    doc = Document()
    doc.add_paragraph("论文题目")
    body = doc.add_paragraph("开始测试")
    _add_ref_field(body, " REF _Ref30503 \\r \\h ", "[1]")
    doc.add_paragraph("参考文献")
    reference = doc.add_paragraph()
    reference.add_run("张三. 文献一[J]. 学报, 2020.")
    reference._p.insert(
        0,
        etree.Element(W + "bookmarkStart", {W + "id": "0", W + "name": "_Ref30503"}),
    )
    doc.save(str(path))

    _, output = _apply(source)
    root = _read_xml(output, "word/document.xml")
    paragraphs = _body_paragraphs(root)
    body_xml = etree.tostring(paragraphs[1], encoding="unicode")

    assert body_xml.count("fldCharType=\"begin\"") == 1
    assert body_xml.count("fldCharType=\"separate\"") == 1
    assert body_xml.count("fldCharType=\"end\"") == 1
    assert " REF _Ref30503 \\r \\h " in body_xml

    result_run = next(
        run
        for run in paragraphs[1].findall(".//w:r", NS)
        if _run_text(run) == "[1]"
    )
    result_rpr = result_run.find("w:rPr", NS)
    assert result_rpr is not None
    vert_align = result_rpr.find("w:vertAlign", NS)
    assert vert_align is not None
    assert vert_align.get(W + "val") == "superscript"

    check_source = tmp_path / "check_source"
    check_source.mkdir()
    shutil.copy2(output, check_source / "field_citation.docx")
    check = _check(check_source, tmp_path / "check_out")
    assert check["summary"]["noncompliant_paras"] == 0, json.dumps(
        check["noncompliant"], ensure_ascii=False, indent=2
    )


def test_reference_continuations_and_marker_variants_apply(tmp_path: Path) -> None:
    source = tmp_path / "source"
    source.mkdir()
    doc = Document()
    for text in (
        "论文题目",
        "正文引用[1]。",
        "参考文献",
        "[1] 张三. 文献一[J]. 学报, 2020.",
        "续行内容并入第一条。",
        "［ 2 ］ 李四. 文献二[J]. 学报, 2021.",
        "3. 王五. 文献三[J]. 学报, 2022.",
        "[4]",
        "赵六. 文献四[J]. 学报, 2023.",
        "致谢",
        "感谢导师。",
    ):
        doc.add_paragraph(text)
    doc.save(str(source / "refs.docx"))

    _, output = _apply(source)
    paragraphs = _body_paragraphs(_read_xml(output, "word/document.xml"))
    texts = [_paragraph_text(p) for p in paragraphs]
    assert texts[3] == "张三. 文献一[J]. 学报, 2020."
    assert texts[4] == "续行内容并入第一条。"
    assert texts[5] == "李四. 文献二[J]. 学报, 2021."
    assert texts[6] == "王五. 文献三[J]. 学报, 2022."
    assert texts[7] == ""
    assert texts[8] == "赵六. 文献四[J]. 学报, 2023."
    assert texts[9] == "致谢"
    assert texts[10] == "感谢导师。"

    def num_info(paragraph: etree._Element) -> tuple[str | None, str | None, str | None]:
        ppr = paragraph.find("w:pPr", NS)
        num_pr = ppr.find("w:numPr", NS) if ppr is not None else None
        ind = ppr.find("w:ind", NS) if ppr is not None else None
        num_id = None
        if num_pr is not None:
            num_id_el = num_pr.find("w:numId", NS)
            num_id = num_id_el.get(W + "val") if num_id_el is not None else None
        left = ind.get(W + "left") if ind is not None else None
        hanging = ind.get(W + "hanging") if ind is not None else None
        return num_id, left, hanging

    item_ids = [num_info(paragraphs[idx])[0] for idx in (3, 5, 6, 7)]
    assert all(num_id for num_id in item_ids)
    assert len(set(item_ids)) == 1
    for idx in (4, 8):
        num_id, left, hanging = num_info(paragraphs[idx])
        assert num_id is None
        assert (left, hanging) == ("420", "420")
    for idx in (9, 10):
        assert num_info(paragraphs[idx])[0] is None

    check_source = tmp_path / "check_source"
    check_source.mkdir()
    shutil.copy2(output, check_source / "refs.docx")
    check = _check(check_source, tmp_path / "check_out")
    assert check["summary"]["noncompliant_paras"] == 0, json.dumps(
        check["noncompliant"], ensure_ascii=False, indent=2
    )

    second_source = tmp_path / "second_source"
    second_source.mkdir()
    shutil.copy2(output, second_source / "refs.docx")
    _, second_output = _apply(second_source)
    second_paragraphs = _body_paragraphs(_read_xml(second_output, "word/document.xml"))
    assert [_paragraph_text(p) for p in second_paragraphs] == texts
    assert [num_info(second_paragraphs[idx])[0] for idx in (3, 5, 6, 7)] == item_ids
    assert [num_info(second_paragraphs[idx])[0] for idx in (4, 8)] == [None, None]


def test_numeric_reference_markers_strip_once_and_keep_year_content(tmp_path: Path) -> None:
    source = tmp_path / "source"
    source.mkdir()
    doc = Document()
    for text in (
        "论文题目",
        "正文引用[1]。",
        "参考文献",
        "1. 张三. 文献一[J]. 学报, 2020.",
        "2. 李四. 文献二[J]. 学报, 2021.",
        "3. 2020. 统计年鉴[M]. 北京: 统计出版社.",
    ):
        doc.add_paragraph(text)
    doc.save(str(source / "numeric.docx"))

    _, output = _apply(source)
    paragraphs = _body_paragraphs(_read_xml(output, "word/document.xml"))
    texts = [_paragraph_text(p) for p in paragraphs]
    assert texts[3] == "张三. 文献一[J]. 学报, 2020."
    assert texts[4] == "李四. 文献二[J]. 学报, 2021."
    assert texts[5] == "2020. 统计年鉴[M]. 北京: 统计出版社."

    second_source = tmp_path / "second_source"
    second_source.mkdir()
    shutil.copy2(output, second_source / "numeric.docx")
    _, second_output = _apply(second_source)
    second_paragraphs = _body_paragraphs(_read_xml(second_output, "word/document.xml"))
    assert [_paragraph_text(p) for p in second_paragraphs] == texts
    for paragraph in second_paragraphs[3:6]:
        ppr = paragraph.find("w:pPr", NS)
        assert ppr is not None and ppr.find("w:numPr", NS) is not None


def test_title_variant_and_exit_word_stop_reference_numbering(tmp_path: Path) -> None:
    source = tmp_path / "source"
    source.mkdir()
    doc = Document()
    for text in (
        "论文题目",
        "正文引用[1]。",
        "第六章 参考文献",
        "［1］ 张三. 文献一[J]. 学报, 2020.",
        "10.1000/xyz. DOI 开头的续行",
        "第2章 研究设计[M]. 北京: 科学出版社, 2020.",
        "[2] 李四. 文献二[J]. 学报, 2021.",
        "Appendix A",
        "附录内容不是文献。",
    ):
        doc.add_paragraph(text)
    doc.save(str(source / "variant.docx"))

    _, output = _apply(source)
    paragraphs = _body_paragraphs(_read_xml(output, "word/document.xml"))
    texts = [_paragraph_text(p) for p in paragraphs]

    def has_num(paragraph: etree._Element) -> bool:
        ppr = paragraph.find("w:pPr", NS)
        return bool(ppr is not None and ppr.find("w:numPr", NS) is not None)

    assert texts[2] == "第六章 参考文献"
    assert texts[3] == "张三. 文献一[J]. 学报, 2020."
    assert texts[4] == "10.1000/xyz. DOI 开头的续行"
    assert texts[5] == "第2章 研究设计[M]. 北京: 科学出版社, 2020."
    assert texts[6] == "李四. 文献二[J]. 学报, 2021."
    assert [has_num(paragraphs[idx]) for idx in (3, 4, 5, 6, 7, 8)] == [
        True,
        False,
        False,
        True,
        False,
        False,
    ]

    check_source = tmp_path / "check_source"
    check_source.mkdir()
    shutil.copy2(output, check_source / "variant.docx")
    check = _check(check_source, tmp_path / "check_out")
    assert check["summary"]["noncompliant_paras"] == 0, json.dumps(
        check["noncompliant"], ensure_ascii=False, indent=2
    )
