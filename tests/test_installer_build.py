from __future__ import annotations

import importlib.util
import json
import os
import re
import subprocess
from pathlib import Path
from types import ModuleType

import pytest
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

ROOT = Path(__file__).resolve().parent.parent


def _load_script(name: str) -> ModuleType:
    path = ROOT / "scripts" / f"{name}.py"
    spec = importlib.util.spec_from_file_location(f"test_installer_{name}", path)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _keypair() -> tuple[Ed25519PrivateKey, str]:
    key = Ed25519PrivateKey.generate()
    pub = key.public_key().public_bytes(
        serialization.Encoding.Raw,
        serialization.PublicFormat.Raw,
    ).hex()
    return key, pub


def _write_key(path: Path, key: Ed25519PrivateKey) -> None:
    path.write_bytes(
        key.private_bytes(
            serialization.Encoding.PEM,
            serialization.PrivateFormat.PKCS8,
            serialization.NoEncryption(),
        )
    )


def _make_dummy_release_dir(directory: Path, *, version: str) -> Path:
    directory.mkdir(parents=True, exist_ok=True)
    portable = directory / f"word-format-assistant-{version}.exe"
    portable.write_bytes(b"dummy-portable-exe")
    (directory / "SHA256SUMS").write_text(
        "0" * 64 + f"  {portable.name}\n",
        encoding="utf-8",
    )
    (directory / "latest.json").write_text(
        json.dumps(
            {
                "version": version,
                "notes": "测试说明",
                "assets": {
                    portable.name: {
                        "url": f"https://example.invalid/{portable.name}",
                        "size": len(b"dummy-portable-exe"),
                        "sha256": "0" * 64,
                    }
                },
            },
            ensure_ascii=False,
        ),
        encoding="utf-8",
    )
    return directory


def test_write_version_info_round_trip(tmp_path: Path) -> None:
    build_release = _load_script("build_release")
    target = tmp_path / "build" / "version_info.txt"

    result = build_release.write_version_info("v0.2.0", target)

    assert result == target
    assert target.is_file()
    from PyInstaller.utils.win32.versioninfo import load_version_info_from_text_file

    info = load_version_info_from_text_file(str(target))
    strings: dict[str, str] = {}
    for block in info.kids:
        for table in getattr(block, "kids", []):
            for item in getattr(table, "kids", []):
                if hasattr(item, "name") and hasattr(item, "val"):
                    strings[item.name] = item.val
    assert strings["CompanyName"] == "LXH"
    assert strings["FileDescription"] == "Word 排版助手"
    assert strings["FileVersion"] == "0.2.0"
    assert strings["ProductVersion"] == "0.2.0"
    assert strings["ProductName"] == "Word 排版助手"
    assert strings["OriginalFilename"] == "word-format-assistant.exe"
    ffi = info.ffi
    file_version = (
        ffi.fileVersionMS >> 16,
        ffi.fileVersionMS & 0xFFFF,
        ffi.fileVersionLS >> 16,
        ffi.fileVersionLS & 0xFFFF,
    )
    product_version = (
        ffi.productVersionMS >> 16,
        ffi.productVersionMS & 0xFFFF,
        ffi.productVersionLS >> 16,
        ffi.productVersionLS & 0xFFFF,
    )
    assert file_version == (0, 2, 0, 0)
    assert product_version == (0, 2, 0, 0)


def test_installer_iss_static_contract() -> None:
    from app.version import __version__

    script = (ROOT / "scripts" / "installer.iss").read_text(encoding="utf-8-sig")
    assert f'#define AppVersion "{__version__}"' in script
    assert '#define AppExePath SourcePath + "..\\dist\\word-format-assistant.exe"' in script
    assert '#define OutputDir SourcePath + "..\\release"' in script
    assert "AppPublisher=LXH" in script
    assert "PrivilegesRequired=lowest" in script
    assert "DefaultDirName={localappdata}\\Programs\\word-format-assistant" in script
    assert "AppId={{" in script
    assert re.search(r"^AppId=\{\{[0-9A-Fa-f-]{36}\}$", script, re.MULTILINE)
    assert "OutputBaseFilename=word-format-assistant-setup-{#AppVersion}" in script
    assert 'DestName: "word-format-assistant.exe"' in script
    assert "SetupIconFile={#SourcePath}app.ico" in script
    assert "UninstallDisplayIcon={app}\\word-format-assistant.exe" in script
    assert "VersionInfoVersion={#AppVersion}.0" in script
    assert "{autoprograms}\\Word 排版助手" in script
    assert "desktop" not in script.lower()
    assert "[UninstallDelete]" not in script
    assert "ArchitecturesInstallIn64BitMode" not in script


def test_version_single_source_of_truth() -> None:
    from app.version import __version__

    installer = (ROOT / "scripts" / "installer.iss").read_text(encoding="utf-8-sig")
    assert f'#define AppVersion "{__version__}"' in installer
    package_json = json.loads((ROOT / "app" / "ui" / "package.json").read_text(encoding="utf-8"))
    assert package_json["version"] == __version__


def test_build_pyinstaller_passes_version_info_icon_and_scripts_data(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    build_release = _load_script("build_release")
    ui_dist = tmp_path / "app" / "ui" / "dist"
    ui_dist.mkdir(parents=True)
    (ui_dist / "index.html").write_text("<html></html>", encoding="utf-8")
    presets = tmp_path / "app" / "rules" / "presets"
    presets.mkdir(parents=True)
    dist_dir = tmp_path / "dist"
    dist_dir.mkdir()
    exe_path = dist_dir / "word-format-assistant.exe"
    exe_path.write_bytes(b"fake-pyinstaller-exe")
    monkeypatch.setattr(build_release, "ROOT", tmp_path)
    captured: list[list[str]] = []
    monkeypatch.setattr(build_release, "run", lambda cmd, cwd=None: captured.append(cmd))

    result = build_release.build_pyinstaller(version="0.2.0")

    assert result == exe_path
    assert len(captured) == 1
    cmd = captured[0]
    assert "--onefile" in cmd and "--windowed" in cmd
    assert "--version-file" in cmd
    version_file = Path(cmd[cmd.index("--version-file") + 1])
    assert version_file == tmp_path / "build" / "version_info.txt"
    assert version_file.is_file()
    assert "--icon" in cmd
    assert Path(cmd[cmd.index("--icon") + 1]) == build_release.ICON_PATH
    sep = os.pathsep
    add_data = [cmd[index + 1] for index, part in enumerate(cmd) if part == "--add-data"]
    assert f"{build_release.ICON_PATH}{sep}scripts" in add_data
    assert f"{ui_dist}{sep}app/ui/dist" in add_data
    assert f"{presets}{sep}app/rules/presets" in add_data
    assert not any("update_defaults.json" in item for item in add_data)
    assert cmd[-1] == str(tmp_path / "app" / "main.py")

    with_defaults = build_release.build_pyinstaller_command(
        version_file=version_file,
        include_defaults=True,
    )
    assert (
        f"{tmp_path / 'app' / 'update' / 'update_defaults.json'}{sep}app/update"
        in with_defaults
    )


def test_find_iscc_and_build_installer_command(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    build_release = _load_script("build_release")
    fake_iscc = tmp_path / "ISCC.exe"
    fake_iscc.write_bytes(b"fake-iscc")

    assert build_release.find_iscc(str(fake_iscc)) == str(fake_iscc)

    portable = tmp_path / "word-format-assistant-9.9.9.exe"
    portable.write_bytes(b"portable-payload")
    out_dir = tmp_path / "out"
    captured: list[list[str]] = []

    def fake_run(cmd: list[str], cwd: Path | None = None) -> None:
        captured.append(cmd)
        (out_dir / "word-format-assistant-setup-9.9.9.exe").write_bytes(b"setup")

    monkeypatch.setattr(build_release, "run", fake_run)
    setup = build_release.build_installer(
        version="9.9.9",
        portable_exe=portable,
        out_dir=out_dir,
        iscc_path=str(fake_iscc),
    )

    assert setup == out_dir / "word-format-assistant-setup-9.9.9.exe"
    assert captured == [
        [
            str(fake_iscc),
            "/DAppVersion=9.9.9",
            f"/DAppExePath={portable.resolve()}",
            f"/DOutputDir={out_dir.resolve()}",
            str(ROOT / "scripts" / "installer.iss"),
        ]
    ]

    monkeypatch.setattr(build_release, "run", lambda cmd, cwd=None: None)
    with pytest.raises(SystemExit):
        build_release.build_installer(
            version="9.9.9",
            portable_exe=portable,
            out_dir=tmp_path / "out-missing",
            iscc_path=str(fake_iscc),
        )


def test_write_release_artifacts_keeps_setup_and_cleans_stale_portable(
    tmp_path: Path,
) -> None:
    build_release = _load_script("build_release")
    key, pub = _keypair()
    out_dir = tmp_path / "release"
    out_dir.mkdir()
    setup = out_dir / "word-format-assistant-setup-9.9.9.exe"
    setup.write_bytes(b"old-setup")
    stale = out_dir / "word-format-assistant-9.9.8.exe"
    stale.write_bytes(b"stale-portable")
    source = tmp_path / "word-format-assistant-9.9.9.exe"
    source.write_bytes(b"portable-payload")

    target, manifest = build_release.write_release_artifacts(
        version="9.9.9",
        notes="测试",
        exe_path=source,
        out_dir=out_dir,
        key=key,
        repo="owner/repo",
    )

    assert target == out_dir / "word-format-assistant-9.9.9.exe"
    assert target.is_file()
    assert setup.is_file()
    assert not stale.exists()
    loaded = json.loads((out_dir / "latest.json").read_text(encoding="utf-8"))
    assert list(loaded["assets"]) == ["word-format-assistant-9.9.9.exe"]
    assert not any("-setup-" in name for name in loaded["assets"])
    assert not any("-setup-" in name for name in manifest["assets"])
    sums_text = (out_dir / "SHA256SUMS").read_text(encoding="utf-8")
    assert len(sums_text.splitlines()) == 1
    assert "-setup-" not in sums_text
    assert "word-format-assistant-9.9.9.exe" in sums_text
    build_release.verify_manifest(loaded, pub, exe_path=target)


def test_build_release_main_builds_and_verifies_installer(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    build_release = _load_script("build_release")
    key, pub = _keypair()
    key_path = tmp_path / "private.pem"
    _write_key(key_path, key)
    exe = tmp_path / "word-format-assistant.exe"
    exe.write_bytes(b"local-packaged-exe")
    out_dir = tmp_path / "release" / "v9.9.9"
    monkeypatch.setattr(build_release, "embedded_public_key_hex", lambda: pub)
    installer_calls: list[dict[str, object]] = []

    def fake_build_installer(
        *,
        version: str,
        portable_exe: Path,
        out_dir: Path,
        iscc_path: str | None = None,
    ) -> Path:
        installer_calls.append(
            {
                "version": version,
                "portable_exe": portable_exe,
                "out_dir": out_dir,
                "iscc_path": iscc_path,
            }
        )
        setup = out_dir / f"word-format-assistant-setup-{version}.exe"
        setup.write_bytes(b"fake-setup-exe")
        return setup

    monkeypatch.setattr(build_release, "build_installer", fake_build_installer)
    code = build_release.main(
        [
            "--version",
            "9.9.9",
            "--skip-pyinstaller",
            "--exe",
            str(exe),
            "--out-dir",
            str(out_dir),
            "--key",
            str(key_path),
            "--repo",
            "LXH-coding/word-format-assistant",
            "--notes",
            "安装包测试",
            "--iscc",
            "C:/Tools/ISCC.exe",
        ]
    )

    assert code == 0
    portable = out_dir / "word-format-assistant-9.9.9.exe"
    setup = out_dir / "word-format-assistant-setup-9.9.9.exe"
    assert portable.is_file()
    assert setup.is_file()
    assert installer_calls == [
        {
            "version": "9.9.9",
            "portable_exe": portable,
            "out_dir": out_dir,
            "iscc_path": "C:/Tools/ISCC.exe",
        }
    ]
    manifest = json.loads((out_dir / "latest.json").read_text(encoding="utf-8"))
    assert list(manifest["assets"]) == ["word-format-assistant-9.9.9.exe"]
    assert setup.name not in manifest["assets"]
    assert setup.name not in manifest["signed"]["sums"]
    assert "-setup-" not in (out_dir / "SHA256SUMS").read_text(encoding="utf-8")
    build_release.verify_manifest(manifest, pub, exe_path=portable)


def test_load_release_inputs_does_not_fall_back_to_setup_exe(tmp_path: Path) -> None:
    publish_release = _load_script("publish_release")
    release_dir = _make_dummy_release_dir(tmp_path / "release", version="0.1.0")
    portable = release_dir / "word-format-assistant-0.1.0.exe"
    portable.unlink()
    (release_dir / "word-format-assistant-setup-0.1.0.exe").write_bytes(b"setup")

    with pytest.raises(publish_release.PublishError):
        publish_release.load_release_inputs(release_dir, "0.1.0")


def test_publish_dry_run_includes_setup_exe_as_fourth_asset(
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    publish_release = _load_script("publish_release")
    release_dir = _make_dummy_release_dir(tmp_path / "release", version="0.1.0")
    setup = release_dir / "word-format-assistant-setup-0.1.0.exe"
    setup.write_bytes(b"setup-binary")

    def forbidden_run(*args, **kwargs):
        raise AssertionError("dry-run 不应调用 gh 或任何子进程")

    monkeypatch.setattr(publish_release.subprocess, "run", forbidden_run)
    code = publish_release.main(
        [
            "--version",
            "0.1.0",
            "--repo",
            "LXH-coding/word-format-assistant",
            "--release-dir",
            str(release_dir),
            "--notes",
            "测试发布",
            "--dry-run",
            "--allow-mismatch",
        ]
    )
    output = capsys.readouterr().out

    assert code == 0
    for name in (
        "word-format-assistant-0.1.0.exe",
        "latest.json",
        "SHA256SUMS",
        "word-format-assistant-setup-0.1.0.exe",
    ):
        assert name in output
    assert str(setup) in output


def test_publish_retries_gh_command_with_backoff(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    publish_release = _load_script("publish_release")
    results = iter(
        [
            subprocess.CompletedProcess(["gh"], 1, stdout="", stderr="error connecting"),
            subprocess.CompletedProcess(["gh"], 1, stdout="", stderr="error connecting"),
            subprocess.CompletedProcess(["gh"], 0, stdout="ok", stderr=""),
        ]
    )
    calls: list[list[str]] = []
    sleeps: list[float] = []

    def fake_run(command: list[str], **kwargs):
        calls.append(list(command))
        return next(results)

    monkeypatch.setattr(publish_release.subprocess, "run", fake_run)
    monkeypatch.setattr(publish_release.time, "sleep", sleeps.append)

    result = publish_release._run_gh(["gh", "release", "upload", "v0.1.0"])

    assert result.returncode == 0
    assert len(calls) == 3
    assert sleeps == [2.0, 5.0]

    monkeypatch.setattr(
        publish_release.subprocess,
        "run",
        lambda command, **kwargs: subprocess.CompletedProcess(
            command, 1, stdout="", stderr="error connecting to api.github.com"
        ),
    )
    sleeps.clear()
    with pytest.raises(publish_release.PublishError, match="error connecting"):
        publish_release._run_gh(["gh", "release", "upload", "v0.1.0"])
    assert sleeps == [2.0, 5.0]


def test_publish_create_failure_recovers_when_release_exists(
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    publish_release = _load_script("publish_release")
    release_dir = _make_dummy_release_dir(tmp_path / "release", version="0.1.0")
    (release_dir / "word-format-assistant-setup-0.1.0.exe").write_bytes(b"setup")
    expected_names = [
        "word-format-assistant-0.1.0.exe",
        "latest.json",
        "SHA256SUMS",
        "word-format-assistant-setup-0.1.0.exe",
    ]
    commands: list[list[str]] = []
    sleeps: list[float] = []

    def fake_run(command: list[str], **kwargs):
        commands.append(list(command))
        joined = " ".join(command)
        if command[:3] == ["gh", "auth", "status"]:
            return subprocess.CompletedProcess(command, 0, stdout="logged in", stderr="")
        if command[:3] == ["gh", "release", "create"]:
            return subprocess.CompletedProcess(
                command,
                1,
                stdout="",
                stderr="error connecting to api.github.com",
            )
        if command[:3] == ["gh", "release", "view"] and not any(
            "assets" in part for part in command
        ):
            exists = any("release create" in " ".join(item) for item in commands[:-1])
            return subprocess.CompletedProcess(command, 0 if exists else 1, stdout="", stderr="")
        if command[:3] == ["gh", "release", "view"]:
            payload = {
                "url": "https://github.com/owner/repo/releases/tag/v0.1.0",
                "isDraft": False,
                "isPrerelease": False,
                "publishedAt": "2026-12-25T00:00:00Z",
                "tagName": "v0.1.0",
                "assets": [{"name": name} for name in expected_names],
            }
            return subprocess.CompletedProcess(
                command,
                0,
                stdout=json.dumps(payload),
                stderr="",
            )
        assert "upload" in joined or "edit" in joined
        return subprocess.CompletedProcess(command, 0, stdout="", stderr="")

    monkeypatch.setattr(publish_release, "read_app_version", lambda: "0.1.0")
    monkeypatch.setattr(publish_release, "find_gh", lambda: "gh")
    monkeypatch.setattr(publish_release.subprocess, "run", fake_run)
    monkeypatch.setattr(publish_release.time, "sleep", sleeps.append)

    code = publish_release.main(
        [
            "--version",
            "0.1.0",
            "--repo",
            "owner/repo",
            "--release-dir",
            str(release_dir),
            "--notes",
            "重试测试",
        ]
    )
    output = capsys.readouterr().out

    assert code == 0
    create_commands = [cmd for cmd in commands if cmd[:3] == ["gh", "release", "create"]]
    upload_commands = [cmd for cmd in commands if "upload" in cmd]
    edit_commands = [cmd for cmd in commands if cmd[:3] == ["gh", "release", "edit"]]
    assert len(create_commands) == 1
    assert len(upload_commands) == 1 and "--clobber" in upload_commands[0]
    for name in expected_names:
        assert str(release_dir / name) in upload_commands[0]
    assert len(edit_commands) == 1
    final_view = [cmd for cmd in commands if cmd[:3] == ["gh", "release", "view"]][-1]
    assert "url,isDraft,isPrerelease,publishedAt,tagName,assets" in final_view
    assert "Release URL：https://github.com/owner/repo/releases/tag/v0.1.0" in output
    assert all(name in output for name in expected_names)


def test_validate_remote_assets_rejects_missing_or_non_ascii() -> None:
    publish_release = _load_script("publish_release")
    expected = ["word-format-assistant-0.1.0.exe", "latest.json", "SHA256SUMS"]

    with pytest.raises(publish_release.PublishError, match="缺失"):
        publish_release._validate_remote_assets(
            {"assets": [{"name": "latest.json"}, {"name": "SHA256SUMS"}]},
            expected,
        )
    with pytest.raises(publish_release.PublishError, match="ASCII"):
        publish_release._validate_remote_assets(
            {
                "assets": [
                    {"name": "word-format-assistant-0.1.0.exe"},
                    {"name": "latest.json"},
                    {"name": "SHA256SUMS"},
                    {"name": "Word排版助手.exe"},
                ]
            },
            expected,
        )
    with pytest.raises(publish_release.PublishError, match="assets"):
        publish_release._validate_remote_assets({}, expected)
