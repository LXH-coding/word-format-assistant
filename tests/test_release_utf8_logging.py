from __future__ import annotations

import importlib.util
import io
import sys
from pathlib import Path
from types import ModuleType

import pytest
import yaml

ROOT = Path(__file__).resolve().parent.parent
SCRIPT_NAMES = [
    "build_release",
    "publish_release",
    "verify_remote_release",
    "sync_main_release",
]


def _load_script(name: str) -> ModuleType:
    path = ROOT / "scripts" / f"{name}.py"
    spec = importlib.util.spec_from_file_location(f"utf8_test_{name}", path)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


@pytest.mark.parametrize("name", SCRIPT_NAMES)
def test_log_survives_cp1252_stdout(monkeypatch: pytest.MonkeyPatch, name: str) -> None:
    module = _load_script(name)
    buffer = io.BytesIO()
    fake_stdout = io.TextIOWrapper(buffer, encoding="cp1252", write_through=True)
    monkeypatch.setattr(sys, "stdout", fake_stdout)
    module.log("未找到 update_defaults.json，构建中文日志")
    fake_stdout.flush()
    raw = buffer.getvalue().decode("cp1252")
    assert name in raw
    assert "?" in raw


def test_release_workflow_sets_python_utf8_env() -> None:
    data = yaml.safe_load(
        (ROOT / ".github" / "workflows" / "release.yml").read_text(encoding="utf-8")
    )
    assert data["env"]["PYTHONUTF8"] == "1"
    assert data["env"]["PYTHONIOENCODING"] == "utf-8"
