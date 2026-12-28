from __future__ import annotations

import re
from pathlib import Path

import pytest
import yaml

from app.rules.spec import (
    PresetError,
    get_preset_detail,
    import_preset_from_file,
    list_presets,
    load_preset,
    presets_dir,
    save_custom_preset,
    save_imported_preset,
    update_custom_preset,
    validate_preset,
)


def _preset(name: str = "测试预设", **extra):
    data = {
        "name": name,
        "version": 1,
        "roles": {"body": {"font_cn": "宋体", "size_pt": 12}},
    }
    data.update(extra)
    return data


def test_save_imported_uses_unique_timestamp_id_and_never_overwrites(tmp_path: Path) -> None:
    first = save_imported_preset(_preset("同名预设"), custom_dir=tmp_path)
    second = save_imported_preset(_preset("同名预设"), custom_dir=tmp_path)
    pattern = re.compile(r"^custom_\d{8}-\d{6}-[0-9a-f]{4}$")
    assert pattern.match(first["id"])
    assert pattern.match(second["id"])
    assert first["id"] != second["id"]
    assert first["path"] != second["path"]
    assert Path(first["path"]).is_file() and Path(second["path"]).is_file()
    assert len(list(tmp_path.glob("*.yaml"))) == 2
    # 旧保存接口显式 filename 可用，但不会压过已有文件或占用内置 stem
    legacy = save_custom_preset(_preset("旧接口"), custom_dir=tmp_path, filename="legacy_ok")
    assert legacy["id"] == "legacy_ok"
    overwrite = save_custom_preset(_preset("旧接口2"), custom_dir=tmp_path, filename="legacy_ok")
    assert overwrite["id"] != "legacy_ok"
    conflict_builtin = save_custom_preset(_preset("冲突"), custom_dir=tmp_path, filename="office_common")
    assert conflict_builtin["id"] != "office_common"
    assert not (tmp_path / "office_common.yaml").exists()
    assert Path(legacy["path"]).read_text(encoding="utf-8").count("旧接口") >= 1
    assert "旧接口2" in Path(overwrite["path"]).read_text(encoding="utf-8")


def test_update_rename_keeps_id_and_hidden_fields(tmp_path: Path) -> None:
    source_meta = {
        "source_file_name": "来源模板.docx",
        "created_from": "template_import",
        "style_sources": {"heading1": "3"},
    }
    original = _preset(
        "原名称",
        source_meta=source_meta,
        roles={
            "body": {"font_cn": "宋体", "size_pt": 12, "apply_style": False},
            "reference_item": {
                "size_pt": 10.5,
                "left_cm": 0.74,
                "hanging_cm": 0.74,
                "numbering": {"format": "[%1]", "style": "decimal", "start": 1},
            },
        },
        table={
            "style": "three_line",
            "top_pt": 1.5,
            "width": "window",
            "caption_position": "above",
            "move_caption": False,
        },
        header={"font_cn": "楷体", "size_pt": 14, "bold": True, "required_keyword": "学位论文"},
    )
    saved = save_imported_preset(original, source_meta=source_meta, custom_dir=tmp_path)
    original_path = Path(saved["path"])

    detail = get_preset_detail(saved["id"], custom_dir=tmp_path)
    assert detail["builtin"] is False
    draft = detail["preset"]
    assert draft["source_meta"] == source_meta
    draft["name"] = "改名后的预设"
    # 前端未传 source_meta 时也应沿用原文件
    draft.pop("source_meta", None)
    updated = update_custom_preset(saved["id"], draft, custom_dir=tmp_path)

    assert updated["preset"]["name"] == "改名后的预设"
    assert updated["path"] == str(original_path)
    assert original_path.is_file()
    loaded = load_preset(original_path)
    assert loaded["name"] == "改名后的预设"
    assert loaded["source_meta"] == source_meta
    assert loaded["roles"]["reference_item"]["numbering"] == {
        "format": "[%1]",
        "style": "decimal",
        "start": 1,
    }
    assert loaded["roles"]["reference_item"]["left_cm"] == 0.74
    assert loaded["roles"]["body"]["apply_style"] is False
    assert loaded["table"]["width"] == "window"
    assert loaded["table"]["caption_position"] == "above"
    assert loaded["header"]["required_keyword"] == "学位论文"
    listed = list_presets(custom_dir=tmp_path)
    entry = next(item for item in listed if item["id"] == saved["id"])
    assert entry["name"] == "改名后的预设"


def test_builtin_update_and_delete_rejected(tmp_path: Path) -> None:
    builtin_files = {path.name: path.read_bytes() for path in presets_dir().glob("*.yaml")}
    with pytest.raises(PresetError) as exc_info:
        update_custom_preset("office_common", _preset("篡改"), custom_dir=tmp_path)
    assert "内置预设" in str(exc_info.value)
    assert {path.name: path.read_bytes() for path in presets_dir().glob("*.yaml")} == builtin_files

    detail = get_preset_detail("office_common", custom_dir=tmp_path)
    assert detail["builtin"] is True
    copied = save_imported_preset(detail["preset"], custom_dir=tmp_path)
    assert copied["id"] != "office_common"
    assert copied["builtin"] is False
    assert (tmp_path / f"{copied['id']}.yaml").is_file()


def test_import_yaml_expands_extends_and_rejects_bad_files(tmp_path: Path) -> None:
    source_dir = tmp_path / "incoming"
    source_dir.mkdir()
    imported = source_dir / "extended.yaml"
    imported.write_text(
        "name: 继承导入预设\nextends: office_common\nroles:\n  body:\n    size_pt: 15\n",
        encoding="utf-8",
    )
    custom_dir = tmp_path / "custom"
    result = import_preset_from_file(imported, custom_dir=custom_dir)
    saved_id = result["saved"]["id"]
    assert saved_id.startswith("custom_")
    loaded = load_preset(saved_id, custom_dir=custom_dir)
    assert loaded["extends"] is None
    assert loaded["name"] == "继承导入预设"
    assert loaded["roles"]["body"]["size_pt"] == 15
    assert loaded["roles"]["body"]["align"] == "justify"

    before_files = set(custom_dir.glob("*.yaml"))
    bad_yaml = source_dir / "bad.yaml"
    bad_yaml.write_text("name: [未闭合\n", encoding="utf-8")
    with pytest.raises(PresetError):
        import_preset_from_file(bad_yaml, custom_dir=custom_dir)
    invalid = source_dir / "invalid.yaml"
    invalid.write_text(
        yaml.safe_dump({"name": "坏预设", "roles": {"body": {"size_pt": -2}}}, allow_unicode=True),
        encoding="utf-8",
    )
    with pytest.raises(PresetError):
        import_preset_from_file(invalid, custom_dir=custom_dir)
    assert set(custom_dir.glob("*.yaml")) == before_files


def test_legacy_chinese_stem_read_update_delete(tmp_path: Path) -> None:
    legacy_path = tmp_path / "我的旧预设.yaml"
    legacy_path.write_text(
        yaml.safe_dump(_preset("我的旧预设"), allow_unicode=True, sort_keys=False),
        encoding="utf-8",
    )
    listed = list_presets(custom_dir=tmp_path)
    assert any(item["id"] == "我的旧预设" and item["file_stem"] == "我的旧预设" for item in listed)
    detail = get_preset_detail("我的旧预设", custom_dir=tmp_path)
    draft = detail["preset"]
    draft["name"] = "我的旧预设改"
    update_custom_preset("我的旧预设", draft, custom_dir=tmp_path)
    assert legacy_path.is_file()
    assert load_preset(legacy_path)["name"] == "我的旧预设改"


def test_builtin_conflict_is_listed_separately_and_builtin_not_shadowed(tmp_path: Path) -> None:
    conflict = tmp_path / "office_common.yaml"
    conflict.write_text(
        yaml.safe_dump(_preset("我的同名冲突预设"), allow_unicode=True, sort_keys=False),
        encoding="utf-8",
    )
    listed = list_presets(custom_dir=tmp_path)
    builtin = next(item for item in listed if item["id"] == "office_common")
    assert builtin["builtin"] is True
    assert builtin["name"] == "通用办公"
    custom = next(item for item in listed if item["id"] == "customfile__office_common")
    assert custom["builtin"] is False
    assert custom["file_stem"] == "office_common"
    assert "与内置同名" in custom["name"]

    assert load_preset("office_common", custom_dir=tmp_path)["name"] == "通用办公"
    assert load_preset("customfile__office_common", custom_dir=tmp_path)["name"] == "我的同名冲突预设"
    detail = get_preset_detail("customfile__office_common", custom_dir=tmp_path)
    assert detail["builtin"] is False
    assert Path(detail["path"]) == conflict


def test_path_traversal_and_invalid_ids_rejected(tmp_path: Path) -> None:
    for bad in ("../x", "..", "a/b", "a\\b", "", "."):
        with pytest.raises(PresetError) as exc_info:
            get_preset_detail(bad, custom_dir=tmp_path)
        assert "预设标识无效" in str(exc_info.value)
        with pytest.raises(PresetError):
            update_custom_preset(bad, _preset(), custom_dir=tmp_path)


def test_header_apply_style_and_source_meta_validation() -> None:
    good = validate_preset(
        {
            "name": "元数据",
            "source_meta": {"source_file_name": "a.docx", "created_from": "template_import"},
            "header": {
                "font_cn": "楷体",
                "font_en": "Times New Roman",
                "size_pt": 14,
                "bold": True,
                "align": "center",
                "text": "页眉",
                "required_keyword": "学位论文",
                "note": "保留额外键",
            },
            "roles": {"body": {"apply_style": False}},
        }
    )
    assert good["source_meta"]["created_from"] == "template_import"

    bad = {
        "name": "坏元数据",
        "header": {"font_cn": "", "font_en": 123, "size_pt": 0, "bold": "yes", "align": "top", "text": 9},
        "roles": {"body": {"apply_style": "false"}},
    }
    with pytest.raises(PresetError) as exc_info:
        validate_preset(bad)
    joined = "\n".join(exc_info.value.errors)
    for field in (
        "header.font_cn",
        "header.font_en",
        "header.size_pt",
        "header.bold",
        "header.align",
        "header.text",
        "roles.body.apply_style",
    ):
        assert field in joined


@pytest.fixture()
def _isolate_appdata(monkeypatch: pytest.MonkeyPatch, tmp_path: Path):
    monkeypatch.setenv("APPDATA", str(tmp_path / "roaming"))
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path / "local"))
    return tmp_path


def test_api_import_export_update_delete_and_conflict_cleanup(
    _isolate_appdata,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    import app.main as main_module
    from app.paths import custom_presets_dir
    from app.rules.spec import presets_dir

    api = main_module.Api()
    source = _isolate_appdata / "来件.yaml"
    source.write_text(
        yaml.safe_dump(
            _preset("导入后在界面显示", roles={"body": {"font_cn": "宋体", "size_pt": 13}}),
            allow_unicode=True,
            sort_keys=False,
        ),
        encoding="utf-8",
    )
    monkeypatch.setattr(main_module, "_open_file_dialog", lambda *a, **k: str(source))
    imported = api.import_preset_file()
    assert imported["ok"] is True
    saved_id = imported["saved"]["id"]
    assert saved_id.startswith("custom_")
    assert any(item["id"] == saved_id for item in imported["presets"])

    detail = api.get_preset_detail(saved_id)
    assert detail["ok"] is True
    assert detail["builtin"] is False
    assert detail["preset"]["name"] == "导入后在界面显示"

    draft = detail["preset"]
    draft["name"] = "改名后"
    updated = api.update_custom_preset(saved_id, draft)
    assert updated["ok"] is True
    assert updated["preset"]["name"] == "改名后"
    assert saved_id in [item["id"] for item in updated["presets"]]

    export_base = _isolate_appdata / "导出文件"
    monkeypatch.setattr(main_module, "_open_file_dialog", lambda *a, **k: str(export_base))
    exported = api.export_custom_preset(saved_id)
    assert exported["ok"] is True
    exported_path = Path(exported["path"])
    assert exported_path.suffix == ".yaml"
    assert exported_path.is_file()
    assert load_preset(exported_path)["name"] == "改名后"

    export_target = _isolate_appdata / "cancelled.yaml"
    monkeypatch.setattr(main_module, "_open_file_dialog", lambda *a, **k: "")
    cancelled = api.export_custom_preset(saved_id)
    assert cancelled == {"ok": True, "cancelled": True}
    assert not export_target.exists()

    # 同名冲突文件可安全删除，内置物理文件保持不变
    builtin_file = presets_dir() / "office_common.yaml"
    builtin_bytes = builtin_file.read_bytes()
    conflict_path = custom_presets_dir() / "office_common.yaml"
    conflict_path.parent.mkdir(parents=True, exist_ok=True)
    conflict_path.write_text(yaml.safe_dump(_preset("冲突自定义"), allow_unicode=True), encoding="utf-8")
    listed = api.get_bootstrap()["presets"]
    assert any(item["id"] == "office_common" and item["builtin"] for item in listed)
    assert any(item["id"] == "customfile__office_common" and not item["builtin"] for item in listed)
    deleted = api.delete_custom_preset("customfile__office_common")
    assert deleted["ok"] is True
    assert not conflict_path.exists()
    assert builtin_file.read_bytes() == builtin_bytes
    assert any(item["id"] == "office_common" and item["builtin"] for item in deleted["presets"])

    # 删除自定义正常项
    deleted2 = api.delete_custom_preset(saved_id)
    assert deleted2["ok"] is True
    assert not any(item["id"] == saved_id for item in deleted2["presets"])

    for bad in ("../evil", "a/b", "a\\b", "", "..", "."):
        res = api.delete_custom_preset(bad)
        assert res["ok"] is False
        assert "预设标识无效" in res["error"]
    missing = api.update_custom_preset("missing_xyz", _preset())
    assert missing["ok"] is False
    missing_detail = api.get_preset_detail("missing_xyz")
    assert missing_detail["ok"] is False


def test_api_delete_legacy_chinese_stem_preset(
    _isolate_appdata,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    import app.main as main_module
    from app.paths import custom_presets_dir

    cdir = custom_presets_dir()
    cdir.mkdir(parents=True, exist_ok=True)
    legacy = cdir / "中文旧预设.yaml"
    legacy.write_text(yaml.safe_dump(_preset("中文旧预设"), allow_unicode=True), encoding="utf-8")
    api = main_module.Api()
    detail = api.get_preset_detail("中文旧预设")
    assert detail["ok"] is True and detail["preset"]["name"] == "中文旧预设"
    draft = detail["preset"]
    draft["name"] = "中文旧预设改名"
    updated = api.update_custom_preset("中文旧预设", draft)
    assert updated["ok"] is True
    assert legacy.is_file()
    deleted = api.delete_custom_preset("中文旧预设")
    assert deleted["ok"] is True
    assert not legacy.exists()
