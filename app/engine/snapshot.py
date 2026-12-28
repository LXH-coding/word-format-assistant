from __future__ import annotations

import base64
import io
import json
import queue
import re
import threading
import zipfile
from datetime import datetime
from pathlib import Path

from lxml import etree

from app.com.connect import OfficeError, attach, com_apartment, retry
from app.paths import backups_dir

PKG_NS = "http://schemas.microsoft.com/office/2006/xmlPackage"
CT_NS = "http://schemas.openxmlformats.org/package/2006/content-types"


def build_content_types(parts: list[tuple[str, str]]) -> bytes:
    root = etree.Element(f"{{{CT_NS}}}Types", nsmap={None: CT_NS})
    defaults = {
        "rels": "application/vnd.openxmlformats-package.relationships+xml",
        "xml": "application/xml",
    }
    overrides: set[tuple[str, str]] = set()
    for arc, content_type in parts:
        if arc == "[Content_Types].xml" or arc.startswith("_rels/") or "/_rels/" in arc:
            continue
        filename = arc.rsplit("/", 1)[-1]
        ext = filename.rsplit(".", 1)[-1].lower() if "." in filename else ""
        if ext in ("xml", "rels"):
            if ext == "xml" and defaults["xml"] != content_type:
                overrides.add(("/" + arc, content_type))
            continue
        if ext:
            defaults.setdefault(ext, content_type)
        else:
            overrides.add(("/" + arc, content_type))

    for ext in sorted(defaults):
        etree.SubElement(root, f"{{{CT_NS}}}Default", Extension=ext, ContentType=defaults[ext])
    for part_name, ct in sorted(overrides):
        etree.SubElement(root, f"{{{CT_NS}}}Override", PartName=part_name, ContentType=ct)
    return etree.tostring(root, xml_declaration=True, encoding="UTF-8", standalone=True)


def _part_bytes(part: etree._Element) -> bytes | None:
    xml_data = part.find(f"{{{PKG_NS}}}xmlData")
    if xml_data is not None:
        children = list(xml_data)
        if children:
            return b"".join(
                etree.tostring(child, xml_declaration=True, encoding="UTF-8", standalone=True)
                for child in children
            )
        return b'<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
    bin_data = part.find(f"{{{PKG_NS}}}binaryData")
    if bin_data is not None:
        raw = "".join((bin_data.text or "").split())
        return base64.b64decode(raw) if raw else b""
    return None


def flat_opc_to_docx_bytes(xml_text: str) -> bytes:
    if not xml_text or not xml_text.strip():
        raise ValueError("快照 XML 内容为空")
    parser = etree.XMLParser(recover=False, huge_tree=True)
    root = etree.fromstring(xml_text.encode("utf-8"), parser=parser)
    if etree.QName(root).localname != "package":
        raise ValueError(f"不是 Flat OPC package 根节点（实际为 {root.tag}）")

    parts: list[tuple[str, str, bytes]] = []
    for part in root.findall(f"{{{PKG_NS}}}part"):
        raw_name = part.get(f"{{{PKG_NS}}}name") or ""
        content_type = part.get(f"{{{PKG_NS}}}contentType") or "application/xml"
        arc = raw_name.lstrip("/")
        if not arc or arc == "[Content_Types].xml" or ".." in arc.split("/"):
            continue
        payload = _part_bytes(part)
        if payload is not None:
            parts.append((arc, content_type, payload))

    if not any(arc == "word/document.xml" for arc, _, _ in parts):
        raise ValueError("快照 XML 缺少 word/document.xml，无法打包为 docx")

    ct_bytes = build_content_types([(arc, ct) for arc, ct, _ in parts])
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as zf:
        zf.writestr("[Content_Types].xml", ct_bytes)
        for arc, _, payload in sorted(parts, key=lambda x: (x[0] != "_rels/.rels", x[0])):
            zf.writestr(arc, payload)
    return buf.getvalue()


def _safe_stem(text: str) -> str:
    cleaned = re.sub(r'[\\/:*?"<>|]', "_", (text or "文档")).strip().strip(".")
    if cleaned.lower().endswith((".docx", ".doc", ".docm")):
        cleaned = cleaned.rsplit(".", 1)[0]
    return (cleaned or "文档")[:80]


def _write_snapshot_meta(
    target: Path,
    *,
    doc_name: str,
    source_path: str | None,
) -> None:
    try:
        meta = {
            "version": 1,
            "doc_name": doc_name,
            "source_path": source_path or None,
            "created_at": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
            "file_name": target.name,
            "file_size": int(target.stat().st_size),
        }
        (target.parent / "meta.json").write_text(
            json.dumps(meta, ensure_ascii=False, indent=2),
            encoding="utf-8",
        )
    except Exception:
        pass


def write_snapshot(
    xml_text: str,
    doc_name: str = "文档",
    backup_root: Path | None = None,
    source_path: str | None = None,
) -> Path:
    root_dir = backup_root or backups_dir()
    stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
    folder = root_dir / stamp
    seq = 1
    while folder.exists():
        folder = root_dir / f"{stamp}-{seq}"
        seq += 1
    folder.mkdir(parents=True, exist_ok=False)

    stem = _safe_stem(doc_name)
    try:
        data = flat_opc_to_docx_bytes(xml_text)
        target = folder / f"{stem}_内存快照.docx"
        target.write_bytes(data)
    except Exception:
        target = folder / f"{stem}_内存快照.xml"
        target.write_text(xml_text, encoding="utf-8")
    _write_snapshot_meta(target, doc_name=doc_name, source_path=source_path)
    return target


def export_snapshot_xml(doc_key: str, timeout: float = 60.0) -> str:
    q: queue.Queue = queue.Queue(maxsize=1)

    def worker() -> None:
        app_obj = None
        doc_obj = None
        content_obj = None
        try:
            with com_apartment():
                app_obj, doc_obj = attach(doc_key)
                content_obj = doc_obj.Content
                xml_text = retry(
                    lambda: content_obj.WordOpenXML,
                    timeout=timeout,
                    action="导出文档内存快照",
                )
                content_obj = None
                doc_obj = None
                app_obj = None
            q.put((True, str(xml_text or "")))
        except Exception as exc:
            content_obj = None
            doc_obj = None
            app_obj = None
            q.put((False, str(exc)))

    thread = threading.Thread(target=worker, name="snapshot-export", daemon=True)
    thread.start()
    thread.join(timeout=timeout)
    if thread.is_alive():
        raise OfficeError(f"内存快照导出超过 {int(timeout)} 秒未返回（已停止等待）")
    try:
        ok, payload = q.get_nowait()
    except queue.Empty as exc:
        raise OfficeError("内存快照导出线程异常退出，未返回结果") from exc
    if not ok:
        raise OfficeError(payload or "内存快照导出失败")
    if not payload.strip():
        raise OfficeError("内存快照内容为空")
    return payload


def save_snapshot(
    doc_key: str,
    doc_name: str = "文档",
    backup_root: Path | None = None,
    timeout: float = 60.0,
    source_path: str | None = None,
) -> Path:
    xml_text = export_snapshot_xml(doc_key, timeout=timeout)
    return write_snapshot(
        xml_text,
        doc_name=doc_name,
        backup_root=backup_root,
        source_path=source_path,
    )
