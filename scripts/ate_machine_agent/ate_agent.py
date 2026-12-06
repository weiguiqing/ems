# -*- coding: utf-8 -*-
"""ATE machine agent: watch local TestData and push new reports to EMS.

Stdlib only. Run on each ATE PC (Python 3.6+).
"""
from __future__ import print_function

import json
import os
import sys
import time
import traceback
from datetime import datetime

try:
    from urllib.request import Request, urlopen
    from urllib.error import HTTPError, URLError
except ImportError:
    from urllib2 import Request, urlopen, HTTPError, URLError  # type: ignore

HERE = os.path.dirname(os.path.abspath(__file__))
CFG_PATH = os.path.join(HERE, "config.json")


def log(msg, log_file):
    line = "%s %s" % (datetime.now().strftime("%Y-%m-%d %H:%M:%S"), msg)
    print(line)
    try:
        with open(log_file, "a", encoding="utf-8") as f:
            f.write(line + "\n")
    except Exception:
        try:
            with open(log_file, "a") as f:
                f.write(line + "\n")
        except Exception:
            pass


def load_cfg():
    with open(CFG_PATH, "r", encoding="utf-8") as f:
        return json.load(f)


def load_state(path):
    if not os.path.isfile(path):
        return {}
    try:
        with open(path, "r", encoding="utf-8") as f:
            return json.load(f)
    except Exception:
        return {}


def save_state(path, state):
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(state, f, ensure_ascii=False, indent=0)
    try:
        os.replace(tmp, path)
    except Exception:
        if os.path.isfile(path):
            os.remove(path)
        os.rename(tmp, path)


def iter_files(root, suffixes):
    root = os.path.abspath(root)
    for dirpath, _dirnames, filenames in os.walk(root):
        for name in filenames:
            low = name.lower()
            if not any(low.endswith(s) for s in suffixes):
                continue
            full = os.path.join(dirpath, name)
            try:
                st = os.stat(full)
            except OSError:
                continue
            rel = os.path.relpath(full, root).replace("\\", "/")
            yield full, rel, st.st_mtime, st.st_size


def encode_multipart(fields, files):
    """fields: dict[str,str]; files: dict[str,(filename, bytes, content_type)]"""
    boundary = "----EMSAteBoundary7MA4YWxkTrZu0gW"
    body = bytearray()
    b = boundary.encode("ascii")

    def add(s):
        if isinstance(s, bytes):
            body.extend(s)
        else:
            body.extend(s.encode("utf-8"))

    for k, v in fields.items():
        add(b"--" + b + b"\r\n")
        add('Content-Disposition: form-data; name="%s"\r\n\r\n' % k)
        add(str(v))
        add(b"\r\n")
    for name, (filename, data, ctype) in files.items():
        add(b"--" + b + b"\r\n")
        add(
            'Content-Disposition: form-data; name="%s"; filename="%s"\r\n'
            % (name, filename.replace('"', ""))
        )
        add("Content-Type: %s\r\n\r\n" % (ctype or "application/octet-stream"))
        body.extend(data)
        add(b"\r\n")
    add(b"--" + b + b"--\r\n")
    content_type = "multipart/form-data; boundary=%s" % boundary
    return bytes(body), content_type


def ping_ems(cfg):
    base = cfg["ems_base"].rstrip("/")
    url = base + "/api/ate-machine/ping"
    req = Request(url)
    req.add_header("X-ATE-Gate-Key", cfg.get("gate_key") or "")
    try:
        resp = urlopen(req, timeout=15)
        data = resp.read().decode("utf-8", errors="replace")
        return True, data[:200]
    except HTTPError as e:
        err = e.read().decode("utf-8", errors="replace") if hasattr(e, "read") else str(e)
        return False, "HTTP %s %s" % (e.code, err[:200])
    except Exception as e:
        return False, str(e)


def push_file(cfg, full, rel, mtime, size):
    base = cfg["ems_base"].rstrip("/")
    url = base + "/api/ate-machine/push"
    with open(full, "rb") as f:
        raw = f.read()
    if not raw:
        return False, "empty"
    fields = {
        "machine_id": cfg.get("machine_id") or "ATE",
        "rel_path": rel,
        "file_mtime": str(mtime),
    }
    filename = os.path.basename(full)
    body, ctype = encode_multipart(
        fields, {"file": (filename, raw, "application/octet-stream")}
    )
    req = Request(url, data=body)
    req.add_header("Content-Type", ctype)
    req.add_header("X-ATE-Gate-Key", cfg.get("gate_key") or "")
    req.add_header("Content-Length", str(len(body)))
    try:
        resp = urlopen(req, timeout=120)
        data = resp.read()
        return True, data.decode("utf-8", errors="replace")[:300]
    except HTTPError as e:
        err = e.read().decode("utf-8", errors="replace") if hasattr(e, "read") else str(e)
        return False, "HTTP %s %s" % (e.code, err[:200])
    except URLError as e:
        return False, "URL %s" % e
    except Exception as e:
        return False, str(e)


def scan_once(cfg, state):
    watch = cfg.get("watch_dir") or "D:\\测试文件\\ATE测试记录"
    suffixes = cfg.get("suffixes") or [".txt", ".xlsx", ".xlsm", ".xls"]
    log_file = cfg.get("log_file") or "D:\\ate_agent.log"
    path_contains = cfg.get("path_contains") or []
    if isinstance(path_contains, str):
        path_contains = [path_contains]
    only_today = bool(cfg.get("only_today"))
    day_start = datetime.now().replace(hour=0, minute=0, second=0, microsecond=0)
    day_start_ts = time.mktime(day_start.timetuple())
    if not os.path.isdir(watch):
        log("watch_dir missing: %s" % watch, log_file)
        return state

    uploaded = 0
    already = 0
    failed = 0
    max_new = int(cfg.get("max_upload_per_round") or 0)
    candidates = []
    for full, rel, mtime, size in iter_files(watch, suffixes):
        if path_contains:
            hit = False
            for p in path_contains:
                if p and p in full:
                    hit = True
                    break
            if not hit:
                continue
        if only_today and float(mtime) < day_start_ts:
            continue
        candidates.append((full, rel, mtime, size))
    candidates.sort(key=lambda x: x[2], reverse=True)
    log(
        "scan found=%s under %s only_today=%s"
        % (len(candidates), watch, only_today),
        log_file,
    )
    for full, rel, mtime, size in candidates:
        if max_new > 0 and uploaded >= max_new:
            break
        key = rel
        prev = state.get(key)
        if prev and abs(float(prev.get("mtime") or 0) - float(mtime)) < 1 and int(prev.get("size") or -1) == int(size):
            if prev.get("ok"):
                already += 1
                continue
        ok, detail = push_file(cfg, full, rel, mtime, size)
        state[key] = {"mtime": mtime, "size": size, "ok": bool(ok), "at": time.time()}
        if ok:
            uploaded += 1
            log("OK %s %s" % (rel, detail[:80]), log_file)
        else:
            failed += 1
            log("FAIL %s %s" % (rel, detail), log_file)
        time.sleep(0.05)
    log(
        "round new_upload=%s failed=%s already_pushed=%s (already=已推过可忽略)"
        % (uploaded, failed, already),
        log_file,
    )
    return state


def main():
    cfg = load_cfg()
    log_file = cfg.get("log_file") or "D:\\ate_agent.log"
    state_path = cfg.get("state_file") or "D:\\ate_agent_state.json"
    interval = max(10, int(cfg.get("interval_sec") or 30))
    log(
        "agent start ems=%s machine=%s customer=%s watch=%s interval=%ss"
        % (
            cfg.get("ems_base"),
            cfg.get("machine_id"),
            cfg.get("customer") or "",
            cfg.get("watch_dir"),
            interval,
        ),
        log_file,
    )
    ok, detail = ping_ems(cfg)
    if ok:
        log("ping ok %s" % detail, log_file)
    else:
        log("ping FAIL %s (will keep retrying each round)" % detail, log_file)
    state = load_state(state_path)
    while True:
        try:
            state = scan_once(cfg, state)
            save_state(state_path, state)
        except KeyboardInterrupt:
            log("stop", log_file)
            break
        except Exception:
            log("ERROR %s" % traceback.format_exc(), log_file)
        time.sleep(interval)


if __name__ == "__main__":
    main()
