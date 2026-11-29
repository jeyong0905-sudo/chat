"""웹 대시보드 (표준 라이브러리 http.server).

엔진이 매 사이클 만든 snapshot만 읽으므로 브라우저 새로고침이 증권사 API를 호출하지 않는다.
"""
from __future__ import annotations

import hmac
import json
import logging
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlparse

log = logging.getLogger(__name__)
HTML = (Path(__file__).parent / "dashboard.html").read_text(encoding="utf-8")
LOCAL_HOSTS = {"127.0.0.1", "localhost", "::1"}


def make_handler(engine, token: str, allowed_hosts: set[str]):
    class Handler(BaseHTTPRequestHandler):
        def log_message(self, fmt, *args):  # 접속 로그는 debug로
            log.debug("dashboard: " + fmt, *args)

        def _send(self, code: int, body: bytes, ctype: str = "application/json; charset=utf-8"):
            self.send_response(code)
            self.send_header("Content-Type", ctype)
            self.send_header("Cache-Control", "no-store")
            self.send_header("X-Content-Type-Options", "nosniff")
            self.send_header("X-Frame-Options", "DENY")
            self.end_headers()
            self.wfile.write(body)

        def _json(self, obj, code: int = 200):
            self._send(code, json.dumps(obj, ensure_ascii=False, default=str).encode())

        def _check(self) -> bool:
            # DNS 리바인딩 방지: Host 헤더 확인
            host = (self.headers.get("Host") or "").rsplit(":", 1)[0].strip("[]")
            if host not in allowed_hosts:
                self._send(403, b'{"error":"bad host"}')
                return False
            if token:
                q = parse_qs(urlparse(self.path).query).get("token", [""])[0]
                given = self.headers.get("X-Token") or q
                if not hmac.compare_digest(given, token):
                    self._send(401, b'{"error":"token required"}')
                    return False
            return True

        def do_GET(self):
            if not self._check():
                return
            path = urlparse(self.path).path
            if path == "/":
                self._send(200, HTML.encode(), "text/html; charset=utf-8")
            elif path == "/api/status":
                self._json(engine.snapshot or {"loading": True})
            elif path == "/api/trades":
                self._json(engine.recent_trades(200))
            else:
                self._send(404, b'{"error":"not found"}')

        def do_POST(self):
            if not self._check():
                return
            # 커스텀 헤더 요구 → 다른 사이트에서의 CSRF 요청은 CORS preflight에서 막힘
            if self.headers.get("X-Autotrader") != "1":
                self._send(403, b'{"error":"missing header"}')
                return
            if urlparse(self.path).path != "/api/buying":
                self._send(404, b'{"error":"not found"}')
                return
            try:
                n = int(self.headers.get("Content-Length") or 0)
                enabled = bool(json.loads(self.rfile.read(min(n, 1024)) or b"{}")["enabled"])
            except (ValueError, KeyError):
                self._send(400, b'{"error":"bad body"}')
                return
            (engine.buying_enabled.set if enabled else engine.buying_enabled.clear)()
            log.info("대시보드에서 신규 매수 %s", "재개" if enabled else "중지")
            engine.notifier.send(f"[대시보드] 신규 매수 {'재개' if enabled else '중지'}")
            if engine.snapshot:
                engine.snapshot["buying_enabled"] = enabled
            self._json({"buying_enabled": enabled})

    return Handler


def start_dashboard(engine, host: str = "127.0.0.1", port: int = 8000, token: str = ""):
    if host not in LOCAL_HOSTS and not token:
        raise SystemExit("외부 접속(host != 127.0.0.1)을 허용하려면 AUTOTRADER_DASHBOARD_TOKEN "
                         "환경변수로 접속 토큰을 설정하세요")
    # 로컬 전용이면 Host 헤더를 localhost로 제한, 외부 공개 시엔 토큰으로 보호
    allowed: set[str] = set(LOCAL_HOSTS) if host in LOCAL_HOSTS else _Any()
    server = ThreadingHTTPServer((host, port), make_handler(engine, token, allowed))
    threading.Thread(target=server.serve_forever, daemon=True, name="dashboard").start()
    shown = "127.0.0.1" if host in ("0.0.0.0", "::") else host
    log.info("대시보드: http://%s:%d/%s", shown, port, "?token=..." if token else "")
    return server


class _Any(set):
    def __contains__(self, item):
        return True
