from __future__ import annotations

import copy
import ctypes
import json
import os
import uuid
from datetime import datetime
from pathlib import Path
from typing import Any, Iterable

from lxml import etree

from app.engine.docx_edit import (
    _apply_citation_superscript,
    _apply_headers_footers,
    _apply_keyword_runs,
    _apply_page_setup,
    _apply_paragraph_target,
    _apply_table_format,
    _inspect_header_footer_changes,
    _inspect_page_changes,
    _strip_reference_prefix,
    _table_issues,
)
from app.engine.docx_package import (
    DocxPackage,
    NumberingManager,
    PackageXml,
    WPS_PRIVATE_WARNING,
    _detect_wps_extensions,
    _parse_numbering_formats,
    _read_xml_part,
)
from app.engine.docx_read import _analyze_document
from app.engine.docx_style import StyleResolver
from app.engine.apply_intent import (
    header_footer_intent,
    paragraph_font_size,
    paragraph_intents,
    reference_numbering_intents,
    table_intent,
)
from app.engine.docx_xml import FileApplyError, _norm_path, _xml_bytes
from app.engine.plan import SCOPES, build_plan_items
from app.rules.roles import ReferenceSectionTracker, is_reference_title
from app.rules.spec import (
    ROLE_LABELS,
    installed_fonts_from_registry,
    load_preset,
    resolve_fonts,
    validate_preset,
)

OUTPUT_DIR_NAME = "_格式化"
REPORT_FILE_NAME = "检查报告.json"

def normalize_open_paths(open_paths: Iterable[Any] | None) -> set[str]:
    if open_paths is None:
        return set()
    result: set[str] = set()
    for item in open_paths:
        if isinstance(item, dict):
            for key in ("full_name", "path"):
                value = item.get(key)
                if isinstance(value, str) and value.strip():
                    result.add(_norm_path(value))
            raw_key = item.get("key")
            if isinstance(raw_key, str) and raw_key.startswith("["):
                try:
                    parsed = json.loads(raw_key)
                    if isinstance(parsed, list) and parsed and isinstance(parsed[0], str) and parsed[0].strip():
                        result.add(_norm_path(parsed[0]))
                except (TypeError, ValueError, json.JSONDecodeError):
                    pass
        elif isinstance(item, (str, os.PathLike)):
            value = os.fspath(item)
            if value.strip():
                result.add(_norm_path(value))
    return result


def is_file_in_use(path: str | os.PathLike[str], open_paths: Iterable[Any] | None) -> bool:
    return _norm_path(path) in normalize_open_paths(open_paths)


def collect_open_paths() -> tuple[set[str], list[str]]:
    try:
        from app.com.connect import com_apartment, list_open_docs

        with com_apartment():
            docs = list_open_docs()
        return normalize_open_paths(docs), []
    except Exception as exc:
        return set(), [f"读取已打开文档列表失败，占用检测仅使用文件锁探测：{exc}"]


def _probe_windows_locked(path: Path) -> bool:
    if os.name != "nt":
        return False
    from ctypes import wintypes

    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    create_file = kernel32.CreateFileW
    create_file.argtypes = [
        wintypes.LPCWSTR,
        wintypes.DWORD,
        wintypes.DWORD,
        wintypes.LPVOID,
        wintypes.DWORD,
        wintypes.DWORD,
        wintypes.HANDLE,
    ]
    create_file.restype = wintypes.HANDLE
    close_handle = kernel32.CloseHandle
    close_handle.argtypes = [wintypes.HANDLE]
    close_handle.restype = wintypes.BOOL

    generic_read = 0x80000000
    share_read_write = 0x00000001 | 0x00000002
    open_existing = 3
    file_attribute_normal = 0x00000080
    invalid_handle = wintypes.HANDLE(-1).value
    handle = create_file(
        str(path),
        generic_read,
        share_read_write,
        None,
        open_existing,
        file_attribute_normal,
        None,
    )
    if handle == invalid_handle:
        return ctypes.get_last_error() in (32, 33)
    close_handle(handle)
    return False


def _scan_docx_files(src_root: Path, out_root: Path) -> dict[str, Any]:
    ignored = {
        "temporary": 0,
        "doc": 0,
        "docm": 0,
        "other_non_docx": 0,
    }
    ignored_items: list[dict[str, str]] = []
    files: list[tuple[Path, Path]] = []
    excluded_out = _norm_path(out_root)
    for dirpath, dirnames, filenames in os.walk(src_root, topdown=True, followlinks=False):
        current = Path(dirpath)
        kept_dirs: list[str] = []
        for dirname in sorted(dirnames, key=str.casefold):
            candidate = current / dirname
            if dirname.casefold() == OUTPUT_DIR_NAME.casefold():
                continue
            if _norm_path(candidate) == excluded_out:
                continue
            kept_dirs.append(dirname)
        dirnames[:] = kept_dirs

        for filename in sorted(filenames, key=str.casefold):
            path = current / filename
            rel = path.relative_to(src_root)
            if filename.startswith("~$"):
                ignored["temporary"] += 1
                ignored_items.append({"file": str(rel), "reason": "~$ 临时文件"})
                continue
            suffix = path.suffix.casefold()
            if suffix == ".docx":
                files.append((path, rel))
            elif suffix == ".doc":
                ignored["doc"] += 1
                ignored_items.append({"file": str(rel), "reason": ".doc 旧格式不支持，仅处理 .docx"})
            elif suffix == ".docm":
                ignored["docm"] += 1
                ignored_items.append({"file": str(rel), "reason": ".docm 含宏，不处理"})
            else:
                ignored["other_non_docx"] += 1
    return {"files": files, "ignored": ignored, "ignored_items": ignored_items}


def _is_cancelled(cancel_event: Any) -> bool:
    if cancel_event is None:
        return False
    if isinstance(cancel_event, bool):
        return cancel_event
    is_set = getattr(cancel_event, "is_set", None)
    if callable(is_set):
        return bool(is_set())
    if callable(cancel_event):
        return bool(cancel_event())
    return bool(cancel_event)


def _reference_item_overrides(
    infos: list[dict[str, Any]],
    preset: dict[str, Any],
) -> dict[int, str]:
    role_spec = (preset.get("roles") or {}).get("reference_item") or {}
    numbering = role_spec.get("numbering") if isinstance(role_spec, dict) else None
    if not isinstance(numbering, dict):
        return {}
    level_text = str(numbering.get("format") or "")
    if not level_text:
        return {}

    overrides: dict[int, str] = {}
    reference_tracker = ReferenceSectionTracker(ignore_in_table=True)
    for info in infos:
        if info.get("in_table"):
            continue
        raw = str(info.get("text") or "")
        text = raw.strip()
        current = info.get("current") or {}
        if is_reference_title(raw):
            reference_tracker.feed(raw)
            continue
        in_references, _ = reference_tracker.feed(
            raw,
            style_name=str(info.get("style_name") or ""),
            outline_level=current.get("outline_level"),
        )
        if not in_references or not text:
            continue
        if current.get("auto_number") == level_text:
            try:
                overrides[int(info["para_index"])] = "reference_item"
            except (KeyError, TypeError, ValueError):
                continue
    return overrides


def _noncompliant_entries(plan_result: dict[str, Any]) -> list[dict[str, Any]]:
    return [
        {
            "para_index": item["para_index"],
            "role": item["role"],
            "role_label": ROLE_LABELS.get(item["role"], item["role"]),
            "text_preview": item["text_preview"],
            "diffs": list(item.get("diffs") or []),
            "uncertain": bool(item.get("uncertain")),
        }
        for item in plan_result["items"]
        if item.get("action") == "apply"
    ]


def _uncertain_entries(plan_result: dict[str, Any]) -> list[dict[str, Any]]:
    return [
        {
            "para_index": item["para_index"],
            "role": item["role"],
            "role_label": ROLE_LABELS.get(item["role"], item["role"]),
            "text_preview": item["text_preview"],
            "reason": item.get("reason", ""),
        }
        for item in plan_result["items"]
        if item.get("uncertain")
    ]


def _analyze_file(
    source: Path,
    preset: dict[str, Any],
    scope: str,
) -> tuple[DocxPackage, PackageXml, etree._Element, list[dict[str, Any]], list[etree._Element], list[etree._Element], dict[str, Any], list[str]]:
    pkg = DocxPackage(source)
    try:
        document_root = _read_xml_part(pkg, "word/document.xml")
        styles_root = _read_xml_part(pkg, "word/styles.xml") if pkg.has("word/styles.xml") else None
        resolver = StyleResolver(styles_root)
        numbering = (
            _parse_numbering_formats(_read_xml_part(pkg, "word/numbering.xml"))
            if pkg.has("word/numbering.xml")
            else {}
        )
        infos, paragraphs, tables = _analyze_document(document_root, resolver, numbering=numbering)
        plan_result = build_plan_items(
            infos,
            preset,
            scope=scope,
            overrides=_reference_item_overrides(infos, preset),
        )
        warnings = [WPS_PRIVATE_WARNING] if _detect_wps_extensions(pkg) else []
        return pkg, PackageXml(pkg), document_root, infos, paragraphs, tables, plan_result, warnings
    except Exception:
        pkg.close()
        raise


def _process_apply_file(
    source: Path,
    output_path: Path,
    preset: dict[str, Any],
    scope: str,
    font_warnings: list[str],
) -> dict[str, Any]:
    pkg, editor, doc_root, infos, paragraphs, tables, plan_result, file_warnings = _analyze_file(
        source, preset, scope
    )
    warnings = list(dict.fromkeys(font_warnings + file_warnings))
    try:
        resolver = StyleResolver(
            _read_xml_part(pkg, "word/styles.xml") if pkg.has("word/styles.xml") else None
        )
        document_dirty = False
        modified_paras = 0
        modified_tables = 0
        hf_intent = header_footer_intent(preset, scope)
        table_spec = table_intent(preset, scope)

        reference_numbering: dict[str, Any] | None = None
        numbering_blocks = reference_numbering_intents(plan_result, preset)
        if numbering_blocks:
            block = numbering_blocks[0]
            left_cm = block["left_cm"] if block["has_left_cm"] else block["role_left_cm"]
            hanging_cm = block["hanging_cm"] if block["has_hanging_cm"] else block["role_hanging_cm"]
            reference_numbering = {
                "level_text": block["level_text"],
                "start": block["start"],
                "left_cm": float(left_cm or 0.0),
                "hanging_cm": float(hanging_cm or 0.0),
            }

        reference_num_id: int | None = None
        if reference_numbering is not None:
            reference_num_id = NumberingManager(pkg, editor).ensure_numbering(
                reference_numbering["level_text"],
                start=reference_numbering["start"],
                left_cm=reference_numbering["left_cm"],
                hanging_cm=reference_numbering["hanging_cm"],
            )

        for intent in paragraph_intents(plan_result, preset, scope):
            idx = intent["para_index"]
            info = infos[idx - 1]
            paragraph = paragraphs[idx - 1]
            item_target = intent["target"]
            role = intent["role"]
            style_id = None
            if scope == "all" and not info.get("in_table") and intent.get("apply_style", True):
                style_id = resolver.find_paragraph_style_id(intent["style_role"], intent["style_name"])
            numbering_ok = _apply_paragraph_target(
                paragraph,
                item_target,
                style_id,
                paragraph_font_size(item_target, info.get("current") or {}),
                num_id=reference_num_id if intent["is_auto_reference"] else None,
            )
            policy = intent["reference_prefix"]
            if (
                intent["is_auto_reference"]
                and numbering_ok
                and reference_num_id is not None
                and policy is not None
            ):
                _strip_reference_prefix(paragraph, allow_numeric=policy["allow_numeric"])
            kw_cfg = intent["keyword_spans"]
            if kw_cfg and scope in ("all", "font"):
                try:
                    _apply_keyword_runs(paragraph, kw_cfg["spans"], int(kw_cfg.get("label_chars") or 0))
                except Exception:
                    pass
            if (
                intent["citation_superscript"]
                and scope in ("all", "font")
                and role != "reference_continuation"
            ):
                _apply_citation_superscript(paragraph)
            document_dirty = True
            if intent["action"] == "apply":
                modified_paras += 1

        if table_spec and tables:
            for table in tables:
                if _table_issues(table, table_spec):
                    modified_tables += 1
                if _apply_table_format(table, table_spec):
                    document_dirty = True

        if hf_intent["page_setup"]:
            if _apply_page_setup(doc_root, hf_intent["page"]):
                document_dirty = True

        if hf_intent["process_header_footer"]:
            _, hf_dirty = _apply_headers_footers(pkg, editor, doc_root, hf_intent)
            document_dirty = document_dirty or hf_dirty

        editor.flush()
        if document_dirty:
            pkg.set_part("word/document.xml", _xml_bytes(doc_root))
        pkg.write_to(output_path)
        return {
            "file": source.name,
            "relative_path": "",
            "source_path": str(source),
            "output_path": str(output_path),
            "status": "done",
            "modified_paras": modified_paras,
            "modified_tables": modified_tables,
            "warnings": warnings,
        }
    finally:
        pkg.close()


def _process_check_file(
    source: Path,
    relative_path: str,
    preset: dict[str, Any],
    scope: str,
    font_warnings: list[str],
) -> dict[str, Any]:
    pkg, editor, doc_root, infos, paragraphs, tables, plan_result, file_warnings = _analyze_file(
        source, preset, scope
    )
    warnings = list(dict.fromkeys(font_warnings + file_warnings))
    try:
        noncompliant = _noncompliant_entries(plan_result)
        uncertain = _uncertain_entries(plan_result)
        hf_intent = header_footer_intent(preset, scope)
        table_spec = table_intent(preset, scope)
        extra_changes = _inspect_page_changes(doc_root, hf_intent["page"]) if scope == "all" else []
        if hf_intent["process_header_footer"]:
            extra_changes.extend(_inspect_header_footer_changes(pkg, editor, doc_root, hf_intent))
        table_diffs: list[str] = []
        if table_spec:
            for index, table in enumerate(tables, start=1):
                issues = _table_issues(table, table_spec)
                if issues:
                    table_diffs.append(f"第 {index} 张表格：" + "；".join(issues))
        summary = {
            "para_total": int(plan_result["summary"]["para_total"]),
            "noncompliant_paras": len(noncompliant),
            "already_ok": int(plan_result["summary"]["already_ok"]),
            "uncertain_paras": len(uncertain),
            "tables_total": len(tables),
            "noncompliant_tables": len(table_diffs),
        }
        return {
            "file": relative_path,
            "relative_path": relative_path,
            "source_path": str(source),
            "output_path": None,
            "status": "done",
            "warnings": warnings,
            "check": {
                "doc_name": relative_path,
                "scope": scope,
                "summary": summary,
                "noncompliant": noncompliant,
                "uncertain": uncertain,
                "table_diffs": table_diffs,
                "extra_changes": list(dict.fromkeys(extra_changes)),
                "warnings": warnings,
            },
        }
    finally:
        pkg.close()


def _write_json_atomic(path: Path, data: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(f".{path.name}.{uuid.uuid4().hex}.tmp")
    try:
        tmp.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
        os.replace(tmp, path)
    finally:
        if tmp.exists():
            tmp.unlink(missing_ok=True)


def _validate_paths(src_dir: str | Path, out_dir: str | Path | None) -> tuple[Path, Path]:
    src = Path(src_dir).expanduser().resolve()
    if not src.exists():
        raise ValueError(f"源目录不存在：{src}")
    if not src.is_dir():
        raise ValueError(f"源路径不是文件夹：{src}")
    if out_dir is None:
        out = (src / OUTPUT_DIR_NAME).resolve()
    else:
        candidate = Path(out_dir).expanduser()
        out = (candidate if candidate.is_absolute() else src / candidate).resolve()
    try:
        common = os.path.commonpath([_norm_path(src), _norm_path(out)])
    except ValueError:
        common = ""
    if _norm_path(out) == _norm_path(src) or common == _norm_path(out):
        raise ValueError("输出目录不能是源目录或其上级目录，避免覆盖源文件")
    return src, out


def process_batch(
    src_dir: str | Path,
    preset: dict[str, Any] | str | Path,
    mode: str = "apply",
    scope: str = "all",
    open_paths: Iterable[Any] | None = None,
    cancel_event: Any = None,
    progress_cb: Any = None,
    out_dir: str | Path | None = None,
) -> dict[str, Any]:
    if mode not in ("apply", "check"):
        raise ValueError(f"不支持的批处理模式: {mode}")
    if scope not in SCOPES:
        raise ValueError(f"不支持的范围: {scope}")
    src, out_root = _validate_paths(src_dir, out_dir)
    preset_dict = validate_preset(copy.deepcopy(preset)) if isinstance(preset, dict) else load_preset(preset)
    resolved_preset, font_warnings = resolve_fonts(preset_dict, installed_fonts_from_registry())
    scan = _scan_docx_files(src, out_root)
    files: list[tuple[Path, Path]] = scan["files"]
    ignored: dict[str, int] = scan["ignored"]
    ignored_items: list[dict[str, str]] = scan["ignored_items"]

    occupancy_warnings: list[str] = []
    if open_paths is None:
        open_set, occupancy_warnings = collect_open_paths()
    else:
        raw_open = open_paths() if callable(open_paths) else open_paths
        open_set = normalize_open_paths(raw_open)

    out_root.mkdir(parents=True, exist_ok=True)
    total = len(files)
    processed = 0
    success = 0
    skipped = 0
    failed = 0
    results: list[dict[str, Any]] = []
    all_warnings: list[str] = list(dict.fromkeys(font_warnings + occupancy_warnings))
    cancelled = False

    def emit(current_file: str = "", stage: str = "processing") -> None:
        if progress_cb is None:
            return
        progress_cb(
            {
                "processed": processed,
                "total": total,
                "current_file": current_file,
                "stage": stage,
                "success": success,
                "skipped": skipped,
                "failed": failed,
                "cancelled": cancelled,
            }
        )

    emit("", "scanning")
    for source, rel in files:
        if _is_cancelled(cancel_event):
            cancelled = True
            break
        rel_text = str(rel)
        emit(rel_text, "processing")
        try:
            if is_file_in_use(source, open_set) or _probe_windows_locked(source):
                result = {
                    "file": rel_text,
                    "relative_path": rel_text,
                    "source_path": str(source),
                    "output_path": None,
                    "status": "skipped",
                    "reason": "被 Word/WPS 占用",
                    "warnings": [],
                }
                skipped += 1
            elif mode == "check":
                result = _process_check_file(source, rel_text, resolved_preset, scope, font_warnings)
                success += 1
            else:
                target = (out_root / rel).resolve()
                if _norm_path(target) == _norm_path(source):
                    raise FileApplyError("输出路径与源文件相同，已拒绝覆盖")
                result = _process_apply_file(source, target, resolved_preset, scope, font_warnings)
                result["file"] = rel_text
                result["relative_path"] = rel_text
                success += 1
        except Exception as exc:
            reason = str(exc) if isinstance(exc, FileApplyError) else f"{type(exc).__name__}: {exc}"
            result = {
                "file": rel_text,
                "relative_path": rel_text,
                "source_path": str(source),
                "output_path": None,
                "status": "failed",
                "reason": reason,
                "error": reason,
                "warnings": [],
            }
            failed += 1
        results.append(result)
        processed += 1
        for warning in result.get("warnings") or []:
            if warning not in all_warnings:
                all_warnings.append(warning)
        emit(rel_text, "done")

    if not cancelled and _is_cancelled(cancel_event):
        cancelled = True

    cancelled_count = max(0, total - processed) if cancelled else 0
    summary = {
        "total": total,
        "processed": processed,
        "success": success,
        "skipped": skipped,
        "failed": failed,
        "cancelled": cancelled_count,
        "ignored": ignored,
    }
    report_path: str | None = None
    if mode == "check":
        report_file = (out_root / REPORT_FILE_NAME).resolve()
        files_payload = []
        for result in results:
            entry = {
                "file": result["file"],
                "relative_path": result["relative_path"],
                "source_path": result["source_path"],
                "status": result["status"],
            }
            if result["status"] == "done":
                entry["check"] = result["check"]
            else:
                entry["reason"] = result.get("reason", "")
            entry["warnings"] = result.get("warnings") or []
            files_payload.append(entry)
        noncompliant_total = sum(
            int((result.get("check") or {}).get("summary", {}).get("noncompliant_paras", 0))
            for result in results
        )
        uncertain_total = sum(
            int((result.get("check") or {}).get("summary", {}).get("uncertain_paras", 0))
            for result in results
        )
        table_total = sum(
            int((result.get("check") or {}).get("summary", {}).get("noncompliant_tables", 0))
            for result in results
        )
        report = {
            "generated_at": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
            "mode": "check",
            "status": "cancelled" if cancelled else "done",
            "source_dir": str(src),
            "out_dir": str(out_root),
            "preset": resolved_preset.get("name", ""),
            "scope": scope,
            "summary": {
                "files_total": total,
                "files_processed": processed,
                "files_ok": success,
                "files_skipped": skipped,
                "files_failed": failed,
                "files_cancelled": cancelled_count,
                "noncompliant_paras_total": noncompliant_total,
                "uncertain_paras_total": uncertain_total,
                "noncompliant_tables_total": table_total,
                "ignored": ignored,
            },
            "ignored": ignored,
            "ignored_items": ignored_items,
            "files": files_payload,
            "warnings": all_warnings,
        }
        _write_json_atomic(report_file, report)
        report_path = str(report_file)

    status = "cancelled" if cancelled else "done"
    if mode == "apply":
        message = (
            f"批量规范化{'已取消' if cancelled else '完成'}：成功 {success}，跳过 {skipped}，失败 {failed}；"
            f"输出目录：{out_root}"
        )
    else:
        message = (
            f"批量检查{'已取消' if cancelled else '完成'}：成功 {success}，跳过 {skipped}，失败 {failed}；"
            f"报告：{report_path}"
        )
    return {
        "status": status,
        "mode": mode,
        "scope": scope,
        "preset_name": resolved_preset.get("name", ""),
        "source_dir": str(src),
        "out_dir": str(out_root),
        "report_path": report_path,
        "total": total,
        "processed": processed,
        "success": success,
        "skipped": skipped,
        "failed": failed,
        "cancelled": cancelled_count,
        "summary": summary,
        "ignored": ignored,
        "ignored_items": ignored_items,
        "results": results,
        "warnings": all_warnings,
        "message": message,
    }
