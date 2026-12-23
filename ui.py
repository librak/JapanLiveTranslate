"""The language of the windows: Chinese when Windows is shown in Chinese, else English."""

import ctypes
import json
import os
from pathlib import Path

SETTINGS = Path(__file__).with_name("overlay.json")
CHINESE = (
    os.environ.get("JLT_UI")  # "zh" or "en", to try the other one
    or ("zh" if ctypes.windll.kernel32.GetUserDefaultUILanguage() & 0x3FF == 0x04 else "en")
) == "zh"
DEFAULT_TARGET = "zh-TW" if CHINESE else "en"


def say(zh, en):
    return zh if CHINESE else en


def load():
    try:
        return dict(json.loads(SETTINGS.read_text("utf-8")))
    except (OSError, ValueError, TypeError):
        return {}


def save(**changes):
    """Both windows keep their settings in one file: change only what is named."""
    SETTINGS.write_text(json.dumps({**load(), **changes}), "utf-8")
