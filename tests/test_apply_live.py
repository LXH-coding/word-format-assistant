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
