# SPDX-License-Identifier: GPL-3.0-only
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from velo.product import APP_NAME, TITLE, LICENSE_ID, user_data_dir


class DistributionTests(unittest.TestCase):
    def test_reuse_existing_settings_without_copying(self):
        with tempfile.TemporaryDirectory() as temp, patch.dict("os.environ", LOCALAPPDATA=temp):
            legacy = Path(temp) / "VeloSpectra"
            current = Path(temp) / APP_NAME
            legacy.mkdir()
            self.assertEqual(Path(user_data_dir()), current)
            for name in ("smtp_pass.bin", "imap_pass.bin", "registers.sqlite3"):
                with self.subTest(name=name):
                    f = legacy / name
                    f.touch()
                    self.assertEqual(Path(user_data_dir()), legacy)
                    self.assertFalse(current.exists())
                    f.unlink()
            (legacy / "registers.sqlite3").touch()
            current.mkdir()
            (current / "registers.sqlite3").touch()
            self.assertEqual(Path(user_data_dir()), current)

    def test_about_and_license(self):
        root = Path(__file__).resolve().parents[2]
        ui = root / "frontend"
        html = (ui / "index.html").read_text(encoding="utf-8-sig")
        self.assertIn(f"<title>{TITLE}</title>", html)
        self.assertIn(LICENSE_ID, html)
        self.assertIn("aboutApp", html)
        for link, source in [("legal/LICENSE.txt", "LICENSE"),
                             ("legal/THIRD_PARTY_NOTICES.zh-CN.txt", "THIRD_PARTY_NOTICES.zh-CN.md"),
                             ("lib/Drawflow-LICENSE.txt", "frontend/lib/Drawflow-LICENSE.txt")]:
            self.assertIn(f'href="{link}"', html)
            self.assertEqual((ui / link).read_bytes(), (root / source).read_bytes())
        self.assertEqual((ui / "legal/THIRD_PARTY_NOTICES.txt").read_bytes(),
                         (root / "THIRD_PARTY_NOTICES.md").read_bytes())
        self.assertIn("Jero Soler", (ui / "lib/Drawflow-LICENSE.txt").read_text(encoding="utf8"))
        self.assertIn("END OF TERMS AND CONDITIONS", (root / "LICENSE").read_text(encoding="utf8"))

    def test_executable_metadata(self):
        base = Path(__file__).resolve().parents[1]
        self.assertIn(f"'{APP_NAME}.exe'", (base / "version_info.txt").read_text(encoding="utf8"))
        self.assertIn(f'#define AppName "{APP_NAME}"', (base / "installer.iss").read_text(encoding="utf-8-sig"))
        self.assertTrue((base / (APP_NAME + ".ico")).is_file())
