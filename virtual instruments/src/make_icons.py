"""给每个模拟仪器生成一个简单图标（彩色圆角方块 + 字母），放在 icons\。"""
import os

from PIL import Image, ImageDraw, ImageFont

ICONS = {"spectrometer": ("#0050c8", "S"), "beam_profiler": ("#18c0d8", "B"), "motion_stage": ("#1f4e79", "M"),
         "cryo_stage": ("#f2a541", "C"), "magnet": ("#6750a4", "H")}
os.makedirs("icons", exist_ok=True)
try:
    font = ImageFont.truetype("arialbd.ttf", 150)
except OSError:
    font = ImageFont.load_default()
for name, (color, ch) in ICONS.items():
    im = Image.new("RGBA", (256, 256), (0, 0, 0, 0))
    d = ImageDraw.Draw(im)
    d.rounded_rectangle((8, 8, 248, 248), radius=48, fill=color)
    d.text((128, 132), ch, fill="white", font=font, anchor="mm")
    im.save(os.path.join("icons", name + ".ico"), sizes=[(16, 16), (32, 32), (48, 48), (64, 64), (256, 256)])
print("icons ok")
