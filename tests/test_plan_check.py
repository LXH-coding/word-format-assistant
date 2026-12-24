from __future__ import annotations

import json

import pytest

from app.engine.check import build_check_report, export_report_json
from app.engine.plan import build_plan_items, diff_states, target_for_scope


def _preset() -> dict:
    return {
        "name": "测试预设",
        "roles": {
            "title": {"font_cn": "黑体", "size_pt": 22, "bold": True, "align": "center"},
            "heading1": {"font_cn": "黑体", "size_pt": 16, "outline_level": 1},
            "body": {
                "font_cn": "仿宋_GB2312",
                "font_en": "Times New Roman",
                "size_pt": 16,
                "align": "justify",
                "line_spacing": {"type": "exact", "pt": 28},
            },
            "table_text": {"font_cn": "宋体", "size_pt": 10.5},
            "skip": {},
        },
    }


def _infos() -> list[dict]:
    body_ok = {
        "font_cn": "仿宋_GB2312",
        "font_en": "Times New Roman",
        "size_pt": 16,
        "align": "justify",
        "line_spacing": {"type": "exact", "pt": 28},
    }
    body_para_diff = dict(body_ok, align="left")
    return [
        {
            "para_index": 1,
            "text": "一份用于测试的文档标题",
            "style_name": "",
            "in_table": False,
            "current": {"font_cn": "宋体", "size_pt": 12, "bold": False, "align": "left"},
        },
        {
            "para_index": 2,
            "text": "这是一个已经合规的正文段落。",
            "style_name": "",
            "in_table": False,
            "current": body_ok,
        },
        {
            "para_index": 3,
            "text": "这个段落只有对齐方式不合规。",
            "style_name": "",
            "in_table": False,
            "current": body_para_diff,
        },
        {
            "para_index": 4,
            "text": "",
            "style_name": "",
            "in_table": False,
            "current": {},
        },
        {
            "para_index": 5,
            "text": "表内单元格文字",
            "style_name": "",
            "in_table": True,
            "current": {"font_cn": "宋体", "size_pt": 12},
        },
    ]


def test_build_plan_scope_filtering_and_summary() -> None:
    all_plan = build_plan_items(_infos(), _preset(), scope="all")
    by_idx = {it["para_index"]: it for it in all_plan["items"]}
    assert by_idx[1]["action"] == "apply"
    assert by_idx[1]["role"] == "title"
    assert by_idx[2]["action"] == "already_ok"
    assert by_idx[3]["action"] == "apply"
    assert by_idx[3]["diffs"] == ["对齐: 左对齐 → 两端对齐"]
    assert by_idx[4]["action"] == "skip"
    assert by_idx[5]["role"] == "table_text"
    assert by_idx[5]["uncertain"] is False
    assert by_idx[5]["action"] == "apply"
    assert by_idx[1]["fingerprint"] == [1, "一份用于测试的文档标题"[:20]]
    assert all_plan["fingerprints"][0] == by_idx[1]["fingerprint"]
    assert all_plan["summary"] == {
        "para_total": 5,
        "to_change": 3,
        "already_ok": 1,
        "skipped": 1,
        "uncertain": all_plan["summary"]["uncertain"],
        "scope": "all",
    }

    font_plan = build_plan_items(_infos(), _preset(), scope="font")
    fmap = {it["para_index"]: it for it in font_plan["items"]}
    assert fmap[3]["action"] == "already_ok"
    assert fmap[5]["action"] == "skip"

    para_plan = build_plan_items(_infos(), _preset(), scope="paragraph")
    pmap = {it["para_index"]: it for it in para_plan["items"]}
    assert pmap[3]["action"] == "apply"
    assert all("font_cn" not in it["target"] for it in para_plan["items"])

    hf_plan = build_plan_items(_infos(), _preset(), scope="header_footer")
    assert all(it["action"] == "skip" for it in hf_plan["items"])


def test_overrides_string_keys_and_heading_scope() -> None:
    plan = build_plan_items(_infos(), _preset(), scope="all", overrides={"3": "heading1", "bad": "body"})
    item3 = next(it for it in plan["items"] if it["para_index"] == 3)
    assert item3["role"] == "heading1"
    assert item3["uncertain"] is False
    assert item3["reason"] == "用户手动指定角色"

    h_plan = build_plan_items(_infos(), _preset(), scope="heading", overrides={"3": "heading1"})
    h3 = next(it for it in h_plan["items"] if it["para_index"] == 3)
    assert h3["target"] == {"outline_level": 1}

    with pytest.raises(ValueError):
        build_plan_items(_infos(), _preset(), scope="invalid_scope")


def test_target_for_scope_and_diff_helpers() -> None:
    spec = {"font_cn": "宋体", "size_pt": 12, "align": "left", "outline_level": 10}
    assert target_for_scope("body", spec, "font") == {"font_cn": "宋体", "size_pt": 12}
    assert target_for_scope("body", spec, "heading") == {"outline_level": 10}
    assert target_for_scope("skip", {}, "all") == {}
    assert target_for_scope("caption_figure", spec, "heading") == {}
    assert diff_states({"size_pt": 12.05, "align": "left"}, {"size_pt": 12, "align": "left"}) == []


def test_check_report_and_json_export(tmp_path) -> None:
    plan = build_plan_items(_infos(), _preset(), scope="all")
    plan["extra_changes"] = ["页眉文字：（空） → 测试"]
    plan["font_warnings"] = ["字体回退警告"]
    report = build_check_report(plan, doc_name="样例.docx", kind="wps")

    assert report["summary"]["para_total"] == 5
    assert report["summary"]["noncompliant_paras"] == len(report["noncompliant"])
    assert all("plan" != k for k in report)
    assert {x["para_index"] for x in report["uncertain"]} == {
        it["para_index"] for it in plan["items"] if it["uncertain"]
    }
    report["plan"] = plan

    out = export_report_json(report, tmp_path / "nested" / "report.json")
    assert out.is_file()
    raw_text = out.read_text(encoding="utf-8")
    assert "样例.docx" in raw_text
    data = json.loads(raw_text)
    assert "plan" not in data
    assert data["extra_changes"] == ["页眉文字：（空） → 测试"]
    assert data["warnings"] == ["字体回退警告"]
