"""诊断库管王连通性。"""
from __future__ import annotations

import json
import ssl
import time
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
token = (ROOT / "data" / "kuguanwang_token.txt").read_text(encoding="utf-8").strip()
base = "https://v3.kuguanwang.com"
headers = {
    "User-Agent": "EMS-diag",
    "Accept": "application/json",
    "Content-Type": "application/json;charset=utf-8",
    "Authorization": "Bearer " + token,
}
tests = [
    ("session", "/api/services/app/session/GetCurrentLoginInformations", {}),
    (
        "customers",
        "/api/services/app/customer/GetPageExt",
        {
            "areaID": 0,
            "infoCompanyCatalogId": 0,
            "keyword": "",
            "orderBy": "",
            "statusId": [1, 2],
            "pageIndex": 1,
            "pageSize": 5,
        },
    ),
    (
        "goods_p1",
        "/api/services/app/infoGoods/GetPage",
        {
            "barCode": "",
            "catalogId": 0,
            "isBom": False,
            "keyword": "",
            "orderBy": "",
            "statusId": 0,
            "whId": 0,
            "goodsName": "",
            "goodsSerial": "",
            "extSpecValue": "",
            "notes": "",
            "extColunmKeyWord": "",
            "pageIndex": 1,
            "pageSize": 50,
        },
    ),
    (
        "goods_p88",
        "/api/services/app/infoGoods/GetPage",
        {
            "barCode": "",
            "catalogId": 0,
            "isBom": False,
            "keyword": "",
            "orderBy": "",
            "statusId": 0,
            "whId": 0,
            "goodsName": "",
            "goodsSerial": "",
            "extSpecValue": "",
            "notes": "",
            "extColunmKeyWord": "",
            "pageIndex": 88,
            "pageSize": 50,
        },
    ),
]
ctx = ssl.create_default_context()
for name, path, body in tests:
    url = base + path
    raw = json.dumps(body, ensure_ascii=False).encode("utf-8")
    req = urllib.request.Request(url, data=raw, headers=headers, method="POST")
    t0 = time.time()
    try:
        with urllib.request.urlopen(req, context=ctx, timeout=60) as resp:
            data = json.loads(resp.read().decode("utf-8") or "{}")
        dt = round(time.time() - t0, 2)
        ok = data.get("success")
        unauth = data.get("unAuthorizedRequest")
        result = data.get("result") or {}
        extra = ""
        if isinstance(result, dict):
            extra = f" items={len(result.get('items') or [])} total={result.get('totalCount')}"
        print(f"{name}: OK {dt}s success={ok} unauth={unauth}{extra}")
    except Exception as e:
        print(f"{name}: FAIL {round(time.time() - t0, 2)}s {type(e).__name__}: {e}")
