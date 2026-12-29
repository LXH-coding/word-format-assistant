"""复核 GitHub Release 远端资产、公开 latest.json 与 tag 指向。

用法：
    python scripts/verify_remote_release.py --version 0.2.7 --repo LXH-coding/word-format-assistant \
        --release-dir release/v0.2.7 --expected-commit <sha>

依赖环境变量 ``GH_TOKEN``（仅用于 ``gh api``，不会出现在命令行参数中）。
"""
from __future__ import annotations

import argparse
import hashlib
import json
import re
import subprocess
import sys
import time
import urllib.request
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
    verify_release_signature,
)
from app.version import __version__

APP_NAME = "word-format-assistant"
FetchBytes = Callable[[str], bytes]


class VerifyError(RuntimeError):
    pass


def log(message: str) -> None:
    text = f"[verify_remote_release] {message}"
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
        raise VerifyError("无法从 app/version.py 读取版本号")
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
        raise VerifyError("仓库格式应为 owner/name")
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
        raise VerifyError(f"资产 {name} 的 digest 格式无效：{digest!r}")
    hex_part = digest[len("sha256:") :].lower()
    if len(hex_part) != 64 or any(char not in "0123456789abcdef" for char in hex_part):
        raise VerifyError(f"资产 {name} 的 digest 格式无效：{digest!r}")
    return hex_part


def validate_release_assets(
    version: str,
    release: Any,
    release_dir: Path,
) -> list[dict[str, Any]]:
    """校验远端 Release 元数据与本地文件；返回缺少 digest 需要回退下载的资产。"""
    normalized = normalize_version(version)
    if not isinstance(release, dict):
        raise VerifyError("Release API 返回的不是 JSON 对象")
    if release.get("draft") is not False:
        raise VerifyError("Release 必须是已发布状态（draft=false）")
    if release.get("prerelease") is not False:
        raise VerifyError("Release 不能是预发布状态（prerelease=false）")
    assets = release.get("assets")
    if not isinstance(assets, list):
        raise VerifyError("Release 缺少 assets 列表")

    expected = expected_asset_names(normalized)
    expected_set = set(expected)
    names: list[str] = []
    by_name: dict[str, dict[str, Any]] = {}
    for item in assets:
        if not isinstance(item, dict) or not isinstance(item.get("name"), str):
            raise VerifyError("Release assets 条目缺少 name")
        name = item["name"]
        if not is_safe_ascii_asset_name(name):
            raise VerifyError(f"Release 资产名不是纯 ASCII 安全名：{name!r}")
        if name in by_name:
            raise VerifyError(f"Release 资产名重复：{name}")
        names.append(name)
        by_name[name] = item

    missing = [name for name in expected if name not in by_name]
    if missing:
        raise VerifyError(f"Release 缺少资产：{', '.join(missing)}")
    extra = [name for name in names if name not in expected_set]
    if extra:
        raise VerifyError(f"Release 包含多余资产：{', '.join(extra)}")

    pending_digest: list[dict[str, Any]] = []
    release_path = Path(release_dir)
    for name in expected:
        asset = by_name[name]
        size = asset.get("size")
        if isinstance(size, bool) or not isinstance(size, int) or size <= 0:
            raise VerifyError(f"资产 {name} 的远端 size 无效：{size!r}")
        local = release_path / name
        if not local.is_file():
            raise VerifyError(f"本地缺少发布产物：{local}")
        local_size = local.stat().st_size
        if local_size != size:
            raise VerifyError(
                f"资产 {name} 大小不一致：远端 {size}，本地 {local_size}"
            )
        digest_hex = _digest_hex(asset.get("digest"), name)
        if digest_hex is None:
            url = asset.get("browser_download_url")
            if not isinstance(url, str) or not url.startswith(("https://", "http://")):
                raise VerifyError(f"资产 {name} 缺少 digest 且没有可下载的 browser_download_url")
            pending_digest.append(asset)
        elif sha256_file(local) != digest_hex:
            raise VerifyError(
                f"资产 {name} 的 SHA-256 与远端 digest 不一致"
            )
    return pending_digest


def default_fetch_bytes(url: str) -> bytes:
    request = urllib.request.Request(url, headers={"Cache-Control": "no-cache"})
    with urllib.request.urlopen(request, timeout=120) as response:
        status = getattr(response, "status", 200)
        if status != 200:
            raise VerifyError(f"下载失败（HTTP {status}）：{url}")
        return response.read()


def verify_missing_digests(
    assets: list[dict[str, Any]],
    release_dir: Path,
    *,
    fetch_bytes: FetchBytes | None = None,
) -> None:
    fetch = fetch_bytes or default_fetch_bytes
    release_path = Path(release_dir)
    for asset in assets:
        name = asset["name"]
        url = asset.get("browser_download_url")
        data = fetch(url)
        if len(data) != asset["size"]:
            raise VerifyError(
                f"资产 {name} 下载字节数与远端 size 不一致：{len(data)} != {asset['size']}"
            )
        local = release_path / name
        if sha256_bytes(data) != sha256_file(local):
            raise VerifyError(f"资产 {name} 回退下载后的 SHA-256 与本地不一致")


def verify_public_latest(
    version: str,
    repo: str,
    release_dir: Path,
    *,
    pubkey_hex: str | None = None,
    fetch_bytes: FetchBytes | None = None,
    attempts: int = 5,
    delay: float = 5.0,
    sleep: Callable[[float], None] = time.sleep,
) -> dict[str, Any]:
    """拉取公开免 Token 的 latest.json，核对内容与签名。"""
    normalized = normalize_version(version)
    release_path = Path(release_dir)
    latest_path = release_path / "latest.json"
    sums_path = release_path / "SHA256SUMS"
    if not latest_path.is_file():
        raise VerifyError(f"本地缺少 latest.json：{latest_path}")
    if not sums_path.is_file():
        raise VerifyError(f"本地缺少 SHA256SUMS：{sums_path}")
    local_latest = json.loads(latest_path.read_text(encoding="utf-8"))
    local_sums = sums_path.read_text(encoding="utf-8")

    url = (
        f"https://github.com/{repo}/releases/latest/download/latest.json"
        f"?cb={int(time.time() * 1000)}"
    )
    fetch = fetch_bytes or default_fetch_bytes
    data: bytes | None = None
    last_error: Exception | None = None
    total = max(1, int(attempts))
    for attempt in range(1, total + 1):
        try:
            data = fetch(url)
            break
        except Exception as exc:  # noqa: BLE001 - 网络重试需要捕获各类下载错误
            last_error = exc
            if attempt < total:
                sleep(delay)
    if data is None:
        raise VerifyError(f"拉取公开 latest.json 失败：{last_error}")

    try:
        feed = json.loads(data.decode("utf-8"))
    except (UnicodeDecodeError, ValueError) as exc:
        raise VerifyError(f"公开 latest.json 不是有效 JSON：{exc}") from exc
    if not isinstance(feed, dict):
        raise VerifyError("公开 latest.json 不是 JSON 对象")
    try:
        feed_version = normalize_version(str(feed.get("version") or ""))
    except UpdateError as exc:
        raise VerifyError(f"公开 latest.json 版本号无效：{exc}") from exc
    if feed_version != normalized:
        raise VerifyError(
            f"公开 latest.json 版本 {feed_version} 与目标版本 {normalized} 不一致"
        )
    if feed != local_latest:
        raise VerifyError("公开 latest.json 内容与本地 latest.json 不一致")

    signed = feed.get("signed")
    if not isinstance(signed, dict):
        raise VerifyError("公开 latest.json 缺少 signed")
    sums = signed.get("sums")
    sig = signed.get("sig")
    if not isinstance(sums, str) or not isinstance(sig, str):
        raise VerifyError("公开 latest.json 的 signed 字段无效")
    if sums != local_sums:
        raise VerifyError("公开 latest.json 的 signed.sums 与本地 SHA256SUMS 不一致")
    assets = feed.get("assets")
    if not isinstance(assets, dict):
        raise VerifyError("公开 latest.json 缺少 assets")
    portable = f"{APP_NAME}-{normalized}.exe"
    if list(assets.keys()) != [portable]:
        raise VerifyError(
            f"公开 latest.json 的 assets 必须只包含便携 exe {portable}，实际：{list(assets.keys())}"
        )
    pubkey = (pubkey_hex if pubkey_hex is not None else UPDATE_PUBLIC_KEY_HEX).strip()
    try:
        verify_release_signature(pubkey, normalized, sums, sig)
    except UpdateError as exc:
        raise VerifyError(f"公开 latest.json 验签失败：{exc}") from exc
    return feed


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
        raise VerifyError(f"获取远端 Release 失败（exit {result.returncode}）：{detail}")
    try:
        data = json.loads(result.stdout)
    except ValueError as exc:
        raise VerifyError(f"无法解析 Release JSON：{exc}") from exc
    if not isinstance(data, dict):
        raise VerifyError("Release API 返回的不是 JSON 对象")
    return data


def parse_tag_commit(ls_remote_output: str, version: str) -> str:
    """从 git ls-remote 输出解析 tag 指向的 commit（兼容 annotated 与 lightweight）。"""
    normalized = normalize_version(version)
    tag_ref = f"refs/tags/v{normalized}"
    peeled_ref = f"{tag_ref}^{{}}"
    refs: dict[str, str] = {}
    for line in (ls_remote_output or "").splitlines():
        parts = line.strip().split()
        if len(parts) < 2:
            continue
        refs[parts[1]] = parts[0]
    if peeled_ref in refs:
        return refs[peeled_ref]
    if tag_ref in refs:
        return refs[tag_ref]
    raise VerifyError(f"远端不存在 tag v{normalized}")


def verify_tag_commit(
    version: str,
    expected_commit: str | None = None,
    *,
    run: Callable[..., subprocess.CompletedProcess[str]] = subprocess.run,
) -> str:
    normalized = normalize_version(version)
    tag = f"v{normalized}"
    command = [
        "git",
        "ls-remote",
        "--tags",
        "origin",
        f"refs/tags/{tag}",
        f"refs/tags/{tag}^{{}}",
    ]
    result = run(command, text=True, encoding="utf-8", capture_output=True, check=False)
    if result.returncode != 0:
        detail = (result.stderr or result.stdout or "").strip()[:400]
        raise VerifyError(f"无法查询远端 tag {tag}：{detail}")
    actual = parse_tag_commit(result.stdout, normalized)
    if expected_commit and actual.lower() != expected_commit.strip().lower():
        raise VerifyError(
            f"tag {tag} 指向 {actual}，与预期 commit {expected_commit} 不一致"
        )
    return actual


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="复核 GitHub Release 远端资产与公开更新清单")
    parser.add_argument("--version", default=None, help="目标版本（默认 app/version.py）")
    parser.add_argument("--repo", default=None, help="仓库 owner/name")
    parser.add_argument("--release-dir", default=None, help="本地发布产物目录")
    parser.add_argument("--pubkey-hex", default=None, help="覆盖内置公钥（仅供测试）")
    parser.add_argument("--expected-commit", default=None, help="期望 tag 指向的 commit SHA")
    args = parser.parse_args(argv)

    try:
        version = normalize_version(args.version or read_app_version())
        repo = read_repo(args.repo)
        release_dir = (
            Path(args.release_dir)
            if args.release_dir
            else ROOT / "release" / f"v{version}"
        )
        pubkey = (args.pubkey_hex or UPDATE_PUBLIC_KEY_HEX).strip()
        release = fetch_release_json(repo, version)
        pending = validate_release_assets(version, release, release_dir)
        verify_missing_digests(pending, release_dir)
        verify_public_latest(version, repo, release_dir, pubkey_hex=pubkey)
        tag_commit = verify_tag_commit(version, args.expected_commit)
    except (VerifyError, UpdateError, OSError, ValueError) as exc:
        raise SystemExit(str(exc)) from exc

    log(f"版本：{version}")
    log(f"Release URL：{release.get('html_url') or release.get('url') or ''}")
    log("远端资产核对通过：4 个资产大小与 SHA-256 一致")
    log("公开 latest.json 核对通过：版本、内容与 Ed25519 签名一致")
    log(f"远端 tag v{version} 指向 commit：{tag_commit}")
    log("REMOTE VERIFIED OK")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
