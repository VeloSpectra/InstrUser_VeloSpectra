# SPDX-License-Identifier: GPL-3.0-only
import unittest
from velo import vision


class EnglishOptionTests(unittest.TestCase):
    def test_multiword_rows(self):
        tokens = [("Current", (54, 22, 50, 14), .95),
                  ("Persistent", (1, 20, 50, 14), .85),
                  ("Direct", (1, 40, 36, 14), .90),
                  ("Current", (40, 40, 50, 14), .92)]
        rows = vision.option_rows(tokens)
        self.assertEqual([row[0] for row in rows], ["Persistent Current", "Direct Current"])
        self.assertEqual(rows[0][1:], ((1,20,103,16), .85))

    def test_separate_options(self):
        rows = vision.option_rows([("10", (0,0,16,13), .98), ("100", (0,18,24,13), .95),
                                   ("Other", (84,1,33,13), .85)])
        self.assertEqual(len(rows), 3)
