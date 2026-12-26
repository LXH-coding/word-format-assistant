from __future__ import annotations

import pytest

from app.rules.spec import (
    PresetError,
    deep_merge,
    list_presets,
    load_preset,
    resolve_fonts,
    save_custom_preset,
    validate_preset,
)


def test_builtin_presets_load_and_validate() -> None:
    for pid in ("gbt9704_gongwen", "thesis_general", "office_common"):
        preset = load_preset(pid)
        assert preset["name"]
        assert preset["extends"] is None
        assert "body" in preset["roles"]
        assert "skip" in preset["roles"]


def test_validate_preset_field_level_errors() -> None:
    bad = {
        "name": "坏预设",
        "page": {"paper": "B5", "margin_top_mm": -1},
        "roles": {
            "body": {
                "size_pt": "abc",
                "align": "top",
                "bold": "yes",
                "line_spacing": {"type": "exact", "pt": 0},
            },
            "nonexistent_role": {"size_pt": 12},
        },
        "table": {"style": "circle"},
    }
    with pytest.raises(PresetError) as exc_info:
        validate_preset(bad)
    joined = "\n".join(exc_info.value.errors)
    for field in (
        "page.paper",
        "page.margin_top_mm",
        "roles.body.size_pt",
        "roles.body.align",
        "roles.body.bold",
        "roles.body.line_spacing.pt",
        "roles.nonexistent_role",
        "table.style",
    ):
        assert field in joined


def test_validate_preset_non_mapping_rejected() -> None:
    with pytest.raises(PresetError):
        validate_preset(["not", "a", "dict"])


def test_validate_reference_numbering_and_citations() -> None:
    good = validate_preset(
        {
            "name": "参考文献预设",
            "roles": {
                "reference_item": {
                    "left_cm": 0.74,
                    "hanging_cm": 0.74,
                    "numbering": {"format": "[%1]", "style": "decimal", "start": 1},
                }
            },
            "citations": {"superscript": True, "roles": ["body", "table_text"]},
        }
    )
    assert good["roles"]["reference_item"]["left_cm"] == 0.74

    bad = {
        "name": "坏参考文献预设",
        "roles": {
            "reference_item": {
                "left_cm": -0.1,
                "numbering": {"format": "[1]", "style": "roman", "start": 0},
            }
        },
        "citations": {"superscript": "yes", "roles": ["body", "skip", "missing"]},
    }
    with pytest.raises(PresetError) as exc_info:
        validate_preset(bad)
    joined = "\n".join(exc_info.value.errors)
    for field in (
        "roles.reference_item.left_cm",
        "roles.reference_item.numbering.format",
        "roles.reference_item.numbering.style",
        "roles.reference_item.numbering.start",
        "citations.superscript",
        "citations.roles",
    ):
        assert field in joined


def test_deep_merge_semantics() -> None:
    base = {"a": {"x": 1, "y": 2}, "list": [1, 2], "keep": True}
    override = {"a": {"y": 3, "z": 4}, "list": [9]}
    merged = deep_merge(base, override)
    assert merged == {"a": {"x": 1, "y": 3, "z": 4}, "list": [9], "keep": True}
    merged["a"]["x"] = 999
    assert base["a"]["x"] == 1


def test_extends_inheritance_and_cycle_detection(tmp_path) -> None:
    (tmp_path / "base_a.yaml").write_text(
        "name: 基础A\nroles:\n  body:\n    size_pt: 12\n    font_cn: 宋体\n  title:\n    size_pt: 22\n",
        encoding="utf-8",
    )
    (tmp_path / "child_b.yaml").write_text(
        "name: 子预设B\nextends: base_a\nroles:\n  body:\n    size_pt: 14\n",
        encoding="utf-8",
    )
    loaded = load_preset("child_b", custom_dir=tmp_path)
    assert loaded["name"] == "子预设B"
    assert loaded["roles"]["body"]["size_pt"] == 14
    assert loaded["roles"]["body"]["font_cn"] == "宋体"
    assert loaded["roles"]["title"]["size_pt"] == 22
    assert loaded["extends"] is None

    (tmp_path / "loop_x.yaml").write_text("name: X\nextends: loop_y\n", encoding="utf-8")
    (tmp_path / "loop_y.yaml").write_text("name: Y\nextends: loop_x\n", encoding="utf-8")
    with pytest.raises(PresetError) as exc_info:
        load_preset("loop_x", custom_dir=tmp_path)
    assert "循环" in str(exc_info.value)


def test_extends_builtin_parent(tmp_path) -> None:
    (tmp_path / "sub_office.yaml").write_text(
        "name: 办公增强\nextends: office_common\nroles:\n  body:\n    size_pt: 15\n",
        encoding="utf-8",
    )
    loaded = load_preset("sub_office", custom_dir=tmp_path)
    base = load_preset("office_common")
    assert loaded["roles"]["body"]["size_pt"] == 15
    assert loaded["roles"]["body"].get("align") == base["roles"]["body"].get("align")


def test_resolve_fonts_candidates_alias_and_fallback() -> None:
    preset = {
        "name": "字体测试",
        "roles": {
            "body": {"font_cn": ["不存在的中文字体", "FangSong_GB2312"], "font_en": "Times New Roman"},
            "title": {"font_cn": ["不存在的甲", "不存在的乙"]},
        },
    }
    resolved, warnings = resolve_fonts(preset, {"FangSong_GB2312", "Times New Roman"})
    assert resolved["roles"]["body"]["font_cn"] == "FangSong_GB2312"
    assert resolved["roles"]["title"]["font_cn"] == "不存在的甲"
    assert len(warnings) == 1
    assert "不存在的甲" in warnings[0]
    assert preset["roles"]["body"]["font_cn"] == ["不存在的中文字体", "FangSong_GB2312"]

    alias_resolved, alias_warnings = resolve_fonts(
        {"roles": {"body": {"font_cn": "宋体"}}},
        {"SimSun"},
    )
    assert alias_resolved["roles"]["body"]["font_cn"] == "宋体"
    assert alias_warnings == []

    missing_en, en_warnings = resolve_fonts(
        {"roles": {"body": {"font_en": "Nonexistent Serif"}}},
        {"Times New Roman"},
    )
    assert missing_en["roles"]["body"]["font_en"] == "Nonexistent Serif"
    assert len(en_warnings) == 1


def test_save_and_load_custom_preset(tmp_path) -> None:
    preset = {
        "name": "自定义/测试:预设",
        "extends": "office_common",
        "roles": {"body": {"size_pt": 14, "font_cn": "宋体"}},
    }
    saved = save_custom_preset(preset, custom_dir=tmp_path, filename="my_custom")
    assert saved["id"] == "my_custom"
    assert saved["builtin"] is False

    loaded = load_preset(saved["id"], custom_dir=tmp_path)
    assert loaded["name"] == "自定义/测试:预设"
    assert loaded["roles"]["body"]["size_pt"] == 14
    assert loaded["extends"] is None

    listed = list_presets(custom_dir=tmp_path)
    entry = next(item for item in listed if item["id"] == "my_custom")
    assert entry["builtin"] is False
    assert any(item["id"] == "office_common" and item["builtin"] for item in listed)


def test_load_missing_preset_raises() -> None:
    with pytest.raises(PresetError):
        load_preset("definitely_missing_preset_12345")
