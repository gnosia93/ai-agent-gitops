"""워크샵용 샘플 서비스 (orders).

외부 의존성 없이 표준 라이브러리만 사용한다. 장애 시나리오를 환경 변수로 재현할 수 있다.

환경 변수
  PORT              listen 포트 (기본 8080)
  HEALTH_PATH       헬스체크 경로 (기본 /healthz)
  PAYMENT_API_URL   필수 설정. 없으면 기동 직후 exit 1 (설정 누락 시나리오)
  ALLOC_MB          기동 시 점유할 메모리(MB). 메모리 limit 보다 크면 OOMKilled
  STARTUP_DELAY_S   기동 지연(초). readiness 타이밍 실험용
  FAIL_RATE         0.0~1.0. /orders 요청 중 500 을 반환할 비율
  VERSION           응답에 표시할 버전 문자열
"""

import json
import logging
import os
import random
import sys
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

logging.basicConfig(
    level=logging.INFO,
    format='{"ts":"%(asctime)s","level":"%(levelname)s","msg":"%(message)s"}',
    stream=sys.stdout,
)
log = logging.getLogger("orders")

PORT = int(os.getenv("PORT", "8080"))
HEALTH_PATH = os.getenv("HEALTH_PATH", "/healthz")
FAIL_RATE = float(os.getenv("FAIL_RATE", "0"))
VERSION = os.getenv("VERSION", "dev")

_ballast = None  # ALLOC_MB 로 점유한 메모리를 GC 되지 않게 붙잡아 둔다


def startup() -> None:
    global _ballast

    payment_url = os.getenv("PAYMENT_API_URL")
    if not payment_url:
        log.error("missing required env PAYMENT_API_URL; refusing to start")
        sys.exit(1)

    alloc_mb = int(os.getenv("ALLOC_MB", "0"))
    if alloc_mb > 0:
        log.info(f"allocating ballast memory: {alloc_mb}MB")
        _ballast = bytearray(alloc_mb * 1024 * 1024)
        for i in range(0, len(_ballast), 4096):  # 실제로 페이지를 touch 해야 RSS 가 오른다
            _ballast[i] = 1

    delay = float(os.getenv("STARTUP_DELAY_S", "0"))
    if delay > 0:
        log.info(f"simulated startup delay: {delay}s")
        time.sleep(delay)

    log.info(f"orders {VERSION} ready on :{PORT} (health={HEALTH_PATH}, payment={payment_url})")


class Handler(BaseHTTPRequestHandler):
    def _send(self, code: int, body: dict) -> None:
        data = json.dumps(body).encode()
        self.send_response(code)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def do_GET(self) -> None:  # noqa: N802
        path = self.path.split("?")[0]
        if path == HEALTH_PATH:
            return self._send(200, {"status": "ok"})
        if path in ("/", "/orders"):
            if random.random() < FAIL_RATE:
                log.error("simulated failure on /orders")
                return self._send(500, {"error": "simulated failure"})
            return self._send(200, {"service": "orders", "version": VERSION, "orders": [101, 102, 103]})
        return self._send(404, {"error": "not found", "path": path})

    def log_message(self, fmt: str, *args) -> None:
        log.info(f"{self.address_string()} {fmt % args}")


if __name__ == "__main__":
    startup()
    ThreadingHTTPServer(("0.0.0.0", PORT), Handler).serve_forever()
