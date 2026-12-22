"""توليد أيقونة Sona Windows: موجة صوت ملونة على خلفية غامقة.
أيقونة أصلية من عندنا، مش نسخ أيقونة Sona الأندرويد."""
import math
import os

from PIL import Image, ImageDraw

SIZE = 512
COLORS = [(24, 119, 242), (0, 200, 255), (120, 80, 255),
          (255, 80, 160), (255, 150, 40)]


def lerp(a, b, t):
    return tuple(int(a[i] + (b[i] - a[i]) * t) for i in range(3))


def gradient_color(t):
    seg = t * (len(COLORS) - 1)
    i = min(int(seg), len(COLORS) - 2)
    return lerp(COLORS[i], COLORS[i + 1], seg - i)


def make():
    img = Image.new("RGBA", (SIZE, SIZE), (0, 0, 0, 0))
    d = ImageDraw.Draw(img)
    d.rounded_rectangle([8, 8, SIZE - 8, SIZE - 8], radius=110,
                        fill=(18, 18, 26, 255))
    bars = 9
    margin = 86
    slot = (SIZE - 2 * margin) / bars
    bar_w = slot * 0.58
    for i in range(bars):
        t = i / (bars - 1)
        h = 90 + 250 * abs(math.sin(t * math.pi * 1.15)) ** 1.2
        x = margin + i * slot + (slot - bar_w) / 2
        y = (SIZE - h) / 2
        d.rounded_rectangle([x, y, x + bar_w, y + h],
                            radius=bar_w / 2, fill=gradient_color(t) + (255,))
    return img


if __name__ == "__main__":
    here = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    assets = os.path.join(here, "assets")
    os.makedirs(assets, exist_ok=True)
    img = make()
    img.save(os.path.join(assets, "icon.png"))
    img.save(os.path.join(assets, "icon.ico"),
             sizes=[(16, 16), (32, 32), (48, 48), (64, 64),
                    (128, 128), (256, 256)])
    print("icon written to", assets)
