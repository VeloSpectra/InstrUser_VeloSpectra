# SPDX-License-Identifier: GPL-3.0-only
"""One application language per Windows user, independent of project data."""
import ctypes
from functools import lru_cache
import json
import os
from pathlib import Path
import re
import sys
import tempfile
import threading

from .product import APP_NAME

CHOICES = ("auto", "zh-CN", "en-US")
_LOCK = threading.RLock()
_choice = "auto"
_language = "zh-CN"  # deterministic when the engine is imported for offline tests
_HAN = re.compile(r"[\u3400-\u9fff]+")
_PART = re.compile(r"[\u3400-\u9fff]+(?:[，；。！？][\u3400-\u9fff]+)*")
_MARKS = str.maketrans("，。！？：；（）、「」【】", ",.!?:;(),“”[]")


def preference_path():
    return Path(os.environ.get("LOCALAPPDATA") or Path.home()) / APP_NAME / "language.json"


def system_language():
    try:
        return "zh-CN" if (ctypes.windll.kernel32.GetUserDefaultUILanguage() & 0x3ff) == 4 else "en-US"
    except (OSError, AttributeError):
        return "zh-CN"


def status():
    with _LOCK:
        return {"choice": _choice, "language": _language}


def _activate(choice):
    global _choice, _language
    _choice = choice
    _language = system_language() if choice == "auto" else choice
    return status()


def initialize():
    with _LOCK:
        try:
            saved = json.loads(preference_path().read_text(encoding="utf8"))["choice"]
        except (OSError, ValueError, TypeError, KeyError):
            saved = "auto"
        return _activate(saved if saved in CHOICES else "auto")


def save(choice):
    if choice not in CHOICES:
        raise ValueError("Unsupported language")
    with _LOCK:
        path = preference_path()
        path.parent.mkdir(exist_ok=True, parents=True)
        tmp = tempfile.NamedTemporaryFile(mode="w", dir=path.parent, encoding="utf8", delete=False)
        try:
            with tmp:
                json.dump({"choice": choice}, tmp)
            os.replace(tmp.name, path)
        finally:
            Path(tmp.name).unlink(missing_ok=True)
        return _activate(choice)


def select(chinese, english):
    return english if _language == "en-US" else chinese


@lru_cache(maxsize=1)
def catalog():
    folder = Path(getattr(sys, "_MEIPASS", Path(__file__).resolve().parents[2])) / "frontend/locales"
    zh, en = (json.loads((folder / (lang + ".json")).read_text(encoding="utf8")) for lang in CHOICES[1:])
    return {text: en[key] for key, text in zh.items() if key in en}


def english(message):
    """Translate system text only. Never use this to transform a config or a measurement."""
    if not isinstance(message, str) or not _HAN.search(message):
        return message
    terms = catalog()
    if message in terms:
        return terms[message]

    def render(m):
        v = terms.get(m[0]) or _HAN.sub(lambda a: terms.get(a[0], a[0]), m[0])
        a, b = m.span()
        if a and message[a-1].isascii() and message[a-1].isalnum():
            v = " " + v
        if b < len(message) and message[b].isascii() and message[b].isalnum():
            v += " "
        return v

    return re.sub(r"([,;:!?])(?=[A-Za-z])", r"\1 ", _PART.sub(render, message).translate(_MARKS))


def display(message):
    return english(message) if _language == "en-US" else message

