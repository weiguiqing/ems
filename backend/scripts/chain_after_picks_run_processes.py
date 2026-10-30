"""领料同步结束后自动启动生产加工单同步。

用法（在领料任务已后台运行时）:
  python scripts/chain_after_picks_run_processes.py --wait-pid 15372
"""
from __future__ import annotations

import argparse
import logging
import subprocess
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
PY = ROOT / ".venv" / "Scripts" / "python.exe"
PICK_OUT = ROOT / "data" / "sync_picks_v1.out.log"
PROC_OUT = ROOT / "data" / "sync_process_v1.out.log"
PROC_ERR = ROOT / "data" / "sync_process_v1.err.log"

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
logger = logging.getLogger("chain_after_picks")


def _pid_alive(pid: int) -> bool:
    if pid <= 0:
        return False
    # Windows: tasklist
    r = subprocess.run(
        ["tasklist", "/FI", f"PID eq {pid}"],
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="ignore",
    )
    return str(pid) in (r.stdout or "")


def _picks_finished() -> bool:
    if not PICK_OUT.exists():
        return False
    text = PICK_OUT.read_text(encoding="utf-8", errors="ignore")
    return '"fetched"' in text and "{" in text


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--wait-pid", type=int, default=0, help="领料进程 PID；0 则只看 out 日志")
    ap.add_argument("--poll-sec", type=int, default=30)
    args = ap.parse_args()

    logger.info("等待领料完成 wait_pid=%s …", args.wait_pid or "(日志判定)")
    while True:
        alive = _pid_alive(args.wait_pid) if args.wait_pid else False
        done = _picks_finished()
        if args.wait_pid:
            if not alive and done:
                break
            if not alive and not done:
                # 进程没了但结果未写出，再等一轮
                logger.warning("领料进程已退出，等待结果文件…")
                time.sleep(args.poll_sec)
                if _picks_finished() or not _pid_alive(args.wait_pid):
                    break
        else:
            if done:
                break
        time.sleep(args.poll_sec)

    logger.info("领料已结束，开始生产加工单全量同步")
    py = str(PY if PY.exists() else sys.executable)
    cmd = [
        py,
        "-u",
        str(ROOT / "scripts" / "sync_kuguanwang_produce_processes.py"),
        "--page-size",
        "50",
        "--keep-retrying",
        "--start-page",
        "1",
    ]
    PROC_OUT.parent.mkdir(parents=True, exist_ok=True)
    with PROC_OUT.open("w", encoding="utf-8") as out, PROC_ERR.open("w", encoding="utf-8") as err:
        p = subprocess.run(cmd, cwd=str(ROOT), stdout=out, stderr=err)
    logger.info("加工单同步退出码=%s，详见 %s", p.returncode, PROC_OUT)
    raise SystemExit(p.returncode)


if __name__ == "__main__":
    main()
