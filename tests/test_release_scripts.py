from __future__ import annotations

import base64
import importlib.util
import json
import subprocess
import sys
from pathlib import Path
from types import ModuleType

import pytest
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from PIL import Image

ROOT = Path(__file__).resolve().parent.parent


def _load_script(name: str) -> ModuleType:
    path = ROOT / "scripts" / f"{name}.py"
    spec = importlib.util.spec_from_file_location(f"test_{name}", path)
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


def _make_dummy_release_dir(
    directory: Path,
    *,
    version: str,
    exe_name: str | None = None,
) -> Path:
    directory.mkdir(parents=True, exist_ok=True)
    name = exe_name or f"word-format-assistant-{version}.exe"
    (directory / name).write_bytes(b"dummy-exe")
    (directory / "SHA256SUMS").write_text("0" * 64 + f"  {name}\n", encoding="utf-8")
    (directory / "latest.json").write_text(
        json.dumps(
            {
                "version": version,
                "notes": "测试说明",
                "assets": {name: {"url": "https://example.invalid/x", "size": 9, "sha256": "0" * 64}},
            },
            ensure_ascii=False,
        ),
        encoding="utf-8",
    )
    return directory


def test_build_manifest_signs_and_rejects_tampering(tmp_path: Path) -> None:
    build_release = _load_script("build_release")
    key, pub = _keypair()
    filename = "word-format-assistant-0.2.0.exe"
    exe = tmp_path / filename
    exe.write_bytes(b"signed-binary")

    manifest = build_release.build_manifest(
        version="0.2.0",
        notes="更新说明",
        published_at="2026-12-25T00:00:00Z",
        filename=filename,
        exe_path=exe,
        key=key,
        repo="LXH-coding/word-format-assistant",
    )

    assert build_release.public_key_hex(key) == pub
    assert manifest["version"] == "0.2.0"
    assert manifest["assets"][filename]["url"] == (
        "https://github.com/LXH-coding/word-format-assistant/"
        "releases/download/v0.2.0/word-format-assistant-0.2.0.exe"
    )
    assert manifest["assets"][filename]["size"] == len(b"signed-binary")
    build_release.verify_manifest(manifest, pub, exe_path=exe)

    tampered = json.loads(json.dumps(manifest))
    tampered["signed"]["sums"] = "f" * 64 + f"  {filename}\n"
    with pytest.raises(Exception):
        build_release.verify_manifest(tampered, pub, exe_path=exe)

    tampered_hash = json.loads(json.dumps(manifest))
    tampered_hash["assets"][filename]["sha256"] = "e" * 64
    with pytest.raises(ValueError):
        build_release.verify_manifest(tampered_hash, pub, exe_path=exe)

    with pytest.raises(ValueError):
        build_release.build_manifest(
            version="0.2.0",
            notes="",
            published_at="2026-12-25T00:00:00Z",
            filename="Word排版助手-0.2.0.exe",
            exe_path=exe,
            key=key,
            repo="owner/repo",
        )


def test_private_key_loader_round_trip(tmp_path: Path) -> None:
    build_release = _load_script("build_release")
    key, pub = _keypair()
    key_path = tmp_path / "private.pem"
    _write_key(key_path, key)

    loaded = build_release.load_private_key(key_path)

    assert build_release.public_key_hex(loaded) == pub


def test_ensure_icon_creates_multisize_ico(tmp_path: Path) -> None:
    build_release = _load_script("build_release")
    icon_path = tmp_path / "app.ico"

    result = build_release.ensure_icon(icon_path)

    assert result == icon_path
    assert icon_path.stat().st_size > 1000
    with Image.open(icon_path) as image:
        assert image.format == "ICO"
        sizes = image.info.get("sizes") or set()
        assert (16, 16) in sizes
        assert (256, 256) in sizes
    first_mtime = icon_path.stat().st_mtime_ns
    assert build_release.ensure_icon(icon_path) == icon_path
    assert icon_path.stat().st_mtime_ns == first_mtime


def test_skip_pyinstaller_builds_ascii_artifacts_and_self_checks(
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

    code = build_release.main(
        [
            "--version",
            "9.9.9",
            "--skip-pyinstaller",
            "--skip-installer",
            "--exe",
            str(exe),
            "--out-dir",
            str(out_dir),
            "--key",
            str(key_path),
            "--repo",
            "LXH-coding/word-format-assistant",
            "--notes",
            "本地测试",
        ]
    )

    assert code == 0
    asset = out_dir / "word-format-assistant-9.9.9.exe"
    assert asset.is_file()
    assert asset.name.isascii()
    manifest = json.loads((out_dir / "latest.json").read_text(encoding="utf-8"))
    assert manifest["version"] == "9.9.9"
    assert manifest["notes"] == "本地测试"
    assert manifest["assets"][asset.name]["sha256"] == build_release.sha256_file(asset)
    assert (out_dir / "SHA256SUMS").read_text(encoding="utf-8") == manifest["signed"]["sums"]
    build_release.verify_manifest(manifest, pub, exe_path=asset)

    # 复用同一 exe 重新签名，清单中的哈希应保持一致且自检继续通过。
    assert build_release.main(
        [
            "--version",
            "9.9.9",
            "--skip-pyinstaller",
            "--skip-installer",
            "--exe",
            str(asset),
            "--out-dir",
            str(out_dir),
            "--key",
            str(key_path),
            "--repo",
            "LXH-coding/word-format-assistant",
        ]
    ) == 0
    assert json.loads((out_dir / "latest.json").read_text(encoding="utf-8"))["signed"] == manifest["signed"]


def test_publish_dry_run_prints_commands_without_calling_gh(
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    publish_release = _load_script("publish_release")
    release_dir = _make_dummy_release_dir(tmp_path / "release", version="0.1.0")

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
            "--draft",
            "--dry-run",
            "--allow-mismatch",
        ]
    )
    output = capsys.readouterr().out

    assert code == 0
    assert "dry-run" in output
    assert "release create v0.1.0" in output
    assert "release upload v0.1.0" in output
    assert "--clobber" in output
    assert "--draft" in output
    assert "word-format-assistant-0.1.0.exe" in output
    assert "latest.json" in output
    assert "SHA256SUMS" in output


def test_publish_version_mismatch_requires_allow_mismatch(tmp_path: Path) -> None:
    publish_release = _load_script("publish_release")
    release_dir = _make_dummy_release_dir(tmp_path / "release", version="0.2.0")

    with pytest.raises(SystemExit):
        publish_release.main(
            [
                "--version",
                "0.1.0",
                "--release-dir",
                str(release_dir),
                "--dry-run",
            ]
        )
    assert publish_release.main(
        [
            "--version",
            "0.1.0",
            "--repo",
            "owner/repo",
            "--release-dir",
            str(release_dir),
            "--allow-mismatch",
            "--dry-run",
        ]
    ) == 0

    # 目标版本与 app/version.py 不一致时，显式 --allow-mismatch 可 dry-run。
    matching_dir = _make_dummy_release_dir(tmp_path / "release-9", version="9.9.9")
    assert publish_release.main(
        [
            "--version",
            "9.9.9",
            "--repo",
            "owner/repo",
            "--release-dir",
            str(matching_dir),
            "--allow-mismatch",
            "--dry-run",
        ]
    ) == 0


def test_publish_rejects_non_ascii_asset_name(tmp_path: Path) -> None:
    publish_release = _load_script("publish_release")
    release_dir = _make_dummy_release_dir(
        tmp_path / "release",
        version="0.1.0",
        exe_name="Word排版助手-0.1.0.exe",
    )
    with pytest.raises(publish_release.PublishError, match="ASCII"):
        publish_release.load_release_inputs(release_dir, "0.1.0")


def test_publish_script_cli_dry_run(tmp_path: Path) -> None:
    release_dir = _make_dummy_release_dir(tmp_path / "release", version="0.1.0")
    result = subprocess.run(
        [
            sys.executable,
            str(ROOT / "scripts" / "publish_release.py"),
            "--version",
            "0.1.0",
            "--repo",
            "LXH-coding/word-format-assistant",
            "--release-dir",
            str(release_dir),
            "--notes",
            "CLI dry-run",
            "--dry-run",
            "--allow-mismatch",
        ],
        cwd=str(ROOT),
        capture_output=True,
        text=True,
        encoding="utf-8",
        timeout=20,
        check=True,
    )
    assert "dry-run" in result.stdout
    assert "release create v0.1.0" in result.stdout
    assert "word-format-assistant-0.1.0.exe" in result.stdout
