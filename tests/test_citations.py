from __future__ import annotations

from app.rules.citations import citation_spans


def test_citation_spans_match_common_reference_forms() -> None:
    text = "已有研究[1]与[1-3]及[2, 4]表明，[2024]不是引用。"
    spans = citation_spans(text)
    assert [text[start:end] for start, end in spans] == ["[1]", "[1-3]", "[2, 4]"]


def test_citation_spans_handle_full_width_punctuation() -> None:
    text = "结论[1，3；5]成立。"
    assert [text[start:end] for start, end in citation_spans(text)] == ["[1，3；5]"]
