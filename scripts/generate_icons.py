import os
from PIL import Image, ImageDraw

BASE_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SRC_PATH = os.path.join(BASE_DIR, "game-icon.jpeg")
RES_ROOT = os.path.join(BASE_DIR, "android", "app", "src", "main", "res")
IOS_ICON_PATH = os.path.join(
    BASE_DIR,
    "ios",
    "App",
    "App",
    "Assets.xcassets",
    "AppIcon.appiconset",
    "AppIcon-512@2x.png",
)


def make_round(im: Image.Image) -> Image.Image:
    size = im.size[0]
    mask = Image.new("L", (size * 4, size * 4), 0)
    draw = ImageDraw.Draw(mask)
    draw.ellipse((0, 0, size * 4 - 1, size * 4 - 1), fill=255)
    mask = mask.resize((size, size), Image.Resampling.LANCZOS)
    out = Image.new("RGBA", (size, size), (0, 0, 0, 0))
    out.paste(im, (0, 0), mask)
    return out


def make_foreground(im: Image.Image, size: int, bg_rgba: tuple) -> Image.Image:
    # Center the full icon inside the 72dp safe zone of the 108dp adaptive icon canvas
    canvas = Image.new("RGBA", (size, size), bg_rgba)
    inner = int(round(size * 0.72))
    resized = im.resize((inner, inner), Image.Resampling.LANCZOS)
    offset = (size - inner) // 2
    canvas.paste(resized, (offset, offset), resized)
    return canvas


def main():
    img = Image.open(SRC_PATH).convert("RGBA")
    w, h = img.size
    if w != h:
        side = min(w, h)
        left = (w - side) // 2
        top = (h - side) // 2
        img = img.crop((left, top, left + side, top + side))
        w, h = img.size

    corners = [
        img.getpixel((10, 10)),
        img.getpixel((w - 10, 10)),
        img.getpixel((10, h - 10)),
        img.getpixel((w - 10, h - 10)),
    ]
    avg_r = sum(c[0] for c in corners) // 4
    avg_g = sum(c[1] for c in corners) // 4
    avg_b = sum(c[2] for c in corners) // 4
    bg_hex = f"#{avg_r:02X}{avg_g:02X}{avg_b:02X}"
    bg_rgba = (avg_r, avg_g, avg_b, 255)

    densities = {
        "mdpi": (48, 108),
        "hdpi": (72, 162),
        "xhdpi": (96, 216),
        "xxhdpi": (144, 324),
        "xxxhdpi": (192, 432),
    }

    for density, (icon_sz, fg_sz) in densities.items():
        out_dir = os.path.join(RES_ROOT, f"mipmap-{density}")
        os.makedirs(out_dir, exist_ok=True)
        sq = img.resize((icon_sz, icon_sz), Image.Resampling.LANCZOS)
        sq.save(os.path.join(out_dir, "ic_launcher.png"), "PNG")
        make_round(sq).save(os.path.join(out_dir, "ic_launcher_round.png"), "PNG")
        make_foreground(img, fg_sz, bg_rgba).save(
            os.path.join(out_dir, "ic_launcher_foreground.png"), "PNG"
        )
        print(f"Generated mipmap-{density}: launcher={icon_sz}px, fg={fg_sz}px")

    bg_xml_path = os.path.join(RES_ROOT, "values", "ic_launcher_background.xml")
    with open(bg_xml_path, "w", encoding="utf-8") as f:
        f.write(
            f'<?xml version="1.0" encoding="utf-8"?>\n'
            f"<resources>\n"
            f'    <color name="ic_launcher_background">{bg_hex}</color>\n'
            f"</resources>\n"
        )
    print(f"Updated ic_launcher_background.xml -> {bg_hex}")

    if os.path.exists(os.path.dirname(IOS_ICON_PATH)):
        img.convert("RGB").resize((1024, 1024), Image.Resampling.LANCZOS).save(
            IOS_ICON_PATH, "PNG"
        )
        print("Updated iOS AppIcon-512@2x.png (1024x1024)")


if __name__ == "__main__":
    main()
