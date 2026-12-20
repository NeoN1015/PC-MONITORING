"""NeoN's pixel duck, the same drawing as the portfolio's logo (portfolio/src/components/Ornament.jsx)."""
import re
from pathlib import Path

from PIL import Image, ImageDraw

INK = 'M10 1h3v1h-3zM15 1h2v1h-2zM10 2h1v1h-1zM13 2h2v1h-2zM16 2h1v1h-1zM9 3h1v1h-1zM17 3h1v1h-1zM4 4h5v1h-5zM18 4h1v1h-1zM3 5h1v1h-1zM9 5h1v1h-1zM18 5h1v1h-1zM2 6h1v1h-1zM10 6h1v1h-1zM18 6h1v1h-1zM2 7h1v1h-1zM10 7h1v1h-1zM18 7h1v1h-1zM2 8h1v1h-1zM18 8h1v1h-1zM2 9h4v1h-4zM18 9h1v1h-1zM2 10h1v1h-1zM6 10h1v1h-1zM18 10h1v1h-1zM1 11h1v1h-1zM6 11h4v1h-4zM18 11h1v1h-1zM1 12h1v1h-1zM6 12h4v1h-4zM18 12h1v1h-1zM1 13h1v1h-1zM5 13h1v1h-1zM18 13h1v1h-1zM1 14h4v1h-4zM17 14h1v1h-1zM1 15h1v1h-1zM17 15h1v1h-1zM1 16h1v1h-1zM16 16h1v1h-1zM2 17h1v1h-1zM15 17h1v1h-1zM2 18h1v1h-1zM14 18h1v1h-1zM3 19h2v1h-2zM12 19h2v1h-2zM5 20h7v1h-7z'
BODY = 'M11 2h2v1h-2zM15 2h1v1h-1zM10 3h7v1h-7zM9 4h9v1h-9zM4 5h5v1h-5zM10 5h8v1h-8zM3 6h7v1h-7zM11 6h7v1h-7zM3 7h7v1h-7zM11 7h7v1h-7zM3 8h15v1h-15zM6 9h2v1h-2zM9 9h9v1h-9zM3 10h3v1h-3zM7 10h11v1h-11zM2 11h4v1h-4zM10 11h8v1h-8zM2 12h4v1h-4zM10 12h8v1h-8zM2 13h3v1h-3zM6 13h12v1h-12zM5 14h12v1h-12zM2 15h15v1h-15zM2 16h14v1h-14zM3 17h12v1h-12zM3 18h11v1h-11zM5 19h7v1h-7z'
EYE = [(8, 9, 1)]
W, H = 19, 21  # the drawing spans x 1..19, y 1..20


def rects(path):
    """Each 'Mx yhw...' run is a one-pixel-tall row: (x, y, width)."""
    return [(int(x), int(y), int(w)) for x, y, w in re.findall(r"M(\d+) (\d+)h(\d+)", path)]


LAYERS = (("body", rects(BODY)), ("ink", rects(INK)), ("eye", EYE))


def draw_duck(cv, x, y, px, body, ink, eye):
    """Draw on a Tk canvas with its top-left at (x, y), each duck pixel px screen pixels."""
    cols = {"body": body, "ink": ink, "eye": eye}
    for layer, rs in LAYERS:
        for rx, ry, rw in rs:
            cv.create_rectangle(x + (rx - 1) * px, y + (ry - 1) * px, x + (rx - 1 + rw) * px, y + ry * px,
                                fill=cols[layer], outline="")


def duck_image(size, body="#f3ece8", ink="#0b0707", eye="#e1252f"):
    """A square RGBA image, the duck centred with crisp pixels (scaled up with no smoothing)."""
    base = Image.new("RGBA", (H + 1, H + 1), (0, 0, 0, 0))
    d = ImageDraw.Draw(base)
    cols = {"body": body, "ink": ink, "eye": eye}
    ox = 1 + (H - W) // 2 - 1
    for layer, rs in LAYERS:
        for rx, ry, rw in rs:
            d.rectangle((ox + rx, ry, ox + rx + rw - 1, ry), fill=cols[layer])
    n = max(size // base.width, 1)
    big = base.resize((base.width * n, base.height * n), Image.NEAREST)
    return big if big.width == size else big.resize((size, size), Image.LANCZOS)


def write_ico(path):
    """The app icon: the portfolio favicon's colours (white body, black outline, red eye)."""
    path = Path(path)
    sizes = [16, 24, 32, 48, 64, 128, 256]
    imgs = [duck_image(s) for s in sizes]
    imgs[-1].save(path, sizes=[(s, s) for s in sizes], append_images=imgs[:-1])
    return path
