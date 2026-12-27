from __future__ import annotations

from datetime import datetime
from pathlib import Path

from docx import Document
from docx.shared import Mm
from lxml import etree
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


class _FakeSection:
    def __init__(self, doc: "_FakeDoc"):
        self._doc = doc

    @property
    def Headers(self):
        self._doc.headers_accessed = True
        pytest.fail("论文审查不得访问 COM Headers")


class _FakeSections:
    def __init__(self, count: int, doc: "_FakeDoc"):
        self.Count = count
        self._doc = doc

    def __call__(self, idx: int):
        if 1 <= idx <= self.Count:
            return _FakeSection(self._doc)
        raise IndexError(idx)


class _FailingContent:
    @property
    def WordOpenXML(self):
        raise RuntimeError("无法读取 WordOpenXML")


class _FakeDoc:
    def __init__(
        self,
        texts: list[str],
        *,
        word_openxml: str | None = None,
        section_count: int = 1,
        content_error: bool = False,
    ):
        self.Paragraphs = _FakeParagraphs(texts)
        self.headers_accessed = False
        self.Sections = _FakeSections(section_count, self)
        self.Tables = type("T", (), {"Count": 0})()
        if content_error:
            self.Content = _FailingContent()
        elif word_openxml is not None:
            self.Content = type("C", (), {"WordOpenXML": word_openxml})()


PKG_NS = "http://schemas.microsoft.com/office/2006/xmlPackage"
W_NS = "http://schemas.openxmlformats.org/wordprocessingml/2006/main"


def _flat_opc_with_headers(
    header_texts: list[str] | None = None,
    *,
    include_document: bool = True,
) -> str:
    pkg = etree.Element(f"{{{PKG_NS}}}package", nsmap={"pkg": PKG_NS})

    def add_xml_part(name: str, root: etree._Element) -> None:
        part = etree.SubElement(
            pkg,
            f"{{{PKG_NS}}}part",
            {f"{{{PKG_NS}}}name": name, f"{{{PKG_NS}}}contentType": "application/xml"},
        )
        xdata = etree.SubElement(part, f"{{{PKG_NS}}}xmlData")
        xdata.append(root)

    if include_document:
        document = etree.Element(f"{{{W_NS}}}document", nsmap={"w": W_NS})
        body = etree.SubElement(document, f"{{{W_NS}}}body")
        paragraph = etree.SubElement(body, f"{{{W_NS}}}p")
        run = etree.SubElement(paragraph, f"{{{W_NS}}}r")
        text = etree.SubElement(run, f"{{{W_NS}}}t")
        text.text = "正文内容"
        add_xml_part("/word/document.xml", document)

    for idx, header_text in enumerate(header_texts or [], start=1):
        header = etree.Element(f"{{{W_NS}}}hdr", nsmap={"w": W_NS})
        paragraph = etree.SubElement(header, f"{{{W_NS}}}p")
        run = etree.SubElement(paragraph, f"{{{W_NS}}}r")
        text = etree.SubElement(run, f"{{{W_NS}}}t")
        text.text = header_text
        add_xml_part(f"/word/header{idx}.xml", header)

    return etree.tostring(pkg, encoding="utf-8", xml_declaration=True).decode("utf-8")


def _thesis_texts(ref_years: list[int]) -> list[str]:
    refs = [
        f"[{idx}] Author A. Title {idx}[J]. Journal of Testing, {year}, 10(1): 1-10."
        for idx, year in enumerate(ref_years, start=1)
    ]
    return [
        "基于深度学习的财务风险预警模型构建与实证研究",
        "Research on Financial Risk Warning Model Based on Deep Learning",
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
    ] + refs


def _build_audit(
    texts: list[str],
    *,
    word_openxml: str | None = None,
    section_count: int = 1,
    content_error: bool = False,
    current_year: int | None = None,
) -> tuple[dict, _FakeDoc]:
    doc = _FakeDoc(
        texts,
        word_openxml=word_openxml,
        section_count=section_count,
        content_error=content_error,
    )
    plan_result = {
        "items": [{"role": "body", "action": "already_ok", "text_preview": t[:40]} for t in texts],
        "summary": {"tables_total": 0, "tables_to_change": 0},
    }
    audit = build_thesis_audit(doc, plan_result, load_preset("thesis_general"), current_year=current_year)
    assert audit is not None
    assert doc.headers_accessed is False
    return audit, doc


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
    doc = _FakeDoc(texts, word_openxml=_flat_opc_with_headers(["XX大学硕士学位论文"]))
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
    assert by_id[6]["status"] == "ok"
    assert by_id[11]["issues"] == []
    assert doc.headers_accessed is False


def test_thesis_audit_header_uses_ooxml_and_never_touches_com_headers() -> None:
    audit, doc = _build_audit(
        _thesis_texts([2024] * 42),
        word_openxml=_flat_opc_with_headers(["XX大学硕士学位论文"]),
        section_count=2,
        current_year=2026,
    )
    item6 = audit["items"][5]
    assert item6["status"] == "ok"
    assert item6["issues"] == []
    assert any("检测到页眉「XX大学硕士学位论文」" in note for note in item6["notes"])
    assert doc.headers_accessed is False


@pytest.mark.parametrize(
    ("word_openxml", "content_error"),
    [
        (_flat_opc_with_headers([]), False),
        (_flat_opc_with_headers([""]), False),
        (_flat_opc_with_headers(["  \n "]), False),
        (_flat_opc_with_headers(["XX大学硕士学位论文"], include_document=False), False),
        ("not xml", False),
        (None, False),
        (None, True),
    ],
)
def test_thesis_audit_missing_header_parts_are_treated_as_no_header(
    word_openxml: str | None,
    content_error: bool,
) -> None:
    audit, doc = _build_audit(
        _thesis_texts([2024] * 42),
        word_openxml=word_openxml,
        section_count=2,
        content_error=content_error,
        current_year=2026,
    )
    item6 = audit["items"][5]
    assert item6["status"] == "missing"
    assert item6["issues"] == ["未检测到非空页眉文字；要求正文起页眉为校名 + 硕士（或博士）学位论文"]
    assert doc.headers_accessed is False


def test_thesis_audit_wrong_header_reports_attention() -> None:
    audit, _ = _build_audit(
        _thesis_texts([2024] * 42),
        word_openxml=_flat_opc_with_headers(["XX大学本科毕业论文"]),
        section_count=1,
        current_year=2026,
    )
    item6 = audit["items"][5]
    assert item6["status"] == "attention"
    assert item6["issues"] == ["页眉未包含「学位论文」字样：XX大学本科毕业论文"]
    assert not any("检测到页眉" in note for note in item6["notes"])


def test_thesis_audit_multiple_section_headers_keep_any_keyword_rule() -> None:
    audit_ok, _ = _build_audit(
        _thesis_texts([2024] * 42),
        word_openxml=_flat_opc_with_headers(["第二章 文献综述", "XX大学硕士学位论文"]),
        section_count=2,
        current_year=2026,
    )
    item6_ok = audit_ok["items"][5]
    assert item6_ok["status"] == "ok"
    assert item6_ok["issues"] == []
    assert any("检测到页眉「XX大学硕士学位论文」" in note for note in item6_ok["notes"])

    audit_bad, _ = _build_audit(
        _thesis_texts([2024] * 42),
        word_openxml=_flat_opc_with_headers(["第一节错误页眉", "第二节错误页眉"]),
        section_count=2,
        current_year=2026,
    )
    item6_bad = audit_bad["items"][5]
    assert item6_bad["status"] == "attention"
    assert item6_bad["issues"] == ["页眉未包含「学位论文」字样：第一节错误页眉"]


def test_thesis_audit_recent_year_windows_follow_injected_current_year() -> None:
    audit_2027, _ = _build_audit(_thesis_texts([2022] * 42), current_year=2027)
    item11 = audit_2027["items"][10]
    assert item11["status"] == "ok"
    assert item11["issues"] == []
    assert "近5年（2023-2027）文献约 0 篇，建议不少于总数的 1/3（0/42）" in item11["notes"]
    assert "未在条目中检测到 2026-2027 年文献，审查要求应含近两年的参考文献" in item11["notes"]
    assert any("近两年 0 篇" in note for note in item11["notes"])

    refs_exact = [2023] * 13 + [2026] + [2022] * 28
    audit_exact, _ = _build_audit(_thesis_texts(refs_exact), current_year=2027)
    item11_exact = audit_exact["items"][10]
    assert item11_exact["status"] == "ok"
    assert not any(note.startswith("近5年") for note in item11_exact["notes"])
    assert not any("未在条目中检测到" in note for note in item11_exact["notes"])
    assert any("近两年 1 篇" in note for note in item11_exact["notes"])

    refs_below = [2023] * 12 + [2026] + [2022] * 29
    audit_below, _ = _build_audit(_thesis_texts(refs_below), current_year=2027)
    item11_below = audit_below["items"][10]
    assert item11_below["status"] == "ok"
    assert "近5年（2023-2027）文献约 13 篇，建议不少于总数的 1/3（13/42）" in item11_below["notes"]
    assert not any("未在条目中检测到" in note for note in item11_below["notes"])

    refs_in_range = [2023] * 14 + [2026] * 14 + [2027] * 14
    audit_in_range, _ = _build_audit(_thesis_texts(refs_in_range), current_year=2027)
    item11_in_range = audit_in_range["items"][10]
    assert item11_in_range["status"] == "ok"
    assert not any(note.startswith("近5年") for note in item11_in_range["notes"])
    assert not any("未在条目中检测到" in note for note in item11_in_range["notes"])
    assert any("近两年 28 篇" in note for note in item11_in_range["notes"])


def test_thesis_audit_recent_year_windows_update_for_2030() -> None:
    audit_old, _ = _build_audit(_thesis_texts([2025] * 42), current_year=2030)
    item11_old = audit_old["items"][10]
    assert item11_old["status"] == "ok"
    assert "近5年（2026-2030）文献约 0 篇，建议不少于总数的 1/3（0/42）" in item11_old["notes"]
    assert "未在条目中检测到 2029-2030 年文献，审查要求应含近两年的参考文献" in item11_old["notes"]

    refs = [2026] * 14 + [2029] * 14 + [2025] * 14
    audit_new, _ = _build_audit(_thesis_texts(refs), current_year=2030)
    item11_new = audit_new["items"][10]
    assert item11_new["status"] == "ok"
    assert not any(note.startswith("近5年") for note in item11_new["notes"])
    assert not any("未在条目中检测到" in note for note in item11_new["notes"])
    assert any("近两年 14 篇" in note for note in item11_new["notes"])


def test_thesis_audit_defaults_to_current_year(monkeypatch: pytest.MonkeyPatch) -> None:
    class _FixedDatetime:
        @classmethod
        def now(cls):
            return datetime(2031, 1, 1)

    monkeypatch.setattr("app.engine.thesis_audit.datetime", _FixedDatetime)
    audit, _ = _build_audit(_thesis_texts([2026] * 42), current_year=None)
    item11 = audit["items"][10]
    assert item11["status"] == "ok"
    assert "近5年（2027-2031）文献约 0 篇，建议不少于总数的 1/3（0/42）" in item11["notes"]
    assert "未在条目中检测到 2030-2031 年文献，审查要求应含近两年的参考文献" in item11["notes"]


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


def test_thesis_audit_reference_item_reuses_classifier_and_adds_recognition_notes() -> None:
    from app.rules.roles import classify_paragraphs_detailed

    texts = _thesis_texts([]) + [
        "[1] 张三. 文献一[J]. 学报, 2024.",
        "续行内容不结尾",
        "[3] 李四. 文献三[J]. 学报, 2024.",
        "致谢",
        "感谢导师指导。",
    ]
    _, info = classify_paragraphs_detailed([{"text": t, "current": {}} for t in texts])
    assert info["item_count"] == 2
    assert info["continuation_count"] == 1
    assert info["jumps"]

    audit, _ = _build_audit(texts, current_year=2026)
    item11 = audit["items"][10]
    joined = "\n".join(item11["notes"])
    assert "共识别文献条目约 2 篇" in joined
    assert "参考文献识别：" in joined
    assert "条目数 2" in joined
    assert "合并续行 1 段" in joined
    assert "退出位置：第" in joined and "结束词「致谢」" in joined
    assert "编号跳号，将重排" in joined


def test_thesis_audit_reference_item_reports_title_variant_and_unnumbered_block() -> None:
    texts = _thesis_texts([])
    assert texts[-1] == "参考文献"
    texts[-1] = "第六章 参考文献"
    texts += [
        "张三. 基于深度学习的文献研究[J]. 学报, 2024.",
        "李四. 关于参考文献规范的进一步研究[J]. 学报, 2025.",
    ]
    audit, _ = _build_audit(texts, current_year=2026)
    joined = "\n".join(audit["items"][10]["notes"])
    assert "标题变体" in joined and "第六章 参考文献" in joined
    assert "未编号条目按段落计数，可能多计" in joined
    assert "条目数 2" in joined
