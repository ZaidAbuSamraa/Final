"""Draws the two synthetic reference images in data/samples (no third-party photos, so no licence questions).

Because we draw them, we know the ground truth (colours, printed text), which lets the evaluation score the vision model.
    python -m scripts.make_samples
"""
from __future__ import annotations

from PIL import Image, ImageDraw, ImageFilter

from app.imaging.creative import font, shape
from app.seed import DATA_DIR


def olive_oil() -> Image.Image:
    im = Image.new("RGB", (1024, 1024), "#efe6d2")
    d = ImageDraw.Draw(im)
    d.rectangle((0, 760, 1024, 1024), fill="#c9a77a")
    shadow = Image.new("L", im.size, 0)
    ImageDraw.Draw(shadow).ellipse((330, 850, 730, 920), fill=130)
    im.paste("#6b5334", mask=shadow.filter(ImageFilter.GaussianBlur(18)))
    d.rectangle((470, 120, 554, 180), fill="#b8892f")  # cap
    d.rectangle((478, 180, 546, 330), fill="#2f3d17")  # neck
    d.polygon([(478, 320), (546, 320), (640, 430), (384, 430)], fill="#2f3d17")
    d.rounded_rectangle((384, 420, 640, 890), 26, fill="#2f3d17")
    d.rounded_rectangle((402, 440, 424, 870), 10, fill="#4c5f2a")  # highlight
    d.rectangle((384, 520, 640, 780), fill="#fbf6e8")
    d.rectangle((384, 520, 640, 532), fill="#d9a441")
    d.text((512, 580), "ZAYTOUN", font=font(44), fill="#4a5d23", anchor="mm")
    d.text((512, 626), "VALLEY", font=font(34), fill="#4a5d23", anchor="mm")
    d.text((512, 680), shape("زيت زيتون بكر ممتاز", True), font=font(24), fill="#2b2b22", anchor="mm")
    d.text((512, 740), "500 ml", font=font(26), fill="#2b2b22", anchor="mm")
    for x, y in ((250, 860), (300, 900), (760, 880), (810, 850)):
        d.ellipse((x, y, x + 52, y + 40), fill="#5d7029")
    return im


def clinic_app() -> Image.Image:
    im = Image.new("RGB", (1024, 768), "#dfe9ec")
    d = ImageDraw.Draw(im)
    d.rounded_rectangle((60, 50, 964, 718), 18, fill="white")
    d.rounded_rectangle((60, 50, 964, 120), 18, fill="#0f4c5c")
    d.text((90, 85), "Rafeeq Desk", font=font(30), fill="white", anchor="lm")
    d.text((930, 85), "Monday", font=font(24), fill="white", anchor="rm")
    cols = ("Dr. A", "Dr. B", "Dr. C")
    for i, c in enumerate(cols):
        d.text((300 + i * 235, 155), c, font=font(24), fill="#12262b", anchor="mm")
    for r, t in enumerate(("09:00", "10:00", "11:00", "12:00", "13:00")):
        y = 190 + r * 102
        d.text((110, y + 45), t, font=font(22, bold=False), fill="#50656b", anchor="mm")
        d.line((180, y, 940, y), fill="#d5dfe2", width=2)
    for col, row, color, label in ((0, 0, "#fb8b24", "Booked"), (1, 1, "#0f4c5c", "Booked"), (2, 0, "#0f4c5c", "Booked"),
                                   (0, 2, "#0f4c5c", "Booked"), (1, 3, "#dcefe3", "Free slot"), (2, 2, "#dcefe3", "Free slot"),
                                   (0, 4, "#dcefe3", "Free slot"), (2, 4, "#fb8b24", "Booked")):
        x, y = 195 + col * 235, 196 + row * 102
        d.rounded_rectangle((x, y, x + 210, y + 88), 10, fill=color)
        d.text((x + 105, y + 44), label, font=font(22), fill="#12262b" if color == "#dcefe3" else "white", anchor="mm")
    return im


if __name__ == "__main__":
    out = DATA_DIR / "samples"
    out.mkdir(exist_ok=True)
    olive_oil().save(out / "olive-oil.png", optimize=True)
    clinic_app().save(out / "clinic-app.png", optimize=True)
    print("wrote", *(p.name for p in out.glob("*.png")))
