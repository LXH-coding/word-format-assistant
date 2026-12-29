"""使用本机 gh CLI 登录态发布 GitHub Release（绝不读取内置只读 token）。

用法：
    python scripts/publish_release.py --version 0.1.0 --notes "更新说明"
    python scripts/publish_release.py --version 0.1.0 --notes-file notes.md --draft
    python scripts/publish_release.py --version 0.1.0 --dry-run
"""
from __future__ import annotations

import argparse
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import time
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parent.parent
APP_NAME = "word-format-assistant"
DEFAULT_REPO = "LXH-coding/word-format-assistant"
_VERSION_RE = re.compile(r"^[vV]?(\d+)\.(\d+)\.(\d+)$")


class PublishError(RuntimeError):
    pass


def log(message: str) -> None:
    text = f"[publish_release] {message}"
    try:
        print(text, flush=True)
    except UnicodeEncodeError:
        encoding = getattr(sys.stdout, "encoding", None) or "utf-8"
        print(text.encode(encoding, errors="replace").decode(encoding), flush=True)


def normalize_version(value: str) -> str:
    raw = str(value or "").strip()
    if raw[:1] in ("v", "V"):
        raw = raw[1:]
    if not _VERSION_RE.fullmatch(raw):
        raise PublishError(f"版本号格式无效：{value!r}")
    return raw


def read_app_version() -> str:
    path = ROOT / "app" / "version.py"
    match = re.search(r'__version__\s*=\s*["\']([^"\']+)["\']', path.read_text(encoding="utf-8"))
    if not match:
        raise PublishError("无法从 app/version.py 读取版本号")
    return normalize_version(match.group(1))


def read_repo(repo_override: str | None = None) -> str:
    if repo_override:
        repo = repo_override.strip()
    else:
        owner, name = DEFAULT_REPO.split("/", 1)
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
        raise PublishError("仓库格式应为 owner/name")
    return f"{parts[0].strip()}/{parts[1].strip()}"


def find_gh() -> str:
    found = shutil.which("gh")
    if found:
        return found
    candidates = [
        Path(os.environ.get("LOCALAPPDATA", "")) / "Programs" / "GitHub CLI" / "gh.exe",
        Path.home() / "AppData" / "Local" / "Programs" / "GitHub CLI" / "gh.exe",
    ]
    for candidate in candidates:
        if candidate.is_file():
            return str(candidate)
    raise PublishError("找不到 gh CLI，请先安装 GitHub CLI 并执行 gh auth login")


def _is_ascii_asset_name(name: str) -> bool:
    return bool(name) and all(32 <= ord(char) < 127 for char in name)


def load_release_inputs(
    release_dir: Path,
    version: str,
    *,
    allow_mismatch: bool = False,
) -> tuple[list[Path], dict[str, Any]]:
    latest_path = release_dir / "latest.json"
    sums_path = release_dir / "SHA256SUMS"
    exe_path = release_dir / f"{APP_NAME}-{version}.exe"
    for path in (latest_path, sums_path):
        if not path.is_file():
            raise PublishError(f"缺少发布产物：{path}（请先运行 build_release.py）")
    if not exe_path.is_file():
        matches = sorted(
            path for path in release_dir.glob("*.exe") if "-setup-" not in path.name
        )
        if len(matches) != 1:
            raise PublishError(f"缺少或无法唯一确定发布 exe：{release_dir / (APP_NAME + '-' + version + '.exe')}")
        exe_path = matches[0]
    try:
        feed = json.loads(latest_path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        raise PublishError(f"读取 latest.json 失败：{exc}") from exc
    if not isinstance(feed, dict):
        raise PublishError("latest.json 不是 JSON 对象")
    feed_version = normalize_version(str(feed.get("version") or ""))
    if feed_version != version and not allow_mismatch:
        raise PublishError(
            f"latest.json 版本 {feed_version} 与目标版本 {version} 不一致；"
            "如确需继续请显式加 --allow-mismatch"
        )
    if not _is_ascii_asset_name(exe_path.name):
        raise PublishError(f"发布资产文件名必须为 ASCII：{exe_path.name}")
    return [exe_path, latest_path, sums_path], feed


def build_commands(
    *,
    gh: str,
    tag: str,
    repo: str,
    title: str,
    notes_file: str,
    files: list[str],
    draft: bool,
    clobber: bool,
    release_exists: bool,
    target: str | None = None,
) -> list[list[str]]:
    if not release_exists:
        command = [
            gh,
            "release",
            "create",
            tag,
            "--repo",
            repo,
            "--title",
            title,
            "--notes-file",
            notes_file,
            "--latest",
        ]
        if target:
            command += ["--target", target]
        if draft:
            command.append("--draft")
        command += files
        return [command]
    upload = [gh, "release", "upload", tag, "--repo", repo]
    if clobber:
        upload.append("--clobber")
    upload += files
    edit = [
        gh,
        "release",
        "edit",
        tag,
        "--repo",
        repo,
        "--title",
        title,
        "--notes-file",
        notes_file,
        "--latest",
    ]
    edit.append("--draft" if draft else "--draft=false")
    return [upload, edit]


def _format_command(command: list[str]) -> str:
    return subprocess.list2cmdline(command)


def _resolve_notes(
    *,
    notes: str | None,
    notes_file: str | None,
    feed: dict[str, Any],
    version: str,
) -> str:
    if notes is not None:
        return notes.strip()
    if notes_file:
        path = Path(notes_file)
        if not path.is_file():
            raise PublishError(f"更新说明文件不存在：{path}")
        return path.read_text(encoding="utf-8").strip()
    return str(feed.get("notes") or f"Word 排版助手 v{version}").strip()


def _write_notes_temp(notes: str) -> Path:
    fd, name = tempfile.mkstemp(prefix="wordfmt_release_notes_", suffix=".md")
    os.close(fd)
    path = Path(name)
    path.write_text(notes, encoding="utf-8")
    return path


_GH_ATTEMPTS = 3
_RETRY_DELAYS = (2.0, 5.0)


def _retry_delay(attempt: int) -> float:
    return _RETRY_DELAYS[min(attempt - 1, len(_RETRY_DELAYS) - 1)]


def _run_gh_once(command: list[str]) -> subprocess.CompletedProcess[str]:
    log(">> " + _format_command(command))
    return subprocess.run(command, text=True, encoding="utf-8", capture_output=True)


def _gh_failure_detail(result: subprocess.CompletedProcess[str]) -> str:
    return (result.stderr or result.stdout or "").strip()[:400]


def _run_gh_result(
    command: list[str],
    *,
    attempts: int = _GH_ATTEMPTS,
) -> subprocess.CompletedProcess[str]:
    total = max(1, int(attempts))
    result: subprocess.CompletedProcess[str] | None = None
    for attempt in range(1, total + 1):
        result = _run_gh_once(command)
        if result.returncode == 0 or attempt == total:
            return result
        delay = _retry_delay(attempt)
        log(
            f"gh 命令失败（exit {result.returncode}），"
            f"{delay:g} 秒后重试（{attempt + 1}/{total}）"
        )
        time.sleep(delay)
    assert result is not None
    return result


def _run_gh(
    command: list[str],
    *,
    attempts: int = _GH_ATTEMPTS,
) -> subprocess.CompletedProcess[str]:
    result = _run_gh_result(command, attempts=attempts)
    if result.returncode != 0:
        raise PublishError(
            f"gh 命令失败（exit {result.returncode}）：{_gh_failure_detail(result)}"
        )
    return result


def _release_exists(
    gh: str,
    tag: str,
    repo: str,
    *,
    attempts: int = _GH_ATTEMPTS,
) -> bool:
    result = _run_gh_result(
        [gh, "release", "view", tag, "--repo", repo, "--json", "tagName"],
        attempts=attempts,
    )
    return result.returncode == 0


def _run_create_with_recovery(
    *,
    gh: str,
    tag: str,
    repo: str,
    create_command: list[str],
    attempts: int = _GH_ATTEMPTS,
) -> bool:
    """执行 create；若失败后远端 Release 已存在，返回 True 以转走 upload/edit。"""
    total = max(1, int(attempts))
    result: subprocess.CompletedProcess[str] | None = None
    for attempt in range(1, total + 1):
        result = _run_gh_once(create_command)
        if result.returncode == 0:
            return False
        if _release_exists(gh, tag, repo, attempts=1):
            log("create 返回失败但远端 Release 已存在，转为覆盖上传与编辑")
            return True
        if attempt == total:
            break
        delay = _retry_delay(attempt)
        log(
            f"gh 命令失败（exit {result.returncode}），"
            f"{delay:g} 秒后重试（{attempt + 1}/{total}）"
        )
        time.sleep(delay)
    assert result is not None
    raise PublishError(
        f"gh 命令失败（exit {result.returncode}）：{_gh_failure_detail(result)}"
    )


def _parse_release_view(output: str) -> dict[str, Any]:
    try:
        data = json.loads(output)
    except ValueError as exc:
        raise PublishError(f"无法解析 gh release view 输出：{exc}") from exc
    if not isinstance(data, dict):
        raise PublishError("gh release view 输出不是 JSON 对象")
    return data


def _validate_remote_assets(
    view_data: dict[str, Any],
    expected_names: list[str],
) -> list[str]:
    assets = view_data.get("assets")
    if not isinstance(assets, list):
        raise PublishError("Release 远端信息缺少 assets 列表")
    remote_names = [
        item["name"]
        for item in assets
        if isinstance(item, dict) and isinstance(item.get("name"), str)
    ]
    missing = [name for name in expected_names if name not in remote_names]
    if missing:
        raise PublishError(f"Release 远端资产缺失：{', '.join(missing)}")
    non_ascii = [name for name in remote_names if not _is_ascii_asset_name(name)]
    if non_ascii:
        raise PublishError(f"Release 远端资产名不是纯 ASCII：{', '.join(non_ascii)}")
    return remote_names


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="发布 Word 排版助手到 GitHub Releases")
    parser.add_argument("--version", default=None, help="目标版本（默认 app/version.py）")
    parser.add_argument("--repo", default=None, help="仓库 owner/name")
    parser.add_argument("--release-dir", default=None, help="发布产物目录")
    parser.add_argument("--notes", default=None, help="Release 更新说明")
    parser.add_argument("--notes-file", default=None, help="从文件读取更新说明")
    parser.add_argument("--title", default=None, help="Release 标题")
    parser.add_argument("--draft", action="store_true", help="创建为草稿 Release")
    parser.add_argument(
        "--target",
        default=None,
        help="创建 Release 且 tag 尚不存在时，由 GitHub 服务端在指定 commit 创建 tag",
    )
    parser.add_argument(
        "--clobber",
        action="store_true",
        help="兼容参数；已有 Release 上传时始终带 --clobber 覆盖同名资产",
    )
    parser.add_argument("--dry-run", action="store_true", help="只打印将执行的 gh 命令，不访问远端")
    parser.add_argument(
        "--allow-mismatch",
        action="store_true",
        help="允许目标版本与 app/version.py / latest.json 不一致",
    )
    args = parser.parse_args(argv)

    try:
        app_version = read_app_version()
        version = normalize_version(args.version or app_version)
        if version != app_version and not args.allow_mismatch:
            raise PublishError(
                f"目标版本 {version} 与 app/version.py 的 {app_version} 不一致；"
                "如确需继续请显式加 --allow-mismatch"
            )
        repo = read_repo(args.repo)
        release_dir = (
            Path(args.release_dir)
            if args.release_dir
            else ROOT / "release" / f"v{version}"
        )
        files, feed = load_release_inputs(
            release_dir,
            version,
            allow_mismatch=args.allow_mismatch,
        )
        setup_path = release_dir / f"{APP_NAME}-setup-{version}.exe"
        if setup_path.is_file():
            files.append(setup_path)
        for path in files:
            if not _is_ascii_asset_name(path.name):
                raise PublishError(f"发布资产文件名必须为 ASCII：{path.name}")
        notes = _resolve_notes(
            notes=args.notes,
            notes_file=args.notes_file,
            feed=feed,
            version=version,
        )
    except (PublishError, OSError) as exc:
        raise SystemExit(str(exc)) from exc

    tag = f"v{version}"
    title = args.title or f"Word 排版助手 {tag}"
    file_args = [str(path) for path in files]
    notes_path = _write_notes_temp(notes)
    try:
        if args.dry_run:
            create_cmd = build_commands(
                gh="gh",
                tag=tag,
                repo=repo,
                title=title,
                notes_file=str(notes_path),
                files=file_args,
                draft=args.draft,
                clobber=True,
                release_exists=False,
                target=args.target,
            )[0]
            upload_cmd, edit_cmd = build_commands(
                gh="gh",
                tag=tag,
                repo=repo,
                title=title,
                notes_file=str(notes_path),
                files=file_args,
                draft=args.draft,
                clobber=True,
                release_exists=True,
                target=args.target,
            )
            log("dry-run：不会调用 gh，不会创建 tag/Release，也不会写入远端。")
            log("若 Release 尚不存在：")
            log("  " + _format_command(create_cmd))
            log("若 Release 已存在：")
            log("  " + _format_command(upload_cmd))
            log("  " + _format_command(edit_cmd))
            return 0

        gh = find_gh()
        auth = _run_gh_result([gh, "auth", "status"])
        if auth.returncode != 0:
            detail = _gh_failure_detail(auth)
            suffix = f"（{detail}）" if detail else ""
            raise PublishError(f"gh 未登录：请先在终端执行 gh auth login{suffix}")
        release_exists = _release_exists(gh, tag, repo)
        if not release_exists:
            create_command = build_commands(
                gh=gh,
                tag=tag,
                repo=repo,
                title=title,
                notes_file=str(notes_path),
                files=file_args,
                draft=args.draft,
                clobber=True,
                release_exists=False,
                target=args.target,
            )[0]
            release_exists = _run_create_with_recovery(
                gh=gh,
                tag=tag,
                repo=repo,
                create_command=create_command,
            )
        if release_exists:
            commands = build_commands(
                gh=gh,
                tag=tag,
                repo=repo,
                title=title,
                notes_file=str(notes_path),
                files=file_args,
                draft=args.draft,
                clobber=True,
                release_exists=True,
                target=args.target,
            )
            for command in commands:
                _run_gh(command)
        view = _run_gh(
            [
                gh,
                "release",
                "view",
                tag,
                "--repo",
                repo,
                "--json",
                "url,isDraft,isPrerelease,publishedAt,tagName,assets",
            ]
        )
        view_data = _parse_release_view(view.stdout)
        remote_names = _validate_remote_assets(
            view_data,
            [path.name for path in files],
        )
        log(f"Release URL：{str(view_data.get('url') or '').strip()}")
        log("Release 资产：" + ", ".join(remote_names))
        log("发布完成")
        return 0
    except (PublishError, OSError) as exc:
        raise SystemExit(str(exc)) from exc
    finally:
        try:
            notes_path.unlink(missing_ok=True)
        except OSError:
            pass


if __name__ == "__main__":
    raise SystemExit(main())
