from __future__ import annotations

import ctypes
import json
import logging
import os
import sys
import threading
import uuid
from ctypes import wintypes
from logging.handlers import RotatingFileHandler
from pathlib import Path
from typing import Any

from app.paths import ensure_dirs, logs_dir, settings_path
from app.version import __version__

logger = logging.getLogger("word_format_assistant")

OFN_PATHMUSTEXIST = 0x00000800
OFN_FILEMUSTEXIST = 0x00001000
OFN_NOCHANGEDIR = 0x00000008
OFN_OVERWRITEPROMPT = 0x00000002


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


def load_settings() -> dict[str, Any]:
    path = settings_path()
    try:
        if path.is_file():
            data = json.loads(path.read_text(encoding="utf-8"))
            if isinstance(data, dict):
                return data
    except Exception as exc:
        logger.warning("读取设置失败：%s", exc)
    return {}


def save_settings(data: dict[str, Any]) -> None:
    path = settings_path()
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
    except Exception as exc:
        logger.warning("保存设置失败：%s", exc)


def _ui_index_path() -> Path:
    if getattr(sys, "frozen", False) and hasattr(sys, "_MEIPASS"):
        return Path(sys._MEIPASS) / "app" / "ui" / "dist" / "index.html"
    return Path(__file__).resolve().parent / "ui" / "dist" / "index.html"


class Api:
    def __init__(self) -> None:
        self._window: Any = None
        self._action_lock = threading.Lock()
        self._batch_lock = threading.Lock()
        self._batches: dict[str, dict[str, Any]] = {}
        self._active_write_batch: str | None = None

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
            from app.engine.plan import compute_plan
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

    def set_expanded(self, expanded: bool) -> dict[str, Any]:
        try:
            if self._window is not None:
                height = int(self._window.height)
                self._window.resize(720 if expanded else 380, height)
            return {"ok": True}
        except Exception as exc:
            return self._handle_error(exc, "调整窗口宽度")

    def set_on_top(self, on_top: bool) -> dict[str, Any]:
        try:
            if self._window is not None:
                self._window.on_top = bool(on_top)
            settings = load_settings()
            settings["on_top"] = bool(on_top)
            save_settings(settings)
            return {"ok": True}
        except Exception as exc:
            return self._handle_error(exc, "切换置顶")

    def save_last_preset(self, preset_id: str) -> dict[str, Any]:
        settings = load_settings()
        settings["last_preset"] = preset_id
        save_settings(settings)
        return {"ok": True}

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
    try:
        from app.update.helper import cleanup_residuals, load_pending_install

        pending = load_pending_install()
        keep_paths = [pending["new_exe"]] if pending else []
        frozen = bool(getattr(sys, "frozen", False))
        install_dir = Path(sys.executable).parent if frozen else None
        exe_name = Path(sys.executable).name if frozen else None
        cleanup_residuals(
            install_dir=install_dir,
            exe_name=exe_name,
            keep_paths=keep_paths,
            current_exe=Path(sys.executable) if frozen else None,
        )
    except Exception as exc:
        logger.warning("启动时清理更新残留失败：%s", exc)
    import webview

    settings = load_settings()
    width = int(settings.get("window_width") or 380)
    height = int(settings.get("window_height") or 760)
    width = max(360, min(width, 1400))
    height = max(520, min(height, 1400))
    x = settings.get("window_x")
    y = settings.get("window_y")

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
    if isinstance(x, int) and isinstance(y, int):
        kwargs["x"] = x
        kwargs["y"] = y

    window = webview.create_window(**kwargs)
    api.bind_window(window)

    def on_closing() -> None:
        try:
            data = load_settings()
            data.update(
                {
                    "window_width": int(window.width),
                    "window_height": int(window.height),
                    "window_x": int(window.x),
                    "window_y": int(window.y),
                    "on_top": bool(window.on_top),
                }
            )
            save_settings(data)
        except Exception as exc:
            logger.warning("退出时保存窗口位置失败：%s", exc)
        try:
            from app.update.helper import trigger_pending_install

            trigger_pending_install()
        except Exception as exc:
            logger.warning("退出时启动更新助手失败：%s", exc)

    window.events.closing += on_closing
    try:
        from app.update.client import get_update_service

        get_update_service().start_background_check()
    except Exception as exc:
        logger.warning("启动后台更新检查失败：%s", exc)

    try:
        webview.start(gui="edgechromium", debug=os.environ.get("WFA_DEBUG") == "1")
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
