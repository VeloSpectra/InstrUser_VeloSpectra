"""按钮带键盘焦点框时的补充定位。只用合成图，不操作窗口。"""
import os
import sys
import unittest

import cv2
import numpy as np

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
from velo import vision  # noqa: E402


def button(text, focus=False):
    img = np.full((30, 110, 3), 240, np.uint8)
    cv2.putText(img, text, (22, 21), cv2.FONT_HERSHEY_SIMPLEX, .6, (0, 0, 0), 1, cv2.LINE_AA)
    if focus:
        for x in range(4, 106, 2):
            img[4, x] = img[25, x] = 0
        for y in range(4, 26, 2):
            img[y, 4] = img[y, 105] = 0
    return img


def page(*buttons):
    screen = np.full((90, 400, 3), 240, np.uint8)
    for i, b in enumerate(buttons):
        screen[30:60, 10+125*i:120+125*i] = b
    return screen


class FocusFrame(unittest.TestCase):
    def test_focused_button_is_found_at_same_place(self):
        tpl = button("Single")
        screen = page(button("Start"), button("Single", True), button("Stop"))
        self.assertLess(vision.match_multiscale(screen, tpl, .89)[0], .89)
        self.assertEqual(vision.focus_variant(screen, tpl, .89), (135, 30, 110, 30))

    def test_template_taken_with_focus(self):
        screen = page(button("Start"), button("Single"), button("Stop"))
        self.assertEqual(vision.focus_variant(screen, button("Single", True), .89), (135, 30, 110, 30))

    def test_other_text_or_partial_line_is_rejected(self):
        tpl = button("Single")
        self.assertIsNone(vision.focus_variant(page(button("Start", True), button("Stop")), tpl, .89))
        underlined = button("Single")
        underlined[25, 4:106] = 0
        self.assertFalse(vision.framed_patch(page(underlined), tpl, (10, 30, 110, 30)))
        changed = button("Singles", True)
        self.assertFalse(vision.framed_patch(page(changed), tpl, (10, 30, 110, 30)))


if __name__ == "__main__":
    unittest.main()
