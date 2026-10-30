"""Probe KGW warehouse/purchase document APIs."""
from __future__ import annotations

import http.client
import json
import re
import ssl
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from kuguanwang_client import TOKEN_PATH, KuguanwangClient

OUT = ROOT / "data" / "kgw_probe_wh"
OUT.mkdir(parents=True, exist_ok=True)


def raw_post(path: str, body: dict) -> tuple[int, dict | list | str]:
    token = TOKEN_PATH.read_text(encoding="utf-8").strip()
    conn = http.client.HTTPSConnection("v3.kuguanwang.com", 443, timeout=60, context=ssl.create_default_context())
    payload = json.dumps(body).encode("utf-8")
    headers = {
        "User-Agent": "EMS-Probe",
        "Accept": "application/json",
        "Content-Type": "application/json;charset=utf-8",
        "Authorization": "Bearer " + token,
    }
    conn.request("POST", path, body=payload, headers=headers)
    resp = conn.getresponse()
    text = resp.read().decode("utf-8", "ignore")
    status = resp.status
    conn.close()
    try:
        data = json.loads(text or "{}")
    except Exception:
        data = text[:500]
    return status, data


def main() -> None:
    names = [
        "Buy",
        "buy",
        "BuyList",
        "buyList",
        "BuyOrder",
        "BuyIn",
        "BuyStockIn",
        "BuyReceive",
        "BuyArrival",
        "Purchase",
        "purchase",
        "OtherIn",
        "OtherOut",
        "WhOtherIn",
        "WhOtherOut",
        "WhIn",
        "WhOut",
        "WhTransfer",
        "WhCheck",
        "WhInventoryCheck",
        "InventoryCheck",
        "StockCheck",
        "SellOut",
        "SellDelivery",
        "SellOutput",
        "Output",
        "Out",
        "In",
        "ProduceIn",
        "ProduceStockIn",
        "ProduceCompleteIn",
        "ProduceFinishIn",
        "ProduceGoodsIn",
        "ProduceReceipt",
        "AssembleIn",
        "Transfer",
        "Allot",
        "WhAllot",
        "Move",
        "WhMove",
        # from common ERP naming in Chinese SaaS
        "BuyBill",
        "InBill",
        "OutBill",
        "StockBill",
        "WhBill",
        "StorageIn",
        "StorageOut",
        "GoodsIn",
        "GoodsOut",
        "MaterialIn",
        "MaterialOut",
    ]
    body = {"pageIndex": 1, "pageSize": 2, "keyword": "", "orderBy": "", "statusId": 0}
    hits = []
    for name in names:
        path = f"/api/services/app/{name}/GetPage"
        status, data = raw_post(path, body)
        success = data.get("success") if isinstance(data, dict) else None
        result = data.get("result") if isinstance(data, dict) else None
        total = result.get("totalCount") if isinstance(result, dict) else None
        line = f"{name}: HTTP {status} success={success} total={total}"
        print(line)
        if status == 200 and success is True and isinstance(result, dict) and "items" in result:
            hits.append(name)
            (OUT / f"{name}_GetPage.json").write_text(
                json.dumps(result, ensure_ascii=False, indent=2)[:80000], encoding="utf-8"
            )

    print("HITS", hits)

    # also try GetSourceDetailPageForBuy related list endpoints
    c = KuguanwangClient()
    for path, b in [
        ("/api/services/app/buyList/GetSourceDetailPageForBuy", {"pageIndex": 1, "pageSize": 5}),
        ("/api/services/app/sell/GetSourceDetailPageForSell", {"pageIndex": 1, "pageSize": 5}),
        ("/api/services/app/commonListInfo/GetCommonInfo", {}),
    ]:
        try:
            r = c.post(path, b, retries=2)
            print("SPECIAL", path, "success", r.get("success"), "keys", list((r.get("result") or {}) if isinstance(r.get("result"), dict) else [])[:10] if r.get("result") else type(r.get("result")).__name__)
            (OUT / (path.split("/")[-1] + ".json")).write_text(
                json.dumps(r, ensure_ascii=False, indent=2)[:50000], encoding="utf-8"
            )
        except Exception as e:
            print("SPECIAL ERR", path, e)
    c.close()

    # download more JS chunks from app map
    app = (Path(__file__).resolve().parents[1] / "data" / "kgw_js" / "app.8bef0847.js").read_text(
        encoding="utf-8", errors="ignore"
    )
    maps = re.findall(r'"(chunk-[0-9a-f]+)":"([0-9a-f]+)"', app)
    print("chunk map size", len(maps))
    js_dir = Path(__file__).resolve().parents[1] / "data" / "kgw_js"
    # sample download first 30 missing chunks and scan for Buy/GetPage etc
    conn = http.client.HTTPSConnection("v3.kuguanwang.com", 443, timeout=60, context=ssl.create_default_context())
    found_apis = set()
    downloaded = 0
    for name, h in maps:
        if downloaded >= 80:
            break
        fname = f"{name}.{h}.js"
        dest = js_dir / fname
        if dest.exists() and dest.stat().st_size > 1000:
            text = dest.read_text(encoding="utf-8", errors="ignore")
        else:
            url = f"/js/{fname}"
            try:
                conn.request("GET", url, headers={"User-Agent": "EMS"})
                resp = conn.getresponse()
                data = resp.read()
                if resp.status != 200 or len(data) < 100:
                    continue
                dest.write_bytes(data)
                text = data.decode("utf-8", "ignore")
                downloaded += 1
            except Exception:
                conn.close()
                conn = http.client.HTTPSConnection(
                    "v3.kuguanwang.com", 443, timeout=60, context=ssl.create_default_context()
                )
                continue
        for api in re.findall(r"/api/services/app/[A-Za-z0-9]+/[A-Za-z0-9]+", text):
            low = api.lower()
            if any(
                k in low
                for k in [
                    "buy",
                    "sell",
                    "wh",
                    "other",
                    "transfer",
                    "check",
                    "stock",
                    "in",
                    "out",
                    "produce",
                    "allot",
                    "receipt",
                    "deliver",
                ]
            ):
                found_apis.add(api)
    conn.close()
    print("downloaded new chunks", downloaded)
    apis = sorted(found_apis)
    (OUT / "apis_from_js.txt").write_text("\n".join(apis), encoding="utf-8")
    print("api candidates", len(apis))
    for a in apis:
        if any(k in a.lower() for k in ["buy", "other", "transfer", "check", "sellout", "whin", "whout", "stockin", "stockout", "allot"]):
            print(a)


if __name__ == "__main__":
    main()
