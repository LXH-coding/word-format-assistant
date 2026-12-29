from __future__ import annotations

import json
import os
from datetime import datetime
from pathlib import Path
from types import SimpleNamespace

import pytest

import app.main as main_module
from app.main import (
    COLLAPSED_OUTER_WIDTH,
    _is_offscreen_minimized_coord,
    _is_window_minimized,
    _persist_window_state,
    _resolve_startup_window_position,
    _startup_window_height,
    _update_settings,
    load_settings,
    save_settings,
)
from app.paths import settings_path


@pytest.fixture(autouse=True)
def _isolate_appdata(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    monkeypatch.setenv("APPDATA", str(tmp_path / "roaming"))
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path / "local"))
    yield


class _FakeWindow:
    def __init__(
        self,
        x: int = 600,
        y: int = 100,
        width: int = 380,
        height: int = 760,
        on_top: bool = True,
        **extra: object,
    ) -> None:
        self.x = x
        self.y = y
        self.width = width
        self.height = height
        self.on_top = on_top
        for key, value in extra.items():
            setattr(self, key, value)


class _FixedDateTime(datetime):
    @classmethod
    def now(cls, tz=None):  # type: ignore[override]
        return datetime(2026, 1, 2, 3, 4, 5)


def test_settings_tests_use_isolated_appdata(tmp_path: Path) -> None:
    root = tmp_path.resolve()
    assert Path(os.environ["APPDATA"]).resolve().is_relative_to(root)
    assert Path(os.environ["LOCALAPPDATA"]).resolve().is_relative_to(root)
    assert settings_path().resolve().is_relative_to(root)


def test_load_settings_accepts_utf8_bom_and_update_writes_clean_utf8(tmp_path: Path) -> None:
    path = settings_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    payload = {
        "last_preset": "自定义预设",
        "pending_update": {"version": "0.2.0", "sha256": "a" * 64},
        "window_x": -21332,
        "on_top": False,
        "auto_check_update": False,
    }
    path.write_bytes(
        b"\xef\xbb\xbf" + json.dumps(payload, ensure_ascii=False).encode("utf-8")
    )

    loaded = load_settings()
    assert loaded == payload

    _update_settings({"window_x": 1000, "window_y": 32})
    raw = path.read_bytes()
    assert raw.startswith(b"{")
    saved = json.loads(raw.decode("utf-8"))
    assert saved["window_x"] == 1000
    assert saved["window_y"] == 32
    assert saved["last_preset"] == "自定义预设"
    assert saved["pending_update"] == payload["pending_update"]
    assert saved["on_top"] is False
    assert saved["auto_check_update"] is False


def test_update_helper_read_settings_accepts_utf8_bom(tmp_path: Path) -> None:
    from app.update import helper

    path = settings_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    payload = {"pending_update": {"version": "0.3.0", "sha256": "b" * 64}}
    path.write_bytes(b"\xef\xbb\xbf" + json.dumps(payload, ensure_ascii=False).encode("utf-8"))

    assert path.resolve().is_relative_to(tmp_path.resolve())
    assert helper._read_settings() == payload


def test_corrupt_settings_backed_up_without_overwriting_existing(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    monkeypatch.setattr(main_module, "datetime", _FixedDateTime)
    path = settings_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    first_bytes = "{ not valid json 中文".encode("utf-8")
    path.write_bytes(first_bytes)

    assert load_settings() == {}
    assert not path.exists()
    backups = sorted(path.parent.glob("settings.corrupt-*.json"))
    assert len(backups) == 1
    assert backups[0].name == "settings.corrupt-20260102-030405.json"
    assert backups[0].read_bytes() == first_bytes

    _update_settings({"on_top": False})
    assert json.loads(path.read_text(encoding="utf-8")) == {"on_top": False}
    assert len(list(path.parent.glob("settings.corrupt-*.json"))) == 1

    second_bytes = b"[1, 2, 3]"
    path.write_bytes(second_bytes)
    assert load_settings() == {}
    backups = sorted(path.parent.glob("settings.corrupt-*.json"))
    assert len(backups) == 2
    assert backups[0].name == "settings.corrupt-20260102-030405-1.json"
    assert backups[0].read_bytes() == second_bytes
    assert backups[1].name == "settings.corrupt-20260102-030405.json"
    assert backups[1].read_bytes() == first_bytes

    _update_settings({"window_x": 42})
    saved = json.loads(path.read_text(encoding="utf-8"))
    assert saved == {"window_x": 42}
    assert backups[1].read_bytes() == first_bytes


def test_non_dict_json_root_is_backed_up_and_protected(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(main_module, "datetime", _FixedDateTime)
    path = settings_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text('"hello"', encoding="utf-8")

    assert load_settings() == {}
    backups = list(path.parent.glob("settings.corrupt-*.json"))
    assert len(backups) == 1
    assert backups[0].read_text(encoding="utf-8") == '"hello"'

    _update_settings({"on_top": False})
    assert json.loads(path.read_text(encoding="utf-8")) == {"on_top": False}
    assert len(list(path.parent.glob("settings.corrupt-*.json"))) == 1


def _seed_settings() -> None:
    save_settings(
        {
            "window_x": 600,
            "window_y": 150,
            "window_height": 800,
            "last_preset": "office_common",
            "on_top": True,
        }
    )


def test_persist_minimized_window_keeps_position_and_height() -> None:
    _seed_settings()
    window = _FakeWindow(x=-21332, y=-21332, height=37, on_top=False, minimized=True)
    _persist_window_state(window)

    saved = load_settings()
    assert saved["window_x"] == 600
    assert saved["window_y"] == 150
    assert saved["window_height"] == 800
    assert saved["window_width"] == COLLAPSED_OUTER_WIDTH
    assert saved["on_top"] is False
    assert saved["last_preset"] == "office_common"


def test_persist_uses_injected_minimized_check(monkeypatch: pytest.MonkeyPatch) -> None:
    _seed_settings()
    monkeypatch.setattr(main_module, "_is_window_minimized", lambda window, api=None: True)
    window = _FakeWindow(x=-21332, y=-21332, height=37, on_top=False)
    _persist_window_state(window)

    saved = load_settings()
    assert saved["window_x"] == 600
    assert saved["window_y"] == 150
    assert saved["window_height"] == 800
    assert saved["window_width"] == COLLAPSED_OUTER_WIDTH
    assert saved["on_top"] is False
    assert saved["last_preset"] == "office_common"


def test_persist_detects_minimized_via_win32_isiconic(monkeypatch: pytest.MonkeyPatch) -> None:
    import ctypes

    calls: list[int] = []

    class FakeUser32:
        def IsIconic(self, hwnd):
            calls.append(int(hwnd.value if hasattr(hwnd, "value") else hwnd))
            return 1

    monkeypatch.setattr(os, "name", "nt")
    monkeypatch.setattr(ctypes, "windll", SimpleNamespace(user32=FakeUser32()))
    _seed_settings()
    window = _FakeWindow(
        x=-21332,
        y=-21332,
        height=37,
        on_top=False,
        native=SimpleNamespace(Handle=SimpleNamespace(ToInt32=lambda: 4321)),
    )
    _persist_window_state(window)

    assert calls == [4321]
    saved = load_settings()
    assert saved["window_x"] == 600
    assert saved["window_y"] == 150
    assert saved["window_height"] == 800
    assert saved["window_width"] == COLLAPSED_OUTER_WIDTH
    assert saved["on_top"] is False
    assert saved["last_preset"] == "office_common"


def test_is_window_minimized_handles_attr_callable_and_errors(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    assert _is_window_minimized(SimpleNamespace(minimized=True)) is True
    assert _is_window_minimized(SimpleNamespace(minimized=lambda: True)) is True
    assert _is_window_minimized(SimpleNamespace(minimized=lambda: 1 / 0)) is False
    assert _is_window_minimized(SimpleNamespace()) is False

    class RaisingUser32:
        def IsIconic(self, hwnd):
            raise RuntimeError("boom")

    import ctypes

    monkeypatch.setattr(os, "name", "nt")
    monkeypatch.setattr(ctypes, "windll", SimpleNamespace(user32=RaisingUser32()))
    window = SimpleNamespace(native=SimpleNamespace(Handle=SimpleNamespace(ToInt32=lambda: 99)))
    assert _is_window_minimized(window) is False


def test_is_offscreen_minimized_coord_threshold() -> None:
    assert _is_offscreen_minimized_coord(-21332) is True
    assert _is_offscreen_minimized_coord(-32000) is True
    assert _is_offscreen_minimized_coord(-1920) is False
    assert _is_offscreen_minimized_coord(0) is False
    assert _is_offscreen_minimized_coord(True) is False
    assert _is_offscreen_minimized_coord(None) is False
    assert _is_offscreen_minimized_coord("abc") is False


def test_persist_skips_only_offscreen_magic_dimension() -> None:
    _seed_settings()
    _persist_window_state(_FakeWindow(x=-32000, y=100, height=760, on_top=True, minimized=False))
    saved = load_settings()
    assert saved["window_x"] == 600
    assert saved["window_y"] == 100
    assert saved["window_height"] == 760
    assert saved["window_width"] == COLLAPSED_OUTER_WIDTH

    _seed_settings()
    _persist_window_state(_FakeWindow(x=700, y=-21332, height=760, on_top=True, minimized=False))
    saved = load_settings()
    assert saved["window_x"] == 700
    assert saved["window_y"] == 150

    _seed_settings()
    _persist_window_state(_FakeWindow(x=-1920, y=100, height=760, on_top=True, minimized=False))
    saved = load_settings()
    assert saved["window_x"] == -1920
    assert saved["window_y"] == 100


def test_resolve_startup_window_position_invalid_inputs() -> None:
    assert _resolve_startup_window_position(None, 100, 380, 760, 1.0, (0, 0, 1920, 1040)) is None
    assert _resolve_startup_window_position(100, None, 380, 760, 1.0, (0, 0, 1920, 1040)) is None
    assert _resolve_startup_window_position("100", 100, 380, 760, 1.0, (0, 0, 1920, 1040)) is None
    assert _resolve_startup_window_position(100, "100", 380, 760, 1.0, (0, 0, 1920, 1040)) is None
    assert _resolve_startup_window_position(True, 100, 380, 760, 1.0, (0, 0, 1920, 1040)) is None
    assert _resolve_startup_window_position(100, True, 380, 760, 1.0, (0, 0, 1920, 1040)) is None
    assert _resolve_startup_window_position(-21332, 100, 380, 760, 1.0, None) is None
    assert _resolve_startup_window_position(100, -21332, 380, 760, 1.0, None) is None
    assert _resolve_startup_window_position(-32000, 100, 380, 760, 1.0, None) is None
    assert _resolve_startup_window_position(100, -32000, 380, 760, 1.0, (0, 0, 1920, 1040)) is None


def test_resolve_startup_window_position_no_work_area_accepts_valid_int() -> None:
    assert _resolve_startup_window_position(500, 100, 380, 760, 1.0, None) == (500, 100)
    assert _resolve_startup_window_position(-1920, 100, 380, 760, 1.0, None) == (-1920, 100)


def test_resolve_startup_window_position_visible_on_primary_and_secondary() -> None:
    work = (0, 0, 1920, 1040)
    assert _resolve_startup_window_position(100, 50, 380, 760, 1.0, work) == (100, 50)
    # 左侧副屏：work_area 传入候选点所在副屏的工作区
    secondary = (-1920, 0, 0, 1040)
    assert _resolve_startup_window_position(-1800, 50, 380, 760, 1.0, secondary) == (-1800, 50)
    # 同一坐标若误用主屏工作区则无交集 -> None
    assert _resolve_startup_window_position(-1800, 50, 380, 760, 1.0, work) is None
    # 半屏露出：180px >= 120，视为可见
    assert _resolve_startup_window_position(-200, 50, 380, 760, 1.0, work) == (-200, 50)
    # 露出过少：70px < 120 -> None
    assert _resolve_startup_window_position(1850, 50, 380, 760, 1.0, work) is None
    # 完全在屏幕外
    assert _resolve_startup_window_position(5000, 50, 380, 760, 1.0, work) is None
    assert _resolve_startup_window_position(100, 5000, 380, 760, 1.0, work) is None
    assert _resolve_startup_window_position(100, -5000, 380, 760, 1.0, work) is None


def test_resolve_startup_window_position_scales_work_area() -> None:
    physical = (0, 0, 2880, 1560)
    assert _resolve_startup_window_position(100, 50, 380, 760, 1.5, physical) == (100, 50)
    assert _resolve_startup_window_position(1850, 50, 380, 760, 1.5, physical) is None
    assert _resolve_startup_window_position(-200, 50, 380, 760, 1.5, physical) == (-200, 50)


def test_startup_window_height_is_type_safe_and_clamped() -> None:
    assert _startup_window_height({"window_height": "abc"}) == 760
    assert _startup_window_height({"window_height": None}) == 760
    assert _startup_window_height({"window_height": True}) == 760
    assert _startup_window_height({}) == 760
    assert _startup_window_height({"window_height": 100}) == 520
    assert _startup_window_height({"window_height": 9999}) == 1400
    assert _startup_window_height({"window_height": 751}) == 751
    assert _startup_window_height({"window_height": "800"}) == 800
