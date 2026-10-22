"""演示网页服务：静态页面 + SSE 现场采集接口（仅标准库）。"""
from __future__ import annotations

import json
import mimetypes
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlparse

from . import __version__, pipeline
from .util import now_local

ROOT = Path(__file__).resolve().parent.parent
WEB = ROOT / "web"
DEMO_FILE = WEB / "data" / "demo.json"


def ensure_demo() -> dict:
    if DEMO_FILE.exists():
        try:
            return json.loads(DEMO_FILE.read_text(encoding="utf-8"))
        except json.JSONDecodeError:
            pass
    result = pipeline.run("蓝牙耳机", ["jd", "taobao", "pdd"], 8, source="demo", persist=False)
    DEMO_FILE.parent.mkdir(parents=True, exist_ok=True)
    DEMO_FILE.write_text(json.dumps(result, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
    return result


class Handler(BaseHTTPRequestHandler):
    server_version = f"PriceLens/{__version__}"
    protocol_version = "HTTP/1.1"

    @staticmethod
    def _repair(value: str) -> str:
        """BaseHTTPRequestHandler 按 latin-1 解码请求行；这里还原被误读的 UTF-8。"""
        try:
            return value.encode("latin-1").decode("utf-8")
        except (UnicodeEncodeError, UnicodeDecodeError):
            return value

    def log_message(self, fmt: str, *args) -> None:  # 保持终端干净
        if "/api/" in (args[0] if args else ""):
            return

    # ---------- 基础响应 ----------
    def _json(self, payload: dict, status: int = 200) -> None:
        body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("Access-Control-Allow-Origin", "*")
        self.end_headers()
        self.wfile.write(body)

    def _file(self, path: Path) -> None:
        if not path.exists() or not path.is_file():
            self._json({"ok": False, "error": "not found"}, 404)
            return
        body = path.read_bytes()
        ctype = mimetypes.guess_type(path.name)[0] or "application/octet-stream"
        if path.suffix == ".html":
            ctype = "text/html; charset=utf-8"
        elif path.suffix == ".json":
            ctype = "application/json; charset=utf-8"
        self.send_response(200)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-cache")
        self.end_headers()
        self.wfile.write(body)

    def _query(self) -> dict:
        parsed = urlparse(self.path)
        params = parse_qs(parsed.query)
        platforms = [p for p in params.get("platforms", ["jd,taobao,pdd"])[0].split(",") if p]
        try:
            limit = int(params.get("limit", ["8"])[0])
        except ValueError:
            limit = 8
        return {
            "path": parsed.path,
            "keyword": self._repair((params.get("keyword", [""])[0] or "").strip()),
            "platforms": platforms,
            "limit": max(3, min(limit, 30)),
            "source": params.get("source", ["demo"])[0],
        }

    # ---------- 路由 ----------
    def do_GET(self) -> None:
        params = self._query()
        path = params["path"]
        if path in ("/", "/index.html"):
            self._file(WEB / "index.html")
        elif path == "/api/health":
            self._json({"ok": True, "version": __version__, "time": now_local().isoformat()})
        elif path == "/api/demo":
            self._json(ensure_demo())
        elif path == "/api/search":
            self._search(params)
        elif path == "/api/stream":
            self._stream(params)
        elif path == "/favicon.ico":
            self.send_response(204)
            self.end_headers()
        else:
            candidate = (WEB / path.lstrip("/")).resolve()
            if str(candidate).startswith(str(WEB.resolve())):
                self._file(candidate)
            else:
                self._json({"ok": False, "error": "forbidden"}, 403)

    def do_POST(self) -> None:
        if urlparse(self.path).path != "/api/search":
            self._json({"ok": False, "error": "not found"}, 404)
            return
        try:
            length = int(self.headers.get("Content-Length", "0"))
            payload = json.loads(self.rfile.read(length) or b"{}")
        except (ValueError, json.JSONDecodeError):
            self._json({"ok": False, "error": "请求体不是合法 JSON"}, 400)
            return
        params = {
            "keyword": (payload.get("keyword") or "").strip(),
            "platforms": payload.get("platforms") or ["jd", "taobao", "pdd"],
            "limit": max(3, min(int(payload.get("limit", 8)), 30)),
            "source": payload.get("source", "demo"),
        }
        self._search(params)

    def _search(self, params: dict) -> None:
        if not params["keyword"]:
            self._json({"ok": False, "error": "关键词不能为空"}, 400)
            return
        try:
            result = pipeline.run(
                params["keyword"], params["platforms"], params["limit"],
                source=params["source"], persist=True,
            )
        except (ValueError, RuntimeError) as exc:
            self._json({"ok": False, "error": str(exc)}, 400)
            return
        self._json(result)

    def _stream(self, params: dict) -> None:
        if not params["keyword"]:
            self._json({"ok": False, "error": "关键词不能为空"}, 400)
            return

        self.send_response(200)
        self.send_header("Content-Type", "text/event-stream; charset=utf-8")
        self.send_header("Cache-Control", "no-cache, no-transform")
        self.send_header("Connection", "keep-alive")
        self.send_header("X-Accel-Buffering", "no")
        self.send_header("Access-Control-Allow-Origin", "*")
        self.end_headers()

        def send(event: str, data: dict) -> None:
            chunk = f"event: {event}\ndata: {json.dumps(data, ensure_ascii=False)}\n\n"
            self.wfile.write(chunk.encode("utf-8"))
            self.wfile.flush()

        def logger(stage: str, level: str, message: str) -> None:
            send("log", {
                "stage": stage,
                "level": level,
                "message": message,
                "time": now_local().strftime("%H:%M:%S"),
            })

        try:
            send("open", {"message": "connected", "time": time.time()})
            result = pipeline.run(
                params["keyword"], params["platforms"], params["limit"],
                source=params["source"], persist=True, logger=logger,
            )
            send("result", result)
        except (BrokenPipeError, ConnectionResetError):
            return
        except (ValueError, RuntimeError) as exc:
            send("failure", {"message": str(exc)})
        finally:
            self.close_connection = True


def serve(host: str = "127.0.0.1", port: int = 8000) -> None:
    ensure_demo()
    server = ThreadingHTTPServer((host, port), Handler)
    server.daemon_threads = True
    print(f"PriceLens 演示网页已启动: http://{host}:{port}")
    print(f"示例数据: {DEMO_FILE} ({DEMO_FILE.stat().st_size / 1024:.1f} KB)")
    print("Ctrl+C 停止服务")
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("\n已停止")
    finally:
        server.server_close()
