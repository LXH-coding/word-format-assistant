from __future__ import annotations

import ctypes
import json
import os
import shutil
import sys
from datetime import datetime
from pathlib import Path

import pytest

from app.engine import backup_manager
from app.engine.backup_manager import (
    _list_backups,
    delete_backups,
    open_backup,
    reveal_backup,
    reveal_source_doc,
)
from app.engine.snapshot import write_snapshot

W_NS = "http://schemas.openxmlformats.org/wordprocessingml/2006/main"
PKG_NS = "http://schemas.microsoft.com/office/2006/xmlPackage"


def _flat_opc(doc_text: str = "备份测试") -> str:
    return (
        f'<pkg:package xmlns:pkg="{PKG_NS}">'
        '<pkg:part pkg:name="/_rels/.rels" pkg:contentType="application/vnd.openxmlformats-package.relationships+xml">'
        '<pkg:xmlData><Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
        '<Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/officeDocument" Target="word/document.xml"/>'
        "</Relationships></pkg:xmlData></pkg:part>"
        '<pkg:part pkg:name="/word/document.xml" pkg:contentType="application/vnd.openxmlformats-officedocument.wordprocessingml.document.main+xml">'
        f'<pkg:xmlData><w:document xmlns:w="{W_NS}"><w:body><w:p><w:r><w:t>{doc_text}</w:t></w:r></w:p></w:body></w:document></pkg:xmlData>'
        "</pkg:part></pkg:package>"
    )


def _make_backup(
    root: Path,
    dir_name: str,
    file_name: str,
    data: bytes,
    meta: dict | None = None,
    extra_files: dict[str, bytes] | None = None,
) -> Path:
    folder = root / dir_name
    folder.mkdir(parents=True, exist_ok=True)
    target = folder / file_name
    target.write_bytes(data)
    if meta is not None:
        (folder / "meta.json").write_text(json.dumps(meta, ensure_ascii=False, indent=2), encoding="utf-8")
    for name, content in (extra_files or {}).items():
        (folder / name).write_bytes(content)
    return folder


def _set_mtime(path: Path, text: str) -> None:
    ts = datetime.strptime(text, "%Y-%m-%d %H:%M:%S").timestamp()
    os.utime(path, (ts, ts))


def test_list_backups_mixed_records_summary_and_sorting(tmp_path: Path) -> None:
    root = tmp_path / "backups"
    source_doc = tmp_path / "原文档.docx"
    source_doc.write_bytes(b"doc")
    _make_backup(
        root,
        "20260103-120000",
        "新文档_内存快照.docx",
        b"0123456789",
        meta={
            "version": 1,
            "doc_name": "年度报告终稿.docx",
            "source_path": str(source_doc),
            "created_at": "2026-01-03T12:00:00",
            "file_name": "新文档_内存快照.docx",
            "file_size": 10,
        },
        extra_files={"~$新文档_内存快照.docx": b"lock-should-ignore"},
    )
    _make_backup(
        root,
        "20260102-110000",
        "旧文档_内存快照.docx",
        b"12345",
        extra_files={"~$lock.docx": b"x" * 99},
    )
    _make_backup(root, "20260101-100000", "兜底_内存快照.xml", b"<x/>")
    (root / "empty_dir").mkdir()
    scattered = root / "散落文档_内存快照.docx"
    scattered.write_bytes(b"1234567")
    _set_mtime(scattered, "2026-01-05 09:00:00")
    (root / "~$锁文件.docx").write_bytes(b"z" * 50)
    (root / "无关文件.txt").write_bytes(b"nope")

    data = _list_backups(root)
    items = data["backups"]
    summary = data["summary"]
    assert summary["count"] == len(items) == 4
    assert summary["total_bytes"] == 10 + 5 + 4 + 7
    assert summary["path"] == str(root)
    assert [item["id"] for item in items] == [
        "file:散落文档_内存快照.docx",
        "dir:20260103-120000",
        "dir:20260102-110000",
        "dir:20260101-100000",
    ]
    by_id = {item["id"]: item for item in items}
    newest = by_id["dir:20260103-120000"]
    assert newest["doc_name"] == "年度报告终稿.docx"
    assert newest["file_name"] == "新文档_内存快照.docx"
    assert newest["ext"] == ".docx"
    assert newest["created_at"] == "2026-01-03 12:00:00"
    assert newest["size_bytes"] == 10
    assert newest["source_path"] == str(source_doc)
    assert newest["source_exists"] is True
    assert newest["has_meta"] is True

    old = by_id["dir:20260102-110000"]
    assert old["doc_name"] == "旧文档"
    assert old["created_at"] == "2026-01-02 11:00:00"
    assert old["source_path"] is None
    assert old["source_exists"] is False
    assert old["has_meta"] is False
    assert old["size_bytes"] == 5

    xml_rec = by_id["dir:20260101-100000"]
    assert xml_rec["ext"] == ".xml"
    assert xml_rec["doc_name"] == "兜底"
    assert xml_rec["size_bytes"] == 4

    root_rec = by_id["file:散落文档_内存快照.docx"]
    assert root_rec["doc_name"] == "散落文档"
    assert root_rec["created_at"].startswith("2026-01-05")
    assert root_rec["size_bytes"] == 7
    assert root_rec["source_path"] is None
    assert root_rec["has_meta"] is False


def test_list_backups_missing_root_returns_empty(tmp_path: Path) -> None:
    missing = tmp_path / "does_not_exist"
    assert _list_backups(missing) == {
        "backups": [],
        "summary": {"count": 0, "total_bytes": 0, "path": str(missing)},
    }


def test_write_snapshot_meta_and_meta_failure_does_not_break_backup(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    source = tmp_path / "源文档.docx"
    source.write_bytes(b"x")
    target = write_snapshot(_flat_opc(), doc_name="源文档.docx", backup_root=tmp_path, source_path=str(source))
    meta_path = target.parent / "meta.json"
    assert meta_path.is_file()
    meta = json.loads(meta_path.read_text(encoding="utf-8"))
    assert meta["version"] == 1
    assert meta["doc_name"] == "源文档.docx"
    assert meta["source_path"] == str(source)
    assert meta["file_name"] == target.name
    assert meta["file_size"] == target.stat().st_size
    assert len(meta["created_at"]) == 19
    assert meta_path.read_bytes()[:3] != b"\xef\xbb\xbf"

    real_write_text = Path.write_text

    def flaky_write_text(self: Path, data: str, *args, **kwargs):
        if self.name == "meta.json":
            raise OSError("模拟 meta 写入失败")
        return real_write_text(self, data, *args, **kwargs)

    monkeypatch.setattr(Path, "write_text", flaky_write_text)
    target2 = write_snapshot(_flat_opc(), doc_name="无元数据", backup_root=tmp_path, source_path=str(source))
    assert target2.is_file()
    assert not (target2.parent / "meta.json").exists()


@pytest.mark.skipif(sys.platform != "win32", reason="SHFILEOPSTRUCTW 仅 Windows 布局相关")
def test_shfileopstructw_win64_layout_and_aborted_field_reads_at_offset_36() -> None:
    struct = backup_manager._SHFILEOPSTRUCTW
    assert ctypes.sizeof(struct) == 56
    assert struct.fFlags.offset == 32
    assert struct.fAnyOperationsAborted.offset == 36
    assert struct.hNameMappings.offset == 40
    field_types = dict(struct._fields_)
    assert field_types["fAnyOperationsAborted"] is ctypes.c_int

    raw = ctypes.create_string_buffer(ctypes.sizeof(struct))
    ctypes.c_int.from_buffer(raw, 36).value = 1
    view = ctypes.cast(raw, ctypes.POINTER(struct)).contents
    assert bool(view.fAnyOperationsAborted) is True
    ctypes.c_int.from_buffer(raw, 36).value = 0
    assert bool(view.fAnyOperationsAborted) is False


def test_delete_backups_rejects_unknown_and_traversal_without_deleting(tmp_path: Path) -> None:
    root = tmp_path / "backups"
    keep_dir = _make_backup(root, "keep", "keep_内存快照.docx", b"keep")
    keep_file = root / "scattered_内存快照.docx"
    keep_file.write_bytes(b"keep-file")
    outside = tmp_path / "outside.docx"
    outside.write_bytes(b"outside")

    for bad_ids in (
        [],
        [""],
        ["dir:missing"],
        ["dir:../outside.docx"],
        ["file:../outside.docx"],
        ["dir:keep", "dir:not-exist"],
        "dir:keep",
    ):
        with pytest.raises(ValueError):
            delete_backups(root, bad_ids)  # type: ignore[arg-type]
    assert keep_dir.is_dir()
    assert keep_file.is_file()
    assert outside.is_file()


def test_delete_backups_removes_selected_group_and_keeps_neighbor(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    root = tmp_path / "backups"
    target_dir = _make_backup(root, "20260101-100000", "待删_内存快照.docx", b"a")
    neighbor_dir = _make_backup(root, "20260102-100000", "保留_内存快照.docx", b"b")
    scattered = root / "散落_内存快照.docx"
    scattered.write_bytes(b"c")

    calls: list[Path] = []

    def fake_recycle(path: Path) -> bool:
        calls.append(path)
        if path.is_dir():
            shutil.rmtree(path)
        else:
            path.unlink()
        return True

    monkeypatch.setattr(backup_manager, "_send_to_recycle_bin", fake_recycle)
    result = delete_backups(root, ["dir:20260101-100000", "file:散落_内存快照.docx"])
    assert result["ok"] is True
    assert result["deleted"] == 2
    assert result["failed"] == []
    assert len(calls) == 2
    assert not target_dir.exists()
    assert not scattered.exists()
    assert neighbor_dir.is_dir()
    assert result["summary"]["count"] == 1
    assert result["summary"]["total_bytes"] == 1
    assert [item["id"] for item in result["backups"]] == ["dir:20260102-100000"]


def test_delete_backups_falls_back_to_physical_delete_and_reports_permission_error(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    root = tmp_path / "backups"
    folder = _make_backup(root, "one", "一_内存快照.docx", b"1")
    monkeypatch.setattr(backup_manager, "_send_to_recycle_bin", lambda _path: False)
    result = delete_backups(root, ["dir:one"])
    assert result["deleted"] == 1
    assert result["failed"] == []
    assert not folder.exists()

    folder2 = _make_backup(root, "two", "二_内存快照.docx", b"2")
    monkeypatch.setattr(backup_manager, "_send_to_recycle_bin", lambda _path: False)

    def reject(_path: Path) -> None:
        raise PermissionError("in use")

    monkeypatch.setattr(backup_manager, "_physical_delete", reject)
    result2 = delete_backups(root, ["dir:two"])
    assert result2["ok"] is True
    assert result2["deleted"] == 0
    assert result2["failed"] == [
        {"id": "dir:two", "name": "二", "reason": "文件可能正被 Word/WPS 打开占用，请关闭后重试"}
    ]
    assert folder2.is_dir()
    assert result2["summary"]["count"] == 1


def test_open_and_reveal_functions_validate_and_pass_exact_arguments(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    root = tmp_path / "backups"
    source = tmp_path / "原文档 带空格.docx"
    source.write_bytes(b"source")
    folder = _make_backup(
        root,
        "20260101-100000",
        "目标 文件_内存快照.docx",
        b"doc",
        meta={"doc_name": "目标 文件", "source_path": str(source), "created_at": "2026-01-01T10:00:00"},
    )
    main_file = folder / "目标 文件_内存快照.docx"
    record_id = "dir:20260101-100000"

    popen_calls: list[list[str]] = []
    monkeypatch.setattr(backup_manager.subprocess, "Popen", lambda args, **kwargs: popen_calls.append(list(args)))

    assert reveal_backup(root, record_id)["ok"] is True
    assert popen_calls[-1] == ["explorer.exe", "/select," + str(main_file)]
    assert reveal_source_doc(root, record_id)["ok"] is True
    assert popen_calls[-1] == ["explorer.exe", "/select," + str(source)]

    start_calls: list[str] = []
    monkeypatch.setattr(os, "startfile", lambda path: start_calls.append(path), raising=False)
    assert open_backup(root, record_id)["ok"] is True
    assert start_calls == [str(main_file)]

    count = len(popen_calls)
    start_count = len(start_calls)
    assert reveal_backup(root, "dir:missing")["ok"] is False
    assert reveal_backup(root, "../evil")["ok"] is False
    assert open_backup(root, "file:missing.docx")["ok"] is False
    assert reveal_source_doc(root, "dir:missing")["ok"] is False
    assert len(popen_calls) == count
    assert len(start_calls) == start_count

    # 原文件被移动/删除时不调用外部程序
    source.unlink()
    res = reveal_source_doc(root, record_id)
    assert res == {"ok": False, "error": "原文件路径未记录或已被移动删除"}
    assert len(popen_calls) == count

    # 备份文件被删后不调用系统打开
    main_file.unlink()
    assert reveal_backup(root, record_id) == {"ok": False, "error": "备份文件已不存在，请刷新列表"}
    assert open_backup(root, record_id) == {"ok": False, "error": "备份文件已不存在，请刷新列表"}
    assert len(popen_calls) == count
    assert len(start_calls) == start_count


def test_api_backup_methods_and_settings_overview_use_same_count(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    monkeypatch.setenv("APPDATA", str(tmp_path / "roaming"))
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path / "local"))
    from app.main import Api
    from app.paths import backups_dir

    root = backups_dir()
    write_snapshot(_flat_opc(), doc_name="接口文档.docx", backup_root=root)
    _make_backup(root, "empty", "ignored.docx", b"", meta=None)
    # 空子目录应忽略；上面目录实际有文件
    (root / "truly_empty").mkdir(parents=True)

    api = Api()
    listed = api.list_backups()
    assert listed["ok"] is True
    assert listed["summary"]["count"] == 2
    assert len(listed["backups"]) == 2
    overview = api.get_settings_overview()
    assert overview["ok"] is True
    assert overview["backup"]["count"] == listed["summary"]["count"]
    assert overview["backup"]["total_bytes"] == listed["summary"]["total_bytes"]

    monkeypatch.setattr(backup_manager, "_send_to_recycle_bin", lambda _path: False)
    ids = [item["id"] for item in listed["backups"]]
    deleted = api.delete_backups(ids)
    assert deleted["ok"] is True
    assert deleted["deleted"] == 2
    assert api.get_settings_overview()["backup"]["count"] == 0
    assert api.delete_backups(["dir:missing"])["ok"] is False
