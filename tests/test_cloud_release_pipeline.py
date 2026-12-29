from __future__ import annotations

import base64
import hashlib
import importlib.util
import json
import subprocess
from pathlib import Path
from types import ModuleType

import pytest
import yaml
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

ROOT = Path(__file__).resolve().parent.parent
WORKFLOW = ROOT / ".github" / "workflows" / "release.yml"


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


def _sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _sign_latest(
    *,
    version: str,
    portable_name: str,
    portable_bytes: bytes,
    key: Ed25519PrivateKey,
    repo: str = "owner/repo",
) -> dict:
    digest = hashlib.sha256(portable_bytes).hexdigest()
    sums_text = f"{digest}  {portable_name}\n"
    message = f"app release {version}\n{sums_text}".encode("utf-8")
    signature = base64.b64encode(key.sign(message)).decode("ascii")
    return {
        "version": version,
        "notes": "测试说明",
        "published_at": "2026-01-01T00:00:00Z",
        "assets": {
            portable_name: {
                "url": f"https://github.com/{repo}/releases/download/v{version}/{portable_name}",
                "size": len(portable_bytes),
                "sha256": digest,
            }
        },
        "signed": {"sums": sums_text, "sig": signature},
    }


def _make_release_dir(
    directory: Path,
    *,
    version: str,
    key: Ed25519PrivateKey,
    latest_override: dict | None = None,
) -> dict[str, bytes]:
    directory.mkdir(parents=True, exist_ok=True)
    portable_name = f"word-format-assistant-{version}.exe"
    setup_name = f"word-format-assistant-setup-{version}.exe"
    files = {
        portable_name: b"portable-exe-payload-" + version.encode(),
        setup_name: b"setup-installer-payload-" + version.encode(),
    }
    for name, data in files.items():
        (directory / name).write_bytes(data)
    latest = latest_override or _sign_latest(
        version=version,
        portable_name=portable_name,
        portable_bytes=files[portable_name],
        key=key,
    )
    files["latest.json"] = (json.dumps(latest, ensure_ascii=False, indent=2) + "\n").encode(
        "utf-8"
    )
    files["SHA256SUMS"] = latest["signed"]["sums"].encode("utf-8")
    (directory / "latest.json").write_bytes(files["latest.json"])
    (directory / "SHA256SUMS").write_bytes(files["SHA256SUMS"])
    return files


def _release_payload(
    files: dict[str, bytes],
    *,
    version: str,
    missing_digest: set[str] | None = None,
) -> dict:
    missing_digest = missing_digest or set()
    assets = []
    for name, data in files.items():
        assets.append(
            {
                "name": name,
                "size": len(data),
                "digest": None
                if name in missing_digest
                else f"sha256:{hashlib.sha256(data).hexdigest()}",
                "browser_download_url": f"https://example.invalid/download/{name}",
            }
        )
    return {
        "tag_name": f"v{version}",
        "draft": False,
        "prerelease": False,
        "html_url": f"https://example.invalid/releases/tag/v{version}",
        "assets": assets,
    }


# ---------- build_release.py --build-only ----------


def test_build_only_rejects_skip_pyinstaller_without_loading_key(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    build_release = _load_script("build_release")

    def _forbidden(*args: object, **kwargs: object) -> object:
        raise AssertionError("--build-only 不得调用 load_private_key")

    monkeypatch.setattr(build_release, "load_private_key", _forbidden)
    with pytest.raises(SystemExit, match="互斥"):
        build_release.main(["--build-only", "--skip-pyinstaller"])


def test_build_only_builds_two_exes_cleans_stale_files_and_never_loads_key(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    build_release = _load_script("build_release")
    version = "0.2.7"
    out_dir = tmp_path / "release" / f"v{version}"
    out_dir.mkdir(parents=True)
    (out_dir / "latest.json").write_text("{}", encoding="utf-8")
    (out_dir / "SHA256SUMS").write_text("stale", encoding="utf-8")
    (out_dir / "word-format-assistant-0.2.6.exe").write_bytes(b"old")
    (out_dir / "junk.old").write_bytes(b"old")
    nested = out_dir / "keep-subdir"
    nested.mkdir()
    (nested / "keep.txt").write_text("keep", encoding="utf-8")

    calls: dict[str, object] = {}

    def _forbidden(*args: object, **kwargs: object) -> object:
        raise AssertionError("--build-only 不得调用 load_private_key")

    monkeypatch.setattr(build_release, "load_private_key", _forbidden)

    def fake_build_frontend(force: bool = False) -> None:
        calls["frontend_force"] = force

    built_exe = tmp_path / "dist" / "word-format-assistant.exe"
    built_exe.parent.mkdir(parents=True)
    built_exe.write_bytes(b"built-portable-exe")

    def fake_build_pyinstaller(version: str | None = None) -> Path:
        calls["pyinstaller_version"] = version
        return built_exe

    def fake_build_installer(
        *,
        version: str,
        portable_exe: Path,
        out_dir: Path,
        iscc_path: str | None = None,
    ) -> Path:
        calls["installer_portable"] = portable_exe
        calls["installer_iscc"] = iscc_path
        setup = Path(out_dir) / f"word-format-assistant-setup-{version}.exe"
        setup.write_bytes(b"built-setup-exe")
        return setup

    monkeypatch.setattr(build_release, "build_frontend", fake_build_frontend)
    monkeypatch.setattr(build_release, "build_pyinstaller", fake_build_pyinstaller)
    monkeypatch.setattr(build_release, "build_installer", fake_build_installer)

    assert (
        build_release.main(
            ["--build-only", "--version", version, "--out-dir", str(out_dir)]
        )
        == 0
    )

    assert calls["frontend_force"] is True
    assert calls["pyinstaller_version"] == version
    assert calls["installer_iscc"] is None
    files = {path.name for path in out_dir.iterdir() if path.is_file()}
    assert files == {
        f"word-format-assistant-{version}.exe",
        f"word-format-assistant-setup-{version}.exe",
    }
    assert not (out_dir / "latest.json").exists()
    assert not (out_dir / "SHA256SUMS").exists()
    assert (out_dir / f"word-format-assistant-{version}.exe").read_bytes() == b"built-portable-exe"
    assert (nested / "keep.txt").is_file()
    assert calls["installer_portable"] == out_dir / f"word-format-assistant-{version}.exe"


# ---------- verify_remote_release.py ----------


def test_verify_release_assets_accepts_matching_digests(tmp_path: Path) -> None:
    verify = _load_script("verify_remote_release")
    key, _ = _keypair()
    version = "0.2.7"
    release_dir = tmp_path / "release"
    files = _make_release_dir(release_dir, version=version, key=key)
    release = _release_payload(files, version=version)
    pending = verify.validate_release_assets(version, release, release_dir)
    assert pending == []
    verify.verify_missing_digests(pending, release_dir, fetch_bytes=lambda url: b"")


def test_verify_release_assets_falls_back_to_download_when_digest_missing(
    tmp_path: Path,
) -> None:
    verify = _load_script("verify_remote_release")
    key, _ = _keypair()
    version = "0.2.7"
    release_dir = tmp_path / "release"
    files = _make_release_dir(release_dir, version=version, key=key)
    setup_name = f"word-format-assistant-setup-{version}.exe"
    release = _release_payload(files, version=version, missing_digest={setup_name})
    pending = verify.validate_release_assets(version, release, release_dir)
    assert [item["name"] for item in pending] == [setup_name]

    seen_urls: list[str] = []

    def fetch(url: str) -> bytes:
        seen_urls.append(url)
        return files[setup_name]

    verify.verify_missing_digests(pending, release_dir, fetch_bytes=fetch)
    assert seen_urls == [f"https://example.invalid/download/{setup_name}"]

    with pytest.raises(verify.VerifyError, match="SHA-256"):
        verify.verify_missing_digests(
            pending,
            release_dir,
            fetch_bytes=lambda url: b"x" * len(files[setup_name]),
        )


def test_verify_release_assets_rejects_bad_asset_sets(tmp_path: Path) -> None:
    verify = _load_script("verify_remote_release")
    key, _ = _keypair()
    version = "0.2.7"
    release_dir = tmp_path / "release"
    files = _make_release_dir(release_dir, version=version, key=key)
    release = _release_payload(files, version=version)

    missing_setup = json.loads(json.dumps(release))
    missing_setup["assets"] = [
        item for item in missing_setup["assets"] if "-setup-" not in item["name"]
    ]
    with pytest.raises(verify.VerifyError, match="缺少资产"):
        verify.validate_release_assets(version, missing_setup, release_dir)

    extra = json.loads(json.dumps(release))
    extra["assets"].append(
        {
            "name": "extra.bin",
            "size": 1,
            "digest": "sha256:" + "0" * 64,
            "browser_download_url": "https://example.invalid/extra.bin",
        }
    )
    with pytest.raises(verify.VerifyError, match="多余资产"):
        verify.validate_release_assets(version, extra, release_dir)

    non_ascii = json.loads(json.dumps(release))
    non_ascii["assets"][0]["name"] = "word-format-assistant-0.2.7-中文.exe"
    with pytest.raises(verify.VerifyError, match="ASCII"):
        verify.validate_release_assets(version, non_ascii, release_dir)

    draft = json.loads(json.dumps(release))
    draft["draft"] = True
    with pytest.raises(verify.VerifyError, match="draft=false"):
        verify.validate_release_assets(version, draft, release_dir)

    prerelease = json.loads(json.dumps(release))
    prerelease["prerelease"] = True
    with pytest.raises(verify.VerifyError, match="prerelease=false"):
        verify.validate_release_assets(version, prerelease, release_dir)

    # 真实 gh api REST 响应没有 isDraft/isPrerelease 键，只有 draft/prerelease
    real_shape = json.loads(json.dumps(release))
    assert "isDraft" not in real_shape and "isPrerelease" not in real_shape
    assert verify.validate_release_assets(version, real_shape, release_dir) == []

    camel_case_only = json.loads(json.dumps(release))
    del camel_case_only["draft"]
    del camel_case_only["prerelease"]
    camel_case_only["isDraft"] = False
    camel_case_only["isPrerelease"] = False
    with pytest.raises(verify.VerifyError, match="draft=false"):
        verify.validate_release_assets(version, camel_case_only, release_dir)

    digest_mismatch = json.loads(json.dumps(release))
    digest_mismatch["assets"][0]["digest"] = "sha256:" + "f" * 64
    with pytest.raises(verify.VerifyError, match="SHA-256"):
        verify.validate_release_assets(version, digest_mismatch, release_dir)


def test_verify_public_latest_checks_content_and_signature(tmp_path: Path) -> None:
    verify = _load_script("verify_remote_release")
    key, pub = _keypair()
    version = "0.2.7"
    release_dir = tmp_path / "release"
    _make_release_dir(release_dir, version=version, key=key)
    latest_bytes = (release_dir / "latest.json").read_bytes()

    feed = verify.verify_public_latest(
        version,
        "owner/repo",
        release_dir,
        pubkey_hex=pub,
        fetch_bytes=lambda url: latest_bytes,
        attempts=1,
    )
    assert feed["version"] == version

    _, wrong_pub = _keypair()
    with pytest.raises(verify.VerifyError, match="验签失败"):
        verify.verify_public_latest(
            version,
            "owner/repo",
            release_dir,
            pubkey_hex=wrong_pub,
            fetch_bytes=lambda url: latest_bytes,
            attempts=1,
        )

    wrong_version = json.loads(latest_bytes.decode("utf-8"))
    wrong_version["version"] = "9.9.9"
    with pytest.raises(verify.VerifyError, match="版本"):
        verify.verify_public_latest(
            version,
            "owner/repo",
            release_dir,
            pubkey_hex=pub,
            fetch_bytes=lambda url: json.dumps(wrong_version).encode("utf-8"),
            attempts=1,
        )


def test_verify_tag_commit_parses_annotated_and_lightweight_remote_tags() -> None:
    verify = _load_script("verify_remote_release")
    version = "0.2.7"
    commit = "a" * 40
    tag_object = "b" * 40

    annotated = subprocess.CompletedProcess(
        ["git"],
        0,
        stdout=f"{tag_object}\trefs/tags/v{version}\n{commit}\trefs/tags/v{version}^{{}}\n",
        stderr="",
    )
    lightweight = subprocess.CompletedProcess(
        ["git"],
        0,
        stdout=f"{commit}\trefs/tags/v{version}\n",
        stderr="",
    )
    calls: list[list[str]] = []

    def make_run(result: subprocess.CompletedProcess[str]):
        def fake_run(command: list[str], **kwargs: object) -> subprocess.CompletedProcess[str]:
            calls.append(command)
            return result

        return fake_run

    assert verify.verify_tag_commit(version, commit, run=make_run(annotated)) == commit
    assert verify.verify_tag_commit(version, commit, run=make_run(lightweight)) == commit
    assert verify.parse_tag_commit(annotated.stdout, version) == commit
    assert verify.parse_tag_commit(lightweight.stdout, version) == commit
    assert calls[0][:4] == ["git", "ls-remote", "--tags", "origin"]
    assert f"refs/tags/v{version}^{{}}" in calls[0]

    with pytest.raises(verify.VerifyError, match="不一致"):
        verify.verify_tag_commit(version, "c" * 40, run=make_run(lightweight))
    empty = subprocess.CompletedProcess(["git"], 0, stdout="", stderr="")
    with pytest.raises(verify.VerifyError, match="不存在"):
        verify.verify_tag_commit(version, commit, run=make_run(empty))


# ---------- sync_main_release.py ----------


def _fake_gh_run(
    files: dict[str, bytes],
    release: dict,
    *,
    tamper: dict[str, bytes] | None = None,
):
    tamper = tamper or {}

    def fake_run(command: list[str], **kwargs: object) -> subprocess.CompletedProcess[str]:
        if command[:3] == ["gh", "release", "download"]:
            target = Path(command[command.index("--dir") + 1])
            for name, data in files.items():
                (target / name).write_bytes(tamper.get(name, data))
            return subprocess.CompletedProcess(command, 0, stdout="", stderr="")
        if command[:2] == ["gh", "api"]:
            return subprocess.CompletedProcess(
                command, 0, stdout=json.dumps(release), stderr=""
            )
        raise AssertionError(f"unexpected command: {command}")

    return fake_run


def test_sync_downloads_verifies_and_writes_destination(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    sync = _load_script("sync_main_release")
    key, pub = _keypair()
    version = "0.2.7"
    source_dir = tmp_path / "source"
    files = _make_release_dir(source_dir, version=version, key=key)
    release = _release_payload(files, version=version)
    monkeypatch.setattr(sync, "UPDATE_PUBLIC_KEY_HEX", pub)
    monkeypatch.setattr(sync.subprocess, "run", _fake_gh_run(files, release))
    dest = tmp_path / "main" / "release" / f"v{version}"

    assert (
        sync.main(["--version", version, "--repo", "owner/repo", "--dest", str(dest)])
        == 0
    )
    assert {path.name for path in dest.iterdir()} == set(files)
    for name, data in files.items():
        assert (dest / name).read_bytes() == data


def test_sync_rejects_tampered_download_and_does_not_create_dest(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    sync = _load_script("sync_main_release")
    key, pub = _keypair()
    version = "0.2.7"
    source_dir = tmp_path / "source"
    files = _make_release_dir(source_dir, version=version, key=key)
    release = _release_payload(files, version=version)
    portable = f"word-format-assistant-{version}.exe"
    tampered = bytearray(files[portable])
    tampered[0] ^= 0xFF
    monkeypatch.setattr(sync, "UPDATE_PUBLIC_KEY_HEX", pub)
    monkeypatch.setattr(
        sync.subprocess,
        "run",
        _fake_gh_run(files, release, tamper={portable: bytes(tampered)}),
    )
    dest = tmp_path / "dest"

    with pytest.raises(SystemExit, match="SHA-256"):
        sync.main(["--version", version, "--repo", "owner/repo", "--dest", str(dest)])
    assert not dest.exists()


def test_sync_refuses_stranger_files_in_destination(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    sync = _load_script("sync_main_release")
    key, pub = _keypair()
    version = "0.2.7"
    source_dir = tmp_path / "source"
    files = _make_release_dir(source_dir, version=version, key=key)
    release = _release_payload(files, version=version)
    monkeypatch.setattr(sync, "UPDATE_PUBLIC_KEY_HEX", pub)
    monkeypatch.setattr(sync.subprocess, "run", _fake_gh_run(files, release))
    dest = tmp_path / "dest"
    dest.mkdir()
    stranger = dest / "keep-me.txt"
    stranger.write_text("user data", encoding="utf-8")

    with pytest.raises(SystemExit, match="keep-me.txt"):
        sync.main(["--version", version, "--repo", "owner/repo", "--dest", str(dest)])
    assert stranger.read_text(encoding="utf-8") == "user data"
    assert {path.name for path in dest.iterdir()} == {"keep-me.txt"}


def test_sync_rejects_bad_latest_version_or_signature(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    sync = _load_script("sync_main_release")
    key, _ = _keypair()
    version = "0.2.7"

    wrong_version_dir = tmp_path / "wrong-version"
    wrong_version_latest = _sign_latest(
        version="0.2.6",
        portable_name=f"word-format-assistant-{version}.exe",
        portable_bytes=b"portable-exe-payload-0.2.7",
        key=key,
    )
    wrong_files = _make_release_dir(
        wrong_version_dir,
        version=version,
        key=key,
        latest_override=wrong_version_latest,
    )
    wrong_release = _release_payload(wrong_files, version=version)
    monkeypatch.setattr(sync.subprocess, "run", _fake_gh_run(wrong_files, wrong_release))
    dest = tmp_path / "dest-version"
    with pytest.raises(SystemExit, match="版本"):
        sync.main(["--version", version, "--repo", "owner/repo", "--dest", str(dest)])
    assert not dest.exists()

    bad_sig_dir = tmp_path / "bad-sig"
    bad_sig_files = _make_release_dir(bad_sig_dir, version=version, key=key)
    bad_sig_release = _release_payload(bad_sig_files, version=version)
    # 不覆盖内置公钥：临时 key 签出的 latest.json 必然验签失败
    monkeypatch.setattr(
        sync.subprocess, "run", _fake_gh_run(bad_sig_files, bad_sig_release)
    )
    dest2 = tmp_path / "dest-sig"
    with pytest.raises(SystemExit, match="验签失败"):
        sync.main(["--version", version, "--repo", "owner/repo", "--dest", str(dest2)])
    assert not dest2.exists()


# ---------- workflow 静态契约 ----------


def test_release_workflow_static_contract() -> None:
    data = yaml.safe_load(WORKFLOW.read_text(encoding="utf-8"))
    on_section = data.get("on", data.get(True))
    assert set(on_section.keys()) == {"workflow_dispatch"}
    inputs = on_section["workflow_dispatch"]["inputs"]
    assert set(inputs.keys()) == {"mode", "notes"}
    assert inputs["mode"]["options"] == ["dry-run", "publish"]
    assert inputs["mode"]["default"] == "dry-run"
    assert inputs["notes"]["required"] is False

    concurrency = data["concurrency"]
    assert concurrency["group"] == "release-pipeline"
    assert concurrency["cancel-in-progress"] is False

    jobs = data["jobs"]
    assert set(jobs.keys()) == {"build", "publish"}
    build = jobs["build"]
    publish = jobs["publish"]

    assert "environment" not in build
    assert build["permissions"] == {"contents": "read"}
    assert "UPDATE_SIGNING_KEY_PEM" not in str(build)
    assert build["outputs"]["version"] == "${{ steps.meta.outputs.version }}"

    assert publish["needs"] == "build"
    assert publish["environment"] == "release"
    assert "inputs.mode == 'publish'" in publish["if"]
    assert publish["permissions"] == {"contents": "write"}


def test_release_workflow_pwsh_and_tag_creation_contract() -> None:
    text = WORKFLOW.read_text(encoding="utf-8")
    data = yaml.safe_load(text)
    assert data["defaults"]["run"]["shell"] == "pwsh"
    assert "git push" not in text
    assert "git tag" not in text

    run_scripts: list[str] = []
    for job in data["jobs"].values():
        for step in job["steps"]:
            if isinstance(step.get("run"), str):
                run_scripts.append(step["run"])
    assert run_scripts
    for script in run_scripts:
        if "$ErrorActionPreference = 'Stop'" in script:
            assert "$PSNativeCommandUseErrorActionPreference = $false" in script
    assert any("$ErrorActionPreference = 'Stop'" in script for script in run_scripts)
    publish_step = next(
        step
        for step in data["jobs"]["publish"]["steps"]
        if step.get("name") == "Publish GitHub Release"
    )
    assert "--target ${{ github.sha }}" in publish_step["run"]


def test_publish_build_commands_target_flag() -> None:
    publish = _load_script("publish_release")
    common = dict(
        gh="gh",
        tag="v0.2.7",
        repo="owner/repo",
        title="Word 排版助手 v0.2.7",
        notes_file="notes.md",
        files=["word-format-assistant-0.2.7.exe"],
        draft=False,
        clobber=True,
    )
    with_target = publish.build_commands(release_exists=False, target="abc123", **common)[0]
    assert with_target[with_target.index("--target") + 1] == "abc123"
    without_target = publish.build_commands(release_exists=False, **common)[0]
    assert "--target" not in without_target
    existing = publish.build_commands(release_exists=True, target="abc123", **common)
    assert all("--target" not in command for command in existing)
