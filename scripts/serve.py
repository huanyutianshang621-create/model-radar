#!/usr/bin/env python3
"""本地面板服务：只监听 127.0.0.1，给面板提供「刷新」按钮能调用的接口。

    python serve.py            # 启动，默认 http://127.0.0.1:8899/
    python serve.py --open     # 启动并自动打开浏览器
    python serve.py --port 9000

接口：
    GET  /              面板页面
    GET  /api/data      当前快照 JSON
    POST /api/refresh   重新拉取 + 重建页面，返回 {ok, payload} 或 {ok:false, error}
"""

from __future__ import annotations

import argparse
import json
import os
import sys
import threading
import time
import webbrowser
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
DATA = ROOT / "data" / "latest.json"
PANEL = ROOT / "data" / "radar.html"
LOG = ROOT / "data" / "server.log"

LOCK = threading.Lock()
ENV = {**os.environ, "PYTHONIOENCODING": "utf-8", "PYTHONUTF8": "1"}


def log(msg: str) -> None:
    line = f"[{time.strftime('%Y-%m-%d %H:%M:%S')}] {msg}"
    print(line, flush=True)
    try:
        with LOG.open("a", encoding="utf-8") as f:
            f.write(line + "\n")
    except OSError:
        pass


def run(cmd: list[str]):
    import subprocess
    return subprocess.run(cmd, capture_output=True, text=True,
                          encoding="utf-8", errors="replace",
                          env=ENV, cwd=str(ROOT), timeout=180)


def refresh(days: int = 400) -> dict:
    """拉数据 + 重建面板。返回给前端的结构。"""
    t0 = time.time()
    fetch = run([sys.executable, str(ROOT / "scripts" / "fetch.py"),
                 "--days", str(days), "--json"])
    if fetch.returncode != 0:
        err = (fetch.stderr or "").strip()[-600:] or "fetch.py 执行失败"
        log("拉取失败: " + err)
        return {"ok": False, "error": err}

    build = run([sys.executable, str(ROOT / "scripts" / "build_panel.py")])
    if build.returncode != 0:
        err = (build.stderr or "").strip()[-600:] or "build_panel.py 执行失败"
        log("生成失败: " + err)
        return {"ok": False, "error": err}

    if not DATA.exists():
        return {"ok": False, "error": "没有生成 latest.json"}

    try:
        payload = json.loads(DATA.read_text(encoding="utf-8"))
    except json.JSONDecodeError as e:
        return {"ok": False, "error": f"latest.json 解析失败: {e}"}

    log(f"刷新完成：{len(payload.get('models', []))} 条，耗时 {time.time() - t0:.1f}s")
    return {"ok": True, "payload": payload}


class Handler(BaseHTTPRequestHandler):
    server_version = "ModelRadar/1.0"

    def log_message(self, fmt, *args):  # 静音默认访问日志
        pass

    def _send(self, code: int, body: str, ctype: str) -> None:
        raw = body.encode("utf-8")
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(raw)))
        self.send_header("Cache-Control", "no-store, must-revalidate")
        self.end_headers()
        self.wfile.write(raw)

    def _json(self, obj, code: int = 200) -> None:
        self._send(code, json.dumps(obj, ensure_ascii=False),
                   "application/json; charset=utf-8")

    def do_GET(self):
        path = self.path.split("?")[0]
        if path in ("/", "/index.html"):
            if not PANEL.exists():
                refresh()
            if PANEL.exists():
                self._send(200, PANEL.read_text(encoding="utf-8"),
                           "text/html; charset=utf-8")
            else:
                self._send(500, "面板尚未生成，请检查 server.log", "text/plain; charset=utf-8")
        elif path == "/api/data":
            if DATA.exists():
                self._send(200, DATA.read_text(encoding="utf-8"),
                           "application/json; charset=utf-8")
            else:
                self._json({"models": []})
        elif path == "/favicon.ico":
            self._send(204, "", "image/x-icon")
        else:
            self._json({"ok": False, "error": "not found"}, 404)

    def do_POST(self):
        path = self.path.split("?")[0]
        if path == "/api/refresh":
            if not LOCK.acquire(blocking=False):
                self._json({"ok": False, "error": "上一次刷新还在进行中"}, 429)
                return
            try:
                self._json(refresh())
            except Exception as e:  # 兜底，别让服务挂掉
                log(f"刷新异常: {e!r}")
                self._json({"ok": False, "error": str(e)}, 500)
            finally:
                LOCK.release()
        else:
            self._json({"ok": False, "error": "not found"}, 404)


def pick_port(preferred: int, tries: int = 20) -> int:
    import socket
    for p in range(preferred, preferred + tries):
        with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
            s.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
            try:
                s.bind(("127.0.0.1", p))
                return p
            except OSError:
                continue
    raise SystemExit(f"{preferred}–{preferred + tries - 1} 都被占用，换个 --port 吧")


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--port", type=int, default=8899)
    ap.add_argument("--open", action="store_true", help="启动后自动打开浏览器")
    ap.add_argument("--no-refresh", action="store_true", help="启动时不检查数据是否过期")
    args = ap.parse_args()

    if not DATA.exists() and not args.no_refresh:
        log("首次启动，先拉一次数据 …")
        refresh()

    port = pick_port(args.port)
    url = f"http://127.0.0.1:{port}/"
    httpd = ThreadingHTTPServer(("127.0.0.1", port), Handler)
    log(f"面板已就绪: {url}  （关掉这个窗口即停止）")

    if args.open:
        threading.Timer(1.0, lambda: webbrowser.open(url)).start()

    try:
        httpd.serve_forever()
    except KeyboardInterrupt:
        log("已停止")
    finally:
        httpd.server_close()
    return 0


if __name__ == "__main__":
    sys.exit(main())
