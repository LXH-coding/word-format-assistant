from __future__ import annotations

import copy
import os
import re
import secrets
import sys
import threading
import winreg
from datetime import datetime
from pathlib import Path
from typing import Any

import yaml

from app.paths import custom_presets_dir

ROLES = [
    "title",
    "cover_cn_info",
    "cover_en_title",
    "cover_en_info",
    "heading1",
    "heading2",
    "heading3",
    "body",
    "abstract_cn_body",
    "abstract_en_body",
    "keywords_cn",
    "keywords_en",
    "toc_item",
    "list_item",
    "caption_figure",
    "caption_table",
    "source_note",
    "table_text",
    "reference_item",
    "reference_continuation",
    "date",
    "attachment",
    "signature",
    "skip",
]

ROLE_LABELS = {
    "title": "标题",
    "cover_cn_info": "封面学位信息",
    "cover_en_title": "英文题目",
    "cover_en_info": "封面英文信息",
    "heading1": "一级标题",
    "heading2": "二级标题",
    "heading3": "三级标题",
    "body": "正文",
    "abstract_cn_body": "中文摘要正文",
    "abstract_en_body": "英文摘要正文",
    "keywords_cn": "中文关键词",
    "keywords_en": "英文关键词",
    "toc_item": "目录条目",
    "list_item": "列表项",
    "caption_figure": "图题",
    "caption_table": "表题",
    "source_note": "图表来源/注释",
    "table_text": "表格文字",
    "reference_item": "参考文献项",
    "reference_continuation": "参考文献续行",
    "date": "成文日期",
    "attachment": "附件说明",
    "signature": "落款",
    "skip": "跳过",
}

ALIGN_VALUES = {"left", "center", "right", "justify"}
LINE_SPACING_TYPES = {"exact", "multiple", "single"}
PAPER_NAMES = {"A4", "Letter", "A3"}


def presets_dir() -> Path:
    if getattr(sys, "frozen", False) and hasattr(sys, "_MEIPASS"):
        return Path(sys._MEIPASS) / "app" / "rules" / "presets"
    return Path(__file__).resolve().parent / "presets"


class PresetError(ValueError):
    def __init__(self, errors: list[str] | str) -> None:
        self.errors = [errors] if isinstance(errors, str) else list(errors)
        super().__init__("；".join(self.errors))


def _is_num(value: Any) -> bool:
    return isinstance(value, (int, float)) and not isinstance(value, bool)


def deep_merge(base: dict[str, Any], override: dict[str, Any]) -> dict[str, Any]:
    result = copy.deepcopy(base)
    for key, value in override.items():
        if isinstance(value, dict) and isinstance(result.get(key), dict):
            result[key] = deep_merge(result[key], value)
        else:
            result[key] = copy.deepcopy(value)
    return result


def _check_num(errors: list[str], field: str, value: Any, positive: bool = False, integer: bool = False) -> None:
    if not _is_num(value):
        errors.append(f"{field}: 不是数字（当前为 {value!r}）")
        return
    if integer and int(value) != value:
        errors.append(f"{field}: 必须是整数（当前为 {value!r}）")
        return
    if positive and value <= 0:
        errors.append(f"{field}: 必须是正数（当前为 {value!r}）")
    if not positive and value < 0:
        errors.append(f"{field}: 不能为负数（当前为 {value!r}）")


def _validate_role_spec(field: str, spec: Any, errors: list[str]) -> None:
    if not isinstance(spec, dict):
        errors.append(f"{field}: 必须是字典")
        return
    if "font_cn" in spec:
        fc = spec["font_cn"]
        if isinstance(fc, str):
            if not fc.strip():
                errors.append(f"{field}.font_cn: 字体名不能为空")
        elif isinstance(fc, list):
            if not fc or not all(isinstance(x, str) and x.strip() for x in fc):
                errors.append(f"{field}.font_cn: 字体候选列表不能为空且每项为非空字符串")
        else:
            errors.append(f"{field}.font_cn: 必须是字符串或字符串列表")
    if "font_en" in spec and (not isinstance(spec["font_en"], str) or not spec["font_en"].strip()):
        errors.append(f"{field}.font_en: 必须是非空字符串")
    if "size_pt" in spec:
        _check_num(errors, f"{field}.size_pt", spec["size_pt"], positive=True)
    if "bold" in spec and not isinstance(spec["bold"], bool):
        errors.append(f"{field}.bold: 必须是 true 或 false")
    if "align" in spec and spec["align"] not in ALIGN_VALUES:
        errors.append(f"{field}.align: 必须是 left / center / right / justify 之一（当前为 {spec['align']!r}）")
    if "line_spacing" in spec:
        ls = spec["line_spacing"]
        if not isinstance(ls, dict):
            errors.append(f"{field}.line_spacing: 必须是字典")
        elif ls.get("type") not in LINE_SPACING_TYPES:
            errors.append(f"{field}.line_spacing.type: 必须是 exact / multiple / single 之一")
        elif ls.get("type") == "exact":
            _check_num(errors, f"{field}.line_spacing.pt", ls.get("pt"), positive=True)
        elif ls.get("type") == "multiple":
            _check_num(errors, f"{field}.line_spacing.value", ls.get("value"), positive=True)
    for key in ("space_before_pt", "space_after_pt"):
        if key in spec:
            _check_num(errors, f"{field}.{key}", spec[key])
    for key in ("space_before_lines", "space_after_lines"):
        if key in spec:
            _check_num(errors, f"{field}.{key}", spec[key])
    if "page_break_before" in spec and not isinstance(spec["page_break_before"], bool):
        errors.append(f"{field}.page_break_before: 必须是 true 或 false")
    for key in (
        "first_line_chars",
        "left_chars",
        "right_chars",
        "hanging_chars",
        "left_cm",
        "hanging_cm",
    ):
        if key in spec and not _is_num(spec[key]):
            errors.append(f"{field}.{key}: 不是数字（当前为 {spec[key]!r}）")
        elif key in spec and _is_num(spec[key]) and spec[key] < 0:
            errors.append(f"{field}.{key}: 不能为负数（当前为 {spec[key]!r}）")
    if "outline_level" in spec:
        ol = spec["outline_level"]
        if not _is_num(ol) or int(ol) != ol or not (1 <= int(ol) <= 10):
            errors.append(f"{field}.outline_level: 必须是 1 到 10 的整数")
    if "style_name" in spec and not isinstance(spec["style_name"], str):
        errors.append(f"{field}.style_name: 必须是字符串")
    if "apply_style" in spec and not isinstance(spec["apply_style"], bool):
        errors.append(f"{field}.apply_style: 必须是 true 或 false")
    if "numbering" in spec:
        numbering = spec["numbering"]
        if not isinstance(numbering, dict):
            errors.append(f"{field}.numbering: 必须是字典")
        else:
            fmt = numbering.get("format")
            if not isinstance(fmt, str) or not fmt.strip():
                errors.append(f"{field}.numbering.format: 必须是非空字符串")
            elif "%1" not in fmt:
                errors.append(f"{field}.numbering.format: 必须包含 %1 编号占位符")
            if numbering.get("style", "decimal") != "decimal":
                errors.append(f"{field}.numbering.style: 目前仅支持 decimal")
            if "start" in numbering:
                _check_num(errors, f"{field}.numbering.start", numbering["start"], positive=True, integer=True)


def validate_preset(data: Any) -> dict[str, Any]:
    errors: list[str] = []
    if not isinstance(data, dict):
        raise PresetError("预设根节点必须是字典（mapping）")

    if "name" in data and (not isinstance(data["name"], str) or not data["name"].strip()):
        errors.append("name: 必须是非空字符串")
    if "version" in data and not _is_num(data["version"]):
        errors.append("version: 必须是数字")
    if data.get("extends") is not None and not isinstance(data.get("extends"), str):
        errors.append("extends: 必须是字符串或 null")

    page = data.get("page")
    if page is not None:
        if not isinstance(page, dict):
            errors.append("page: 必须是字典")
        else:
            if "paper" in page and page["paper"] not in PAPER_NAMES:
                errors.append(f"page.paper: 必须是 A4 / Letter / A3 之一（当前为 {page['paper']!r}）")
            for key in (
                "margin_top_mm",
                "margin_bottom_mm",
                "margin_left_mm",
                "margin_right_mm",
                "header_mm",
                "footer_mm",
            ):
                if key in page:
                    _check_num(errors, f"page.{key}", page[key])

    header = data.get("header")
    if header is not None:
        if not isinstance(header, dict):
            errors.append("header: 必须是字典")
        else:
            if "text" in header and not isinstance(header["text"], str):
                errors.append("header.text: 必须是字符串")
            for key in ("font_cn", "font_en"):
                if key in header and (not isinstance(header[key], str) or not header[key].strip()):
                    errors.append(f"header.{key}: 必须是非空字符串")
            if "size_pt" in header:
                _check_num(errors, "header.size_pt", header["size_pt"], positive=True)
            if "bold" in header and not isinstance(header["bold"], bool):
                errors.append("header.bold: 必须是 true 或 false")
            if "align" in header and header["align"] not in ALIGN_VALUES:
                errors.append(f"header.align: 必须是 left / center / right / justify 之一（当前为 {header['align']!r}）")

    pn = data.get("page_number")
    if pn is not None:
        if not isinstance(pn, dict):
            errors.append("page_number: 必须是字典")
        else:
            if "format" in pn and not isinstance(pn["format"], str):
                errors.append("page_number.format: 必须是字符串")
            if "position" in pn and pn["position"] not in {"left", "center", "right", "outside"}:
                errors.append("page_number.position: 必须是 left / center / right / outside 之一")
            if "font_en" in pn and not isinstance(pn["font_en"], str):
                errors.append("page_number.font_en: 必须是字符串")
            if "size_pt" in pn:
                _check_num(errors, "page_number.size_pt", pn["size_pt"], positive=True)

    roles = data.get("roles")
    if roles is not None:
        if not isinstance(roles, dict):
            errors.append("roles: 必须是字典")
        else:
            for role, spec in roles.items():
                if role not in ROLES:
                    errors.append(f"roles.{role}: 不支持的角色名")
                else:
                    _validate_role_spec(f"roles.{role}", spec, errors)

    table = data.get("table")
    if table is not None:
        if not isinstance(table, dict):
            errors.append("table: 必须是字典")
        else:
            if "style" in table and table["style"] not in {"three_line", "grid", "none"}:
                errors.append("table.style: 必须是 three_line / grid / none 之一")
            for key in ("top_pt", "bottom_pt", "header_line_pt"):
                if key in table:
                    _check_num(errors, f"table.{key}", table[key])
            if "header_rows" in table:
                _check_num(errors, "table.header_rows", table["header_rows"], integer=True)
            if "row_height_min_mm" in table:
                _check_num(errors, "table.row_height_min_mm", table["row_height_min_mm"])
            if "align" in table and table["align"] not in ALIGN_VALUES:
                errors.append("table.align: 必须是 left / center / right / justify 之一")
            if "repeat_header" in table and not isinstance(table["repeat_header"], bool):
                errors.append("table.repeat_header: 必须是 true 或 false")
            if "move_caption" in table and not isinstance(table["move_caption"], bool):
                errors.append("table.move_caption: 必须是 true 或 false")
            if "caption_position" in table and table["caption_position"] not in {"above", "below"}:
                errors.append("table.caption_position: 必须是 above 或 below")

    figure = data.get("figure")
    if figure is not None:
        if not isinstance(figure, dict):
            errors.append("figure: 必须是字典")
        else:
            for key in ("centered", "keep_with_caption"):
                if key in figure and not isinstance(figure[key], bool):
                    errors.append(f"figure.{key}: 必须是 true 或 false")

    citations = data.get("citations")
    if citations is not None:
        if not isinstance(citations, dict):
            errors.append("citations: 必须是字典")
        else:
            if "superscript" in citations and not isinstance(citations["superscript"], bool):
                errors.append("citations.superscript: 必须是 true 或 false")
            roles = citations.get("roles")
            if roles is not None:
                if not isinstance(roles, list) or not all(isinstance(role, str) for role in roles):
                    errors.append("citations.roles: 必须是角色名列表")
                else:
                    for role in roles:
                        if role not in ROLES:
                            errors.append(f"citations.roles: 不支持的角色名 {role!r}")
                        elif role == "skip":
                            errors.append("citations.roles: 不能包含 skip 角色")

    if errors:
        raise PresetError(errors)
    return data


_ALIAS = {
    "仿宋": "FangSong",
    "仿宋_GB2312": "FangSong_GB2312",
    "楷体": "KaiTi",
    "楷体_GB2312": "KaiTi_GB2312",
    "宋体": "SimSun",
    "黑体": "SimHei",
    "微软雅黑": "Microsoft YaHei",
}
_ALIAS.update({v: k for k, v in list(_ALIAS.items())})


def installed_fonts_from_registry() -> set[str]:
    fonts: set[str] = set()
    for hive in (winreg.HKEY_LOCAL_MACHINE, winreg.HKEY_CURRENT_USER):
        try:
            with winreg.OpenKey(hive, r"SOFTWARE\Microsoft\Windows NT\CurrentVersion\Fonts") as key:
                index = 0
                while True:
                    try:
                        name, _, _ = winreg.EnumValue(key, index)
                    except OSError:
                        break
                    index += 1
                    cleaned = re.sub(r"\s*\([^)]*\)\s*$", "", name).strip()
                    for part in cleaned.split(" & "):
                        part = part.strip()
                        if part:
                            fonts.add(part)
                            if part in _ALIAS:
                                fonts.add(_ALIAS[part])
        except OSError:
            continue
    return fonts


def get_installed_fonts(app: Any | None = None) -> set[str]:
    if app is not None:
        try:
            fn = app.FontNames
            count = int(fn.Count)
            names = set()
            for i in range(1, count + 1):
                try:
                    value = str(fn(i) or "").strip()
                    if value:
                        names.add(value)
                except Exception:
                    continue
            if names:
                return names
        except Exception:
            pass
    return installed_fonts_from_registry()


def resolve_fonts(preset: dict[str, Any], available_fonts: set[str] | None = None) -> tuple[dict[str, Any], list[str]]:
    resolved = copy.deepcopy(preset)
    warnings: list[str] = []
    fonts = available_fonts if available_fonts is not None else installed_fonts_from_registry()
    lower_map = {name.lower(): name for name in fonts}

    def pick(candidates: list[str], field_label: str) -> str:
        for cand in candidates:
            key = cand.lower()
            if key in lower_map:
                return lower_map[key]
            alias = _ALIAS.get(cand)
            if alias and alias.lower() in lower_map:
                return cand
        fallback = candidates[0]
        warnings.append(f"{field_label}：本机未安装候选字体 {' / '.join(candidates)}，已按 {fallback} 写入（显示可能替换）")
        return fallback

    for role, spec in (resolved.get("roles") or {}).items():
        if not isinstance(spec, dict):
            continue
        if "font_cn" in spec:
            raw = spec["font_cn"]
            candidates = [raw] if isinstance(raw, str) else list(raw)
            spec["font_cn"] = pick(candidates, f"角色 {ROLE_LABELS.get(role, role)} 中文字体")
        if "font_en" in spec and isinstance(spec["font_en"], str):
            fe = spec["font_en"]
            if fe.lower() not in lower_map:
                warnings.append(f"角色 {ROLE_LABELS.get(role, role)} 西文字体 {fe} 未在本机字体列表中找到")
    return resolved, warnings


def _load_yaml_file(path: Path) -> dict[str, Any]:
    try:
        data = yaml.safe_load(path.read_text(encoding="utf-8-sig"))
    except yaml.YAMLError as exc:
        raise PresetError(f"预设文件 {path.name} 不是有效 YAML：{exc}") from exc
    if not isinstance(data, dict):
        raise PresetError(f"预设文件 {path.name} 内容为空或不是字典")
    data.setdefault("name", path.stem)
    return data


def _candidate_dirs(custom_dir: Path | None = None) -> list[Path]:
    return [custom_dir or custom_presets_dir(), presets_dir()]


def _clean_preset_stem(stem: str) -> str:
    raw = str(stem or "")
    if raw.startswith("customfile__"):
        raw = raw[len("customfile__") :]
    return raw


def find_preset_file(ref: str, custom_dir: Path | None = None) -> Path:
    direct = Path(ref)
    if direct.suffix.lower() in (".yaml", ".yml") and direct.is_file():
        return direct
    cdir = custom_dir or custom_presets_dir()
    builtin_dir = presets_dir()
    ref_key = _clean_preset_stem(ref)
    custom_conflict = str(ref).startswith("customfile__")
    exact_dirs = (cdir,) if custom_conflict else (builtin_dir, cdir)
    # 内置 id 与文件优先：自定义目录中即使存在同名冲突文件，也不能顶掉内置预设。
    for folder in exact_dirs:
        if not folder.is_dir():
            continue
        for suffix in (".yaml", ".yml"):
            exact = folder / f"{ref_key}{suffix}"
            if exact.is_file():
                return exact
    name_dirs = (cdir,) if custom_conflict else (cdir, builtin_dir)
    for folder in name_dirs:
        if not folder.is_dir():
            continue
        for path in sorted(folder.glob("*.yaml")) + sorted(folder.glob("*.yml")):
            try:
                data = yaml.safe_load(path.read_text(encoding="utf-8-sig")) or {}
                if isinstance(data, dict) and data.get("name") == ref:
                    return path
            except Exception:
                continue
    raise PresetError(f"找不到预设「{ref}」，请确认内置预设或自定义预设是否存在")


def load_preset(ref: str | Path | dict[str, Any], custom_dir: Path | None = None) -> dict[str, Any]:
    def _load(item: str | Path | dict[str, Any], stack: list[str]) -> dict[str, Any]:
        if isinstance(item, dict):
            data = copy.deepcopy(item)
            data.setdefault("name", "未命名预设")
            key_label = f"inline:{data['name']}"
            path = None
        else:
            path = find_preset_file(str(item), custom_dir)
            data = _load_yaml_file(path)
            key_label = path.stem

        if key_label in stack:
            chain = " -> ".join(stack + [key_label])
            raise PresetError(f"预设继承存在循环：{chain}")

        parent_ref = data.get("extends")
        if parent_ref:
            parent = _load(parent_ref, stack + [key_label])
            child = {k: v for k, v in data.items() if k != "extends"}
            merged = deep_merge(parent, child)
            merged["extends"] = None
        else:
            merged = {k: v for k, v in data.items() if k != "extends"}
            merged["extends"] = None
        return validate_preset(merged)

    return _load(ref, [])


def _builtin_stems() -> set[str]:
    folder = presets_dir()
    if not folder.is_dir():
        return set()
    return {path.stem for path in list(folder.glob("*.yaml")) + list(folder.glob("*.yml"))}


def _custom_paths(folder: Path) -> list[Path]:
    if not folder.is_dir():
        return []
    return sorted(folder.glob("*.yaml")) + sorted(folder.glob("*.yml"))


def list_presets(custom_dir: Path | None = None) -> list[dict[str, Any]]:
    items: list[dict[str, Any]] = []
    builtin_ids: set[str] = set()
    builtin = presets_dir()
    if builtin.is_dir():
        for path in sorted(builtin.glob("*.yaml")):
            try:
                data = _load_yaml_file(path)
            except PresetError:
                continue
            items.append({"id": path.stem, "name": str(data.get("name") or path.stem), "builtin": True})
            builtin_ids.add(path.stem)

    cdir = custom_dir or custom_presets_dir()
    seen_custom_ids: set[str] = set()
    for path in _custom_paths(cdir):
        try:
            data = _load_yaml_file(path)
        except PresetError:
            continue
        stem = path.stem
        name = str(data.get("name") or stem)
        if stem in builtin_ids:
            pid = f"customfile__{stem}"
            name = f"{name}（与内置同名）"
        else:
            pid = stem
        if pid in seen_custom_ids or (not stem in builtin_ids and pid in builtin_ids):
            continue
        seen_custom_ids.add(pid)
        items.append({"id": pid, "name": name, "builtin": False, "file_stem": stem})
    return items


def _safe_stem(text: str) -> str:
    cleaned = re.sub(r'[\\/:*?"<>|]', "_", text).strip().strip(".")
    return cleaned or "custom_preset"


def _is_safe_preset_id(value: Any) -> bool:
    if not isinstance(value, str) or not value:
        return False
    if value in (".", "..") or ".." in value:
        return False
    if "/" in value or "\\" in value or Path(value).name != value:
        return False
    return True


def _new_custom_stem(custom_dir: Path) -> str:
    builtin_stems = _builtin_stems()
    for _ in range(200):
        stem = f"custom_{datetime.now().strftime('%Y%m%d-%H%M%S')}-{secrets.token_hex(2)}"
        if stem in builtin_stems:
            continue
        if any((custom_dir / f"{stem}{suffix}").exists() for suffix in (".yaml", ".yml")):
            continue
        return stem
    raise PresetError("无法生成唯一的自定义预设标识，请稍后重试")


def _normalize_new_preset(
    preset: Any,
    source_meta: dict[str, Any] | None = None,
    *,
    apply_source_meta: bool = False,
) -> dict[str, Any]:
    if not isinstance(preset, dict):
        raise PresetError("预设根节点必须是字典（mapping）")
    clean = copy.deepcopy(preset)
    clean.setdefault("name", "自定义预设")
    try:
        clean["version"] = int(clean.get("version", 1))
    except (TypeError, ValueError) as exc:
        raise PresetError("version: 必须是整数") from exc
    clean["extends"] = None
    if apply_source_meta and source_meta is not None:
        clean["source_meta"] = copy.deepcopy(source_meta)
    return validate_preset(clean)


def _write_new_custom_file(
    clean: dict[str, Any],
    custom_dir: Path | None = None,
    filename: str | None = None,
) -> dict[str, Any]:
    cdir = custom_dir or custom_presets_dir()
    cdir.mkdir(parents=True, exist_ok=True)
    target: Path | None = None
    if filename:
        stem = _safe_stem(filename)
        if stem not in _builtin_stems() and not any((cdir / f"{stem}{s}").exists() for s in (".yaml", ".yml")):
            target = cdir / f"{stem}.yaml"
    if target is None:
        stem = _new_custom_stem(cdir)
        target = cdir / f"{stem}.yaml"
    text = yaml.safe_dump(clean, allow_unicode=True, sort_keys=False, default_flow_style=False)
    try:
        with target.open("x", encoding="utf-8") as handle:
            handle.write(text)
    except FileExistsError:
        stem = _new_custom_stem(cdir)
        target = cdir / f"{stem}.yaml"
        with target.open("x", encoding="utf-8") as handle:
            handle.write(text)
    return {"id": target.stem, "name": clean["name"], "builtin": False, "path": str(target)}


def save_custom_preset(
    preset: dict[str, Any],
    custom_dir: Path | None = None,
    filename: str | None = None,
) -> dict[str, Any]:
    clean = _normalize_new_preset(preset)
    return _write_new_custom_file(clean, custom_dir=custom_dir, filename=filename)


def save_imported_preset(
    draft: dict[str, Any],
    source_meta: dict[str, Any] | None = None,
    custom_dir: Path | None = None,
) -> dict[str, Any]:
    clean = _normalize_new_preset(draft, source_meta=source_meta, apply_source_meta=True)
    return _write_new_custom_file(clean, custom_dir=custom_dir)


def _resolve_entry(preset_id: str, custom_dir: Path | None = None) -> dict[str, Any] | None:
    if not _is_safe_preset_id(preset_id):
        raise PresetError("预设标识无效")
    for item in list_presets(custom_dir=custom_dir):
        if item["id"] == preset_id:
            return item
    return None


def _custom_file_for_entry(entry: dict[str, Any], custom_dir: Path | None = None) -> Path:
    stem = str(entry.get("file_stem") or _clean_preset_stem(str(entry.get("id") or "")))
    if not _is_safe_preset_id(stem):
        raise PresetError("预设标识无效")
    cdir = custom_dir or custom_presets_dir()
    resolved_custom = cdir.resolve()
    for suffix in (".yaml", ".yml"):
        candidate = cdir / f"{stem}{suffix}"
        try:
            if candidate.is_file() and candidate.resolve().parent == resolved_custom and candidate.parent == cdir:
                return candidate
        except OSError:
            continue
    raise PresetError(f"找不到自定义预设「{entry.get('id') or stem}」")


def get_preset_detail(preset_id: str, custom_dir: Path | None = None) -> dict[str, Any]:
    entry = _resolve_entry(preset_id, custom_dir=custom_dir)
    if entry is None:
        raise PresetError(f"找不到预设「{preset_id}」")
    if entry.get("builtin"):
        path = presets_dir() / f"{entry['id']}.yaml"
        if not path.is_file():
            path = presets_dir() / f"{entry['id']}.yml"
        preset = load_preset(path, custom_dir=custom_dir)
        return {"preset": preset, "path": str(path), "builtin": True}
    path = _custom_file_for_entry(entry, custom_dir=custom_dir)
    preset = load_preset(path, custom_dir=custom_dir)
    return {"preset": preset, "path": str(path), "builtin": False}


def update_custom_preset(
    preset_id: str,
    draft: dict[str, Any],
    custom_dir: Path | None = None,
) -> dict[str, Any]:
    if not _is_safe_preset_id(preset_id):
        raise PresetError("预设标识无效")
    entry = _resolve_entry(preset_id, custom_dir=custom_dir)
    if entry is None:
        raise PresetError(f"找不到自定义预设「{preset_id}」")
    if entry.get("builtin"):
        raise PresetError(f"内置预设「{preset_id}」不能修改，请另存为自定义预设")
    if not isinstance(draft, dict):
        raise PresetError("预设根节点必须是字典（mapping）")
    path = _custom_file_for_entry(entry, custom_dir=custom_dir)
    clean = copy.deepcopy(draft)
    if "source_meta" not in clean:
        try:
            old = yaml.safe_load(path.read_text(encoding="utf-8-sig")) or {}
        except Exception:
            old = {}
        if isinstance(old, dict) and "source_meta" in old:
            clean["source_meta"] = copy.deepcopy(old["source_meta"])
    clean.setdefault("name", "自定义预设")
    try:
        clean["version"] = int(clean.get("version", 1))
    except (TypeError, ValueError) as exc:
        raise PresetError("version: 必须是整数") from exc
    clean["extends"] = None
    validate_preset(clean)
    text = yaml.safe_dump(clean, allow_unicode=True, sort_keys=False, default_flow_style=False)
    tmp_path = path.with_name(f".{path.name}.{os.getpid()}.{threading.get_ident()}.tmp")
    try:
        tmp_path.write_text(text, encoding="utf-8")
        os.replace(tmp_path, path)
    finally:
        try:
            if tmp_path.exists():
                tmp_path.unlink(missing_ok=True)
        except OSError:
            pass
    return {"preset": clean, "presets": list_presets(custom_dir=custom_dir), "path": str(path)}


def import_preset_from_file(source_path: str | Path, custom_dir: Path | None = None) -> dict[str, Any]:
    path = Path(source_path)
    if not path.is_file():
        raise PresetError(f"找不到 YAML 文件：{path}")
    try:
        raw = yaml.safe_load(path.read_text(encoding="utf-8-sig"))
    except yaml.YAMLError as exc:
        raise PresetError(f"YAML 解析失败：{exc}") from exc
    if not isinstance(raw, dict):
        raise PresetError("YAML 内容为空或不是字典")
    expanded = load_preset(path, custom_dir=custom_dir)
    expanded.setdefault("name", path.stem)
    saved = save_imported_preset(expanded, custom_dir=custom_dir)
    return {
        "saved": {
            "id": saved["id"],
            "name": saved["name"],
            "builtin": False,
            "path": saved.get("path"),
        },
        "presets": list_presets(custom_dir=custom_dir),
        "preset": copy.deepcopy(expanded),
    }
