from __future__ import annotations

import ctypes
import json
import os
import re
import shutil
import stat
import subprocess
from datetime import datetime
from pathlib import Path
from typing import Any

_FO_DELETE = 3
_FOF_ALLOWUNDO = 0x40
_FOF_NOCONFIRMATION = 0x10
_FOF_SILENT = 0x4
_FOF_NOERRORUI = 0x400
_FOF_FLAGS = _FOF_ALLOWUNDO | _FOF_NOCONFIRMATION | _FOF_SILENT | _FOF_NOERRORUI


class _SHFILEOPSTRUCTW(ctypes.Structure):
    _fields_ = [
        ("hwnd", ctypes.c_void_p),
        ("wFunc", ctypes.c_uint),
        ("pFrom", ctypes.c_wchar_p),
        ("pTo", ctypes.c_wchar_p),
        ("fFlags", ctypes.c_ushort),
        ("fAnyOperationsAborted", ctypes.c_bool),
        ("hNameMappings", ctypes.c_void_p),
        ("lpszProgressTitle", ctypes.c_wchar_p),
    ]


def _send_to_recycle_bin(path: Path) -> bool:
    """优先把备份移入回收站；非 Windows 或任何异常返回 False，由调用方回退物理删除。"""
    if os.name != "nt":
        return False
    try:
        path_text = str(path)
        buf = ctypes.create_unicode_buffer(len(path_text) + 2)
        buf.value = path_text
        op = _SHFILEOPSTRUCTW()
        op.hwnd = None
        op.wFunc = _FO_DELETE
        op.pFrom = ctypes.cast(buf, ctypes.c_wchar_p)
        op.pTo = None
        op.fFlags = _FOF_FLAGS
        op.fAnyOperationsAborted = False
        op.hNameMappings = None
        op.lpszProgressTitle = None
        shell32 = ctypes.windll.shell32
        result = shell32.SHFileOperationW(ctypes.byref(op))
        return result == 0 and not bool(op.fAnyOperationsAborted)
    except Exception:
        return False


def _display_doc_name(file_name: str) -> str:
    stem = Path(file_name).stem
    if stem.endswith("_内存快照"):
        stem = stem[: -len("_内存快照")]
    return stem or Path(file_name).stem or file_name


def _parse_datetime_text(text: str | None) -> datetime | None:
    if not text or not isinstance(text, str):
        return None
    raw = text.strip()
    if not raw:
        return None
    iso_candidate = raw[:-1] + "+00:00" if raw.endswith("Z") else raw
    try:
        dt = datetime.fromisoformat(iso_candidate)
        if dt.tzinfo is not None:
            dt = dt.astimezone().replace(tzinfo=None)
        return dt
    except ValueError:
        pass
    normalized = raw.replace("T", " ").strip()
    for candidate in (normalized, normalized[:19], normalized[:16]):
        for fmt in ("%Y-%m-%d %H:%M:%S", "%Y-%m-%d %H:%M", "%Y/%m/%d %H:%M:%S"):
            try:
                return datetime.strptime(candidate, fmt)
            except ValueError:
                continue
    try:
        return datetime.strptime(raw, "%Y%m%d-%H%M%S")
    except ValueError:
        return None


def _datetime_from_dir_name(name: str) -> datetime | None:
    match = re.match(r"^(\d{8}-\d{6})(?:-\d+)?$", name)
    if not match:
        return None
    try:
        return datetime.strptime(match.group(1), "%Y%m%d-%H%M%S")
    except ValueError:
        return None


def _read_meta(folder: Path) -> tuple[dict[str, Any] | None, bool]:
    meta_path = folder / "meta.json"
    if not meta_path.is_file():
        return None, False
    try:
        data = json.loads(meta_path.read_text(encoding="utf-8"))
    except Exception:
        return None, False
    if not isinstance(data, dict):
        return None, False
    return data, True


def _pick_main_file(folder: Path) -> Path | None:
    try:
        files = [p for p in folder.iterdir() if p.is_file() and not p.name.startswith("~$")]
    except OSError:
        return None
    for suffix in (".docx", ".xml"):
        candidates = sorted((p for p in files if p.suffix.lower() == suffix), key=lambda p: p.name)
        if candidates:
            return candidates[0]
    return None


def _record_from_dir(folder: Path, root: Path) -> dict[str, Any] | None:
    target = _pick_main_file(folder)
    if target is None:
        return None
    try:
        size_bytes = int(target.stat().st_size)
        fallback_mtime = target.stat().st_mtime
    except OSError:
        return None
    meta, has_meta = _read_meta(folder)
    meta = meta or {}
    meta_name = meta.get("doc_name")
    doc_name = str(meta_name).strip() if isinstance(meta_name, str) and meta_name.strip() else _display_doc_name(target.name)

    meta_created = meta.get("created_at")
    dt = _parse_datetime_text(meta_created) if isinstance(meta_created, str) else None
    if dt is None:
        dt = _datetime_from_dir_name(folder.name)
    if dt is None:
        dt = datetime.fromtimestamp(fallback_mtime)
    sort_ts = float(dt.timestamp())
    created_at = dt.strftime("%Y-%m-%d %H:%M:%S")

    raw_source = meta.get("source_path")
    source_path = raw_source.strip() if isinstance(raw_source, str) and raw_source.strip() else None
    source_exists = False
    if source_path:
        try:
            source_exists = Path(source_path).is_file()
        except OSError:
            source_exists = False

    return {
        "id": f"dir:{folder.name}",
        "doc_name": doc_name,
        "file_name": target.name,
        "file_path": str(target),
        "ext": target.suffix.lower(),
        "created_at": created_at,
        "sort_ts": sort_ts,
        "size_bytes": size_bytes,
        "source_path": source_path,
        "source_exists": source_exists,
        "has_meta": has_meta,
    }


def _record_from_file(path: Path) -> dict[str, Any] | None:
    try:
        st = path.stat()
    except OSError:
        return None
    dt = datetime.fromtimestamp(st.st_mtime)
    return {
        "id": f"file:{path.name}",
        "doc_name": _display_doc_name(path.name),
        "file_name": path.name,
        "file_path": str(path),
        "ext": path.suffix.lower(),
        "created_at": dt.strftime("%Y-%m-%d %H:%M:%S"),
        "sort_ts": float(st.st_mtime),
        "size_bytes": int(st.st_size),
        "source_path": None,
        "source_exists": False,
        "has_meta": False,
    }


def _list_backups(root: Path) -> dict[str, Any]:
    root_path = Path(root)
    if not root_path.is_dir():
        return {
            "backups": [],
            "summary": {"count": 0, "total_bytes": 0, "path": str(root_path)},
        }
    items: list[dict[str, Any]] = []
    try:
        children = sorted(root_path.iterdir(), key=lambda p: p.name)
    except OSError:
        children = []
    for child in children:
        try:
            if child.is_dir():
                record = _record_from_dir(child, root_path)
                if record is not None:
                    items.append(record)
            elif child.is_file() and child.suffix.lower() in (".docx", ".xml") and not child.name.startswith("~$"):
                record = _record_from_file(child)
                if record is not None:
                    items.append(record)
        except OSError:
            continue
    items.sort(key=lambda item: (-float(item["sort_ts"]), item["id"]))
    total_bytes = sum(int(item["size_bytes"]) for item in items)
    return {
        "backups": items,
        "summary": {
            "count": len(items),
            "total_bytes": total_bytes,
            "path": str(root_path),
        },
    }


def list_backups(root: Path) -> dict[str, Any]:
    return _list_backups(root)


def _find_record(data: dict[str, Any], backup_id: Any) -> dict[str, Any] | None:
    if not isinstance(backup_id, str) or not backup_id:
        return None
    for record in data.get("backups") or []:
        if record.get("id") == backup_id:
            return record
    return None


def _target_for_delete_id(root: Path, backup_id: str) -> Path:
    if backup_id.startswith("dir:"):
        name = backup_id[4:]
    elif backup_id.startswith("file:"):
        name = backup_id[5:]
    else:
        raise ValueError(f"非法备份标识：{backup_id}")
    if not name or name in (".", "..") or "/" in name or "\\" in name:
        raise ValueError(f"非法备份标识：{backup_id}")
    candidate = root / name
    resolved_root = root.resolve()
    resolved = candidate.resolve()
    if resolved == resolved_root or resolved_root not in resolved.parents:
        raise ValueError(f"非法备份路径：{backup_id}")
    return candidate


def _backup_file_path(root: Path, record: dict[str, Any]) -> Path:
    rid = str(record.get("id") or "")
    if rid.startswith("dir:"):
        target = root / rid[4:] / str(record.get("file_name") or "")
    elif rid.startswith("file:"):
        target = root / str(record.get("file_name") or "")
    else:
        raise ValueError("非法备份标识")
    resolved_root = root.resolve()
    resolved = target.resolve()
    if resolved == resolved_root or resolved_root not in resolved.parents:
        raise ValueError("非法备份路径")
    return target


def _clear_readonly(path: Path) -> None:
    try:
        if path.is_dir():
            for item in path.rglob("*"):
                try:
                    os.chmod(item, stat.S_IWRITE | stat.S_IREAD)
                except OSError:
                    continue
            os.chmod(path, stat.S_IWRITE | stat.S_IREAD)
        else:
            os.chmod(path, stat.S_IWRITE | stat.S_IREAD)
    except OSError:
        pass


def _physical_delete(path: Path) -> None:
    def _remove() -> None:
        if path.is_dir() and not path.is_symlink():
            shutil.rmtree(path)
        else:
            path.unlink()

    try:
        _remove()
    except PermissionError:
        _clear_readonly(path)
        _remove()


def delete_backups(root: Path, ids: list[str]) -> dict[str, Any]:
    if not isinstance(ids, list) or not ids or not all(isinstance(item, str) and item.strip() for item in ids):
        raise ValueError("请提供有效的备份标识列表")
    root_path = Path(root)
    data = _list_backups(root_path)
    mapping = {item["id"]: item for item in data["backups"]}
    unique_ids: list[str] = []
    for backup_id in ids:
        if backup_id not in mapping:
            raise ValueError(f"找不到备份记录：{backup_id}")
        if backup_id not in unique_ids:
            unique_ids.append(backup_id)

    targets: list[tuple[str, Path, dict[str, Any]]] = []
    for backup_id in unique_ids:
        target = _target_for_delete_id(root_path, backup_id)
        targets.append((backup_id, target, mapping[backup_id]))

    deleted = 0
    failed: list[dict[str, Any]] = []
    for backup_id, target, record in targets:
        try:
            try:
                recycled = bool(_send_to_recycle_bin(target))
            except Exception:
                recycled = False
            if not recycled:
                _physical_delete(target)
            deleted += 1
        except PermissionError:
            failed.append(
                {
                    "id": backup_id,
                    "name": record.get("doc_name") or record.get("file_name") or backup_id,
                    "reason": "文件可能正被 Word/WPS 打开占用，请关闭后重试",
                }
            )
        except Exception as exc:
            failed.append(
                {
                    "id": backup_id,
                    "name": record.get("doc_name") or record.get("file_name") or backup_id,
                    "reason": str(exc) or type(exc).__name__,
                }
            )
    latest = _list_backups(root_path)
    return {
        "ok": True,
        "deleted": deleted,
        "failed": failed,
        "backups": latest["backups"],
        "summary": latest["summary"],
    }


def _valid_backup_id_shape(backup_id: Any) -> bool:
    if not isinstance(backup_id, str):
        return False
    if backup_id.startswith("dir:"):
        name = backup_id[4:]
    elif backup_id.startswith("file:"):
        name = backup_id[5:]
    else:
        return False
    return bool(name) and name not in (".", "..") and "/" not in name and "\\" not in name


def reveal_backup(root: Path, backup_id: str) -> dict[str, Any]:
    root_path = Path(root)
    data = _list_backups(root_path)
    record = _find_record(data, backup_id)
    if record is None:
        if _valid_backup_id_shape(backup_id):
            return {"ok": False, "error": "备份文件已不存在，请刷新列表"}
        return {"ok": False, "error": "找不到备份记录，请刷新列表"}
    try:
        target = _backup_file_path(root_path, record)
    except ValueError:
        return {"ok": False, "error": "找不到备份记录，请刷新列表"}
    if not target.is_file():
        return {"ok": False, "error": "备份文件已不存在，请刷新列表"}
    try:
        subprocess.Popen(["explorer.exe", "/select," + str(target)])
    except Exception as exc:
        return {"ok": False, "error": f"无法在文件夹中显示：{exc}"}
    return {"ok": True, "path": str(target)}


def open_backup(root: Path, backup_id: str) -> dict[str, Any]:
    root_path = Path(root)
    data = _list_backups(root_path)
    record = _find_record(data, backup_id)
    if record is None:
        if _valid_backup_id_shape(backup_id):
            return {"ok": False, "error": "备份文件已不存在，请刷新列表"}
        return {"ok": False, "error": "找不到备份记录，请刷新列表"}
    try:
        target = _backup_file_path(root_path, record)
    except ValueError:
        return {"ok": False, "error": "找不到备份记录，请刷新列表"}
    if not target.is_file():
        return {"ok": False, "error": "备份文件已不存在，请刷新列表"}
    startfile = getattr(os, "startfile", None)
    if not callable(startfile):
        return {"ok": False, "error": "当前系统不支持直接打开备份文件"}
    try:
        startfile(str(target))
    except Exception as exc:
        return {"ok": False, "error": f"打开备份文件失败：{exc}"}
    return {"ok": True, "path": str(target)}


def reveal_source_doc(root: Path, backup_id: str) -> dict[str, Any]:
    root_path = Path(root)
    data = _list_backups(root_path)
    record = _find_record(data, backup_id)
    if record is None:
        if _valid_backup_id_shape(backup_id):
            return {"ok": False, "error": "原文件路径未记录或已被移动删除"}
        return {"ok": False, "error": "找不到备份记录，请刷新列表"}
    source_path = record.get("source_path")
    if not isinstance(source_path, str) or not source_path.strip():
        return {"ok": False, "error": "原文件路径未记录或已被移动删除"}
    try:
        exists = Path(source_path).is_file()
    except OSError:
        exists = False
    if not exists:
        return {"ok": False, "error": "原文件路径未记录或已被移动删除"}
    try:
        subprocess.Popen(["explorer.exe", "/select," + source_path])
    except Exception as exc:
        return {"ok": False, "error": f"无法在文件夹中显示原文档：{exc}"}
    return {"ok": True, "path": source_path}
