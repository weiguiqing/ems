"""Cut studio sky background from anime horse (global sky key + edge refine)."""
from __future__ import annotations

from collections import deque
from pathlib import Path

from PIL import Image

ROOT = Path(__file__).resolve().parents[1]
SRC = ROOT / "src" / "assets" / "horse-anime-src.png"
OUT = ROOT / "src" / "assets" / "horse-anime.png"
FALLBACK = Path(
    r"C:\Users\Administrator\.cursor\projects\e\assets"
    r"\c__Users_Administrator_AppData_Roaming_Cursor_User_workspaceStorage"
    r"_b3b2d0882b368fc20ee5dfa57c5fd95f_images_image-3a74dc7f-1c50-4733-a372-7ef2eedea140.png"
)


def main() -> None:
    src = SRC if SRC.exists() else FALLBACK
    im = Image.open(src).convert("RGBA")
    w, h = im.size
    arr = im.load()

    border: list[tuple[int, int, int]] = []
    for x in range(0, w, 2):
        for y in (0, 1, 2, 3, h - 4, h - 3, h - 2, h - 1):
            border.append(arr[x, y][:3])
    for y in range(0, h, 2):
        for x in (0, 1, 2, 3, w - 4, w - 3, w - 2, w - 1):
            border.append(arr[x, y][:3])
    border.sort(key=lambda c: sum(c), reverse=True)
    border = border[: max(1, len(border) // 2)]
    br = sum(c[0] for c in border) / len(border)
    bg = sum(c[1] for c in border) / len(border)
    bb = sum(c[2] for c in border) / len(border)
    print(f"sky ~ ({br:.0f},{bg:.0f},{bb:.0f})")

    def is_emissive_cyan(r: int, g: int, b: int) -> bool:
        sat = max(r, g, b) - min(r, g, b)
        return r < 150 and g > 170 and b > 180 and sat > 45 and (g + b) / 2 - r > 45

    def is_armor_white(r: int, g: int, b: int) -> bool:
        avg = (r + g + b) / 3.0
        sat = max(r, g, b) - min(r, g, b)
        # true armor is neutral; reject blue-tinted studio wash
        return avg > 200 and sat < 28 and (b - r) < 8

    def is_sky(r: int, g: int, b: int) -> bool:
        if is_emissive_cyan(r, g, b) or is_armor_white(r, g, b):
            return False
        avg = (r + g + b) / 3.0
        sat = max(r, g, b) - min(r, g, b)
        blue_bias = b - r
        d = ((r - br) ** 2 + (g - bg) ** 2 + (b - bb) ** 2) ** 0.5
        if d < 52:
            return True
        if avg > 125 and blue_bias > 12 and sat <= 58 and b >= g - 10:
            return True
        if avg > 155 and blue_bias > 6 and sat <= 45:
            return True
        if avg > 175 and blue_bias > 2 and sat <= 35 and b >= r:
            return True
        if avg > 210 and sat <= 20 and blue_bias >= 0:
            return True
        return False

    cleared = 0
    # Global sky key — background is a continuous wash; flood alone gets blocked.
    for y in range(h):
        for x in range(w):
            r, g, b, a = arr[x, y]
            if a and is_sky(r, g, b):
                arr[x, y] = (0, 0, 0, 0)
                cleared += 1
    print("sky-keyed", cleared)

    # Force-clear studio leftovers on outer border ring
    ring = 10
    for y in range(h):
        for x in range(w):
            if x >= ring and y >= ring and x < w - ring and y < h - ring:
                continue
            r, g, b, a = arr[x, y]
            if a == 0:
                continue
            if is_emissive_cyan(r, g, b):
                continue
            avg = (r + g + b) / 3.0
            blue_bias = b - r
            sat = max(r, g, b) - min(r, g, b)
            if is_sky(r, g, b) or (avg > 110 and blue_bias > 5 and sat <= 60):
                arr[x, y] = (0, 0, 0, 0)

    # Edge fringe cleanup
    for _ in range(4):
        kills: list[tuple[int, int]] = []
        for y in range(h):
            for x in range(w):
                r, g, b, a = arr[x, y]
                if a == 0:
                    continue
                near = any(
                    0 <= nx < w and 0 <= ny < h and arr[nx, ny][3] == 0
                    for nx, ny in ((x - 1, y), (x + 1, y), (x, y - 1), (x, y + 1))
                )
                if not near:
                    continue
                avg = (r + g + b) / 3.0
                blue_bias = b - r
                sat = max(r, g, b) - min(r, g, b)
                if is_emissive_cyan(r, g, b):
                    continue
                if is_sky(r, g, b) or (avg > 140 and blue_bias > 8 and sat < 50):
                    kills.append((x, y))
        for x, y in kills:
            arr[x, y] = (0, 0, 0, 0)

    # Soft contact shadow under feet
    q: deque[tuple[int, int]] = deque()
    seen = [[False] * w for _ in range(h)]
    for y in range(int(h * 0.62), h):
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
                    if 35 < avg < 150 and sat < 28:
                        seen[ny][nx] = True
                        q.append((nx, ny))
    while q:
        x, y = q.popleft()
        r, g, b, _a = arr[x, y]
        avg = (r + g + b) / 3
        sat = max(r, g, b) - min(r, g, b)
        if not (35 < avg < 155 and sat < 30 and y > h * 0.58):
            continue
        if is_emissive_cyan(r, g, b):
            continue
        arr[x, y] = (0, 0, 0, 0)
        for nx, ny in ((x - 1, y), (x + 1, y), (x, y - 1), (x, y + 1)):
            if 0 <= nx < w and 0 <= ny < h and not seen[ny][nx]:
                nr, ng, nb, na = arr[nx, ny]
                if not na:
                    continue
                navg = (nr + ng + nb) / 3
                nsat = max(nr, ng, nb) - min(nr, ng, nb)
                if 35 < navg < 155 and nsat < 30 and ny > h * 0.58:
                    seen[ny][nx] = True
                    q.append((nx, ny))

    bbox = im.getbbox()
    print("bbox", bbox)
    if bbox:
        l, t, r, btm = bbox
        im = im.crop((max(0, l - 2), max(0, t - 2), min(w, r + 2), min(h, btm + 2)))

    OUT.parent.mkdir(parents=True, exist_ok=True)
    im.save(OUT, "PNG")
    corners = [
        im.getpixel((1, 1)),
        im.getpixel((im.size[0] - 2, 1)),
        im.getpixel((1, im.size[1] - 2)),
        im.getpixel((im.size[0] - 2, im.size[1] - 2)),
    ]
    opaque = sum(1 for p in im.getdata() if p[3] > 20)
    print("saved", OUT.name, im.size, "opaque", opaque, "corners", corners)


if __name__ == "__main__":
    main()
