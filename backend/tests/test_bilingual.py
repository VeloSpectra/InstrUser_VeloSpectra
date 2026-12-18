# SPDX-License-Identifier: GPL-3.0-only
import json
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase, mock

from velo import i18n
from velo.engine import Engine
from tools.languages import generate


class LanguageTests(TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.path = Path(tmp.name) / "prefs" / "language.json"
        for patch in [mock.patch.object(i18n, "preference_path", return_value=self.path),
                      mock.patch.object(i18n, "system_language", return_value="en-US"),
                      mock.patch.object(i18n, "_choice", "auto"),
                      mock.patch.object(i18n, "_language", "zh-CN")]:
            patch.start()
            self.addCleanup(patch.stop)

    def test_catalogs(self):
        generate(check=True)
        self.assertEqual(i18n.english("全局设置"), "Settings")
        self.assertEqual(i18n.display("全局设置"), "全局设置")

    def test_explicit_choice_persists(self):
        self.assertEqual(i18n.initialize(), {"choice":"auto","language":"en-US"})
        i18n.save("zh-CN")
        self.assertEqual(i18n.initialize()["language"], "zh-CN")
        self.assertEqual(json.loads(self.path.read_text()), {"choice":"zh-CN"})
        i18n.save("en-US")
        self.assertEqual(i18n.display("全局设置"), "Settings")
        with mock.patch.object(i18n, "system_language", return_value="zh-CN"):
            self.assertEqual(i18n.initialize()["language"], "en-US")
            self.assertEqual(i18n.save("auto")["language"], "zh-CN")

    def test_bad_preference_recovers(self):
        self.path.parent.mkdir()
        for value in ["{", "[]", '{"choice":"es-ES"}', '{"choice":[]}']:
            self.path.write_text(value)
            self.assertEqual(i18n.initialize()["choice"], "auto")
        with self.assertRaises(ValueError):
            i18n.save("es-ES")

    def test_failed_write_leaves_last_choice(self):
        i18n.save("zh-CN")
        with mock.patch("os.replace", side_effect=PermissionError):
            with self.assertRaises(PermissionError):
                i18n.save("en-US")
        self.assertEqual(i18n.status()["language"], "zh-CN")
        self.assertEqual(list(self.path.parent.iterdir()), [self.path])
        self.assertEqual(i18n.initialize()["choice"], "zh-CN")

    def test_register_value_is_never_translated(self):
        model = mock.Mock(reg_names={"r":"光谱仪 A"},regs={"r":"保存"})
        for lang, heading in [("en-US","[Registers]"),("zh-CN","【寄存器】")]:
            i18n.save(lang)
            text = Engine._register_lines(model, {"regList":["r"]})
            self.assertEqual(text[0], heading)
            self.assertIn("光谱仪 A",text[1])
            self.assertIn("保存",text[1])

