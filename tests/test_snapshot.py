from __future__ import annotations

import base64
import io
import zipfile

import pytest
from docx import Document
from lxml import etree

from app.engine.snapshot import build_content_types, flat_opc_to_docx_bytes, write_snapshot

PKG_NS = "http://schemas.microsoft.com/office/2006/xmlPackage"
W_NS = "http://schemas.openxmlformats.org/wordprocessingml/2006/main"
CT_NS = "http://schemas.openxmlformats.org/package/2006/content-types"


def _make_flat_opc(include_document: bool = True) -> str:
    pkg = etree.Element(f"{{{PKG_NS}}}package", nsmap={"pkg": PKG_NS})

    def add_xml_part(name: str, ctype: str, child_xml: str) -> None:
        part = etree.SubElement(
            pkg,
            f"{{{PKG_NS}}}part",
            {f"{{{PKG_NS}}}name": name, f"{{{PKG_NS}}}contentType": ctype},
        )
        xdata = etree.SubElement(part, f"{{{PKG_NS}}}xmlData")
        child = etree.fromstring(child_xml.encode("utf-8"))
        xdata.append(child)

    add_xml_part(
        "/_rels/.rels",
        "application/vnd.openxmlformats-package.relationships+xml",
        '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
        '<Relationship Id="rId1" '
        'Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/officeDocument" '
        'Target="word/document.xml"/></Relationships>',
    )
    if include_document:
        add_xml_part(
            "/word/document.xml",
            "application/vnd.openxmlformats-officedocument.wordprocessingml.document.main+xml",
            f'<w:document xmlns:w="{W_NS}"><w:body><w:p><w:r><w:t>快照测试段落</w:t></w:r></w:p></w:body></w:document>',
        )
    add_xml_part(
        "/[Content_Types].xml",
        "application/xml",
        "<should_be_skipped />",
    )

    img_part = etree.SubElement(
        pkg,
        f"{{{PKG_NS}}}part",
        {f"{{{PKG_NS}}}name": "/word/media/pic1.png", f"{{{PKG_NS}}}contentType": "image/png"},
    )
    bdata = etree.SubElement(img_part, f"{{{PKG_NS}}}binaryData")
    raw_img = b"\x89PNG\r\n\x1a\nFAKE-BINARY"
    bdata.text = base64.b64encode(raw_img).decode("ascii")

    return etree.tostring(pkg, encoding="utf-8", xml_declaration=True).decode("utf-8")


def test_flat_opc_to_docx_roundtrip() -> None:
    data = flat_opc_to_docx_bytes(_make_flat_opc())
    with zipfile.ZipFile(io.BytesIO(data)) as zf:
        names = set(zf.namelist())
        assert "[Content_Types].xml" in names
        assert "_rels/.rels" in names
        assert "word/document.xml" in names
        assert "word/media/pic1.png" in names
        assert "should_be_skipped" not in zf.read("[Content_Types].xml").decode("utf-8")
        assert zf.read("word/media/pic1.png") == b"\x89PNG\r\n\x1a\nFAKE-BINARY"

        ct_root = etree.fromstring(zf.read("[Content_Types].xml"))
        overrides = {
            el.get("PartName"): el.get("ContentType")
            for el in ct_root.findall(f"{{{CT_NS}}}Override")
        }
        assert overrides["/word/document.xml"] == (
            "application/vnd.openxmlformats-officedocument.wordprocessingml.document.main+xml"
        )

    doc = Document(io.BytesIO(data))
    assert doc.paragraphs[0].text == "快照测试段落"


def test_flat_opc_invalid_inputs() -> None:
    with pytest.raises(ValueError):
        flat_opc_to_docx_bytes("")
    with pytest.raises(ValueError):
        flat_opc_to_docx_bytes("<not-package />")
    with pytest.raises(ValueError):
        flat_opc_to_docx_bytes(_make_flat_opc(include_document=False))


def test_write_snapshot_docx_and_xml_fallback(tmp_path) -> None:
    p1 = write_snapshot(_make_flat_opc(), doc_name="未保存/文档.docx", backup_root=tmp_path)
    assert p1.is_file()
    assert p1.suffix == ".docx"
    assert "/" not in p1.name and "\\" not in p1.name
    assert p1.parent.parent == tmp_path

    p2 = write_snapshot(_make_flat_opc(), doc_name="未保存/文档.docx", backup_root=tmp_path)
    assert p2 != p1 and p2.is_file()

    fallback_xml = "<root>plain</root>"
    p3 = write_snapshot(fallback_xml, doc_name="异常文档", backup_root=tmp_path)
    assert p3.suffix == ".xml"
    assert p3.read_text(encoding="utf-8") == fallback_xml


def test_build_content_types_defaults_and_overrides() -> None:
    raw = build_content_types(
        [
            ("word/document.xml", "application/vnd.openxmlformats-officedocument.wordprocessingml.document.main+xml"),
            ("_rels/.rels", "application/vnd.openxmlformats-package.relationships+xml"),
        ]
    )
    root = etree.fromstring(raw)
    defaults = {el.get("Extension") for el in root.findall(f"{{{CT_NS}}}Default")}
    assert defaults == {"rels", "xml"}
