"""构建单文件 exe 并生成签名更新清单。

用法（仓库根目录）：
    python scripts/build_release.py --notes "更新说明"
    python scripts/build_release.py --skip-pyinstaller --exe path/to/app.exe
    python scripts/build_release.py --skip-installer

产物（默认 ``release/v<version>/``）：
- word-format-assistant-<version>.exe（ASCII 资产名）
- word-format-assistant-setup-<version>.exe（Inno Setup 每用户安装包，可用 --skip-installer 跳过）
- SHA256SUMS
- latest.json（含 version/notes/published_at/assets/signed，仅收录便携 exe）
"""
from __future__ import annotations

import argparse
import base64
import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
import urllib.parse
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from PIL import Image, ImageDraw, ImageFont

from app.update.client import (
    DEFAULT_REPO_NAME,
    DEFAULT_REPO_OWNER,
    UPDATE_PUBLIC_KEY_HEX,
    UpdateError,
    is_safe_ascii_asset_name,
    normalize_version,
    parse_version,
    parse_sums,
    verify_release_signature,
)
from app.version import __version__

APP_NAME = "word-format-assistant"
ICON_PATH = ROOT / "scripts" / "app.ico"


def log(message: str) -> None:
    text = f"[build_release] {message}"
    try:
        print(text, flush=True)
    except UnicodeEncodeError:
        encoding = getattr(sys.stdout, "encoding", None) or "utf-8"
        print(text.encode(encoding, errors="replace").decode(encoding), flush=True)


def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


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
        raise SystemExit("仓库格式应为 owner/name")
    return f"{parts[0].strip()}/{parts[1].strip()}"


def load_private_key(path: Path | str | None = None) -> Ed25519PrivateKey:
    key_path = (
        Path(path)
        if path
        else Path(os.environ.get("UPDATE_SIGNING_KEY_PATH") or ROOT / ".secrets" / "update_ed25519_private.pem")
    )
    if not key_path.is_file():
        raise SystemExit(
            f"找不到更新签名私钥：{key_path}（私钥必须放在 gitignored 的 .secrets/ 中）"
        )
    try:
        key = serialization.load_pem_private_key(key_path.read_bytes(), password=None)
    except Exception as exc:
        raise SystemExit(f"读取更新签名私钥失败：{exc}") from exc
    if not isinstance(key, Ed25519PrivateKey):
        raise SystemExit("更新签名私钥不是 Ed25519 私钥")
    return key


def public_key_hex(key: Ed25519PrivateKey) -> str:
    return key.public_key().public_bytes(
        serialization.Encoding.Raw,
        serialization.PublicFormat.Raw,
    ).hex()


def embedded_public_key_hex() -> str:
    return UPDATE_PUBLIC_KEY_HEX.strip().lower()


def _load_font(size: int) -> ImageFont.FreeTypeFont | ImageFont.ImageFont:
    candidates = [
        Path(os.environ.get("WINDIR", r"C:\Windows")) / "Fonts" / "msyhbd.ttc",
        Path(os.environ.get("WINDIR", r"C:\Windows")) / "Fonts" / "simhei.ttf",
        Path(os.environ.get("WINDIR", r"C:\Windows")) / "Fonts" / "arialbd.ttf",
    ]
    for candidate in candidates:
        try:
            if candidate.is_file():
                return ImageFont.truetype(str(candidate), size=size)
        except OSError:
            continue
    return ImageFont.load_default()


def ensure_icon(path: Path | str = ICON_PATH) -> Path:
    """确保目标图标存在：优先复用已提交图标，缺失时再回退绘制。"""
    icon_path = Path(path)
    if icon_path.is_file():
        return icon_path
    icon_path.parent.mkdir(parents=True, exist_ok=True)
    if icon_path.resolve() != ICON_PATH.resolve() and ICON_PATH.is_file():
        shutil.copy2(ICON_PATH, icon_path)
        log(f"已复制默认图标：{ICON_PATH} -> {icon_path}")
        return icon_path

    canvas = Image.new("RGBA", (512, 512), (0, 0, 0, 0))
    draw = ImageDraw.Draw(canvas)

    draw.rounded_rectangle((24, 24, 488, 488), radius=104, fill=(29, 78, 216, 255))
    draw.rounded_rectangle((24, 24, 488, 488), radius=104, outline=(30, 58, 138, 255), width=14)
    draw.rounded_rectangle((112, 68, 400, 444), radius=30, fill=(248, 250, 252, 255))
    draw.rounded_rectangle((112, 68, 400, 128), radius=30, fill=(251, 146, 60, 255))
    draw.rectangle((112, 98, 400, 128), fill=(251, 146, 60, 255))

    font = _load_font(226)
    text = "字"
    bbox = draw.textbbox((0, 0), text, font=font)
    text_width = bbox[2] - bbox[0]
    text_height = bbox[3] - bbox[1]
    text_x = (512 - text_width) // 2 - bbox[0]
    text_y = 142 + (260 - text_height) // 2 - bbox[1]
    draw.text((text_x, text_y), text, font=font, fill=(30, 64, 175, 255))

    draw.rounded_rectangle((160, 398, 352, 410), radius=6, fill=(96, 165, 250, 255))
    draw.rounded_rectangle((190, 420, 322, 430), radius=5, fill=(191, 219, 254, 255))

    sizes = [(16, 16), (24, 24), (32, 32), (48, 48), (64, 64), (128, 128), (256, 256)]
    canvas.save(icon_path, format="ICO", sizes=sizes)
    log(f"已生成图标：{icon_path}")
    return icon_path


def run(cmd: list[str], cwd: Path | None = None) -> None:
    log(">> " + subprocess.list2cmdline(cmd))
    subprocess.run(cmd, cwd=str(cwd or ROOT), check=True)


def write_version_info(version: str, target_path: Path) -> Path:
    from PyInstaller.utils.win32.versioninfo import (
        FixedFileInfo,
        StringFileInfo,
        StringStruct,
        StringTable,
        VarFileInfo,
        VarStruct,
        VSVersionInfo,
    )

    normalized = normalize_version(version)
    major, minor, patch = parse_version(normalized)
    version_tuple = (major, minor, patch, 0)
    info = VSVersionInfo(
        ffi=FixedFileInfo(
            filevers=version_tuple,
            prodvers=version_tuple,
            mask=0x3F,
            flags=0x0,
            OS=0x40004,
            fileType=0x1,
            subtype=0x0,
        ),
        kids=[
            StringFileInfo(
                [
                    StringTable(
                        "080404B0",
                        [
                            StringStruct("CompanyName", "LXH"),
                            StringStruct("FileDescription", "Word 排版助手"),
                            StringStruct("FileVersion", normalized),
                            StringStruct("InternalName", "word-format-assistant"),
                            StringStruct("LegalCopyright", "Copyright (C) LXH"),
                            StringStruct("OriginalFilename", "word-format-assistant.exe"),
                            StringStruct("ProductName", "Word 排版助手"),
                            StringStruct("ProductVersion", normalized),
                        ],
                    )
                ]
            ),
            VarFileInfo([VarStruct("Translation", [2052, 1200])]),
        ],
    )
    target_path = Path(target_path)
    target_path.parent.mkdir(parents=True, exist_ok=True)
    target_path.write_text(str(info), encoding="utf-8")
    return target_path


def build_frontend(force: bool = False) -> None:
    ui_dir = ROOT / "app" / "ui"
    dist_index = ui_dir / "dist" / "index.html"
    if dist_index.is_file() and not force:
        log("复用已有前端构建产物 app/ui/dist/index.html")
        return
    if not (ui_dir / "node_modules").is_dir():
        raise SystemExit(
            "缺少 app/ui/node_modules，请先执行：cd app/ui; npm.cmd install --no-audit --no-fund"
        )
    npm = "npm.cmd" if os.name == "nt" else "npm"
    run([npm, "run", "build"], cwd=ui_dir)
    if not dist_index.is_file():
        raise SystemExit(f"前端构建后仍未找到：{dist_index}")


def build_pyinstaller_command(
    *,
    icon: Path = ICON_PATH,
    version_file: Path | None = None,
    include_defaults: bool | None = None,
) -> list[str]:
    if version_file is None:
        version_file = ROOT / "build" / "version_info.txt"
    if include_defaults is None:
        include_defaults = (ROOT / "app" / "update" / "update_defaults.json").is_file()

    sep = os.pathsep
    ui_dist = ROOT / "app" / "ui" / "dist"
    presets = ROOT / "app" / "rules" / "presets"
    dist_dir = ROOT / "dist"
    work_dir = ROOT / "build" / "pyinstaller"
    spec_dir = ROOT / "build"

    cmd = [
        sys.executable,
        "-m",
        "PyInstaller",
        "--onefile",
        "--windowed",
        "--noconfirm",
        "--clean",
        "--name",
        APP_NAME,
        "--icon",
        str(icon),
        "--version-file",
        str(version_file),
        "--distpath",
        str(dist_dir),
        "--workpath",
        str(work_dir),
        "--specpath",
        str(spec_dir),
        "--paths",
        str(ROOT),
        "--add-data",
        f"{ui_dist}{sep}app/ui/dist",
        "--add-data",
        f"{presets}{sep}app/rules/presets",
        "--add-data",
        f"{icon}{sep}scripts",
    ]
    if include_defaults:
        defaults_file = ROOT / "app" / "update" / "update_defaults.json"
        cmd += ["--add-data", f"{defaults_file}{sep}app/update"]

    hidden_imports = [
        "webview.platforms.winforms",
        "webview.platforms.edgechromium",
        "webview.platforms.win32",
        "webview.platforms.mshtml",
        "clr",
        "pythonnet",
    ]
    for module in hidden_imports:
        cmd += ["--hidden-import", module]
    cmd += ["--collect-all", "clr_loader"]
    cmd += [str(ROOT / "app" / "main.py")]
    return cmd


def build_pyinstaller(version: str | None = None) -> Path:
    normalized = normalize_version(version or __version__)
    icon = ensure_icon()
    ui_dist = ROOT / "app" / "ui" / "dist"
    presets = ROOT / "app" / "rules" / "presets"
    if not (ui_dist / "index.html").is_file():
        raise SystemExit("缺少 app/ui/dist/index.html，请先构建前端")
    if not presets.is_dir():
        raise SystemExit(f"缺少内置预设目录：{presets}")

    version_info_path = write_version_info(
        normalized,
        ROOT / "build" / "version_info.txt",
    )
    defaults_file = ROOT / "app" / "update" / "update_defaults.json"
    include_defaults = defaults_file.is_file()
    if include_defaults:
        log("检测到 app/update/update_defaults.json，将随 exe 内置")
    else:
        log("未找到 app/update/update_defaults.json，构建不含内置 token 的 exe")

    spec_dir = ROOT / "build"
    spec_dir.mkdir(parents=True, exist_ok=True)
    cmd = build_pyinstaller_command(
        icon=icon,
        version_file=version_info_path,
        include_defaults=include_defaults,
    )

    run(cmd)
    exe_path = ROOT / "dist" / f"{APP_NAME}.exe"
    if not exe_path.is_file():
        raise SystemExit(f"PyInstaller 未生成预期产物：{exe_path}")
    return exe_path


def find_iscc(explicit: str | None = None) -> str:
    if explicit:
        candidate = Path(explicit)
        if candidate.is_file():
            return str(candidate)
        resolved = shutil.which(explicit)
        if resolved:
            return resolved
    found = shutil.which("ISCC.exe") or shutil.which("iscc")
    if found:
        return found
    candidates: list[Path] = []
    local_appdata = os.environ.get("LOCALAPPDATA")
    if local_appdata:
        candidates.append(Path(local_appdata) / "Programs" / "Inno Setup 6" / "ISCC.exe")
    candidates += [
        Path(r"C:\Program Files (x86)\Inno Setup 6\ISCC.exe"),
        Path(r"C:\Program Files\Inno Setup 6\ISCC.exe"),
    ]
    for candidate in candidates:
        if candidate.is_file():
            return str(candidate)
    hint = f"（指定的 {explicit} 不存在）" if explicit else ""
    raise SystemExit(
        f"找不到 Inno Setup 6 的 ISCC.exe{hint}，请先安装 Inno Setup 6（https://jrsoftware.org/isinfo.php）"
    )


def build_installer(
    *,
    version: str,
    portable_exe: Path,
    out_dir: Path,
    iscc_path: str | None = None,
) -> Path:
    normalized = normalize_version(version)
    portable = Path(portable_exe).resolve()
    if not portable.is_file():
        raise SystemExit(f"找不到便携版 exe，无法制作安装包：{portable}")
    out_path = Path(out_dir)
    out_path.mkdir(parents=True, exist_ok=True)
    iscc = find_iscc(iscc_path)
    cmd = [
        iscc,
        f"/DAppVersion={normalized}",
        f"/DAppExePath={portable}",
        f"/DOutputDir={out_path.resolve()}",
        str(ROOT / "scripts" / "installer.iss"),
    ]
    run(cmd)
    setup_exe = out_path / f"{APP_NAME}-setup-{normalized}.exe"
    if not setup_exe.is_file():
        raise SystemExit(f"Inno Setup 未生成预期安装包：{setup_exe}")
    return setup_exe


def build_manifest(
    *,
    version: str,
    notes: str,
    published_at: str,
    filename: str,
    exe_path: Path,
    key: Ed25519PrivateKey,
    repo: str,
) -> dict[str, Any]:
    normalized = normalize_version(version)
    if not is_safe_ascii_asset_name(filename):
        raise ValueError(f"资产文件名必须为 ASCII 安全文件名：{filename!r}")
    digest = sha256_file(exe_path)
    size = exe_path.stat().st_size
    sums_text = f"{digest}  {filename}\n"
    message = f"app release {normalized}\n{sums_text}".encode("utf-8")
    signature = base64.b64encode(key.sign(message)).decode("ascii")
    asset_url = (
        f"https://github.com/{repo}/releases/download/v{normalized}/"
        f"{urllib.parse.quote(filename)}"
    )
    return {
        "version": normalized,
        "notes": notes,
        "published_at": published_at,
        "assets": {
            filename: {
                "url": asset_url,
                "size": size,
                "sha256": digest,
            }
        },
        "signed": {
            "sums": sums_text,
            "sig": signature,
        },
    }


def verify_manifest(
    manifest: dict[str, Any],
    pubkey_hex: str,
    *,
    exe_path: Path | None = None,
) -> None:
    if not isinstance(manifest, dict):
        raise ValueError("latest.json 不是 JSON 对象")
    version = normalize_version(str(manifest.get("version") or ""))
    signed = manifest.get("signed")
    if not isinstance(signed, dict):
        raise ValueError("latest.json 缺少 signed")
    sums_text = signed.get("sums")
    sig = signed.get("sig")
    if not isinstance(sums_text, str) or not isinstance(sig, str):
        raise ValueError("latest.json 的 signed 字段无效")
    verify_release_signature(pubkey_hex, version, sums_text, sig)
    sums = parse_sums(sums_text)
    assets = manifest.get("assets")
    if not isinstance(assets, dict) or not assets:
        raise ValueError("latest.json 缺少 assets")
    for name, metadata in assets.items():
        if not is_safe_ascii_asset_name(name):
            raise ValueError(f"资产文件名不是 ASCII 安全名：{name!r}")
        if name not in sums:
            raise ValueError(f"资产 {name} 未被签名清单覆盖")
        if not isinstance(metadata, dict):
            raise ValueError(f"资产 {name} 元数据无效")
        declared = str(metadata.get("sha256") or "").lower()
        if declared != sums[name]:
            raise ValueError(f"资产 {name} 哈希与签名清单不一致")
        size = metadata.get("size")
        if isinstance(size, bool) or not isinstance(size, int) or size <= 0:
            raise ValueError(f"资产 {name} 大小无效")
        url = metadata.get("url")
        if not isinstance(url, str) or not url.startswith(("https://", "http://")):
            raise ValueError(f"资产 {name} URL 无效")
    if exe_path is not None:
        if not exe_path.is_file():
            raise ValueError(f"产物 exe 不存在：{exe_path}")
        name = exe_path.name
        metadata = assets.get(name)
        if not isinstance(metadata, dict):
            raise ValueError(f"latest.json 未声明产物 {name}")
        if sha256_file(exe_path) != sums[name]:
            raise ValueError("产物 SHA-256 与签名清单不一致")
        if exe_path.stat().st_size != metadata["size"]:
            raise ValueError("产物大小与 latest.json 不一致")


def write_release_artifacts(
    *,
    version: str,
    notes: str,
    exe_path: Path,
    out_dir: Path,
    key: Ed25519PrivateKey,
    repo: str,
) -> tuple[Path, dict[str, Any]]:
    normalized = normalize_version(version)
    filename = f"{APP_NAME}-{normalized}.exe"
    if not is_safe_ascii_asset_name(filename):
        raise ValueError(f"发布资产名必须为 ASCII：{filename!r}")
    out_dir.mkdir(parents=True, exist_ok=True)
    target_exe = out_dir / filename
    if exe_path.resolve() != target_exe.resolve():
        shutil.copy2(exe_path, target_exe)
    for stale in out_dir.glob(f"{APP_NAME}-*.exe"):
        if stale.name != filename and "-setup-" not in stale.name:
            try:
                stale.unlink()
            except OSError:
                pass

    published_at = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    manifest = build_manifest(
        version=normalized,
        notes=notes,
        published_at=published_at,
        filename=filename,
        exe_path=target_exe,
        key=key,
        repo=repo,
    )
    sums_text = manifest["signed"]["sums"]
    (out_dir / "SHA256SUMS").write_text(sums_text, encoding="utf-8", newline="\n")
    latest_path = out_dir / "latest.json"
    latest_path.write_text(
        json.dumps(manifest, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
        newline="\n",
    )
    return target_exe, manifest


def _find_existing_exe(version: str, out_dir: Path, explicit: str | None) -> Path:
    if explicit:
        path = Path(explicit)
        if not path.is_file():
            raise SystemExit(f"指定的 --exe 不存在：{path}")
        return path
    candidates = [
        out_dir / f"{APP_NAME}-{version}.exe",
        ROOT / "dist" / f"{APP_NAME}.exe",
        ROOT / "dist" / f"{APP_NAME}-{version}.exe",
    ]
    for candidate in candidates:
        if candidate.is_file():
            return candidate
    raise SystemExit(
        "--skip-pyinstaller 需要已有 exe：请提供 --exe，或先构建到 release/v"
        f"{version}/ / dist/{APP_NAME}.exe"
    )


def _resolve_notes(args: argparse.Namespace, version: str) -> str:
    if args.notes:
        return args.notes.strip()
    if args.notes_file:
        path = Path(args.notes_file)
        if not path.is_file():
            raise SystemExit(f"更新说明文件不存在：{path}")
        return path.read_text(encoding="utf-8").strip()
    return f"Word 排版助手 v{version}"


def _clean_build_only_dir(out_dir: Path, keep_names: set[str]) -> None:
    for entry in out_dir.iterdir():
        if entry.is_file() and entry.name not in keep_names:
            try:
                entry.unlink()
            except OSError as exc:
                raise SystemExit(f"清理旧构建产物失败：{entry}（{exc}）") from exc


def _run_build_only(args: argparse.Namespace, version: str) -> int:
    out_dir = Path(args.out_dir) if args.out_dir else ROOT / "release" / f"v{version}"
    out_dir.mkdir(parents=True, exist_ok=True)
    portable_name = f"{APP_NAME}-{version}.exe"
    setup_name = f"{APP_NAME}-setup-{version}.exe"
    keep_names = {portable_name, setup_name}

    _clean_build_only_dir(out_dir, keep_names)

    build_frontend(force=True)
    built_exe = build_pyinstaller(version=version)
    target_exe = out_dir / portable_name
    if built_exe.resolve() != target_exe.resolve():
        shutil.copy2(built_exe, target_exe)

    setup_exe = build_installer(
        version=version,
        portable_exe=target_exe,
        out_dir=out_dir,
        iscc_path=args.iscc,
    )

    for path in (target_exe, setup_exe):
        if not path.is_file() or path.stat().st_size <= 0:
            raise SystemExit(f"构建产物缺失或为空：{path}")
        if not is_safe_ascii_asset_name(path.name):
            raise SystemExit(f"构建产物文件名必须为 ASCII 安全名：{path.name!r}")
    actual_files = {entry.name for entry in out_dir.iterdir() if entry.is_file()}
    if actual_files != keep_names:
        raise SystemExit(
            f"构建产物目录应恰好包含 {sorted(keep_names)}，实际：{sorted(actual_files)}"
        )
    if (out_dir / "latest.json").exists() or (out_dir / "SHA256SUMS").exists():
        raise SystemExit("构建产物目录不得包含 latest.json 或 SHA256SUMS")

    log(f"版本：{version}")
    log(f"模式：--build-only（未加载私钥、未生成签名清单）")
    for path in (target_exe, setup_exe):
        log(
            f"产物：{path}（{path.stat().st_size} bytes，SHA-256 {sha256_file(path)}）"
        )
    log(f"产物目录：{out_dir}")
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="构建并签名 Word 排版助手单文件 exe")
    parser.add_argument("--version", default=None, help="覆盖版本号（默认读取 app/version.py）")
    parser.add_argument("--notes", default=None, help="更新说明")
    parser.add_argument("--notes-file", default=None, help="从文件读取更新说明")
    parser.add_argument("--skip-pyinstaller", action="store_true", help="复用已有 exe，仅重算签名清单")
    parser.add_argument("--exe", default=None, help="配合 --skip-pyinstaller 指定已有 exe")
    parser.add_argument("--build-ui", action="store_true", help="强制重新构建前端")
    parser.add_argument("--out-dir", default=None, help="发布产物输出目录")
    parser.add_argument("--repo", default=None, help="GitHub 仓库 owner/name")
    parser.add_argument("--key", default=None, help="Ed25519 私钥 PEM 路径")
    parser.add_argument("--skip-installer", action="store_true", help="跳过 Inno Setup 安装包构建")
    parser.add_argument("--iscc", default=None, help="指定 Inno Setup ISCC.exe 路径")
    parser.add_argument(
        "--build-only",
        action="store_true",
        help="只构建前端、PyInstaller 便携 exe 与 Inno Setup 安装包到指定目录，不加载私钥、不生成签名清单（供云端编译阶段使用）",
    )
    args = parser.parse_args(argv)

    try:
        version = normalize_version(args.version or __version__)
    except UpdateError as exc:
        raise SystemExit(str(exc)) from exc
    if args.build_only:
        if args.skip_pyinstaller:
            raise SystemExit("--build-only 与 --skip-pyinstaller 互斥，请只保留一个")
        return _run_build_only(args, version)
    repo = read_repo(args.repo)
    key = load_private_key(args.key)
    derived_pub = public_key_hex(key)
    expected_pub = embedded_public_key_hex()
    if derived_pub != expected_pub:
        raise SystemExit(
            "签名私钥与源码内置公钥不匹配：请确认 .secrets/update_ed25519_private.pem "
            "与 app/update/client.py 的 UPDATE_PUBLIC_KEY_HEX 为同一密钥对"
        )

    out_dir = Path(args.out_dir) if args.out_dir else ROOT / "release" / f"v{version}"
    if args.skip_pyinstaller:
        exe_path = _find_existing_exe(version, out_dir, args.exe)
        log(f"复用已有 exe：{exe_path}")
    else:
        build_frontend(force=args.build_ui)
        exe_path = build_pyinstaller(version=version)

    notes = _resolve_notes(args, version)
    target_exe, manifest = write_release_artifacts(
        version=version,
        notes=notes,
        exe_path=exe_path,
        out_dir=out_dir,
        key=key,
        repo=repo,
    )

    # 自检：重新读取 latest.json，用内置公钥验签并复核私钥/公钥一致性和 ASCII 资产名。
    latest_path = out_dir / "latest.json"
    loaded = json.loads(latest_path.read_text(encoding="utf-8"))
    try:
        verify_manifest(loaded, expected_pub, exe_path=target_exe)
    except (ValueError, UpdateError) as exc:
        raise SystemExit(f"发布产物自检失败：{exc}") from exc
    if (out_dir / "SHA256SUMS").read_text(encoding="utf-8") != loaded["signed"]["sums"]:
        raise SystemExit("发布产物自检失败：SHA256SUMS 与 signed.sums 不一致")
    if derived_pub != embedded_public_key_hex():
        raise SystemExit("发布产物自检失败：私钥推导公钥与内置公钥不一致")
    if not all(
        is_safe_ascii_asset_name(name)
        for name in [target_exe.name, "latest.json", "SHA256SUMS", *loaded["assets"].keys()]
    ):
        raise SystemExit("发布产物自检失败：存在非 ASCII 资产文件名")

    setup_exe: Path | None = None
    if not args.skip_installer:
        try:
            setup_exe = build_installer(
                version=version,
                portable_exe=target_exe,
                out_dir=out_dir,
                iscc_path=args.iscc,
            )
        except (subprocess.CalledProcessError, OSError) as exc:
            raise SystemExit(f"构建 Inno Setup 安装包失败：{exc}") from exc

    exe_assets = [name for name in loaded["assets"] if name.lower().endswith(".exe")]
    if len(exe_assets) != 1 or any("-setup-" in name for name in exe_assets):
        raise SystemExit("发布产物自检失败：latest.json 必须且只能包含一个便携 exe 资产")
    if setup_exe is not None:
        sums_keys = parse_sums(loaded["signed"]["sums"])
        if not setup_exe.is_file():
            raise SystemExit(f"发布产物自检失败：安装包不存在：{setup_exe}")
        if not is_safe_ascii_asset_name(setup_exe.name):
            raise SystemExit(f"发布产物自检失败：安装包文件名不是 ASCII 安全名：{setup_exe.name!r}")
        if (
            setup_exe.name in loaded["assets"]
            or setup_exe.name in sums_keys
            or setup_exe.name in loaded["signed"]["sums"]
        ):
            raise SystemExit("发布产物自检失败：自更新清单不得包含安装包")

    log(f"版本：{version}")
    log(f"仓库：{repo}")
    log(f"便携版 exe：{target_exe}（{target_exe.stat().st_size / 1048576:.1f} MB）")
    if setup_exe is not None:
        log(f"安装包：{setup_exe}（{setup_exe.stat().st_size / 1048576:.1f} MB）")
    log(f"更新清单：{latest_path}")
    log(f"校验清单：{out_dir / 'SHA256SUMS'}")
    log(f"SHA-256：{manifest['assets'][target_exe.name]['sha256']}")
    log(f"产物目录：{out_dir}")
    log("签名私钥与内置公钥匹配：一致")
    log("签名与资产名自检通过")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
