from __future__ import annotations

import base64
import hashlib
import json
import os
import re
import sys
import tempfile
import threading
import time
import urllib.parse
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable, Mapping

import requests
from cryptography.exceptions import InvalidSignature
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PublicKey

from app.paths import app_data_dir
from app.version import __version__

# 公钥可公开入库；对应私钥只允许保存在本机 .secrets/ 或发布环境 Secret 中。
UPDATE_PUBLIC_KEY_HEX = "f1e4fb81f1dac545664c8610e9823b150cfef58fc15d43f5de603e2f36cc6dc5"

DEFAULT_REPO_OWNER = "LXH-coding"
DEFAULT_REPO_NAME = "word-format-assistant"
DEFAULT_API_BASE = "https://api.github.com"
CHECK_INTERVAL_SECONDS = 6 * 60 * 60
AUTO_CHECK_DELAY_SECONDS = 5.0
AUTO_CHECK_INTERVAL_SECONDS = 20 * 60
MAX_UPDATE_BYTES = 600 * 1024 * 1024
MAX_FEED_BYTES = 2 * 1024 * 1024
USER_AGENT = f"word-format-assistant/{__version__}"

_VERSION_RE = re.compile(r"^[vV]?(\d+)\.(\d+)\.(\d+)$")
_ASSET_NAME_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,127}$")
_SUM_LINE_RE = re.compile(r"^([0-9a-fA-F]{64})  ([ -~]+)$")
_LOG_LOCK = threading.Lock()


class UpdateError(RuntimeError):
    """更新流程中可向用户展示的错误。"""


@dataclass(frozen=True)
class UpdateConfig:
    repo_owner: str = DEFAULT_REPO_OWNER
    repo_name: str = DEFAULT_REPO_NAME
    token: str = ""
    feed: str = ""
    api_base: str = DEFAULT_API_BASE


@dataclass(frozen=True)
class PendingRelease:
    version: str
    notes: str
    published_at: str
    filename: str
    sha256: str
    size: int
    asset_url: str
    sums: str
    sig: str


@dataclass(frozen=True)
class FeedSource:
    kind: str
    root: str
    release: dict[str, Any] | None = None


def mask_token(text: Any, token: str) -> str:
    """遮蔽原始 token、URL 编码形式以及常见认证头/查询参数形式。"""
    result = "" if text is None else str(text)
    if token:
        encoded = urllib.parse.quote(token, safe="")
        encoded_plus = urllib.parse.quote_plus(token)
        variants = {token, encoded, encoded_plus}
        for value in (encoded, encoded_plus):
            variants.add(re.sub(r"%[0-9A-F]{2}", lambda match: match.group(0).lower(), value))
        for variant in sorted((v for v in variants if v), key=len, reverse=True):
            result = result.replace(variant, "***")
    result = re.sub(r"(?i)(Bearer\s+)[^\s\"']+", r"\1***", result)
    result = re.sub(r"(?i)(Authorization\s*[:=]\s*)[^\r\n]+", r"\1***", result)
    result = re.sub(r"(?i)([?&]token=)[^&\s]+", r"\1***", result)
    return result


def update_log_path() -> Path:
    return app_data_dir() / "logs" / "update.log"


def log_update(message: str, token: str = "") -> None:
    clean = mask_token(message, token).replace("\r", " ").replace("\n", " ")
    line = f"[{datetime.now(timezone.utc).isoformat(timespec='seconds')}] {clean}\n"
    try:
        path = update_log_path()
        path.parent.mkdir(parents=True, exist_ok=True)
        with _LOG_LOCK, path.open("a", encoding="utf-8", newline="\n") as handle:
            handle.write(line)
    except OSError:
        # 日志失败不能中断更新流程，也不应把异常内容（可能含敏感信息）输出到界面。
        pass


def update_defaults_path() -> Path:
    if getattr(sys, "frozen", False) and hasattr(sys, "_MEIPASS"):
        return Path(sys._MEIPASS) / "app" / "update" / "update_defaults.json"
    return Path(__file__).resolve().with_name("update_defaults.json")


def load_update_config(
    *,
    env: Mapping[str, str] | None = None,
    defaults_path: Path | str | None = None,
) -> UpdateConfig:
    values: dict[str, Any] = {
        "repo_owner": DEFAULT_REPO_OWNER,
        "repo_name": DEFAULT_REPO_NAME,
        "token": "",
        "feed": "",
        "api_base": DEFAULT_API_BASE,
    }
    path = Path(defaults_path) if defaults_path is not None else update_defaults_path()
    try:
        if path.is_file():
            loaded = json.loads(path.read_text(encoding="utf-8-sig"))
            if isinstance(loaded, dict):
                for key in ("repo_owner", "repo_name", "token", "api_base"):
                    value = loaded.get(key)
                    if isinstance(value, str):
                        values[key] = value.strip()
                feed_value = loaded.get("feed", loaded.get("feed_url"))
                if isinstance(feed_value, str):
                    values["feed"] = feed_value.strip()
    except (OSError, ValueError, TypeError):
        # 配置缺失或损坏时仍可按默认仓库/公开访问或离线 feed 运行。
        pass

    token = str(values.get("token") or "").strip()
    if token.startswith("<") and token.endswith(">"):
        token = ""
    values["token"] = token

    source_env = os.environ if env is None else env
    repo_override = source_env.get("WORDAPP_UPDATE_REPO")
    if repo_override is not None and repo_override.strip():
        parts = repo_override.strip().split("/")
        if len(parts) != 2 or not parts[0].strip() or not parts[1].strip():
            raise UpdateError("WORDAPP_UPDATE_REPO 格式应为 owner/name")
        values["repo_owner"] = parts[0].strip()
        values["repo_name"] = parts[1].strip()
    if "WORDAPP_UPDATE_TOKEN" in source_env:
        values["token"] = str(source_env.get("WORDAPP_UPDATE_TOKEN") or "").strip()
    if "WORDAPP_UPDATE_FEED" in source_env:
        values["feed"] = str(source_env.get("WORDAPP_UPDATE_FEED") or "").strip()
    if "WORDAPP_UPDATE_API_BASE" in source_env:
        api_base = str(source_env.get("WORDAPP_UPDATE_API_BASE") or "").strip()
        if api_base:
            values["api_base"] = api_base

    values["api_base"] = str(values.get("api_base") or DEFAULT_API_BASE).rstrip("/")
    return UpdateConfig(
        repo_owner=str(values.get("repo_owner") or "").strip(),
        repo_name=str(values.get("repo_name") or "").strip(),
        token=str(values.get("token") or "").strip(),
        feed=str(values.get("feed") or "").strip(),
        api_base=str(values.get("api_base") or DEFAULT_API_BASE).rstrip("/"),
    )


def parse_version(value: str) -> tuple[int, int, int]:
    match = _VERSION_RE.fullmatch(str(value or "").strip())
    if not match:
        raise UpdateError(f"版本号格式无效：{value!r}（应为 major.minor.patch）")
    return int(match.group(1)), int(match.group(2)), int(match.group(3))


def normalize_version(value: str) -> str:
    raw = str(value or "").strip()
    if raw[:1] in ("v", "V"):
        raw = raw[1:]
    parse_version(raw)
    return raw


def is_newer_version(latest: str, current: str) -> bool:
    return parse_version(normalize_version(latest)) > parse_version(normalize_version(current))


def is_safe_ascii_asset_name(name: str) -> bool:
    return (
        isinstance(name, str)
        and bool(_ASSET_NAME_RE.fullmatch(name))
        and name not in (".", "..")
        and not name.lower().endswith(".part")
    )


def parse_sums(sums: str) -> dict[str, str]:
    if not isinstance(sums, str) or not sums.strip():
        raise UpdateError("签名清单为空，已拒绝更新")
    parsed: dict[str, str] = {}
    for raw_line in sums.splitlines():
        if not raw_line:
            continue
        match = _SUM_LINE_RE.fullmatch(raw_line)
        if not match:
            raise UpdateError("签名清单格式无效，已拒绝更新")
        digest = match.group(1).lower()
        filename = match.group(2)
        if not is_safe_ascii_asset_name(filename):
            raise UpdateError(f"签名清单包含非法或非 ASCII 文件名：{filename!r}")
        if filename in parsed:
            raise UpdateError(f"签名清单包含重复文件：{filename}")
        parsed[filename] = digest
    if not parsed:
        raise UpdateError("签名清单中没有有效 SHA-256 条目，已拒绝更新")
    return parsed


def verify_release_signature(pubkey_hex: str, version: str, sums: str, sig_b64: str) -> None:
    try:
        key_bytes = bytes.fromhex(str(pubkey_hex or "").strip())
    except ValueError as exc:
        raise UpdateError("内置更新公钥格式错误") from exc
    if len(key_bytes) != 32:
        raise UpdateError("内置更新公钥长度错误")
    try:
        sig_bytes = base64.b64decode(str(sig_b64 or "").strip(), validate=True)
    except Exception as exc:
        raise UpdateError("更新清单签名不是有效 Base64") from exc
    if len(sig_bytes) != 64:
        raise UpdateError("更新清单签名长度错误")
    public_key = Ed25519PublicKey.from_public_bytes(key_bytes)
    message = f"app release {normalize_version(version)}\n{sums}".encode("utf-8")
    try:
        public_key.verify(sig_bytes, message)
    except InvalidSignature as exc:
        raise UpdateError("更新清单签名校验失败（内容被篡改或签名不匹配），已拒绝更新") from exc


def validate_feed_payload(
    feed: Any,
    current_version: str,
    pubkey_hex: str,
) -> PendingRelease | None:
    """按严格顺序校验：版本比较 → 验签 → 清单/资产匹配。"""
    if not isinstance(feed, dict):
        raise UpdateError("更新清单不是 JSON 对象")
    raw_version = feed.get("version")
    if not isinstance(raw_version, str) or not raw_version.strip():
        raise UpdateError("更新清单缺少 version")
    version = normalize_version(raw_version)

    # ① 先比较版本；相等或更旧直接视为已是最新，拒绝降级。
    if parse_version(version) <= parse_version(normalize_version(current_version)):
        return None

    # ② 再验证 Ed25519 签名。
    signed = feed.get("signed")
    if not isinstance(signed, dict):
        raise UpdateError("更新清单缺少 signed 签名块，已拒绝更新")
    sums_text = signed.get("sums")
    sig = signed.get("sig")
    if not isinstance(sums_text, str) or not sums_text.strip():
        raise UpdateError("更新清单缺少签名校验清单，已拒绝更新")
    if not isinstance(sig, str) or not sig.strip():
        raise UpdateError("更新清单缺少签名，已拒绝更新")
    verify_release_signature(pubkey_hex, version, sums_text, sig)
    sums = parse_sums(sums_text)

    # ③ 下载资产必须在签名清单和 assets 内，且哈希/大小一致。
    assets = feed.get("assets")
    if not isinstance(assets, dict) or not assets:
        raise UpdateError("更新清单缺少 assets，已拒绝更新")
    exe_names: list[str] = []
    for name, metadata in assets.items():
        if not isinstance(name, str) or not is_safe_ascii_asset_name(name):
            raise UpdateError(f"更新清单包含非法或非 ASCII 资产名：{name!r}")
        if not isinstance(metadata, dict):
            raise UpdateError(f"资产 {name} 的元数据格式无效")
        if name.lower().endswith(".exe"):
            exe_names.append(name)
    if len(exe_names) != 1:
        raise UpdateError("更新清单必须且只能包含一个 .exe 安装包资产")
    filename = exe_names[0]
    if filename not in sums:
        raise UpdateError("签名清单未覆盖更新文件，已拒绝更新")
    metadata = assets[filename]
    declared_sha = str(metadata.get("sha256") or "").strip().lower()
    if not re.fullmatch(r"[0-9a-f]{64}", declared_sha):
        raise UpdateError("资产 SHA-256 格式无效，已拒绝更新")
    if declared_sha != sums[filename]:
        raise UpdateError("资产 SHA-256 与签名清单不一致（疑似被篡改），已拒绝更新")
    declared_size = metadata.get("size")
    if isinstance(declared_size, bool) or not isinstance(declared_size, int) or declared_size <= 0:
        raise UpdateError("资产大小格式无效，已拒绝更新")
    if declared_size > MAX_UPDATE_BYTES:
        raise UpdateError(f"资产大小异常（{declared_size} 字节），已拒绝更新")
    asset_url = metadata.get("url")
    if not isinstance(asset_url, str) or not asset_url.strip():
        raise UpdateError("资产缺少下载地址，已拒绝更新")

    notes = feed.get("notes")
    published_at = feed.get("published_at")
    return PendingRelease(
        version=version,
        notes=notes if isinstance(notes, str) else "",
        published_at=published_at if isinstance(published_at, str) else "",
        filename=filename,
        sha256=declared_sha,
        size=declared_size,
        asset_url=asset_url.strip(),
        sums=sums_text,
        sig=sig.strip(),
    )


def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _origin(url: str) -> tuple[str, str, int]:
    parsed = urllib.parse.urlsplit(url)
    scheme = parsed.scheme.lower()
    port = parsed.port or (443 if scheme == "https" else 80)
    return scheme, (parsed.hostname or "").lower(), port


def _open_http(
    url: str,
    *,
    headers: Mapping[str, str],
    timeout: float | tuple[float, float],
    stream: bool = False,
    max_redirects: int = 5,
) -> tuple[requests.Response, requests.Session]:
    current = url
    request_headers = {
        "User-Agent": USER_AGENT,
        "Accept-Encoding": "identity",
        **dict(headers),
    }
    session = requests.Session()
    try:
        for _ in range(max_redirects + 1):
            scheme = urllib.parse.urlsplit(current).scheme.lower()
            if scheme not in ("http", "https"):
                raise UpdateError(f"不支持的更新地址协议：{scheme or '空'}")
            response = session.get(
                current,
                headers=request_headers,
                timeout=timeout,
                stream=stream,
                allow_redirects=False,
            )
            if response.status_code in (301, 302, 303, 307, 308):
                location = response.headers.get("Location")
                response.close()
                if not location:
                    raise UpdateError("更新源重定向缺少 Location")
                next_url = urllib.parse.urljoin(current, location)
                # GitHub 资产 API 会跨域 302 到签名对象存储；跨域时绝不转发 Authorization。
                if _origin(next_url) != _origin(current):
                    request_headers.pop("Authorization", None)
                    request_headers.pop("Cookie", None)
                current = next_url
                continue
            return response, session
        raise UpdateError("更新源重定向次数过多")
    except requests.RequestException as exc:
        session.close()
        raise UpdateError(f"无法连接更新源：{exc}") from exc
    except Exception:
        session.close()
        raise


def _http_error(response: requests.Response, context: str, token: str) -> UpdateError:
    status = response.status_code
    try:
        body = " ".join(response.text.split())[:240]
    except Exception:
        body = ""
    detail = mask_token(body, token)
    if context == "github":
        if status == 404:
            return UpdateError(
                "检查更新失败：未找到 Release（仓库可能尚无 Release，或仓库不可访问/需要认证）"
            )
        if status in (401, 403):
            return UpdateError(
                f"检查更新失败：访问更新源被拒绝（HTTP {status}，公开仓库无需 Token；若配置了私有仓库 Token 请检查权限）"
            )
        if status == 429:
            return UpdateError("检查更新失败：GitHub API 请求过于频繁，请稍后重试")
    if context == "feed" and status == 404:
        return UpdateError("检查更新失败：更新源缺少 latest.json 或资产文件（HTTP 404）")
    suffix = f"（{detail}）" if detail else ""
    return UpdateError(f"检查更新失败：更新源返回 HTTP {status}{suffix}")


def _http_get_bytes(
    url: str,
    *,
    headers: Mapping[str, str],
    token: str,
    context: str,
    limit: int,
    timeout: float,
) -> bytes:
    response, session = _open_http(url, headers=headers, timeout=timeout, stream=False)
    try:
        if not (200 <= response.status_code < 300):
            raise _http_error(response, context, token)
        content_length = response.headers.get("Content-Length")
        if content_length and content_length.isdigit() and int(content_length) > limit:
            raise UpdateError("更新源响应内容超过大小上限")
        chunks: list[bytes] = []
        total = 0
        for chunk in response.iter_content(chunk_size=64 * 1024):
            if not chunk:
                continue
            total += len(chunk)
            if total > limit:
                raise UpdateError("更新源响应内容超过大小上限")
            chunks.append(chunk)
        return b"".join(chunks)
    except requests.RequestException as exc:
        raise UpdateError(mask_token(f"读取更新源响应失败：{exc}", token)) from exc
    finally:
        response.close()
        session.close()


def _parse_json(raw: bytes, label: str) -> Any:
    try:
        return json.loads(raw.decode("utf-8-sig"))
    except (UnicodeDecodeError, ValueError) as exc:
        raise UpdateError(f"{label} 不是有效 JSON：{exc}") from exc


def _http_download_to_part(
    url: str,
    *,
    headers: Mapping[str, str],
    token: str,
    context: str,
    part_path: Path,
    expected_size: int,
    expected_sha256: str,
) -> tuple[str, int]:
    response, session = _open_http(
        url,
        headers=headers,
        timeout=(15.0, 120.0),
        stream=True,
    )
    try:
        if not (200 <= response.status_code < 300):
            raise _http_error(response, context, token)
        content_length = response.headers.get("Content-Length")
        if content_length and content_length.isdigit():
            length_value = int(content_length)
            if length_value > MAX_UPDATE_BYTES:
                raise UpdateError("更新文件大小异常，已拒绝下载")
            if length_value != expected_size:
                raise UpdateError(
                    f"下载文件大小与清单不一致（期望 {expected_size}，实际 {length_value}）"
                )
        part_path.parent.mkdir(parents=True, exist_ok=True)
        part_path.unlink(missing_ok=True)
        digest = hashlib.sha256()
        total = 0
        with part_path.open("wb") as handle:
            for chunk in response.iter_content(chunk_size=256 * 1024):
                if not chunk:
                    continue
                total += len(chunk)
                if total > MAX_UPDATE_BYTES or total > expected_size:
                    raise UpdateError("下载文件大小超过清单声明，已终止下载")
                digest.update(chunk)
                handle.write(chunk)
        if total != expected_size:
            raise UpdateError(f"下载文件大小与清单不一致（期望 {expected_size}，实际 {total}）")
        actual = digest.hexdigest()
        if actual.lower() != expected_sha256.lower():
            raise UpdateError("下载文件 SHA-256 与签名清单不一致，已删除并拒绝安装")
        return actual, total
    except requests.RequestException as exc:
        try:
            part_path.unlink(missing_ok=True)
        except OSError:
            pass
        raise UpdateError(mask_token(f"下载更新文件失败：{exc}", token)) from exc
    except OSError as exc:
        try:
            part_path.unlink(missing_ok=True)
        except OSError:
            pass
        raise UpdateError(mask_token(f"写入临时更新文件失败：{exc}", token)) from exc
    except Exception:
        try:
            part_path.unlink(missing_ok=True)
        except OSError:
            pass
        raise
    finally:
        response.close()
        session.close()


def _copy_local_to_part(
    source_path: Path,
    part_path: Path,
    expected_size: int,
    expected_sha256: str,
) -> tuple[str, int]:
    if not source_path.is_file():
        raise UpdateError(f"离线更新源缺少资产文件：{source_path.name}")
    actual_size = source_path.stat().st_size
    if actual_size != expected_size:
        raise UpdateError(
            f"本地更新文件大小与清单不一致（期望 {expected_size}，实际 {actual_size}）"
        )
    part_path.parent.mkdir(parents=True, exist_ok=True)
    part_path.unlink(missing_ok=True)
    digest = hashlib.sha256()
    total = 0
    try:
        with source_path.open("rb") as source, part_path.open("wb") as target:
            for chunk in iter(lambda: source.read(256 * 1024), b""):
                total += len(chunk)
                digest.update(chunk)
                target.write(chunk)
        if total != expected_size:
            raise UpdateError("本地更新文件读取大小与清单不一致")
        actual = digest.hexdigest()
        if actual.lower() != expected_sha256.lower():
            raise UpdateError("下载文件 SHA-256 与签名清单不一致，已删除并拒绝安装")
        return actual, total
    except Exception:
        try:
            part_path.unlink(missing_ok=True)
        except OSError:
            pass
        raise


def _file_matches(path: Path, expected_size: int, expected_sha256: str) -> bool:
    try:
        return (
            path.is_file()
            and path.stat().st_size == expected_size
            and sha256_file(path).lower() == expected_sha256.lower()
        )
    except OSError:
        return False


def _fetch_feed_payload(cfg: UpdateConfig) -> tuple[dict[str, Any], FeedSource]:
    if cfg.feed:
        feed_value = cfg.feed.strip()
        parsed = urllib.parse.urlsplit(feed_value)
        if parsed.scheme.lower() in ("http", "https"):
            if parsed.path.lower().endswith("latest.json"):
                latest_url = feed_value
            else:
                latest_url = urllib.parse.urljoin(feed_value.rstrip("/") + "/", "latest.json")
            root_url = urllib.parse.urljoin(latest_url, "./")
            raw = _http_get_bytes(
                latest_url,
                headers={"Accept": "application/json"},
                token="",
                context="feed",
                limit=MAX_FEED_BYTES,
                timeout=20.0,
            )
            payload = _parse_json(raw, "更新清单 latest.json")
            if not isinstance(payload, dict):
                raise UpdateError("更新清单 latest.json 不是 JSON 对象")
            return payload, FeedSource(kind="http", root=root_url)

        feed_path = Path(feed_value).expanduser()
        if feed_path.is_file():
            latest_path = feed_path
            root_path = feed_path.parent
        else:
            root_path = feed_path
            latest_path = feed_path / "latest.json"
        if not latest_path.is_file():
            raise UpdateError(f"检查更新失败：离线更新源缺少 latest.json（{latest_path}）")
        try:
            if latest_path.stat().st_size > MAX_FEED_BYTES:
                raise UpdateError("更新清单 latest.json 超过大小上限")
            payload = _parse_json(latest_path.read_bytes(), "更新清单 latest.json")
        except OSError as exc:
            raise UpdateError(f"读取离线更新清单失败：{exc}") from exc
        if not isinstance(payload, dict):
            raise UpdateError("更新清单 latest.json 不是 JSON 对象")
        return payload, FeedSource(kind="local", root=str(root_path.resolve()))

    if not cfg.repo_owner or not cfg.repo_name:
        raise UpdateError(
            "未配置更新仓库（请在 app/update/update_defaults.json 填写 repo_owner / repo_name）"
        )
    owner = urllib.parse.quote(cfg.repo_owner, safe="")
    repo = urllib.parse.quote(cfg.repo_name, safe="")
    if not cfg.token and cfg.api_base.rstrip("/") == DEFAULT_API_BASE:
        latest_url = f"https://github.com/{owner}/{repo}/releases/latest/download/latest.json"
        raw = _http_get_bytes(
            latest_url,
            headers={"Accept": "application/json"},
            token="",
            context="feed",
            limit=MAX_FEED_BYTES,
            timeout=20.0,
        )
        payload = _parse_json(raw, "更新清单 latest.json")
        if not isinstance(payload, dict):
            raise UpdateError("更新清单 latest.json 不是 JSON 对象")
        raw_version = payload.get("version")
        if not isinstance(raw_version, str) or not raw_version.strip():
            raise UpdateError("更新清单缺少 version")
        version = normalize_version(raw_version)
        return payload, FeedSource(
            kind="http",
            root=f"https://github.com/{owner}/{repo}/releases/download/v{version}/",
        )
    release_url = f"{cfg.api_base}/repos/{owner}/{repo}/releases/latest"
    headers = {
        "Accept": "application/vnd.github+json",
        "X-GitHub-Api-Version": "2022-11-28",
    }
    if cfg.token:
        headers["Authorization"] = f"Bearer {cfg.token}"
    raw_release = _http_get_bytes(
        release_url,
        headers=headers,
        token=cfg.token,
        context="github",
        limit=MAX_FEED_BYTES,
        timeout=25.0,
    )
    release = _parse_json(raw_release, "GitHub Release 响应")
    if not isinstance(release, dict):
        raise UpdateError("GitHub Release 响应不是 JSON 对象")
    assets = release.get("assets")
    if not isinstance(assets, list):
        raise UpdateError("GitHub Release 响应缺少 assets 列表")
    latest_asset = next(
        (
            item
            for item in assets
            if isinstance(item, dict) and item.get("name") == "latest.json"
        ),
        None,
    )
    if latest_asset is None:
        raise UpdateError("发布缺少 latest.json 签名清单，已拒绝更新")
    latest_url = latest_asset.get("url")
    if not isinstance(latest_url, str) or not latest_url.strip():
        raise UpdateError("发布缺少 latest.json 下载地址，已拒绝更新")
    asset_headers = {
        "Accept": "application/octet-stream",
        "X-GitHub-Api-Version": "2022-11-28",
    }
    if cfg.token:
        asset_headers["Authorization"] = f"Bearer {cfg.token}"
    raw_feed = _http_get_bytes(
        latest_url.strip(),
        headers=asset_headers,
        token=cfg.token,
        context="github",
        limit=MAX_FEED_BYTES,
        timeout=25.0,
    )
    payload = _parse_json(raw_feed, "更新清单 latest.json")
    if not isinstance(payload, dict):
        raise UpdateError("更新清单 latest.json 不是 JSON 对象")
    return payload, FeedSource(kind="github", root="", release=release)


def _resolve_github_asset(source: FeedSource, pending: PendingRelease) -> str:
    release = source.release or {}
    tag = release.get("tag_name")
    if isinstance(tag, str) and tag.strip():
        release_version = normalize_version(tag)
        if release_version != pending.version:
            raise UpdateError(
                f"发布版本 {release_version} 与签名清单版本 {pending.version} 不一致，已拒绝更新"
            )
    assets = release.get("assets")
    if not isinstance(assets, list):
        raise UpdateError("GitHub Release 响应缺少 assets 列表")
    asset = next(
        (
            item
            for item in assets
            if isinstance(item, dict) and item.get("name") == pending.filename
        ),
        None,
    )
    if asset is None:
        raise UpdateError(f"发布中未找到更新资产 {pending.filename}，已拒绝更新")
    remote_size = asset.get("size")
    if isinstance(remote_size, int) and not isinstance(remote_size, bool) and remote_size != pending.size:
        raise UpdateError("发布资产大小与签名清单不一致，已拒绝更新")
    url = asset.get("url")
    if not isinstance(url, str) or not url.strip():
        raise UpdateError("发布资产缺少下载地址，已拒绝更新")
    return url.strip()


class UpdateService:
    """线程安全的更新状态机；默认单例由 get_update_service() 提供。"""

    def __init__(
        self,
        *,
        current_version: str = __version__,
        public_key_hex: str | None = None,
        config_loader: Callable[[], UpdateConfig] | None = None,
        temp_base: Path | None = None,
        state_file: Path | None = None,
        logger: Callable[[str], None] | None = None,
        clock: Callable[[], float] = time.time,
        sleep_fn: Callable[[float], None] = time.sleep,
        auto_check_enabled: bool = True,
        scheduler_interval: float = AUTO_CHECK_INTERVAL_SECONDS,
    ) -> None:
        self.current_version = normalize_version(current_version)
        self._public_key_hex = public_key_hex
        self._config_loader = config_loader or load_update_config
        self.temp_base = Path(temp_base) if temp_base is not None else None
        self.state_file = Path(state_file) if state_file is not None else app_data_dir() / "update_state.json"
        self._logger = logger or log_update
        self._clock = clock
        self._sleep = sleep_fn
        self._custom_sleep = sleep_fn is not time.sleep
        self._scheduler_interval = max(0.0, float(scheduler_interval))
        self._state_lock = threading.RLock()
        self._work_lock = threading.Lock()
        self._scheduler_lock = threading.Lock()
        self._scheduler_cond = threading.Condition(self._scheduler_lock)
        self._scheduler_started = False
        self._scheduler_thread: threading.Thread | None = None
        self._scheduler_stop_event: threading.Event | None = None
        self._scheduler_resume = False
        with self._scheduler_lock:
            self._auto_check_enabled = bool(auto_check_enabled)
        self._last_checked = self._load_last_checked()
        self._dismissed_version: str | None = None
        self._pending_on_exit = False
        self._state: dict[str, Any] = {
            "status": "idle",
            "current_version": self.current_version,
            "version": "",
            "notes": "",
            "published_at": "",
            "path": "",
            "filename": "",
            "size": 0,
            "sha256": "",
            "error": "",
            "message": "",
            "last_checked": int(self._last_checked),
        }

    def _load_last_checked(self) -> float:
        try:
            if self.state_file.is_file():
                data = json.loads(self.state_file.read_text(encoding="utf-8"))
                if isinstance(data, dict):
                    value = data.get("last_checked")
                    if isinstance(value, (int, float)) and not isinstance(value, bool):
                        return float(value)
        except (OSError, ValueError, TypeError):
            pass
        return 0.0

    def _persist_last_checked(self) -> None:
        try:
            self.state_file.parent.mkdir(parents=True, exist_ok=True)
            temp_path = self.state_file.with_name(self.state_file.name + ".tmp")
            temp_path.write_text(
                json.dumps({"last_checked": int(self._last_checked)}, ensure_ascii=False),
                encoding="utf-8",
            )
            os.replace(temp_path, self.state_file)
        except OSError as exc:
            self._log(f"保存更新检查时间失败：{exc}")

    def _log(self, message: str, token: str = "") -> None:
        self._logger(mask_token(message, token))

    def _snapshot_locked(self) -> dict[str, Any]:
        data = dict(self._state)
        data["current_version"] = self.current_version
        data["last_checked"] = int(self._last_checked)
        data["frozen"] = bool(getattr(sys, "frozen", False))
        data["dismissed"] = bool(
            self._dismissed_version
            and self._dismissed_version == data.get("version")
        )
        path_value = str(data.get("path") or "")
        data["can_install"] = bool(
            data.get("status") == "ready" and path_value and Path(path_value).is_file()
        )
        data["pending_on_exit"] = self._pending_on_exit
        return data

    def snapshot(self) -> dict[str, Any]:
        with self._state_lock:
            return self._snapshot_locked()

    def _is_auto_check_enabled(self) -> bool:
        with self._scheduler_lock:
            return self._auto_check_enabled

    def set_auto_check_enabled(self, enabled: bool) -> None:
        value = bool(enabled)
        with self._scheduler_cond:
            was_enabled = self._auto_check_enabled
            self._auto_check_enabled = value
            if value:
                if self._scheduler_started and (
                    not was_enabled
                    or self._scheduler_thread is None
                    or not self._scheduler_thread.is_alive()
                ):
                    if self._scheduler_thread is not None and self._scheduler_thread.is_alive():
                        # 恢复已有调度器：立即尝试一次（仍受 6 小时节流约束）。
                        self._scheduler_resume = True
                        self._scheduler_cond.notify_all()
                    else:
                        self._scheduler_resume = False
                        self._spawn_scheduler_locked(0.0)
            else:
                # 关闭开关即取消当前等待与待执行检查；不阻塞 UI 线程。
                self._scheduler_resume = False
                self._scheduler_cond.notify_all()
        self._log(f"启动自动检查更新已{'开启' if value else '关闭'}")

    def _spawn_scheduler_locked(self, delay: float) -> None:
        stop_event = threading.Event()
        thread = threading.Thread(
            target=self._background_check_runner,
            args=(stop_event, max(0.0, float(delay))),
            name="update-check",
            daemon=True,
        )
        self._scheduler_stop_event = stop_event
        self._scheduler_thread = thread
        thread.start()

    def _clear_scheduler_thread_locked(self, stop_event: threading.Event) -> None:
        if self._scheduler_stop_event is stop_event:
            self._scheduler_stop_event = None
            self._scheduler_thread = None

    def _scheduler_wait(self, stop_event: threading.Event, seconds: float) -> bool:
        """等待下一个 tick；返回 True 表示被停止、关闭或立即恢复唤醒。"""
        if seconds <= 0.0:
            with self._scheduler_lock:
                return stop_event.is_set() or not self._auto_check_enabled or self._scheduler_resume
        if self._custom_sleep:
            self._sleep(seconds)
            with self._scheduler_lock:
                return stop_event.is_set() or not self._auto_check_enabled or self._scheduler_resume
        deadline = time.monotonic() + seconds
        with self._scheduler_cond:
            while True:
                if stop_event.is_set() or not self._auto_check_enabled or self._scheduler_resume:
                    return True
                remaining = deadline - time.monotonic()
                if remaining <= 0.0:
                    return False
                self._scheduler_cond.wait(remaining)

    def _background_check_runner(self, stop_event: threading.Event, initial_delay: float) -> None:
        delay = max(0.0, float(initial_delay))
        try:
            while True:
                with self._scheduler_cond:
                    if stop_event.is_set() or not self._auto_check_enabled:
                        self._clear_scheduler_thread_locked(stop_event)
                        return
                    if self._scheduler_resume:
                        self._scheduler_resume = False
                        delay = 0.0
                if delay > 0.0 and self._scheduler_wait(stop_event, delay):
                    delay = 0.0
                    continue
                with self._scheduler_cond:
                    if stop_event.is_set() or not self._auto_check_enabled:
                        continue
                    if self._scheduler_resume:
                        self._scheduler_resume = False
                        delay = 0.0
                        continue
                try:
                    self.check(force=False)
                except Exception as exc:
                    self._log(f"后台更新线程异常：{exc}")
                delay = self._scheduler_interval
        except Exception as exc:
            self._log(f"后台更新线程异常：{exc}")
        finally:
            with self._scheduler_cond:
                self._clear_scheduler_thread_locked(stop_event)

    def stop_background_check(self) -> None:
        """停止后台周期调度（非阻塞）；用于应用关闭退出。"""
        with self._scheduler_cond:
            self._scheduler_started = False
            self._scheduler_resume = False
            if self._scheduler_stop_event is not None:
                self._scheduler_stop_event.set()
            self._scheduler_cond.notify_all()

    def _update_state(self, **fields: Any) -> None:
        with self._state_lock:
            self._state.update(fields)

    def _restore_state(self, previous: dict[str, Any]) -> None:
        with self._state_lock:
            for key in (
                "status",
                "version",
                "notes",
                "published_at",
                "path",
                "filename",
                "size",
                "sha256",
                "error",
                "message",
            ):
                self._state[key] = previous.get(key, "")

    def _public_key(self) -> str:
        return self._public_key_hex if self._public_key_hex is not None else UPDATE_PUBLIC_KEY_HEX

    def _download_pending(
        self,
        cfg: UpdateConfig,
        source: FeedSource,
        pending: PendingRelease,
    ) -> Path:
        base = self.temp_base or (Path(tempfile.gettempdir()) / "wordfmt-update")
        version_dir = base / pending.version
        final_path = version_dir / pending.filename
        part_path = version_dir / (pending.filename + ".part")
        if _file_matches(final_path, pending.size, pending.sha256):
            try:
                part_path.unlink(missing_ok=True)
            except OSError:
                pass
            return final_path

        version_dir.mkdir(parents=True, exist_ok=True)
        try:
            part_path.unlink(missing_ok=True)
        except OSError as exc:
            raise UpdateError(f"清理旧下载文件失败：{exc}") from exc

        try:
            if source.kind == "local":
                root = Path(source.root).resolve()
                source_path = (root / pending.filename).resolve()
                if source_path.parent != root:
                    raise UpdateError("离线更新源资产路径非法，已拒绝更新")
                _copy_local_to_part(source_path, part_path, pending.size, pending.sha256)
            elif source.kind == "http":
                url = urllib.parse.urljoin(source.root, urllib.parse.quote(pending.filename))
                _http_download_to_part(
                    url,
                    headers={"Accept": "application/octet-stream"},
                    token="",
                    context="feed",
                    part_path=part_path,
                    expected_size=pending.size,
                    expected_sha256=pending.sha256,
                )
            elif source.kind == "github":
                url = _resolve_github_asset(source, pending)
                headers = {
                    "Accept": "application/octet-stream",
                    "X-GitHub-Api-Version": "2022-11-28",
                }
                if cfg.token:
                    headers["Authorization"] = f"Bearer {cfg.token}"
                _http_download_to_part(
                    url,
                    headers=headers,
                    token=cfg.token,
                    context="github",
                    part_path=part_path,
                    expected_size=pending.size,
                    expected_sha256=pending.sha256,
                )
            else:
                raise UpdateError("未知的更新源类型")

            os.replace(part_path, final_path)
        except Exception:
            try:
                part_path.unlink(missing_ok=True)
            except OSError:
                pass
            raise

        if not _file_matches(final_path, pending.size, pending.sha256):
            try:
                final_path.unlink(missing_ok=True)
            except OSError:
                pass
            raise UpdateError("更新文件复核失败：SHA-256 或大小与签名清单不一致，已删除")
        return final_path

    def check(self, force: bool = False) -> dict[str, Any]:
        """执行一次检查并下载；force=False 时受 6 小时节流且失败静默。"""
        now = float(self._clock())
        if not force:
            with self._state_lock:
                if (
                    self._last_checked > 0
                    and now - self._last_checked < CHECK_INTERVAL_SECONDS
                ):
                    return self._snapshot_locked()
        if not self._work_lock.acquire(blocking=False):
            return self.snapshot()

        token = ""
        previous = self.snapshot()
        try:
            if force:
                with self._state_lock:
                    self._dismissed_version = None
            self._update_state(
                status="checking",
                version="",
                notes="",
                published_at="",
                path="",
                filename="",
                size=0,
                sha256="",
                error="",
                message="",
            )
            cfg = self._config_loader()
            token = cfg.token
            payload, source = _fetch_feed_payload(cfg)
            pending = validate_feed_payload(payload, self.current_version, self._public_key())
            if pending is None:
                self._last_checked = now
                self._update_state(
                    status="up_to_date",
                    version="",
                    notes="",
                    published_at="",
                    path="",
                    filename="",
                    size=0,
                    sha256="",
                    error="",
                    message="",
                )
                self._persist_last_checked()
                self._log(f"检查更新完成：当前 v{self.current_version} 已是最新")
                return self.snapshot()

            self._update_state(
                status="downloading",
                version=pending.version,
                notes=pending.notes,
                published_at=pending.published_at,
                path="",
                filename=pending.filename,
                size=pending.size,
                sha256=pending.sha256,
                error="",
                message="",
            )
            self._log(f"发现新版本 v{pending.version}，开始下载 {pending.filename}")
            final_path = self._download_pending(cfg, source, pending)
            self._last_checked = now
            preserve_pending = bool(
                self._pending_on_exit
                and previous.get("status") == "ready"
                and previous.get("version") == pending.version
            )
            if self._pending_on_exit and not preserve_pending:
                try:
                    from app.update.helper import clear_pending_install

                    clear_pending_install()
                except Exception as exc:
                    self._log(f"清理旧的退出时安装登记失败：{exc}")
            with self._state_lock:
                self._dismissed_version = None
                self._pending_on_exit = preserve_pending
                self._state.update(
                    {
                        "status": "ready",
                        "version": pending.version,
                        "notes": pending.notes,
                        "published_at": pending.published_at,
                        "path": str(final_path),
                        "filename": pending.filename,
                        "size": pending.size,
                        "sha256": pending.sha256,
                        "error": "",
                        "message": "",
                    }
                )
            self._persist_last_checked()
            self._log(
                f"新版本 v{pending.version} 已下载并通过 SHA-256 校验：{final_path}"
            )
            return self.snapshot()
        except Exception as exc:
            safe_message = mask_token(str(exc) or exc.__class__.__name__, token)
            self._last_checked = now
            self._persist_last_checked()
            if force:
                self._update_state(
                    status="error",
                    version="",
                    notes="",
                    published_at="",
                    path="",
                    filename="",
                    size=0,
                    sha256="",
                    error=safe_message,
                    message=safe_message,
                )
                self._log(f"手动检查更新失败：{safe_message}", token)
            else:
                self._restore_state(previous)
                self._log(f"后台检查更新失败（已静默跳过）：{safe_message}", token)
            return self.snapshot()
        finally:
            self._work_lock.release()

    def start_background_check(self, delay: float = AUTO_CHECK_DELAY_SECONDS) -> None:
        with self._scheduler_cond:
            self._scheduler_started = True
            if self._scheduler_thread is not None and self._scheduler_thread.is_alive():
                return
            if not self._auto_check_enabled:
                return
            self._scheduler_resume = False
            self._spawn_scheduler_locked(max(0.0, float(delay)))

    def verified_ready_file(self) -> dict[str, Any]:
        state = self.snapshot()
        if state.get("status") != "ready" or not state.get("path"):
            raise UpdateError("尚未下载并校验更新文件，请先检查更新")
        path = Path(str(state["path"]))
        if not path.is_file():
            raise UpdateError("已下载的更新文件不存在，请重新检查更新")
        expected_sha = str(state.get("sha256") or "").lower()
        expected_size = int(state.get("size") or 0)
        try:
            actual_size = path.stat().st_size
            actual_sha = sha256_file(path).lower()
        except OSError as exc:
            raise UpdateError(f"读取更新文件失败：{exc}") from exc
        if actual_size != expected_size or actual_sha != expected_sha:
            try:
                path.unlink(missing_ok=True)
            except OSError:
                pass
            message = "已下载的更新文件校验失败，已删除，请重新检查更新"
            self._update_state(status="error", path="", error=message, message=message)
            raise UpdateError(message)
        return {
            "path": path,
            "sha256": expected_sha,
            "version": str(state.get("version") or ""),
        }

    def install_now(
        self,
        *,
        frozen: bool | None = None,
        current_exe: Path | None = None,
        spawn_fn: Callable[..., Any] | None = None,
    ) -> dict[str, Any]:
        is_frozen = bool(getattr(sys, "frozen", False)) if frozen is None else bool(frozen)
        if not is_frozen:
            raise UpdateError("源码运行模式不支持自替换安装，请使用打包后的 exe")
        info = self.verified_ready_file()
        exe_path = Path(current_exe) if current_exe is not None else Path(sys.executable)
        if spawn_fn is None:
            from app.update.helper import spawn_helper

            spawn_fn = spawn_helper
        spawn_fn(
            info["path"],
            info["sha256"],
            info["version"],
            exe_path.parent,
            exe_path.name,
        )
        try:
            from app.update.helper import clear_pending_install

            clear_pending_install()
        except Exception as exc:
            self._log(f"清理旧的退出时安装登记失败：{exc}")
        with self._state_lock:
            self._pending_on_exit = False
        self._log(f"已启动立即重启安装：v{info['version']}")
        return self.snapshot()

    def install_on_exit(
        self,
        *,
        frozen: bool | None = None,
        current_exe: Path | None = None,
        pending_saver: Callable[..., Any] | None = None,
    ) -> dict[str, Any]:
        is_frozen = bool(getattr(sys, "frozen", False)) if frozen is None else bool(frozen)
        if not is_frozen:
            raise UpdateError("源码运行模式不支持自替换安装，请使用打包后的 exe")
        info = self.verified_ready_file()
        exe_path = Path(current_exe) if current_exe is not None else Path(sys.executable)
        if pending_saver is None:
            from app.update.helper import save_pending_install

            pending_saver = save_pending_install
        pending_saver(
            info["path"],
            info["sha256"],
            info["version"],
            exe_path.parent,
            exe_path.name,
        )
        with self._state_lock:
            self._pending_on_exit = True
        self._log(f"已登记退出时安装：v{info['version']}")
        return self.snapshot()

    def dismiss_current(self) -> dict[str, Any]:
        with self._state_lock:
            version = str(self._state.get("version") or "")
            if version:
                self._dismissed_version = version
            self._pending_on_exit = False
        try:
            from app.update.helper import clear_pending_install

            clear_pending_install()
        except Exception as exc:
            self._log(f"取消退出时安装登记失败：{exc}")
        return self.snapshot()


_service_lock = threading.Lock()
_service: UpdateService | None = None


def get_update_service() -> UpdateService:
    global _service
    with _service_lock:
        if _service is None:
            _service = UpdateService()
        return _service


def set_update_service(service: UpdateService | None) -> None:
    """测试/嵌入场景替换单例；传 None 可重置。"""
    global _service
    with _service_lock:
        _service = service
