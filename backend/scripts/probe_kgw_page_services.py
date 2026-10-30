"""Find KGW pageId -> service mapping and probe BuyList/SellOutput bodies."""
from __future__ import annotations

import json
import re
import ssl
import http.client
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from kuguanwang_client import TOKEN_PATH, KuguanwangClient

OUT = ROOT / "data" / "kgw_probe_wh"
OUT.mkdir(parents=True, exist_ok=True)


def download_chunks(limit: int = 120) -> int:
    app = (ROOT / "data" / "kgw_js" / "app.8bef0847.js").read_text(encoding="utf-8", errors="ignore")
    maps = re.findall(r'"(chunk-[0-9a-f]+)":"([0-9a-f]+)"', app)
    js_dir = ROOT / "data" / "kgw_js"
    conn = http.client.HTTPSConnection("v3.kuguanwang.com", 443, timeout=60, context=ssl.create_default_context())
    n = 0
    for name, h in maps:
        if n >= limit:
            break
        dest = js_dir / f"{name}.{h}.js"
        if dest.exists() and dest.stat().st_size > 500:
            continue
        url = f"/js/{name}.{h}.js"
        try:
            conn.request("GET", url, headers={"User-Agent": "EMS"})
            resp = conn.getresponse()
            data = resp.read()
            if resp.status == 200 and len(data) > 500:
                dest.write_bytes(data)
                n += 1
                if n % 20 == 0:
                    print("downloaded", n)
        except Exception as e:
            print("dl err", e)
            conn.close()
            conn = http.client.HTTPSConnection(
                "v3.kuguanwang.com", 443, timeout=60, context=ssl.create_default_context()
            )
    conn.close()
    return n


def scan_js() -> None:
    services = set()
    page_ctx: dict[str, list[str]] = {}
    api_paths = set()
    for p in (ROOT / "data" / "kgw_js").rglob("*.js"):
        text = p.read_text(encoding="utf-8", errors="ignore")
        for s in re.findall(r"/api/services/app/([A-Za-z0-9]+)/GetPage(?:Ext)?", text):
            services.add(s)
        for api in re.findall(r"/api/services/app/[A-Za-z0-9]+/[A-Za-z0-9]+", text):
            api_paths.add(api)
        for m in re.finditer(r"pageId:(\d+)", text):
            pid = m.group(1)
            ctx = re.sub(r"\s+", " ", text[max(0, m.start() - 100) : m.start() + 200])
            page_ctx.setdefault(pid, [])
            if len(page_ctx[pid]) < 5:
                page_ctx[pid].append(ctx)

    (OUT / "getpage_services.txt").write_text("\n".join(sorted(services)), encoding="utf-8")
    (OUT / "all_apis.txt").write_text("\n".join(sorted(api_paths)), encoding="utf-8")
    interesting = [
        "2001",
        "2002",
        "2006",
        "2008",
        "2009",
        "2010",
        "2012",
        "4002",
        "4003",
        "5004",
        "6001",
        "6004",
        "6005",
        "6006",
        "6008",
        "6010",
        "9201",
        "9205",
        "9301",
        "9308",
        "9404",
    ]
    lines = []
    for pid in interesting:
        lines.append(f"## {pid} ({len(page_ctx.get(pid, []))})")
        for h in page_ctx.get(pid, [])[:3]:
            lines.append(h)
        lines.append("")
    (OUT / "pageid_context.txt").write_text("\n".join(lines), encoding="utf-8")
    print("GetPage services:", len(services))
    for s in sorted(services):
        print(" ", s)
    # print buy/wh related apis
    for a in sorted(api_paths):
        low = a.lower()
        if any(k in low for k in ["buy", "sell", "other", "transfer", "check", "allot", "output", "input", "whin", "whout"]):
            print("API", a)


def probe_known() -> None:
    c = KuguanwangClient()
    services = (OUT / "getpage_services.txt").read_text(encoding="utf-8").splitlines() if (OUT / "getpage_services.txt").exists() else []
    # also force-try names likely from SaaS
    extra = [
        "BuyList",
        "SellOutput",
        "SellOut",
        "Buy",
        "OtherIn",
        "OtherOut",
        "WhTransfer",
        "WhCheck",
        "Allot",
        "BuyArrive",
        "BuyInput",
        "BuyOutput",
        "Input",
        "Output",
        "WhInput",
        "WhOutput",
        "StockInput",
        "StockOutput",
        "ProduceInput",
        "ProduceOutput",
        "Assemble",
        "produceAssemble",
        "produceReturn",
        "producePick",
        "produceProcess",
        "producePlan",
        "Sell",
        "sell",
    ]
    names = sorted(set(services + extra))
    body = {"pageIndex": 1, "pageSize": 5, "keyword": "", "orderBy": "", "statusId": 0}
    hits = []
    for name in names:
        try:
            raw = c.post(f"/api/services/app/{name}/GetPage", body, retries=2)
        except Exception as e:
            continue
        if raw.get("success") is not True:
            continue
        result = raw.get("result")
        if not isinstance(result, dict):
            continue
        total = result.get("totalCount")
        items = result.get("items") or []
        if total or items:
            hits.append((name, total, len(items)))
            print("HIT", name, "total", total)
            (OUT / f"{name}_GetPage.json").write_text(
                json.dumps(result, ensure_ascii=False, indent=2)[:100000], encoding="utf-8"
            )
            # try GetModel
            if items and items[0].get("id"):
                try:
                    model = c.result(f"/api/services/app/{name}/GetModel", {"id": items[0]["id"]})
                    (OUT / f"{name}_GetModel.json").write_text(
                        json.dumps(model, ensure_ascii=False, indent=2)[:100000], encoding="utf-8"
                    )
                    print("  model keys", list((model or {}).keys())[:15] if isinstance(model, dict) else type(model))
                except Exception as e:
                    print("  model err", e)
        else:
            # still record zero-total existing endpoints
            if name in ("BuyList", "SellOutput", "buyList"):
                print("ZERO", name)
    print("DONE hits", hits)
    c.close()


if __name__ == "__main__":
    print("download", download_chunks(150))
    scan_js()
    probe_known()
