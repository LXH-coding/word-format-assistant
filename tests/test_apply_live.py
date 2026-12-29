from __future__ import annotations

from contextlib import contextmanager
from types import SimpleNamespace

import pytest

from app.engine import apply_live


class _FakeDoc:
    def __init__(self, events: list[str], activate_error: Exception | None = None) -> None:
        self._events = events
        self._activate_error = activate_error
        self.Paragraphs = []

    def Activate(self) -> None:
        self._events.append("activate")
        if self._activate_error is not None:
            raise self._activate_error


def _run_apply(monkeypatch: pytest.MonkeyPatch, activate_error: Exception | None = None) -> tuple[dict, list[str]]:
    events: list[str] = []
    app = SimpleNamespace(ScreenUpdating=True, UndoRecord=SimpleNamespace())
    doc = _FakeDoc(events, activate_error=activate_error)

    @contextmanager
    def fake_apartment():
        yield

    class FakeUndoGroup:
        def __init__(self, undo_app, label, warnings) -> None:
            assert undo_app is app

        def __enter__(self):
            events.append("undo_enter")
            return self

        def __exit__(self, exc_type, exc, tb):
            events.append("undo_exit")
            return False

    monkeypatch.setattr(apply_live, "com_apartment", fake_apartment)
    monkeypatch.setattr(apply_live, "attach", lambda key: (app, doc))
    monkeypatch.setattr(apply_live, "get_installed_fonts", lambda a: set())
    monkeypatch.setattr(apply_live, "resolve_fonts", lambda preset, fonts: ({"roles": {}}, []))
    monkeypatch.setattr(apply_live, "save_snapshot", lambda key, doc_name, backup_root=None: "backup.docx")
    monkeypatch.setattr(apply_live, "verify_fingerprints", lambda d, plan: None)
    monkeypatch.setattr(apply_live, "UndoGroup", FakeUndoGroup)
    monkeypatch.setattr(apply_live, "retry", lambda fn, **kwargs: fn())

    result = apply_live.apply_to_open_doc(
        "doc-key",
        {"roles": {}},
        scope="font",
        plan_result={"items": [], "font_warnings": []},
    )
    return result, events


def test_apply_activates_target_doc_before_undo_group(monkeypatch: pytest.MonkeyPatch) -> None:
    result, events = _run_apply(monkeypatch)
    assert events == ["activate", "undo_enter", "undo_exit"]
    assert not any("激活目标文档" in w for w in result["warnings"])


def test_apply_continues_with_warning_when_activate_fails(monkeypatch: pytest.MonkeyPatch) -> None:
    result, events = _run_apply(monkeypatch, activate_error=RuntimeError("no window"))
    assert events == ["activate", "undo_enter", "undo_exit"]
    assert any("激活目标文档窗口失败" in w for w in result["warnings"])


class _RecordingProps:
    def __init__(self, history: list | None = None) -> None:
        object.__setattr__(self, "_history", history if history is not None else [])

    def __setattr__(self, name, value) -> None:
        object.__getattribute__(self, "_history").append((name, value))
        object.__setattr__(self, name, value)


class _FakeRange:
    def __init__(self, text: str = "") -> None:
        self._text = text
        self.text_sets: list[str] = []
        self.Font = _RecordingProps()
        self.ParagraphFormat = _RecordingProps()
        self.Start = 0
        self.End = len(text)
        self.Style = None
        self.Fields = SimpleNamespace(Count=0)

    @property
    def Text(self) -> str:
        return self._text

    @Text.setter
    def Text(self, value: str) -> None:
        self.text_sets.append(value)
        self._text = value


class _FakeParagraph:
    def __init__(self, text: str) -> None:
        self.Range = _FakeRange(text)
        self.Format = _RecordingProps()
        self._style = "正文"
        self.style_history: list = []

    @property
    def Style(self):
        return self._style

    @Style.setter
    def Style(self, value) -> None:
        self.style_history.append(value)
        self._style = value


class _CallableCollection:
    def __init__(self, items: list) -> None:
        self._items = items

    @property
    def Count(self) -> int:
        return len(self._items)

    def __call__(self, index: int):
        return self._items[index - 1]


class _FakeHeaders:
    def __init__(self, header_range: _FakeRange | None = None) -> None:
        self._range = header_range or _FakeRange("")
        self.LinkToPrevious = True

    @property
    def Range(self) -> _FakeRange:
        return self._range


class _FakeSection:
    def __init__(self, header_range: _FakeRange | None = None) -> None:
        self._headers = _FakeHeaders(header_range)
        self.PageSetup = _RecordingProps()

    def Headers(self, index: int) -> _FakeHeaders:
        return self._headers


class _FakeLiveDoc:
    def __init__(
        self,
        paragraph_texts: list[str] | None = None,
        header_text: str | None = None,
        full_name: str = "",
    ) -> None:
        self.paragraphs = [_FakeParagraph(t) for t in (paragraph_texts or [])]
        self.Paragraphs = _CallableCollection(self.paragraphs)
        sections = [_FakeSection(_FakeRange(header_text))] if header_text is not None else []
        self.sections = sections
        self.Sections = _CallableCollection(sections)
        self.Tables = _CallableCollection([])
        self.FullName = full_name

    def Activate(self) -> None:
        return None


def _run_live_case(
    monkeypatch: pytest.MonkeyPatch,
    preset: dict,
    plan_result: dict,
    *,
    scope: str = "all",
    paragraph_texts: list[str] | None = None,
    header_text: str | None = None,
):
    app = SimpleNamespace(ScreenUpdating=True, UndoRecord=SimpleNamespace())
    doc = _FakeLiveDoc(paragraph_texts=paragraph_texts, header_text=header_text)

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
    monkeypatch.setattr(
        apply_live,
        "resolve_fonts",
        lambda preset_arg, fonts: (preset_arg, []),
    )
    monkeypatch.setattr(
        apply_live,
        "save_snapshot",
        lambda doc_key, doc_name, backup_root=None, source_path=None: "backup.docx",
    )
    monkeypatch.setattr(apply_live, "verify_fingerprints", lambda d, plan: None)
    monkeypatch.setattr(apply_live, "UndoGroup", FakeUndoGroup)
    monkeypatch.setattr(apply_live, "retry", lambda fn, **kwargs: fn())
    monkeypatch.setattr(apply_live, "is_in_table", lambda para: False)
    monkeypatch.setattr(apply_live, "resolve_style", lambda doc_arg, role, style_name=None: "STYLE_SENTINEL")
    result = apply_live.apply_to_open_doc(
        "doc-key",
        preset,
        scope=scope,
        plan_result=plan_result,
    )
    return result, doc


def _item(role: str = "body", target: dict | None = None) -> dict:
    return {
        "para_index": 1,
        "role": role,
        "action": "apply",
        "target": target or {"font_cn": "宋体", "size_pt": 12},
        "current": {},
        "diffs": [],
        "uncertain": False,
        "text_preview": "正文",
    }


def test_apply_style_false_skips_live_style_but_applies_font(monkeypatch: pytest.MonkeyPatch) -> None:
    preset = {
        "roles": {
            "body": {
                "font_cn": "宋体",
                "size_pt": 14,
                "apply_style": False,
            }
        }
    }
    plan = {"items": [_item("body", {"font_cn": "宋体", "size_pt": 14})], "font_warnings": []}
    _result, doc = _run_live_case(monkeypatch, preset, plan, paragraph_texts=["正文内容"])
    para = doc.paragraphs[0]
    assert para.style_history == []
    assert para._style == "正文"
    font_sets = dict(para.Range.Font._history)
    assert font_sets["NameFarEast"] == "宋体"
    assert font_sets["Size"] == 14.0


def test_apply_style_default_and_true_apply_live_style(monkeypatch: pytest.MonkeyPatch) -> None:
    for apply_flag in (None, True):
        spec = {"font_cn": "宋体", "size_pt": 12}
        if apply_flag is not None:
            spec["apply_style"] = apply_flag
        preset = {"roles": {"body": spec}}
        plan = {"items": [_item("body", {"font_cn": "宋体", "size_pt": 12})], "font_warnings": []}
        _result, doc = _run_live_case(monkeypatch, preset, plan, paragraph_texts=["正文内容"])
        assert doc.paragraphs[0].style_history == ["STYLE_SENTINEL"]


def test_header_bold_or_align_only_updates_existing_header_without_overwriting_text(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    plan = {"items": [], "font_warnings": []}
    result, doc = _run_live_case(
        monkeypatch,
        {"roles": {}, "header": {"bold": True}},
        plan,
        scope="header_footer",
        header_text="原页眉文字",
    )
    rng = doc.sections[0]._headers.Range
    assert rng.text_sets == []
    assert dict(rng.Font._history)["Bold"] == -1
    assert result["warnings"] == []

    result2, doc2 = _run_live_case(
        monkeypatch,
        {"roles": {}, "header": {"align": "center"}},
        plan,
        scope="header_footer",
        header_text="原页眉文字",
    )
    rng2 = doc2.sections[0]._headers.Range
    assert rng2.text_sets == []
    assert dict(rng2.ParagraphFormat._history)["Alignment"] == 1
    assert rng2.Text == "原页眉文字"
    assert result2["warnings"] == []


def test_header_text_and_bold_writes_text_and_bold(monkeypatch: pytest.MonkeyPatch) -> None:
    plan = {"items": [], "font_warnings": []}
    _result, doc = _run_live_case(
        monkeypatch,
        {"roles": {}, "header": {"text": "新页眉", "bold": True}},
        plan,
        scope="header_footer",
        header_text="原页眉文字",
    )
    rng = doc.sections[0]._headers.Range
    assert rng.text_sets == ["新页眉"]
    assert rng.Text == "新页眉"
    assert dict(rng.Font._history)["Bold"] == -1
