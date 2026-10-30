"""Cut background from horse run frames (white / pale blue studio)."""
from __future__ import annotations

from collections import deque
from pathlib import Path

from PIL import Image

ROOT = Path(__file__).resolve().parents[1]
ASSETS = ROOT / "src" / "assets"


def cutout(src: Path, out: Path) -> None:
    im = Image.open(src).convert("RGBA")
    w, h = im.size
    arr = im.load()

    border: list[tuple[int, int, int]] = []
    for x in range(0, w, 4):
        for y in (0, 1, 2, 3, h - 4, h - 3, h - 2, h - 1):
            border.append(arr[x, y][:3])
    for y in range(0, h, 4):
        for x in (0, 1, 2, 3, w - 4, w - 3, w - 2, w - 1):
            border.append(arr[x, y][:3])
    border.sort(key=lambda c: sum(c), reverse=True)
    border = border[: max(1, len(border) // 2)]
    br = sum(c[0] for c in border) / len(border)
    bg = sum(c[1] for c in border) / len(border)
    bb = sum(c[2] for c in border) / len(border)

    def is_emissive_cyan(r: int, g: int, b: int) -> bool:
        sat = max(r, g, b) - min(r, g, b)
        return r < 160 and g > 160 and b > 170 and sat > 40 and (g + b) / 2 - r > 40

    def is_bg(r: int, g: int, b: int) -> bool:
        if is_emissive_cyan(r, g, b):
            return False
        avg = (r + g + b) / 3.0
        sat = max(r, g, b) - min(r, g, b)
        blue_bias = b - r
        d = ((r - br) ** 2 + (g - bg) ** 2 + (b - bb) ** 2) ** 0.5
        # pure / near white studio
        if avg > 235 and sat < 18:
            return True
        if avg > 220 and sat < 25 and blue_bias < 20:
            return True
        if d < 55:
            return True
        if avg > 125 and blue_bias > 10 and sat <= 58 and b >= g - 10:
            return True
        if avg > 155 and blue_bias > 5 and sat <= 45:
            return True
        if avg > 175 and blue_bias > 2 and sat <= 35:
            return True
        # checkerboard gray cells sometimes baked in
        if 170 < avg < 210 and sat < 12:
            return True
        return False

    cleared = 0
    for y in range(h):
        for x in range(w):
            r, g, b, a = arr[x, y]
            if a and is_bg(r, g, b):
                arr[x, y] = (0, 0, 0, 0)
                cleared += 1

    ring = 12
    for y in range(h):
        for x in range(w):
            if x >= ring and y >= ring and x < w - ring and y < h - ring:
                continue
            r, g, b, a = arr[x, y]
            if a == 0 or is_emissive_cyan(r, g, b):
                continue
            avg = (r + g + b) / 3.0
            blue_bias = b - r
            sat = max(r, g, b) - min(r, g, b)
            if is_bg(r, g, b) or (avg > 110 and blue_bias > 4 and sat <= 60) or (avg > 200 and sat < 30):
                arr[x, y] = (0, 0, 0, 0)

    for _ in range(3):
        kills: list[tuple[int, int]] = []
        for y in range(h):
            for x in range(w):
                r, g, b, a = arr[x, y]
                if a == 0 or is_emissive_cyan(r, g, b):
                    continue
                near = any(
                    0 <= nx < w and 0 <= ny < h and arr[nx, ny][3] == 0
                    for nx, ny in ((x - 1, y), (x + 1, y), (x, y - 1), (x, y + 1))
                )
                if near and (is_bg(r, g, b) or ((r + g + b) / 3 > 150 and max(r, g, b) - min(r, g, b) < 45 and (b - r) >= 0)):
                    kills.append((x, y))
        for x, y in kills:
            arr[x, y] = (0, 0, 0, 0)

    # soft floor / shadow under feet
    q: deque[tuple[int, int]] = deque()
    seen = [[False] * w for _ in range(h)]
    for y in range(int(h * 0.7), h):
        for x in range(w):
            if arr[x, y][3] != 0:
                continue
            for nx, ny in ((x - 1, y), (x + 1, y), (x, y - 1), (x, y + 1)):
                if 0 <= nx < w and 0 <= ny < h and not seen[ny][nx]:
                    nr, ng, nb, na = arr[nx, ny]
                    if not na:
                        continue
                    avg = (nr + ng + nb) / 3
                    sat = max(nr, ng, nb) - min(nr, ng, nb)
                    if 30 < avg < 160 and sat < 30:
                        seen[ny][nx] = True
                        q.append((nx, ny))
    while q:
        x, y = q.popleft()
        r, g, b, _a = arr[x, y]
        if is_emissive_cyan(r, g, b):
            continue
        avg = (r + g + b) / 3
        sat = max(r, g, b) - min(r, g, b)
        if not (30 < avg < 165 and sat < 32 and y > h * 0.65):
            continue
        arr[x, y] = (0, 0, 0, 0)
        for nx, ny in ((x - 1, y), (x + 1, y), (x, y - 1), (x, y + 1)):
            if 0 <= nx < w and 0 <= ny < h and not seen[ny][nx]:
                nr, ng, nb, na = arr[nx, ny]
                if not na:
                    continue
                navg = (nr + ng + nb) / 3
                nsat = max(nr, ng, nb) - min(nr, ng, nb)
                if 30 < navg < 165 and nsat < 32 and ny > h * 0.65:
                    seen[ny][nx] = True
                    q.append((nx, ny))

    bbox = im.getbbox()
    if bbox:
        l, t, r, btm = bbox
        im = im.crop((max(0, l - 2), max(0, t - 2), min(w, r + 2), min(h, btm + 2)))
    # normalize canvas for smoother frame swap
    im.thumbnail((512, 512), Image.Resampling.LANCZOS)
    canvas = Image.new("RGBA", (512, 512), (0, 0, 0, 0))
    ox = (512 - im.size[0]) // 2
    oy = 512 - im.size[1] - 8
    canvas.paste(im, (ox, max(0, oy)), im)
    out.parent.mkdir(parents=True, exist_ok=True)
    canvas.save(out, "PNG")
    corners = [canvas.getpixel((2, 2)), canvas.getpixel((509, 2))]
    print(src.name, "->", out.name, "cleared~", cleared, "corners", corners)


def main() -> None:
    for i in range(1, 5):
        raw = ASSETS / f"horse-run-{i}-raw.png"
        if not raw.exists():
            print("missing", raw)
            continue
        cutout(raw, ASSETS / f"horse-run-{i}.png")


if __name__ == "__main__":
    main()
