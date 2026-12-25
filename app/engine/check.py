from __future__ import annotations

import json
from datetime import datetime
from pathlib import Path
from typing import Any

from app.engine.plan import compute_plan


def build_check_report(plan_result: dict[str, Any], doc_name: str = "", kind: str = "") -> dict[str, Any]:
    noncompliant = [
        {
            "para_index": it["para_index"],
            "role": it["role"],
            "role_label": it["role_label"],
            "text_preview": it["text_preview"],
            "diffs": it["diffs"],
            "uncertain": it["uncertain"],
        }
        for it in plan_result["items"]
        if it["action"] == "apply"
    ]
    uncertain_items = [
        {
            "para_index": it["para_index"],
            "role": it["role"],
            "role_label": it["role_label"],
            "text_preview": it["text_preview"],
            "reason": it["reason"],
        }
        for it in plan_result["items"]
        if it["uncertain"]
    ]
    s = plan_result["summary"]
    return {
        "doc_name": doc_name,
        "kind": kind,
        "scope": plan_result["scope"],
        "generated_at": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
        "summary": {
            "para_total": s["para_total"],
            "noncompliant_paras": len(noncompliant),
            "already_ok": s["already_ok"],
            "uncertain_paras": len(uncertain_items),
            "tables_total": s.get("tables_total", 0),
            "noncompliant_tables": s.get("tables_to_change", 0),
        },
        "noncompliant": noncompliant,
        "uncertain": uncertain_items,
        "extra_changes": list(plan_result.get("extra_changes") or []),
        "warnings": list(plan_result.get("font_warnings") or []),
    }


def check_document(
    doc: Any,
    preset: dict[str, Any],
    scope: str = "all",
    overrides: dict[Any, str] | None = None,
    doc_name: str = "",
    kind: str = "",
    app: Any | None = None,
) -> dict[str, Any]:
    plan_result = compute_plan(doc, preset, scope=scope, overrides=overrides, app=app)
    report = build_check_report(plan_result, doc_name=doc_name, kind=kind)
    try:
        from app.engine.thesis_audit import build_thesis_audit

        audit = build_thesis_audit(doc, plan_result, preset)
        if audit is not None:
            report["thesis_audit"] = audit
    except Exception as exc:
        report.setdefault("warnings", []).append(f"11 类形式审查核对统计失败：{exc}")
    report["plan"] = plan_result
    return report


def export_report_json(report: dict[str, Any], path: str | Path) -> Path:
    target = Path(path)
    target.parent.mkdir(parents=True, exist_ok=True)
    data = {k: v for k, v in report.items() if k != "plan"}
    target.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
    return target
