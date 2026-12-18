# SPDX-License-Identifier: GPL-3.0-only
"""Assets shared by the Windows bundle and the source archive."""

FRONTEND = (
    "index.html", "locales/en-US.json", "locales/offline.js", "locales/zh-CN.json", "localize.js", "flow_editor.css", "flow_editor.js", "object_manager.js",
    "object_tools.css", "object_tools.js", "workbench.js", "img/favicon.png",
    "legal/LICENSE.txt", "legal/THIRD_PARTY_NOTICES.zh-CN.txt", "legal/THIRD_PARTY_NOTICES.txt",
    "lib/Drawflow-LICENSE.txt", "lib/drawflow.min.css", "lib/drawflow.min.js",
)


def frontend_files(root):
    for name in FRONTEND:
        asset = root / "frontend" / name
        if not asset.is_file() or asset.resolve() != asset.absolute():
            raise ValueError(f"Missing or linked frontend asset: {asset}")
        yield asset
