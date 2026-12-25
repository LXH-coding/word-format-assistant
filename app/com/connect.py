from __future__ import annotations

import ctypes
import json
import os
import subprocess
import threading
import time
import winreg
from contextlib import contextmanager
from typing import Any, Callable

import pythoncom
import win32com.client.dynamic as dynamic

BUSY_HRESULTS = {-2147418111, -2147417846}
GA_ROOT = 2
GW_HWNDNEXT = 2
WORD_START_TIMEOUT_SECONDS = 30.0
WORD_START_POLL_INTERVAL_SECONDS = 0.4
_WINWORD_APP_PATHS_KEY = r"SOFTWARE\Microsoft\Windows\CurrentVersion\App Paths\Winword.exe"
_WINWORD_FALLBACK_PATHS = (
    r"C:\Program Files\Microsoft Office\Root\Office16\WINWORD.EXE",
    r"C:\Program Files (x86)\Microsoft Office\Root\Office16\WINWORD.EXE",
)

_user32 = ctypes.windll.user32 if os.name == "nt" else None
_tls = threading.local()


class OfficeError(Exception):
    pass


@contextmanager
def com_apartment():
    depth = getattr(_tls, "depth", 0)
    if depth == 0:
        pythoncom.CoInitialize()
    _tls.depth = depth + 1
    try:
        yield
    finally:
        _tls.depth = depth
        if depth == 0:
            pythoncom.CoUninitialize()


def _exc_detail(exc: BaseException) -> str:
    if isinstance(exc, pythoncom.com_error):
        if len(exc.args) > 1 and exc.args[1]:
            return str(exc.args[1]).strip()
        return f"HRESULT={exc.args[0] if exc.args else 'unknown'}"
    return str(exc) or type(exc).__name__


def is_busy_error(exc: BaseException) -> bool:
    return isinstance(exc, pythoncom.com_error) and bool(exc.args) and exc.args[0] in BUSY_HRESULTS


def retry(
    fn: Callable[[], Any],
    timeout: float = 30.0,
    interval: float = 0.2,
    action: str = "访问 Word/WPS",
) -> Any:
    deadline = time.monotonic() + timeout
    while True:
        try:
            return fn()
        except OfficeError:
            raise
        except Exception as exc:
            if is_busy_error(exc):
                if time.monotonic() >= deadline:
                    raise OfficeError(
                        f"{action}超时：Word/WPS 正忙（可能有未关闭的对话框），请先关闭对话框后重试"
                    ) from exc
                time.sleep(interval)
                continue
            raise OfficeError(f"{action}失败：{_exc_detail(exc)}") from exc


def kind(app: Any) -> str:
    try:
        path = str(app.Path or "")
    except Exception:
        path = ""
    return "wps" if "wps" in path.lower() else "word"


def root_hwnd(hwnd: int) -> int:
    if not hwnd or _user32 is None:
        return int(hwnd or 0)
    root = _user32.GetAncestor(ctypes.c_void_p(int(hwnd)), GA_ROOT)
    return int(root or hwnd)


def hwnd_pid(hwnd: int) -> int:
    if not hwnd or _user32 is None:
        return 0
    pid = ctypes.c_ulong(0)
    _user32.GetWindowThreadProcessId(ctypes.c_void_p(int(hwnd)), ctypes.byref(pid))
    return int(pid.value)


def z_order_of(hwnd: int) -> int:
    if not hwnd or _user32 is None or not _user32.IsWindowVisible(ctypes.c_void_p(hwnd)):
        return 10_000_000
    current = _user32.GetTopWindow(None)
    index = 0
    target_root = root_hwnd(hwnd)
    while current and index < 5000:
        if root_hwnd(current) == target_root:
            return index
        current = _user32.GetWindow(ctypes.c_void_p(current), GW_HWNDNEXT)
        index += 1
    return 10_000_000


def _as_dispatch(unk: Any) -> Any:
    disp = unk.QueryInterface(pythoncom.IID_IDispatch)
    return dynamic.Dispatch(disp)


def _looks_like_document(doc: Any) -> bool:
    try:
        _ = doc.Paragraphs.Count
        _ = doc.Sections.Count
        _ = doc.Application
        return True
    except Exception:
        return False


def _doc_root_hwnd(doc: Any) -> int:
    try:
        hwnd = int(doc.ActiveWindow.Hwnd)
        return root_hwnd(hwnd)
    except Exception:
        return 0


def _is_supported_document(doc: Any, full_name: str, name: str, hwnd: int) -> bool:
    if not hwnd:
        return False
    try:
        doc_type = int(doc.Type)
    except Exception:
        doc_type = 0
    if doc_type != 0:
        return False
    template_suffixes = (".dot", ".dotm", ".dotx", ".wiz")
    for value in (full_name, name):
        lowered = str(value or "").strip().lower()
        if not lowered:
            continue
        if lowered.endswith(template_suffixes):
            return False
        basename = lowered.replace("\\", "/").rsplit("/", 1)[-1]
        if basename in ("normal.dotm", "normal.dot", "normal.dotx"):
            return False
    return True


def _discover() -> list[tuple[dict[str, Any], Any, Any]]:
    found: list[tuple[dict[str, Any], Any, Any]] = []

    def collect(app: Any, doc: Any) -> None:
        try:
            if not _looks_like_document(doc):
                return
            full_name = str(retry(lambda: doc.FullName, timeout=5, action="读取文档路径") or "")
            name = str(retry(lambda: doc.Name, timeout=5, action="读取文档名") or full_name)
            if not full_name:
                full_name = name
            hwnd = _doc_root_hwnd(doc)
            if not _is_supported_document(doc, full_name, name, hwnd):
                return
            doc_path = str(retry(lambda: doc.Path, timeout=5, action="读取文档目录") or "")
            saved = bool(retry(lambda: doc.Saved, timeout=5, action="读取保存状态"))
            real_app = doc.Application
            if real_app is not None:
                app = real_app
            app_path = str(retry(lambda: app.Path, timeout=5, action="读取程序路径") or "")
        except Exception:
            return
        pid = hwnd_pid(hwnd)
        full_norm = os.path.normcase(full_name)
        for _, _, existing_doc in found:
            try:
                if existing_doc is doc:
                    return
            except Exception:
                pass
        for info0, _, _ in found:
            if os.path.normcase(info0["full_name"]) != full_norm:
                continue
            pid0 = hwnd_pid(info0["hwnd"])
            if (pid and pid0 and pid == pid0) or info0["hwnd"] == hwnd or not pid or not pid0:
                return
        info = {
            "key": "",
            "name": name,
            "full_name": full_name,
            "path": os.path.join(doc_path, name) if doc_path else "",
            "saved": saved,
            "kind": kind(app),
            "app_path": app_path,
            "hwnd": hwnd,
            "z_order": z_order_of(hwnd),
        }
        found.append((info, app, doc))

    try:
        rot = pythoncom.GetRunningObjectTable()
        ctx = pythoncom.CreateBindCtx(0)
        for moniker in rot.EnumRunning():
            try:
                display = moniker.GetDisplayName(ctx, None)
            except Exception:
                continue
            if not display or display.startswith("!"):
                continue
            try:
                unk = retry(lambda m=moniker: rot.GetObject(m), timeout=5, action="绑定 ROT 文档")
                obj = _as_dispatch(unk)
            except Exception:
                continue
            try:
                app = obj.Application
            except Exception:
                continue
            collect(app, obj)
    except Exception:
        pass

    for progid in ("KWPS.Application", "Word.Application"):
        try:
            unk = pythoncom.GetActiveObject(progid)
            app = _as_dispatch(unk)
        except Exception:
            continue
        try:
            docs = retry(lambda a=app: a.Documents, action="读取已打开文档列表")
            count = int(retry(lambda d=docs: d.Count, action="读取文档数量"))
        except Exception:
            continue
        for i in range(1, count + 1):
            try:
                doc = retry(lambda d=docs, idx=i: d(idx), action="读取文档对象")
            except Exception:
                continue
            collect(app, doc)

    found.sort(key=lambda item: (item[0]["z_order"], os.path.normcase(item[0]["full_name"])))
    name_counts: dict[str, int] = {}
    for info, _, _ in found:
        k = os.path.normcase(info["full_name"])
        name_counts[k] = name_counts.get(k, 0) + 1
    for info, _, _ in found:
        k = os.path.normcase(info["full_name"])
        parts: list[Any] = [k]
        if name_counts[k] > 1:
            parts.append(info["hwnd"])
        info["key"] = json.dumps(parts, ensure_ascii=False)
    return found


def list_open_docs() -> list[dict[str, Any]]:
    return [info for info, _, _ in _discover()]


def attach(key: str) -> tuple[Any, Any]:
    hint_hwnd: int | None = None
    try:
        parsed = json.loads(key)
        if isinstance(parsed, list) and parsed:
            target_norm = str(parsed[0])
            if len(parsed) > 1 and parsed[1]:
                hint_hwnd = int(parsed[1])
        else:
            target_norm = ""
    except Exception:
        target_norm = ""

    # WPS 修改文档或切换窗口标题时会短暂重注册 moniker，单次 ROT 扫描可能漏掉目标文档
    for attempt in range(4):
        candidates: list[tuple[dict[str, Any], Any, Any]] = []
        for info, app, doc in _discover():
            if info["key"] == key:
                return app, doc
            if target_norm and os.path.normcase(info["full_name"]) == target_norm:
                candidates.append((info, app, doc))
        if hint_hwnd:
            for info, app, doc in candidates:
                if info["hwnd"] == hint_hwnd:
                    return app, doc
        if candidates:
            return candidates[0][1], candidates[0][2]
        if attempt < 3:
            time.sleep(0.4)
    raise OfficeError("该文档已关闭或不在 Word/WPS 中打开，请刷新文档列表")


def topmost() -> dict[str, Any] | None:
    docs = list_open_docs()
    return docs[0] if docs else None


def _local_server_command(progid: str) -> str:
    clsid = None
    try:
        with winreg.OpenKey(winreg.HKEY_CLASSES_ROOT, f"{progid}\\CLSID") as key:
            clsid = str(winreg.QueryValueEx(key, "")[0])
    except OSError:
        clsid = None
    if not clsid:
        return ""
    try:
        with winreg.OpenKey(winreg.HKEY_CLASSES_ROOT, f"CLSID\\{clsid}\\LocalServer32") as key:
            return str(winreg.QueryValueEx(key, "")[0] or "")
    except OSError:
        return ""


def _clean_winword_candidate(raw: str) -> str:
    text = str(raw or "").strip()
    if not text:
        return ""
    exe_index = text.lower().find(".exe")
    if exe_index != -1:
        text = text[: exe_index + 4]
    return text.strip().strip('"').strip()


def _winword_app_path_candidates() -> list[str]:
    access_flags: list[int] = []
    for flag_name in ("KEY_WOW64_64KEY", "KEY_WOW64_32KEY"):
        flag = getattr(winreg, flag_name, 0)
        access = winreg.KEY_READ | flag
        if access not in access_flags:
            access_flags.append(access)
    if winreg.KEY_READ not in access_flags:
        access_flags.append(winreg.KEY_READ)
    candidates: list[str] = []
    seen: set[str] = set()
    for access in access_flags:
        try:
            with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, _WINWORD_APP_PATHS_KEY, 0, access) as key:
                raw_value, _ = winreg.QueryValueEx(key, "")
        except OSError:
            continue
        candidate = _clean_winword_candidate(str(raw_value or ""))
        if not candidate:
            continue
        norm = os.path.normcase(candidate)
        if norm in seen:
            continue
        seen.add(norm)
        candidates.append(candidate)
    return candidates


def find_winword_exe() -> str:
    candidates = [*_winword_app_path_candidates(), *_WINWORD_FALLBACK_PATHS]
    seen: set[str] = set()
    for raw in candidates:
        candidate = _clean_winword_candidate(raw)
        if not candidate:
            continue
        norm = os.path.normcase(candidate)
        if norm in seen:
            continue
        seen.add(norm)
        try:
            if os.path.isfile(candidate):
                return os.path.abspath(candidate)
        except OSError:
            continue
    raise OfficeError(
        "未找到 Microsoft Word 主程序 WINWORD.EXE（App Paths 与常见安装目录均未找到），无法直连启动真实 Word"
    )


def _should_start_real_word(expect_kind: str | None, progid: str | None) -> bool:
    if progid == "KWPS.Application":
        return False
    if expect_kind == "word":
        return True
    return expect_kind is None and progid in (None, "Word.Application")


def _find_word_document(target_norm: str) -> tuple[Any, Any] | None:
    for info, app, doc in _discover():
        if info.get("kind") != "word":
            continue
        if os.path.normcase(str(info.get("full_name") or "")) == target_norm:
            return app, doc
    return None


def start(path: str | None = None, expect_kind: str | None = None, progid: str | None = None) -> tuple[Any, Any]:
    if _should_start_real_word(expect_kind, progid):
        if not path:
            raise OfficeError("直连启动真实 Microsoft Word 需要指定要打开的 .docx 文档路径")
        full_path = os.path.abspath(path)
        if not os.path.isfile(full_path):
            raise OfficeError(f"要打开的文档不存在：{full_path}")
        winword = find_winword_exe()
        target_norm = os.path.normcase(full_path)
        try:
            subprocess.Popen([winword, full_path], close_fds=True)
        except OSError as exc:
            raise OfficeError(f"启动真实 Microsoft Word 失败：{exc}") from exc
        deadline = time.monotonic() + WORD_START_TIMEOUT_SECONDS
        with com_apartment():
            while True:
                try:
                    found = _find_word_document(target_norm)
                except OfficeError:
                    found = None
                if found is not None:
                    return found
                if time.monotonic() >= deadline:
                    raise OfficeError(f"启动真实 Microsoft Word 并打开文档超时：{full_path}")
                time.sleep(WORD_START_POLL_INTERVAL_SECONDS)

    if progid is None:
        progid = "KWPS.Application" if expect_kind == "wps" else "Word.Application"
    server_cmd = _local_server_command(progid)
    if expect_kind == "word" and "wps.exe" in server_cmd.lower():
        raise OfficeError(
            "本机 Word 的 COM 入口已被 WPS 占用（注册表 HKCU 覆盖），无法通过 COM 启动 MS Word；"
            "请手动在 Word 中打开文档后使用本程序附加"
        )
    try:
        unk = pythoncom.CoCreateInstance(progid, None, pythoncom.CLSCTX_LOCAL_SERVER, pythoncom.IID_IDispatch)
        app = dynamic.Dispatch(unk)
    except Exception as exc:
        raise OfficeError(f"启动 {progid} 失败：{_exc_detail(exc)}") from exc

    actual_kind = kind(app)
    if expect_kind and actual_kind != expect_kind:
        raise OfficeError(f"COM 实际启动的是 {actual_kind.upper()} 而非 {expect_kind.upper()}（入口可能被占用）")

    retry(lambda: setattr(app, "Visible", True), action="显示 Office 窗口")
    doc = None
    if path:
        full_path = os.path.abspath(path)
        try:
            doc = retry(lambda: app.Documents.Open(full_path), action=f"打开文档 {os.path.basename(full_path)}")
        except Exception:
            try:
                app.Quit(False)
            except Exception:
                pass
            raise
    return app, doc
