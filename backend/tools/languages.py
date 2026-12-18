# SPDX-License-Identifier: GPL-3.0-only
"""Check the two catalogs and refresh the file:// fallback used by the standalone editor."""
from pathlib import Path
import json
import sys


def generate(check=False):
    folder = Path(__file__).resolve().parents[2] / "frontend/locales"
    files = {code: json.loads((folder / (code + ".json")).read_text(encoding="utf8"))
             for code in ("zh-CN", "en-US")}
    if files["zh-CN"].keys() != files["en-US"].keys():
        raise ValueError("Language files must have matching keys")
    if not all(isinstance(s, str) and s.strip() for table in files.values() for s in table.values()):
        raise ValueError("Missing translation")
    # No browser fetch is needed when an editor is opened directly from disk.
    data = {v: files["en-US"][k] for k,v in files["zh-CN"].items()}
    result = ("// Generated from zh-CN.json and en-US.json by backend/tools/languages.py\n"
              "window.offlineTranslations=" + json.dumps(data, ensure_ascii=False, separators=(",",":")) + ";\n")
    asset = folder / "offline.js"
    if check:
        if asset.read_text(encoding="utf8") != result:
            raise ValueError("Run backend/tools/languages.py to refresh the offline catalog")
    else:
        asset.write_text(result,encoding="utf8",newline="\n")
    print(len(data), "bilingual messages")


if __name__ == "__main__":
    generate("--check" in sys.argv)

