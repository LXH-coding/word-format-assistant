from __future__ import annotations

import ctypes
import json
import logging
import os
import shutil
import sys
import threading
import uuid
from ctypes import wintypes
from datetime import datetime
from logging.handlers import RotatingFileHandler
from pathlib import Path
from typing import Any

from app.paths import ensure_dirs, logs_dir, settings_path
from app.version import __version__

logger = logging.getLogger("word_format_assistant")

COLLAPSED_OUTER_WIDTH = 380
SIDEBAR_WIDTH = 248
WORKSPACE_OUTER_WIDTH = 920
WORKSPACE_MIN_WIDTH = 680
_WORKSPACE_MARGIN = 16
_WORKSPACE_GAP = 32
_SETTINGS_LOCK = threading.RLock()

_SWP_NOZORDER = 0x0004
_SWP_NOSIZE = 0x0001
_SWP_NOMOVE = 0x0002
_SWP_NOACTIVATE = 0x0010
_SPI_GETWORKAREA = 0x0030
_MONITOR_DEFAULTTONEAREST = 2
# Windows 最小化离屏占位坐标（如 -32000，DPI 缩放后如 -21332）远小于正常副屏负坐标。
_MINIMIZED_COORD_THRESHOLD = -10000

OFN_PATHMUSTEXIST = 0x00000800
OFN_FILEMUSTEXIST = 0x00001000
OFN_NOCHANGEDIR = 0x00000008
OFN_OVERWRITEPROMPT = 0x00000002


class _MONITORINFO(ctypes.Structure):
    _fields_ = [
        ("cbSize", wintypes.DWORD),
        ("rcMonitor", wintypes.RECT),
        ("rcWork", wintypes.RECT),
        ("dwFlags", wintypes.DWORD),
    ]


class OPENFILENAMEW(ctypes.Structure):
    _fields_ = [
        ("lStructSize", wintypes.DWORD),
        ("hwndOwner", wintypes.HWND),
        ("hInstance", wintypes.HINSTANCE),
        ("lpstrFilter", wintypes.LPCWSTR),
        ("lpstrCustomFilter", wintypes.LPWSTR),
        ("nMaxCustFilter", wintypes.DWORD),
        ("nFilterIndex", wintypes.DWORD),
        ("lpstrFile", wintypes.LPWSTR),
        ("nMaxFile", wintypes.DWORD),
        ("lpstrFileTitle", wintypes.LPWSTR),
        ("nMaxFileTitle", wintypes.DWORD),
        ("lpstrInitialDir", wintypes.LPCWSTR),
        ("lpstrTitle", wintypes.LPCWSTR),
        ("Flags", wintypes.DWORD),
        ("nFileOffset", wintypes.WORD),
        ("nFileExtension", wintypes.WORD),
        ("lpstrDefExt", wintypes.LPCWSTR),
        ("lCustData", wintypes.LPARAM),
        ("lpfnHook", wintypes.LPVOID),
        ("lpTemplateName", wintypes.LPCWSTR),
        ("pvReserved", wintypes.LPVOID),
        ("dwReserved", wintypes.DWORD),
        ("FlagsEx", wintypes.DWORD),
    ]


class BROWSEINFOW(ctypes.Structure):
    _fields_ = [
        ("hwndOwner", wintypes.HWND),
        ("pidlRoot", ctypes.c_void_p),
        ("pszDisplayName", wintypes.LPWSTR),
        ("lpszTitle", wintypes.LPCWSTR),
        ("ulFlags", wintypes.UINT),
        ("lpfn", ctypes.c_void_p),
        ("lParam", wintypes.LPARAM),
        ("iImage", ctypes.c_int),
    ]


def _run_dialog_in_sta(fn) -> Any:
    import pythoncom
    from app.com.connect import OfficeError

    box: list[Any] = []

    def target() -> None:
        pythoncom.CoInitializeEx(pythoncom.COINIT_APARTMENTTHREADED)
        try:
            box.append(fn())
        except Exception as exc:
            box.append(exc)
        finally:
            pythoncom.CoUninitialize()

    t = threading.Thread(target=target, name="file-dialog", daemon=True)
    t.start()
    t.join(timeout=300)
    if not box:
        raise OfficeError("文件对话框未返回结果")
    if isinstance(box[0], Exception):
        raise box[0]
    return box[0]


def _open_file_dialog(title: str, file_filter: str, owner_hwnd: int = 0, save: bool = False, default_name: str = "") -> str:
    def run() -> str:
        buf = ctypes.create_unicode_buffer(default_name, 32768)
        ofn = OPENFILENAMEW()
        ofn.lStructSize = ctypes.sizeof(OPENFILENAMEW)
        ofn.hwndOwner = wintypes.HWND(owner_hwnd) if owner_hwnd else None
        ofn.lpstrFilter = file_filter.replace("|", "\0") + "\0\0"
        ofn.nFilterIndex = 1
        ofn.lpstrFile = ctypes.cast(buf, wintypes.LPWSTR)
        ofn.nMaxFile = 32768
        ofn.lpstrTitle = title
        ofn.Flags = OFN_NOCHANGEDIR | OFN_PATHMUSTEXIST | (OFN_OVERWRITEPROMPT if save else OFN_FILEMUSTEXIST)
        comdlg32 = ctypes.windll.comdlg32
        ok = comdlg32.GetSaveFileNameW(ctypes.byref(ofn)) if save else comdlg32.GetOpenFileNameW(ctypes.byref(ofn))
        return str(buf.value) if ok else ""

    return _run_dialog_in_sta(run)


def _pick_folder_dialog(title: str, owner_hwnd: int = 0) -> str:
    def run() -> str:
        shell32 = ctypes.WinDLL("shell32", use_last_error=True)
        ole32 = ctypes.WinDLL("ole32")
        browse = shell32.SHBrowseForFolderW
        browse.argtypes = [ctypes.POINTER(BROWSEINFOW)]
        browse.restype = ctypes.c_void_p
        get_path = shell32.SHGetPathFromIDListW
        get_path.argtypes = [ctypes.c_void_p, wintypes.LPWSTR]
        get_path.restype = wintypes.BOOL
        free_pidl = ole32.CoTaskMemFree
        free_pidl.argtypes = [ctypes.c_void_p]
        free_pidl.restype = None

        display_name = ctypes.create_unicode_buffer(260)
        info = BROWSEINFOW()
        info.hwndOwner = wintypes.HWND(owner_hwnd) if owner_hwnd else None
        info.pidlRoot = None
        info.pszDisplayName = ctypes.cast(display_name, wintypes.LPWSTR)
        info.lpszTitle = title
        info.ulFlags = 0x00000001 | 0x00000010 | 0x00000040
        pidl = browse(ctypes.byref(info))
        if not pidl:
            return ""
        try:
            path_buf = ctypes.create_unicode_buffer(32768)
            pidl_ptr = ctypes.c_void_p(pidl)
            ok = get_path(pidl_ptr, ctypes.cast(path_buf, wintypes.LPWSTR))
            return str(path_buf.value) if ok else ""
        finally:
            free_pidl(ctypes.c_void_p(pidl))

    return _run_dialog_in_sta(run)


def _backup_corrupt_settings(path: Path) -> None:
    try:
        if not path.is_file() or path.stat().st_size <= 0:
            return
        stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
        backup = path.with_name(f"settings.corrupt-{stamp}.json")
        index = 1
        while backup.exists():
            backup = path.with_name(f"settings.corrupt-{stamp}-{index}.json")
            index += 1
        try:
            os.replace(path, backup)
        except OSError:
            shutil.copy2(path, backup)
    except Exception:
        pass


def load_settings() -> dict[str, Any]:
    path = settings_path()
    with _SETTINGS_LOCK:
        if path.is_file():
            try:
                data = json.loads(path.read_text(encoding="utf-8-sig"))
                if isinstance(data, dict):
                    return data
                logger.warning("读取设置失败：根节点不是对象")
            except Exception as exc:
                logger.warning("读取设置失败：%s", exc)
            _backup_corrupt_settings(path)
    return {}


def save_settings(data: dict[str, Any]) -> None:
    path = settings_path()
    tmp_path: Path | None = None
    with _SETTINGS_LOCK:
        try:
            path.parent.mkdir(parents=True, exist_ok=True)
            tmp_path = path.with_name(f"{path.name}.{os.getpid()}.{threading.get_ident()}.tmp")
            tmp_path.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
            os.replace(tmp_path, path)
        except Exception as exc:
            logger.warning("保存设置失败：%s", exc)
            if tmp_path is not None:
                try:
                    tmp_path.unlink(missing_ok=True)
                except OSError:
                    pass


def _update_settings(patch: dict[str, Any]) -> dict[str, Any]:
    with _SETTINGS_LOCK:
        data = load_settings()
        data.update(patch)
        save_settings(data)
        return data


def _ui_index_path() -> Path:
    if getattr(sys, "frozen", False) and hasattr(sys, "_MEIPASS"):
        return Path(sys._MEIPASS) / "app" / "ui" / "dist" / "index.html"
    return Path(__file__).resolve().parent / "ui" / "dist" / "index.html"


def _compute_sidebar_bounds(
    left: int,
    top: int,
    right: int,
    bottom: int,
    scale: float,
    open_flag: bool,
    base_bounds: tuple[int, int, int, int] | None,
    work_left: int = 0,
) -> tuple[int, int, int, int]:
    if open_flag:
        base_width = (base_bounds[2] - base_bounds[0]) if base_bounds else (right - left)
        anchor_right = base_bounds[2] if base_bounds else right
        delta = int(round(SIDEBAR_WIDTH * scale))
        new_width = base_width + delta
        new_left = anchor_right - new_width
        if new_left < work_left:
            new_left = work_left
        new_top = base_bounds[1] if base_bounds else top
        base_height = (base_bounds[3] - base_bounds[1]) if base_bounds else (bottom - top)
        new_bottom = new_top + base_height
        return (new_left, new_top, new_left + new_width, new_bottom)

    if base_bounds:
        base_left, base_top, base_right, base_bottom = base_bounds
        if base_left < work_left:
            shift = work_left - base_left
            return (base_left + shift, base_top, base_right + shift, base_bottom)
        return base_bounds
    base_width = int(round(COLLAPSED_OUTER_WIDTH * scale))
    new_left = max(work_left, right - base_width)
    return (new_left, top, new_left + base_width, bottom)


def _work_area_left(user32: Any, hwnd: int) -> int:
    try:
        monitor_from_window = user32.MonitorFromWindow
        monitor_from_window.argtypes = [wintypes.HWND, wintypes.DWORD]
        monitor_from_window.restype = wintypes.HANDLE
        monitor = monitor_from_window(wintypes.HWND(hwnd), _MONITOR_DEFAULTTONEAREST)
        if monitor:
            info = _MONITORINFO()
            info.cbSize = ctypes.sizeof(_MONITORINFO)
            get_monitor_info = user32.GetMonitorInfoW
            get_monitor_info.argtypes = [wintypes.HANDLE, ctypes.POINTER(_MONITORINFO)]
            get_monitor_info.restype = wintypes.BOOL
            if get_monitor_info(wintypes.HANDLE(monitor), ctypes.byref(info)):
                return int(info.rcWork.left)
    except Exception:
        pass
    try:
        rect = wintypes.RECT()
        if user32.SystemParametersInfoW(_SPI_GETWORKAREA, 0, ctypes.byref(rect), 0):
            return int(rect.left)
    except Exception:
        pass
    return 0


def _work_area_bounds(user32: Any, hwnd: int) -> tuple[int, int, int, int]:
    try:
        monitor_from_window = user32.MonitorFromWindow
        monitor_from_window.argtypes = [wintypes.HWND, wintypes.DWORD]
        monitor_from_window.restype = wintypes.HANDLE
        monitor = monitor_from_window(wintypes.HWND(hwnd), _MONITOR_DEFAULTTONEAREST)
        if monitor:
            info = _MONITORINFO()
            info.cbSize = ctypes.sizeof(_MONITORINFO)
            get_monitor_info = user32.GetMonitorInfoW
            get_monitor_info.argtypes = [wintypes.HANDLE, ctypes.POINTER(_MONITORINFO)]
            get_monitor_info.restype = wintypes.BOOL
            if get_monitor_info(wintypes.HANDLE(monitor), ctypes.byref(info)):
                rc = info.rcWork
                return (int(rc.left), int(rc.top), int(rc.right), int(rc.bottom))
    except Exception:
        pass
    try:
        rect = wintypes.RECT()
        if user32.SystemParametersInfoW(_SPI_GETWORKAREA, 0, ctypes.byref(rect), 0):
            return (int(rect.left), int(rect.top), int(rect.right), int(rect.bottom))
    except Exception:
        pass
    return (0, 0, 0, 0)


def _resolve_startup_window_position(
    x: Any,
    y: Any,
    width: int,
    height: int,
    scale: float,
    work_area: tuple[int, int, int, int] | None,
) -> tuple[int, int] | None:
    """校验启动时从 settings 读出的窗口逻辑坐标。

    work_area 应传入候选点 (x, y) 最近显示器的工作区物理像素矩形
    (left, top, right, bottom)；None 表示无法获取屏幕信息（非 Windows 或查询失败）。
    规则：
    - x/y 必须是非 bool 整数且均 >= -10000，否则返回 None（由系统默认放置）；
    - work_area 为 None 时直接返回 (x, y)；
    - 将 work_area 按 scale 换算为逻辑矩形后，若窗口与工作区在宽高方向的重叠
      均 >= 120 逻辑像素，原样返回 (x, y)；否则（完全离屏或露出过少）返回 None，
      交给系统默认居中/默认位置创建窗口，不做夹紧。
    """
    if isinstance(x, bool) or isinstance(y, bool):
        return None
    if not isinstance(x, int) or not isinstance(y, int):
        return None
    if x < _MINIMIZED_COORD_THRESHOLD or y < _MINIMIZED_COORD_THRESHOLD:
        return None
    if work_area is None:
        return (x, y)
    try:
        left, top, right, bottom = work_area
        s = float(scale)
        if s <= 0:
            s = 1.0
        wl = round(left / s)
        wt = round(top / s)
        wr = round(right / s)
        wb = round(bottom / s)
        if wr <= wl or wb <= wt:
            return (x, y)
        overlap_w = min(x + width, wr) - max(x, wl)
        overlap_h = min(y + height, wb) - max(y, wt)
        if overlap_w >= 120 and overlap_h >= 120:
            return (x, y)
        return None
    except Exception:
        return (x, y)


def _startup_work_area_and_scale(
    x: Any = None,
    y: Any = None,
) -> tuple[tuple[int, int, int, int] | None, float]:
    """获取候选坐标最近显示器的工作区物理矩形与 DPI 缩放倍数。

    非 Windows 或任何异常返回 (None, 1.0)。
    """
    if os.name != "nt":
        return (None, 1.0)
    try:
        import ctypes.wintypes

        user32 = ctypes.windll.user32
    except Exception:
        return (None, 1.0)
    monitor: Any = None
    try:
        if (
            isinstance(x, int)
            and not isinstance(x, bool)
            and isinstance(y, int)
            and not isinstance(y, bool)
        ):
            class _POINT(ctypes.Structure):
                _fields_ = [("x", wintypes.LONG), ("y", wintypes.LONG)]

            monitor_from_point = user32.MonitorFromPoint
            monitor_from_point.argtypes = [_POINT, wintypes.DWORD]
            monitor_from_point.restype = wintypes.HANDLE
            monitor = monitor_from_point(_POINT(int(x), int(y)), _MONITOR_DEFAULTTONEAREST)
    except Exception:
        monitor = None
    work_area: tuple[int, int, int, int] | None = None
    try:
        if monitor:
            info = _MONITORINFO()
            info.cbSize = ctypes.sizeof(_MONITORINFO)
            get_monitor_info = user32.GetMonitorInfoW
            get_monitor_info.argtypes = [wintypes.HANDLE, ctypes.POINTER(_MONITORINFO)]
            get_monitor_info.restype = wintypes.BOOL
            if get_monitor_info(wintypes.HANDLE(monitor), ctypes.byref(info)):
                rc = info.rcWork
                work_area = (int(rc.left), int(rc.top), int(rc.right), int(rc.bottom))
    except Exception:
        work_area = None
    if work_area is None:
        try:
            rect = wintypes.RECT()
            if user32.SystemParametersInfoW(_SPI_GETWORKAREA, 0, ctypes.byref(rect), 0):
                work_area = (int(rect.left), int(rect.top), int(rect.right), int(rect.bottom))
        except Exception:
            work_area = None
    if work_area is None:
        return (None, 1.0)
    scale = 1.0
    try:
        if monitor:
            shcore = ctypes.windll.shcore
            dpi_x = wintypes.UINT()
            dpi_y = wintypes.UINT()
            get_dpi = shcore.GetDpiForMonitor
            get_dpi.argtypes = [
                wintypes.HANDLE,
                wintypes.UINT,
                ctypes.POINTER(wintypes.UINT),
                ctypes.POINTER(wintypes.UINT),
            ]
            get_dpi.restype = ctypes.c_long
            if (
                get_dpi(wintypes.HANDLE(monitor), 0, ctypes.byref(dpi_x), ctypes.byref(dpi_y)) == 0
                and dpi_x.value > 0
            ):
                scale = dpi_x.value / 96.0
    except Exception:
        scale = 1.0
    return (work_area, scale)


def _startup_window_height(settings: Any) -> int:
    raw = settings.get("window_height") if isinstance(settings, dict) else None
    height = 760
    if raw is not None and not isinstance(raw, bool):
        try:
            candidate = int(raw)
        except (TypeError, ValueError):
            candidate = 0
        if candidate:
            height = candidate
    return max(520, min(height, 1400))


def _compute_workspace_bounds(
    left: int,
    top: int,
    right: int,
    bottom: int,
    scale: float,
    work_left: int = 0,
    work_right: int = 0,
) -> tuple[int, int, int, int]:
    desired_width = int(round(WORKSPACE_OUTER_WIDTH * scale))
    min_width = int(round(WORKSPACE_MIN_WIDTH * scale))
    width = desired_width
    if work_right > work_left:
        available = max(1, (work_right - work_left) - _WORKSPACE_GAP)
        width = min(width, available)
        if available >= min_width:
            width = max(width, min_width)
    width = max(1, int(width))
    new_left = right - width
    left_limit = work_left + _WORKSPACE_MARGIN
    if new_left < left_limit:
        new_left = left_limit
    return (new_left, top, new_left + width, bottom)


def _compute_workspace_restore_bounds(
    pre_bounds: tuple[int, int, int, int],
    scale: float,
    sidebar_open: bool,
    work_left: int = 0,
) -> tuple[int, int, int, int]:
    base_width = (COLLAPSED_OUTER_WIDTH + (SIDEBAR_WIDTH if sidebar_open else 0)) * scale
    width = int(round(base_width))
    right = pre_bounds[2]
    new_left = right - width
    if new_left < work_left:
        new_left = work_left
    return (new_left, pre_bounds[1], new_left + width, pre_bounds[3])


def _app_icon_path() -> Path:
    if getattr(sys, "frozen", False) and hasattr(sys, "_MEIPASS"):
        return Path(sys._MEIPASS) / "scripts" / "app.ico"
    return Path(__file__).resolve().parent.parent / "scripts" / "app.ico"


def _is_window_minimized(window: Any, api: Any = None) -> bool:
    try:
        minimized = getattr(window, "minimized", False)
        if minimized is True:
            return True
        if callable(minimized):
            try:
                if bool(minimized()):
                    return True
            except Exception:
                pass
    except Exception:
        pass
    if os.name != "nt":
        return False
    try:
        hwnd = 0
        if api is not None:
            try:
                hwnd = int(api._owner_hwnd())
            except Exception:
                hwnd = 0
        if not hwnd:
            native = getattr(window, "native", None)
            handle = getattr(native, "Handle", None)
            if handle is not None:
                try:
                    hwnd = int(handle)
                except Exception:
                    try:
                        hwnd = int(handle.ToInt32())
                    except Exception:
                        hwnd = 0
        if not hwnd:
            return False
        import ctypes.wintypes

        return bool(ctypes.windll.user32.IsIconic(ctypes.wintypes.HWND(hwnd)))
    except Exception:
        return False


def _is_offscreen_minimized_coord(value: Any) -> bool:
    if isinstance(value, bool) or value is None:
        return False
    try:
        return int(value) < _MINIMIZED_COORD_THRESHOLD
    except (TypeError, ValueError):
        return False


def _persist_window_state(window: Any, api: Any = None) -> None:
    patch: dict[str, Any] = {
        "window_width": COLLAPSED_OUTER_WIDTH,
        "on_top": bool(window.on_top),
    }
    if not _is_window_minimized(window, api):
        window_x = int(window.x)
        if api is not None and bool(getattr(api, "_workspace_expanded", False)):
            base_x = getattr(api, "_workspace_base_logical_x", None)
            if base_x is not None:
                window_x = int(base_x)
            else:
                try:
                    window_x = int(window.x) + int(window.width) - COLLAPSED_OUTER_WIDTH
                except Exception:
                    pass
        elif api is not None and bool(getattr(api, "_sidebar_open", False)):
            collapsed_x = getattr(api, "_collapsed_logical_x", None)
            if collapsed_x is not None:
                window_x = int(collapsed_x)
        window_y = int(window.y)
        try:
            window_height = int(window.height)
        except Exception:
            window_height = 0
        if not _is_offscreen_minimized_coord(window_x):
            patch["window_x"] = window_x
        if not _is_offscreen_minimized_coord(window_y):
            patch["window_y"] = window_y
        if 0 < window_height < 10000:
            patch["window_height"] = window_height
    _update_settings(patch)


class Api:
    def __init__(self) -> None:
        self._window: Any = None
        self._action_lock = threading.Lock()
        self._batch_lock = threading.Lock()
        self._batches: dict[str, dict[str, Any]] = {}
        self._active_write_batch: str | None = None
        self._sidebar_open = False
        self._collapsed_bounds: tuple[int, int, int, int] | None = None
        self._collapsed_logical_x: int | None = None
        self._workspace_expanded = False
        self._pre_workspace_bounds: tuple[int, int, int, int] | None = None
        self._workspace_base_logical_x: int | None = None
        self._window_op_lock = threading.Lock()
        self._fallback_base_x: int | None = None
        self._fallback_base_width: int | None = None

    def bind_window(self, window: Any) -> None:
        self._window = window

    def _owner_hwnd(self) -> int:
        try:
            return int(self._window.native.Handle.ToInt32())
        except Exception:
            return 0

    def _handle_error(self, exc: Exception, context: str) -> dict[str, Any]:
        from app.com.connect import OfficeError
        from app.rules.extract import TemplateExtractError
        from app.rules.spec import PresetError
        from app.update.client import UpdateError

        if isinstance(exc, (OfficeError, PresetError, TemplateExtractError, UpdateError, ValueError)):
            msg = str(exc)
            logger.warning("%s: %s", context, msg)
        else:
            msg = f"{context}失败：{exc}"
            logger.exception("%s 未预期异常", context)
        return {"ok": False, "error": msg}

    def get_bootstrap(self) -> dict[str, Any]:
        try:
            from app.engine.plan import ALIGN_LABELS, FIELD_LABELS, SCOPE_LABELS
            from app.rules.spec import ROLE_LABELS, ROLES, list_presets

            settings = load_settings()
            try:
                docs = list_open_docs_safe()
            except Exception:
                docs = []
            return {
                "ok": True,
                "version": __version__,
                "presets": list_presets(),
                "docs": docs,
                "settings": settings,
                "roles": [{"value": r, "label": ROLE_LABELS[r]} for r in ROLES],
                "scope_labels": SCOPE_LABELS,
                "field_labels": FIELD_LABELS,
                "align_labels": ALIGN_LABELS,
            }
        except Exception as exc:
            return self._handle_error(exc, "初始化")

    def list_documents(self) -> dict[str, Any]:
        try:
            from app.com.connect import com_apartment, list_open_docs

            with com_apartment():
                docs = list_open_docs()
            return {"ok": True, "docs": docs}
        except Exception as exc:
            return self._handle_error(exc, "扫描已打开文档")

    def get_plan(
        self,
        doc_key: str,
        preset_id: str,
        scope: str = "all",
        overrides: dict[str, str] | None = None,
    ) -> dict[str, Any]:
        try:
            from app.com.connect import attach, com_apartment
            from app.com.plan import compute_plan
            from app.rules.spec import load_preset

            preset = load_preset(preset_id)
            with self._action_lock, com_apartment():
                app, doc = attach(doc_key)
                plan = compute_plan(doc, preset, scope=scope, overrides=overrides or {}, app=app)
                app = None
                doc = None
            return {"ok": True, "plan": plan, "preset_name": preset.get("name", preset_id)}
        except Exception as exc:
            return self._handle_error(exc, "生成将改清单")

    def run_check(
        self,
        doc_key: str,
        preset_id: str,
        scope: str = "all",
        overrides: dict[str, str] | None = None,
    ) -> dict[str, Any]:
        try:
            from app.com.connect import attach, com_apartment, kind as office_kind
            from app.engine.check import check_document
            from app.rules.spec import load_preset

            preset = load_preset(preset_id)
            with self._action_lock, com_apartment():
                app, doc = attach(doc_key)
                report = check_document(
                    doc,
                    preset,
                    scope=scope,
                    overrides=overrides or {},
                    doc_name=str(doc.Name or ""),
                    kind=office_kind(app),
                    app=app,
                )
                app = None
                doc = None
            report.pop("plan", None)
            return {"ok": True, "report": report}
        except Exception as exc:
            return self._handle_error(exc, "检查文档")

    def apply_format(
        self,
        doc_key: str,
        preset_id: str,
        scope: str = "all",
        overrides: dict[str, str] | None = None,
        plan_result: dict[str, Any] | None = None,
        doc_name: str = "文档",
    ) -> dict[str, Any]:
        try:
            from app.engine.apply_live import apply_to_open_doc
            from app.rules.spec import load_preset

            preset = load_preset(preset_id)
            result = apply_to_open_doc(
                doc_key,
                preset,
                scope=scope,
                overrides=overrides or {},
                plan_result=plan_result,
                doc_name=doc_name or "文档",
            )
            return {"ok": True, "result": result}
        except Exception as exc:
            return self._handle_error(exc, "应用格式")

    def export_report_dialog(self, report: dict[str, Any]) -> dict[str, Any]:
        try:
            from app.engine.check import export_report_json

            default_name = f"检查报告_{report.get('doc_name') or '文档'}.json"
            default_name = "".join("_" if c in '\\/:*?"<>|' else c for c in default_name)
            path = _open_file_dialog(
                "导出检查报告",
                "JSON 文件 (*.json)|*.json|所有文件 (*.*)|*.*",
                owner_hwnd=self._owner_hwnd(),
                save=True,
                default_name=default_name,
            )
            if not path:
                return {"ok": True, "cancelled": True}
            target = export_report_json(report, path)
            return {"ok": True, "path": str(target)}
        except Exception as exc:
            return self._handle_error(exc, "导出报告")

    def pick_template(self) -> dict[str, Any]:
        try:
            path = _open_file_dialog(
                "选择 .docx 模板",
                "Word 文档 (*.docx)|*.docx",
                owner_hwnd=self._owner_hwnd(),
            )
            return {"ok": True, "path": path}
        except Exception as exc:
            return self._handle_error(exc, "选择模板文件")

    def pick_folder(self) -> dict[str, Any]:
        try:
            path = _pick_folder_dialog("选择要批量处理的文件夹", self._owner_hwnd())
            return {"ok": True, "path": path}
        except Exception as exc:
            return self._handle_error(exc, "选择文件夹")

    def start_batch(
        self,
        folder: str,
        preset_id: str,
        mode: str = "apply",
        scope: str = "all",
    ) -> dict[str, Any]:
        try:
            from app.engine.plan import SCOPES
            from app.rules.spec import load_preset

            if not isinstance(folder, str) or not folder.strip():
                raise ValueError("请先选择源文件夹")
            if mode not in ("apply", "check"):
                raise ValueError(f"不支持的批处理模式: {mode}")
            if scope not in SCOPES:
                raise ValueError(f"不支持的范围: {scope}")
            src = Path(folder).expanduser().resolve()
            if not src.is_dir():
                raise ValueError(f"源文件夹不存在：{src}")
            preset = load_preset(preset_id)
            batch_id = uuid.uuid4().hex
            cancel_event = threading.Event()
            out_dir = src / "_格式化"
            record: dict[str, Any] = {
                "batch_id": batch_id,
                "status": "running",
                "mode": mode,
                "scope": scope,
                "preset_id": preset_id,
                "preset_name": str(preset.get("name") or preset_id),
                "source_dir": str(src),
                "out_dir": str(out_dir),
                "processed": 0,
                "total": 0,
                "current_file": "",
                "success": 0,
                "skipped": 0,
                "failed": 0,
                "cancelled": 0,
                "cancel_requested": False,
                "report_path": "",
                "result": None,
                "error": "",
            }
            with self._batch_lock:
                if mode == "apply" and self._active_write_batch:
                    active = self._batches.get(self._active_write_batch)
                    if active and active.get("status") == "running":
                        return {"ok": False, "error": "已有写批处理正在运行，请等待完成或先取消"}
                    self._active_write_batch = None
                self._batches[batch_id] = {**record, "_cancel_event": cancel_event}
                if mode == "apply":
                    self._active_write_batch = batch_id

            thread = threading.Thread(
                target=self._run_batch,
                args=(batch_id, src, preset, mode, scope, cancel_event),
                name=f"batch-{batch_id[:8]}",
                daemon=True,
            )
            thread.start()
            return {
                "ok": True,
                "batch_id": batch_id,
                "status": "running",
                "source_dir": str(src),
                "out_dir": str(out_dir),
            }
        except Exception as exc:
            return self._handle_error(exc, "启动批量处理")

    def _run_batch(
        self,
        batch_id: str,
        src: Path,
        preset: dict[str, Any],
        mode: str,
        scope: str,
        cancel_event: threading.Event,
    ) -> None:
        from app.com.connect import OfficeError
        from app.engine.apply_file import process_batch
        from app.rules.spec import PresetError

        def progress_cb(payload: dict[str, Any]) -> None:
            with self._batch_lock:
                record = self._batches.get(batch_id)
                if record is None:
                    return
                record["processed"] = int(payload.get("processed", record["processed"]))
                record["total"] = int(payload.get("total", record["total"]))
                record["current_file"] = str(payload.get("current_file") or "")
                record["success"] = int(payload.get("success", record["success"]))
                record["skipped"] = int(payload.get("skipped", record["skipped"]))
                record["failed"] = int(payload.get("failed", record["failed"]))
                record["cancelled"] = int(payload.get("cancelled", record["cancelled"]))

        try:
            result = process_batch(
                src,
                preset,
                mode=mode,
                scope=scope,
                open_paths=None,
                cancel_event=cancel_event,
                progress_cb=progress_cb,
            )
            with self._batch_lock:
                record = self._batches.get(batch_id)
                if record is not None:
                    record["status"] = str(result.get("status") or "done")
                    record["processed"] = int(result.get("processed", 0))
                    record["total"] = int(result.get("total", 0))
                    record["success"] = int(result.get("success", 0))
                    record["skipped"] = int(result.get("skipped", 0))
                    record["failed"] = int(result.get("failed", 0))
                    record["cancelled"] = int(result.get("cancelled", 0))
                    record["report_path"] = str(result.get("report_path") or "")
                    record["result"] = result
                    record["current_file"] = ""
        except Exception as exc:
            if isinstance(exc, (OfficeError, PresetError, ValueError)):
                message = str(exc)
                logger.warning("批量处理失败: %s", message)
            else:
                message = f"批处理失败：{exc}"
                logger.exception("批量处理发生未预期异常")
            with self._batch_lock:
                record = self._batches.get(batch_id)
                if record is not None:
                    record["status"] = "error"
                    record["error"] = message
                    record["current_file"] = ""
        finally:
            with self._batch_lock:
                record = self._batches.get(batch_id)
                if record is not None:
                    record["_cancel_event"] = None
                if self._active_write_batch == batch_id:
                    self._active_write_batch = None

    def _public_batch(self, record: dict[str, Any]) -> dict[str, Any]:
        keys = (
            "batch_id",
            "status",
            "mode",
            "scope",
            "preset_id",
            "preset_name",
            "source_dir",
            "out_dir",
            "processed",
            "total",
            "current_file",
            "success",
            "skipped",
            "failed",
            "cancelled",
            "cancel_requested",
            "report_path",
            "result",
            "error",
        )
        return {key: record.get(key) for key in keys}

    def get_batch_status(self, batch_id: str) -> dict[str, Any]:
        try:
            with self._batch_lock:
                record = self._batches.get(batch_id)
                if record is None:
                    raise ValueError("找不到批处理任务")
                data = self._public_batch(record)
            return {"ok": True, **data}
        except Exception as exc:
            return self._handle_error(exc, "查询批处理状态")

    def cancel_batch(self, batch_id: str) -> dict[str, Any]:
        try:
            with self._batch_lock:
                record = self._batches.get(batch_id)
                if record is None:
                    raise ValueError("找不到批处理任务")
                if record.get("status") != "running":
                    return {"ok": True, "cancelled": False, "status": record.get("status")}
                record["cancel_requested"] = True
                cancel_event = record.get("_cancel_event")
                if cancel_event is not None:
                    cancel_event.set()
            return {"ok": True, "cancelled": True, "status": "running"}
        except Exception as exc:
            return self._handle_error(exc, "取消批处理")

    def extract_template(self, path: str, base_preset_id: str | None = None) -> dict[str, Any]:
        try:
            from app.rules.extract import extract_template
            from app.rules.spec import load_preset

            base = load_preset(base_preset_id) if base_preset_id else None
            data = extract_template(path, base_preset=base)
            return {"ok": True, "extraction": data}
        except Exception as exc:
            return self._handle_error(exc, "提取模板规则")

    def rebase_extraction(self, extraction: dict[str, Any], base_preset_id: str) -> dict[str, Any]:
        try:
            from app.rules.extract import rebase_extraction

            data = rebase_extraction(extraction, base_preset_id)
            return {"ok": True, "extraction": data}
        except Exception as exc:
            return self._handle_error(exc, "切换基础预设")

    def preview_mapping(
        self,
        extraction: dict[str, Any],
        mapping: dict[str, str],
        name: str,
    ) -> dict[str, Any]:
        try:
            from app.rules.extract import apply_mapping

            draft = apply_mapping(extraction, mapping or {}, name=name)
            return {"ok": True, "preset": draft}
        except Exception as exc:
            return self._handle_error(exc, "生成预设草稿")

    def save_custom_preset(
        self,
        extraction: dict[str, Any],
        mapping: dict[str, str],
        name: str,
    ) -> dict[str, Any]:
        try:
            from app.rules.extract import apply_mapping
            from app.rules.spec import list_presets, save_custom_preset

            draft = apply_mapping(extraction, mapping or {}, name=name)
            saved = save_custom_preset(draft)
            return {"ok": True, "saved": saved, "presets": list_presets()}
        except Exception as exc:
            return self._handle_error(exc, "保存自定义预设")

    def save_imported_preset(
        self,
        draft: dict[str, Any],
        source_meta: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        try:
            from app.rules.spec import list_presets, save_imported_preset

            saved = save_imported_preset(draft, source_meta=source_meta)
            item = {
                "id": saved["id"],
                "name": saved["name"],
                "builtin": False,
                "path": saved.get("path"),
            }
            return {"ok": True, "saved": item, "presets": list_presets()}
        except Exception as exc:
            return self._handle_error(exc, "保存导入预设")

    def get_preset_detail(self, preset_id: str) -> dict[str, Any]:
        try:
            from app.rules.spec import get_preset_detail

            detail = get_preset_detail(preset_id)
            return {
                "ok": True,
                "preset": detail["preset"],
                "path": detail["path"],
                "builtin": bool(detail["builtin"]),
            }
        except Exception as exc:
            return self._handle_error(exc, "读取预设详情")

    def update_custom_preset(self, preset_id: str, draft: dict[str, Any]) -> dict[str, Any]:
        try:
            from app.rules.spec import update_custom_preset

            result = update_custom_preset(preset_id, draft)
            return {
                "ok": True,
                "preset": result["preset"],
                "presets": result["presets"],
                "path": result.get("path"),
            }
        except Exception as exc:
            return self._handle_error(exc, "更新自定义预设")

    def import_preset_file(self) -> dict[str, Any]:
        try:
            from app.rules.spec import import_preset_from_file

            path = _open_file_dialog(
                "导入预设 YAML",
                "YAML 文件 (*.yaml;*.yml)|*.yaml;*.yml|所有文件 (*.*)|*.*",
                owner_hwnd=self._owner_hwnd(),
            )
            if not path:
                return {"ok": True, "cancelled": True}
            result = import_preset_from_file(path)
            return {
                "ok": True,
                "saved": result["saved"],
                "presets": result["presets"],
            }
        except Exception as exc:
            return self._handle_error(exc, "导入预设 YAML")

    def export_custom_preset(self, preset_id: str) -> dict[str, Any]:
        try:
            import re as _re

            import yaml

            from app.rules.spec import get_preset_detail

            detail = get_preset_detail(preset_id)
            preset = detail["preset"]
            name = str(preset.get("name") or preset_id)
            safe_name = _re.sub(r'[\\/:*?"<>|]', "_", name).strip().strip(".") or preset_id
            path = _open_file_dialog(
                "导出预设 YAML",
                "YAML 文件 (*.yaml;*.yml)|*.yaml;*.yml|所有文件 (*.*)|*.*",
                owner_hwnd=self._owner_hwnd(),
                save=True,
                default_name=f"{safe_name}.yaml",
            )
            if not path:
                return {"ok": True, "cancelled": True}
            target = Path(path)
            if target.suffix.lower() not in (".yaml", ".yml"):
                target = target.with_name(target.name + ".yaml")
            text = yaml.safe_dump(preset, allow_unicode=True, sort_keys=False, default_flow_style=False)
            target.write_text(text, encoding="utf-8")
            return {"ok": True, "path": str(target)}
        except Exception as exc:
            return self._handle_error(exc, "导出预设 YAML")

    def _logical_window_x(self) -> int | None:
        try:
            return int(self._window.x)
        except Exception:
            return None

    def _window_scale(self, user32: Any, hwnd: int) -> float:
        dpi = 0
        try:
            get_dpi = user32.GetDpiForWindow
            get_dpi.argtypes = [wintypes.HWND]
            get_dpi.restype = wintypes.UINT
            dpi = int(get_dpi(wintypes.HWND(hwnd)))
        except Exception:
            dpi = 0
        if dpi <= 0:
            try:
                dpi = int(round(float(getattr(self._window.native, "_scale", 1.0)) * 96))
            except Exception:
                dpi = 96
        if dpi <= 0:
            dpi = 96
        return dpi / 96.0

    def _apply_sidebar_win32(self, hwnd: int, open_flag: bool) -> None:
        from app.com.connect import OfficeError

        user32 = ctypes.windll.user32
        rect = wintypes.RECT()
        try:
            get_rect = user32.GetWindowRect
            get_rect.argtypes = [wintypes.HWND, ctypes.POINTER(wintypes.RECT)]
            get_rect.restype = wintypes.BOOL
            rect_ok = get_rect(wintypes.HWND(hwnd), ctypes.byref(rect))
        except Exception as exc:
            raise OfficeError(f"读取窗口位置失败：{exc}") from exc
        if not rect_ok:
            raise OfficeError("读取窗口位置失败")
        current = (int(rect.left), int(rect.top), int(rect.right), int(rect.bottom))
        scale = self._window_scale(user32, hwnd)
        work_left = _work_area_left(user32, hwnd)
        if open_flag and not self._sidebar_open:
            self._collapsed_bounds = current
            self._collapsed_logical_x = self._logical_window_x()
        target = _compute_sidebar_bounds(
            current[0],
            current[1],
            current[2],
            current[3],
            scale,
            open_flag,
            self._collapsed_bounds,
            work_left,
        )
        try:
            set_pos = user32.SetWindowPos
            set_pos.argtypes = [
                wintypes.HWND,
                wintypes.HWND,
                ctypes.c_int,
                ctypes.c_int,
                ctypes.c_int,
                ctypes.c_int,
                wintypes.UINT,
            ]
            set_pos.restype = wintypes.BOOL
            moved = set_pos(
                wintypes.HWND(hwnd),
                None,
                int(target[0]),
                int(target[1]),
                int(target[2] - target[0]),
                int(target[3] - target[1]),
                _SWP_NOZORDER | _SWP_NOACTIVATE,
            )
        except Exception as exc:
            raise OfficeError(f"调整窗口大小失败：{exc}") from exc
        if not moved:
            raise OfficeError("调整窗口大小失败")
        self._sidebar_open = open_flag
        if not open_flag:
            self._collapsed_bounds = None
            self._collapsed_logical_x = None

    def _apply_sidebar_fallback(self, window: Any, open_flag: bool) -> None:
        width = int(window.width)
        height = int(window.height)
        x = int(window.x)
        y = int(window.y)
        if open_flag:
            if self._sidebar_open and self._fallback_base_x is not None:
                base_x = self._fallback_base_x
                base_width = int(self._fallback_base_width or COLLAPSED_OUTER_WIDTH)
            else:
                base_x = x
                base_width = width
            target_width = base_width + SIDEBAR_WIDTH
            target_x = base_x - SIDEBAR_WIDTH
            window.resize(target_width, height)
            window.move(target_x, y)
            self._fallback_base_x = base_x
            self._fallback_base_width = base_width
            self._collapsed_logical_x = base_x
            self._sidebar_open = True
        else:
            if self._fallback_base_x is not None:
                base_x = self._fallback_base_x
                base_width = int(self._fallback_base_width or COLLAPSED_OUTER_WIDTH)
            else:
                base_width = COLLAPSED_OUTER_WIDTH
                base_x = x + width - base_width
            window.resize(base_width, height)
            window.move(base_x, y)
            self._sidebar_open = False
            self._collapsed_bounds = None
            self._collapsed_logical_x = None
            self._fallback_base_x = None
            self._fallback_base_width = None

    def _set_window_bounds_win32(self, hwnd: int, target: tuple[int, int, int, int]) -> None:
        from app.com.connect import OfficeError

        user32 = ctypes.windll.user32
        try:
            set_pos = user32.SetWindowPos
            set_pos.argtypes = [
                wintypes.HWND,
                wintypes.HWND,
                ctypes.c_int,
                ctypes.c_int,
                ctypes.c_int,
                ctypes.c_int,
                wintypes.UINT,
            ]
            set_pos.restype = wintypes.BOOL
            moved = set_pos(
                wintypes.HWND(hwnd),
                None,
                int(target[0]),
                int(target[1]),
                int(target[2] - target[0]),
                int(target[3] - target[1]),
                _SWP_NOZORDER | _SWP_NOACTIVATE,
            )
        except Exception as exc:
            raise OfficeError(f"调整窗口大小失败：{exc}") from exc
        if not moved:
            raise OfficeError("调整窗口大小失败")

    def _apply_workspace_win32(self, hwnd: int, expand: bool) -> None:
        from app.com.connect import OfficeError

        user32 = ctypes.windll.user32
        rect = wintypes.RECT()
        try:
            get_rect = user32.GetWindowRect
            get_rect.argtypes = [wintypes.HWND, ctypes.POINTER(wintypes.RECT)]
            get_rect.restype = wintypes.BOOL
            rect_ok = get_rect(wintypes.HWND(hwnd), ctypes.byref(rect))
        except Exception as exc:
            raise OfficeError(f"读取窗口位置失败：{exc}") from exc
        if not rect_ok:
            raise OfficeError("读取窗口位置失败")
        current = (int(rect.left), int(rect.top), int(rect.right), int(rect.bottom))
        scale = self._window_scale(user32, hwnd)
        work = _work_area_bounds(user32, hwnd)
        if expand:
            self._pre_workspace_bounds = current
            if self._sidebar_open and self._collapsed_logical_x is not None:
                base_x = int(self._collapsed_logical_x)
            else:
                base_x = int(round(current[2] / scale)) - COLLAPSED_OUTER_WIDTH
            self._workspace_base_logical_x = base_x
            target = _compute_workspace_bounds(
                current[0],
                current[1],
                current[2],
                current[3],
                scale,
                work[0],
                work[2],
            )
        else:
            pre = self._pre_workspace_bounds or current
            target = _compute_workspace_restore_bounds(
                pre,
                scale,
                self._sidebar_open,
                work[0],
            )
        self._set_window_bounds_win32(hwnd, target)

    def _apply_workspace_fallback(self, window: Any, expand: bool) -> None:
        x = int(window.x)
        y = int(window.y)
        width = int(window.width)
        height = int(window.height)
        if expand:
            pre = (x, y, x + width, y + height)
            self._pre_workspace_bounds = pre
            if self._sidebar_open and self._collapsed_logical_x is not None:
                base_x = int(self._collapsed_logical_x)
            elif self._sidebar_open:
                base_x = (x + width) - COLLAPSED_OUTER_WIDTH
            else:
                base_x = x
            self._workspace_base_logical_x = base_x
            target = _compute_workspace_bounds(x, y, x + width, y + height, 1.0)
            window.resize(target[2] - target[0], target[3] - target[1])
            window.move(target[0], target[1])
        else:
            pre = self._pre_workspace_bounds or (x, y, x + width, y + height)
            target = _compute_workspace_restore_bounds(pre, 1.0, self._sidebar_open)
            window.resize(target[2] - target[0], target[3] - target[1])
            window.move(target[0], target[1])

    def _finish_workspace_restore(self) -> None:
        self._sidebar_open = bool(self._sidebar_open)
        if self._sidebar_open:
            if self._workspace_base_logical_x is not None:
                self._collapsed_logical_x = int(self._workspace_base_logical_x)
            self._fallback_base_x = self._collapsed_logical_x
            self._fallback_base_width = COLLAPSED_OUTER_WIDTH
        else:
            self._collapsed_logical_x = None
            self._fallback_base_x = None
            self._fallback_base_width = None
        self._collapsed_bounds = None
        self._pre_workspace_bounds = None
        self._workspace_base_logical_x = None

    def set_workspace_expanded(self, expanded: bool) -> dict[str, Any]:
        try:
            expanded = bool(expanded)
            with self._window_op_lock:
                if expanded == self._workspace_expanded:
                    return {"ok": True, "workspace_expanded": self._workspace_expanded}
                window = self._window
                if expanded:
                    if window is None:
                        self._workspace_expanded = True
                        return {"ok": True, "workspace_expanded": True}
                    hwnd = self._owner_hwnd()
                    if os.name == "nt" and hwnd:
                        self._apply_workspace_win32(hwnd, True)
                    else:
                        self._apply_workspace_fallback(window, True)
                    self._workspace_expanded = True
                else:
                    if window is not None:
                        hwnd = self._owner_hwnd()
                        if os.name == "nt" and hwnd:
                            self._apply_workspace_win32(hwnd, False)
                        else:
                            self._apply_workspace_fallback(window, False)
                    self._finish_workspace_restore()
                    self._workspace_expanded = False
                return {"ok": True, "workspace_expanded": self._workspace_expanded}
        except Exception as exc:
            return self._handle_error(exc, "调整工作区窗口")

    def set_sidebar_open(self, open_flag: bool) -> dict[str, Any]:
        try:
            open_flag = bool(open_flag)
            with self._window_op_lock:
                if self._workspace_expanded:
                    self._sidebar_open = open_flag
                    if open_flag:
                        if self._workspace_base_logical_x is not None:
                            self._collapsed_logical_x = int(self._workspace_base_logical_x)
                    else:
                        self._collapsed_logical_x = None
                        self._collapsed_bounds = None
                    return {"ok": True, "sidebar_open": self._sidebar_open}
                window = self._window
                if window is None:
                    self._sidebar_open = open_flag
                    return {"ok": True}
                hwnd = self._owner_hwnd()
                if os.name == "nt" and hwnd:
                    self._apply_sidebar_win32(hwnd, open_flag)
                else:
                    self._apply_sidebar_fallback(window, open_flag)
                return {"ok": True, "sidebar_open": self._sidebar_open}
        except Exception as exc:
            return self._handle_error(exc, "调整设置侧栏")

    def set_on_top(self, on_top: bool) -> dict[str, Any]:
        try:
            from app.com.connect import OfficeError

            on_top = bool(on_top)
            hwnd = self._owner_hwnd() if (os.name == "nt" and self._window is not None) else 0
            if hwnd:
                # pywebview 的 window.on_top 在非 UI 线程直接改 WinForms TopMost 会阻塞死锁，
                # 改用 Win32 SetWindowPos，并仅更新内部属性供退出持久化读取。
                user32 = ctypes.windll.user32
                ok = user32.SetWindowPos(
                    wintypes.HWND(hwnd),
                    wintypes.HWND(-1 if on_top else -2),
                    0,
                    0,
                    0,
                    0,
                    _SWP_NOMOVE | _SWP_NOSIZE | _SWP_NOACTIVATE,
                )
                if not ok:
                    raise OfficeError("调整窗口置顶失败")
                self._window._Window__on_top = on_top
            elif self._window is not None:
                self._window.on_top = bool(on_top)
            _update_settings({"on_top": on_top})
            return {"ok": True}
        except Exception as exc:
            return self._handle_error(exc, "切换置顶")

    def save_last_preset(self, preset_id: str) -> dict[str, Any]:
        try:
            _update_settings({"last_preset": preset_id})
            return {"ok": True}
        except Exception as exc:
            return self._handle_error(exc, "保存最近预设")

    def get_settings_overview(self) -> dict[str, Any]:
        try:
            from app.engine.backup_manager import _list_backups
            from app.paths import backups_dir, custom_presets_dir, logs_dir

            settings = load_settings()
            bdir = backups_dir()
            backup_summary = _list_backups(bdir)["summary"]
            return {
                "ok": True,
                "settings": {
                    "on_top": bool(settings.get("on_top", True)),
                    "auto_check_update": bool(settings.get("auto_check_update", True)),
                },
                "backup": {
                    "count": int(backup_summary["count"]),
                    "total_bytes": int(backup_summary["total_bytes"]),
                    "path": str(bdir),
                },
                "paths": {
                    "presets_dir": str(custom_presets_dir()),
                    "backups_dir": str(bdir),
                    "logs_dir": str(logs_dir()),
                },
                "version": __version__,
                "publisher": "LXH",
                "repo_url": "https://github.com/LXH-coding/word-format-assistant",
                "frozen": bool(getattr(sys, "frozen", False)),
            }
        except Exception as exc:
            return self._handle_error(exc, "读取设置概览")

    def set_auto_check_update(self, enabled: bool) -> dict[str, Any]:
        try:
            enabled = bool(enabled)
            _update_settings({"auto_check_update": enabled})
            from app.update.client import get_update_service

            service = get_update_service()
            if hasattr(service, "set_auto_check_enabled"):
                service.set_auto_check_enabled(enabled)
            return {"ok": True, "auto_check_update": enabled}
        except Exception as exc:
            return self._handle_error(exc, "切换自动检查更新")

    def delete_custom_preset(self, preset_id: str) -> dict[str, Any]:
        try:
            from app.rules.spec import (
                _custom_file_for_entry,
                _is_safe_preset_id,
                _resolve_entry,
                list_presets,
            )

            if not _is_safe_preset_id(preset_id):
                raise ValueError("预设标识无效")
            entry = _resolve_entry(preset_id)
            if entry is None:
                raise ValueError(f"找不到自定义预设「{preset_id}」")
            if entry.get("builtin"):
                raise ValueError(f"内置预设「{preset_id}」不能删除")
            target = _custom_file_for_entry(entry)
            target.unlink()
            return {"ok": True, "presets": list_presets()}
        except Exception as exc:
            return self._handle_error(exc, "删除自定义预设")

    def list_backups(self) -> dict[str, Any]:
        try:
            from app.engine.backup_manager import _list_backups
            from app.paths import backups_dir

            data = _list_backups(backups_dir())
            return {"ok": True, "backups": data["backups"], "summary": data["summary"]}
        except Exception as exc:
            return self._handle_error(exc, "读取备份列表")

    def delete_backups(self, ids: list[str]) -> dict[str, Any]:
        try:
            from app.engine.backup_manager import delete_backups
            from app.paths import backups_dir

            return delete_backups(backups_dir(), ids)
        except Exception as exc:
            return self._handle_error(exc, "删除备份")

    def reveal_backup(self, backup_id: str) -> dict[str, Any]:
        try:
            from app.engine.backup_manager import reveal_backup
            from app.paths import backups_dir

            return reveal_backup(backups_dir(), backup_id)
        except Exception as exc:
            return self._handle_error(exc, "在文件夹中显示备份")

    def open_backup(self, backup_id: str) -> dict[str, Any]:
        try:
            from app.engine.backup_manager import open_backup
            from app.paths import backups_dir

            return open_backup(backups_dir(), backup_id)
        except Exception as exc:
            return self._handle_error(exc, "打开备份文件")

    def reveal_source_doc(self, backup_id: str) -> dict[str, Any]:
        try:
            from app.engine.backup_manager import reveal_source_doc
            from app.paths import backups_dir

            return reveal_source_doc(backups_dir(), backup_id)
        except Exception as exc:
            return self._handle_error(exc, "定位原文档")

    def open_data_dir(self, kind: str) -> dict[str, Any]:
        try:
            from app.paths import backups_dir, custom_presets_dir, logs_dir

            mapping = {
                "presets": custom_presets_dir,
                "backups": backups_dir,
                "logs": logs_dir,
            }
            if kind not in mapping:
                raise ValueError(f"不支持的目录类型：{kind}")
            target = mapping[kind]()
            target.mkdir(parents=True, exist_ok=True)
            os.startfile(str(target))
            return {"ok": True, "path": str(target)}
        except Exception as exc:
            return self._handle_error(exc, "打开数据目录")

    def get_update_state(self) -> dict[str, Any]:
        try:
            from app.update.client import get_update_service

            return {"ok": True, "state": get_update_service().snapshot()}
        except Exception as exc:
            return self._handle_error(exc, "读取更新状态")

    def check_update(self) -> dict[str, Any]:
        try:
            from app.update.client import get_update_service

            state = get_update_service().check(force=True)
            return {"ok": True, "state": state}
        except Exception as exc:
            return self._handle_error(exc, "检查更新")

    def install_update_now(self) -> dict[str, Any]:
        if not getattr(sys, "frozen", False):
            return {"ok": False, "error": "源码运行模式不支持自替换安装，请使用打包后的 exe"}
        try:
            from app.update.client import get_update_service

            state = get_update_service().install_now()
            if self._window is not None:
                timer = threading.Timer(0.35, self._window.destroy)
                timer.daemon = True
                timer.start()
            return {"ok": True, "state": state, "closing": True}
        except Exception as exc:
            return self._handle_error(exc, "立即重启安装")

    def install_update_on_exit(self) -> dict[str, Any]:
        if not getattr(sys, "frozen", False):
            return {"ok": False, "error": "源码运行模式不支持自替换安装，请使用打包后的 exe"}
        try:
            from app.update.client import get_update_service

            state = get_update_service().install_on_exit()
            return {
                "ok": True,
                "state": state,
                "pending_on_exit": True,
                "message": "已登记退出时安装，关闭窗口后自动更新",
            }
        except Exception as exc:
            return self._handle_error(exc, "登记退出时安装")

    def dismiss_update(self) -> dict[str, Any]:
        try:
            from app.update.client import get_update_service

            return {"ok": True, "state": get_update_service().dismiss_current()}
        except Exception as exc:
            return self._handle_error(exc, "忽略更新提示")


def list_open_docs_safe() -> list[dict[str, Any]]:
    from app.com.connect import com_apartment, list_open_docs

    with com_apartment():
        return list_open_docs()


def _setup_logging() -> None:
    ensure_dirs()
    log_file = logs_dir() / "app.log"
    handler = RotatingFileHandler(str(log_file), maxBytes=2 * 1024 * 1024, backupCount=3, encoding="utf-8")
    handler.setFormatter(logging.Formatter("%(asctime)s [%(levelname)s] %(message)s"))
    root = logging.getLogger()
    root.setLevel(logging.INFO)
    root.addHandler(handler)


def _fallback_html(message: str) -> str:
    return (
        "<!doctype html><html lang='zh-CN'><meta charset='utf-8'>"
        "<body style='font-family:Microsoft YaHei,sans-serif;padding:24px;line-height:1.7'>"
        f"<h3>Word 排版助手无法启动界面</h3><p>{message}</p>"
        "<p>若提示缺少前端构建产物，请在仓库根目录执行：</p>"
        "<pre style='background:#f3f4f6;padding:12px'>cd app/ui &amp;&amp; npm.cmd install &amp;&amp; npm.cmd run build</pre>"
        "<p>若提示缺少 WebView2 运行时，请安装微软 Edge WebView2 Runtime 后重试。</p>"
        "</body></html>"
    )


def main() -> int:
    if "--apply-update" in sys.argv:
        from app.update.helper import run_apply_update

        return run_apply_update(sys.argv)

    _setup_logging()
    frozen = bool(getattr(sys, "frozen", False))
    install_dir = Path(sys.executable).parent if frozen else None
    try:
        from app.update.helper import cleanup_residuals, load_pending_install

        pending = load_pending_install()
        keep_paths = [pending["new_exe"]] if pending else []
        exe_name = Path(sys.executable).name if frozen else None
        cleanup_residuals(
            install_dir=install_dir,
            exe_name=exe_name,
            keep_paths=keep_paths,
            current_exe=Path(sys.executable) if frozen else None,
        )
    except Exception as exc:
        logger.warning("启动时清理更新残留失败：%s", exc)
    if install_dir is not None:
        try:
            from app.update.helper import sync_uninstall_registry

            sync_uninstall_registry(__version__, install_dir)
        except Exception as exc:
            logger.warning("启动时同步系统卸载信息版本失败：%s", exc)
    import webview

    settings = load_settings()
    width = COLLAPSED_OUTER_WIDTH
    height = _startup_window_height(settings)
    x = settings.get("window_x")
    y = settings.get("window_y")
    work_area, scale = _startup_work_area_and_scale(x, y)
    pos = _resolve_startup_window_position(x, y, width, height, scale, work_area)

    api = Api()
    index_path = _ui_index_path()
    kwargs: dict[str, Any] = {
        "title": "Word 排版助手",
        "js_api": api,
        "width": width,
        "height": height,
        "min_size": (360, 520),
        "on_top": bool(settings.get("on_top", True)),
        "background_color": "#F8FAFC",
        "text_select": True,
    }
    if index_path.is_file():
        kwargs["url"] = str(index_path)
    else:
        logger.error("前端构建产物不存在：%s", index_path)
        kwargs["html"] = _fallback_html(f"未找到前端构建文件：{index_path}")
    if pos is not None:
        kwargs["x"], kwargs["y"] = pos

    window = webview.create_window(**kwargs)
    api.bind_window(window)

    def on_closing() -> None:
        try:
            _persist_window_state(window, api)
        except Exception as exc:
            logger.warning("退出时保存窗口位置失败：%s", exc)
        try:
            from app.update.client import get_update_service

            service = get_update_service()
            stop_background_check = getattr(service, "stop_background_check", None)
            if callable(stop_background_check):
                stop_background_check()
        except Exception as exc:
            logger.warning("退出时停止后台更新检查失败：%s", exc)
        try:
            from app.update.helper import trigger_pending_install

            trigger_pending_install()
        except Exception as exc:
            logger.warning("退出时启动更新助手失败：%s", exc)

    window.events.closing += on_closing
    try:
        from app.update.client import get_update_service

        service = get_update_service()
        auto_check = bool(settings.get("auto_check_update", True))
        if hasattr(service, "set_auto_check_enabled"):
            service.set_auto_check_enabled(auto_check)
        service.start_background_check()
    except Exception as exc:
        logger.warning("启动后台更新检查失败：%s", exc)

    start_options: dict[str, Any] = {
        "gui": "edgechromium",
        "debug": os.environ.get("WFA_DEBUG") == "1",
    }
    icon_path = _app_icon_path()
    if icon_path.is_file():
        start_options["icon"] = str(icon_path)
    try:
        webview.start(**start_options)
    except Exception as exc:
        logger.exception("WebView2 界面启动失败")
        print(
            f"界面启动失败：{exc}\n请确认已安装 Microsoft Edge WebView2 Runtime（Windows 10/11 通常已内置）。",
            file=sys.stderr,
        )
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
