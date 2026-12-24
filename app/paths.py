import os
from pathlib import Path

APP_DIR_NAME = "word-format-assistant"


def app_data_dir() -> Path:
    base = Path(os.environ.get("APPDATA") or Path.home() / "AppData" / "Roaming")
    return base / APP_DIR_NAME


def local_data_dir() -> Path:
    base = Path(os.environ.get("LOCALAPPDATA") or Path.home() / "AppData" / "Local")
    return base / APP_DIR_NAME


def settings_path() -> Path:
    return app_data_dir() / "settings.json"


def custom_presets_dir() -> Path:
    return app_data_dir() / "presets"


def logs_dir() -> Path:
    return app_data_dir() / "logs"


def backups_dir() -> Path:
    return local_data_dir() / "backups"


def ensure_dirs() -> None:
    for path in (app_data_dir(), custom_presets_dir(), logs_dir(), backups_dir()):
        path.mkdir(parents=True, exist_ok=True)
