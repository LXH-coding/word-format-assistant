"""从 GitHub Release 下载已发布产物到本机指定目录并校验。

用法：
    python scripts/sync_main_release.py --version 0.2.8 --dest "C:/path/to/main/release/v0.2.8"

下载在临时目录完成并核对远端 size/digest、latest.json 签名与版本；
任一项不一致都不会写入 ``--dest``，也不会删除目标目录中的陌生文件。
"""
from __future__ import annotations

import argparse
import hashlib
import json
import re
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path
from typing import Any, Callable

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from app.update.client import (
    DEFAULT_REPO_NAME,
    DEFAULT_REPO_OWNER,
    UPDATE_PUBLIC_KEY_HEX,
    UpdateError,
    is_safe_ascii_asset_name,
    normalize_version,
    parse_sums,
    verify_release_signature,
)

APP_NAME = "word-format-assistant"
DEFAULT_REPO = f"{DEFAULT_REPO_OWNER}/{DEFAULT_REPO_NAME}"
IGNORED_SYSTEM_FILES = {"thumbs.db", "desktop.ini"}


class SyncError(RuntimeError):
    pass


def log(message: str) -> None:
    text = f"[sync_main_release] {message}"
    try:
        print(text, flush=True)
    except UnicodeEncodeError:
        encoding = getattr(sys.stdout, "encoding", None) or "utf-8"
        print(text.encode(encoding, errors="replace").decode(encoding), flush=True)


def sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def read_app_version() -> str:
    path = ROOT / "app" / "version.py"
    match = re.search(
        r'__version__\s*=\s*["\']([^"\']+)["\']',
        path.read_text(encoding="utf-8"),
    )
    if not match:
        raise SyncError("无法从 app/version.py 读取版本号")
    return normalize_version(match.group(1))


def read_repo(repo_override: str | None = None) -> str:
    if repo_override:
        repo = repo_override.strip()
    else:
        owner = DEFAULT_REPO_OWNER
        name = DEFAULT_REPO_NAME
        defaults_path = ROOT / "app" / "update" / "update_defaults.json"
        try:
            if defaults_path.is_file():
                data = json.loads(defaults_path.read_text(encoding="utf-8-sig"))
                if isinstance(data, dict):
                    if isinstance(data.get("repo_owner"), str) and data["repo_owner"].strip():
                        owner = data["repo_owner"].strip()
                    if isinstance(data.get("repo_name"), str) and data["repo_name"].strip():
                        name = data["repo_name"].strip()
        except (OSError, ValueError, TypeError):
            pass
        repo = f"{owner}/{name}"
    parts = repo.split("/")
    if len(parts) != 2 or not parts[0].strip() or not parts[1].strip():
        raise SyncError("仓库格式应为 owner/name")
    return f"{parts[0].strip()}/{parts[1].strip()}"


def expected_asset_names(version: str) -> list[str]:
    normalized = normalize_version(version)
    return [
        f"{APP_NAME}-{normalized}.exe",
        f"{APP_NAME}-setup-{normalized}.exe",
        "latest.json",
        "SHA256SUMS",
    ]


def _digest_hex(digest: Any, name: str) -> str | None:
    if digest is None:
        return None
    if not isinstance(digest, str) or not digest.startswith("sha256:"):
        raise SyncError(f"资产 {name} 的 digest 格式无效：{digest!r}")
    hex_part = digest[len("sha256:") :].lower()
    if len(hex_part) != 64 or any(char not in "0123456789abcdef" for char in hex_part):
        raise SyncError(f"资产 {name} 的 digest 格式无效：{digest!r}")
    return hex_part


def verify_downloaded_release(
    version: str,
    release: Any,
    directory: Path,
    *,
    pubkey_hex: str | None = None,
) -> dict[str, dict[str, Any]]:
    """核对临时目录中下载的 4 个资产与远端元数据、latest.json 签名。"""
    normalized = normalize_version(version)
    if not isinstance(release, dict):
        raise SyncError("Release API 返回的不是 JSON 对象")
    if release.get("draft") is not False:
        raise SyncError("Release 必须是已发布状态（draft=false）")
    if release.get("prerelease") is not False:
        raise SyncError("Release 不能是预发布状态（prerelease=false）")
    assets = release.get("assets")
    if not isinstance(assets, list):
        raise SyncError("Release 缺少 assets 列表")
    by_name: dict[str, dict[str, Any]] = {}
    for item in assets:
        if not isinstance(item, dict) or not isinstance(item.get("name"), str):
            raise SyncError("Release assets 条目缺少 name")
        by_name[item["name"]] = item

    expected = expected_asset_names(normalized)
    directory_path = Path(directory)
    verified: dict[str, dict[str, Any]] = {}
    for name in expected:
        asset = by_name.get(name)
        if asset is None:
            raise SyncError(f"远端 Release 缺少资产：{name}")
        if not is_safe_ascii_asset_name(name):
            raise SyncError(f"资产名不是纯 ASCII 安全名：{name!r}")
        size = asset.get("size")
        if isinstance(size, bool) or not isinstance(size, int) or size <= 0:
            raise SyncError(f"资产 {name} 的远端 size 无效：{size!r}")
        local = directory_path / name
        if not local.is_file():
            raise SyncError(f"下载产物缺失：{local}")
        local_size = local.stat().st_size
        if local_size != size:
            raise SyncError(
                f"下载产物 {name} 大小不一致：远端 {size}，本地 {local_size}"
            )
        local_sha = sha256_file(local)
        digest_hex = _digest_hex(asset.get("digest"), name)
        if digest_hex is not None and local_sha != digest_hex:
            raise SyncError(f"下载产物 {name} 的 SHA-256 与远端 digest 不一致")
        verified[name] = {"size": local_size, "sha256": local_sha}

    latest_path = directory_path / "latest.json"
    sums_path = directory_path / "SHA256SUMS"
    try:
        feed = json.loads(latest_path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        raise SyncError(f"无法读取 latest.json：{exc}") from exc
    if not isinstance(feed, dict):
        raise SyncError("latest.json 不是 JSON 对象")
    try:
        feed_version = normalize_version(str(feed.get("version") or ""))
    except UpdateError as exc:
        raise SyncError(f"latest.json 版本号无效：{exc}") from exc
    if feed_version != normalized:
        raise SyncError(
            f"latest.json 版本 {feed_version} 与目标版本 {normalized} 不一致"
        )
    signed = feed.get("signed")
    if not isinstance(signed, dict):
        raise SyncError("latest.json 缺少 signed")
    sums = signed.get("sums")
    sig = signed.get("sig")
    if not isinstance(sums, str) or not isinstance(sig, str):
        raise SyncError("latest.json 的 signed 字段无效")
    pubkey = (pubkey_hex if pubkey_hex is not None else UPDATE_PUBLIC_KEY_HEX).strip()
    try:
        verify_release_signature(pubkey, normalized, sums, sig)
    except UpdateError as exc:
        raise SyncError(f"latest.json 验签失败：{exc}") from exc
    local_sums_text = sums_path.read_text(encoding="utf-8")
    if sums != local_sums_text:
        raise SyncError("latest.json 的 signed.sums 与 SHA256SUMS 不一致")
    manifest_assets = feed.get("assets")
    portable = f"{APP_NAME}-{normalized}.exe"
    if not isinstance(manifest_assets, dict) or list(manifest_assets.keys()) != [portable]:
        raise SyncError(f"latest.json 的 assets 必须只包含便携 exe {portable}")
    try:
        parsed_sums = parse_sums(sums)
    except UpdateError as exc:
        raise SyncError(f"SHA256SUMS 无效：{exc}") from exc
    if portable not in parsed_sums:
        raise SyncError(f"签名清单未覆盖便携 exe {portable}")
    if verified[portable]["sha256"] != parsed_sums[portable]:
        raise SyncError(f"便携 exe {portable} 的 SHA-256 与签名清单不一致")
    metadata = manifest_assets[portable]
    if not isinstance(metadata, dict) or metadata.get("size") != verified[portable]["size"]:
        raise SyncError(f"latest.json 中 {portable} 的大小与下载产物不一致")
    return verified


def find_unexpected_entries(dest: Path, expected_names: set[str]) -> list[str]:
    """列出目标目录中不属于本次 4 个预期文件的条目（忽略系统缩略图文件）。"""
    if not dest.exists():
        return []
    if not dest.is_dir():
        raise SyncError(f"目标路径不是目录：{dest}")
    strangers: list[str] = []
    for path in sorted(dest.rglob("*")):
        rel = path.relative_to(dest)
        if path.is_file() and path.name.lower() in IGNORED_SYSTEM_FILES:
            continue
        if len(rel.parts) == 1 and path.is_file() and path.name in expected_names:
            continue
        strangers.append(rel.as_posix())
    return strangers


def run_gh_download(
    repo: str,
    version: str,
    tmp_dir: Path,
    *,
    run: Callable[..., subprocess.CompletedProcess[str]] = subprocess.run,
) -> None:
    normalized = normalize_version(version)
    command = [
        "gh",
        "release",
        "download",
        f"v{normalized}",
        "--repo",
        repo,
        "--dir",
        str(tmp_dir),
    ]
    log(">> " + subprocess.list2cmdline(command))
    result = run(command, text=True, encoding="utf-8", capture_output=True, check=False)
    if result.returncode != 0:
        detail = (result.stderr or result.stdout or "").strip()[:400]
        raise SyncError(f"gh release download 失败（exit {result.returncode}）：{detail}")


def fetch_release_json(
    repo: str,
    version: str,
    *,
    run: Callable[..., subprocess.CompletedProcess[str]] = subprocess.run,
) -> dict[str, Any]:
    normalized = normalize_version(version)
    command = ["gh", "api", f"repos/{repo}/releases/tags/v{normalized}"]
    log(">> " + subprocess.list2cmdline(command))
    result = run(command, text=True, encoding="utf-8", capture_output=True, check=False)
    if result.returncode != 0:
        detail = (result.stderr or result.stdout or "").strip()[:400]
        raise SyncError(f"获取远端 Release 失败（exit {result.returncode}）：{detail}")
    try:
        data = json.loads(result.stdout)
    except ValueError as exc:
        raise SyncError(f"无法解析 Release JSON：{exc}") from exc
    if not isinstance(data, dict):
        raise SyncError("Release API 返回的不是 JSON 对象")
    return data


def main(
    argv: list[str] | None = None,
    *,
    run: Callable[..., subprocess.CompletedProcess[str]] | None = None,
) -> int:
    parser = argparse.ArgumentParser(description="从 GitHub Release 同步发布产物到本机目录")
    parser.add_argument("--version", default=None, help="目标版本（默认 app/version.py）")
    parser.add_argument("--repo", default=None, help="仓库 owner/name")
    parser.add_argument("--dest", required=True, help="目标目录路径")
    args = parser.parse_args(argv)

    run_fn = run or subprocess.run
    try:
        version = normalize_version(args.version or read_app_version())
        repo = read_repo(args.repo)
        dest = Path(args.dest)
        expected = expected_asset_names(version)
        expected_set = set(expected)

        with tempfile.TemporaryDirectory(prefix="wordfmt_sync_") as tmp:
            tmp_dir = Path(tmp)
            run_gh_download(repo, version, tmp_dir, run=run_fn)
            missing = [name for name in expected if not (tmp_dir / name).is_file()]
            if missing:
                raise SyncError(f"下载产物缺少文件：{', '.join(missing)}")
            release = fetch_release_json(repo, version, run=run_fn)
            verify_downloaded_release(
                version,
                release,
                tmp_dir,
                pubkey_hex=UPDATE_PUBLIC_KEY_HEX,
            )

            if dest.exists() and not dest.is_dir():
                raise SyncError(f"目标路径不是目录：{dest}")
            strangers = find_unexpected_entries(dest, expected_set)
            if strangers:
                raise SyncError(
                    "目标目录包含本次发布之外的陌生文件，拒绝写入（不会删除）："
                    + ", ".join(strangers)
                )
            dest.mkdir(parents=True, exist_ok=True)
            for name in expected:
                shutil.copy2(tmp_dir / name, dest / name)

            for name in expected:
                src_hash = sha256_file(tmp_dir / name)
                dst_path = dest / name
                dst_hash = sha256_file(dst_path)
                if dst_hash != src_hash:
                    raise SyncError(f"写入目标目录后校验失败：{name}")
                log(f"{name}  {dst_path.stat().st_size} bytes  SHA-256 {dst_hash}")
    except (SyncError, UpdateError, OSError, ValueError) as exc:
        raise SystemExit(str(exc)) from exc

    log("TARGET VERIFIED OK")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
