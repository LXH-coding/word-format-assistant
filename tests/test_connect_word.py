from __future__ import annotations

import contextlib
import json
import os
import types
from pathlib import Path

import pytest

import app.com.connect as connect
from app.com.connect import OfficeError


@pytest.fixture(autouse=True)
def _isolate_appdata(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    monkeypatch.setenv("APPDATA", str(tmp_path / "roaming"))
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path / "local"))


def test_find_winword_exe_strips_quotes_and_returns_first_existing(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    fake_winword = r"C:\FakeOffice\WINWORD.EXE"
    missing = r"C:\MissingOffice\WINWORD.EXE"
    monkeypatch.setattr(
        connect,
        "_winword_app_path_candidates",
        lambda: [missing, f'"{fake_winword}"', r'"C:\Another\WINWORD.EXE" /automation'],
    )
    checked: list[str] = []

    def fake_isfile(path: str) -> bool:
        checked.append(path)
        return os.path.normcase(path) == os.path.normcase(fake_winword)

    monkeypatch.setattr(connect.os.path, "isfile", fake_isfile)
    assert connect.find_winword_exe() == fake_winword
    assert checked == [missing, fake_winword]


def test_find_winword_exe_raises_when_all_candidates_missing(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(
        connect,
        "_winword_app_path_candidates",
        lambda: [r'"C:\MissingOffice\WINWORD.EXE"'],
    )
    checked: list[str] = []
    monkeypatch.setattr(
        connect.os.path,
        "isfile",
        lambda path: checked.append(path) or False,
    )
    with pytest.raises(OfficeError) as excinfo:
        connect.find_winword_exe()
    assert "未找到 Microsoft Word 主程序 WINWORD.EXE" in str(excinfo.value)
    assert checked[0] == r"C:\MissingOffice\WINWORD.EXE"
    assert any("Program Files" in path for path in checked)


def test_winword_app_path_candidates_reads_registry_views_without_real_registry(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    import winreg as real_winreg

    class FakeKey:
        def __init__(self, value: str) -> None:
            self.value = value

        def __enter__(self) -> "FakeKey":
            return self

        def __exit__(self, *args: object) -> bool:
            return False

    expected_flags = [
        real_winreg.KEY_READ | real_winreg.KEY_WOW64_64KEY,
        real_winreg.KEY_READ | real_winreg.KEY_WOW64_32KEY,
        real_winreg.KEY_READ,
    ]
    values = {
        expected_flags[0]: r'"C:\Program Files\Microsoft Office\Root\Office16\WINWORD.EXE" /automation',
        expected_flags[1]: r"C:\Program Files (x86)\Microsoft Office\Root\Office16\WINWORD.EXE",
        expected_flags[2]: r'"C:\Program Files\Microsoft Office\Root\Office16\WINWORD.EXE"',
    }
    reads: list[tuple[object, ...]] = []

    def fake_open_key(hive: object, subkey: str, reserved: int, access: int) -> FakeKey:
        reads.append((hive, subkey, reserved, access))
        if access in values:
            return FakeKey(values[access])
        raise FileNotFoundError("missing registry view")

    def fake_query_value_ex(key: FakeKey, name: str) -> tuple[str, int]:
        assert name == ""
        return key.value, real_winreg.REG_SZ

    monkeypatch.setattr(connect.winreg, "OpenKey", fake_open_key)
    monkeypatch.setattr(connect.winreg, "QueryValueEx", fake_query_value_ex)

    candidates = connect._winword_app_path_candidates()
    assert reads == [
        (real_winreg.HKEY_LOCAL_MACHINE, connect._WINWORD_APP_PATHS_KEY, 0, expected_flags[0]),
        (real_winreg.HKEY_LOCAL_MACHINE, connect._WINWORD_APP_PATHS_KEY, 0, expected_flags[1]),
        (real_winreg.HKEY_LOCAL_MACHINE, connect._WINWORD_APP_PATHS_KEY, 0, expected_flags[2]),
    ]
    assert candidates == [
        r"C:\Program Files\Microsoft Office\Root\Office16\WINWORD.EXE",
        r"C:\Program Files (x86)\Microsoft Office\Root\Office16\WINWORD.EXE",
    ]


@pytest.mark.parametrize(
    "call_kwargs",
    [
        {"expect_kind": "word"},
        {},
        {"progid": "Word.Application"},
    ],
)
def test_start_word_direct_launches_winword_and_polls_rot(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
    call_kwargs: dict[str, str],
) -> None:
    docx_path = tmp_path / "report.docx"
    docx_path.write_bytes(b"fake-docx")
    full_path = os.path.abspath(str(docx_path))
    winword_path = r"C:\FakeOffice\WINWORD.EXE"

    monkeypatch.setattr(connect, "find_winword_exe", lambda: winword_path)
    monkeypatch.setattr(connect, "com_apartment", contextlib.nullcontext)
    monkeypatch.setattr(
        connect.pythoncom,
        "CoCreateInstance",
        lambda *args, **kwargs: (_ for _ in ()).throw(
            AssertionError("Word 直连路径不应调用 CoCreateInstance")
        ),
    )

    popen_calls: list[tuple[list[str], dict[str, object]]] = []

    class FakeProcess:
        pid = 4321

        def kill(self) -> None:
            raise AssertionError("不应结束进程")

        def terminate(self) -> None:
            raise AssertionError("不应结束进程")

    def fake_popen(args: list[str], **kwargs: object) -> FakeProcess:
        popen_calls.append((list(args), dict(kwargs)))
        return FakeProcess()

    monkeypatch.setattr(connect.subprocess, "Popen", fake_popen)

    fake_app = object()
    fake_doc = object()
    info = {"kind": "word", "full_name": full_path.swapcase(), "hwnd": 12345}
    discover_results = [[], [(info, fake_app, fake_doc)]]
    discover_calls: list[int] = []

    def fake_discover() -> list[tuple[dict[str, object], object, object]]:
        index = len(discover_calls)
        discover_calls.append(index)
        return discover_results[min(index, len(discover_results) - 1)]

    monkeypatch.setattr(connect, "_discover", fake_discover)
    sleeps: list[float] = []
    monkeypatch.setattr(connect.time, "sleep", lambda seconds: sleeps.append(float(seconds)))

    app, doc = connect.start(str(docx_path), **call_kwargs)
    assert app is fake_app
    assert doc is fake_doc
    assert popen_calls == [([winword_path, full_path], {"close_fds": True})]
    assert len(discover_calls) == 2
    assert sleeps == [connect.WORD_START_POLL_INTERVAL_SECONDS]


def test_start_word_timeout_raises_without_killing_process(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    docx_path = tmp_path / "timeout.docx"
    docx_path.write_bytes(b"fake-docx")
    monkeypatch.setattr(connect, "find_winword_exe", lambda: r"C:\FakeOffice\WINWORD.EXE")
    monkeypatch.setattr(connect, "com_apartment", contextlib.nullcontext)
    monkeypatch.setattr(
        connect.pythoncom,
        "CoCreateInstance",
        lambda *args, **kwargs: (_ for _ in ()).throw(
            AssertionError("Word 直连路径不应调用 CoCreateInstance")
        ),
    )

    killed: list[str] = []

    class FakeProcess:
        pid = 99

        def kill(self) -> None:
            killed.append("kill")

        def terminate(self) -> None:
            killed.append("terminate")

        def wait(self, *args: object, **kwargs: object) -> None:
            killed.append("wait")

    popen_calls: list[list[str]] = []
    monkeypatch.setattr(
        connect.subprocess,
        "Popen",
        lambda args, **kwargs: popen_calls.append(list(args)) or FakeProcess(),
    )
    discover_calls: list[int] = []
    monkeypatch.setattr(connect, "_discover", lambda: discover_calls.append(1) or [])

    clock = {"now": 0.0}

    def fake_monotonic() -> float:
        value = clock["now"]
        clock["now"] += 16.0
        return value

    monkeypatch.setattr(connect.time, "monotonic", fake_monotonic)
    monkeypatch.setattr(connect.time, "sleep", lambda seconds: None)

    with pytest.raises(OfficeError) as excinfo:
        connect.start(str(docx_path), expect_kind="word")
    assert "超时" in str(excinfo.value)
    assert len(popen_calls) == 1
    assert len(discover_calls) == 2
    assert killed == []


def test_start_word_requires_existing_document_path(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    monkeypatch.setattr(
        connect,
        "find_winword_exe",
        lambda: (_ for _ in ()).throw(AssertionError("不应查找 WINWORD.EXE")),
    )
    monkeypatch.setattr(
        connect.subprocess,
        "Popen",
        lambda *args, **kwargs: (_ for _ in ()).throw(AssertionError("不应启动进程")),
    )

    with pytest.raises(OfficeError) as excinfo:
        connect.start(None, expect_kind="word")
    assert "需要指定" in str(excinfo.value)

    with pytest.raises(OfficeError) as excinfo:
        connect.start(str(tmp_path / "missing.docx"), expect_kind="word")
    assert "不存在" in str(excinfo.value)


def test_start_wps_uses_com_without_word_launcher(monkeypatch: pytest.MonkeyPatch) -> None:
    calls: dict[str, object] = {}

    class FakeApp:
        Visible = False

    fake_app = FakeApp()

    def fake_cocreate(progid: str, *args: object) -> object:
        calls["progid"] = progid
        calls["com_args"] = args
        return object()

    monkeypatch.setattr(connect, "_local_server_command", lambda progid: "")
    monkeypatch.setattr(connect.pythoncom, "CoCreateInstance", fake_cocreate)
    monkeypatch.setattr(connect.dynamic, "Dispatch", lambda unk: fake_app)
    monkeypatch.setattr(connect, "kind", lambda app: "wps")
    monkeypatch.setattr(connect, "retry", lambda fn, **kwargs: fn())
    monkeypatch.setattr(
        connect,
        "find_winword_exe",
        lambda: (_ for _ in ()).throw(AssertionError("WPS 分支不应查找 WINWORD.EXE")),
    )
    monkeypatch.setattr(
        connect.subprocess,
        "Popen",
        lambda *args, **kwargs: (_ for _ in ()).throw(AssertionError("WPS 分支不应启动 WINWORD")),
    )

    app, doc = connect.start(expect_kind="wps")
    assert app is fake_app
    assert doc is None
    assert calls["progid"] == "KWPS.Application"
    assert fake_app.Visible is True


def test_start_wps_with_path_opens_via_com(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    docx_path = tmp_path / "wps.docx"
    docx_path.write_bytes(b"fake-docx")
    fake_doc = object()
    opened: list[str] = []

    class FakeDocuments:
        def Open(self, full_path: str) -> object:
            opened.append(full_path)
            return fake_doc

    class FakeApp:
        Visible = False
        Documents = FakeDocuments()

    fake_app = FakeApp()
    monkeypatch.setattr(connect, "_local_server_command", lambda progid: "")
    monkeypatch.setattr(connect.pythoncom, "CoCreateInstance", lambda *args, **kwargs: object())
    monkeypatch.setattr(connect.dynamic, "Dispatch", lambda unk: fake_app)
    monkeypatch.setattr(connect, "kind", lambda app: "wps")
    monkeypatch.setattr(connect, "retry", lambda fn, **kwargs: fn())
    monkeypatch.setattr(
        connect,
        "find_winword_exe",
        lambda: (_ for _ in ()).throw(AssertionError("WPS 分支不应查找 WINWORD.EXE")),
    )
    monkeypatch.setattr(
        connect.subprocess,
        "Popen",
        lambda *args, **kwargs: (_ for _ in ()).throw(AssertionError("WPS 分支不应启动进程")),
    )

    app, doc = connect.start(str(docx_path), expect_kind="wps")
    assert app is fake_app
    assert doc is fake_doc
    assert opened == [os.path.abspath(str(docx_path))]


def test_is_supported_document_filters_templates_and_missing_hwnd() -> None:
    class FakeDoc:
        def __init__(self, doc_type: int = 0, raises: bool = False) -> None:
            self._doc_type = doc_type
            self._raises = raises

        @property
        def Type(self) -> int:
            if self._raises:
                raise RuntimeError("busy")
            return self._doc_type

    assert connect._is_supported_document(
        FakeDoc(0), r"C:\docs\report.docx", "report.docx", 12345
    ) is True
    assert connect._is_supported_document(
        FakeDoc(0), r"C:\docs\report.docx", "report.docx", 0
    ) is False
    assert connect._is_supported_document(
        FakeDoc(1), r"C:\docs\report.docx", "report.docx", 12345
    ) is False
    assert connect._is_supported_document(
        FakeDoc(0, raises=True), r"C:\docs\report.docx", "report.docx", 12345
    ) is True
    assert connect._is_supported_document(
        FakeDoc(0), r"C:\Users\me\Normal.dotm", "Normal.dotm", 12345
    ) is False
    assert connect._is_supported_document(
        FakeDoc(0), r"C:\docs\normal.dotm", "normal.dotm", 12345
    ) is False
    for suffix in (".dot", ".dotm", ".dotx", ".wiz"):
        path = rf"C:\docs\template{suffix}"
        name = f"template{suffix}"
        assert connect._is_supported_document(FakeDoc(0), path, name, 12345) is False
    assert connect._is_supported_document(
        FakeDoc(0), r"C:\docs\template.DOTM", "template.DOTM", 12345
    ) is False
    assert connect._is_supported_document(
        FakeDoc(0), r"C:\docs\normal.docx", "normal.docx", 12345
    ) is True


def test_discover_collect_skips_normal_and_template_documents(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    fake_app = types.SimpleNamespace(
        Path=r"C:\Program Files\Microsoft Office\Root\Office16\WINWORD.EXE"
    )

    class FakeDoc:
        def __init__(self, full_name: str, name: str, hwnd: int, doc_type: int = 0) -> None:
            self.FullName = full_name
            self.Name = name
            self.Path = os.path.dirname(full_name)
            self.Saved = True
            self.Type = doc_type
            self.Application = fake_app
            self.Paragraphs = types.SimpleNamespace(Count=1)
            self.Sections = types.SimpleNamespace(Count=1)
            self._hwnd = hwnd

    report_path = r"C:\Docs\Report.docx"
    normal_doc = FakeDoc(
        r"C:\Users\me\AppData\Roaming\Microsoft\Templates\Normal.dotm",
        "Normal.dotm",
        0,
        doc_type=1,
    )
    template_doc = FakeDoc(r"C:\Docs\Template.dotx", "Template.dotx", 34567)
    report_doc = FakeDoc(report_path, "Report.docx", 23456)
    rot_entries = {
        "Normal": normal_doc,
        "Template": template_doc,
        "Report": report_doc,
    }

    class FakeMoniker:
        def __init__(self, name: str) -> None:
            self.name = name

        def GetDisplayName(self, ctx: object, reserved: object) -> str:
            return self.name

    class FakeRot:
        def EnumRunning(self) -> list[FakeMoniker]:
            return [FakeMoniker(name) for name in rot_entries]

        def GetObject(self, moniker: FakeMoniker) -> object:
            return rot_entries[moniker.name]

    monkeypatch.setattr(connect.pythoncom, "GetRunningObjectTable", lambda: FakeRot())
    monkeypatch.setattr(connect.pythoncom, "CreateBindCtx", lambda reserved: object())
    monkeypatch.setattr(
        connect.pythoncom,
        "GetActiveObject",
        lambda progid: (_ for _ in ()).throw(Exception("inactive")),
    )
    monkeypatch.setattr(connect, "_as_dispatch", lambda unk: unk)
    monkeypatch.setattr(connect, "_doc_root_hwnd", lambda doc: int(doc._hwnd))
    monkeypatch.setattr(connect, "hwnd_pid", lambda hwnd: 4000 + int(hwnd))
    monkeypatch.setattr(connect, "z_order_of", lambda hwnd: 0)
    monkeypatch.setattr(connect, "root_hwnd", lambda hwnd: int(hwnd))

    found = connect._discover()
    assert len(found) == 1
    info, app, doc = found[0]
    assert app is fake_app
    assert doc is report_doc
    assert info["full_name"] == report_path
    assert info["kind"] == "word"
    assert info["hwnd"] == 23456
    assert json.loads(info["key"]) == [os.path.normcase(report_path)]
