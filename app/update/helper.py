from __future__ import annotations

import ctypes
import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import threading
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable, Iterable

from app.paths import app_data_dir, settings_path

CREATE_NO_WINDOW = 0x08000000
DETACHED_PROCESS = 0x00000008
CREATE_NEW_PROCESS_GROUP = 0x00000200
WAIT_TIMEOUT_SECONDS = 180.0

_SHA256_RE = re.compile(r"^[0-9a-fA-F]{64}$")
_VERSION_RE = re.compile(r"^[vV]?(\d+)\.(\d+)\.(\d+)$")
UNINSTALL_KEY_PATH = (
    r"Software\Microsoft\Windows\CurrentVersion\Uninstall"
    r"\{66300DB3-6EE7-4344-BEC9-A00B53CFF8AE}_is1"
)
_LOG_LOCK = threading.Lock()
_SETTINGS_LOCK = threading.Lock()


class UpdateInstallError(RuntimeError):
    """更新安装/助手启动错误。"""


def log_update(message: str) -> None:
    line = f"[{datetime.now(timezone.utc).isoformat(timespec='seconds')}] {str(message).replace(chr(10), ' ')}\n"
    try:
        path = app_data_dir() / "logs" / "update.log"
        path.parent.mkdir(parents=True, exist_ok=True)
        with _LOG_LOCK, path.open("a", encoding="utf-8", newline="\n") as handle:
            handle.write(line)
    except OSError:
        pass


def is_frozen() -> bool:
    return bool(getattr(sys, "frozen", False))


def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _normalize_version(value: str) -> str:
    raw = str(value or "").strip()
    if raw[:1] in ("v", "V"):
        raw = raw[1:]
    if not _VERSION_RE.fullmatch(raw):
        raise UpdateInstallError(f"版本号格式无效：{value!r}")
    return raw


def _path_key(value: str | Path) -> str:
    try:
        return os.path.normcase(str(Path(value).resolve())).rstrip("\\/")
    except (OSError, ValueError):
        return os.path.normcase(str(value).strip()).rstrip("\\/")


def sync_uninstall_registry(
    version: str,
    install_dir: Path | str,
    *,
    registry_module: Any | None = None,
) -> bool:
    """把自动更新后的实际版本同步到 Inno Setup 的卸载注册项。"""
    normalized_version = _normalize_version(version)
    install_root = Path(install_dir)
    if not (install_root / "unins000.exe").is_file():
        return False
    if registry_module is None:
        import winreg as registry_module

    try:
        with registry_module.OpenKey(
            registry_module.HKEY_CURRENT_USER,
            UNINSTALL_KEY_PATH,
            0,
            registry_module.KEY_READ | registry_module.KEY_SET_VALUE,
        ) as key:
            try:
                install_location, _ = registry_module.QueryValueEx(key, "InstallLocation")
            except FileNotFoundError:
                return False
            if _path_key(install_location) != _path_key(install_root):
                return False
            try:
                current_version, _ = registry_module.QueryValueEx(key, "DisplayVersion")
            except FileNotFoundError:
                current_version = ""
            if str(current_version) != normalized_version:
                registry_module.SetValueEx(
                    key,
                    "DisplayVersion",
                    0,
                    registry_module.REG_SZ,
                    normalized_version,
                )
            major, minor = (int(part) for part in normalized_version.split(".")[:2])
            for name, value in (
                ("MajorVersion", major),
                ("MinorVersion", minor),
                ("VersionMajor", major),
                ("VersionMinor", minor),
            ):
                registry_module.SetValueEx(key, name, 0, registry_module.REG_DWORD, value)
        log_update(f"已同步系统卸载信息版本为 v{normalized_version}")
        return True
    except FileNotFoundError:
        return False
    except OSError as exc:
        log_update(f"同步系统卸载信息版本失败：{exc}")
        return False


def _validate_exe_name(exe_name: str) -> str:
    name = str(exe_name or "").strip()
    if (
        not name
        or Path(name).name != name
        or name in (".", "..")
        or not name.lower().endswith(".exe")
        or any(char in name for char in '\\/:*?"<>|')
    ):
        raise UpdateInstallError(f"当前 exe 文件名无效：{exe_name!r}")
    return name


def _validate_sha256(value: str) -> str:
    digest = str(value or "").strip().lower()
    if not _SHA256_RE.fullmatch(digest):
        raise UpdateInstallError("期望 SHA-256 格式无效")
    return digest


def wait_for_pid_exit(pid: int, timeout: float = WAIT_TIMEOUT_SECONDS) -> bool:
    """等待主进程退出；超时返回 False，进程不存在视为已退出。"""
    if pid <= 0:
        return True
    if pid == os.getpid():
        return False
    if os.name != "nt":
        deadline = time.monotonic() + max(0.0, timeout)
        while time.monotonic() < deadline:
            try:
                os.kill(pid, 0)
            except ProcessLookupError:
                return True
            except PermissionError:
                pass
            time.sleep(0.2)
        return False

    from ctypes import wintypes

    synchronize = 0x00100000
    wait_object_0 = 0
    wait_failed = 0xFFFFFFFF
    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    kernel32.OpenProcess.argtypes = [wintypes.DWORD, wintypes.BOOL, wintypes.DWORD]
    kernel32.OpenProcess.restype = wintypes.HANDLE
    kernel32.WaitForSingleObject.argtypes = [wintypes.HANDLE, wintypes.DWORD]
    kernel32.WaitForSingleObject.restype = wintypes.DWORD
    kernel32.CloseHandle.argtypes = [wintypes.HANDLE]
    kernel32.CloseHandle.restype = wintypes.BOOL

    handle = kernel32.OpenProcess(synchronize, False, int(pid))
    if not handle:
        # 87 = ERROR_INVALID_PARAMETER，通常表示目标进程已不存在。
        return ctypes.get_last_error() == 87
    deadline = time.monotonic() + max(0.0, timeout)
    try:
        while True:
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                return False
            result = kernel32.WaitForSingleObject(handle, min(1000, max(1, int(remaining * 1000))))
            if result == wait_object_0:
                return True
            if result == wait_failed:
                return False
    finally:
        kernel32.CloseHandle(handle)


def launch_exe(path: Path) -> bool:
    executable = Path(path)
    if not executable.is_file():
        return False
    kwargs: dict[str, Any] = {
        "cwd": str(executable.parent),
        "stdin": subprocess.DEVNULL,
        "stdout": subprocess.DEVNULL,
        "stderr": subprocess.DEVNULL,
        "close_fds": True,
    }
    if os.name == "nt":
        kwargs["creationflags"] = DETACHED_PROCESS | CREATE_NEW_PROCESS_GROUP
    try:
        subprocess.Popen([str(executable)], **kwargs)
        return True
    except OSError as exc:
        log_update(f"启动程序失败：{executable}（{exc}）")
        return False


def _remove_file(path: Path, *, tries: int = 5, sleep_fn: Callable[[float], None] = time.sleep) -> bool:
    for attempt in range(max(1, tries)):
        try:
            path.unlink(missing_ok=True)
            return True
        except OSError:
            if attempt + 1 >= tries:
                return False
            sleep_fn(0.2)
    return False


def _replace_with_retry(
    source: Path,
    target: Path,
    *,
    replace_fn: Callable[[Path, Path], Any] = os.replace,
    tries: int = 10,
    sleep_fn: Callable[[float], None] = time.sleep,
) -> None:
    last_error: Exception | None = None
    for attempt in range(max(1, tries)):
        try:
            replace_fn(source, target)
            return
        except OSError as exc:
            last_error = exc
            if attempt + 1 < tries:
                sleep_fn(0.2)
    assert last_error is not None
    raise last_error


def _restore_old(
    target: Path,
    old: Path,
    *,
    replace_fn: Callable[[Path, Path], Any],
    sleep_fn: Callable[[float], None],
) -> bool:
    if not old.exists():
        return target.exists()
    if target.exists() and not _remove_file(target, sleep_fn=sleep_fn):
        return False
    try:
        _replace_with_retry(old, target, replace_fn=replace_fn, sleep_fn=sleep_fn)
        return True
    except OSError as exc:
        log_update(f"还原旧版本失败：{exc}")
        return False


def _fail_and_relaunch(
    target: Path,
    old: Path,
    staging: Path | None,
    message: str,
    *,
    launch: Callable[[Path], bool],
    replace_fn: Callable[[Path, Path], Any],
    sleep_fn: Callable[[float], None],
) -> int:
    log_update(f"apply-update 中止：{message}")
    if staging is not None:
        _remove_file(staging, sleep_fn=sleep_fn)
    restored = False
    if old.exists():
        restored = _restore_old(
            target,
            old,
            replace_fn=replace_fn,
            sleep_fn=sleep_fn,
        )
        log_update(f"回滚恢复旧版本：restored={restored}")
    elif target.exists():
        restored = True
    launched = False
    if restored and target.is_file():
        try:
            launched = bool(launch(target))
        except Exception as exc:
            log_update(f"重启旧版本失败：{exc}")
    log_update(f"apply-update 回滚完成：restored={restored} launched_old={launched}")
    return 1


def apply_update_files(
    new_exe: Path | str,
    expected_sha256: str,
    version: str,
    install_dir: Path | str,
    exe_name: str,
    *,
    launch: Callable[[Path], bool] = launch_exe,
    replace_fn: Callable[[Path, Path], Any] = os.replace,
    copy_fn: Callable[[Path, Path], Any] = shutil.copy2,
    sleep_fn: Callable[[float], None] = time.sleep,
) -> int:
    """替换当前 exe；失败时恢复 .old 并尝试重启旧版本。"""
    source = Path(new_exe)
    target_dir = Path(install_dir)
    name = _validate_exe_name(exe_name)
    digest = _validate_sha256(expected_sha256)
    normalized_version = _normalize_version(version)
    target = target_dir / name
    old = target_dir / f"{name}.old"
    staging = target_dir / f"{name}.new"

    log_update(
        f"apply-update 文件替换开始：version={normalized_version} new_exe={source} "
        f"target={target}"
    )

    # 上次中断留下 .old 时：目标缺失则先恢复，目标存在则清理陈旧备份。
    if old.exists():
        if target.exists():
            _remove_file(old, sleep_fn=sleep_fn)
        else:
            try:
                _replace_with_retry(old, target, replace_fn=replace_fn, sleep_fn=sleep_fn)
                log_update(f"已恢复上次中断遗留的旧版本：{target}")
            except OSError as exc:
                log_update(f"恢复遗留 .old 失败：{exc}")

    if not source.is_file():
        return _fail_and_relaunch(
            target,
            old,
            staging,
            f"新版本文件不存在：{source}",
            launch=launch,
            replace_fn=replace_fn,
            sleep_fn=sleep_fn,
        )

    try:
        actual_source_sha = sha256_file(source).lower()
    except OSError as exc:
        return _fail_and_relaunch(
            target,
            old,
            staging,
            f"读取新版本文件失败：{exc}",
            launch=launch,
            replace_fn=replace_fn,
            sleep_fn=sleep_fn,
        )
    if actual_source_sha != digest:
        if source.resolve() != target.resolve():
            _remove_file(source, sleep_fn=sleep_fn)
        return _fail_and_relaunch(
            target,
            old,
            staging,
            f"新版本 SHA-256 校验失败 expected={digest} got={actual_source_sha}",
            launch=launch,
            replace_fn=replace_fn,
            sleep_fn=sleep_fn,
        )
    log_update("新版本 SHA-256 校验通过")

    if target.exists() and source.resolve() == target.resolve():
        try:
            launched = bool(launch(target))
        except Exception as exc:
            log_update(f"启动已就位版本失败：{exc}")
            launched = False
        return 0 if launched else 1

    if not target.is_file():
        return _fail_and_relaunch(
            target,
            old,
            staging,
            f"当前程序文件不存在：{target}",
            launch=launch,
            replace_fn=replace_fn,
            sleep_fn=sleep_fn,
        )

    _remove_file(staging, sleep_fn=sleep_fn)
    try:
        copy_fn(source, staging)
        if sha256_file(staging).lower() != digest:
            raise UpdateInstallError("复制到安装目录后的新版本 SHA-256 不一致")
    except Exception as exc:
        _remove_file(staging, sleep_fn=sleep_fn)
        return _fail_and_relaunch(
            target,
            old,
            staging,
            f"准备新版本失败：{exc}",
            launch=launch,
            replace_fn=replace_fn,
            sleep_fn=sleep_fn,
        )

    try:
        _replace_with_retry(target, old, replace_fn=replace_fn, sleep_fn=sleep_fn)
        log_update(f"已备份当前 exe：{target} -> {old}")
    except OSError as exc:
        _remove_file(staging, sleep_fn=sleep_fn)
        return _fail_and_relaunch(
            target,
            old,
            staging,
            f"备份当前 exe 失败：{exc}",
            launch=launch,
            replace_fn=replace_fn,
            sleep_fn=sleep_fn,
        )

    try:
        _replace_with_retry(staging, target, replace_fn=replace_fn, sleep_fn=sleep_fn)
    except OSError as exc:
        return _fail_and_relaunch(
            target,
            old,
            staging,
            f"替换新版本失败：{exc}",
            launch=launch,
            replace_fn=replace_fn,
            sleep_fn=sleep_fn,
        )

    try:
        installed_sha = sha256_file(target).lower()
    except OSError as exc:
        installed_sha = ""
        log_update(f"读取替换后的 exe 失败：{exc}")
    if installed_sha != digest:
        return _fail_and_relaunch(
            target,
            old,
            staging,
            "替换后的新版本 SHA-256 复核失败",
            launch=launch,
            replace_fn=replace_fn,
            sleep_fn=sleep_fn,
        )
    log_update(f"已替换为目标文件：{target}")

    launched = False
    try:
        launched = bool(launch(target))
    except Exception as exc:
        log_update(f"启动新版本失败：{exc}")
    if not launched:
        return _fail_and_relaunch(
            target,
            old,
            staging,
            "启动新版本失败，已回滚",
            launch=launch,
            replace_fn=replace_fn,
            sleep_fn=sleep_fn,
        )

    log_update(f"更新成功：已启动新版本 v{normalized_version}")
    if not _remove_file(old, tries=10, sleep_fn=sleep_fn):
        log_update(f"清理旧版本备份失败，将在下次启动时重试：{old}")
    try:
        if source.exists() and source.resolve() != target.resolve():
            source.unlink()
    except OSError:
        pass
    return 0


def cleanup_residuals(
    *,
    install_dir: Path | str | None = None,
    exe_name: str | None = None,
    temp_base: Path | str | None = None,
    updater_dir: Path | str | None = None,
    keep_paths: Iterable[Path | str] | None = None,
    current_exe: Path | str | None = None,
) -> list[Path]:
    """仅清理本程序命名模式的 .old、临时下载目录与 updater-*.exe 残留。"""
    temp_root = Path(temp_base) if temp_base is not None else Path(tempfile.gettempdir())
    updater_root = Path(updater_dir) if updater_dir is not None else temp_root / "wordfmt-updater"
    current = Path(current_exe).resolve() if current_exe is not None else None
    keep = {Path(item).resolve() for item in (keep_paths or [])}
    deleted: list[Path] = []

    def removable(path: Path) -> bool:
        resolved = path.resolve()
        return resolved not in keep and (current is None or resolved != current)

    def unlink(path: Path) -> None:
        if not path.exists() or not removable(path):
            return
        try:
            path.unlink()
            deleted.append(path)
        except OSError:
            pass

    if install_dir is not None and exe_name:
        install_root = Path(install_dir)
        target = install_root / exe_name
        old = install_root / f"{exe_name}.old"
        # 仅当目标 exe 存在时清理 .old；目标缺失时保留给助手恢复。
        if target.is_file() and old.exists():
            unlink(old)
        for candidate in install_root.glob("word-format-assistant*.exe.old"):
            if candidate.is_file():
                unlink(candidate)

    for root_item in sorted(temp_root.glob("wordfmt-update*")):
        if root_item.resolve() == updater_root.resolve():
            continue
        if root_item.is_file() or root_item.is_symlink():
            unlink(root_item)
            continue
        if not root_item.is_dir():
            continue
        has_keep = any(root_item.resolve() == path or root_item.resolve() in path.parents for path in keep)
        if not has_keep and removable(root_item):
            try:
                shutil.rmtree(root_item)
                deleted.append(root_item)
                continue
            except OSError:
                pass
        for file_path in sorted(
            (item for item in root_item.rglob("*") if item.is_file() or item.is_symlink()),
            key=lambda item: len(item.parts),
            reverse=True,
        ):
            unlink(file_path)
        for directory in sorted(
            (item for item in root_item.rglob("*") if item.is_dir()),
            key=lambda item: len(item.parts),
            reverse=True,
        ):
            if any(directory.resolve() == path or directory.resolve() in path.parents for path in keep):
                continue
            try:
                directory.rmdir()
                deleted.append(directory)
            except OSError:
                pass
        if not any(root_item.resolve() == path or root_item.resolve() in path.parents for path in keep):
            try:
                root_item.rmdir()
                deleted.append(root_item)
            except OSError:
                pass

    if updater_root.is_dir():
        for helper_file in sorted(updater_root.glob("updater-*.exe")):
            unlink(helper_file)
        if removable(updater_root):
            try:
                updater_root.rmdir()
                deleted.append(updater_root)
            except OSError:
                pass
    return deleted


def spawn_helper(
    new_exe: Path | str,
    sha256: str,
    version: str,
    install_dir: Path | str,
    exe_name: str,
    *,
    main_pid: int | None = None,
    current_exe: Path | str | None = None,
    temp_base: Path | str | None = None,
    popen_fn: Callable[..., Any] = subprocess.Popen,
) -> Path:
    digest = _validate_sha256(sha256)
    normalized_version = _normalize_version(version)
    name = _validate_exe_name(exe_name)
    source_exe = Path(new_exe)
    if not source_exe.is_file():
        raise UpdateInstallError(f"待安装的新版本文件不存在：{source_exe}")
    target_dir = Path(install_dir)
    if not target_dir.is_dir():
        raise UpdateInstallError(f"安装目录不存在：{target_dir}")

    if current_exe is None:
        if not is_frozen():
            raise UpdateInstallError("源码运行模式不支持自替换安装，请使用打包后的 exe")
        current_path = Path(sys.executable)
    else:
        current_path = Path(current_exe)
    if not current_path.is_file():
        raise UpdateInstallError(f"当前程序文件不存在：{current_path}")

    pid = int(main_pid or os.getpid())
    if pid <= 0:
        raise UpdateInstallError("主进程 PID 无效")
    temp_root = Path(temp_base) if temp_base is not None else Path(tempfile.gettempdir())
    updater_root = temp_root / "wordfmt-updater"
    updater_root.mkdir(parents=True, exist_ok=True)
    helper_path = updater_root / f"updater-{pid}.exe"
    if helper_path.resolve() == current_path.resolve():
        raise UpdateInstallError("更新助手不能覆盖正在运行的自身文件")
    _remove_file(helper_path)
    try:
        shutil.copy2(current_path, helper_path)
    except OSError as exc:
        raise UpdateInstallError(f"复制更新助手失败：{exc}") from exc

    args = [
        str(helper_path),
        "--apply-update",
        str(source_exe),
        digest,
        normalized_version,
        str(pid),
        str(target_dir),
        name,
    ]
    kwargs: dict[str, Any] = {
        "cwd": str(updater_root),
        "stdin": subprocess.DEVNULL,
        "stdout": subprocess.DEVNULL,
        "stderr": subprocess.DEVNULL,
        "close_fds": True,
    }
    if os.name == "nt":
        kwargs["creationflags"] = CREATE_NO_WINDOW | DETACHED_PROCESS
    try:
        popen_fn(args, **kwargs)
    except Exception as exc:
        _remove_file(helper_path)
        raise UpdateInstallError(f"启动更新助手失败：{exc}") from exc
    log_update(
        f"已启动更新助手：version={normalized_version} new_exe={source_exe} "
        f"install_dir={target_dir} exe_name={name} pid={pid}"
    )
    return helper_path


def run_apply_update(
    argv: list[str] | None = None,
    *,
    wait_pid: Callable[[int, float], bool] = wait_for_pid_exit,
    launch: Callable[[Path], bool] = launch_exe,
    cleanup: Callable[..., Any] = cleanup_residuals,
    replace_fn: Callable[[Path, Path], Any] = os.replace,
    copy_fn: Callable[[Path, Path], Any] = shutil.copy2,
    sleep_fn: Callable[[float], None] = time.sleep,
    current_exe: Path | str | None = None,
    temp_base: Path | str | None = None,
) -> int:
    """助手入口：--apply-update <new_exe> <sha256> <version> <pid> <dir> <exe_name>。"""
    raw = list(sys.argv if argv is None else argv)
    if "--apply-update" in raw:
        index = raw.index("--apply-update")
        params = raw[index + 1 :]
    else:
        params = raw
    if len(params) != 6:
        log_update("apply-update 参数不完整，应提供 6 个位置参数")
        return 2

    new_exe_text, sha256, version, pid_text, install_dir_text, exe_name = params
    try:
        digest = _validate_sha256(sha256)
        normalized_version = _normalize_version(version)
        name = _validate_exe_name(exe_name)
        pid = int(pid_text)
        if pid < 0:
            raise ValueError("pid must be non-negative")
    except (UpdateInstallError, ValueError) as exc:
        log_update(f"apply-update 参数无效：{exc}")
        return 2
    if pid > 0 and pid == os.getpid():
        log_update("apply-update 拒绝等待自身 PID，已中止")
        return 2

    new_exe = Path(new_exe_text)
    install_dir = Path(install_dir_text)
    if not install_dir.is_dir():
        log_update(f"apply-update 安装目录不存在：{install_dir}")
        return 1

    log_update(
        f"apply-update 开始：version={normalized_version} new_exe={new_exe} "
        f"install_dir={install_dir} exe_name={name} pid={pid}"
    )
    try:
        cleanup(
            install_dir=install_dir,
            exe_name=name,
            keep_paths={new_exe},
            current_exe=current_exe if current_exe is not None else Path(sys.executable),
            temp_base=temp_base,
        )
    except Exception as exc:
        log_update(f"apply-update 启动前清理残留失败（继续）：{exc}")

    if pid > 0:
        try:
            exited = bool(wait_pid(pid, WAIT_TIMEOUT_SECONDS))
        except Exception as exc:
            log_update(f"等待主进程退出异常：{exc}")
            return 1
        if not exited:
            log_update("等待主进程退出超时或无法确认，已中止更新且未修改文件")
            return 1
        log_update("主进程已退出")

    code = apply_update_files(
        new_exe,
        digest,
        normalized_version,
        install_dir,
        name,
        launch=launch,
        replace_fn=replace_fn,
        copy_fn=copy_fn,
        sleep_fn=sleep_fn,
    )
    try:
        cleanup(
            install_dir=install_dir,
            exe_name=name,
            keep_paths=set(),
            current_exe=current_exe if current_exe is not None else Path(sys.executable),
            temp_base=temp_base,
        )
    except Exception as exc:
        log_update(f"apply-update 清理残留失败：{exc}")
    return code


def _read_settings() -> dict[str, Any]:
    path = settings_path()
    try:
        if path.is_file():
            data = json.loads(path.read_text(encoding="utf-8-sig"))
            if isinstance(data, dict):
                return data
    except (OSError, ValueError, TypeError):
        pass
    return {}


def _write_settings(data: dict[str, Any]) -> None:
    path = settings_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    temp_path = path.with_name(path.name + ".tmp")
    temp_path.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
    os.replace(temp_path, path)


def save_pending_install(
    new_exe: Path | str,
    sha256: str,
    version: str,
    install_dir: Path | str,
    exe_name: str,
) -> None:
    digest = _validate_sha256(sha256)
    normalized_version = _normalize_version(version)
    name = _validate_exe_name(exe_name)
    source = Path(new_exe)
    if not source.is_file():
        raise UpdateInstallError(f"待安装的新版本文件不存在：{source}")
    target_dir = Path(install_dir)
    if not target_dir.is_dir():
        raise UpdateInstallError(f"安装目录不存在：{target_dir}")
    record = {
        "new_exe": str(source.resolve()),
        "sha256": digest,
        "version": normalized_version,
        "install_dir": str(target_dir.resolve()),
        "exe_name": name,
        "created_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
    }
    with _SETTINGS_LOCK:
        data = _read_settings()
        data["pending_update"] = record
        try:
            _write_settings(data)
        except OSError as exc:
            raise UpdateInstallError(f"保存退出时安装登记失败：{exc}") from exc


def load_pending_install() -> dict[str, Any] | None:
    with _SETTINGS_LOCK:
        data = _read_settings()
    pending = data.get("pending_update")
    if not isinstance(pending, dict):
        return None
    required = ("new_exe", "sha256", "version", "install_dir", "exe_name")
    if not all(isinstance(pending.get(key), str) and pending.get(key) for key in required):
        return None
    return dict(pending)


def clear_pending_install() -> None:
    with _SETTINGS_LOCK:
        data = _read_settings()
        if "pending_update" not in data:
            return
        data.pop("pending_update", None)
        try:
            _write_settings(data)
        except OSError as exc:
            log_update(f"清除退出时安装登记失败：{exc}")


def trigger_pending_install(
    *,
    current_exe: Path | str | None = None,
    spawn_fn: Callable[..., Any] | None = None,
) -> bool:
    pending = load_pending_install()
    if pending is None:
        return False
    spawner = spawn_fn or spawn_helper
    try:
        spawner(
            pending["new_exe"],
            pending["sha256"],
            pending["version"],
            Path(pending["install_dir"]),
            pending["exe_name"],
            current_exe=current_exe,
        )
    except Exception as exc:
        log_update(f"退出时启动更新助手失败：{exc}")
        return False
    clear_pending_install()
    log_update(f"退出时安装 v{pending['version']} 已启动更新助手")
    return True
