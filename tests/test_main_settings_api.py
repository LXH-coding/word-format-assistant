from __future__ import annotations

import json
import os
import subprocess
import sys
import threading
from pathlib import Path
from types import SimpleNamespace

import pytest

from app.main import (
    COLLAPSED_OUTER_WIDTH,
    SIDEBAR_WIDTH,
    WORKSPACE_OUTER_WIDTH,
    Api,
    _app_icon_path,
    _compute_sidebar_bounds,
    _compute_workspace_bounds,
    _compute_workspace_restore_bounds,
    _persist_window_state,
    _update_settings,
)
from app.paths import (
    backups_dir,
    custom_presets_dir,
    logs_dir,
    settings_path,
)


@pytest.fixture(autouse=True)
def _isolate_appdata(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    monkeypatch.setenv("APPDATA", str(tmp_path / "roaming"))
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path / "local"))
    yield
    try:
        from app.update.client import set_update_service

        set_update_service(None)
    except Exception:
        pass


class FakeWindow:
    def __init__(
        self,
        width: int = 380,
        height: int = 760,
        x: int = 600,
        y: int = 100,
        on_top: bool = True,
    ) -> None:
        self.width = width
        self.height = height
        self.x = x
        self.y = y
        self.on_top = on_top
        self.resize_calls: list[tuple[int, int]] = []
        self.move_calls: list[tuple[int, int]] = []

    def resize(self, width: int, height: int) -> None:
        self.resize_calls.append((width, height))
        self.width = width
        self.height = height

    def move(self, x: int, y: int) -> None:
        self.move_calls.append((x, y))
        self.x = x
        self.y = y


def test_import_app_main_does_not_import_webview_or_com(tmp_path: Path) -> None:
    script = (
        "import json\n"
        "import sys\n"
        "import app.main\n"
        "print(json.dumps({\n"
        "    'webview': 'webview' in sys.modules,\n"
        "    'pythoncom': 'pythoncom' in sys.modules,\n"
        "    'win32com': any(m == 'win32com' or m.startswith('win32com.') for m in sys.modules),\n"
        "}))\n"
    )
    env = dict(os.environ)
    env["APPDATA"] = str(tmp_path / "roaming")
    env["LOCALAPPDATA"] = str(tmp_path / "local")
    env["PYTHONIOENCODING"] = "utf-8"
    result = subprocess.run(
        [sys.executable, "-c", script],
        cwd=str(Path(__file__).resolve().parent.parent),
        env=env,
        capture_output=True,
        text=True,
        encoding="utf-8",
        timeout=15,
        check=True,
    )
    payload = json.loads(result.stdout.strip().splitlines()[-1])
    assert payload == {"webview": False, "pythoncom": False, "win32com": False}


def test_get_bootstrap_exposes_backend_vocab(monkeypatch: pytest.MonkeyPatch) -> None:
    import app.main as main_module
    from app.engine.plan import ALIGN_LABELS, FIELD_LABELS, SCOPE_LABELS
    from app.rules.spec import ROLE_LABELS, ROLES

    monkeypatch.setattr(main_module, "list_open_docs_safe", lambda: [])
    result = Api().get_bootstrap()

    assert result["ok"] is True
    assert result["roles"] == [{"value": r, "label": ROLE_LABELS[r]} for r in ROLES]
    assert result["scope_labels"] == SCOPE_LABELS
    assert result["field_labels"] == FIELD_LABELS
    assert result["align_labels"] == ALIGN_LABELS


def test_frontend_vocab_fallback_matches_backend_vocab() -> None:
    from app.engine.plan import ALIGN_LABELS, FIELD_LABELS, SCOPE_LABELS

    fallback_path = (
        Path(__file__).resolve().parent.parent / "app" / "ui" / "src" / "vocabFallback.json"
    )
    fallback = json.loads(fallback_path.read_text(encoding="utf-8"))
    assert fallback == {
        "scope_labels": SCOPE_LABELS,
        "field_labels": FIELD_LABELS,
        "align_labels": ALIGN_LABELS,
    }


def test_compute_sidebar_bounds_open_keeps_right_edge() -> None:
    base_1x = (600, 100, 980, 860)
    opened_1x = _compute_sidebar_bounds(*base_1x, 1.0, True, None)
    assert opened_1x == (600 + 380 - (380 + SIDEBAR_WIDTH), 100, 980, 860)
    assert opened_1x[0] == 600 - SIDEBAR_WIDTH
    assert opened_1x[2] == base_1x[2]
    assert opened_1x[2] - opened_1x[0] == 628

    base_150 = (900, 200, 1470, 1340)
    opened_150 = _compute_sidebar_bounds(*base_150, 1.5, True, None)
    delta_150 = int(round(SIDEBAR_WIDTH * 1.5))
    assert delta_150 == 372
    assert opened_150[0] == 1470 - (570 + 372)
    assert opened_150[2] == base_150[2]
    assert (opened_150[2] - opened_150[0]) - (base_150[2] - base_150[0]) == 372
    assert opened_150[1] == base_150[1]
    assert opened_150[3] == base_150[3]


def test_compute_sidebar_bounds_repeat_open_and_close_restore_base() -> None:
    base = (600, 100, 980, 860)
    opened = _compute_sidebar_bounds(*base, 1.0, True, None)
    repeated = _compute_sidebar_bounds(*opened, 1.0, True, base)
    assert repeated == opened
    closed = _compute_sidebar_bounds(*opened, 1.0, False, base)
    assert closed == base

    base_150 = (900, 200, 1470, 1340)
    opened_150 = _compute_sidebar_bounds(*base_150, 1.5, True, None)
    assert _compute_sidebar_bounds(*opened_150, 1.5, True, base_150) == opened_150
    assert _compute_sidebar_bounds(*opened_150, 1.5, False, base_150) == base_150

    collapsed_from_none = _compute_sidebar_bounds(*opened, 1.0, False, None)
    assert collapsed_from_none == base


def test_compute_sidebar_bounds_clamps_to_work_left() -> None:
    opened = _compute_sidebar_bounds(100, 100, 480, 860, 1.0, True, None, work_left=0)
    assert opened == (0, 100, 628, 860)
    assert opened[2] - opened[0] == 628

    shifted = _compute_sidebar_bounds(
        352,
        100,
        980,
        860,
        1.0,
        False,
        (-50, 100, 330, 860),
        work_left=0,
    )
    assert shifted == (0, 100, 380, 860)
    assert shifted[2] - shifted[0] == 380

    opened_150 = _compute_sidebar_bounds(10, 20, 580, 1160, 1.5, True, None, work_left=100)
    assert opened_150[0] == 100
    assert opened_150[2] - opened_150[0] == 570 + 372


def test_set_sidebar_open_fallback_expand_collapse_and_idempotent() -> None:
    window = FakeWindow(width=380, height=760, x=600, y=100)
    api = Api()
    api.bind_window(window)
    assert not hasattr(api, "set_expanded")

    result = api.set_sidebar_open(True)
    assert result == {"ok": True, "sidebar_open": True}
    assert window.width == 380 + SIDEBAR_WIDTH
    assert window.x == 600 - SIDEBAR_WIDTH
    assert window.height == 760
    assert window.y == 100
    assert window.x + window.width == 980
    assert window.resize_calls[-1] == (628, 760)
    assert window.move_calls[-1] == (352, 100)

    resize_count = len(window.resize_calls)
    move_count = len(window.move_calls)
    result = api.set_sidebar_open(True)
    assert result == {"ok": True, "sidebar_open": True}
    assert window.width == 628
    assert window.x == 352
    assert len(window.resize_calls) == resize_count + 1
    assert window.resize_calls[-1] == (628, 760)
    assert len(window.move_calls) == move_count + 1
    assert window.move_calls[-1] == (352, 100)

    result = api.set_sidebar_open(False)
    assert result == {"ok": True, "sidebar_open": False}
    assert window.width == 380
    assert window.x == 600
    assert window.height == 760
    assert window.y == 100
    assert window.x + window.width == 980

    result = api.set_sidebar_open(False)
    assert result == {"ok": True, "sidebar_open": False}
    assert window.width == 380
    assert window.x == 600


def test_set_sidebar_open_without_window_only_updates_flag() -> None:
    api = Api()
    assert api.set_sidebar_open(True) == {"ok": True}
    assert api._sidebar_open is True
    assert api.set_sidebar_open(False) == {"ok": True}
    assert api._sidebar_open is False


def test_persist_window_state_writes_collapsed_geometry_and_preserves_other_keys() -> None:
    path = settings_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(
        json.dumps(
            {
                "pending_update": {"version": "0.2.0", "sha256": "a" * 64},
                "last_preset": "office_common",
            },
            ensure_ascii=False,
        ),
        encoding="utf-8",
    )

    expanded_window = FakeWindow(width=628, height=800, x=352, y=200, on_top=True)
    api = Api()
    api._sidebar_open = True
    api._collapsed_logical_x = 600
    _persist_window_state(expanded_window, api)

    saved = json.loads(path.read_text(encoding="utf-8"))
    assert saved["window_width"] == COLLAPSED_OUTER_WIDTH == 380
    assert saved["window_x"] == 600
    assert saved["window_height"] == 800
    assert saved["window_y"] == 200
    assert saved["on_top"] is True
    assert saved["pending_update"] == {"version": "0.2.0", "sha256": "a" * 64}
    assert saved["last_preset"] == "office_common"
    assert not list(path.parent.glob("*.tmp"))

    collapsed_window = FakeWindow(width=380, height=760, x=640, y=120, on_top=False)
    collapsed_api = Api()
    collapsed_api._sidebar_open = False
    collapsed_api._collapsed_logical_x = 999
    _persist_window_state(collapsed_window, collapsed_api)
    saved = json.loads(path.read_text(encoding="utf-8"))
    assert saved["window_width"] == 380
    assert saved["window_x"] == 640
    assert saved["window_y"] == 120
    assert saved["on_top"] is False
    assert saved["pending_update"] == {"version": "0.2.0", "sha256": "a" * 64}
    assert not list(path.parent.glob("*.tmp"))


def test_update_settings_set_on_top_and_save_last_preset_merge_keys() -> None:
    path = settings_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(
        json.dumps({"pending_update": {"version": "0.3.0"}, "window_width": 380}),
        encoding="utf-8",
    )

    merged = _update_settings({"window_x": 123})
    assert merged["window_x"] == 123
    assert merged["pending_update"] == {"version": "0.3.0"}
    saved = json.loads(path.read_text(encoding="utf-8"))
    assert saved["window_x"] == 123
    assert saved["pending_update"] == {"version": "0.3.0"}

    window = SimpleNamespace(on_top=False)
    api = Api()
    api.bind_window(window)
    assert api.set_on_top(True) == {"ok": True}
    assert window.on_top is True
    assert api.save_last_preset("custom_preset") == {"ok": True}

    saved = json.loads(path.read_text(encoding="utf-8"))
    assert saved["on_top"] is True
    assert saved["last_preset"] == "custom_preset"
    assert saved["pending_update"] == {"version": "0.3.0"}
    assert saved["window_x"] == 123
    assert not list(path.parent.glob("*.tmp"))


def test_set_on_top_win32_uses_setwindowpos_without_touching_window_on_top_setter(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    calls: list[tuple[int, int, int]] = []

    class FakeUser32:
        def SetWindowPos(self, hwnd, insert_after, x, y, cx, cy, flags):
            hwnd_val = hwnd.value if hasattr(hwnd, "value") else int(hwnd)
            after_val = insert_after.value if hasattr(insert_after, "value") else int(insert_after)
            calls.append((int(hwnd_val), int(after_val), int(flags)))
            return 1

    import ctypes

    monkeypatch.setattr(os, "name", "nt")
    monkeypatch.setattr(ctypes, "windll", SimpleNamespace(user32=FakeUser32()))

    class FakeNativeWindow:
        def __init__(self) -> None:
            self.width = 380
            self.height = 760
            self.x = 600
            self.y = 100
            self.setter_calls = 0
            self._Window__on_top = True
            self.native = SimpleNamespace(Handle=SimpleNamespace(ToInt32=lambda: 12345))

        @property
        def on_top(self) -> bool:
            return self._Window__on_top

        @on_top.setter
        def on_top(self, value: bool) -> None:
            self.setter_calls += 1
            raise AssertionError("Win32 path must not call pywebview on_top setter")

    window = FakeNativeWindow()
    api = Api()
    api.bind_window(window)

    assert api.set_on_top(False) == {"ok": True}
    assert window.on_top is False
    assert window.setter_calls == 0
    assert len(calls) == 1 and calls[0][0] == 12345
    assert calls[0][1] == ctypes.c_void_p(-2).value

    assert api.set_on_top(True) == {"ok": True}
    assert window.on_top is True
    assert calls[-1][1] == ctypes.c_void_p(-1).value
    saved = json.loads(settings_path().read_text(encoding="utf-8"))
    assert saved["on_top"] is True


def test_update_settings_concurrent_writers_keep_both_keys() -> None:
    barrier = threading.Barrier(2)

    def worker(key: str, start: int) -> None:
        barrier.wait()
        for offset in range(5):
            _update_settings({key: start + offset})

    threads = [
        threading.Thread(target=worker, args=("first", 10)),
        threading.Thread(target=worker, args=("second", 20)),
    ]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()

    saved = json.loads(settings_path().read_text(encoding="utf-8"))
    assert saved["first"] == 14
    assert saved["second"] == 24
    assert not list(settings_path().parent.glob("*.tmp"))


def test_set_auto_check_update_persists_and_notifies_service(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    import app.update.client as update_client

    path = settings_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps({"pending_update": {"version": "0.4.0"}}), encoding="utf-8")

    calls: list[bool] = []

    class FakeService:
        def set_auto_check_enabled(self, enabled: bool) -> None:
            calls.append(bool(enabled))

    monkeypatch.setattr(update_client, "get_update_service", lambda: FakeService())
    api = Api()

    result = api.set_auto_check_update(False)
    assert result == {"ok": True, "auto_check_update": False}
    assert calls == [False]
    saved = json.loads(path.read_text(encoding="utf-8"))
    assert saved["auto_check_update"] is False
    assert saved["pending_update"] == {"version": "0.4.0"}

    result = api.set_auto_check_update(True)
    assert result == {"ok": True, "auto_check_update": True}
    assert calls == [False, True]
    saved = json.loads(path.read_text(encoding="utf-8"))
    assert saved["auto_check_update"] is True
    assert saved["pending_update"] == {"version": "0.4.0"}

    monkeypatch.setattr(update_client, "get_update_service", lambda: object())
    result = api.set_auto_check_update(False)
    assert result == {"ok": True, "auto_check_update": False}


def test_get_settings_overview_counts_backups_and_reports_paths() -> None:
    from app import version as version_module

    bdir = backups_dir()
    (bdir / "nested").mkdir(parents=True, exist_ok=True)
    # 新口径按「备份次数」统计：每个一级目录一条记录，根目录散落 docx 也各算一条；忽略无关 .bak
    (bdir / "one_内存快照.docx").write_bytes(b"1234")
    (bdir / "nested" / "two_内存快照.docx").write_bytes(b"12345678")
    (bdir / "nested" / "ignored.bak").write_bytes(b"ignored")

    api = Api()
    result = api.get_settings_overview()
    assert result["ok"] is True
    assert result["settings"] == {"on_top": True, "auto_check_update": True}
    assert result["backup"] == {
        "count": 2,
        "total_bytes": 12,
        "path": str(bdir),
    }
    assert result["paths"] == {
        "presets_dir": str(custom_presets_dir()),
        "backups_dir": str(bdir),
        "logs_dir": str(logs_dir()),
    }
    assert result["version"] == version_module.__version__
    assert result["publisher"] == "LXH"
    assert result["repo_url"].startswith("https://github.com/")
    assert result["repo_url"].endswith("/word-format-assistant")
    assert result["frozen"] is False


def test_get_settings_overview_handles_missing_backups_and_saved_settings() -> None:
    path = settings_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(
        json.dumps({"on_top": False, "auto_check_update": False}),
        encoding="utf-8",
    )
    assert not backups_dir().exists()

    result = Api().get_settings_overview()
    assert result["ok"] is True
    assert result["settings"] == {"on_top": False, "auto_check_update": False}
    assert result["backup"]["count"] == 0
    assert result["backup"]["total_bytes"] == 0


def test_delete_custom_preset_removes_custom_files_and_protects_builtin() -> None:
    from app.rules.spec import list_presets, presets_dir, save_custom_preset

    saved = save_custom_preset({"name": "测试自定义预设"}, filename="custom_delete_me")
    preset_id = saved["id"]
    preset_path = Path(saved["path"])
    assert preset_path.is_file()

    api = Api()
    result = api.delete_custom_preset(preset_id)
    assert result["ok"] is True
    assert not preset_path.exists()
    assert all(item["id"] != preset_id for item in result["presets"])
    assert all(item["id"] != preset_id for item in list_presets())

    custom_dir = custom_presets_dir()
    yml_path = custom_dir / "yml_custom_preset.yml"
    yml_path.write_text("name: yml_custom_preset\n", encoding="utf-8")
    result = api.delete_custom_preset("yml_custom_preset")
    assert result["ok"] is True
    assert not yml_path.exists()

    builtin_file = sorted(presets_dir().glob("*.yaml"))[0]
    builtin_id = builtin_file.stem
    result = api.delete_custom_preset(builtin_id)
    assert result["ok"] is False
    assert "内置预设" in result["error"]
    assert builtin_file.is_file()


def test_delete_custom_preset_rejects_invalid_and_missing_ids() -> None:
    custom_dir = custom_presets_dir()
    custom_dir.mkdir(parents=True, exist_ok=True)
    sentinel = custom_dir / "keep_me.yaml"
    sentinel.write_text("name: keep_me\n", encoding="utf-8")

    api = Api()
    for bad_id in ("../evil", "a/b", "a\\b", "", "..", "."):
        result = api.delete_custom_preset(bad_id)
        assert result["ok"] is False
        assert "预设标识无效" in result["error"]

    result = api.delete_custom_preset("missing_custom_preset_xyz")
    assert result["ok"] is False
    assert "找不到自定义预设" in result["error"]
    assert sentinel.is_file()


def test_open_data_dir_whitelists_paths_and_creates_directories(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    opened: list[str] = []
    monkeypatch.setattr(os, "startfile", lambda path: opened.append(path), raising=False)

    expected = {
        "presets": custom_presets_dir(),
        "backups": backups_dir(),
        "logs": logs_dir(),
    }
    api = Api()
    for kind, target in expected.items():
        assert not target.exists()
        result = api.open_data_dir(kind)
        assert result == {"ok": True, "path": str(target)}
        assert target.is_dir()
        assert opened[-1] == str(target)

    opened_count = len(opened)
    result = api.open_data_dir("registry")
    assert result["ok"] is False
    assert "不支持的目录类型" in result["error"]
    assert len(opened) == opened_count


def test_app_icon_path_points_to_repo_icon() -> None:
    icon = _app_icon_path()
    assert icon.is_file()
    assert icon.name == "app.ico"
    assert icon.parent.name == "scripts"
    expected = Path(__file__).resolve().parent.parent / "scripts" / "app.ico"
    assert icon.resolve() == expected.resolve()


def test_set_workspace_expanded_fallback_restores_sidebar_states() -> None:
    window = FakeWindow(width=380, height=760, x=600, y=100)
    api = Api()
    api.bind_window(window)

    assert api.set_workspace_expanded(True) == {"ok": True, "workspace_expanded": True}
    assert window.width == WORKSPACE_OUTER_WIDTH == 920
    assert window.x == 60
    assert window.x + window.width == 980
    assert window.height == 760 and window.y == 100
    # 重复调用幂等
    resize_count = len(window.resize_calls)
    assert api.set_workspace_expanded(True)["workspace_expanded"] is True
    assert len(window.resize_calls) == resize_count

    assert api.set_workspace_expanded(False) == {"ok": True, "workspace_expanded": False}
    assert (window.x, window.width, window.x + window.width) == (600, 380, 980)
    assert api.set_workspace_expanded(False)["workspace_expanded"] is False

    # 进入前侧栏打开：收起恢复到 380 + 248
    api2 = Api()
    window2 = FakeWindow(width=380, height=760, x=600, y=100)
    api2.bind_window(window2)
    assert api2.set_sidebar_open(True)["sidebar_open"] is True
    assert (window2.x, window2.width) == (352, 628)
    assert api2.set_workspace_expanded(True)["workspace_expanded"] is True
    assert (window2.x, window2.width, window2.x + window2.width) == (60, 920, 980)
    assert api2.set_workspace_expanded(False)["workspace_expanded"] is False
    assert (window2.x, window2.width, window2.x + window2.width) == (352, 628, 980)


def test_workspace_expanded_sidebar_toggle_uses_latest_state_on_restore() -> None:
    api = Api()
    window = FakeWindow(width=380, height=760, x=600, y=100)
    api.bind_window(window)
    api.set_sidebar_open(True)  # 进入前侧栏开
    api.set_workspace_expanded(True)
    assert (window.x, window.width) == (60, 920)

    # 加宽期间关闭侧栏：不改外层窗口宽度
    assert api.set_sidebar_open(False) == {"ok": True, "sidebar_open": False}
    assert (window.x, window.width) == (60, 920)
    assert api.set_workspace_expanded(False)["workspace_expanded"] is False
    assert (window.x, window.width, window.x + window.width) == (600, 380, 980)

    # 进入前侧栏关，加宽期间打开
    api2 = Api()
    window2 = FakeWindow(width=380, height=760, x=600, y=100)
    api2.bind_window(window2)
    api2.set_workspace_expanded(True)
    assert (window2.x, window2.width) == (60, 920)
    assert api2.set_sidebar_open(True)["sidebar_open"] is True
    assert (window2.x, window2.width) == (60, 920)
    assert api2.set_workspace_expanded(False)["workspace_expanded"] is False
    assert (window2.x, window2.width, window2.x + window2.width) == (352, 628, 980)


def test_workspace_expanded_persist_writes_base_collapsed_x_not_widened_x() -> None:
    path = settings_path()
    path.parent.mkdir(parents=True, exist_ok=True)

    window = FakeWindow(width=380, height=800, x=600, y=150)
    api = Api()
    api.bind_window(window)
    api.set_sidebar_open(True)
    api.set_workspace_expanded(True)
    assert window.x == 60 and window.width == 920
    _persist_window_state(window, api)
    saved = json.loads(path.read_text(encoding="utf-8"))
    assert saved["window_width"] == COLLAPSED_OUTER_WIDTH == 380
    assert saved["window_x"] == 600
    assert saved["window_height"] == 800
    assert saved["window_y"] == 150

    # 加宽期间再把侧栏关掉，持久化仍写收起前基准 x
    api.set_sidebar_open(False)
    _persist_window_state(window, api)
    saved = json.loads(path.read_text(encoding="utf-8"))
    assert saved["window_width"] == 380
    assert saved["window_x"] == 600


def test_compute_workspace_bounds_dpi_clamp_and_restore() -> None:
    expanded = _compute_workspace_bounds(900, 200, 1470, 1340, 1.5, 0, 2560)
    assert expanded == (1470 - round(920 * 1.5), 200, 1470, 1340)
    assert expanded[2] - expanded[0] == 1380

    clamped = _compute_workspace_bounds(0, 100, 500, 860, 1.0, 0, 1920)
    assert clamped[0] == 16
    assert clamped[2] - clamped[0] == 920
    assert clamped[2] - clamped[0] <= 1920 - 32

    narrow = _compute_workspace_bounds(0, 100, 500, 860, 1.0, 0, 600)
    width = narrow[2] - narrow[0]
    assert width == 600 - 32
    assert narrow[0] >= 16
    assert width < 680  # 屏幕本身更小时以可用宽度为准

    pre_closed = (900, 200, 1470, 1340)
    assert _compute_workspace_restore_bounds(pre_closed, 1.5, False, 0) == (900, 200, 1470, 1340)
    assert _compute_workspace_restore_bounds(pre_closed, 1.5, True, 0) == (528, 200, 1470, 1340)

    pre_sidebar = (528, 200, 1470, 1340)
    assert _compute_workspace_restore_bounds(pre_sidebar, 1.5, False, 0) == (900, 200, 1470, 1340)
    assert _compute_workspace_restore_bounds(pre_sidebar, 1.5, True, 0) == (528, 200, 1470, 1340)


class _FakeCFunc:
    def __init__(self, fn) -> None:
        self._fn = fn
        self.argtypes = None
        self.restype = None

    def __call__(self, *args):
        return self._fn(*args)


class _FakeUser32ForWorkspace:
    def __init__(self, scale: float = 1.5) -> None:
        self.scale = scale
        self.rect = (900, 200, 1470, 1340)
        self.set_calls: list[tuple[int, int, int, int, int]] = []
        self.GetWindowRect = _FakeCFunc(self._get_window_rect)
        self.SetWindowPos = _FakeCFunc(self._set_window_pos)
        self.GetDpiForWindow = _FakeCFunc(lambda hwnd: int(round(96 * self.scale)))
        self.MonitorFromWindow = _FakeCFunc(lambda hwnd, flags: 1)
        self.GetMonitorInfoW = _FakeCFunc(self._get_monitor_info)
        self.SystemParametersInfoW = _FakeCFunc(lambda *args: 0)

    def _get_window_rect(self, hwnd, ptr):
        obj = ptr._obj
        obj.left, obj.top, obj.right, obj.bottom = self.rect
        return 1

    def _set_window_pos(self, hwnd, after, x, y, cx, cy, flags):
        self.set_calls.append((int(x), int(y), int(cx), int(cy), int(flags)))
        self.rect = (int(x), int(y), int(x) + int(cx), int(y) + int(cy))
        return 1

    def _get_monitor_info(self, monitor, ptr):
        info = ptr._obj
        info.rcWork.left = 0
        info.rcWork.top = 0
        info.rcWork.right = 2560
        info.rcWork.bottom = 1440
        return 1


def test_set_workspace_expanded_win32_dpi_and_persist(monkeypatch: pytest.MonkeyPatch) -> None:
    import ctypes

    user32 = _FakeUser32ForWorkspace(scale=1.5)
    monkeypatch.setattr(os, "name", "nt")
    monkeypatch.setattr(ctypes, "windll", SimpleNamespace(user32=user32))

    window = FakeWindow(width=570, height=800, x=900, y=200)
    window.native = SimpleNamespace(Handle=SimpleNamespace(ToInt32=lambda: 12345), _scale=1.5)
    api = Api()
    api.bind_window(window)

    assert api.set_workspace_expanded(True) == {"ok": True, "workspace_expanded": True}
    x, y, cx, cy, _flags = user32.set_calls[-1]
    assert (x, cx) == (90, 1380)
    assert x + cx == 1470
    assert (y, cy) == (200, 1140)

    path = settings_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    _persist_window_state(window, api)
    saved = json.loads(path.read_text(encoding="utf-8"))
    assert saved["window_width"] == 380
    assert saved["window_x"] == 600

    # 加宽期间切换侧栏，按最新状态恢复
    assert api.set_sidebar_open(True)["sidebar_open"] is True
    assert len(user32.set_calls) == 1  # 不调整外层宽度
    assert api.set_workspace_expanded(False)["workspace_expanded"] is False
    x2, y2, cx2, cy2, _ = user32.set_calls[-1]
    assert (x2, cx2) == (1470 - 942, 942)
    assert (y2, cy2) == (200, 1140)
