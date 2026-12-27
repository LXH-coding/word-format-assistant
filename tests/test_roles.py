from __future__ import annotations

from app.rules.roles import (
    classify_paragraphs,
    classify_paragraphs_detailed,
    classify_text,
    is_reference_title,
    reference_section_exit_reason,
)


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
    # 已进入显式编号区块：无编号标记的段落按续行并入上一条
    assert results[3]["role"] == "reference_continuation"
    assert results[3]["uncertain"] is False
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


def _detailed(texts: list[str]):
    return classify_paragraphs_detailed([{"text": t, "current": {}} for t in texts])


def test_reference_title_variants_enter_and_fuzzy_titles_do_not() -> None:
    for title in ("参 考 文 献", "参考文献：", "references", "REFERENCES:", "第六章 参考文献", "一、参考文献"):
        out, info = _detailed([title, "[1] 张三. 文献一[J]. 学报, 2020."])
        assert out[0]["role"] == "heading1", title
        assert out[1]["role"] == "reference_item", title
        assert info["found"] is True
        assert info["item_count"] == 1

    for title in ("参考文献综述", "参考文献的写法", "第六章 参考文献综述"):
        assert is_reference_title(title) is False
        out, info = _detailed([title, "[1] 张三. 文献一[J]. 学报, 2020."])
        assert out[1]["role"] != "reference_item", title
        assert info["found"] is False

    assert is_reference_title("第六章 参考文献") is True
    out, info = _detailed(["第六章 参考文献", "[1] 张三. 文献一."])
    assert info["title_variant"] is True
    assert info["title_text"] == "第六章 参考文献"


def test_numbered_reference_continuations_merge() -> None:
    texts = [
        "参考文献",
        "[1] 张三. 文献一[J]. 学报,",
        "2020, 10(1): 1-10.",
        "[2] 李四. 文献二[J]. 学报, 2021.",
        "10.1000/xyz2021. DOI 开头的续行",
        "[3] 王五. 文献三[J]. 学报, 2022.",
    ]
    out, info = _detailed(texts)
    assert [r["role"] for r in out] == [
        "heading1",
        "reference_item",
        "reference_continuation",
        "reference_item",
        "reference_continuation",
        "reference_item",
    ]
    assert info["numbered"] is True
    assert info["item_count"] == 3
    assert info["numbered_item_count"] == 3
    assert info["continuation_count"] == 2
    assert "2020, 10(1): 1-10." in info["entries"][0]
    assert "DOI 开头的续行" in info["entries"][1]
    assert info["end_reason"] == "文档末尾"


def test_reference_exit_words_and_heading_conditions() -> None:
    for end_word in ("致谢", "附录A 调研问卷", "Acknowledgements", "Appendix A", "攻读学位期间发表的论文"):
        out, info = _detailed(["参考文献", "[1] 张三. 文献一.", end_word, "[2] 李四. 文献二."])
        assert out[1]["role"] == "reference_item", end_word
        assert out[3]["role"] != "reference_item", end_word
        assert info["item_count"] == 1
        assert info["end_index"] == 2
        assert info["end_reason"].startswith("结束词"), info["end_reason"]

    # Heading 1 样式 / 大纲级别 1：即使文本不像固定标题也退出
    out, info = classify_paragraphs_detailed(
        [
            {"text": "参考文献", "current": {}},
            {"text": "[1] 张三. 文献一.", "current": {}},
            {"text": "后续章节", "style_name": "Heading 1", "current": {}},
            {"text": "[2] 李四. 文献二.", "current": {}},
        ]
    )
    assert info["end_index"] == 2
    assert "Heading 1" in info["end_reason"]
    assert out[3]["role"] != "reference_item"

    out, info = classify_paragraphs_detailed(
        [
            {"text": "参考文献", "current": {}},
            {"text": "[1] 张三. 文献一.", "current": {}},
            {"text": "后续章节", "current": {"outline_level": 1}},
            {"text": "[2] 李四. 文献二.", "current": {}},
        ]
    )
    assert info["end_index"] == 2
    assert "大纲级别 1" in info["end_reason"]
    assert out[3]["role"] != "reference_item"

    # 一级标题文本（短）退出；参考文献标题本身不触发退出
    assert reference_section_exit_reason("一、附录说明") == "一级标题"
    assert reference_section_exit_reason("参考文献") is None
    assert reference_section_exit_reason("第六章 参考文献") is None


def test_doi_and_chapter_prefixed_continuations_do_not_end_reference_section() -> None:
    texts = [
        "参考文献",
        "[1] 张三. 文献一[J]. 学报, 2020.",
        "10.1000/xyz. DOI 开头的续行",
        "第2章 研究设计[M]. 北京: 科学出版社, 2020.",
        "第3章 某专著. 北京: 出版社.",
        "[2] 李四. 文献二[J]. 学报, 2021.",
    ]
    out, info = _detailed(texts)
    assert [r["role"] for r in out] == [
        "heading1",
        "reference_item",
        "reference_continuation",
        "reference_continuation",
        "reference_continuation",
        "reference_item",
    ]
    assert info["item_count"] == 2
    assert info["end_reason"] == "文档末尾"


def test_reference_marker_variants_and_numbering_anomalies() -> None:
    out, info = _detailed(
        [
            "参考文献",
            "［1］ 张三. 文献一.",
            "[ 2 ] 李四. 文献二.",
            "3. 王五. 文献三.",
            "4、赵六. 文献四.",
        ]
    )
    assert [r["role"] for r in out] == ["heading1"] + ["reference_item"] * 4
    assert info["item_count"] == 4
    assert info["jumps"] == []

    # 方括号跳号仍为新条目并提示跳号
    out, info = _detailed(["参考文献", "[1] A.", "[3] B."])
    assert [r["role"] for r in out] == ["heading1", "reference_item", "reference_item"]
    assert info["item_count"] == 2
    assert info["jumps"] and "3" in info["jumps"][0]

    # n. / n、 不连续按续行待核
    out, info = _detailed(["参考文献", "[1] A.", "2. B.", "4. C.", "5. D."])
    assert [r["role"] for r in out] == [
        "heading1",
        "reference_item",
        "reference_item",
        "reference_continuation",
        "reference_continuation",
    ]
    assert info["item_count"] == 2
    assert out[3]["uncertain"] is True
    assert out[4]["uncertain"] is True
    assert len(info["suspect_continuations"]) == 2


def test_marker_only_paragraph_merges_with_following_paragraph() -> None:
    out, info = _detailed(
        [
            "参考文献",
            "[1]",
            "张三. 文献一[J]. 学报, 2020.",
            "[2] 李四. 文献二[J]. 学报, 2021.",
        ]
    )
    assert [r["role"] for r in out] == [
        "heading1",
        "reference_item",
        "reference_continuation",
        "reference_item",
    ]
    assert "仅含编号" in out[1]["reason"]
    assert info["item_count"] == 2
    assert info["continuation_count"] == 1
    assert info["marker_only_merged"] == 1
    assert "张三" in info["entries"][0]
    assert info["entries"][1].startswith("[2]")


def test_unnumbered_reference_block_uses_author_start_split_and_marks_uncertain() -> None:
    out, info = _detailed(
        [
            "参考文献",
            "张三. 文献一[J]. 学报, 2020.",
            "续行内容，非作者样式开头。",
            "Smith J. Another entry[J]. Journal, 2022.",
        ]
    )
    assert [r["role"] for r in out] == [
        "heading1",
        "reference_item",
        "reference_continuation",
        "reference_item",
    ]
    assert out[1]["uncertain"] is True
    assert out[2]["uncertain"] is True
    assert out[3]["uncertain"] is True
    assert info["numbered"] is False
    assert info["item_count"] == 2
    assert info["unnumbered_item_count"] == 2
    assert info["continuation_count"] == 1


def test_unnumbered_block_merges_comma_continuation_and_keeps_author_entries() -> None:
    out, info = _detailed(
        [
            "参考文献",
            "张三. 文献一[J]. 学报,",
            "2020, 10(1): 1-10.",
            "李四. 文献二[J]. 学报, 2021.",
        ]
    )
    assert [r["role"] for r in out] == [
        "heading1",
        "reference_item",
        "reference_continuation",
        "reference_item",
    ]
    assert info["item_count"] == 2
    assert info["continuation_count"] == 1
    assert "2020, 10(1)" in info["entries"][0]
