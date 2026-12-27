"""在真实 WPS 与 Microsoft Word 中验收 v0.2.3 实时引用链路。

用法（仓库根目录）：
    python scripts/live_office_regression.py --office wps
    python scripts/live_office_regression.py --office word
    python scripts/live_office_regression.py --office both --report C:/Temp/report.json

脚本只创建、操作并清理自己的临时文档和 Office 实例。若发现已有可交互的
Word/WPS 文档或 Word 进程，会拒绝执行，避免影响用户会话。
"""
from __future__ import annotations

import argparse
import hashlib
import io
import json
import os
import platform
import posixpath
import shutil
import subprocess
import sys
import tempfile
import time
import zipfile
from datetime import datetime
from pathlib import Path
from typing import Any, Callable

from lxml import etree

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from app.com.connect import (
    attach,
    com_apartment,
    hwnd_pid,
    kind as office_kind,
    list_open_docs,
    retry,
    start,
)
from app.com.doc import citation_ranges, para_text
from app.engine.apply_live import apply_to_open_doc
from app.engine.check import check_document
from app.engine.plan import compute_plan
from app.engine.snapshot import flat_opc_to_docx_bytes
from app.rules.citations import citation_spans
from app.rules.spec import load_preset
from tests.seed_fixtures import build_thesis_live_regression

W_NS = "http://schemas.openxmlformats.org/wordprocessingml/2006/main"
W = f"{{{W_NS}}}"
NS = {"w": W_NS}
R_NS = "http://schemas.openxmlformats.org/officeDocument/2006/relationships"
O_NS = "urn:schemas-microsoft-com:office:office"
O = f"{{{O_NS}}}"


def _safe(fn: Callable[[], Any], default: Any = None) -> Any:
    try:
        return fn()
    except Exception:
        return default


def _office_processes() -> list[dict[str, Any]]:
    command = (
        "$items = @(Get-CimInstance Win32_Process -Filter \"Name = 'WINWORD.EXE' OR Name = 'wps.exe'\" | "
        "ForEach-Object { $gp = Get-Process -Id $_.ProcessId -ErrorAction SilentlyContinue; "
        "[pscustomobject]@{ ProcessId=$_.ProcessId; ParentProcessId=$_.ParentProcessId; "
        "Name=$_.Name; Path=$_.ExecutablePath; CommandLine=$_.CommandLine; "
        "MainWindowHandle=if ($gp) { [int64]$gp.MainWindowHandle } else { 0 }; "
        "MainWindowTitle=if ($gp) { $gp.MainWindowTitle } else { '' } } }); "
        "ConvertTo-Json -InputObject $items -Compress"
    )
    proc = subprocess.run(
        ["powershell.exe", "-NoProfile", "-NonInteractive", "-Command", command],
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        timeout=20,
        check=False,
    )
    if proc.returncode != 0 or not proc.stdout.strip():
        return []
    data = json.loads(proc.stdout.lstrip("\ufeff"))
    if isinstance(data, dict):
        data = [data]
    return [item for item in data if isinstance(item, dict)]


def _process_summary(processes: list[dict[str, Any]]) -> list[dict[str, Any]]:
    return [
        {
            "pid": int(item.get("ProcessId") or 0),
            "parent_pid": int(item.get("ParentProcessId") or 0),
            "name": str(item.get("Name") or "").lower().removesuffix(".exe"),
            "path": str(item.get("Path") or ""),
            "command_line": str(item.get("CommandLine") or ""),
            "main_window_handle": int(item.get("MainWindowHandle") or 0),
            "main_window_title": str(item.get("MainWindowTitle") or ""),
        }
        for item in processes
    ]


def _file_version(path: str) -> str:
    if not path or not os.path.isfile(path):
        return ""
    try:
        import win32api

        info = win32api.GetFileVersionInfo(path, "\\")
        ms = int(info.get("FileVersionMS") or 0)
        ls = int(info.get("FileVersionLS") or 0)
        return f"{(ms >> 16) & 0xFFFF}.{ms & 0xFFFF}.{(ls >> 16) & 0xFFFF}.{ls & 0xFFFF}"
    except Exception:
        return ""


def _disk_fingerprint(path: Path) -> dict[str, Any]:
    stat = path.stat()
    return {
        "path": str(path),
        "size": stat.st_size,
        "mtime_ns": stat.st_mtime_ns,
        "sha256": hashlib.sha256(path.read_bytes()).hexdigest(),
    }


def _content_xml(doc: Any) -> str:
    return str(
        retry(
            lambda: doc.Content.WordOpenXML,
            timeout=30,
            action="读取文档内存 OOXML",
        )
        or ""
    )


def _snapshot_parts(xml_text: str) -> dict[str, bytes]:
    data = flat_opc_to_docx_bytes(xml_text)
    parts: dict[str, bytes] = {}
    with zipfile.ZipFile(io.BytesIO(data), "r") as archive:
        for name in archive.namelist():
            parts[name] = archive.read(name)
    return parts


def _canonical_xml(data: bytes) -> bytes | None:
    try:
        root = etree.fromstring(data, parser=etree.XMLParser(recover=False, huge_tree=True))
        return etree.tostring(root, method="c14n", exclusive=False, with_comments=False)
    except Exception:
        return None


def _strip_rsid_metadata(root: etree._Element) -> None:
    for node in root.iter():
        for attr in list(node.attrib):
            if etree.QName(attr).localname.lower().startswith("rsid"):
                del node.attrib[attr]
    for parent in list(root.iter()):
        for child in list(parent):
            if etree.QName(child).localname.lower() in ("rsid", "rsidroot", "rsids"):
                parent.remove(child)


def _strip_volatile_drawing_metadata(root: etree._Element) -> None:
    for node in root.iter():
        if node.tag == O + "shapedefaults":
            for attr in list(node.attrib):
                if etree.QName(attr).localname == "spidmax":
                    del node.attrib[attr]
        elif node.tag == O + "idmap":
            for attr in list(node.attrib):
                if etree.QName(attr).localname == "data":
                    del node.attrib[attr]
    for node in list(root):
        if node.tag != W + "hdrShapeDefaults":
            continue
        children = list(node)
        if len(children) != 1 or children[0].tag != O + "shapedefaults":
            continue
        shapedefaults = children[0]
        if list(shapedefaults):
            continue
        if all(etree.QName(attr).localname == "ext" for attr in shapedefaults.attrib):
            root.remove(node)


def _is_default_auxiliary_note_part(name: str, data: bytes) -> bool:
    if name not in ("word/footnotes.xml", "word/endnotes.xml"):
        return False
    root = etree.fromstring(data)
    tag = "footnote" if name.endswith("footnotes.xml") else "endnote"
    default_types = {"separator", "continuationSeparator", "continuationNotice"}
    for node in root.findall(f"{{{W_NS}}}{tag}"):
        if node.get(f"{{{W_NS}}}type") not in default_types:
            return False
    return True


def _rel_source_part(rels_name: str) -> str:
    if rels_name == "_rels/.rels":
        return ""
    if "/_rels/" in rels_name:
        directory, filename = rels_name.split("/_rels/", 1)
        return f"{directory}/{filename.removesuffix('.rels')}"
    return rels_name.removeprefix("_rels/").removesuffix(".rels")


def _resolve_rel_target(source_part: str, target: str) -> str:
    if target.startswith("/"):
        return target.lstrip("/")
    base = source_part.rsplit("/", 1)[0] if "/" in source_part else ""
    return posixpath.normpath(posixpath.join(base, target))


def _semantic_snapshot(xml_text: str) -> tuple[dict[str, bytes], list[str]]:
    parts = _snapshot_parts(xml_text)
    dropped = sorted(
        name for name, data in parts.items() if _is_default_auxiliary_note_part(name, data)
    )
    dropped_set = set(dropped)
    relationship_ids: dict[str, dict[str, tuple[str, str, str]]] = {}
    semantic: dict[str, bytes] = {}

    for name, data in parts.items():
        if not name.endswith(".rels") or name in dropped_set:
            continue
        source_part = _rel_source_part(name)
        root = etree.fromstring(data)
        id_map: dict[str, tuple[str, str, str]] = {}
        for rel in root.findall(
            "{http://schemas.openxmlformats.org/package/2006/relationships}Relationship"
        ):
            rel_type = str(rel.get("Type") or "")
            target = str(rel.get("Target") or "")
            mode = str(rel.get("TargetMode") or "")
            resolved = target if mode == "External" else _resolve_rel_target(source_part, target)
            if resolved in dropped_set:
                continue
            rel_id = str(rel.get("Id") or "")
            if rel_id:
                id_map[rel_id] = (rel_type, target, mode)
        relationship_ids[source_part] = id_map
        signature = json.dumps(
            sorted(id_map.values()),
            ensure_ascii=False,
            separators=(",", ":"),
        ).encode("utf-8")
        semantic[name] = signature

    for name, data in parts.items():
        if name in dropped_set or name.endswith(".rels"):
            continue
        if name == "[Content_Types].xml":
            root = etree.fromstring(data)
            for child in list(root):
                part_name = str(child.get("PartName") or "").lstrip("/")
                if part_name in dropped_set:
                    root.remove(child)
            semantic[name] = etree.tostring(root, method="c14n")
            continue
        if not name.endswith(".xml"):
            semantic[name] = data
            continue
        root = etree.fromstring(data)
        _strip_rsid_metadata(root)
        if name == "word/settings.xml":
            _strip_volatile_drawing_metadata(root)
            if "word/footnotes.xml" in dropped_set:
                for props in root.findall("w:footnotePr", NS):
                    children = list(props)
                    if all(
                        child.tag == W + "footnote" and child.get(W + "id") in ("-1", "0")
                        for child in children
                    ):
                        root.remove(props)
            if "word/endnotes.xml" in dropped_set:
                for props in root.findall("w:endnotePr", NS):
                    children = list(props)
                    if all(
                        child.tag == W + "endnote" and child.get(W + "id") in ("-1", "0")
                        for child in children
                    ):
                        root.remove(props)
        id_map = relationship_ids.get(name) or {}
        if id_map:
            for node in root.iter():
                for attr, value in list(node.attrib.items()):
                    if etree.QName(attr).namespace == R_NS and value in id_map:
                        node.set(attr, "|".join(id_map[value]))
        semantic[name] = etree.tostring(root, method="c14n")
    return semantic, dropped


def _compare_snapshots(before_xml: str, after_xml: str) -> dict[str, Any]:
    before_parts = _snapshot_parts(before_xml)
    after_parts = _snapshot_parts(after_xml)
    added = sorted(set(after_parts) - set(before_parts))
    removed = sorted(set(before_parts) - set(after_parts))
    raw_changed: list[str] = []
    canonical_changed: list[str] = []
    for name in sorted(set(before_parts) & set(after_parts)):
        if before_parts[name] == after_parts[name]:
            continue
        raw_changed.append(name)
        c_before = _canonical_xml(before_parts[name])
        c_after = _canonical_xml(after_parts[name])
        if c_before is None or c_after is None or c_before != c_after:
            canonical_changed.append(name)
    before_semantic, before_dropped = _semantic_snapshot(before_xml)
    after_semantic, after_dropped = _semantic_snapshot(after_xml)
    semantic_added = sorted(set(after_semantic) - set(before_semantic))
    semantic_removed = sorted(set(before_semantic) - set(after_semantic))
    semantic_changed = sorted(
        name
        for name in set(before_semantic) & set(after_semantic)
        if before_semantic[name] != after_semantic[name]
    )
    return {
        "raw_xml_identical": before_xml == after_xml,
        "added_parts": added,
        "removed_parts": removed,
        "raw_changed_parts": raw_changed,
        "canonical_changed_parts": canonical_changed,
        "same_part_set": not added and not removed,
        "zero_part_difference": not added and not removed and not canonical_changed,
        "semantic_added_parts": semantic_added,
        "semantic_removed_parts": semantic_removed,
        "semantic_changed_parts": semantic_changed,
        "semantic_ignored_default_aux_parts": {
            "before": before_dropped,
            "after": after_dropped,
        },
        "semantic_normalization": [
            "忽略 w:rsid* 修订会话元数据",
            "忽略仅含默认分隔符的空脚注/尾注部件及其默认 settings/关系",
            "关系 ID 按 (Type, Target, TargetMode) 归一化",
            "忽略 Word VML 形状 ID 计数器（w:hdrShapeDefaults、o:shapedefaults@spidmax、o:idmap@data）",
        ],
        "semantic_zero_part_difference": not semantic_added
        and not semantic_removed
        and not semantic_changed,
    }


def _doc_key_for_path(path: Path) -> str:
    target = os.path.normcase(os.path.abspath(path))
    for info in list_open_docs():
        full_name = str(info.get("full_name") or "")
        if full_name and os.path.normcase(os.path.abspath(full_name)) == target:
            return str(info["key"])
    return json.dumps([target], ensure_ascii=False)


def _doc_pid(doc: Any) -> int:
    try:
        return hwnd_pid(int(doc.ActiveWindow.Hwnd))
    except Exception:
        return 0


def _assert_own_document(doc: Any, path: Path) -> None:
    try:
        actual = str(doc.FullName or "")
    except Exception as exc:
        raise RuntimeError(f"无法确认当前文档路径，拒绝继续操作：{exc}") from exc
    expected = os.path.abspath(path)
    if not actual or os.path.normcase(os.path.abspath(actual)) != os.path.normcase(expected):
        raise RuntimeError(f"隔离校验失败：当前文档 {actual!r} 不是测试夹具 {expected!r}")


def _read_ref_fields(doc: Any) -> list[dict[str, Any]]:
    try:
        fields = doc.Fields
    except Exception:
        fields = doc.Content.Fields
    count = int(retry(lambda: fields.Count, timeout=10, action="读取域数量"))
    result: list[dict[str, Any]] = []
    for index in range(1, count + 1):
        try:
            field = fields(index)
            code = str(_safe(lambda f=field: f.Code.Text, "") or "")
            if "REF" not in code.upper() and "_RefLiveFirst" not in code:
                continue
            result_text = str(_safe(lambda f=field: f.Result.Text, "") or "")
            raw_super = _safe(lambda f=field: f.Result.Font.Superscript)
            result.append(
                {
                    "code": code,
                    "result": result_text,
                    "result_superscript_raw": raw_super,
                    "result_superscript": _is_superscript(raw_super),
                }
            )
        except Exception:
            continue
    return result


def _update_ref_fields(doc: Any) -> tuple[list[dict[str, Any]], list[str]]:
    errors: list[str] = []
    try:
        fields = doc.Fields
    except Exception:
        fields = doc.Content.Fields
    count = int(retry(lambda: fields.Count, timeout=10, action="读取域数量"))
    for index in range(1, count + 1):
        try:
            field = fields(index)
            code = str(_safe(lambda f=field: f.Code.Text, "") or "")
            if "REF" not in code.upper() and "_RefLiveFirst" not in code:
                continue
            retry(lambda f=field: f.Update(), timeout=20, action="更新 REF 域")
        except Exception as exc:
            errors.append(f"第 {index} 个域更新失败：{exc}")
    return _read_ref_fields(doc), errors


def _is_superscript(value: Any) -> bool:
    return value is True or value in (-1, 1)


def _find_paragraph(doc: Any, needle: str) -> Any | None:
    paragraphs = doc.Paragraphs
    total = int(paragraphs.Count)
    for index in range(1, total + 1):
        para = paragraphs(index)
        if needle in para_text(para):
            return para
    return None


def _ref_item_state(doc: Any, needle: str) -> dict[str, Any] | None:
    para = _find_paragraph(doc, needle)
    if para is None:
        return None
    range_obj = para.Range
    list_format = range_obj.ListFormat
    list_string = str(_safe(lambda: list_format.ListString, "") or "")
    list_type = _safe(lambda: int(list_format.ListType))
    number_format = None
    list_level_font_superscript = None
    template = _safe(lambda: list_format.ListTemplate)
    if template is not None:
        level = _safe(lambda: template.ListLevels(1))
        if level is not None:
            number_format = _safe(lambda: str(level.NumberFormat or ""))
            raw_level_super = _safe(lambda: level.Font.Superscript)
            list_level_font_superscript = (
                _is_superscript(raw_level_super) if raw_level_super is not None else None
            )
    paragraph_format = para.Format
    left_indent = float(_safe(lambda: paragraph_format.LeftIndent, 999999.0))
    first_line_indent = float(_safe(lambda: paragraph_format.FirstLineIndent, 999999.0))
    raw_font_super = _safe(lambda: range_obj.Font.Superscript)
    return {
        "text": para_text(para),
        "list_string": list_string,
        "list_type": list_type,
        "number_format": number_format,
        "left_indent_pt": round(left_indent, 3),
        "first_line_indent_pt": round(first_line_indent, 3),
        "left_indent_cm": round(left_indent * 2.54 / 72.0, 3),
        "hanging_indent_cm": round(abs(first_line_indent) * 2.54 / 72.0, 3),
        "font_superscript_raw": raw_font_super,
        "font_superscript": _is_superscript(raw_font_super),
        "list_level_font_superscript": list_level_font_superscript,
    }


def _citation_span_state(doc: Any, needle: str) -> dict[str, Any] | None:
    para = _find_paragraph(doc, needle)
    if para is None:
        return None
    rng = para.Range
    try:
        ranges = citation_ranges(doc, rng)
    except Exception as exc:
        return {"text": para_text(para), "error": str(exc), "spans": []}
    spans: list[dict[str, Any]] = []
    for start, end in ranges:
        try:
            sub = doc.Range(start, end)
            raw_super = sub.Font.Superscript
            spans.append(
                {
                    "text": str(sub.Text or ""),
                    "superscript_raw": raw_super,
                    "superscript": _is_superscript(raw_super),
                    "start": int(start),
                    "end": int(end),
                }
            )
        except Exception as exc:
            spans.append({"error": str(exc), "start": int(start), "end": int(end)})
    expected = [text for text in _expected_citations(para_text(para))]
    return {
        "text": para_text(para),
        "expected": expected,
        "spans": spans,
        "all_expected_found": [item.get("text") for item in spans] == expected,
        "all_superscript": bool(spans)
        and all(item.get("superscript") is True for item in spans)
        and [item.get("text") for item in spans] == expected,
    }


def _expected_citations(text: str) -> list[str]:
    return [text[start:end] for start, end in citation_spans(text)]


def _snapshot_paragraph_xml(xml_text: str, needle: str) -> dict[str, Any] | None:
    parts = _snapshot_parts(xml_text)
    root = etree.fromstring(parts["word/document.xml"])
    for paragraph in root.findall(".//w:body/w:p", NS):
        text = "".join(node.text or "" for node in paragraph.findall(".//w:t", NS))
        if needle not in text:
            continue
        superscript_runs: list[str] = []
        for run in paragraph.findall(".//w:r", NS):
            rpr = run.find("w:rPr", NS)
            vert = rpr.find("w:vertAlign", NS) if rpr is not None else None
            if vert is not None and vert.get(W + "val") == "superscript":
                run_text = "".join(
                    (child.text or "") if child.tag == W + "t" else "\t"
                    for child in run
                    if child.tag in (W + "t", W + "tab")
                )
                superscript_runs.append(run_text)
        instructions = "".join(node.text or "" for node in paragraph.findall(".//w:instrText", NS))
        return {
            "text": text,
            "superscript_runs": superscript_runs,
            "field_instructions": instructions,
        }
    return None


def _numbering_has_superscript(xml_text: str) -> bool | None:
    parts = _snapshot_parts(xml_text)
    raw = parts.get("word/numbering.xml")
    if raw is None:
        return None
    root = etree.fromstring(raw)
    return any(
        node.get(W + "val") == "superscript"
        for node in root.findall(".//w:rPr/w:vertAlign", NS)
    )


def _relevant_recheck_items(plan: dict[str, Any]) -> list[dict[str, Any]]:
    result: list[dict[str, Any]] = []
    for item in plan.get("items") or []:
        target = item.get("target") or {}
        if item.get("role") == "reference_item" and "auto_number" in target:
            result.append(
                {
                    "kind": "reference",
                    "para_index": item.get("para_index"),
                    "text": item.get("text_preview"),
                    "role": item.get("role"),
                    "action": item.get("action"),
                    "current": item.get("current"),
                    "target": target,
                    "diffs": item.get("diffs"),
                }
            )
        elif "citation_superscript" in target:
            result.append(
                {
                    "kind": "citation",
                    "para_index": item.get("para_index"),
                    "text": item.get("text_preview"),
                    "role": item.get("role"),
                    "action": item.get("action"),
                    "current": item.get("current"),
                    "target": target,
                    "diffs": item.get("diffs"),
                }
            )
    return result


def _wait_for_pids_to_exit(pids: list[int], timeout: float = 8.0) -> list[int]:
    deadline = time.monotonic() + timeout
    remained = set(pids)
    while remained and time.monotonic() < deadline:
        alive = {
            int(item.get("pid") or 0)
            for item in _process_summary(_office_processes())
        }
        remained &= alive
        if remained:
            time.sleep(0.25)
    return sorted(remained)


def _owned_descendant_pids(doc_pid: int, baseline_pids: set[int]) -> list[int]:
    if not doc_pid or doc_pid in baseline_pids:
        return []
    processes = _process_summary(_office_processes())
    owned = {doc_pid}
    changed = True
    while changed:
        changed = False
        for item in processes:
            pid = int(item.get("pid") or 0)
            parent_pid = int(item.get("parent_pid") or 0)
            if not pid or pid in baseline_pids or pid in owned:
                continue
            if parent_pid in owned:
                owned.add(pid)
                changed = True
    return sorted(owned)


def _force_stop_owned_tree(pid: int, baseline_pids: set[int]) -> bool:
    if not pid or pid in baseline_pids:
        return False
    proc = subprocess.run(
        ["taskkill.exe", "/PID", str(pid), "/T", "/F"],
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        timeout=20,
        check=False,
    )
    return proc.returncode == 0


def _security_reason(office: str, baseline_docs: list[dict[str, Any]], processes: list[dict[str, Any]]) -> str | None:
    if baseline_docs:
        names = "、".join(
            f"{item.get('kind')}:{item.get('name')}" for item in baseline_docs[:5]
        )
        return f"发现已有打开的 Word/WPS 文档（{names}），无法确认操作隔离，已拒绝执行"
    if office == "word":
        if any(str(item.get("name") or "").lower() == "winword" for item in processes):
            return "发现已有 WINWORD.EXE 进程，无法确认退出隔离，已拒绝执行"
    elif any(
        str(item.get("name") or "").lower() == "wps"
        and int(item.get("main_window_handle") or 0) != 0
        for item in processes
    ):
        return "发现已有带主窗口的 WPS 进程，无法确认退出隔离，已拒绝执行"
    return None


def _close_session(
    app: Any,
    doc: Any,
    doc_path: Path,
    doc_pid: int,
    baseline_pids: set[int],
) -> dict[str, Any]:
    details: dict[str, Any] = {
        "doc_pid": doc_pid,
        "doc_pid_existed_before": doc_pid in baseline_pids,
        "doc_close": "not_called",
        "app_quit": "not_called",
        "force_stopped_pids": [],
        "owned_pids_remaining": [],
    }
    if doc is not None:
        try:
            _assert_own_document(doc, doc_path)
            doc.Close(0)
            details["doc_close"] = "ok"
        except Exception as exc:
            details["doc_close"] = f"error: {exc}"
    try:
        if app is not None and (doc_pid not in baseline_pids or doc_pid == 0):
            app.Quit(0)
            details["app_quit"] = "ok"
        elif doc_pid in baseline_pids:
            details["app_quit"] = "skipped: reused existing WPS process"
    except Exception as exc:
        details["app_quit"] = f"error: {exc}"
    owned = _owned_descendant_pids(doc_pid, baseline_pids)
    remaining = _wait_for_pids_to_exit(owned)
    for pid in sorted(remaining, reverse=True):
        if _force_stop_owned_tree(pid, baseline_pids):
            details["force_stopped_pids"].append(pid)
    if remaining:
        remaining = _wait_for_pids_to_exit(remaining, timeout=5.0)
    details["owned_pids_remaining"] = remaining
    return details


def _office_version(app: Any, doc_pid: int, processes: list[dict[str, Any]]) -> dict[str, Any]:
    path = ""
    for item in processes or _office_processes():
        if int(item.get("ProcessId") or 0) == doc_pid:
            path = str(item.get("Path") or "")
            break
    if not path:
        for item in processes or _office_processes():
            name = str(item.get("Name") or "").lower().removesuffix(".exe")
            if name in ("winword", "wps"):
                path = str(item.get("Path") or "")
                break
    return {
        "com_name": str(_safe(lambda: app.Name, "") or ""),
        "com_version": str(_safe(lambda: app.Version, "") or ""),
        "com_build": str(_safe(lambda: app.Build, "") or ""),
        "app_path": str(_safe(lambda: app.Path, "") or ""),
        "process_path": path,
        "file_version": _file_version(path),
    }


def _verify_post_apply_copy(
    office: str,
    copy_path: Path,
    baseline_pids: set[int],
) -> dict[str, Any]:
    result: dict[str, Any] = {
        "executed": False,
        "path_exists": copy_path.is_file(),
    }
    if not copy_path.is_file():
        result["error"] = "应用后副本未生成，无法单独验证 REF 域更新"
        return result
    app = None
    doc = None
    doc_pid = 0
    apartment = com_apartment()
    apartment.__enter__()
    try:
        with com_apartment():
            app, doc = start(str(copy_path), expect_kind=office)
            _assert_own_document(doc, copy_path)
            doc_pid = _doc_pid(doc)
            result["before"] = _read_ref_fields(doc)
            try:
                doc.Activate()
            except Exception:
                pass
            after, errors = _update_ref_fields(doc)
            result["after"] = after
            result["errors"] = errors
            result["executed"] = True
            before = result["before"]
            result["pass"] = (
                not errors
                and len(before) == 1
                and _ref_code_valid(str(before[0].get("code") or ""))
                and "MERGEFORMAT" in str(before[0].get("code") or "").upper()
                and str(before[0].get("result") or "").strip() == "[1]"
                and before[0].get("result_superscript") is True
                and len(after) == 1
                and _ref_code_valid(after[0].get("code") or "")
                and "MERGEFORMAT" in str(after[0].get("code") or "").upper()
                and str(after[0].get("result") or "").strip() == "[1]"
                and after[0].get("result_superscript") is True
            )
    except Exception as exc:
        result["error"] = str(exc)
        result["pass"] = False
    finally:
        try:
            result["cleanup"] = _close_session(app, doc, copy_path, doc_pid, baseline_pids)
        finally:
            apartment.__exit__(None, None, None)
    return result


def _ref_code_valid(code: str) -> bool:
    upper = code.upper()
    return "REF" in upper and "_REFLIVEFIRST" in upper and "\\R" in upper and "\\H" in upper


def _ref_item_pass(state: dict[str, Any] | None, expected_label: str) -> bool:
    if not state:
        return False
    return (
        state.get("list_string") == expected_label
        and state.get("list_type") not in (None, 0)
        and state.get("number_format") == "[%1]"
        and abs(float(state.get("left_indent_cm") or 0) - 0.74) <= 0.03
        and abs(float(state.get("hanging_indent_cm") or 0) - 0.74) <= 0.03
        and float(state.get("first_line_indent_pt") or 0) < 0
    )


def _ref_item_restored(state: dict[str, Any] | None, expected_prefix: str) -> bool:
    if not state:
        return False
    return (
        str(state.get("text") or "").startswith(expected_prefix)
        and state.get("list_string") == ""
        and state.get("list_type") in (None, 0)
        and abs(float(state.get("left_indent_cm") or 0)) <= 0.03
        and abs(float(state.get("hanging_indent_cm") or 0)) <= 0.03
    )


def _citations_restored(state: dict[str, Any] | None) -> bool:
    if not state or not state.get("all_expected_found"):
        return False
    spans = state.get("spans") or []
    return bool(spans) and all(span.get("superscript") is False for span in spans)


def _normalize_field_code(code: str) -> str:
    return " ".join(str(code or "").split())


def _ref_fields_restored(
    current: list[dict[str, Any]],
    expected: list[dict[str, Any]],
) -> bool:
    if len(current) != len(expected) or not expected:
        return False
    for actual, original in zip(current, expected):
        if _normalize_field_code(actual.get("code") or "") != _normalize_field_code(
            original.get("code") or ""
        ):
            return False
        if str(actual.get("result") or "").strip() != str(
            original.get("result") or ""
        ).strip():
            return False
        if actual.get("result_superscript") is not original.get("result_superscript"):
            return False
    return True


def _single_undo(app: Any, doc: Any) -> tuple[Any, str]:
    for owner_name, owner in (("application", app), ("document", doc)):
        try:
            method = getattr(owner, "Undo", None)
        except Exception:
            method = None
        if callable(method):
            try:
                return method(), owner_name
            except TypeError:
                return method(1), owner_name
    raise RuntimeError("当前 Office 对象未提供 Undo 或 Application.Undo")


def _check_stage_pass(stage: dict[str, Any]) -> bool:
    after_check = stage.get("snapshot_after_check") or {}
    after_plan = stage.get("snapshot_after_plan") or {}
    allowed_cache_changes = {"word/fontTable.xml"}
    return bool(
        stage.get("saved_before_check")
        == stage.get("saved_after_check")
        == stage.get("saved_after_plan")
        and stage.get("disk_before")
        == stage.get("disk_after_check")
        == stage.get("disk_after_plan")
        and after_check.get("same_part_set")
        and after_plan.get("same_part_set")
        and set(after_check.get("semantic_changed_parts") or []) <= allowed_cache_changes
        and not after_check.get("semantic_added_parts")
        and not after_check.get("semantic_removed_parts")
        and set(after_plan.get("semantic_changed_parts") or []) <= allowed_cache_changes
        and not after_plan.get("semantic_added_parts")
        and not after_plan.get("semantic_removed_parts")
    )


def _semantic_restored(
    comparison: dict[str, Any],
    allowed_changed_parts: set[str] | None = None,
) -> bool:
    allowed = allowed_changed_parts or set()
    return bool(
        comparison.get("semantic_zero_part_difference")
        or (
            not comparison.get("semantic_added_parts")
            and not comparison.get("semantic_removed_parts")
            and set(comparison.get("semantic_changed_parts") or []) <= allowed
        )
    )


def _run_office(office: str) -> dict[str, Any]:
    result: dict[str, Any] = {
        "office": office,
        "executed": False,
        "pass": False,
        "acceptance": {},
    }
    baseline_processes = _office_processes()
    baseline_process_summary = _process_summary(baseline_processes)
    baseline_pids = {
        int(item.get("pid") or 0) for item in baseline_process_summary if item.get("pid")
    }
    with com_apartment():
        baseline_docs = list_open_docs()
    result["isolation"] = {
        "baseline_docs": baseline_docs,
        "baseline_processes": baseline_process_summary,
    }
    reason = _security_reason(office, baseline_docs, baseline_process_summary)
    if reason:
        result["error"] = reason
        return result

    temp_root = Path(tempfile.mkdtemp(prefix=f"wordfmt-live-{office}-"))
    result["temp_root"] = str(temp_root)
    fixture = temp_root / f"{office}_thesis_live_regression.docx"
    post_apply_copy = temp_root / f"{office}_post_apply_copy.docx"
    build_thesis_live_regression(fixture)
    disk_before = _disk_fingerprint(fixture)
    result["fixture"] = disk_before
    preset = load_preset("thesis_general")

    app = None
    doc = None
    doc_pid = 0
    apartment = com_apartment()
    apartment.__enter__()
    try:
        with com_apartment():
            app, doc = start(str(fixture), expect_kind=office)
            _assert_own_document(doc, fixture)
            doc_pid = _doc_pid(doc)
            post_start_processes = _office_processes()
            result["version"] = _office_version(app, doc_pid, post_start_processes)
            result["isolation"]["doc_pid"] = doc_pid
            result["isolation"]["doc_pid_created_by_script"] = doc_pid not in baseline_pids
            result["isolation"]["docs_after_start"] = list_open_docs()

            saved_initial = bool(retry(lambda: doc.Saved, timeout=5, action="读取初始保存状态"))
            initial_xml = _content_xml(doc)
            saved_before_check = bool(retry(lambda: doc.Saved, timeout=5, action="读取检查前保存状态"))
            disk_before_check = _disk_fingerprint(fixture)
            result["check_stage"] = {
                "saved_initial": saved_initial,
                "saved_before_check": saved_before_check,
                "disk_before": disk_before_check,
            }

            report = check_document(
                doc,
                preset,
                scope="all",
                doc_name=str(_safe(lambda: doc.Name, fixture.name) or fixture.name),
                kind=office_kind(app),
                app=app,
            )
            saved_after_check = bool(retry(lambda: doc.Saved, timeout=5, action="读取检查后保存状态"))
            disk_after_check = _disk_fingerprint(fixture)
            xml_after_check = _content_xml(doc)
            result["check_stage"].update(
                {
                    "saved_after_check": saved_after_check,
                    "saved_unchanged": saved_before_check == saved_after_check,
                    "disk_after_check": disk_after_check,
                    "disk_unchanged": disk_before_check == disk_after_check,
                    "snapshot_after_check": _compare_snapshots(initial_xml, xml_after_check),
                    "summary": report.get("summary"),
                    "warnings": report.get("warnings") or [],
                }
            )

            plan = compute_plan(doc, preset, scope="all", app=app)
            saved_after_plan = bool(retry(lambda: doc.Saved, timeout=5, action="读取计划后保存状态"))
            disk_after_plan = _disk_fingerprint(fixture)
            xml_after_plan = _content_xml(doc)
            result["check_stage"].update(
                {
                    "saved_after_plan": saved_after_plan,
                    "saved_unchanged_through_plan": saved_before_check == saved_after_plan,
                    "disk_after_plan": disk_after_plan,
                    "disk_unchanged_through_plan": disk_before_check == disk_after_plan,
                    "snapshot_after_plan": _compare_snapshots(initial_xml, xml_after_plan),
                    "plan_summary": plan.get("summary"),
                }
            )
            doc_key = _doc_key_for_path(fixture)
            result["doc_key"] = doc_key
            initial_text = str(_safe(lambda: doc.Content.Text, "") or "")
            fields_before_apply = _read_ref_fields(doc)
            result["before_apply_state"] = {
                "content_text": initial_text,
                "ref_fields": fields_before_apply,
            }

            apply_result = apply_to_open_doc(
                doc_key,
                preset,
                scope="all",
                plan_result=plan,
                doc_name=fixture.name,
                backup_root=temp_root / "backups",
            )
            result["apply"] = apply_result
            app, doc = attach(doc_key)
            _assert_own_document(doc, fixture)
            saved_after_apply = bool(retry(lambda: doc.Saved, timeout=5, action="读取应用后保存状态"))
            xml_after_apply = _content_xml(doc)
            result["saved_after_apply"] = saved_after_apply

            first_ref = _ref_item_state(doc, "张三. 实时引用链路研究")
            second_ref = _ref_item_state(doc, "李四. Office 交叉引用实践")
            ref_xml_first = _snapshot_paragraph_xml(xml_after_apply, "张三. 实时引用链路研究")
            ref_xml_second = _snapshot_paragraph_xml(xml_after_apply, "李四. Office 交叉引用实践")
            fields_after_apply = _read_ref_fields(doc)
            cx1 = _citation_span_state(doc, "已有研究")
            cx2 = _citation_span_state(doc, "交叉引用测试")
            recheck_plan = compute_plan(doc, preset, scope="all", app=app)
            recheck_items = _relevant_recheck_items(recheck_plan)
            recheck_ok = bool(recheck_items) and all(
                item.get("action") != "apply" and not (item.get("diffs") or [])
                for item in recheck_items
            )

            ref_list_pass = _ref_item_pass(first_ref, "[1]") and _ref_item_pass(second_ref, "[2]")
            hanging_pass = bool(
                first_ref
                and second_ref
                and abs(float(first_ref.get("left_indent_cm") or 0) - 0.74) <= 0.03
                and abs(float(first_ref.get("hanging_indent_cm") or 0) - 0.74) <= 0.03
                and abs(float(second_ref.get("left_indent_cm") or 0) - 0.74) <= 0.03
                and abs(float(second_ref.get("hanging_indent_cm") or 0) - 0.74) <= 0.03
            )
            citations_pass = bool(
                cx1
                and cx2
                and cx1.get("all_superscript")
                and cx2.get("all_superscript")
            )
            ref_field_pass = (
                len(fields_after_apply) == 1
                and _ref_code_valid(str(fields_after_apply[0].get("code") or ""))
                and "MERGEFORMAT" in str(fields_after_apply[0].get("code") or "").upper()
                and str(fields_after_apply[0].get("result") or "").strip() == "[1]"
                and fields_after_apply[0].get("result_superscript") is True
            )
            references_not_superscript = bool(
                first_ref
                and second_ref
                and not first_ref.get("font_superscript")
                and not second_ref.get("font_superscript")
                and first_ref.get("list_level_font_superscript") is not True
                and second_ref.get("list_level_font_superscript") is not True
                and ref_xml_first is not None
                and not ref_xml_first.get("superscript_runs")
                and ref_xml_second is not None
                and not ref_xml_second.get("superscript_runs")
                and _numbering_has_superscript(xml_after_apply) is not True
            )
            result["accepted_state"] = {
                "references": [first_ref, second_ref],
                "reference_xml": [ref_xml_first, ref_xml_second],
                "numbering_has_superscript": _numbering_has_superscript(xml_after_apply),
                "citation_paragraphs": [cx1, cx2],
                "ref_fields": fields_after_apply,
                "recheck_items": recheck_items,
            }
            result["acceptance"].update(
                {
                    "automatic_numbering": {"pass": ref_list_pass, "detail": [first_ref, second_ref]},
                    "hanging_indent_074cm": {"pass": hanging_pass, "detail": [first_ref, second_ref]},
                    "citation_superscript": {"pass": citations_pass, "detail": [cx1, cx2]},
                    "ref_field_preserved": {"pass": ref_field_pass, "detail": fields_after_apply},
                    "reference_not_superscript": {
                        "pass": references_not_superscript,
                        "detail": {
                            "reference_xml": [ref_xml_first, ref_xml_second],
                            "numbering_has_superscript": _numbering_has_superscript(xml_after_apply),
                        },
                    },
                    "post_apply_recheck": {"pass": recheck_ok, "detail": recheck_items},
                }
            )

            copy_error = None
            try:
                post_apply_copy.write_bytes(flat_opc_to_docx_bytes(xml_after_apply))
            except Exception as exc:
                copy_error = str(exc)
            result["post_apply_copy"] = {
                "path": str(post_apply_copy),
                "exists": post_apply_copy.is_file(),
                "method": "应用后 Content.WordOpenXML 快照",
                "error": copy_error,
            }

            undo_result: Any = None
            undo_api: str | None = None
            undo_error: str | None = None
            try:
                retry(lambda: doc.Activate(), timeout=10, action="激活待撤销文档")
                undo_result, undo_api = retry(
                    lambda: _single_undo(app, doc),
                    timeout=20,
                    action="执行一次撤销",
                )
            except Exception as exc:
                undo_error = str(exc)
            time.sleep(0.3)
            saved_after_undo = bool(_safe(lambda: doc.Saved, False))
            if undo_error is None:
                try:
                    app, doc = attach(doc_key)
                    _assert_own_document(doc, fixture)
                except Exception as exc:
                    undo_error = str(exc)
            text_after_undo = str(_safe(lambda: doc.Content.Text, "") or "")
            fields_after_undo = _read_ref_fields(doc)
            first_ref_undo = _ref_item_state(doc, "张三. 实时引用链路研究")
            second_ref_undo = _ref_item_state(doc, "李四. Office 交叉引用实践")
            cx1_undo = _citation_span_state(doc, "已有研究")
            cx2_undo = _citation_span_state(doc, "交叉引用测试")
            xml_after_undo = _content_xml(doc)
            disk_after = _disk_fingerprint(fixture)
            undo_compare = _compare_snapshots(xml_after_plan, xml_after_undo)
            undo_compare_initial = _compare_snapshots(initial_xml, xml_after_undo)
            undo_text_restored = text_after_undo == initial_text
            undo_fields_restored = _ref_fields_restored(
                fields_after_undo, fields_before_apply
            )
            undo_references_restored = _ref_item_restored(
                first_ref_undo, "[1] 张三. 实时引用链路研究"
            ) and _ref_item_restored(second_ref_undo, "[2] 李四. Office 交叉引用实践")
            undo_citations_restored = _citations_restored(
                cx1_undo
            ) and _citations_restored(cx2_undo)
            undo_semantic_restored = _semantic_restored(undo_compare)
            undo_initial_semantic_restored = _semantic_restored(
                undo_compare_initial, {"word/fontTable.xml"}
            )
            result["undo"] = {
                "undo_result": undo_result,
                "undo_api": undo_api,
                "undo_error": undo_error,
                "saved_after_undo": saved_after_undo,
                "saved_after_undo_matches_initial": saved_after_undo == saved_initial,
                "disk_after": disk_after,
                "disk_unchanged": disk_after == disk_before,
                "snapshot_compare": undo_compare,
                "initial_snapshot_compare": undo_compare_initial,
                "text_restored": undo_text_restored,
                "ref_fields_restored": undo_fields_restored,
                "references_restored": undo_references_restored,
                "citations_restored": undo_citations_restored,
                "semantic_content_restored": undo_semantic_restored,
                "semantic_initial_restored": undo_initial_semantic_restored,
                "restored_state": {
                    "content_text": text_after_undo,
                    "ref_fields": fields_after_undo,
                    "references": [first_ref_undo, second_ref_undo],
                    "citation_paragraphs": [cx1_undo, cx2_undo],
                },
                "pass_rule": (
                    "一次撤销后，相对应用前快照的语义 OOXML 零差异、相对初始快照仅允许 "
                    "word/fontTable.xml 惰性缓存差异；正文文本、REF 域、参考文献编号/缩进和"
                    "引用上标均恢复；磁盘文件全程未改写。Word 原始字节中的 rsid、默认空"
                    "脚注/尾注部件、关系 ID 与 VML 形状 ID 计数器变化单独保留在 "
                    "snapshot_compare 中；语义归一化项见 semantic_normalization。"
                ),
                "pass": undo_error is None
                and undo_semantic_restored
                and undo_initial_semantic_restored
                and undo_text_restored
                and undo_fields_restored
                and undo_references_restored
                and undo_citations_restored
                and disk_after == disk_before,
            }
            result["acceptance"]["single_undo_full_rollback"] = {
                "pass": result["undo"]["pass"],
                "detail": result["undo"],
            }
            result["acceptance"]["check_zero_side_effect"] = {
                "pass": _check_stage_pass(result["check_stage"]),
                "detail": {
                    "saved_before": saved_before_check,
                    "saved_after_check": saved_after_check,
                    "saved_after_plan": saved_after_plan,
                    "disk_unchanged": disk_before_check == disk_after_check == disk_after_plan,
                    "snapshot_after_check": result["check_stage"]["snapshot_after_check"],
                    "snapshot_after_plan": result["check_stage"]["snapshot_after_plan"],
                    "pass_rule": (
                        "Saved/磁盘不变、无部件增删；word/document.xml 语义内容不变"
                        "（忽略 rsid）；WPS 字体表惰性缓存与 Word rsid 原始差异单独记录"
                    ),
                },
            }
            result["executed"] = True
    except Exception as exc:
        result["error"] = str(exc)
        result["error_type"] = type(exc).__name__
    finally:
        try:
            result["cleanup_main"] = _close_session(
                app, doc, fixture, doc_pid, baseline_pids
            )
        finally:
            apartment.__exit__(None, None, None)

    if result.get("post_apply_copy", {}).get("exists"):
        result["ref_field_update_copy"] = _verify_post_apply_copy(
            office, post_apply_copy, baseline_pids
        )
        result["acceptance"]["ref_field_updateable"] = {
            "pass": bool(result["ref_field_update_copy"].get("pass")),
            "detail": result["ref_field_update_copy"],
        }
    else:
        result["acceptance"]["ref_field_updateable"] = {
            "pass": False,
            "detail": {"executed": False, "reason": "应用后副本未生成"},
        }

    with com_apartment():
        final_docs = list_open_docs()
    final_processes = _process_summary(_office_processes())
    final_pids = {int(item.get("pid") or 0) for item in final_processes}
    baseline_missing = sorted(pid for pid in baseline_pids if pid not in final_pids)
    result["final_state"] = {
        "open_docs": final_docs,
        "baseline_processes_missing": baseline_missing,
        "baseline_processes_preserved": not baseline_missing,
        "baseline_docs_restored": final_docs == baseline_docs,
    }

    acceptance_keys = (
        "automatic_numbering",
        "hanging_indent_074cm",
        "citation_superscript",
        "ref_field_preserved",
        "reference_not_superscript",
        "single_undo_full_rollback",
        "check_zero_side_effect",
        "ref_field_updateable",
        "post_apply_recheck",
    )
    result["pass"] = bool(
        result.get("executed")
        and result.get("error") is None
        and all(bool((result["acceptance"].get(key) or {}).get("pass")) for key in acceptance_keys)
        and result["final_state"]["baseline_docs_restored"]
        and result["final_state"]["baseline_processes_preserved"]
        and not result["cleanup_main"].get("owned_pids_remaining")
        and not (result.get("ref_field_update_copy", {}).get("cleanup") or {}).get(
            "owned_pids_remaining"
        )
    )
    for _ in range(5):
        shutil.rmtree(temp_root, ignore_errors=True)
        if not temp_root.exists():
            break
        time.sleep(0.2)
    result["temp_cleanup"] = {
        "path": str(temp_root),
        "removed": not temp_root.exists(),
    }
    result["pass"] = bool(result["pass"] and result["temp_cleanup"]["removed"])
    return result


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--office",
        choices=("wps", "word", "both"),
        default="both",
        help="要验收的 Office 类型（默认 both）",
    )
    parser.add_argument("--report", help="可选：将完整 JSON 结果写入指定路径")
    args = parser.parse_args(argv)

    offices = ("wps", "word") if args.office == "both" else (args.office,)
    report: dict[str, Any] = {
        "generated_at": datetime.now().astimezone().isoformat(timespec="seconds"),
        "platform": platform.platform(),
        "results": [_run_office(office) for office in offices],
    }
    report["pass"] = all(item.get("pass") for item in report["results"])
    rendered = json.dumps(report, ensure_ascii=False, indent=2)
    if args.report:
        target = Path(args.report).expanduser().resolve()
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(rendered, encoding="utf-8")
    print(rendered)
    return 0 if report["pass"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
