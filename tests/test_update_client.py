from __future__ import annotations

import base64
import functools
import hashlib
import json
import threading
import time
import urllib.parse
from http.server import BaseHTTPRequestHandler, SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any

import pytest
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

from app.update.client import (
    DEFAULT_API_BASE,
    UpdateConfig,
    UpdateError,
    UpdateService,
    load_update_config,
    mask_token,
    parse_version,
)
from app.update import client as client_module


@pytest.fixture(autouse=True)
def _isolate_appdata(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    monkeypatch.setenv("APPDATA", str(tmp_path / "appdata"))
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path / "localappdata"))


def _keypair() -> tuple[Ed25519PrivateKey, str]:
    key = Ed25519PrivateKey.generate()
    pub = key.public_key().public_bytes(
        serialization.Encoding.Raw,
        serialization.PublicFormat.Raw,
    ).hex()
    return key, pub


def _make_feed(
    feed_dir: Path,
    version: str,
    content: bytes,
    key: Ed25519PrivateKey,
    *,
    filename: str | None = None,
    notes: str = "测试更新说明",
) -> tuple[dict[str, Any], Path]:
    feed_dir.mkdir(parents=True, exist_ok=True)
    asset_name = filename or f"word-format-assistant-{version}.exe"
    asset_path = feed_dir / asset_name
    asset_path.write_bytes(content)
    digest = hashlib.sha256(content).hexdigest()
    sums = f"{digest}  {asset_name}\n"
    signature = base64.b64encode(
        key.sign(f"app release {version}\n{sums}".encode("utf-8"))
    ).decode("ascii")
    feed = {
        "version": version,
        "notes": notes,
        "published_at": "2026-12-25T00:00:00Z",
        "assets": {
            asset_name: {
                "url": f"https://github.com/example/repo/releases/download/v{version}/{asset_name}",
                "size": len(content),
                "sha256": digest,
            }
        },
        "signed": {"sums": sums, "sig": signature},
    }
    (feed_dir / "latest.json").write_text(
        json.dumps(feed, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )
    return feed, asset_path


def _service(
    tmp_path: Path,
    pubkey: str,
    *,
    feed: str = "",
    token: str = "",
    repo_owner: str = "LXH-coding",
    repo_name: str = "word-format-assistant",
    api_base: str = "https://api.github.com",
    current_version: str = "0.1.0",
    logs: list[str] | None = None,
    clock: Any = None,
    state_file: Path | None = None,
) -> UpdateService:
    log_sink = logs if logs is not None else []
    config = UpdateConfig(
        repo_owner=repo_owner,
        repo_name=repo_name,
        token=token,
        feed=feed,
        api_base=api_base,
    )
    return UpdateService(
        current_version=current_version,
        public_key_hex=pubkey,
        config_loader=lambda: config,
        temp_base=tmp_path / "wordfmt-update",
        state_file=state_file or tmp_path / "update_state.json",
        logger=log_sink.append,
        clock=clock or (lambda: 1_800_000_000.0),
    )


def _wait_until(predicate: Any, *, timeout: float = 2.0, interval: float = 0.01) -> bool:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if predicate():
            return True
        threading.Event().wait(interval)
    return bool(predicate())


def _stop_background(service: UpdateService) -> None:
    thread = service._scheduler_thread
    service.stop_background_check()
    if thread is not None:
        thread.join(2.0)


def _start_server(handler: type[BaseHTTPRequestHandler]) -> ThreadingHTTPServer:
    server = ThreadingHTTPServer(("127.0.0.1", 0), handler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    return server


def test_local_feed_upgrade_downloads_and_verifies(tmp_path: Path) -> None:
    key, pub = _keypair()
    feed_dir = tmp_path / "feed"
    content = b"MZ-new-version-binary"
    filename = "word-format-assistant-0.2.0.exe"
    _make_feed(feed_dir, "0.2.0", content, key, filename=filename, notes="修复若干问题")
    logs: list[str] = []
    service = _service(tmp_path, pub, feed=str(feed_dir), logs=logs)

    state = service.check(force=True)

    assert state["status"] == "ready"
    assert state["version"] == "0.2.0"
    assert state["notes"] == "修复若干问题"
    assert state["can_install"] is True
    final_path = Path(state["path"])
    assert final_path == tmp_path / "wordfmt-update" / "0.2.0" / filename
    assert final_path.read_bytes() == content
    assert not final_path.with_name(final_path.name + ".part").exists()
    assert any("SHA-256" in line for line in logs)


def test_sha256_mismatch_removes_part_and_rejects(tmp_path: Path) -> None:
    key, pub = _keypair()
    feed_dir = tmp_path / "feed"
    feed, asset_path = _make_feed(feed_dir, "0.2.0", b"good-content", key)
    asset_path.write_bytes(b"evil-content")  # 同长度篡改，只靠哈希发现
    service = _service(tmp_path, pub, feed=str(feed_dir))

    state = service.check(force=True)

    assert state["status"] == "error"
    assert "SHA-256" in state["error"]
    version_dir = tmp_path / "wordfmt-update" / "0.2.0"
    assert not (version_dir / "word-format-assistant-0.2.0.exe").exists()
    assert list(version_dir.glob("*.part")) == []


def test_tampered_sums_signature_is_rejected(tmp_path: Path) -> None:
    key, pub = _keypair()
    feed_dir = tmp_path / "feed"
    feed, _ = _make_feed(feed_dir, "0.2.0", b"release-binary", key)
    feed["signed"]["sums"] = "0" * 64 + "  word-format-assistant-0.2.0.exe\n"
    (feed_dir / "latest.json").write_text(json.dumps(feed), encoding="utf-8")
    service = _service(tmp_path, pub, feed=str(feed_dir))

    state = service.check(force=True)

    assert state["status"] == "error"
    assert "签名" in state["error"]
    assert not (tmp_path / "wordfmt-update" / "0.2.0").exists()


@pytest.mark.parametrize("feed_version", ["0.1.0", "0.0.9"])
def test_equal_or_older_version_is_not_downgraded_before_signature(
    tmp_path: Path,
    feed_version: str,
) -> None:
    key, pub = _keypair()
    feed_dir = tmp_path / "feed"
    feed, _ = _make_feed(feed_dir, feed_version, b"old-binary", key)
    feed["signed"]["sig"] = "not-valid-base64"
    (feed_dir / "latest.json").write_text(json.dumps(feed), encoding="utf-8")
    service = _service(tmp_path, pub, feed=str(feed_dir), current_version="0.1.0")

    state = service.check(force=True)

    assert state["status"] == "up_to_date"
    assert state["error"] == ""
    assert not (tmp_path / "wordfmt-update").exists()


def test_asset_outside_signed_sums_is_rejected(tmp_path: Path) -> None:
    key, pub = _keypair()
    feed_dir = tmp_path / "feed"
    feed, asset_path = _make_feed(feed_dir, "0.2.0", b"release-binary", key)
    other_digest = hashlib.sha256(asset_path.read_bytes()).hexdigest()
    sums = f"{other_digest}  another-file.exe\n"
    feed["signed"]["sums"] = sums
    feed["signed"]["sig"] = base64.b64encode(
        key.sign(f"app release 0.2.0\n{sums}".encode("utf-8"))
    ).decode("ascii")
    (feed_dir / "latest.json").write_text(json.dumps(feed), encoding="utf-8")
    service = _service(tmp_path, pub, feed=str(feed_dir))

    state = service.check(force=True)

    assert state["status"] == "error"
    assert "签名清单未覆盖" in state["error"]
    assert not (tmp_path / "wordfmt-update" / "0.2.0").exists()


def test_token_is_masked_in_errors_and_logs(tmp_path: Path) -> None:
    _, pub = _keypair()
    token = "ghp_secret/+=token"
    encoded = urllib.parse.quote(token, safe="")
    seen_headers: list[dict[str, str]] = []

    class Handler(BaseHTTPRequestHandler):
        def do_GET(self) -> None:  # noqa: N802
            seen_headers.append({key: value for key, value in self.headers.items()})
            body = f"denied raw={token} encoded={encoded}".encode("utf-8")
            self.send_response(403)
            self.send_header("Content-Type", "text/plain; charset=utf-8")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def log_message(self, fmt: str, *args: Any) -> None:
            return

    server = _start_server(Handler)
    logs: list[str] = []
    try:
        service = _service(
            tmp_path,
            pub,
            token=token,
            api_base=f"http://127.0.0.1:{server.server_port}",
            logs=logs,
        )
        state = service.check(force=True)
    finally:
        server.shutdown()
        server.server_close()

    assert state["status"] == "error"
    serialized = json.dumps(state, ensure_ascii=False) + "\n" + "\n".join(logs)
    assert token not in serialized
    assert encoded not in serialized
    assert "Token" in state["error"]
    assert seen_headers
    assert seen_headers[0].get("Authorization") == f"Bearer {token}"

    masked = mask_token(
        f"Bearer {token} raw={token} enc={encoded} ?token={token}",
        token,
    )
    assert token not in masked
    assert encoded not in masked
    assert "***" in masked


def test_github_asset_redirect_strips_authorization_cross_origin(tmp_path: Path) -> None:
    key, pub = _keypair()
    feed_dir = tmp_path / "feed"
    filename = "word-format-assistant-0.2.0.exe"
    content = b"private-release-binary"
    _make_feed(feed_dir, "0.2.0", content, key, filename=filename)
    feed_bytes = (feed_dir / "latest.json").read_bytes()
    storage_headers: list[dict[str, str]] = []
    api_headers: list[tuple[str, dict[str, str]]] = []

    class StorageHandler(BaseHTTPRequestHandler):
        def do_GET(self) -> None:  # noqa: N802
            storage_headers.append({key: value for key, value in self.headers.items()})
            if self.path == "/latest.json":
                body = feed_bytes
                content_type = "application/json"
            elif self.path == f"/{filename}":
                body = content
                content_type = "application/octet-stream"
            else:
                self.send_response(404)
                self.end_headers()
                return
            self.send_response(200)
            self.send_header("Content-Type", content_type)
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def log_message(self, fmt: str, *args: Any) -> None:
            return

    storage = _start_server(StorageHandler)
    storage_base = f"http://127.0.0.1:{storage.server_port}"

    class ApiHandler(BaseHTTPRequestHandler):
        def do_GET(self) -> None:  # noqa: N802
            api_headers.append((self.path, {key: value for key, value in self.headers.items()}))
            auth = self.headers.get("Authorization")
            if auth != "Bearer private-token":
                self.send_response(401)
                self.end_headers()
                return
            if self.path == "/repos/LXH-coding/word-format-assistant/releases/latest":
                release = {
                    "tag_name": "v0.2.0",
                    "assets": [
                        {
                            "name": "latest.json",
                            "url": f"http://127.0.0.1:{self.server.server_port}/assets/latest.json",
                            "size": len(feed_bytes),
                        },
                        {
                            "name": filename,
                            "url": f"http://127.0.0.1:{self.server.server_port}/assets/{filename}",
                            "size": len(content),
                        },
                    ],
                }
                body = json.dumps(release).encode("utf-8")
                self.send_response(200)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)
                return
            if self.path == "/assets/latest.json":
                self.send_response(302)
                self.send_header("Location", f"{storage_base}/latest.json")
                self.send_header("Content-Length", "0")
                self.end_headers()
                return
            if self.path == f"/assets/{filename}":
                self.send_response(302)
                self.send_header("Location", f"{storage_base}/{filename}")
                self.send_header("Content-Length", "0")
                self.end_headers()
                return
            self.send_response(404)
            self.end_headers()

        def log_message(self, fmt: str, *args: Any) -> None:
            return

    api_server = _start_server(ApiHandler)
    try:
        service = _service(
            tmp_path,
            pub,
            token="private-token",
            api_base=f"http://127.0.0.1:{api_server.server_port}",
        )
        state = service.check(force=True)
    finally:
        api_server.shutdown()
        api_server.server_close()
        storage.shutdown()
        storage.server_close()

    assert state["status"] == "ready", state
    assert Path(state["path"]).read_bytes() == content
    assert len(storage_headers) == 2
    assert all("Authorization" not in headers for headers in storage_headers)
    assert all(
        headers.get("Authorization") == "Bearer private-token"
        for path, headers in api_headers
        if path.startswith("/assets/")
    )
    assert all(
        "application/octet-stream" in headers.get("Accept", "")
        for path, headers in api_headers
        if path.startswith("/assets/")
    )


def test_http_feed_root_url_works(tmp_path: Path) -> None:
    key, pub = _keypair()
    feed_dir = tmp_path / "feed"
    content = b"http-feed-binary"
    _make_feed(feed_dir, "0.2.0", content, key)
    handler = functools.partial(SimpleHTTPRequestHandler, directory=str(feed_dir))
    server = _start_server(handler)  # type: ignore[arg-type]
    try:
        service = _service(
            tmp_path,
            pub,
            feed=f"http://127.0.0.1:{server.server_port}",
        )
        state = service.check(force=True)
    finally:
        server.shutdown()
        server.server_close()

    assert state["status"] == "ready", state
    assert Path(state["path"]).read_bytes() == content


def test_auto_failure_is_silent_manual_failure_visible_and_throttled(tmp_path: Path) -> None:
    key, pub = _keypair()
    feed_dir = tmp_path / "feed"
    feed_dir.mkdir()
    now = [1_800_000_000.0]
    logs: list[str] = []
    state_file = tmp_path / "state.json"
    service = _service(
        tmp_path,
        pub,
        feed=str(feed_dir),
        logs=logs,
        clock=lambda: now[0],
        state_file=state_file,
    )

    auto_state = service.check(force=False)
    assert auto_state["status"] == "idle"
    assert auto_state["error"] == ""
    assert auto_state["message"] == ""
    assert any("后台检查更新失败" in line for line in logs)
    assert json.loads(state_file.read_text(encoding="utf-8"))["last_checked"] == int(now[0])

    _make_feed(feed_dir, "0.2.0", b"new-binary", key)
    throttled = service.check(force=False)
    assert throttled["status"] == "idle"
    assert not (tmp_path / "wordfmt-update" / "0.2.0").exists()

    reloaded = _service(
        tmp_path,
        pub,
        feed=str(feed_dir),
        logs=logs,
        clock=lambda: now[0],
        state_file=state_file,
    )
    assert reloaded.check(force=False)["status"] == "idle"
    now[0] += 6 * 3600 + 1
    assert reloaded.check(force=False)["status"] == "ready"

    manual_service = _service(
        tmp_path / "manual",
        pub,
        feed=str(tmp_path / "missing-feed"),
        logs=logs,
    )
    manual = manual_service.check(force=True)
    assert manual["status"] == "error"
    assert "latest.json" in manual["error"]


def test_background_check_runs_once_after_delay(tmp_path: Path) -> None:
    key, pub = _keypair()
    feed_dir = tmp_path / "feed"
    _make_feed(feed_dir, "0.2.0", b"background-binary", key)
    calls = 0
    config = UpdateConfig(feed=str(feed_dir))

    def loader() -> UpdateConfig:
        nonlocal calls
        calls += 1
        return config

    service = UpdateService(
        current_version="0.1.0",
        public_key_hex=pub,
        config_loader=loader,
        temp_base=tmp_path / "wordfmt-update",
        state_file=tmp_path / "state.json",
        logger=lambda _message: None,
        scheduler_interval=60.0,
    )
    try:
        service.start_background_check(delay=0.01)
        service.start_background_check(delay=0.01)
        assert _wait_until(lambda: service.snapshot()["status"] == "ready")
        state = service.snapshot()
        assert state["status"] == "ready"
        assert calls == 1
        assert len([t for t in threading.enumerate() if t.name == "update-check" and t.is_alive()]) == 1
    finally:
        _stop_background(service)


def test_dismiss_hides_current_version_until_manual_check(tmp_path: Path) -> None:
    key, pub = _keypair()
    feed_dir = tmp_path / "feed"
    _make_feed(feed_dir, "0.2.0", b"dismiss-binary", key)
    service = _service(tmp_path, pub, feed=str(feed_dir))
    ready = service.check(force=True)
    assert ready["status"] == "ready"
    assert ready["dismissed"] is False

    dismissed = service.dismiss_current()
    assert dismissed["status"] == "ready"
    assert dismissed["dismissed"] is True

    checked = service.check(force=True)
    assert checked["status"] == "ready"
    assert checked["dismissed"] is False


def test_config_defaults_placeholder_and_env_overrides(tmp_path: Path) -> None:
    missing = load_update_config(defaults_path=tmp_path / "missing.json", env={})
    assert missing.repo_owner == "LXH-coding"
    assert missing.repo_name == "word-format-assistant"
    assert missing.token == ""
    assert missing.api_base == "https://api.github.com"

    defaults = tmp_path / "update_defaults.json"
    defaults.write_text(
        json.dumps(
            {
                "repo_owner": "owner-a",
                "repo_name": "repo-a",
                "token": "<只读 fine-grained PAT>",
            }
        ),
        encoding="utf-8",
    )
    placeholder = load_update_config(defaults_path=defaults, env={})
    assert placeholder.repo_owner == "owner-a"
    assert placeholder.repo_name == "repo-a"
    assert placeholder.token == ""

    overridden = load_update_config(
        defaults_path=defaults,
        env={
            "WORDAPP_UPDATE_REPO": "owner-b/repo-b",
            "WORDAPP_UPDATE_TOKEN": "env-token",
            "WORDAPP_UPDATE_FEED": str(tmp_path / "feed"),
            "WORDAPP_UPDATE_API_BASE": "http://127.0.0.1:9999/",
        },
    )
    assert overridden.repo_owner == "owner-b"
    assert overridden.repo_name == "repo-b"
    assert overridden.token == "env-token"
    assert overridden.feed == str(tmp_path / "feed")
    assert overridden.api_base == "http://127.0.0.1:9999"

    with pytest.raises(UpdateError):
        load_update_config(defaults_path=defaults, env={"WORDAPP_UPDATE_REPO": "bad-format"})
    with pytest.raises(UpdateError):
        parse_version("1.2")


def test_non_frozen_install_is_rejected_with_actionable_message(tmp_path: Path) -> None:
    key, pub = _keypair()
    feed_dir = tmp_path / "feed"
    _make_feed(feed_dir, "0.2.0", b"install-binary", key)
    service = _service(tmp_path, pub, feed=str(feed_dir))
    service.check(force=True)

    with pytest.raises(UpdateError, match="源码运行模式不支持自替换安装"):
        service.install_now(frozen=False)
    with pytest.raises(UpdateError, match="源码运行模式不支持自替换安装"):
        service.install_on_exit(frozen=False)


def test_snapshot_includes_frozen_flag(tmp_path: Path) -> None:
    _, pub = _keypair()
    service = _service(tmp_path, pub)
    state = service.snapshot()
    assert state["frozen"] is False


def test_auto_check_switch_blocks_background_check_but_not_manual_check(
    tmp_path: Path,
) -> None:
    key, pub = _keypair()
    feed_dir = tmp_path / "feed"
    content = b"auto-check-binary"
    _make_feed(feed_dir, "0.2.0", content, key)
    config = UpdateConfig(feed=str(feed_dir))
    loader_calls = 0
    logs: list[str] = []

    def loader() -> UpdateConfig:
        nonlocal loader_calls
        loader_calls += 1
        return config

    service = UpdateService(
        current_version="0.1.0",
        public_key_hex=pub,
        config_loader=loader,
        temp_base=tmp_path / "wordfmt-update",
        state_file=tmp_path / "state.json",
        logger=logs.append,
        scheduler_interval=60.0,
    )
    try:
        service.set_auto_check_enabled(False)
        service.start_background_check(delay=0.01)
        threading.Event().wait(0.2)

        assert loader_calls == 0
        assert service.snapshot()["status"] == "idle"
        assert any("启动自动检查更新已关闭" in line for line in logs)
        assert not [t for t in threading.enumerate() if t.name == "update-check" and t.is_alive()]

        # 手动强制检查不受自动开关与 6 小时节流限制
        state = service.check(force=True)
        assert state["status"] == "ready", state
        assert loader_calls == 1
        assert Path(state["path"]).read_bytes() == content
        assert service.check(force=True)["status"] == "ready"
        assert loader_calls == 2

        service.set_auto_check_enabled(True)
        assert any("启动自动检查更新已开启" in line for line in logs)
        threading.Event().wait(0.05)
        assert loader_calls == 2
    finally:
        _stop_background(service)


def test_disabling_auto_check_during_delay_cancels_background_check(
    tmp_path: Path,
) -> None:
    key, pub = _keypair()
    feed_dir = tmp_path / "feed"
    _make_feed(feed_dir, "0.2.0", b"cancel-binary", key)
    config = UpdateConfig(feed=str(feed_dir))
    loader_calls = 0

    def loader() -> UpdateConfig:
        nonlocal loader_calls
        loader_calls += 1
        return config

    entered_sleep = threading.Event()
    release_sleep = threading.Event()

    def blocking_sleep(_delay: float) -> None:
        entered_sleep.set()
        release_sleep.wait(2.0)

    service = UpdateService(
        current_version="0.1.0",
        public_key_hex=pub,
        config_loader=loader,
        temp_base=tmp_path / "wordfmt-update",
        state_file=tmp_path / "state.json",
        logger=lambda _message: None,
        sleep_fn=blocking_sleep,
    )
    try:
        service.start_background_check(delay=0.01)
        assert entered_sleep.wait(1.0)
        service.set_auto_check_enabled(False)
        release_sleep.set()
        assert _wait_until(lambda: not [t for t in threading.enumerate() if t.name == "update-check" and t.is_alive()])

        assert loader_calls == 0
        assert service.snapshot()["status"] == "idle"
    finally:
        release_sleep.set()
        _stop_background(service)


def test_periodic_background_check_respects_throttle_then_checks_again(
    tmp_path: Path,
) -> None:
    key, pub = _keypair()
    feed_dir = tmp_path / "feed"
    _make_feed(feed_dir, "0.2.0", b"periodic-binary", key)
    config = UpdateConfig(feed=str(feed_dir))
    loader_calls = 0
    now = [1_800_000_000.0]

    def loader() -> UpdateConfig:
        nonlocal loader_calls
        loader_calls += 1
        return config

    service = UpdateService(
        current_version="0.1.0",
        public_key_hex=pub,
        config_loader=loader,
        temp_base=tmp_path / "wordfmt-update",
        state_file=tmp_path / "state.json",
        logger=lambda _message: None,
        clock=lambda: now[0],
        scheduler_interval=0.01,
    )
    try:
        service.start_background_check(delay=0.0)
        assert _wait_until(
            lambda: loader_calls == 1 and service.snapshot()["status"] == "ready"
        )
        assert service.snapshot()["status"] == "ready"

        threading.Event().wait(0.12)
        assert loader_calls == 1

        now[0] += 6 * 3600 + 1
        assert _wait_until(
            lambda: loader_calls == 2 and service.snapshot()["status"] == "ready"
        )
        assert loader_calls == 2
        assert service.snapshot()["status"] == "ready"
    finally:
        _stop_background(service)


def test_disable_stops_periodic_checks_and_reenable_resumes(tmp_path: Path) -> None:
    key, pub = _keypair()
    feed_dir = tmp_path / "feed"
    _make_feed(feed_dir, "0.2.0", b"toggle-binary", key)
    config = UpdateConfig(feed=str(feed_dir))
    loader_calls = 0
    now = [1_800_000_000.0]

    def loader() -> UpdateConfig:
        nonlocal loader_calls
        loader_calls += 1
        return config

    service = UpdateService(
        current_version="0.1.0",
        public_key_hex=pub,
        config_loader=loader,
        temp_base=tmp_path / "wordfmt-update",
        state_file=tmp_path / "state.json",
        logger=lambda _message: None,
        clock=lambda: now[0],
        scheduler_interval=0.01,
    )
    try:
        service.start_background_check(delay=0.0)
        assert _wait_until(
            lambda: loader_calls == 1 and service.snapshot()["status"] == "ready"
        )
        now[0] += 6 * 3600 + 1
        assert _wait_until(
            lambda: loader_calls == 2 and service.snapshot()["status"] == "ready"
        )

        service.set_auto_check_enabled(False)
        assert _wait_until(lambda: service._scheduler_thread is None)
        now[0] += 6 * 3600 + 1
        threading.Event().wait(0.1)
        assert loader_calls == 2

        # 重新开启无需重启：立即检查一次并恢复周期 tick
        service.set_auto_check_enabled(True)
        assert _wait_until(
            lambda: loader_calls == 3 and service.snapshot()["status"] == "ready"
        )
        assert service.snapshot()["status"] == "ready"
        assert service._scheduler_thread is not None and service._scheduler_thread.is_alive()
    finally:
        _stop_background(service)


def test_repeated_start_and_enable_keep_single_scheduler_thread(tmp_path: Path) -> None:
    key, pub = _keypair()
    feed_dir = tmp_path / "feed"
    _make_feed(feed_dir, "0.2.0", b"single-thread-binary", key)
    config = UpdateConfig(feed=str(feed_dir))
    loader_calls = 0

    def loader() -> UpdateConfig:
        nonlocal loader_calls
        loader_calls += 1
        return config

    service = UpdateService(
        current_version="0.1.0",
        public_key_hex=pub,
        config_loader=loader,
        temp_base=tmp_path / "wordfmt-update",
        state_file=tmp_path / "state.json",
        logger=lambda _message: None,
        scheduler_interval=60.0,
    )
    try:
        service.start_background_check(delay=0.01)
        first_thread = service._scheduler_thread
        assert first_thread is not None
        service.start_background_check(delay=0.01)
        service.start_background_check(delay=0.01)
        service.set_auto_check_enabled(True)
        service.set_auto_check_enabled(True)

        assert _wait_until(lambda: loader_calls == 1)
        assert service._scheduler_thread is first_thread
        assert first_thread.is_alive()
        assert len([t for t in threading.enumerate() if t.name == "update-check" and t.is_alive()]) == 1
    finally:
        _stop_background(service)


def test_stop_background_check_exits_thread_and_stops_future_ticks(tmp_path: Path) -> None:
    key, pub = _keypair()
    feed_dir = tmp_path / "feed"
    _make_feed(feed_dir, "0.2.0", b"stop-binary", key)
    config = UpdateConfig(feed=str(feed_dir))
    loader_calls = 0
    now = [1_800_000_000.0]

    def loader() -> UpdateConfig:
        nonlocal loader_calls
        loader_calls += 1
        return config

    service = UpdateService(
        current_version="0.1.0",
        public_key_hex=pub,
        config_loader=loader,
        temp_base=tmp_path / "wordfmt-update",
        state_file=tmp_path / "state.json",
        logger=lambda _message: None,
        clock=lambda: now[0],
        scheduler_interval=0.01,
    )
    try:
        service.start_background_check(delay=0.0)
        assert _wait_until(lambda: loader_calls == 1)
        thread = service._scheduler_thread
        assert thread is not None
        service.stop_background_check()
        thread.join(2.0)
        assert not thread.is_alive()

        now[0] += 6 * 3600 + 1
        threading.Event().wait(0.05)
        assert loader_calls == 1
        assert service._scheduler_thread is None
    finally:
        _stop_background(service)


def test_public_repo_direct_download_uses_github_without_token_or_api(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    key, pub = _keypair()
    feed_dir = tmp_path / "feed"
    filename = "word-format-assistant-0.3.0.exe"
    content = b"public-release-binary"
    _make_feed(feed_dir, "0.3.0", content, key, filename=filename)
    feed_bytes = (feed_dir / "latest.json").read_bytes()
    expected_latest_url = (
        "https://github.com/LXH-coding/word-format-assistant/"
        "releases/latest/download/latest.json"
    )
    expected_asset_url = (
        "https://github.com/LXH-coding/word-format-assistant/"
        "releases/download/v0.3.0/word-format-assistant-0.3.0.exe"
    )

    feed_requests: list[tuple[str, dict[str, str], str, str]] = []
    download_requests: list[tuple[str, dict[str, str], str]] = []

    def fake_get_bytes(
        url: str,
        *,
        headers: dict[str, str],
        token: str,
        context: str,
        limit: int,
        timeout: float,
    ) -> bytes:
        feed_requests.append((url, dict(headers), token, context))
        return feed_bytes

    def fake_download(
        url: str,
        *,
        headers: dict[str, str],
        token: str,
        context: str,
        part_path: Path,
        expected_size: int,
        expected_sha256: str,
    ) -> tuple[str, int]:
        download_requests.append((url, dict(headers), token))
        assert context == "feed"
        assert expected_size == len(content)
        assert expected_sha256 == hashlib.sha256(content).hexdigest()
        part_path.parent.mkdir(parents=True, exist_ok=True)
        part_path.write_bytes(content)
        return expected_sha256, len(content)

    monkeypatch.setattr(client_module, "_http_get_bytes", fake_get_bytes)
    monkeypatch.setattr(client_module, "_http_download_to_part", fake_download)
    service = _service(
        tmp_path,
        pub,
        current_version="0.1.0",
        token="",
        api_base=DEFAULT_API_BASE,
    )

    state = service.check(force=True)

    assert state["status"] == "ready", state
    assert state["version"] == "0.3.0"
    assert Path(state["path"]).read_bytes() == content
    assert feed_requests == [
        (expected_latest_url, {"Accept": "application/json"}, "", "feed")
    ]
    assert len(download_requests) == 1
    asset_url, asset_headers, asset_token = download_requests[0]
    assert asset_url == expected_asset_url
    assert "Authorization" not in asset_headers
    assert asset_token == ""
    assert all("api.github.com" not in url for url, *_ in feed_requests)
    assert "api.github.com" not in asset_url


def test_public_repo_direct_feed_rejects_invalid_version(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _, pub = _keypair()
    monkeypatch.setattr(
        client_module,
        "_http_get_bytes",
        lambda *args, **kwargs: json.dumps({"version": "not-a-version"}).encode("utf-8"),
    )
    service = _service(tmp_path, pub, current_version="0.1.0")
    state = service.check(force=True)
    assert state["status"] == "error"
    assert "版本号格式无效" in state["error"]
    assert "api.github.com" not in state["error"]
