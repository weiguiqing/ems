#!/usr/bin/env python3
"""装箱电脑本机静默打标签助手。

在【连着 TSC 打印机】的电脑上运行本脚本（不要关窗口）：
  .venv\\Scripts\\python.exe scripts\\local_box_label_print_agent.py

前端满箱后会优先请求 http://127.0.0.1:18999/print ，绕过浏览器打印框。

环境变量（可选）：
  EMS_LABEL_PRINTER   打印机名，默认优先匹配含 TSC 的打印机
  EMS_API_BASE        业务 API，默认 http://127.0.0.1:8891
  EMS_PUBLIC_URL      若设了则优先用（如 http://192.168.110.236:8888）
"""

from __future__ import annotations

import io
import json
import os
import re
import subprocess
import tempfile
import traceback
import urllib.error
import urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

HOST = "127.0.0.1"
PORT = int(os.environ.get("EMS_LABEL_PRINT_PORT") or "18999")


def _api_bases() -> list[str]:
    out: list[str] = []
    for key in ("EMS_PUBLIC_URL", "EMS_API_BASE"):
        v = (os.environ.get(key) or "").strip().rstrip("/")
        if v and v not in out:
            out.append(v)
    for v in ("http://127.0.0.1:8888", "http://127.0.0.1:8891", "http://192.168.110.236:8888"):
        if v not in out:
            out.append(v)
    return out


def _http_json(url: str, headers: dict | None = None) -> dict:
    req = urllib.request.Request(url, headers=headers or {})
    with urllib.request.urlopen(req, timeout=20) as resp:
        return json.loads(resp.read().decode("utf-8"))


def _list_printers() -> list[str]:
    try:
        ps = (
            "Get-Printer | Select-Object -ExpandProperty Name | "
            "ForEach-Object { $_ }"
        )
        r = subprocess.run(
            ["powershell", "-NoProfile", "-Command", ps],
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="ignore",
            timeout=15,
            check=False,
        )
        names = [ln.strip() for ln in (r.stdout or "").splitlines() if ln.strip()]
        return names
    except Exception:
        return []


def _pick_printer() -> str:
    preferred = (os.environ.get("EMS_LABEL_PRINTER") or "").strip()
    names = _list_printers()
    if preferred:
        for n in names:
            if n.lower() == preferred.lower():
                return n
        return preferred
    for n in names:
        if re.search(r"TSC|TE344|TE310|条码|标签", n, re.I):
            return n
    for n in names:
        low = n.lower()
        if "pdf" in low or "xps" in low or "onenote" in low or "fax" in low:
            continue
        return n
    raise RuntimeError("本机未找到可用打印机，请安装 TSC 驱动或设置 EMS_LABEL_PRINTER")


def _fetch_label(box_no: str, token: str = "") -> dict:
    headers = {}
    if token:
        headers["X-Auth-Token"] = token
    last_err = ""
    for base in _api_bases():
        url = f"{base}/api/packing/box-label/{urllib.request.quote(box_no, safe='')}"
        try:
            data = _http_json(url, headers=headers)
            if data.get("labels") or data.get("label") or data.get("box_no"):
                return data
        except Exception as exc:
            last_err = str(exc)
            continue
    raise RuntimeError(f"拉取标签失败：{last_err or '无响应'}")


def _label_fields(data: dict) -> dict:
    label = (data.get("labels") or [None])[0] or data.get("label") or data
    return label if isinstance(label, dict) else {}


def _render_png(label: dict, box_no: str) -> Path:
    from PIL import Image, ImageDraw, ImageFont

    # 80mm @ 203dpi ≈ 640px
    w = h = 640
    img = Image.new("RGB", (w, h), "white")
    draw = ImageDraw.Draw(img)
    try:
        font_b = ImageFont.truetype("C:/Windows/Fonts/simhei.ttf", 28)
        font = ImageFont.truetype("C:/Windows/Fonts/simhei.ttf", 24)
        font_s = ImageFont.truetype("C:/Windows/Fonts/simhei.ttf", 20)
    except Exception:
        font_b = font = font_s = ImageFont.load_default()

    def line(y0: int, y1: int) -> None:
        draw.line((0, y0, w - 1, y1), fill="black", width=2)

    draw.rectangle((1, 1, w - 2, h - 2), outline="black", width=3)
    # 左侧竖条
    draw.rectangle((1, 1, 56, h - 2), outline="black", width=2)
    side = "出货标签"
    sy = 70
    for ch in side:
        draw.text((12, sy), ch, fill="black", font=font_b)
        sy += 36

    supplier = (label.get("supplier") or "惠州市景立创科技有限公司").strip()
    draw.text((70, 18), supplier, fill="black", font=font_b)

    qr_b64 = (label.get("qr_box_png") or label.get("qr_barcode_png") or "").strip()
    qr_img = None
    if qr_b64.startswith("data:image"):
        try:
            import base64

            raw = qr_b64.split(",", 1)[1]
            qr_img = Image.open(io.BytesIO(base64.b64decode(raw))).convert("RGB")
            qr_img = qr_img.resize((140, 140))
            img.paste(qr_img, (w - 160, 12))
        except Exception:
            qr_img = None
    draw.text((w - 160, 156), (label.get("box_no") or box_no)[:22], fill="black", font=font_s)
    line(180, 180)

    rows = [
        ("客户代码", (label.get("customer_code") or label.get("customer_id") or "").strip()),
        ("采购订单", (label.get("purchase_no") or "").strip()),
        ("产品料号", (label.get("goods_no") or "").strip()),
        ("产品规格", (label.get("spec") or label.get("product_spec") or label.get("goods_name") or "").strip()),
        ("数量", f"{label.get('qty') or ''} {(label.get('unit') or 'PCS')}".strip()),
        ("日期", (label.get("label_date") or label.get("ship_date") or "").strip()),
        ("备注", ""),
    ]
    y = 182
    row_h = (h - 184) // max(1, len(rows))
    for title, val in rows:
        draw.line((56, y, w - 1, y), fill="black", width=2)
        draw.line((56 + 120, y, 56 + 120, y + row_h), fill="black", width=2)
        draw.text((64, y + 10), title, fill="black", font=font)
        # 规格可换行
        text = val or ""
        if title == "产品规格" and len(text) > 22:
            draw.text((186, y + 4), text[:22], fill="black", font=font_s)
            draw.text((186, y + 28), text[22:44], fill="black", font=font_s)
        else:
            draw.text((186, y + 10), text[:28], fill="black", font=font)
        y += row_h
    draw.line((56, h - 2, w - 1, h - 2), fill="black", width=2)

    tmp = Path(tempfile.gettempdir()) / f"ems_box_label_{re.sub(r'[^A-Za-z0-9_-]+', '_', box_no)}.png"
    img.save(tmp, format="PNG")
    return tmp


def _print_png(path: Path, printer: str) -> None:
    """尽量静默打到指定打印机（不弹浏览器框）。"""
    p = str(path)
    pr = printer
    # 1) 画图 PrintTo：Win10/11 对 PNG 较稳
    paint = Path(os.environ.get("SystemRoot", r"C:\Windows")) / "System32" / "mspaint.exe"
    if paint.is_file():
        r = subprocess.run(
            [str(paint), "/pt", p, pr],
            capture_output=True,
            timeout=45,
            check=False,
        )
        if r.returncode == 0:
            return
    # 2) PowerShell PrintTo
    ps = (
        f"$p = '{p.replace(chr(39), chr(39)+chr(39))}'; "
        f"$printer = '{pr.replace(chr(39), chr(39)+chr(39))}'; "
        "Start-Process -FilePath $p -Verb PrintTo -ArgumentList $printer -WindowStyle Hidden; "
        "Start-Sleep -Seconds 3"
    )
    r2 = subprocess.run(
        ["powershell", "-NoProfile", "-Command", ps],
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="ignore",
        timeout=40,
        check=False,
    )
    if r2.returncode == 0:
        return
    # 3) 默认 Print 动词
    subprocess.run(
        [
            "powershell",
            "-NoProfile",
            "-Command",
            f"Start-Process -FilePath '{p.replace(chr(39), chr(39)+chr(39))}' -Verb Print -WindowStyle Hidden; Start-Sleep -Seconds 3",
        ],
        capture_output=True,
        timeout=40,
        check=False,
    )


def do_print(box_no: str, token: str = "") -> dict:
    label = _label_fields(_fetch_label(box_no, token=token))
    printer = _pick_printer()
    png = _render_png(label, box_no)
    _print_png(png, printer)
    return {
        "ok": True,
        "box_no": box_no,
        "printer": printer,
        "file": str(png),
    }


class Handler(BaseHTTPRequestHandler):
    def log_message(self, fmt: str, *args) -> None:  # noqa: A003
        print("[%s] %s" % (self.log_date_time_string(), fmt % args))

    def _cors(self) -> None:
        self.send_header("Access-Control-Allow-Origin", "*")
        self.send_header("Access-Control-Allow-Headers", "Content-Type, X-Auth-Token")
        self.send_header("Access-Control-Allow-Methods", "GET, POST, OPTIONS")

    def do_OPTIONS(self) -> None:  # noqa: N802
        self.send_response(204)
        self._cors()
        self.end_headers()

    def do_GET(self) -> None:  # noqa: N802
        if self.path.startswith("/health"):
            body = json.dumps(
                {"ok": True, "printers": _list_printers(), "picked": (_pick_printer() if _list_printers() else "")},
                ensure_ascii=False,
            ).encode("utf-8")
            self.send_response(200)
            self._cors()
            self.send_header("Content-Type", "application/json; charset=utf-8")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)
            return
        self.send_response(404)
        self._cors()
        self.end_headers()

    def do_POST(self) -> None:  # noqa: N802
        if not self.path.startswith("/print"):
            self.send_response(404)
            self._cors()
            self.end_headers()
            return
        length = int(self.headers.get("Content-Length") or 0)
        raw = self.rfile.read(length) if length else b"{}"
        try:
            payload = json.loads(raw.decode("utf-8") or "{}")
        except Exception:
            payload = {}
        box_no = str(payload.get("box_no") or "").strip()
        token = str(payload.get("token") or self.headers.get("X-Auth-Token") or "").strip()
        try:
            if not box_no:
                raise ValueError("缺少 box_no")
            result = do_print(box_no, token=token)
            body = json.dumps(result, ensure_ascii=False).encode("utf-8")
            self.send_response(200)
            self._cors()
            self.send_header("Content-Type", "application/json; charset=utf-8")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)
        except Exception as exc:
            traceback.print_exc()
            body = json.dumps({"ok": False, "detail": str(exc)}, ensure_ascii=False).encode("utf-8")
            self.send_response(500)
            self._cors()
            self.send_header("Content-Type", "application/json; charset=utf-8")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)


def main() -> None:
    printers = _list_printers()
    print(f"本机标签静默打印助手 http://{HOST}:{PORT}")
    print(f"已发现打印机: {printers or '(无)'}")
    try:
        print(f"将使用: {_pick_printer()}")
    except Exception as exc:
        print(f"警告: {exc}")
    print("请保持本窗口运行。前端满箱后会自动请求 /print")
    httpd = ThreadingHTTPServer((HOST, PORT), Handler)
    httpd.serve_forever()


if __name__ == "__main__":
    main()
