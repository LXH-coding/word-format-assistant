from __future__ import annotations

from contextlib import contextmanager
from types import SimpleNamespace

import pytest

from app.com.doc import collect_para_infos, read_para_state
from app.engine import apply_live
from app.rules.citations import citation_spans


CM_074_PT = 0.74 * 72.0 / 2.54


class _FakeFont:
    def __init__(self, size: float = 12.0, superscript: int = 0) -> None:
        self.NameFarEast = "宋体"
        self.Name = "宋体"
        self.NameAscii = "Times New Roman"
        self.Size = size
        self.Bold = 0
        self.Superscript = superscript


class _FakeSubRange:
    def __init__(self, parent: "_FakeRange") -> None:
        self._parent = parent
        self.Start = 0
        self.End = 0
        self.Font = _FakeFont()

    def SetRange(self, start: int, end: int) -> None:
        self.Start = int(start)
        self.End = int(end)
        relative = (self.Start - self._parent.Start, self.End - self._parent.Start)
        self.Font.Superscript = self._parent.superscript_spans.get(relative, 0)

    def Delete(self) -> None:
        self._parent.delete_span(self.Start, self.End)


class _FakeRange:
    def __init__(
        self,
        text: str,
        start: int = 100,
        superscript_spans: dict[tuple[int, int], int] | None = None,
    ) -> None:
        self.Text = text + "\r"
        self.Start = int(start)
        self.End = self.Start + len(self.Text)
        self.Font = _FakeFont()
        self.ListFormat = _FakeListFormat()
        self.ParagraphFormat = SimpleNamespace(LeftIndent=0.0, FirstLineIndent=0.0)
        self.superscript_spans = superscript_spans or {}
        self.subranges: list[_FakeSubRange] = []
        self.deleted: list[tuple[int, int]] = []

    @property
    def Duplicate(self) -> _FakeSubRange:
        sub = _FakeSubRange(self)
        self.subranges.append(sub)
        return sub

    def Information(self, code: int) -> bool:
        return False

    def delete_span(self, start: int, end: int) -> None:
        relative_start = max(0, start - self.Start)
        relative_end = max(relative_start, end - self.Start)
        self.Text = self.Text[:relative_start] + self.Text[relative_end:]
        self.End -= relative_end - relative_start
        self.deleted.append((start, end))


class _FakeParagraph:
    def __init__(
        self,
        text: str,
        start: int = 100,
        superscript_spans: dict[tuple[int, int], int] | None = None,
    ) -> None:
        self.Range = _FakeRange(text, start=start, superscript_spans=superscript_spans)
        self.Format = SimpleNamespace(LeftIndent=0.0, FirstLineIndent=0.0)


class _FakeParagraphs:
    def __init__(self, paragraphs: list[_FakeParagraph]) -> None:
        self._paragraphs = paragraphs
        self.Count = len(paragraphs)

    def __call__(self, index: int) -> _FakeParagraph:
        return self._paragraphs[index - 1]


class _FakeFind:
    def __init__(self, owner: "_FakeSearchRange", doc: "_FieldDoc") -> None:
        self.owner = owner
        self.doc = doc

    def Execute(self, FindText: str, Forward: bool = True, Wrap: int = 0) -> bool:
        for idx, (start, end, text) in enumerate(self.doc.pending):
            if text != FindText or start < self.owner.initial_start:
                continue
            self.doc.pending.pop(idx)
            self.owner.Start = start
            self.owner.End = end
            self.owner._text = text
            return True
        return False


class _FakeSearchRange:
    def __init__(self, start: int, end: int) -> None:
        self.initial_start = start
        self.Start = start
        self.End = end
        self._text = ""
        self.Find = _FakeFind(self, None)

    @property
    def Text(self) -> str:
        return self._text


class _FieldDoc:
    def __init__(
        self,
        paragraphs: list[_FakeParagraph],
        matches: list[tuple[int, int, str]],
    ) -> None:
        self.Paragraphs = _FakeParagraphs(paragraphs)
        self.pending = list(matches)

    def Range(self, start: int, end: int) -> _FakeSearchRange:
        search = _FakeSearchRange(start, end)
        search.Find.doc = self
        return search


class _FakeListLevel:
    def __init__(self) -> None:
        self.NumberFormat = None
        self.NumberStyle = None
        self.NumberPosition = None
        self.TextPosition = None
        self.TrailingCharacter = None
        self.Alignment = None


class _FakeListLevels:
    def __init__(self) -> None:
        self.level = _FakeListLevel()
        self.indexes: list[int] = []

    def __call__(self, index: int) -> _FakeListLevel:
        self.indexes.append(index)
        return self.level


class _FakeListTemplate:
    def __init__(self) -> None:
        self.ListLevels = _FakeListLevels()


class _FakeListFormat:
    def __init__(self) -> None:
        self.ListString = ""
        self.ListTemplate = _FakeListTemplate()
        self.default_calls = 0
        self.apply_calls: list[tuple[str, object, bool, int]] = []
        self.remove_calls = 0

    def ApplyNumberDefault(self) -> None:
        self.default_calls += 1

    def ApplyListTemplateWithLevel(self, template: object, continue_previous: bool, apply_to: int) -> None:
        self.apply_calls.append(("with_level", template, bool(continue_previous), int(apply_to)))

    def ApplyListTemplate(
        self,
        template: object,
        continue_previous: bool,
        apply_to: int,
        default_behavior: int,
    ) -> None:
        self.apply_calls.append(("with_template", template, bool(continue_previous), int(apply_to)))

    def RemoveNumbers(self) -> None:
        self.remove_calls += 1


class _RaisingListFormat(_FakeListFormat):
    def ApplyNumberDefault(self) -> None:
        raise RuntimeError("numbering unavailable")


class _RecordingFormat:
    def __init__(self) -> None:
        self.set_attributes: list[str] = []

    def __setattr__(self, name: str, value: object) -> None:
        object.__setattr__(self, name, value)
        if name != "set_attributes":
            self.set_attributes.append(name)


class _FakeFieldCode:
    def __init__(self, text: str) -> None:
        self.Text = text


class _FakeFieldResult:
    def __init__(self, text: str) -> None:
        self.Text = text


class _FakeField:
    def __init__(self, code: str, result: str) -> None:
        self.Code = _FakeFieldCode(code)
        self.Result = _FakeFieldResult(result)


class _FakeFields:
    def __init__(self, fields: list[_FakeField]) -> None:
        self._fields = fields
        self.Count = len(fields)

    def __call__(self, index: int) -> _FakeField:
        return self._fields[index - 1]


def test_apply_para_format_sets_cm_indents() -> None:
    pf = _RecordingFormat()
    warnings: list[str] = []

    apply_live._apply_para_format(pf, {"left_cm": 0.74, "hanging_cm": 0.74}, 12.0, warnings)

    assert warnings == []
    assert pf.LeftIndent == pytest.approx(CM_074_PT, abs=0.02)
    assert pf.FirstLineIndent == pytest.approx(-CM_074_PT, abs=0.02)


def test_apply_para_format_cm_takes_priority_over_chars() -> None:
    pf = _RecordingFormat()
    warnings: list[str] = []

    apply_live._apply_para_format(
        pf,
        {"left_chars": 2.0, "left_cm": 0.74, "hanging_chars": 1.5, "hanging_cm": 0.74},
        12.0,
        warnings,
    )

    assert warnings == []
    assert "CharacterUnitLeftIndent" not in pf.set_attributes
    assert "CharacterUnitFirstLineIndent" not in pf.set_attributes
    assert pf.LeftIndent == pytest.approx(CM_074_PT, abs=0.02)
    assert pf.FirstLineIndent == pytest.approx(-CM_074_PT, abs=0.02)


def test_read_para_state_reads_cm_indents() -> None:
    para = SimpleNamespace(
        Range=SimpleNamespace(),
        Format=SimpleNamespace(LeftIndent=20.98, FirstLineIndent=-20.98),
    )

    state = read_para_state(para, {"left_cm": True, "hanging_cm": True})

    assert state["left_cm"] == pytest.approx(0.74, abs=0.01)
    assert state["hanging_cm"] == pytest.approx(0.74, abs=0.01)


def test_read_para_state_reads_auto_number_format() -> None:
    para = _FakeParagraph("参考文献条目")
    para.Range.ListFormat.ListString = "[12]"

    state = read_para_state(para, {"auto_number": True})

    assert state["auto_number"] == "[%1]"
    assert read_para_state(para, {})["auto_number"] == "[%1]"


def _collect_info(text: str, superscript_spans: dict[tuple[int, int], int]) -> dict:
    para = _FakeParagraph(text, start=100, superscript_spans=superscript_spans)
    doc = SimpleNamespace(Paragraphs=_FakeParagraphs([para]))
    infos = collect_para_infos(
        doc,
        {"body": {"size_pt": 12}},
        citations={"superscript": True, "roles": ["body"]},
    )
    return infos[0]


def test_collect_para_infos_marks_superscript_citations() -> None:
    text = "参见[1]和[2-3]。"
    spans = citation_spans(text)
    info = _collect_info(text, {span: -1 for span in spans})

    assert info["citation_superscript"] is True
    assert info["current"]["citation_superscript"] is True


def test_collect_para_infos_marks_mixed_citations_not_superscript() -> None:
    text = "参见[1]和[2-3]。"
    spans = citation_spans(text)
    info = _collect_info(text, {spans[0]: True, spans[1]: 0})

    assert info["citation_superscript"] is False
    assert info["current"]["citation_superscript"] is False


def test_collect_para_infos_omits_citation_key_without_matches() -> None:
    info = _collect_info("这段没有引用。", {})

    assert "citation_superscript" not in info


def test_collect_para_infos_uses_find_for_citation_inside_field() -> None:
    text = "开始测试[1]开始测试我的"
    para = _FakeParagraph(
        text,
        start=0,
        superscript_spans={(4, 7): -1, (27, 30): 0},
    )
    para.Range.End = 38
    doc = _FieldDoc([para], [(27, 30, "[1]")])

    infos = collect_para_infos(
        doc,
        {"body": {"size_pt": 12}},
        citations={"superscript": True, "roles": ["body"]},
    )

    assert infos[0]["citation_superscript"] is False
    assert infos[0]["current"]["citation_superscript"] is False


def test_apply_citation_superscript_sets_each_citation_range() -> None:
    rng = _FakeRange("见[1]与[2-3]。", start=200)
    warnings: list[str] = []

    count = apply_live._apply_citation_superscript(None, rng, warnings)

    expected = [(200 + start, 200 + end) for start, end in citation_spans(rng.Text)]
    assert count == 2
    assert warnings == []
    assert [(sub.Start, sub.End) for sub in rng.subranges] == expected
    assert all(sub.Font.Superscript == -1 for sub in rng.subranges)


def test_apply_citation_superscript_uses_find_for_field_result() -> None:
    para = _FakeParagraph("开始测试[1]开始测试我的", start=0)
    para.Range.End = 38
    doc = _FieldDoc([para], [(27, 30, "[1]")])
    warnings: list[str] = []

    count = apply_live._apply_citation_superscript(doc, para.Range, warnings)

    assert count == 1
    assert warnings == []
    assert [(sub.Start, sub.End) for sub in para.Range.subranges] == [(27, 30)]
    assert para.Range.subranges[0].Font.Superscript == -1


def test_apply_citation_superscript_adds_mergeformat_for_ref_field_result() -> None:
    rng = _FakeRange("见[1]。", start=0)
    field = _FakeField(" REF _RefLiveFirst \\r \\h ", "[1]")
    rng.Fields = _FakeFields([field])
    warnings: list[str] = []

    count = apply_live._apply_citation_superscript(None, rng, warnings)

    assert count == 1
    assert warnings == []
    assert field.Code.Text == " REF _RefLiveFirst \\r \\h \\* MERGEFORMAT "


@pytest.mark.parametrize("switch", ["\\* MERGEFORMAT", "\\*mergeformat"])
def test_apply_citation_superscript_does_not_duplicate_mergeformat(switch: str) -> None:
    rng = _FakeRange("见[1]。", start=0)
    original = f" REF _RefLiveFirst \\r \\h {switch} "
    field = _FakeField(original, "[1]")
    rng.Fields = _FakeFields([field])
    warnings: list[str] = []

    apply_live._apply_citation_superscript(None, rng, warnings)

    assert warnings == []
    assert field.Code.Text == original


def test_apply_citation_superscript_ignores_non_citation_ref_field() -> None:
    rng = _FakeRange("见[1]。", start=0)
    field = _FakeField(" REF _RefOther \\r \\h ", "第1章")
    rng.Fields = _FakeFields([field])
    warnings: list[str] = []

    apply_live._apply_citation_superscript(None, rng, warnings)

    assert warnings == []
    assert field.Code.Text == " REF _RefOther \\r \\h "


@pytest.mark.parametrize("continue_previous", [False, True])
def test_reference_numbering_configures_list_template(continue_previous: bool) -> None:
    list_format = _FakeListFormat()
    rng = SimpleNamespace(
        ListFormat=list_format,
        ParagraphFormat=SimpleNamespace(LeftIndent=0.0, FirstLineIndent=0.0),
        Text="[1] 张三. 2024.",
    )
    warnings: list[str] = []

    applied, template = apply_live._apply_reference_numbering(
        None,
        rng,
        "[%1]",
        0.74,
        continue_previous,
        warnings,
    )

    level = list_format.ListTemplate.ListLevels.level
    assert applied is True
    assert template is list_format.ListTemplate
    assert warnings == []
    assert list_format.default_calls == 1
    assert level.NumberFormat == "[%1]"
    assert level.NumberStyle == 0
    assert level.NumberPosition == 0
    assert level.TextPosition == pytest.approx(CM_074_PT, abs=0.02)
    assert level.TrailingCharacter == 0
    assert level.Alignment == 0
    assert list_format.apply_calls == [("with_level", list_format.ListTemplate, continue_previous, 2)]


def test_reference_numbering_skips_existing_bracket_list() -> None:
    list_format = _FakeListFormat()
    list_format.ListString = "[12]"
    rng = SimpleNamespace(
        ListFormat=list_format,
        ParagraphFormat=SimpleNamespace(LeftIndent=0.0, FirstLineIndent=0.0),
        Text="条目",
    )
    warnings: list[str] = []

    applied, template = apply_live._apply_reference_numbering(None, rng, "[%1]", 0.74, True, warnings)

    assert applied is True
    assert template is list_format.ListTemplate
    assert list_format.default_calls == 0
    assert list_format.apply_calls == []


def test_reference_numbering_reuses_template_for_subsequent_items() -> None:
    first_format = _FakeListFormat()
    first_rng = SimpleNamespace(
        ListFormat=first_format,
        ParagraphFormat=SimpleNamespace(LeftIndent=0.0, FirstLineIndent=0.0),
        Text="[1] 第一条.",
    )
    warnings: list[str] = []
    first_ok, template = apply_live._apply_reference_numbering(
        None, first_rng, "[%1]", 0.74, False, warnings
    )
    assert first_ok is True

    second_format = _FakeListFormat()
    second_rng = SimpleNamespace(
        ListFormat=second_format,
        ParagraphFormat=SimpleNamespace(LeftIndent=0.0, FirstLineIndent=0.0),
        Text="[2] 第二条.",
    )
    second_ok, returned = apply_live._apply_reference_numbering(
        None, second_rng, "[%1]", 0.74, True, warnings, template=template
    )

    assert second_ok is True
    assert returned is template
    assert second_format.default_calls == 0
    assert second_format.apply_calls == [("with_level", template, True, 2)]


def test_reference_numbering_falls_back_to_apply_list_template() -> None:
    list_format = _FakeListFormat()
    list_format.ApplyListTemplateWithLevel = None
    rng = SimpleNamespace(
        ListFormat=list_format,
        ParagraphFormat=SimpleNamespace(LeftIndent=0.0, FirstLineIndent=0.0),
        Text="条目",
    )
    warnings: list[str] = []

    applied, _ = apply_live._apply_reference_numbering(None, rng, "[%1]", 0.74, False, warnings)

    assert applied is True
    assert list_format.apply_calls == [("with_template", list_format.ListTemplate, False, 2)]


def test_reference_numbering_failure_sets_indents_and_warns() -> None:
    list_format = _RaisingListFormat()
    paragraph_format = SimpleNamespace(LeftIndent=0.0, FirstLineIndent=0.0)
    rng = SimpleNamespace(
        ListFormat=list_format,
        ParagraphFormat=paragraph_format,
        Text="条目",
    )
    warnings: list[str] = []

    applied, _ = apply_live._apply_reference_numbering(None, rng, "[%1]", 0.74, False, warnings)

    assert applied is False
    assert any("参考文献自动编号失败" in warning for warning in warnings)
    assert paragraph_format.LeftIndent == pytest.approx(CM_074_PT, abs=0.02)
    assert paragraph_format.FirstLineIndent == pytest.approx(-CM_074_PT, abs=0.02)


def test_strip_leading_reference_label_only_removes_prefix() -> None:
    rng = _FakeRange("  [1] 张三. 2024.", start=50)

    prefix = apply_live._strip_leading_reference_label(rng)

    assert prefix == "  [1] "
    assert rng.Text == "张三. 2024.\r"


def test_strip_leading_reference_label_keeps_text_without_label() -> None:
    rng = _FakeRange("张三. 2024.", start=50)

    assert apply_live._strip_leading_reference_label(rng) is None
    assert rng.Text == "张三. 2024.\r"


def test_apply_to_open_doc_numbers_references_and_superscripts_citations(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    reference_one = _FakeParagraph("[1] 张三. 2024.", start=100)
    reference_two = _FakeParagraph("[2] 李四. 2023.", start=200)
    body = _FakeParagraph("正文引用[1]。", start=300)
    document_range = _FakeRange("", start=100)
    doc = SimpleNamespace(
        Paragraphs=_FakeParagraphs([reference_one, reference_two, body]),
        Sections=SimpleNamespace(Count=0),
        Tables=SimpleNamespace(Count=0),
        Range=lambda start, end: document_range,
    )
    app = SimpleNamespace(ScreenUpdating=True, UndoRecord=SimpleNamespace())

    def activate() -> None:
        return None

    doc.Activate = activate

    @contextmanager
    def fake_apartment():
        yield

    class FakeUndoGroup:
        def __init__(self, undo_app, label, warnings) -> None:
            assert undo_app is app

        def __enter__(self):
            return self

        def __exit__(self, exc_type, exc, tb):
            return False

    monkeypatch.setattr(apply_live, "com_apartment", fake_apartment)
    monkeypatch.setattr(apply_live, "attach", lambda key: (app, doc))
    monkeypatch.setattr(apply_live, "get_installed_fonts", lambda a: set())
    monkeypatch.setattr(apply_live, "resolve_fonts", lambda preset, fonts: (preset, []))
    monkeypatch.setattr(apply_live, "save_snapshot", lambda *args, **kwargs: "backup.docx")
    monkeypatch.setattr(apply_live, "verify_fingerprints", lambda d, plan: None)
    monkeypatch.setattr(apply_live, "UndoGroup", FakeUndoGroup)
    monkeypatch.setattr(apply_live, "retry", lambda fn, **kwargs: fn())

    reference_target = {"left_cm": 0.74, "hanging_cm": 0.74, "auto_number": "[%1]"}
    plan = {
        "items": [
            {
                "para_index": 1,
                "role": "reference_item",
                "target": dict(reference_target),
                "current": {"size_pt": 12},
                "action": "apply",
            },
            {
                "para_index": 2,
                "role": "reference_item",
                "target": dict(reference_target),
                "current": {"size_pt": 12},
                "action": "apply",
            },
            {
                "para_index": 3,
                "role": "body",
                "target": {"citation_superscript": True},
                "current": {"size_pt": 12},
                "action": "apply",
            },
        ],
        "font_warnings": [],
    }

    result = apply_live.apply_to_open_doc(
        "doc-key",
        {"roles": {}},
        scope="all",
        plan_result=plan,
    )

    assert document_range.ListFormat.apply_calls == [
        ("with_level", document_range.ListFormat.ListTemplate, False, 2)
    ]
    assert document_range.ListFormat.default_calls == 1
    assert reference_one.Range.Text == "张三. 2024.\r"
    assert reference_two.Range.Text == "李四. 2023.\r"
    assert len(body.Range.subranges) == 1
    assert body.Range.subranges[0].Font.Superscript == -1
    assert result["modified_paras"] == 3


def test_strip_leading_reference_label_accepts_fullwidth_and_numeric_markers() -> None:
    rng = _FakeRange("［ 12 ］ 张三. 2024.", start=50)

    prefix = apply_live._strip_leading_reference_label(rng)

    assert prefix == "［ 12 ］ "
    assert rng.Text == "张三. 2024.\r"

    numeric = _FakeRange("2. 李四. 2023.", start=50)
    assert apply_live._strip_leading_reference_label(numeric) == "2. "
    assert numeric.Text == "李四. 2023.\r"

    guarded = _FakeRange("2020. 统计年鉴[M].", start=50)
    assert apply_live._strip_leading_reference_label(guarded, allow_numeric=False) is None
    assert guarded.Text == "2020. 统计年鉴[M].\r"


def test_reference_blocks_split_on_continuation_paragraph() -> None:
    auto = {"left_cm": 0.74, "hanging_cm": 0.74, "auto_number": "[%1]"}
    items = [
        {"para_index": 1, "role": "reference_item", "target": dict(auto)},
        {"para_index": 2, "role": "reference_continuation", "target": {"left_cm": 0.74, "hanging_cm": 0.74}},
        {"para_index": 3, "role": "reference_item", "target": dict(auto)},
    ]

    blocks = apply_live._reference_blocks(items)

    assert [[item["para_index"] for item in block] for block in blocks] == [[1], [3]]


def test_apply_to_open_doc_keeps_reference_continuation_unumbered_with_item_format(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    reference_one = _FakeParagraph("[1] 张三. 2024.", start=100)
    continuation = _FakeParagraph("续行内容。", start=200)
    reference_two = _FakeParagraph("[2] 李四. 2023.", start=300)
    created_ranges: list[_FakeRange] = []

    def make_range(start: int, end: int) -> _FakeRange:
        rng = _FakeRange("", start=int(start))
        rng.Start = int(start)
        rng.End = int(end)
        created_ranges.append(rng)
        return rng

    doc = SimpleNamespace(
        Paragraphs=_FakeParagraphs([reference_one, continuation, reference_two]),
        Sections=SimpleNamespace(Count=0),
        Tables=SimpleNamespace(Count=0),
        Range=make_range,
    )
    app = SimpleNamespace(ScreenUpdating=True, UndoRecord=SimpleNamespace())
    doc.Activate = lambda: None

    @contextmanager
    def fake_apartment():
        yield

    class FakeUndoGroup:
        def __init__(self, undo_app, label, warnings) -> None:
            assert undo_app is app

        def __enter__(self):
            return self

        def __exit__(self, exc_type, exc, tb):
            return False

    monkeypatch.setattr(apply_live, "com_apartment", fake_apartment)
    monkeypatch.setattr(apply_live, "attach", lambda key: (app, doc))
    monkeypatch.setattr(apply_live, "get_installed_fonts", lambda a: set())
    monkeypatch.setattr(apply_live, "resolve_fonts", lambda preset, fonts: (preset, []))
    monkeypatch.setattr(apply_live, "save_snapshot", lambda *args, **kwargs: "backup.docx")
    monkeypatch.setattr(apply_live, "verify_fingerprints", lambda d, plan: None)
    monkeypatch.setattr(apply_live, "UndoGroup", FakeUndoGroup)
    monkeypatch.setattr(apply_live, "retry", lambda fn, **kwargs: fn())

    reference_target = {"left_cm": 0.74, "hanging_cm": 0.74, "auto_number": "[%1]"}
    continuation_target = {"left_cm": 0.74, "hanging_cm": 0.74}
    plan = {
        "items": [
            {
                "para_index": 1,
                "role": "reference_item",
                "target": dict(reference_target),
                "current": {"size_pt": 12},
                "action": "apply",
            },
            {
                "para_index": 2,
                "role": "reference_continuation",
                "target": dict(continuation_target),
                "current": {"size_pt": 12},
                "action": "apply",
            },
            {
                "para_index": 3,
                "role": "reference_item",
                "target": dict(reference_target),
                "current": {"size_pt": 12},
                "action": "apply",
            },
        ],
        "font_warnings": [],
    }

    result = apply_live.apply_to_open_doc(
        "doc-key",
        {"roles": {}},
        scope="all",
        plan_result=plan,
    )

    assert reference_one.Range.Text == "张三. 2024.\r"
    assert continuation.Range.Text == "续行内容。\r"
    assert reference_two.Range.Text == "李四. 2023.\r"
    assert len(created_ranges) == 2
    assert created_ranges[0].Start == 100
    assert created_ranges[1].Start == 300
    assert [len(r.ListFormat.apply_calls) for r in created_ranges] == [1, 1]
    assert [r.ListFormat.default_calls for r in created_ranges] == [1, 0]
    assert getattr(created_ranges[0].ListFormat.ListTemplate.ListLevels.level, "StartAt", None) == 2
    assert continuation.Range.ListFormat.apply_calls == []
    for para in (reference_one, continuation, reference_two):
        assert para.Format.LeftIndent == pytest.approx(CM_074_PT, abs=0.02)
        assert para.Format.FirstLineIndent == pytest.approx(-CM_074_PT, abs=0.02)
    assert result["modified_paras"] == 3
