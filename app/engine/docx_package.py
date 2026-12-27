from __future__ import annotations

import os
import posixpath
import re
import uuid
import zipfile
from pathlib import Path

from lxml import etree

from app.engine.docx_xml import (
    CT_NS,
    NUMBERING_CONTENT_TYPE,
    NUMBERING_REL_TYPE,
    REL_NS,
    W,
    W_NS,
    FileApplyError,
    _cm_to_twips,
    _norm_path,
    _xml_bytes,
)

WPS_PRIVATE_WARNING = "该文件含 WPS 私有扩展，已按标准 OOXML 处理"

_WPS_NS_RE = re.compile(
    rb"""xmlns(?::[A-Za-z_][\w.-]*)?\s*=\s*["']([^"']*(?:wps|kingsoft)[^"']*)["']""",
    re.IGNORECASE,
)


def _parse_numbering_formats(root: etree._Element) -> dict[int, str]:
    abstract_texts: dict[int, str] = {}
    for abstract in root.findall(W + "abstractNum"):
        raw_id = abstract.get(W + "abstractNumId")
        try:
            abstract_id = int(raw_id or "")
        except (TypeError, ValueError):
            continue
        for lvl in abstract.findall(W + "lvl"):
            ilvl = (lvl.get(W + "ilvl") or "").strip()
            if ilvl and ilvl != "0":
                continue
            lvl_text = lvl.find(W + "lvlText")
            num_fmt = lvl.find(W + "numFmt")
            if (
                lvl_text is not None
                and num_fmt is not None
                and (num_fmt.get(W + "val") or "").strip().casefold() == "decimal"
            ):
                value = lvl_text.get(W + "val")
                if value is not None:
                    abstract_texts[abstract_id] = value
            break

    formats: dict[int, str] = {}
    for num in root.findall(W + "num"):
        raw_num_id = num.get(W + "numId")
        try:
            num_id = int(raw_num_id or "")
        except (TypeError, ValueError):
            continue
        if num_id == 0:
            continue
        abstract_ref = num.find(W + "abstractNumId")
        if abstract_ref is None:
            continue
        try:
            abstract_id = int(abstract_ref.get(W + "val") or "")
        except (TypeError, ValueError):
            continue
        if abstract_id in abstract_texts:
            formats[num_id] = abstract_texts[abstract_id]
    return formats


class DocxPackage:
    def __init__(self, path: Path) -> None:
        self.path = path
        self.changed: dict[str, bytes] = {}
        try:
            self._zf = zipfile.ZipFile(path, "r")
        except (zipfile.BadZipFile, OSError) as exc:
            raise FileApplyError(f"不是有效的 .docx 压缩包：{exc}") from exc
        try:
            self.infolist = self._zf.infolist()
            self.names = [info.filename for info in self.infolist]
            self.name_set = set(self.names)
            if "word/document.xml" not in self.name_set:
                raise FileApplyError("缺少 word/document.xml")
        except Exception:
            self._zf.close()
            raise

    def has(self, name: str) -> bool:
        return name in self.name_set or name in self.changed

    def read(self, name: str) -> bytes:
        try:
            return self._zf.read(name)
        except KeyError as exc:
            raise FileApplyError(f"缺少部件 {name}") from exc
        except (zipfile.BadZipFile, OSError, RuntimeError) as exc:
            raise FileApplyError(f"读取部件 {name} 失败：{exc}") from exc

    def set_part(self, name: str, data: bytes) -> None:
        self.changed[name] = data

    def close(self) -> None:
        self._zf.close()

    def write_to(self, target: Path) -> None:
        target = target.resolve()
        if _norm_path(target) == _norm_path(self.path):
            raise FileApplyError("拒绝覆盖源文件")
        target.parent.mkdir(parents=True, exist_ok=True)
        tmp = target.with_name(f".{target.name}.{uuid.uuid4().hex}.tmp")
        try:
            with zipfile.ZipFile(tmp, "w") as output:
                for info in self.infolist:
                    data = self.changed.get(info.filename)
                    if data is None:
                        try:
                            data = self._zf.read(info.filename)
                        except Exception as exc:
                            raise FileApplyError(f"读取部件 {info.filename} 失败：{exc}") from exc
                    out_info = zipfile.ZipInfo(info.filename, date_time=info.date_time)
                    out_info.compress_type = info.compress_type
                    out_info.external_attr = info.external_attr
                    out_info.internal_attr = info.internal_attr
                    out_info.create_system = info.create_system
                    out_info.comment = info.comment
                    output.writestr(out_info, data)
                for name, data in self.changed.items():
                    if name in self.name_set:
                        continue
                    out_info = zipfile.ZipInfo(name, date_time=(1980, 1, 1, 0, 0, 0))
                    out_info.compress_type = zipfile.ZIP_DEFLATED
                    output.writestr(out_info, data)
            os.replace(tmp, target)
        finally:
            if tmp.exists():
                tmp.unlink(missing_ok=True)


def _read_xml_part(pkg: DocxPackage, name: str) -> etree._Element:
    try:
        return etree.fromstring(pkg.read(name))
    except etree.XMLSyntaxError as exc:
        raise FileApplyError(f"{name} 解析失败：{exc}") from exc


def _detect_wps_extensions(pkg: DocxPackage) -> bool:
    for name in pkg.names:
        lower = name.casefold()
        if not (lower.endswith(".xml") or lower.endswith(".rels")):
            continue
        try:
            data = pkg.read(name)
        except FileApplyError:
            raise
        if _WPS_NS_RE.search(data):
            return True
    return False


class PackageXml:
    def __init__(self, pkg: DocxPackage) -> None:
        self.pkg = pkg
        self._rels: etree._Element | None = None
        self._content_types: etree._Element | None = None
        self.rels_dirty = False
        self.content_types_dirty = False

    @property
    def rels(self) -> etree._Element:
        if self._rels is None:
            if self.pkg.has("word/_rels/document.xml.rels"):
                self._rels = _read_xml_part(self.pkg, "word/_rels/document.xml.rels")
            else:
                self._rels = etree.Element(f"{{{REL_NS}}}Relationships", nsmap={None: REL_NS})
        return self._rels

    @property
    def content_types(self) -> etree._Element:
        if self._content_types is None:
            if self.pkg.has("[Content_Types].xml"):
                self._content_types = _read_xml_part(self.pkg, "[Content_Types].xml")
            else:
                self._content_types = etree.Element(f"{{{CT_NS}}}Types", nsmap={None: CT_NS})
                for extension, content_type in (
                    ("rels", "application/vnd.openxmlformats-package.relationships+xml"),
                    ("xml", "application/xml"),
                ):
                    default = etree.SubElement(self._content_types, f"{{{CT_NS}}}Default")
                    default.set("Extension", extension)
                    default.set("ContentType", content_type)
                self.content_types_dirty = True
        return self._content_types

    def relationships(self) -> list[etree._Element]:
        return [child for child in self.rels if child.tag == f"{{{REL_NS}}}Relationship"]

    def rel_by_id(self, rel_id: str | None) -> etree._Element | None:
        if not rel_id:
            return None
        for rel in self.relationships():
            if rel.get("Id") == rel_id:
                return rel
        return None

    def rels_of_type(self, rel_type: str) -> list[etree._Element]:
        return [
            rel
            for rel in self.relationships()
            if rel.get("Type") == rel_type and (rel.get("TargetMode") or "").casefold() != "external"
        ]

    @staticmethod
    def part_for_rel(rel: etree._Element | None) -> str:
        if rel is None:
            return ""
        target = rel.get("Target") or ""
        if not target:
            return ""
        if target.startswith("/"):
            return posixpath.normpath(target.lstrip("/"))
        return posixpath.normpath(posixpath.join("word", target))

    def ensure_relationship(self, part: str, rel_type: str) -> str:
        for rel in self.relationships():
            if (
                rel.get("Type") == rel_type
                and (rel.get("TargetMode") or "").casefold() != "external"
                and self.part_for_rel(rel) == part
            ):
                return str(rel.get("Id") or "")
        used_ids = {rel.get("Id") for rel in self.relationships() if rel.get("Id")}
        index = 1
        while f"rId{index}" in used_ids:
            index += 1
        rel_id = f"rId{index}"
        rel = etree.SubElement(self.rels, f"{{{REL_NS}}}Relationship")
        rel.set("Id", rel_id)
        rel.set("Type", rel_type)
        rel.set("Target", posixpath.relpath(part, "word"))
        self.rels_dirty = True
        return rel_id

    def ensure_content_type(self, part: str, content_type: str) -> None:
        part_name = "/" + part.lstrip("/")
        for override in self.content_types.findall(f"{{{CT_NS}}}Override"):
            if (override.get("PartName") or "").casefold() == part_name.casefold():
                if override.get("ContentType") != content_type:
                    override.set("ContentType", content_type)
                    self.content_types_dirty = True
                return
        override = etree.SubElement(self.content_types, f"{{{CT_NS}}}Override")
        override.set("PartName", part_name)
        override.set("ContentType", content_type)
        self.content_types_dirty = True

    def flush(self) -> None:
        if self.rels_dirty and self._rels is not None:
            self.pkg.set_part("word/_rels/document.xml.rels", _xml_bytes(self._rels))
        if self.content_types_dirty and self._content_types is not None:
            self.pkg.set_part("[Content_Types].xml", _xml_bytes(self._content_types))


class NumberingManager:
    def __init__(self, pkg: DocxPackage, editor: PackageXml) -> None:
        self.pkg = pkg
        self.editor = editor
        self._exists = pkg.has("word/numbering.xml")
        if self._exists:
            self.root = _read_xml_part(pkg, "word/numbering.xml")
        else:
            self.root = etree.Element(W + "numbering", nsmap={"w": W_NS})
        self._dirty = not self._exists

    @staticmethod
    def _int_attr(element: etree._Element, attr: str) -> int | None:
        try:
            return int(element.get(W + attr) or "")
        except (TypeError, ValueError):
            return None

    @staticmethod
    def _level_zero(abstract: etree._Element) -> etree._Element | None:
        for level in abstract.findall(W + "lvl"):
            ilvl = (level.get(W + "ilvl") or "").strip()
            if not ilvl or ilvl == "0":
                return level
        return None

    def _matches(
        self,
        abstract: etree._Element,
        level_text: str,
        start: int,
        left_twips: int,
        hanging_twips: int,
    ) -> bool:
        level = self._level_zero(abstract)
        if level is None:
            return False
        num_fmt = level.find(W + "numFmt")
        lvl_text = level.find(W + "lvlText")
        if num_fmt is None or lvl_text is None:
            return False
        if (num_fmt.get(W + "val") or "").strip().casefold() != "decimal":
            return False
        if (lvl_text.get(W + "val") or "") != level_text:
            return False
        start_el = level.find(W + "start")
        try:
            existing_start = int(start_el.get(W + "val") or "1") if start_el is not None else 1
        except (TypeError, ValueError):
            existing_start = 1
        if existing_start != int(start):
            return False
        ppr = level.find(W + "pPr")
        ind = ppr.find(W + "ind") if ppr is not None else None
        left = self._int_attr(ind, "left") if ind is not None else None
        hanging = self._int_attr(ind, "hanging") if ind is not None else None
        return left == left_twips and hanging == hanging_twips

    def _num_for_abstract(self, abstract_id: int) -> int | None:
        for num in self.root.findall(W + "num"):
            num_id = self._int_attr(num, "numId")
            if num_id is None or num_id == 0:
                continue
            abstract_ref = num.find(W + "abstractNumId")
            if abstract_ref is None:
                continue
            try:
                ref_id = int(abstract_ref.get(W + "val") or "")
            except (TypeError, ValueError):
                continue
            if ref_id == abstract_id:
                return num_id
        return None

    def _next_abstract_id(self) -> int:
        values = [
            value
            for value in (self._int_attr(abstract, "abstractNumId") for abstract in self.root.findall(W + "abstractNum"))
            if value is not None
        ]
        return max(values, default=-1) + 1

    def _next_num_id(self) -> int:
        values = [
            value
            for value in (self._int_attr(num, "numId") for num in self.root.findall(W + "num"))
            if value is not None and value > 0
        ]
        return max(values, default=0) + 1

    def _append_num(self, abstract_id: int, num_id: int | None = None) -> int:
        if num_id is None:
            num_id = self._next_num_id()
        num = etree.SubElement(self.root, W + "num")
        num.set(W + "numId", str(num_id))
        abstract_ref = etree.SubElement(num, W + "abstractNumId")
        abstract_ref.set(W + "val", str(abstract_id))
        self._dirty = True
        return num_id

    def _append_abstract(
        self,
        abstract_id: int,
        level_text: str,
        start: int,
        left_twips: int,
        hanging_twips: int,
    ) -> None:
        abstract = etree.Element(W + "abstractNum")
        abstract.set(W + "abstractNumId", str(abstract_id))
        multi_level = etree.SubElement(abstract, W + "multiLevelType")
        multi_level.set(W + "val", "singleLevel")

        level = etree.SubElement(abstract, W + "lvl")
        level.set(W + "ilvl", "0")
        start_el = etree.SubElement(level, W + "start")
        start_el.set(W + "val", str(int(start)))
        num_fmt = etree.SubElement(level, W + "numFmt")
        num_fmt.set(W + "val", "decimal")
        lvl_text = etree.SubElement(level, W + "lvlText")
        lvl_text.set(W + "val", level_text)
        lvl_jc = etree.SubElement(level, W + "lvlJc")
        lvl_jc.set(W + "val", "left")
        ppr = etree.SubElement(level, W + "pPr")
        tabs = etree.SubElement(ppr, W + "tabs")
        tab = etree.SubElement(tabs, W + "tab")
        tab.set(W + "val", "left")
        tab.set(W + "pos", str(left_twips))
        ind = etree.SubElement(ppr, W + "ind")
        ind.set(W + "left", str(left_twips))
        ind.set(W + "hanging", str(hanging_twips))

        first_num = self.root.find(W + "num")
        if first_num is not None:
            self.root.insert(self.root.index(first_num), abstract)
        else:
            self.root.append(abstract)
        self._dirty = True

    def ensure_numbering(
        self,
        level_text: str,
        start: int = 1,
        left_cm: float = 0.0,
        hanging_cm: float = 0.0,
    ) -> int:
        left_twips = _cm_to_twips(left_cm)
        hanging_twips = _cm_to_twips(hanging_cm)
        for abstract in self.root.findall(W + "abstractNum"):
            if not self._matches(abstract, level_text, int(start), left_twips, hanging_twips):
                continue
            abstract_id = self._int_attr(abstract, "abstractNumId")
            if abstract_id is None:
                continue
            num_id = self._num_for_abstract(abstract_id)
            if num_id is None:
                num_id = self._append_num(abstract_id)
            self._ensure_package_entries()
            return num_id

        abstract_id = self._next_abstract_id()
        num_id = self._next_num_id()
        self._append_abstract(abstract_id, level_text, start, left_twips, hanging_twips)
        self._append_num(abstract_id, num_id)
        self._ensure_package_entries()
        return num_id

    def _ensure_package_entries(self) -> None:
        self.editor.ensure_relationship("word/numbering.xml", NUMBERING_REL_TYPE)
        self.editor.ensure_content_type("word/numbering.xml", NUMBERING_CONTENT_TYPE)
        if self._dirty:
            self.pkg.set_part("word/numbering.xml", _xml_bytes(self.root))
            self._dirty = False

