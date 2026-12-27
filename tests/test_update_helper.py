from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

import app.update.helper as helper
from app.update.helper import (
    CREATE_NO_WINDOW,
    DETACHED_PROCESS,
    UpdateInstallError,
    cleanup_residuals,
    clear_pending_install,
    load_pending_install,
    run_apply_update,
    save_pending_install,
    sha256_file,
    spawn_helper,
    sync_uninstall_registry,
    trigger_pending_install,
)


@pytest.fixture(autouse=True)
def _isolate_appdata(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    monkeypatch.setenv("APPDATA", str(tmp_path / "appdata"))
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path / "localappdata"))


def _make_pair(tmp_path: Path, old: bytes = b"old-exe", new: bytes = b"new-exe") -> dict[str, Path]:
    install_dir = tmp_path / "install"
    install_dir.mkdir(parents=True, exist_ok=True)
    target = install_dir / "Word排版助手.exe"
    target.write_bytes(old)
    source_dir = tmp_path / "download"
    source_dir.mkdir(parents=True, exist_ok=True)
    new_exe = source_dir / "word-format-assistant-0.2.0.exe"
    new_exe.write_bytes(new)
    return {"install_dir": install_dir, "target": target, "new_exe": new_exe}


def _run(
    pair: dict[str, Path],
    *,
    sha: str | None = None,
    pid: int = 0,
    wait_pid=None,
    launch=None,
    replace_fn=os.replace,
    cleanup=lambda **kwargs: [],
):
    launches: list[Path] = []
    launch_fn = launch or (lambda path: launches.append(Path(path)) or True)
    wait_fn = wait_pid or (lambda _pid, _timeout: True)
    code = run_apply_update(
        [
            "--apply-update",
            str(pair["new_exe"]),
            sha or sha256_file(pair["new_exe"]),
            "0.2.0",
            str(pid),
            str(pair["install_dir"]),
            pair["target"].name,
        ],
        wait_pid=wait_fn,
        launch=launch_fn,
        cleanup=cleanup,
        replace_fn=replace_fn,
        sleep_fn=lambda _seconds: None,
    )
    return code, launches


def test_apply_update_success_preserves_original_exe_name(tmp_path: Path) -> None:
    pair = _make_pair(tmp_path)
    code, launches = _run(pair)

    assert code == 0
    assert pair["target"].read_bytes() == b"new-exe"
    assert not (pair["install_dir"] / (pair["target"].name + ".old")).exists()
    assert not (pair["install_dir"] / (pair["target"].name + ".new")).exists()
    assert not pair["new_exe"].exists()
    assert launches == [pair["target"]]
    log_text = (tmp_path / "appdata" / "word-format-assistant" / "logs" / "update.log").read_text(
        encoding="utf-8"
    )
    assert "更新成功" in log_text
    assert "已替换为目标文件" in log_text


def test_sync_uninstall_registry_updates_installed_version(tmp_path: Path) -> None:
    install_dir = tmp_path / "install"
    install_dir.mkdir()
    (install_dir / "unins000.exe").write_bytes(b"uninstaller")

    class FakeKey:
        def __enter__(self):
            return self

        def __exit__(self, *_args):
            return False

    class FakeRegistry:
        HKEY_CURRENT_USER = object()
        KEY_READ = 1
        KEY_SET_VALUE = 2
        REG_SZ = 1
        REG_DWORD = 4

        def __init__(self):
            self.values = {
                "InstallLocation": str(install_dir) + "\\",
                "DisplayVersion": "0.2.0",
                "MajorVersion": 0,
                "MinorVersion": 2,
                "VersionMajor": 0,
                "VersionMinor": 2,
            }

        def OpenKey(self, *_args):
            return FakeKey()

        def QueryValueEx(self, _key, name):
            return self.values[name], self.REG_SZ

        def SetValueEx(self, _key, name, _reserved, _kind, value):
            self.values[name] = value

    registry = FakeRegistry()
    assert sync_uninstall_registry("0.2.3", install_dir, registry_module=registry) is True
    assert registry.values["DisplayVersion"] == "0.2.3"
    assert registry.values["MajorVersion"] == 0
    assert registry.values["MinorVersion"] == 2


def test_sync_uninstall_registry_ignores_other_install_dir(tmp_path: Path) -> None:
    install_dir = tmp_path / "install"
    install_dir.mkdir()
    (install_dir / "unins000.exe").write_bytes(b"uninstaller")

    class FakeKey:
        def __enter__(self):
            return self

        def __exit__(self, *_args):
            return False

    class FakeRegistry:
        HKEY_CURRENT_USER = object()
        KEY_READ = 1
        KEY_SET_VALUE = 2
        REG_SZ = 1
        REG_DWORD = 4

        values = {
            "InstallLocation": str(tmp_path / "another-install"),
            "DisplayVersion": "0.2.0",
        }

        def OpenKey(self, *_args):
            return FakeKey()

        def QueryValueEx(self, _key, name):
            return self.values[name], self.REG_SZ

        def SetValueEx(self, *_args):
            raise AssertionError("不应写入其他安装目录的注册项")

    assert sync_uninstall_registry("0.2.3", install_dir, registry_module=FakeRegistry()) is False


def test_sha256_mismatch_keeps_old_exe_and_relaunches_it(tmp_path: Path) -> None:
    pair = _make_pair(tmp_path, old=b"old-safe", new=b"corrupt-new")
    code, launches = _run(pair, sha="0" * 64)

    assert code == 1
    assert pair["target"].read_bytes() == b"old-safe"
    assert not (pair["install_dir"] / (pair["target"].name + ".old")).exists()
    assert launches == [pair["target"]]
    log_text = (tmp_path / "appdata" / "word-format-assistant" / "logs" / "update.log").read_text(
        encoding="utf-8"
    )
    assert "SHA-256 校验失败" in log_text
    assert "回滚完成" in log_text


def test_move_failure_rolls_back_old_file(tmp_path: Path) -> None:
    pair = _make_pair(tmp_path, old=b"old-safe", new=b"new-good")
    staging = pair["install_dir"] / (pair["target"].name + ".new")

    def flaky_replace(source: Path, destination: Path) -> None:
        if Path(source) == staging and Path(destination) == pair["target"]:
            raise OSError("simulated move failure")
        os.replace(source, destination)

    code, launches = _run(pair, replace_fn=flaky_replace)

    assert code == 1
    assert pair["target"].read_bytes() == b"old-safe"
    assert not staging.exists()
    assert not (pair["install_dir"] / (pair["target"].name + ".old")).exists()
    assert launches == [pair["target"]]


def test_launch_failure_rolls_back_and_relaunches_old(tmp_path: Path) -> None:
    pair = _make_pair(tmp_path, old=b"old-safe", new=b"new-good")
    launches: list[tuple[Path, bytes]] = []

    def launch(path: Path) -> bool:
        content = path.read_bytes()
        launches.append((path, content))
        return content == b"old-safe"

    code, _ = _run(pair, launch=launch)

    assert code == 1
    assert pair["target"].read_bytes() == b"old-safe"
    assert [content for _, content in launches] == [b"new-good", b"old-safe"]
    assert not (pair["install_dir"] / (pair["target"].name + ".old")).exists()


def test_wait_timeout_aborts_without_touching_files(tmp_path: Path) -> None:
    pair = _make_pair(tmp_path)
    code, launches = _run(pair, pid=1234, wait_pid=lambda _pid, _timeout: False)

    assert code == 1
    assert pair["target"].read_bytes() == b"old-exe"
    assert pair["new_exe"].exists()
    assert launches == []


def test_self_pid_is_rejected_before_waiting(tmp_path: Path) -> None:
    pair = _make_pair(tmp_path)
    called = False

    def wait_pid(_pid: int, _timeout: float) -> bool:
        nonlocal called
        called = True
        return True

    code, launches = _run(pair, pid=os.getpid(), wait_pid=wait_pid)

    assert code == 2
    assert called is False
    assert launches == []
    assert pair["target"].read_bytes() == b"old-exe"


def test_pending_install_written_to_settings_and_triggered_on_close(tmp_path: Path) -> None:
    pair = _make_pair(tmp_path)
    settings_file = tmp_path / "appdata" / "word-format-assistant" / "settings.json"
    settings_file.parent.mkdir(parents=True, exist_ok=True)
    settings_file.write_text(json.dumps({"window_width": 380}), encoding="utf-8")

    digest = sha256_file(pair["new_exe"])
    save_pending_install(
        pair["new_exe"],
        digest,
        "0.2.0",
        pair["install_dir"],
        pair["target"].name,
    )
    pending = load_pending_install()
    assert pending is not None
    assert pending["version"] == "0.2.0"
    assert pending["exe_name"] == pair["target"].name
    saved_settings = json.loads(settings_file.read_text(encoding="utf-8"))
    assert saved_settings["window_width"] == 380
    assert saved_settings["pending_update"]["sha256"] == digest

    calls: list[tuple] = []

    def fake_spawn(*args, **kwargs) -> None:
        calls.append((args, kwargs))

    assert trigger_pending_install(current_exe=pair["target"], spawn_fn=fake_spawn) is True
    assert len(calls) == 1
    args, kwargs = calls[0]
    assert Path(args[0]) == pair["new_exe"].resolve()
    assert args[1] == digest
    assert args[2] == "0.2.0"
    assert Path(args[3]) == pair["install_dir"].resolve()
    assert args[4] == pair["target"].name
    assert kwargs["current_exe"] == pair["target"]
    assert load_pending_install() is None
    remaining = json.loads(settings_file.read_text(encoding="utf-8"))
    assert remaining["window_width"] == 380
    assert "pending_update" not in remaining

    clear_pending_install()


def test_cleanup_residuals_removes_only_own_patterns(tmp_path: Path) -> None:
    temp_root = tmp_path / "temp"
    updater_dir = temp_root / "wordfmt-updater"
    update_dir = temp_root / "wordfmt-update" / "0.2.0"
    stale_dir = temp_root / "wordfmt-update" / "0.1.0"
    updater_dir.mkdir(parents=True)
    update_dir.mkdir(parents=True)
    stale_dir.mkdir(parents=True)

    part_file = update_dir / "word-format-assistant-0.2.0.exe.part"
    part_file.write_bytes(b"part")
    keep_file = update_dir / "word-format-assistant-0.2.0.exe"
    keep_file.write_bytes(b"keep")
    stale_file = stale_dir / "stale.exe"
    stale_file.write_bytes(b"stale")
    stale_updater = updater_dir / "updater-999.exe"
    stale_updater.write_bytes(b"stale-updater")
    current_updater = updater_dir / "updater-current.exe"
    current_updater.write_bytes(b"current")
    unrelated = temp_root / "unrelated.tmp"
    unrelated.write_bytes(b"keep-me")

    install_dir = tmp_path / "install"
    install_dir.mkdir()
    target = install_dir / "Word排版助手.exe"
    target.write_bytes(b"old")
    old = install_dir / (target.name + ".old")
    old.write_bytes(b"old-old")
    legacy_old = install_dir / "word-format-assistant-legacy.exe.old"
    legacy_old.write_bytes(b"legacy")

    deleted = cleanup_residuals(
        install_dir=install_dir,
        exe_name=target.name,
        temp_base=temp_root,
        updater_dir=updater_dir,
        keep_paths=[keep_file],
        current_exe=current_updater,
    )

    assert not old.exists()
    assert not legacy_old.exists()
    assert not part_file.exists()
    assert not stale_file.exists()
    assert keep_file.exists()
    assert not stale_updater.exists()
    assert current_updater.exists()
    assert unrelated.exists()
    assert deleted

    # 目标缺失时保留 .old 供助手恢复。
    target.unlink()
    old.write_bytes(b"recover-me")
    cleanup_residuals(
        install_dir=install_dir,
        exe_name=target.name,
        temp_base=temp_root,
        updater_dir=updater_dir,
        current_exe=current_updater,
    )
    assert old.exists()


def test_spawn_helper_requires_frozen_or_explicit_target_and_builds_command(tmp_path: Path) -> None:
    pair = _make_pair(tmp_path)
    digest = sha256_file(pair["new_exe"])
    with pytest.raises(UpdateInstallError, match="源码运行模式不支持自替换安装"):
        spawn_helper(
            pair["new_exe"],
            digest,
            "0.2.0",
            pair["install_dir"],
            pair["target"].name,
            main_pid=1234,
        )

    captured: list[tuple[list[str], dict]] = []

    def fake_popen(args: list[str], **kwargs) -> object:
        captured.append((args, kwargs))
        return object()

    helper_path = spawn_helper(
        pair["new_exe"],
        digest,
        "0.2.0",
        pair["install_dir"],
        pair["target"].name,
        main_pid=1234,
        current_exe=pair["target"],
        temp_base=tmp_path / "temp",
        popen_fn=fake_popen,
    )

    assert helper_path == tmp_path / "temp" / "wordfmt-updater" / "updater-1234.exe"
    assert helper_path.read_bytes() == b"old-exe"
    assert len(captured) == 1
    args, kwargs = captured[0]
    assert args[:4] == [
        str(helper_path),
        "--apply-update",
        str(pair["new_exe"]),
        digest,
    ]
    assert args[4:] == ["0.2.0", "1234", str(pair["install_dir"]), pair["target"].name]
    if os.name == "nt":
        assert kwargs["creationflags"] == CREATE_NO_WINDOW | DETACHED_PROCESS
    assert kwargs["stdin"] == subprocess.DEVNULL
    assert kwargs["stdout"] == subprocess.DEVNULL
    assert kwargs["stderr"] == subprocess.DEVNULL


def test_apply_update_entry_does_not_import_webview_or_com(tmp_path: Path) -> None:
    script = """
import json
import runpy
import sys

sys.argv = ["app.main", "--apply-update"]
code = 0
try:
    runpy.run_module("app.main", run_name="__main__")
except SystemExit as exc:
    code = exc.code if isinstance(exc.code, int) else 1
print(json.dumps({
    "code": code,
    "webview": "webview" in sys.modules,
    "win32com": any(name == "win32com" or name.startswith("win32com.") for name in sys.modules),
    "pythoncom": "pythoncom" in sys.modules,
}))
"""
    env = dict(os.environ)
    env["APPDATA"] = str(tmp_path / "appdata")
    env["LOCALAPPDATA"] = str(tmp_path / "localappdata")
    result = subprocess.run(
        [sys.executable, "-c", script],
        cwd=str(Path(__file__).resolve().parent.parent),
        env=env,
        capture_output=True,
        text=True,
        encoding="utf-8",
        timeout=15,
        check=True,
    )
    payload = json.loads(result.stdout.strip().splitlines()[-1])
    assert payload["code"] == 2
    assert payload["webview"] is False
    assert payload["win32com"] is False
    assert payload["pythoncom"] is False


def test_api_install_methods_return_friendly_source_mode_message() -> None:
    from app.main import Api

    api = Api()
    now = api.install_update_now()
    assert now == {"ok": False, "error": "源码运行模式不支持自替换安装，请使用打包后的 exe"}
    on_exit = api.install_update_on_exit()
    assert on_exit == {"ok": False, "error": "源码运行模式不支持自替换安装，请使用打包后的 exe"}
