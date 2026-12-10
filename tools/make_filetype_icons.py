"""Draw the .flow and .omb file icons from the OfficeMind logo.

Run from the project root:  python tools/make_filetype_icons.py
Writes assets/filetypes/flow.ico and assets/filetypes/omb.ico (and PNG previews).
"""
from pathlib import Path

from PIL import Image, ImageDraw, ImageFilter, ImageFont

ASSETS = Path(__file__).resolve().parents[1] / "assets"
LOGO = Image.open(ASSETS / "officemind.ico").convert("RGBA")
SIZES = [16, 24, 32, 48, 64, 128, 256]
S = 1024  # draw large, then downsample for clean edges


def font(size: int):
    for name in ("arialbd.ttf", "Arial Bold.ttf", "DejaVuSans-Bold.ttf", "LiberationSans-Bold.ttf"):
        try:
            return ImageFont.truetype(name, size)
        except OSError:
            continue
    return ImageFont.load_default()


def page(tag: str, accent: tuple) -> Image.Image:
    img = Image.new("RGBA", (S, S), (0, 0, 0, 0))
    shadow = Image.new("RGBA", (S, S), (0, 0, 0, 0))
    left, top, right, bottom, fold = 150, 60, 874, 964, 230
    outline = [(left, top), (right - fold, top), (right, top + fold), (right, bottom), (left, bottom)]
    ImageDraw.Draw(shadow).polygon([(x + 0, y + 14) for x, y in outline], fill=(0, 0, 0, 70))
    img.alpha_composite(shadow.filter(ImageFilter.GaussianBlur(14)))
    d = ImageDraw.Draw(img)
    d.polygon(outline, fill=(250, 250, 252, 255), outline=(205, 208, 216, 255), width=10)
    d.polygon([(right - fold, top), (right - fold, top + fold), (right, top + fold)],
              fill=(226, 229, 236, 255), outline=(205, 208, 216, 255), width=10)
    logo = LOGO.resize((330, 330), Image.LANCZOS)
    img.alpha_composite(logo, (left + 90, top + 190))
    band = (left, bottom - 250, right, bottom)
    d.rectangle(band, fill=accent)
    f = font(150)
    box = d.textbbox((0, 0), tag, font=f)
    d.text(((left + right - (box[2] - box[0])) / 2 - box[0],
            bottom - 125 - (box[3] - box[1]) / 2 - box[1]), tag, font=f, fill=(255, 255, 255, 255))
    return img


def save(name: str, tag: str, accent: tuple) -> None:
    big = page(tag, accent)
    out = ASSETS / "filetypes"
    big.resize((256, 256), Image.LANCZOS).save(out / f"{name}.png")
    big.save(out / f"{name}.ico", sizes=[(s, s) for s in SIZES])


if __name__ == "__main__":
    (ASSETS / "filetypes").mkdir(exist_ok=True)
    save("flow", "FLOW", (255, 99, 105, 255))
    save("omb", "BACKUP", (37, 99, 235, 255))
    print("written to", ASSETS / "filetypes")
