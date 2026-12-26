from __future__ import annotations

from app.rules.roles import classify_paragraphs, classify_text


def _roles_for(texts: list[str]) -> list[dict]:
    return classify_paragraphs([{"text": t, "current": {}} for t in texts])


def test_official_document_hierarchy() -> None:
    results = _roles_for(
        [
            "关于开展年度检查工作的通知",
            "一、总体要求",
            "（一）工作目标",
            "1. 具体安排",
            "（1）落实责任分工",
            "2026年12月24日",
            "",
        ]
    )
    roles = [r["role"] for r in results]
    assert roles == ["title", "heading1", "heading2", "heading3", "list_item", "date", "skip"]
    assert results[0]["uncertain"] is False
    assert results[1]["uncertain"] is False
    assert results[3]["uncertain"] is True
    assert results[4]["uncertain"] is False
    assert results[6]["reason"] == "空段落"


def test_thesis_decimal_numbering_and_captions() -> None:
    long_h3 = "1.1.1 " + "长" * 48
    assert 45 < len(long_h3) <= 60
    results = _roles_for(
        [
            "第2章 系统设计",
            "2.1 总体架构",
            "2.1.1 模块划分",
            "图3 系统架构图",
            "表4 性能指标",
            long_h3,
        ]
    )
    assert [r["role"] for r in results] == [
        "heading1",
        "heading2",
        "heading3",
        "caption_figure",
        "caption_table",
        "heading3",
    ]
    assert results[2]["uncertain"] is False
    assert results[5]["uncertain"] is True


def test_reference_section_tracking_and_exit() -> None:
    results = _roles_for(
        [
            "正文标题",
            "参考文献",
            "[1] 张三. 文献一",
            "李四. 无编号但较短的文献条目",
            "一、附录说明",
            "[1] 这已经不是参考文献区块内容了。",
        ]
    )
    assert results[1]["role"] == "heading1"
    assert results[2]["role"] == "reference_item"
    assert results[2]["uncertain"] is False
    assert results[3]["role"] == "reference_item"
    assert results[3]["uncertain"] is True
    assert results[4]["role"] == "heading1"
    assert results[5]["role"] != "reference_item"


def test_style_hints_and_signature() -> None:
    role, uncertain, _ = classify_text("任意标题文字", style_name="Heading 2")
    assert (role, uncertain) == ("heading2", False)

    role, uncertain, _ = classify_text("自定义标题样式", style_name="标题 1")
    assert (role, uncertain) == ("heading1", False)

    results = classify_paragraphs(
        [
            {"text": "正文内容段落，字数足够多不会落入标题。", "current": {}},
            {"text": "某市人民政府办公室", "current": {"align": "right"}},
        ]
    )
    assert results[1]["role"] == "signature"
    assert results[1]["uncertain"] is True


def test_attachment_and_long_numbered_sentence() -> None:
    role, _, _ = classify_text("附件1 年度统计表")
    assert role == "attachment"

    role, uncertain, _ = classify_text(
        "1. 这是一个以数字加点开头、长度超过四十个字并且以句号结尾的完整长句，应当视作正文列表项。"
    )
    assert role == "list_item"
    assert uncertain is True


def test_first_short_line_with_inline_citation_is_body() -> None:
    role, uncertain, _ = classify_text("开始测试[1]开始测试我的", is_first_nonempty=True)
    assert (role, uncertain) == ("body", False)
    assert classify_text("开始测试[1]开始测试我的", style_name="标题")[0] == "body"

    results = _roles_for(
        [
            "开始测试[1]开始测试我的",
            "参考文献",
            "[1] 张三. 文献一[J]. 学报, 2020.",
            "[2] 李四. 文献二[J]. 学报, 2021.",
        ]
    )
    assert results[0]["role"] == "body"


def test_first_short_line_without_citation_stays_title() -> None:
    results = _roles_for(
        [
            "基于深度学习的财务风险预警研究",
            "摘要",
            "本文研究财务风险预警模型并验证其有效性。",
        ]
    )
    assert results[0]["role"] == "title"
