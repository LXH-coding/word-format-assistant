from __future__ import annotations

from typing import Any

from app.com.connect import retry


class UndoGroup:
    def __init__(self, app: Any, label: str = "Word排版助手", warnings: list[str] | None = None) -> None:
        self.app = app
        self.label = label
        self.warnings = warnings
        self.started = False

    def __enter__(self) -> "UndoGroup":
        try:
            retry(lambda: self.app.UndoRecord.StartCustomRecord(self.label), action="开始撤销分组")
            self.started = True
        except Exception as exc:
            if self.warnings is not None:
                self.warnings.append(f"当前软件不支持整步撤销分组，Ctrl+Z 可能需多次回退：{exc}")
        return self

    def __exit__(self, exc_type, exc, tb) -> bool:
        if self.started:
            try:
                retry(lambda: self.app.UndoRecord.EndCustomRecord(), action="结束撤销分组")
            except Exception as end_exc:
                if self.warnings is not None:
                    self.warnings.append(f"结束撤销分组失败：{end_exc}")
        return False
