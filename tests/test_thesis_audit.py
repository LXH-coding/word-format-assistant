from __future__ import annotations

from pathlib import Path

from docx import Document
from docx.shared import Mm
import pytest

from app.engine.apply_file import process_batch
from app.com.doc import read_para_state
from app.engine.apply_live import _apply_para_format
from app.engine.thesis_audit import build_thesis_audit
from app.rules.roles import classify_paragraphs
from app.rules.spec import ROLE_LABELS, load_preset


def test_thesis_general_preset_matches_11_class_spec() -> None:
    p = load_preset("thesis_general")
    assert p["name"] == "通用论文"
    roles = p["roles"]
    assert roles["title"]["size_pt"] == 26 and roles["title"]["font_cn"] == "黑体"
    assert roles["cover_cn_info"]["font_cn"] == "仿宋_GB2312" and roles["cover_cn_info"]["size_pt"] == 16
    assert roles["cover_en_title"]["size_pt"] == 22 and roles["cover_en_title"]["font_en"] == "Times New Roman"
    assert roles["heading1"]["size_pt"] == 18 and roles["heading1"]["page_break_before"] is True
    assert roles["heading1"]["space_before_lines"] == 1.0 and roles["heading1"]["space_after_lines"] == 1.0
    assert roles["heading2"]["size_pt"] == 15 and roles["heading2"]["space_before_lines"] == 0.5
    assert roles["heading3"]["size_pt"] == 14 and roles["heading3"]["space_before_lines"] == 0.25
    # 摘要 1.5 倍 vs 正文 1.25 倍
    assert roles["abstract_cn_body"]["line_spacing"] == {"type": "multiple", "value": 1.5}
    assert roles["abstract_en_body"]["line_spacing"] == {"type": "multiple", "value": 1.5}
    assert roles["body"]["line_spacing"] == {"type": "multiple", "value": 1.25}
    assert roles["toc_item"]["line_spacing"] == {"type": "multiple", "value": 1.25}
    assert roles["toc_item"]["size_pt"] == 12
    assert roles["caption_figure"]["size_pt"] == 10.5 and roles["caption_figure"]["bold"] is True
    assert roles["caption_table"]["bold"] is True and roles["caption_table"]["left_chars"] == 0
    assert roles["reference_item"]["size_pt"] == 12
    assert roles["reference_item"]["left_cm"] == 0.74
    assert roles["reference_item"]["hanging_cm"] == 0.74
    assert roles["reference_item"]["numbering"] == {
        "format": "[%1]",
        "style": "decimal",
        "start": 1,
    }
    assert p["citations"]["superscript"] is True
    assert "body" in p["citations"]["roles"]
    assert roles["keywords_cn"]["keyword_label_size_pt"] == 14 and roles["keywords_cn"]["keyword_body_size_pt"] == 12
    assert p["table"]["style"] == "three_line"
    assert p["table"]["top_pt"] == 1.5 and p["table"]["header_line_pt"] == 1.0
    assert p["table"]["row_height_min_mm"] == 8
    # 不强行写死学校专有页眉文字
    assert "text" not in p["header"]
    for role_key in roles:
        assert role_key in ROLE_LABELS


def test_roles_distinguish_abstract_toc_keywords_and_sources() -> None:
    items = [
        {"text": "摘  要", "style_name": "heading 1", "current": {}},
        {"text": "本文研究财务风险预警问题并构建模型，内容独立完整。", "style_name": "Normal", "current": {}},
        {"text": "关键词：财务风险；深度学习；预警", "style_name": "Normal", "current": {}},
        {"text": "Abstract", "style_name": "heading 1", "current": {}},
        {"text": "This thesis studies financial risk warning using deep learning methods.", "style_name": "Normal", "current": {}},
        {"text": "Keywords: Risk Warning; Deep Learning", "style_name": "Normal", "current": {}},
        {"text": "目  录", "style_name": "heading 1", "current": {}},
        {"text": "绪论", "style_name": "toc 1", "current": {}},
        {"text": "1.1 研究背景\t3", "style_name": "Normal", "current": {}},
        {"text": "1.1 研究背景", "style_name": "heading 2", "current": {}},
        {"text": "数据来源：国家统计局", "style_name": "数据来源", "current": {}},
        {"text": "图1.1 技术路线图", "style_name": "图标题", "current": {}},
        {"text": "表1.1 指标说明", "style_name": "表标题", "current": {}},
        {"text": "参考文献", "style_name": "heading 1", "current": {}},
        {"text": "Platt H D. Predicting bankruptcy with machine learning models[J]. 2020.", "style_name": "Normal", "current": {}},
    ]
    out = classify_paragraphs(items)
    roles = [r["role"] for r in out]
    assert roles == [
        "heading1",
        "abstract_cn_body",
        "keywords_cn",
        "heading1",
        "abstract_en_body",
        "keywords_en",
        "heading1",
        "toc_item",
        "toc_item",
        "heading2",
        "source_note",
        "caption_figure",
        "caption_table",
        "heading1",
        "reference_item",
    ]


def test_ooxml_apply_thesis_preset_idempotent(tmp_path: Path) -> None:
    src_dir = tmp_path / "src"
    src_dir.mkdir()
    doc = Document()
    doc.add_paragraph("基于深度学习的财务风险预警研究", style="Title")
    doc.add_paragraph("摘  要", style="Heading 1")
    doc.add_paragraph("本文研究财务风险预警模型并验证其有效性。", style="Normal")
    doc.add_paragraph("关键词：财务风险；深度学习；预警", style="Normal")
    doc.add_paragraph("目  录", style="Heading 1")
    doc.add_paragraph("1 绪论\t1", style="toc 1" if "toc 1" in [s.name for s in doc.styles] else None)
    doc.add_paragraph("1.1 研究背景", style="Heading 2")
    doc.add_paragraph("正文内容段落用于验证首行缩进与行距规范。", style="Normal")
    doc.add_paragraph("关键词占位之后，另起正文继续测试。", style="Normal")
    tbl = doc.add_table(rows=3, cols=2)
    for row in tbl.rows:
        for cell in row.cells:
            cell.text = "0.12"
    doc.save(src_dir / "sample.docx")

    r1 = process_batch(src_dir, "thesis_general", mode="apply", scope="all")
    assert r1["summary"]["failed"] == 0
    out_file = src_dir / "_格式化" / "sample.docx"
    assert out_file.is_file()
    import json
    # 直接把 out_file 复制到独立目录做单文件复查
    solo = tmp_path / "solo"
    solo.mkdir()
    (solo / "out.docx").write_bytes(out_file.read_bytes())
    chk = process_batch(solo, "thesis_general", mode="check", scope="all")
    report_data = json.loads(Path(chk["report_path"]).read_text(encoding="utf-8"))
    assert chk["success"] == 1
    res_file = report_data["files"][0]
    assert res_file["status"] == "done"
    assert res_file["check"]["summary"]["noncompliant_paras"] == 0, res_file["check"]["noncompliant"][:3]
    assert res_file["check"]["summary"]["noncompliant_tables"] == 0


class _FakeFont:
    def __init__(self, size: float = 12.0, bold: bool = False):
        self.Size = size
        self.Bold = -1 if bold else 0


class _FakeRange:
    def __init__(self, text: str):
        self.Text = text + "\r"
        self.Font = _FakeFont()


class _FakePara:
    def __init__(self, text: str):
        self.Range = _FakeRange(text)


class _FakeParagraphs:
    def __init__(self, texts: list[str]):
        self._items = [_FakePara(t) for t in texts]
        self.Count = len(self._items)

    def __call__(self, idx: int):
        return self._items[idx - 1]


class _FakeSections:
    Count = 0

    def __call__(self, idx: int):
        raise IndexError(idx)


class _FakeDoc:
    def __init__(self, texts: list[str]):
        self.Paragraphs = _FakeParagraphs(texts)
        self.Sections = _FakeSections()
        self.Tables = type("T", (), {"Count": 0})()


def test_thesis_audit_generates_11_items() -> None:
    preset = load_preset("thesis_general")
    texts = [
        "基于深度学习的财务风险预警模型构建与实证研究",
        "Research on Financial Risk Warning Model Based on Deep Learning Technology",
        "摘  要",
        "这是一段中文摘要正文。" * 45,
        "关键词：财务风险；深度学习；预警模型",
        "Abstract",
        "This is an English abstract paragraph for testing.",
        "Keywords: Risk Warning; Deep Learning; Forecasting",
        "目  录",
        "1.1 研究背景\t1",
        "绪论",
        "这是正文内容。" * 50,
        "致谢",
        "感谢导师指导。",
        "参考文献",
    ] + [f"[{i}] Author A. Title {i}[J]. Journal, 2024, 10(1): 1-10." for i in range(1, 43)]
    doc = _FakeDoc(texts)
    plan_result = {
        "items": [
            {"role": "body", "action": "already_ok", "text_preview": t[:40]} for t in texts
        ],
        "summary": {"tables_total": 0, "tables_to_change": 0},
    }
    audit = build_thesis_audit(doc, plan_result, preset)
    assert audit is not None
    assert len(audit["items"]) == 11
    assert [it["label"] for it in audit["items"]][:4] == ["封面（中文）", "封面（英文）", "中文摘要", "英文摘要"]
    by_id = {it["id"]: it for it in audit["items"]}
    assert by_id[3]["status"] == "ok"
    assert by_id[11]["issues"] == []


def test_live_paragraph_lines_use_line_unit_attributes() -> None:
    class _PF:
        LineUnitBefore = 0.5
        LineUnitAfter = 0.5
        SpaceBefore = 6.0
        SpaceAfter = 6.0
        LineSpacing = 15.0
        LineSpacingRule = 5
        Alignment = 0
        OutlineLevel = 10
        PageBreakBefore = 0

        def __getattr__(self, name):
            raise AttributeError(name)

        def __setattr__(self, name, value):
            if name == "SpaceBefore" and getattr(self, "LineUnitBefore", 0) not in (0, 0.0):
                raise AssertionError("Word ignores SpaceBefore while LineUnitBefore is set")
            object.__setattr__(self, name, value)

    class _Para:
        def __init__(self):
            self.Format = _PF()
            self.Range = type("R", (), {"Font": _FakeFont(15.0)})()

    p = _Para()
    st = read_para_state(p, {"space_before_lines": 1, "space_after_lines": 1, "page_break_before": True})
    assert st["space_before_lines"] == 0.5 and st["space_after_lines"] == 0.5
    warnings: list[str] = []
    _apply_para_format(
        p.Format,
        {"space_before_lines": 1.0, "space_after_lines": 1.0, "page_break_before": True},
        15.0,
        warnings,
    )
    assert warnings == []
    assert p.Format.LineUnitBefore == 1.0 and p.Format.LineUnitAfter == 1.0
    assert p.Format.PageBreakBefore == -1
    st2 = read_para_state(p, {"space_before_lines": 1, "space_after_lines": 1})
    assert st2["space_before_lines"] == 1.0 and st2["space_after_lines"] == 1.0
