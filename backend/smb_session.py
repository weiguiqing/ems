"""SMB / Windows 网络共享会话（net use）。"""
from __future__ import annotations

import logging
import subprocess
from typing import Any

logger = logging.getLogger(__name__)


def is_smb_conn_limit_error(exc: BaseException) -> bool:
    text = str(exc).lower()
    return "connection" in text and ("limit" in text or "too many" in text)


def smb_close_host(*_args: Any, **_kwargs: Any) -> None:
    return None


def smb_register_with_retry(*_args: Any, **_kwargs: Any) -> Any:
    raise RuntimeError("smbprotocol 注册未启用；请用 win_net_use 访问 UNC")


def _run_net(cmd: list[str], timeout: int = 60) -> tuple[int, str]:
    try:
        proc = subprocess.run(
            cmd,
            capture_output=True,
            text=True,
            encoding="gbk",
            errors="replace",
            timeout=timeout,
        )
    except Exception as e:
        return 1, str(e)
    out = ((proc.stdout or "") + "\n" + (proc.stderr or "")).strip()
    return int(proc.returncode or 0), out


def _credential_conflict(msg: str) -> bool:
    """仅 1219 这类「同一服务器多套凭据」才需要先拆连接。其它失败不要 /delete，避免踢掉同机会话。"""
    text = msg or ""
    low = text.lower()
    return "1219" in text or "1312" in text or "multiple connections" in low or "凭据冲突" in text


def _already_mapped(msg: str) -> bool:
    text = msg or ""
    low = text.lower()
    return "system error 85" in low or "错误 85" in text or "local device name is already in use" in low


def win_net_use(share: str, username: str = "", password: str = "") -> tuple[bool, str]:
    """映射 UNC 共享。返回 (ok, message)。

    先直接 net use。已经连上就当成功。只有凭据冲突才 /delete 再连，避免无条件删除把别的进程踢下线。
    """
    unc = (share or "").strip().rstrip("\\")
    if not unc.startswith("\\\\"):
        return False, f"无效 UNC: {share!r}"
    user = (username or "").strip()
    pwd = "" if password is None else str(password)

    cmd = ["net", "use", unc]
    if user:
        # net use \\host\share [password] /user:user
        cmd.append(pwd if pwd != "" else '""')
        cmd.append(f"/user:{user}")
    elif pwd:
        cmd.append(pwd)

    code, out = _run_net(cmd)
    if code == 0 or _already_mapped(out):
        return True, out or "ok"
    if _credential_conflict(out):
        subprocess.run(
            ["net", "use", unc, "/delete", "/y"],
            capture_output=True,
            text=True,
            encoding="gbk",
            errors="replace",
            timeout=30,
        )
        code, out = _run_net(cmd)
        if code == 0 or _already_mapped(out):
            return True, out or "ok"
    logger.warning("net use failed share=%s user=%s rc=%s msg=%s", unc, user, code, out)
    return False, out or f"net use 失败 rc={code}"


def win_net_use_delete(share: str) -> None:
    unc = (share or "").strip().rstrip("\\")
    if not unc.startswith("\\\\"):
        return
    try:
        subprocess.run(
            ["net", "use", unc, "/delete", "/y"],
            capture_output=True,
            text=True,
            encoding="gbk",
            errors="replace",
            timeout=30,
        )
    except Exception:
        pass
