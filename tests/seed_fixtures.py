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
    _set_style_fonts(doc.styles["Normal"], "仿宋_GB2312", "Times New Roman", 16)
    doc.styles["Normal"].paragraph_format.line_spacing = Pt(28)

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
