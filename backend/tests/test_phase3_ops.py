"""三期：启停/财务0元/IDF提示/BOM异步同步。"""
from __future__ import annotations

import inspect
import io
import sys
import zipfile
from pathlib import Path
from unittest.mock import MagicMock

ROOT = Path(__file__).resolve().parents[1]
REPO = ROOT.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))


def test_start_script_api_only_when_gateway_up():
    src = (REPO / "start_local_windows.ps1").read_text(encoding="utf-8")
    assert "Write-EmsUpstreamsFile" in src
    assert "restart_api_only.ps1" in src
    assert "转调仅重启 API" in src
    assert "exit 0" not in src.split("already listening")[1].split("try {")[0]


def test_restart_api_only_requires_gateway():
    src = (REPO / "scripts" / "restart_api_only.ps1").read_text(encoding="utf-8")
    assert "not listening" in src
    assert "ems_upstreams.json" in src
    assert "8896" in src


def test_finance_approve_allows_zero_amount():
    import sales_service as mod

    src = inspect.getsource(mod.finance_approve_so)
    assert "金额允许为 0" in src or "可为 0" in src
    assert "缺少客户" in src
    assert "无订单明细" in src
    assert "total_amount" not in src or "可为 0" in src
    # 提交同样不拦截 0 元
    sub = inspect.getsource(mod.submit_so_for_finance)
    assert "请先填写客户" in sub
    assert "金额" in inspect.getdoc(mod.submit_so_for_finance) or "金额允许为 0" in sub


def test_idf_pack_detected():
    from placement_sync import _looks_like_idf_pack

    staging = Path(ROOT) / "runtime" / "_test_idf_pack"
    staging.mkdir(parents=True, exist_ok=True)
    pack = staging / "pack"
    if pack.exists():
        import shutil

        shutil.rmtree(pack)
    pack.mkdir()
    (pack / "board.emn").write_text("idf", encoding="utf-8")
    (pack / "board.emp").write_text("idf", encoding="utf-8")
    assert _looks_like_idf_pack(pack) is True
    empty = staging / "empty"
    empty.mkdir(exist_ok=True)
    (empty / "notes.txt").write_text("x", encoding="utf-8")
    assert _looks_like_idf_pack(empty) is False


def test_import_idf_zip_clear_message():
    from placement_sync import import_placement_bytes

    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as zf:
        zf.writestr("A00-IDF/board.emn", "idf-header")
        zf.writestr("A00-IDF/board.emp", "idf-parts")
        zf.writestr("A00-IDF/board.dxf", "dxf")
    content = buf.getvalue()
    db = MagicMock()
    out = import_placement_bytes(
        db,
        content,
        "A00-IDF.zip",
        internal_code="A000",
        model_code="M1",
    )
    assert out["status"] == "failed"
    assert out.get("reject_kind") == "idf"
    assert "IDF" in out["message"]
    assert "不是贴片坐标" in out["message"]
    assert "未找到可解析的坐标文件" not in out["message"]


def test_bom_sync_job_module_exists():
    import kgw_bom_sync_jobs as jobs
    import routers.planning as planning

    assert hasattr(jobs, "start_bom_sync_job")
    assert hasattr(jobs, "get_job")
    src = inspect.getsource(planning.api_sync_boms_from_kgw)
    assert "start_bom_sync_job" in src
    assert "async" in src
    assert hasattr(planning, "api_bom_sync_job_status")


def test_build_frontend_script_exists():
    bat = REPO / "构建前端并重启API.bat"
    ps1 = REPO / "scripts" / "build_frontend_and_restart_api.ps1"
    assert bat.is_file()
    assert ps1.is_file()
    text = ps1.read_text(encoding="utf-8")
    assert "static\\vue" in text or "static/vue" in text.replace("\\", "/")
    assert "restart_api_only.ps1" in text


if __name__ == "__main__":
    test_start_script_api_only_when_gateway_up()
    test_restart_api_only_requires_gateway()
    test_finance_approve_allows_zero_amount()
    test_idf_pack_detected()
    test_import_idf_zip_clear_message()
    test_bom_sync_job_module_exists()
    test_build_frontend_script_exists()
    print("OK phase3")
