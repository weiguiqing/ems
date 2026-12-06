"""库管王（v3.kuguanwang.com）HTTP 客户端。

认证：优先使用 data/kuguanwang_token.txt 或环境变量 KUGUANWANG_TOKEN。
账号密码可用于后续补充自动登录（当前以 Token 为准）。
"""
from __future__ import annotations

import http.client
import json
import logging
import os
import ssl
import time
from pathlib import Path
from typing import Any, Optional
from urllib.parse import urlparse

logger = logging.getLogger(__name__)

DEFAULT_API_BASE = "https://v3.kuguanwang.com"
TOKEN_PATH = Path(__file__).resolve().parent / "data" / "kuguanwang_token.txt"


def _ssl():
    return ssl.create_default_context()


class KuguanwangClient:
    def __init__(
        self,
        api_base: str = DEFAULT_API_BASE,
        token: str = "",
        username: str = "",
        password: str = "",
        timeout: int = 60,
    ):
        self.api_base = (api_base or DEFAULT_API_BASE).rstrip("/")
        self.username = username or os.environ.get("KUGUANWANG_USER", "18948306748")
        self.password = password or os.environ.get("KUGUANWANG_PASS", "JL29808178@")
        self.token = (token or os.environ.get("KUGUANWANG_TOKEN", "")).strip()
        self.timeout = timeout
        if not self.token and TOKEN_PATH.exists():
            self.token = TOKEN_PATH.read_text(encoding="utf-8").strip()
        parsed = urlparse(self.api_base)
        self._host = parsed.hostname or "v3.kuguanwang.com"
        self._port = parsed.port or (443 if (parsed.scheme or "https") == "https" else 80)
        self._conn: http.client.HTTPSConnection | None = None

    def save_token(self) -> None:
        TOKEN_PATH.parent.mkdir(parents=True, exist_ok=True)
        TOKEN_PATH.write_text(self.token or "", encoding="utf-8")

    def close(self) -> None:
        if self._conn is not None:
            try:
                self._conn.close()
            except Exception:
                pass
            self._conn = None

    def _connection(self) -> http.client.HTTPSConnection:
        if self._conn is None:
            self._conn = http.client.HTTPSConnection(
                self._host,
                self._port,
                timeout=self.timeout,
                context=_ssl(),
            )
        return self._conn

    def post(self, path: str, body: Optional[dict] = None, *, retries: int = 12) -> dict[str, Any]:
        if not path.startswith("/"):
            path = "/" + path
        headers = {
            "User-Agent": "EMS-KuguanwangSync/1.1",
            "Accept": "application/json",
            "Content-Type": "application/json;charset=utf-8",
            "Connection": "keep-alive",
        }
        if self.token:
            headers["Authorization"] = "Bearer " + self.token
        raw_body = json.dumps(body or {}, ensure_ascii=False).encode("utf-8")
        last_err: Exception | None = None
        for attempt in range(max(1, retries)):
            try:
                conn = self._connection()
                conn.request("POST", path, body=raw_body, headers=headers)
                resp = conn.getresponse()
                text = resp.read().decode("utf-8")
                status = resp.status
                if status >= 500:
                    raise RuntimeError(f"HTTP {status}: {text[:200]}")
                data = json.loads(text or "{}")
                if isinstance(data, dict) and data.get("success") is False:
                    err = data.get("error") or data.get("message") or data
                    raise RuntimeError(f"库管王接口失败 {path}: {err}")
                if isinstance(data, dict) and data.get("unAuthorizedRequest"):
                    raise RuntimeError("库管王 Token 失效，请重新登录并更新 data/kuguanwang_token.txt")
                return data
            except Exception as e:
                last_err = e
                wait = min(20, 1 + attempt)
                logger.warning("请求失败 %s attempt=%s wait=%ss: %s", path, attempt + 1, wait, e)
                self.close()
                if attempt + 1 >= retries:
                    break
                time.sleep(wait)
        raise RuntimeError(f"库管王请求多次失败 {path}: {last_err}")

    def result(self, path: str, body: Optional[dict] = None) -> Any:
        data = self.post(path, body)
        return data.get("result") if isinstance(data, dict) else data

    def iter_pages(
        self,
        path: str,
        body: Optional[dict] = None,
        *,
        page_size: int = 100,
        max_pages: int = 0,
        start_page: int = 1,
    ):
        """分页拉取 GetPage / GetPageExt 类接口。"""
        page = max(1, int(start_page or 1))
        pages_done = 0
        total = None
        while True:
            payload = dict(body or {})
            payload["pageIndex"] = page
            payload["pageSize"] = page_size
            result = self.result(path, payload) or {}
            if isinstance(result, list):
                items = result
                total = len(items)
            else:
                items = result.get("items") or []
                total = result.get("totalCount", total)
            if not items:
                break
            for it in items:
                yield it
            pages_done += 1
            if total is not None and page * page_size >= int(total):
                break
            if max_pages and pages_done >= max_pages:
                break
            page += 1

    def list_customers(self, page_size: int = 100):
        return list(
            self.iter_pages(
                "/api/services/app/customer/GetPageExt",
                {
                    "areaID": 0,
                    "infoCompanyCatalogId": 0,
                    "keyword": "",
                    "orderBy": "",
                    "statusId": [1, 2],
                },
                page_size=page_size,
            )
        )

    def list_warehouses(self) -> list[dict]:
        result = self.result("/api/services/app/whInfo/GetAll", {}) or []
        return result if isinstance(result, list) else []

    def list_employees(self, page_size: int = 100) -> list[dict]:
        return list(
            self.iter_pages(
                "/api/services/app/sysClientUser/GetPage",
                {"keyword": ""},
                page_size=page_size,
            )
        )

    def list_goods_catalogs(self) -> list[dict]:
        result = self.result("/api/services/app/infoGoodsCatalog/GetAll", {}) or []
        return result if isinstance(result, list) else []

    def iter_goods(self, page_size: int = 200, max_pages: int = 0, start_page: int = 1):
        return self.iter_pages(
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
            },
            page_size=page_size,
            max_pages=max_pages,
            start_page=start_page,
        )

    def get_goods_wh_inventory(self, goods_id: int) -> dict[str, Any]:
        """货品分仓库存：result.whInventory[].{whId,whName,availableNumber,number}。"""
        return self.result(
            "/api/services/app/whInventoryTotal/GetGoodsWhInvneotory",
            {"id": int(goods_id)},
        ) or {}

    def iter_boms(self, page_size: int = 100, max_pages: int = 0, start_page: int = 1):
        return self.iter_pages(
            "/api/services/app/infoBom/GetPage",
            {"keyword": ""},
            page_size=page_size,
            max_pages=max_pages,
            start_page=start_page,
        )

    def get_bom_model(self, bom_id: int) -> dict:
        return self.result("/api/services/app/infoBom/GetModel", {"id": bom_id}) or {}

    def iter_sells(
        self,
        page_size: int = 50,
        max_pages: int = 0,
        start_page: int = 1,
        *,
        order_by: str = "serialDate desc",
    ):
        """销售订单列表（pageId=4002 / Sell）。默认按开单日倒序，便于增量早停。"""
        return self.iter_pages(
            "/api/services/app/Sell/GetPage",
            {
                "keyword": "",
                "orderBy": order_by or "",
                "statusId": 0,
            },
            page_size=page_size,
            max_pages=max_pages,
            start_page=start_page,
        )

    def get_sell_model(self, sell_id: int) -> dict:
        return self.result("/api/services/app/Sell/GetModel", {"id": int(sell_id)}) or {}

    def iter_produce_plans(self, page_size: int = 50, max_pages: int = 0, start_page: int = 1):
        return self.iter_pages(
            "/api/services/app/producePlan/GetPage",
            {"keyword": "", "orderBy": "", "statusId": 0},
            page_size=page_size,
            max_pages=max_pages,
            start_page=start_page,
        )

    def get_produce_plan_model(self, plan_id: int) -> dict:
        return self.result("/api/services/app/producePlan/GetModel", {"id": int(plan_id)}) or {}

    def iter_produce_picks(self, page_size: int = 50, max_pages: int = 0, start_page: int = 1):
        return self.iter_pages(
            "/api/services/app/producePick/GetPage",
            {"keyword": "", "orderBy": "", "statusId": 0},
            page_size=page_size,
            max_pages=max_pages,
            start_page=start_page,
        )

    def get_produce_pick_model(self, pick_id: int) -> dict:
        return self.result("/api/services/app/producePick/GetModel", {"id": int(pick_id)}) or {}

    def iter_produce_processes(self, page_size: int = 50, max_pages: int = 0, start_page: int = 1):
        return self.iter_pages(
            "/api/services/app/produceProcess/GetPage",
            {"keyword": "", "orderBy": "", "statusId": 0},
            page_size=page_size,
            max_pages=max_pages,
            start_page=start_page,
        )

    def get_produce_process_model(self, process_id: int) -> dict:
        return self.result("/api/services/app/produceProcess/GetModel", {"id": int(process_id)}) or {}

    def iter_produce_inputs(self, page_size: int = 50, max_pages: int = 0, start_page: int = 1):
        return self.iter_pages(
            "/api/services/app/ProduceInput/GetPage",
            {"keyword": "", "orderBy": "", "statusId": 0},
            page_size=page_size,
            max_pages=max_pages,
            start_page=start_page,
        )

    def get_produce_input_model(self, input_id: int) -> dict:
        return self.result("/api/services/app/ProduceInput/GetModel", {"id": int(input_id)}) or {}
