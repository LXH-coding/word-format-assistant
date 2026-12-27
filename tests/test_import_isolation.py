from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path


def test_import_ooxml_batch_pipeline_does_not_load_com() -> None:
    script = (
        "import json\n"
        "import sys\n"
        "import app.engine.plan\n"
        "import app.engine.apply_file\n"
        "print(json.dumps({\n"
        "    'pythoncom': 'pythoncom' in sys.modules,\n"
        "    'win32com': any(m == 'win32com' or m.startswith('win32com.') for m in sys.modules),\n"
        "    'app_com_connect': 'app.com.connect' in sys.modules,\n"
        "    'app_com_doc': 'app.com.doc' in sys.modules,\n"
        "}))\n"
    )
    env = dict(os.environ)
    env["PYTHONIOENCODING"] = "utf-8"
    result = subprocess.run(
        [sys.executable, "-c", script],
        cwd=str(Path(__file__).resolve().parent.parent),
        env=env,
        capture_output=True,
        text=True,
        encoding="utf-8",
        timeout=30,
        check=True,
    )
    payload = json.loads(result.stdout.strip().splitlines()[-1])
    assert payload == {
        "pythoncom": False,
        "win32com": False,
        "app_com_connect": False,
        "app_com_doc": False,
    }
