from __future__ import annotations

import sys
import tempfile
from pathlib import Path

from docx import Document
from docx.oxml import OxmlElement
from docx.oxml.ns import qn
from docx.shared import Mm, Pt


def _set_style_fonts(style, cn: str, en: str, size_pt: float, bold: bool | None = None) -> None:
    style.font.name = en
    style.font.size = Pt(size_pt)
    if bold is not None:
        style.font.bold = bold
    rpr = style.element.get_or_add_rPr()
    rfonts = rpr.find(qn("w:rFonts"))
    if rfonts is None:
        rfonts = OxmlElement("w:rFonts")
        rpr.insert(0, rfonts)
    rfonts.set(qn("w:eastAsia"), cn)
    rfonts.set(qn("w:ascii"), en)
    rfonts.set(qn("w:hAnsi"), en)


def _add_page_field(paragraph) -> None:
    fld = OxmlElement("w:fldSimple")
    fld.set(qn("w:instr"), " PAGE ")
    run = OxmlElement("w:r")
    text = OxmlElement("w:t")
    text.text = "1"
    run.append(text)
    fld.append(run)
    paragraph._p.append(fld)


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


def _setup_page(doc: Document) -> None:
    section = doc.sections[0]
    section.page_width = Mm(210)
    section.page_height = Mm(297)
    section.top_margin = Mm(37)
    section.bottom_margin = Mm(35)
    section.left_margin = Mm(28)
    section.right_margin = Mm(26)
    section.header_distance = Mm(15)
    section.footer_distance = Mm(17)


def build_gongwen(path: Path) -> Path:
    doc = Document()
    _setup_page(doc)
    _set_style_fonts(doc.styles["Normal"], "宋体", "Times New Roman", 12)
    doc.styles["Normal"].paragraph_format.line_spacing = Pt(20)

    doc.add_paragraph("关于开展年度检查工作的通知")
    doc.add_paragraph("各有关单位：")
    doc.add_paragraph("为规范文档排版工作，现将有关事项通知如下。")
    doc.add_paragraph("一、总体要求")
    doc.add_paragraph("坚持统一标准、分类实施的原则，稳步推进规范化建设。")
    doc.add_paragraph("（一）工作目标")
    doc.add_paragraph("2026年底前完成全部存量文档整理。")
    doc.add_paragraph("1. 具体安排")
    doc.add_paragraph("（1）落实责任分工")
    doc.add_paragraph("")
    doc.add_paragraph("附件：1. 检查工作安排表")
    doc.add_paragraph("2026年12月24日")
    doc.save(str(path))
    return path


def build_thesis(path: Path) -> Path:
    doc = Document()
    _setup_page(doc)
    _set_style_fonts(doc.styles["Normal"], "宋体", "Times New Roman", 12)
    _set_style_fonts(doc.styles["Heading 1"], "黑体", "Times New Roman", 16, bold=True)

    doc.add_paragraph("面向办公场景的自动排版方法研究")
    doc.add_paragraph("第1章 绪论")
    doc.add_paragraph("1.1 研究背景")
    doc.add_paragraph("随着数字化办公的普及，公文与论文排版效率问题日益突出。")
    doc.add_paragraph("1.1.1 国内研究现状")
    doc.add_paragraph("国内学者在文档结构化处理方面开展了大量研究。")
    doc.add_paragraph("图1 技术路线图")
    doc.add_paragraph("表1 方法对比结果")
    table = doc.add_table(rows=2, cols=2)
    table.cell(0, 0).text = "方法"
    table.cell(0, 1).text = "准确率"
    table.cell(1, 0).text = "规则方法"
    table.cell(1, 1).text = "95%"
    doc.add_paragraph("参考文献")
    doc.add_paragraph("[1] 张三. 文档排版技术研究[J]. 计算机应用, 2025.")
    doc.add_paragraph("[2] Li S. Formatting automation[J]. Software Engineering, 2024.")
    doc.save(str(path))
    return path


def build_thesis_live_regression(path: Path) -> Path:
    doc = Document()
    _setup_page(doc)
    _set_style_fonts(doc.styles["Normal"], "宋体", "Times New Roman", 12)
    _set_style_fonts(doc.styles["Heading 1"], "黑体", "Times New Roman", 18, bold=True)

    doc.add_paragraph("实时引用链路回归测试论文")
    doc.add_paragraph("第1章 绪论")
    doc.add_paragraph("已有研究[1]表明，真实 Office 中的自动编号与引用上标需要保持一致。")
    ref_body = doc.add_paragraph("交叉引用测试：")
    _add_ref_field(ref_body, " REF _RefLiveFirst \\r \\h ", "[1]")
    ref_body.add_run("；相关研究[1-3]与[1，2]也需要逐段上标。")
    doc.add_paragraph("参考文献")

    first = doc.add_paragraph()
    first.add_run("[1] ")
    bookmark_start = OxmlElement("w:bookmarkStart")
    bookmark_start.set(qn("w:id"), "0")
    bookmark_start.set(qn("w:name"), "_RefLiveFirst")
    first._p.append(bookmark_start)
    first.add_run("张三. 实时引用链路研究[J]. 测试学报, 2025.")
    bookmark_end = OxmlElement("w:bookmarkEnd")
    bookmark_end.set(qn("w:id"), "0")
    first._p.append(bookmark_end)
    doc.add_paragraph("[2] 李四. Office 交叉引用实践[J]. 软件工程, 2024.")
    doc.save(str(path))
    return path


def build_thesis_reference_variants(path: Path) -> Path:
    """多段条目 + 全角/带空格编号 + DOI/第…续行 + 标题变体 + REF 交叉引用 + 致谢结尾。"""
    doc = Document()
    _setup_page(doc)
    _set_style_fonts(doc.styles["Normal"], "宋体", "Times New Roman", 12)
    _set_style_fonts(doc.styles["Heading 1"], "黑体", "Times New Roman", 18, bold=True)

    doc.add_paragraph("参考文献识别加固回归测试论文")
    doc.add_paragraph("第1章 绪论")
    doc.add_paragraph("已有研究[1]表明，参考文献区识别需要兼容多段条目与 DOI 续行。")
    ref_body = doc.add_paragraph("交叉引用测试：")
    _add_ref_field(ref_body, " REF _RefVariantFirst \\r \\h ", "[1]")
    ref_body.add_run("；相关研究[1-2]也需要逐段上标。")
    doc.add_paragraph("第六章 参考文献")

    first = doc.add_paragraph()
    first.add_run("［1］ ")
    bookmark_start = OxmlElement("w:bookmarkStart")
    bookmark_start.set(qn("w:id"), "0")
    bookmark_start.set(qn("w:name"), "_RefVariantFirst")
    first._p.append(bookmark_start)
    first.add_run("张三. 多段条目识别研究[J]. 测试学报, 2025.")
    bookmark_end = OxmlElement("w:bookmarkEnd")
    bookmark_end.set(qn("w:id"), "0")
    first._p.append(bookmark_end)
    doc.add_paragraph("该条目在原文中拆成两段，这一段应作为续行并入上一条。")
    doc.add_paragraph("续行第二段：仍并入第一条，不应新增编号。")
    doc.add_paragraph("[ 2 ] 李四. 带 DOI 续行的文献[J]. 软件工程, 2024.")
    doc.add_paragraph("10.1000/wordfmt.2025.001 续行以 DOI 开头，仍属于上一条文献。")
    doc.add_paragraph("第3章 研究设计[M]. 北京: 科学出版社, 2023.")
    doc.add_paragraph("[3] 王五. 第三条文献[M]. 北京: 科学出版社, 2023.")
    doc.add_paragraph("致谢")
    doc.add_paragraph("感谢导师的指导。")
    doc.save(str(path))
    return path


def build_table_header(path: Path) -> Path:
    doc = Document()
    _setup_page(doc)
    _set_style_fonts(doc.styles["Normal"], "宋体", "Times New Roman", 12)
    section = doc.sections[0]
    section.header.paragraphs[0].text = "内部资料 注意保存"
    footer_p = section.footer.paragraphs[0]
    footer_p.text = ""
    _add_page_field(footer_p)

    doc.add_paragraph("季度工作汇总表说明")
    doc.add_paragraph("下表汇总了各部门季度完成情况。")
    table = doc.add_table(rows=4, cols=3)
    headers = ["部门", "完成事项", "备注"]
    for col, text in enumerate(headers):
        table.cell(0, col).text = text
    for row in range(1, 4):
        table.cell(row, 0).text = f"部门{row}"
        table.cell(row, 1).text = f"完成事项{row}"
        table.cell(row, 2).text = "按期完成"
    doc.add_paragraph("特此说明。")
    doc.save(str(path))
    return path


def make_fixtures(out_dir: str | Path | None = None) -> dict[str, Path]:
    target_dir = Path(out_dir) if out_dir else Path(tempfile.gettempdir()) / "word-format-assistant-fixtures"
    target_dir.mkdir(parents=True, exist_ok=True)
    return {
        "gongwen": build_gongwen(target_dir / "gongwen_sample.docx"),
        "thesis": build_thesis(target_dir / "thesis_sample.docx"),
        "thesis_live_regression": build_thesis_live_regression(
            target_dir / "thesis_live_regression_base.docx"
        ),
        "thesis_reference_variants": build_thesis_reference_variants(
            target_dir / "thesis_reference_variants.docx"
        ),
        "table_header": build_table_header(target_dir / "table_header_sample.docx"),
    }


def main() -> int:
    out_dir = Path(sys.argv[1]) if len(sys.argv) > 1 else None
    paths = make_fixtures(out_dir)
    for name, path in paths.items():
        print(f"{name}: {path}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
