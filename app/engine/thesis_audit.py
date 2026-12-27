from __future__ import annotations

import io
import re
import zipfile
from datetime import datetime
from typing import Any

from lxml import etree

from app.com.connect import retry
from app.com.doc import para_text, style_name_of
from app.engine.snapshot import flat_opc_to_docx_bytes
from app.rules.roles import classify_paragraphs_detailed

_LABELS = (
    (1, "封面（中文）"),
    (2, "封面（英文）"),
    (3, "中文摘要"),
    (4, "英文摘要"),
    (5, "目录"),
    (6, "页眉页码"),
    (7, "正文"),
    (8, "图片"),
    (9, "表格"),
    (10, "致谢"),
    (11, "参考文献"),
)


def _status_from_issues(issues: list[str], notes: list[str], found: bool = True) -> str:
    if not found:
        return "missing"
    if issues:
        return "attention"
    return "ok"


def _extract_header_texts(doc: Any) -> list[str]:
    # WPS 访问 COM Headers 会隐式创建页眉部件并改变 doc.Saved，只能从只读 OOXML 快照提取。
    try:
        xml_text = str(doc.Content.WordOpenXML or "")
    except Exception:
        return []
    if not xml_text:
        return []
    try:
        docx_bytes = flat_opc_to_docx_bytes(xml_text)
    except Exception:
        return []

    texts: list[str] = []
    try:
        with zipfile.ZipFile(io.BytesIO(docx_bytes)) as zf:
            names = sorted(
                name
                for name in zf.namelist()
                if name.startswith("word/header") and name.endswith(".xml")
            )
            for name in names:
                try:
                    root = etree.fromstring(zf.read(name))
                except Exception:
                    continue
                text = "".join(root.itertext()).replace("\r", "").replace("\x07", "").strip()
                if text:
                    texts.append(text)
    except Exception:
        return []
    return texts


def _reference_recognition_note(info: dict[str, Any]) -> str:
    parts: list[str] = [
        f"条目数 {int(info.get('item_count') or 0)}",
        f"合并续行 {int(info.get('continuation_count') or 0)} 段",
    ]
    title_index = info.get("title_index")
    if title_index is not None:
        parts.append(f"进入位置：第 {int(title_index) + 1} 段「{str(info.get('title_text') or '')[:20]}」")
    end_index = info.get("end_index")
    end_reason = str(info.get("end_reason") or "")
    if end_index is not None and end_reason:
        if end_reason == "文档末尾":
            parts.append("退出位置：文档末尾")
        else:
            parts.append(f"退出位置：第 {int(end_index) + 1} 段（{end_reason}）")
    if info.get("title_variant"):
        parts.append(f"标题变体：识别为「{str(info.get('title_text') or '')[:20]}」")
    jumps = list(info.get("jumps") or [])
    if jumps:
        parts.append("编号跳号，将重排：" + "；".join(jumps))
    suspect = list(info.get("suspect_continuations") or [])
    if suspect:
        parts.append("待核续行：" + "；".join(suspect))
    marker_only = int(info.get("marker_only_merged") or 0)
    if marker_only:
        parts.append(f"仅含编号的段落已与其后段落合并 {marker_only} 处")
    if int(info.get("unnumbered_item_count") or 0) > 0:
        parts.append("未编号条目按段落计数，可能多计")
    if int(info.get("item_count") or 0) == 0:
        parts.append("无条目")
    return "参考文献识别：" + "；".join(parts)


def build_thesis_audit(
    doc: Any,
    plan_result: dict[str, Any],
    preset: dict[str, Any],
    current_year: int | None = None,
) -> dict[str, Any] | None:
    if not (preset.get("thesis_audit") or {}).get("enabled"):
        return None
    cfg = preset.get("thesis_audit") or {}
    year = int(current_year) if current_year is not None else datetime.now().year

    texts: list[str] = []
    try:
        ps = doc.Paragraphs
        cnt = int(ps.Count)
        for i in range(1, cnt + 1):
            try:
                texts.append(str(para_text(retry(lambda idx=i: ps(idx), timeout=5, action="读取段落")) or "").strip())
            except Exception:
                texts.append("")
    except Exception:
        texts = [str(it.get("text") or "").strip() for it in (plan_result.get("items") or [])]

    # 通过文本流提取主要结构区段
    h1_idxs: list[tuple[int, str]] = []
    for idx, t in enumerate(texts):
        c = t.replace(" ", "")
        cl = c.lower()
        if not t or len(t) > 40:
            continue
        if (
            re.match(r"^第[一二三四五六七八九十百零\d]+章", t)
            or c in ("摘要", "目录", "绪论", "结论", "致谢", "参考文献", "附录", "引言", "前言")
            or cl == "abstract"
        ):
            h1_idxs.append((idx, c))

    def section_range(names: tuple[str, ...]) -> list[str]:
        for k, (idx, name) in enumerate(h1_idxs):
            if name.lower() in tuple(n.lower() for n in names):
                end = h1_idxs[k + 1][0] if k + 1 < len(h1_idxs) else len(texts)
                return [x for x in texts[idx + 1 : end] if x]
        return []

    # 1. 封面（中文）
    sec1_issues: list[str] = []
    sec1_notes: list[str] = []
    found_cn_title = False
    first_chars = next((len(t) for t in texts if t and not re.match(r"^(分类号|学校代码|密级|UDC)", t)), 0)
    cn_title_candidates = [
        t for t in texts[:35]
        if 4 <= len(t.replace(" ", "")) <= 60
        and not t.replace(" ", "").endswith(("硕士学位论文", "博士学位论文", "专业学位", "全日制专业学位"))
        and not re.match(r"^(分类号|学校代码|密级|UDC)", t)
        and not re.search(r"[A-Za-z]{4,}", t)
    ]
    # 选封面处字号/长度最像中文主标题的行
    longest_cn = max(cn_title_candidates, key=lambda x: len(x.strip()), default="")
    if longest_cn:
        found_cn_title = True
        clean_len = len(longest_cn.strip())
        if clean_len > int(cfg.get("title_max_chars", 30)):
            sec1_notes.append(f"中文题目约 {clean_len} 字，审查建议一般不宜超过 {cfg.get('title_max_chars', 30)} 字（确认是否含副标题）")
    else:
        sec1_issues.append("未在前部页面识别到中文论文题目")
    sec1_notes.append("题目应为黑体一号（26pt）加粗居中；学科专业/指导教师/答辩日期等应为仿宋_GB2312三号（16pt）加粗靠下居中，请对照封面确认信息行角色")

    # 2. 封面（英文）
    sec2_issues: list[str] = []
    sec2_notes: list[str] = []
    en_title_line = ""
    for t in texts[:40]:
        if len(t) >= 25 and re.search(r"[A-Za-z]{5,}\s+[A-Za-z]{5,}", t) and t.count(" ") >= 4 and not t.endswith("University"):
            if not t.startswith(("A Dissertation", "A Thesis", "Submitted", "Candidate")) and len(t) > len(en_title_line):
                en_title_line = t
    if not en_title_line:
        sec2_notes.append("未在封面区自动定位到英文长标题行，请在清单中确认「英文题目」角色")
    sec2_notes.append("英文题目应为 Times New Roman 二号（22pt）加粗居中；Candidate/Major/Supervisor 信息应为三号（16pt）加粗靠下居中；单词首字母大写需人工核对")

    # 3. 中文摘要
    cn_abs = section_range(("摘要",))
    sec3_issues: list[str] = []
    sec3_notes: list[str] = []
    if not cn_abs:
        sec3_issues.append("未检测到「摘 要 / 摘要」独立标题区块")
    else:
        body_paras = [t for t in cn_abs if not re.match(r"^(关键词|关键字)", t)]
        chars_n = sum(len(re.sub(r"\s+", "", t)) for t in body_paras)
        target = int(cfg.get("cn_abstract_target_chars", 500))
        if not (int(target * 0.65) <= chars_n <= int(target * 1.35)):
            sec3_notes.append(f"中文摘要正文约 {chars_n} 字，审查建议硕士约 {target} 字左右")
        else:
            sec3_notes.append(f"中文摘要正文约 {chars_n} 字（符合约 {target} 字建议）")
        kw = next((t for t in cn_abs if re.match(r"^(关键词|关键字)\s*[:：]", t)), None)
        if kw:
            content = re.split(r"[:：]", kw, maxsplit=1)[1]
            parts = [p.strip() for p in re.split(r"[；;]", content) if p.strip()]
            kmin, kmax = int(cfg.get("keywords_min", 3)), int(cfg.get("keywords_max", 5))
            if not (kmin <= len(parts) <= kmax):
                sec3_issues.append(f"关键词数量为 {len(parts)} 个，审查要求 {kmin}-{kmax} 个并用「；」隔开")
            if ";" in content:
                sec3_issues.append("中文关键词含英文分号「;」，应统一用中文分号「；」隔开")
        else:
            sec3_issues.append("中文摘要末尾未找到「关键词：…」行")
        sec3_notes.append("摘要正文要求宋体/Times New Roman 小四、1.5倍行距；关键词标签四号加粗、词内容小四不加粗（应用时会自动分段设置）")

    # 4. 英文摘要
    en_abs = section_range(("abstract",))
    sec4_issues: list[str] = []
    sec4_notes: list[str] = []
    if not en_abs:
        sec4_issues.append("未检测到「Abstract」独立标题区块")
    else:
        ekw = next((t for t in en_abs if re.match(r"^(Keywords?|KEYWORDS?)\s*[:：]", t)), None)
        if ekw:
            content = re.split(r"[:：]", ekw, maxsplit=1)[1]
            parts = [p.strip() for p in re.split(r"[;；]", content) if p.strip()]
            if not (int(cfg.get("keywords_min", 3)) <= len(parts) <= int(cfg.get("keywords_max", 5))):
                sec4_issues.append(f"英文关键词数量为 {len(parts)} 个，要求 3-5 个")
        else:
            sec4_issues.append("英文摘要末尾未找到「Keywords: …」行")
        sec4_notes.append("Abstract 标题为 Times New Roman 小二加粗居中（当前引擎按黑体中文/西文 TNR 规范，纯英文标题可在清单中确认）；正文小四 1.5 倍行距")

    # 5. 目录
    toc_sec = section_range(("目录",))
    sec5_issues: list[str] = []
    sec5_notes: list[str] = []
    if not toc_sec:
        sec5_notes.append("未检测到独立「目 录」标题（若使用自动目录域且标题样式非纯文本可能未单独列出）")
    else:
        lvl3 = sum(1 for t in toc_sec if re.match(r"^\d+\.\d+\.\d+", t))
        sec5_notes.append(f"目录区识别约 {len(toc_sec)} 行，含三级编号条目约 {lvl3} 行（审查要求按三级标题编写且与正文标题一致）")
    sec5_notes.append("目录正文要求宋体/TNR 小四、1.25倍行距；已设独立「目录条目」角色防止目录被改成黑体标题")

    # 6. 页眉页码
    sec6_issues: list[str] = []
    sec6_notes: list[str] = []
    header_texts = _extract_header_texts(doc)
    if header_texts:
        ok_kw = [h for h in header_texts if "学位论文" in h]
        if not ok_kw:
            sec6_issues.append(f"页眉未包含「学位论文」字样：{header_texts[0][:20]}")
        else:
            sec6_notes.append(f"检测到页眉「{ok_kw[0][:22]}」，请核对是否含准确校名及硕士/博士字样（页眉应从正文开始，封面/前置页不标页眉）")
    else:
        sec6_issues.append("未检测到非空页眉文字；要求正文起页眉为校名 + 硕士（或博士）学位论文")
    sec6_notes.append("页眉格式要求楷体_GB2312四号加粗居中（应用只改格式不改校名文字）；页码五号 TNR 底端居中，摘要起罗马数字、正文起阿拉伯数字需通过分节设置核对")

    # 7. 正文
    body_plan_items = [it for it in (plan_result.get("items") or []) if it.get("role") == "body"]
    body_chars_est = sum(len(str(it.get("text_preview") or "")) for it in body_plan_items)
    body_chars_actual = sum(len(re.sub(r"\s+", "", t)) for t in texts)  # 粗估总字数供参考
    sec7_issues: list[str] = []
    sec7_notes: list[str] = []
    if body_chars_actual < int(cfg.get("min_body_chars_master", 20000)) * 0.5:
        sec7_notes.append(f"全篇非空文本约 {body_chars_actual} 字（预览估算），若用于硕士论文请确认正文达到 2 万字以上")
    else:
        sec7_notes.append(f"全篇非空文本约 {body_chars_actual} 字，请核对正文篇幅是否满足硕士≥2万 / 博士≥5万字")
    sec7_issues_count = sum(1 for it in (plan_result.get("items") or []) if it.get("role") in ("heading1", "heading2", "heading3", "body") and it.get("action") == "apply")
    if sec7_issues_count:
        sec7_issues.append(f"正文及一二三级标题有 {sec7_issues_count} 段格式待规范")
    sec7_notes.append("公式要求：公式编辑器输入、按章编号括号置右行末、上下各一行间距、变量斜体常量正体，引用处以上标表示（需人工在 Word/WPS 公式域中核对，不强行改写公式内容）")

    # 8. 图片
    sec8_issues: list[str] = []
    sec8_notes: list[str] = []
    max_fig_w_cm = 0.0
    inline_count = 0
    try:
        ils = doc.InlineShapes
        inline_count = int(ils.Count)
        for i in range(1, min(inline_count, 300) + 1):
            try:
                w_cm = float(ils(i).Width) * 2.54 / 72.0
                max_fig_w_cm = max(max_fig_w_cm, round(w_cm, 2))
            except Exception:
                continue
    except Exception:
        pass
    fig_caps = [it for it in (plan_result.get("items") or []) if it.get("role") == "caption_figure"]
    if max_fig_w_cm and max_fig_w_cm >= float(cfg.get("figure_max_width_cm", 16.5)):
        sec8_issues.append(f"检测到内嵌图片最大宽度约 {max_fig_w_cm:.1f} cm，超过建议上限 {cfg.get('figure_max_width_cm', 16.5)} cm")
    elif max_fig_w_cm:
        sec8_notes.append(f"内嵌对象 {inline_count} 个，最大宽度约 {max_fig_w_cm:.1f} cm（在建议 16.5 cm 以内）")
    sec8_notes.append(f"识别到图题 {len(fig_caps)} 处；图按章编号（图3.1）、置于图下方五号加粗居中、图与正文一行间距、宽度不超页边距（建议单栏8.3cm/全幅16.5cm）")

    # 9. 表格
    sec9_issues: list[str] = []
    sec9_notes: list[str] = []
    ts = plan_result.get("summary") or {}
    tbl_total = int(ts.get("tables_total") or 0)
    tbl_bad = int(ts.get("tables_to_change") or 0)
    if tbl_bad > 0:
        sec9_issues.append(f"{tbl_total} 张表格中有 {tbl_bad} 张框线/行高/表头重复待规范为三线表")
    sec9_notes.append("三线表要求顶/底线1.5磅、栏目线1.0磅、表内五号宋体不加粗、最小行高0.8cm、表题上方五号加粗居中、跨页续表与单位标注请人工复核")

    # 10. 致谢
    th_sec = section_range(("致谢",))
    sec10_issues: list[str] = []
    sec10_notes: list[str] = []
    if not th_sec:
        sec10_notes.append("未单独识别到「致 谢」区块（若文档不含致谢可忽略，或检查标题样式）")
    else:
        sec10_notes.append(f"致谢区块约 {len(th_sec)} 个非空段落；标题黑体小二加粗居中、正文宋体小四 1.25 倍行距，若致谢标题未套用「标题 1」可在清单改角色")

    # 11. 参考文献：复用正式识别的条目结果，避免与格式链路口径不一致
    _ref_roles, ref_info = classify_paragraphs_detailed(
        [{"text": t, "current": {}} for t in texts]
    )
    ref_items = list(ref_info.get("entries") or [])
    ref_found = bool(ref_info.get("found"))
    sec11_issues: list[str] = []
    sec11_notes: list[str] = []
    if not ref_found:
        sec11_issues.append("未找到「参考文献」标题区块")
    else:
        n_ref = len(ref_items)
        foreign = sum(1 for t in ref_items if len(re.findall(r"[A-Za-z]", t)) > len(re.findall(r"[一-鿿]", t)) * 2)
        recent5_start, recent5_end = year - 4, year
        recent2_start, recent2_end = year - 1, year
        recent5 = sum(
            1
            for t in ref_items
            if any(recent5_start <= int(y) <= recent5_end for y in re.findall(r"(?:19|20)\d{2}", t))
        )
        recent2 = sum(
            1
            for t in ref_items
            if any(recent2_start <= int(y) <= recent2_end for y in re.findall(r"(?:19|20)\d{2}", t))
        )
        if n_ref < int(cfg.get("ref_min_master", 40)):
            sec11_issues.append(f"识别参考文献约 {n_ref} 篇，少于硕士要求的 {cfg.get('ref_min_master', 40)} 篇（博士要求≥100）")
        if n_ref and foreign < int(n_ref * 0.5) and n_ref >= 80:
            sec11_notes.append(f"外文文献约 {foreign} 篇，若按博士审查需不少于总数 1/2")
        if n_ref and recent5 * 3 < n_ref:
            sec11_notes.append(
                f"近5年（{recent5_start}-{recent5_end}）文献约 {recent5} 篇，建议不少于总数的 1/3（{recent5}/{n_ref}）"
            )
        if n_ref and recent2 == 0:
            sec11_notes.append(
                f"未在条目中检测到 {recent2_start}-{recent2_end} 年文献，审查要求应含近两年的参考文献"
            )
        sec11_notes.append(f"共识别文献条目约 {n_ref} 篇（其中外文特征明显约 {foreign} 篇、近两年 {recent2} 篇）；硕士要求≥40篇且外文≥20篇、博士≥100篇且外文≥1/2")
        sec11_notes.append(_reference_recognition_note(ref_info))
    sec11_notes.append(
        "文献条目已按宋体/TNR 小四、1.25倍行距、[1]自动编号、文本之前/悬挂缩进0.74cm规范，正文[n]引用自动上标；著录标点请对照标准核对"
    )

    raw_items = [
        (sec1_issues, sec1_notes, found_cn_title),
        (sec2_issues, sec2_notes, bool(en_title_line)),
        (sec3_issues, sec3_notes, bool(cn_abs)),
        (sec4_issues, sec4_notes, bool(en_abs)),
        (sec5_issues, sec5_notes, bool(toc_sec)),
        (sec6_issues, sec6_notes, bool(header_texts)),
        (sec7_issues, sec7_notes, True),
        (sec8_issues, sec8_notes, True),
        (sec9_issues, sec9_notes, True),
        (sec10_issues, sec10_notes, bool(th_sec)),
        (sec11_issues, sec11_notes, ref_found),
    ]
    items_out = []
    for (num, label), (issues, notes, found) in zip(_LABELS, raw_items):
        items_out.append(
            {
                "id": num,
                "label": label,
                "status": _status_from_issues(issues, notes, found),
                "issues": issues,
                "notes": notes[:6],
            }
        )
    return {
        "title": "11 类形式审查核对（文经法哲艺类）",
        "summary": {
            "ok": sum(1 for x in items_out if x["status"] == "ok"),
            "attention": sum(1 for x in items_out if x["status"] == "attention"),
            "missing": sum(1 for x in items_out if x["status"] == "missing"),
        },
        "items": items_out,
        "disclaimer": "内容性指标（字数、文献占比、公式斜体、图表编号含义等）为自动统计提示，最终以学校形式审查表人工核验为准。",
    }
