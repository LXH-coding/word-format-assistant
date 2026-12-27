from __future__ import annotations

import re
from typing import Any

from app.com.connect import OfficeError, attach, com_apartment, retry
from app.com.doc import ALIGN_TO_WD, citation_ranges, is_in_table, resolve_style
from app.com.undo import UndoGroup
from app.engine.plan import compute_plan, verify_fingerprints
from app.engine.snapshot import save_snapshot
from app.rules.citations import CITATION_RE
from app.rules.spec import get_installed_fonts, resolve_fonts

SCOPE_LABELS = {
    "all": "一键规范化",
    "font": "字体规范化",
    "paragraph": "段落规范化",
    "heading": "标题层级规范化",
    "header_footer": "页眉页脚规范化",
    "table": "表格规范化",
}

_PAPER_TO_WD = {"Letter": 1, "A3": 6, "A4": 7}
_CM_TO_PT = 72.0 / 2.54
_REFERENCE_LABEL_RE = re.compile(r"^\s*[\[［]\s*\d+\s*[\]］][\s\u3000]*")
_REFERENCE_NUM_LABEL_RE = re.compile(r"^\s*\d+\s*(?:[.．](?!\d)|、)[\s\u3000]*")
_REFERENCE_LIST_STRING_RE = re.compile(r"^\s*[\[［]\s*\d+\s*[\]］]")
_REF_FIELD_RE = re.compile(r"\bREF\b", re.IGNORECASE)
_MERGEFORMAT_RE = re.compile(r"\\\*\s*MERGEFORMAT\b", re.IGNORECASE)


def _line_width_enum(pt: float) -> int:
    value = float(pt)
    for threshold, code in ((0.3, 2), (0.55, 4), (0.8, 6), (1.1, 8), (1.6, 12), (2.5, 18)):
        if value <= threshold:
            return code
    return 24


def _set_border(borders: Any, border_id: int, line_style: int, width_pt: float | None = None, warnings: list[str] | None = None) -> None:
    try:
        b = borders(border_id)
        b.LineStyle = line_style
        if line_style != 0 and width_pt is not None:
            b.LineWidth = _line_width_enum(width_pt)
            try:
                b.Color = 0
            except Exception:
                pass
    except Exception as exc:
        if warnings is not None:
            warnings.append(f"部分表格边框设置被跳过：{exc}")


def _apply_font(rng: Any, target: dict[str, Any], scope: str, warnings: list[str]) -> None:
    if "font_cn" in target:
        val = target["font_cn"]
        try:
            rng.Font.NameFarEast = val
        except Exception as exc:
            warnings.append(f"中文字体「{val}」设置失败：{exc}")
    if "font_en" in target:
        val = target["font_en"]
        try:
            rng.Font.Name = val
            try:
                rng.Font.NameAscii = val
            except Exception:
                pass
        except Exception as exc:
            warnings.append(f"西文字体「{val}」设置失败：{exc}")
    if "size_pt" in target:
        try:
            rng.Font.Size = float(target["size_pt"])
        except Exception as exc:
            warnings.append(f"字号设置失败：{exc}")
    if "bold" in target:
        try:
            rng.Font.Bold = -1 if target["bold"] else 0
        except Exception as exc:
            warnings.append(f"加粗设置失败：{exc}")


def _apply_para_format(pf: Any, target: dict[str, Any], size_pt: float, warnings: list[str]) -> None:
    if "align" in target and target["align"] in ALIGN_TO_WD:
        try:
            pf.Alignment = ALIGN_TO_WD[target["align"]]
        except Exception as exc:
            warnings.append(f"对齐方式设置失败：{exc}")
    if "line_spacing" in target:
        ls = target["line_spacing"] or {}
        try:
            t = ls.get("type")
            if t == "exact":
                pf.LineSpacingRule = 4
                pf.LineSpacing = float(ls["pt"])
            elif t == "multiple":
                pf.LineSpacingRule = 5
                pf.LineSpacing = float(ls["value"]) * 12.0
            elif t == "single":
                pf.LineSpacingRule = 0
        except Exception as exc:
            warnings.append(f"行距设置失败：{exc}")

    hanging_cm = "hanging_cm" in target
    if (
        "first_line_chars" in target
        and not hanging_cm
        and not ("hanging_chars" in target and target["hanging_chars"])
    ):
        val = float(target["first_line_chars"])
        try:
            pf.CharacterUnitFirstLineIndent = val
        except Exception:
            try:
                pf.FirstLineIndent = val * size_pt
            except Exception as exc:
                warnings.append(f"首行缩进设置失败：{exc}")

    if "hanging_chars" in target and not hanging_cm:
        val = float(target["hanging_chars"])
        try:
            pf.CharacterUnitFirstLineIndent = -val if val else 0.0
        except Exception:
            try:
                pf.FirstLineIndent = -val * size_pt
            except Exception as exc:
                warnings.append(f"悬挂缩进设置失败：{exc}")

    if hanging_cm:
        try:
            pf.FirstLineIndent = -float(target["hanging_cm"]) * _CM_TO_PT
        except Exception as exc:
            warnings.append(f"悬挂缩进设置失败：{exc}")

    if "left_cm" in target:
        try:
            pf.LeftIndent = float(target["left_cm"]) * _CM_TO_PT
        except Exception as exc:
            warnings.append(f"左缩进设置失败：{exc}")

    for key, char_attr, pt_attr in (
        ("left_chars", "CharacterUnitLeftIndent", "LeftIndent"),
        ("right_chars", "CharacterUnitRightIndent", "RightIndent"),
    ):
        if key in target:
            if key == "left_chars" and "left_cm" in target:
                continue
            val = float(target[key])
            try:
                setattr(pf, char_attr, val)
            except Exception:
                try:
                    setattr(pf, pt_attr, val * size_pt)
                except Exception as exc:
                    warnings.append(f"缩进设置失败：{exc}")

    if "space_before_pt" in target:
        if "space_before_lines" not in target:
            try:
                pf.LineUnitBefore = 0.0
            except Exception:
                pass
        try:
            pf.SpaceBefore = float(target["space_before_pt"])
        except Exception:
            pass
    if "space_after_pt" in target:
        if "space_after_lines" not in target:
            try:
                pf.LineUnitAfter = 0.0
            except Exception:
                pass
        try:
            pf.SpaceAfter = float(target["space_after_pt"])
        except Exception:
            pass
    for line_key, line_attrs, pt_attr in (
        ("space_before_lines", ("LineUnitBefore", "SpaceBeforeLines"), "SpaceBefore"),
        ("space_after_lines", ("LineUnitAfter", "SpaceAfterLines"), "SpaceAfter"),
    ):
        if line_key in target:
            lv = float(target[line_key])
            applied = False
            for line_attr in line_attrs:
                try:
                    setattr(pf, line_attr, lv)
                    applied = True
                    break
                except Exception:
                    continue
            if not applied:
                try:
                    setattr(pf, pt_attr, round(12.0 * lv, 2))
                except Exception:
                    pass
    if "page_break_before" in target:
        try:
            pf.PageBreakBefore = -1 if target["page_break_before"] else 0
        except Exception as exc:
            warnings.append(f"段前分页设置失败：{exc}")
    if "outline_level" in target:
        try:
            pf.OutlineLevel = int(target["outline_level"])
        except Exception:
            pass


def _strip_leading_reference_label(rng: Any, *, allow_numeric: bool = True) -> str | None:
    try:
        text = str(rng.Text or "").rstrip("\r\x07\x0b\x0c")
    except Exception:
        return None
    match = _REFERENCE_LABEL_RE.match(text)
    if not match and allow_numeric:
        match = _REFERENCE_NUM_LABEL_RE.match(text)
    if not match:
        return None
    prefix = match.group(0)
    try:
        start = int(rng.Start)
        try:
            end_limit = int(rng.End)
        except Exception:
            end_limit = start + len(text)
        end = min(start + len(prefix), end_limit)
        if end <= start:
            return None
        sub = rng.Duplicate
        sub.SetRange(start, end)
        sub.Delete()
    except Exception:
        return None
    return prefix


def _restore_reference_prefix(rng: Any, prefix: str, warnings: list[str]) -> None:
    try:
        rng.InsertBefore(prefix)
        return
    except Exception:
        pass
    try:
        rng.Text = prefix + str(rng.Text or "")
    except Exception as exc:
        warnings.append(f"参考文献编号回退失败：{exc}")


def _set_reference_indents(rng: Any, left_cm: float, warnings: list[str]) -> None:
    try:
        paragraph_format = rng.ParagraphFormat
        paragraph_format.LeftIndent = float(left_cm) * _CM_TO_PT
        paragraph_format.FirstLineIndent = -float(left_cm) * _CM_TO_PT
    except Exception as exc:
        warnings.append(f"参考文献缩进设置失败：{exc}")


def _apply_reference_numbering(
    doc: Any,
    rng: Any,
    format_text: str,
    left_cm: float,
    continue_previous: bool,
    warnings: list[str],
    template: Any | None = None,
    force: bool = False,
) -> tuple[bool, Any | None]:
    try:
        list_format = rng.ListFormat
    except Exception as exc:
        warnings.append(f"参考文献自动编号失败：{exc}")
        _set_reference_indents(rng, left_cm, warnings)
        return False, template

    if not force:
        try:
            if _REFERENCE_LIST_STRING_RE.match(str(list_format.ListString or "")):
                return True, template if template is not None else list_format.ListTemplate
        except Exception:
            pass

    if template is None:
        try:
            list_format.ApplyNumberDefault()
            template = list_format.ListTemplate
            level = template.ListLevels(1)
            level.NumberFormat = str(format_text)
            level.NumberStyle = 0
            level.NumberPosition = 0
            level.TextPosition = float(left_cm) * _CM_TO_PT
            try:
                level.TrailingCharacter = 0
            except Exception:
                pass
            try:
                level.Alignment = 0
            except Exception:
                pass
        except Exception as exc:
            warnings.append(f"参考文献自动编号失败：{exc}")
            try:
                list_format.RemoveNumbers()
            except Exception:
                pass
            _set_reference_indents(rng, left_cm, warnings)
            return False, None

    last_error: Exception | None = None
    apply_with_level = getattr(list_format, "ApplyListTemplateWithLevel", None)
    if callable(apply_with_level):
        try:
            apply_with_level(template, bool(continue_previous), 2)
            return True, template
        except Exception as exc:
            last_error = exc

    apply_template = getattr(list_format, "ApplyListTemplate", None)
    if callable(apply_template):
        try:
            apply_template(template, bool(continue_previous), 2, 2)
            return True, template
        except Exception as exc:
            last_error = exc

    if not callable(apply_with_level) and not callable(apply_template):
        # ApplyNumberDefault plus ListTemplate customization already applies the list.
        return True, template

    warnings.append(f"参考文献自动编号失败：{last_error or '列表模板应用接口不可用'}")
    try:
        list_format.RemoveNumbers()
    except Exception:
        pass
    _set_reference_indents(rng, left_cm, warnings)
    return False, template


def _ensure_citation_field_mergeformat(rng: Any, warnings: list[str]) -> None:
    try:
        fields = rng.Fields
        count = int(fields.Count)
    except Exception:
        return
    for index in range(1, count + 1):
        try:
            field = fields(index)
            code = field.Code
            code_text = str(code.Text or "")
            if not _REF_FIELD_RE.search(code_text):
                continue
            if not CITATION_RE.search(str(field.Result.Text or "")):
                continue
            if _MERGEFORMAT_RE.search(code_text):
                continue
            separator = "" if code_text.endswith((" ", "\t", "\r", "\n")) else " "
            code.Text = f"{code_text}{separator}\\* MERGEFORMAT "
        except Exception as exc:
            warnings.append(f"引用域更新格式保留设置失败：{exc}")


def _apply_citation_superscript(doc: Any, rng: Any, warnings: list[str]) -> int:
    _ensure_citation_field_mergeformat(rng, warnings)
    ranges = citation_ranges(doc, rng)
    applied = 0
    for start, end in ranges:
        try:
            sub = rng.Duplicate
            sub.SetRange(start, end)
            sub.Font.Superscript = -1
            applied += 1
        except Exception as exc:
            warnings.append(f"引用上标设置失败：{exc}")
    return applied


def _reference_blocks(items: list[dict[str, Any]]) -> list[list[dict[str, Any]]]:
    blocks: list[list[dict[str, Any]]] = []
    current: list[dict[str, Any]] = []
    previous_index: int | None = None
    for item in items:
        target = item.get("target") or {}
        if item.get("role") != "reference_item" or not target.get("auto_number"):
            continue
        try:
            para_index = int(item["para_index"])
        except (KeyError, TypeError, ValueError):
            continue
        if current and previous_index is not None and para_index != previous_index + 1:
            blocks.append(current)
            current = []
        current.append(item)
        previous_index = para_index
    if current:
        blocks.append(current)
    return blocks


def _apply_page_and_header_footer(
    doc: Any,
    preset: dict[str, Any],
    warnings: list[str],
    include_page_setup: bool = False,
) -> int:
    touched = 0
    page = preset.get("page") or {}
    margin_map = [
        ("margin_top_mm", "TopMargin"),
        ("margin_bottom_mm", "BottomMargin"),
        ("margin_left_mm", "LeftMargin"),
        ("margin_right_mm", "RightMargin"),
        ("header_mm", "HeaderDistance"),
        ("footer_mm", "FooterDistance"),
    ]
    sections = doc.Sections
    sec_count = int(sections.Count)

    for s in range(1, sec_count + 1):
        sec = sections(s)
        if page and include_page_setup:
            try:
                ps = sec.PageSetup
                if "paper" in page and page["paper"] in _PAPER_TO_WD:
                    try:
                        ps.PaperSize = _PAPER_TO_WD[page["paper"]]
                    except Exception:
                        pass
                for key, attr in margin_map:
                    if key in page:
                        try:
                            setattr(ps, attr, float(page[key]) * 72.0 / 25.4)
                        except Exception as exc:
                            warnings.append(f"页面设置 {attr} 失败：{exc}")
                touched += 1
            except Exception as exc:
                warnings.append(f"第 {s} 节页面设置失败：{exc}")

        header = preset.get("header")
        if isinstance(header, dict) and (header.get("text") or header.get("font_cn") or header.get("size_pt")):
            try:
                h = sec.Headers(1)
                if s > 1:
                    try:
                        h.LinkToPrevious = False
                    except Exception:
                        pass
                rng = h.Range
                if header.get("text"):
                    desired = str(header["text"])
                    if str(rng.Text or "").strip() != desired:
                        rng.Text = desired
                    rng = h.Range
                font_target = {
                    k: header[k] for k in ("font_cn", "font_en", "size_pt", "bold") if k in header
                }
                if font_target and str(rng.Text or "").strip():
                    _apply_font(rng, font_target, "header_footer", warnings)
                if header.get("align") in ("left", "center", "right"):
                    try:
                        rng.ParagraphFormat.Alignment = {"left": 0, "center": 1, "right": 2}[header["align"]]
                    except Exception:
                        pass
                touched += 1
            except Exception as exc:
                warnings.append(f"第 {s} 节页眉设置失败：{exc}")

        pn = preset.get("page_number")
        if isinstance(pn, dict) and pn:
            try:
                footer = sec.Footers(1)
                if s > 1:
                    try:
                        footer.LinkToPrevious = False
                    except Exception:
                        pass
                pos = pn.get("position", "center")
                align_val = {"left": 0, "center": 1, "right": 2, "outside": 2}.get(pos, 1)
                try:
                    footer.Range.ParagraphFormat.Alignment = align_val
                except Exception:
                    pass

                has_page = False
                fields = footer.Range.Fields
                for i in range(1, int(fields.Count) + 1):
                    try:
                        fld = fields(i)
                        if int(fld.Type) == 33 or "PAGE" in str(fld.Code.Text).upper():
                            has_page = True
                            break
                    except Exception:
                        continue
                if not has_page:
                    fr = footer.Range
                    try:
                        if str(fr.Text or "").strip() == "":
                            fr.Text = ""
                    except Exception:
                        pass
                    fr = footer.Range
                    fr.Collapse(1)
                    footer.Range.Fields.Add(fr, 33)

                for i in range(1, int(footer.Range.Fields.Count) + 1):
                    try:
                        fld_rng = footer.Range.Fields(i).Result
                        if pn.get("font_en"):
                            fld_rng.Font.Name = pn["font_en"]
                        if pn.get("size_pt"):
                            fld_rng.Font.Size = float(pn["size_pt"])
                    except Exception:
                        continue
                touched += 1
            except Exception as exc:
                warnings.append(f"第 {s} 节页码设置失败：{exc}")
    return touched


def _apply_tables(doc: Any, preset: dict[str, Any], warnings: list[str]) -> int:
    spec = preset.get("table") or {}
    if not spec:
        return 0
    style_mode = spec.get("style", "none")
    try:
        count = int(doc.Tables.Count)
    except Exception:
        return 0
    done = 0
    for i in range(1, count + 1):
        try:
            tbl = retry(lambda idx=i: doc.Tables(idx), timeout=10, action="读取表格")
        except Exception as exc:
            warnings.append(f"第 {i} 张表格读取失败：{exc}")
            continue
        try:
            if style_mode == "three_line":
                for bid in (-1, -2, -3, -4, -5, -6):
                    _set_border(tbl.Borders, bid, 0, warnings=warnings)
                _set_border(tbl.Borders, -1, 1, float(spec.get("top_pt", 1.5)), warnings)
                _set_border(tbl.Borders, -3, 1, float(spec.get("bottom_pt", 1.5)), warnings)
                header_rows = max(1, int(spec.get("header_rows", 1)))
                row_count = int(tbl.Rows.Count)
                for r in range(1, min(header_rows, row_count) + 1):
                    _set_border(tbl.Rows(r).Borders, -3, 1, float(spec.get("header_line_pt", 0.75)), warnings)
            elif style_mode == "grid":
                for bid in (-1, -3):
                    _set_border(tbl.Borders, bid, 1, float(spec.get("top_pt", 0.5)), warnings)
                for bid in (-2, -4, -5, -6):
                    _set_border(tbl.Borders, bid, 1, float(spec.get("header_line_pt", 0.5)), warnings)

            if "repeat_header" in spec and int(tbl.Rows.Count) >= 1:
                try:
                    tbl.Rows(1).HeadingFormat = -1 if spec["repeat_header"] else 0
                except Exception:
                    pass

            if spec.get("align") == "center":
                try:
                    tbl.Rows.Alignment = 1
                except Exception:
                    pass
            elif spec.get("align") in ("left", "justify"):
                try:
                    tbl.Rows.Alignment = 0
                except Exception:
                    pass

            if spec.get("width") == "window":
                try:
                    tbl.AutoFitBehavior(2)
                except Exception:
                    pass
            if spec.get("row_height_min_mm"):
                mm_val = float(spec["row_height_min_mm"])
                pt_val = mm_val * 72.0 / 25.4
                for r in range(1, int(tbl.Rows.Count) + 1):
                    try:
                        row = tbl.Rows(r)
                        row.HeightRule = 1  # wdRowHeightAtLeast
                        row.Height = pt_val
                    except Exception:
                        pass

            if spec.get("cell_vertical_align") == "center":
                try:
                    for row_idx in range(1, int(tbl.Rows.Count) + 1):
                        row = tbl.Rows(row_idx)
                        for c in range(1, int(row.Cells.Count) + 1):
                            try:
                                row.Cells(c).VerticalAlignment = 1
                            except Exception:
                                continue
                except Exception:
                    pass
            done += 1
        except Exception as exc:
            warnings.append(f"第 {i} 张表格格式设置部分失败：{exc}")
    return done


def apply_to_open_doc(
    doc_key: str,
    preset: dict[str, Any],
    scope: str = "all",
    overrides: dict[Any, str] | None = None,
    plan_result: dict[str, Any] | None = None,
    doc_name: str = "文档",
    backup_root=None,
) -> dict[str, Any]:
    label = SCOPE_LABELS.get(scope, "格式规范化")
    with com_apartment():
        app, doc = attach(doc_key)

        resolved_preset, font_warnings = resolve_fonts(preset, get_installed_fonts(app))
        if plan_result is None:
            plan_result = compute_plan(doc, resolved_preset, scope=scope, overrides=overrides, app=app)

        try:
            backup_path = save_snapshot(doc_key, doc_name=doc_name, backup_root=backup_root)
        except Exception as exc:
            raise OfficeError(
                f"备份失败（{exc}），已中止修改且未改动文档，请先按 Ctrl+S 保存文档后重试"
            ) from exc

        app, doc = attach(doc_key)
        verify_fingerprints(doc, plan_result)

        warnings: list[str] = list(dict.fromkeys(list(font_warnings) + list(plan_result.get("font_warnings") or [])))
        modified_paras = 0
        modified_tables = 0
        modified_hf = 0

        try:
            retry(lambda: doc.Activate(), action="激活目标文档")
        except Exception as exc:
            warnings.append(f"激活目标文档窗口失败，Ctrl+Z 撤销分组可能不完整：{exc}")

        old_screen = True
        try:
            old_screen = bool(app.ScreenUpdating)
        except Exception:
            pass

        with UndoGroup(app, f"Word排版助手：{label}", warnings):
            try:
                retry(lambda: setattr(app, "ScreenUpdating", False), action="关闭屏幕刷新")
            except Exception as exc:
                warnings.append(f"无法关闭屏幕刷新（不影响格式修改）：{exc}")

            try:
                role_specs = resolved_preset.get("roles") or {}
                style_cache: dict[tuple[str, Any], Any] = {}
                if scope in ("all", "font", "paragraph", "heading", "table"):
                    paragraphs = doc.Paragraphs
                    reference_template: Any | None = None
                    next_reference_number = 1
                    for block in _reference_blocks(plan_result.get("items") or []):
                        if all(
                            (item.get("current") or {}).get("auto_number")
                            == (item.get("target") or {}).get("auto_number")
                            for item in block
                        ):
                            continue
                        stripped: list[tuple[Any, str | None]] = []
                        try:
                            block_paras = []
                            for item in block:
                                block_idx = int(item["para_index"])
                                block_para = retry(
                                    lambda i=block_idx: paragraphs(i),
                                    action="读取参考文献段落",
                                )
                                current_auto = (item.get("current") or {}).get("auto_number")
                                target_auto = (item.get("target") or {}).get("auto_number")
                                prefix = None
                                if current_auto != target_auto:
                                    prefix = _strip_leading_reference_label(
                                        block_para.Range,
                                        allow_numeric=not bool(current_auto),
                                    )
                                stripped.append((block_para, prefix))
                                block_paras.append(block_para)
                            block_target = block[0].get("target") or {}
                            block_range = doc.Range(
                                int(block_paras[0].Range.Start),
                                int(block_paras[-1].Range.End),
                            )
                            if reference_template is not None:
                                try:
                                    reference_template.ListLevels(1).StartAt = next_reference_number
                                except Exception:
                                    pass
                            numbering_ok, reference_template = _apply_reference_numbering(
                                doc,
                                block_range,
                                str(block_target.get("auto_number") or "[%1]"),
                                float(block_target.get("left_cm") or 0.74),
                                False,
                                warnings,
                                template=reference_template,
                                force=True,
                            )
                            if numbering_ok:
                                next_reference_number += len(block_paras)
                            else:
                                for block_para, prefix in stripped:
                                    if prefix:
                                        _restore_reference_prefix(
                                            block_para.Range, prefix, warnings
                                        )
                        except Exception as exc:
                            warnings.append(f"参考文献自动编号失败：{exc}")
                            for block_para, prefix in stripped:
                                if prefix:
                                    _restore_reference_prefix(
                                        block_para.Range, prefix, warnings
                                    )
                    for item in plan_result.get("items") or []:
                        target = item.get("target") or {}
                        role = item.get("role")
                        if not target or role == "skip":
                            continue
                        idx = int(item["para_index"])
                        try:
                            para = retry(lambda i=idx: paragraphs(i), action="读取段落")
                            rng = para.Range
                            in_table = is_in_table(para)
                            current = item.get("current") or {}
                            current_size = (
                                current.get("size_pt")
                                if isinstance(current, dict)
                                else getattr(current, "size_pt", None)
                            )

                            if scope == "all" and not in_table:
                                style_role = "reference_item" if role == "reference_continuation" else role
                                style_name = (role_specs.get(style_role) or {}).get("style_name")
                                cache_key = (str(style_role), style_name)
                                if cache_key not in style_cache:
                                    style_cache[cache_key] = resolve_style(doc, style_role, style_name)
                                st = style_cache[cache_key]
                                if st is not None:
                                    try:
                                        para.Style = st
                                    except Exception:
                                        try:
                                            rng.Style = st
                                        except Exception:
                                            pass

                            _apply_font(rng, target, scope, warnings)
                            kw_cfg = item.get("keyword_spans")
                            if scope in ("all", "font") and kw_cfg:
                                try:
                                    label_n = int(kw_cfg.get("label_chars") or 0)
                                    label_font = kw_cfg["spans"]["label"]
                                    body_font = kw_cfg["spans"]["body"]
                                    para_end = int(rng.End)
                                    start_pos = int(rng.Start)
                                    if label_n > 0 and start_pos + label_n <= para_end:
                                        lr = doc.Range(start_pos, min(start_pos + label_n, para_end - 1))
                                        _apply_font(lr, label_font, scope, warnings)
                                        br = doc.Range(min(start_pos + label_n, para_end - 1), max(start_pos + label_n, para_end - 1))
                                        _apply_font(br, body_font, scope, warnings)
                                except Exception as exc:
                                    warnings.append(f"第 {idx} 段关键词局部格式设置失败：{exc}")
                            _apply_para_format(
                                para.Format,
                                target,
                                float(target.get("size_pt") or current_size or 12),
                                warnings,
                            )
                            if target.get("citation_superscript") and role not in ("reference_item", "reference_continuation"):
                                _apply_citation_superscript(doc, rng, warnings)
                            if item.get("action") == "apply":
                                modified_paras += 1
                        except Exception as exc:
                            warnings.append(f"第 {idx} 段修改失败，已跳过：{exc}")

                if scope in ("all", "header_footer"):
                    modified_hf = _apply_page_and_header_footer(
                        doc,
                        resolved_preset,
                        warnings,
                        include_page_setup=(scope == "all"),
                    )

                if scope in ("all", "table"):
                    modified_tables = _apply_tables(doc, resolved_preset, warnings)
            finally:
                try:
                    retry(lambda: setattr(app, "ScreenUpdating", True if old_screen is None else old_screen), timeout=5, action="恢复屏幕刷新")
                except Exception as exc:
                    warnings.append(f"恢复屏幕刷新失败，请切换一下窗口：{exc}")

        warnings = list(dict.fromkeys(warnings))
        msg = (
            f"已完成{label}：段落调整 {modified_paras} 段"
            + (f"、表格 {modified_tables} 张" if scope in ("all", "table") else "")
            + ("、页眉页脚/页面已处理" if scope in ("all", "header_footer") and modified_hf else "")
            + "。请按 Ctrl+S 保存（Ctrl+Z 可整步撤销）。"
        )
        result = {
            "modified_paras": modified_paras,
            "modified_tables": modified_tables,
            "warnings": warnings,
            "backup_path": str(backup_path),
            "message": msg,
        }
        app = None
        doc = None
        return result
