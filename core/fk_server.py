"""Вебхук FreeKassa: принимает уведомление об оплате и запускает автовыдачу.

FreeKassa присылает GET/POST на URL вида:
    http://<host>:<port>/freekassa?MERCHANT_ORDER_ID=..&AMOUNT=..&SIGN=..

В ответ нужно отдать 'YES', иначе FreeKassa повторяет уведомление.
Получив корректную подпись, сервер вызывает bot.on_fk_paid(order_id),
который покупает код у поставщика и выдаёт покупателю.
"""
from __future__ import annotations

import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, urlparse

from . import payments


class Handler(BaseHTTPRequestHandler):
    bot = None

    def _handle(self, params: dict) -> None:
        order_id = (params.get("MERCHANT_ORDER_ID") or [""])[0]
        amount = (params.get("AMOUNT") or [""])[0]
        sign = (params.get("SIGN") or [""])[0]
        ok = bool(order_id) and payments.freekassa_verify(amount, order_id, sign)
        if ok:
            try:
                self.bot.auto_fulfill(int(order_id))
            except Exception as exc:
                print("fk paid error:", exc)
        body = b"YES" if ok else b"bad sign"
        self.send_response(200)
        self.send_header("Content-Type", "text/plain")
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self) -> None:
        self._handle(parse_qs(urlparse(self.path).query))

    def do_POST(self) -> None:
        length = int(self.headers.get("Content-Length") or 0)
        raw = self.rfile.read(length).decode("utf-8", "replace") if length else ""
        self._handle(parse_qs(raw))

    def log_message(self, *args) -> None:
        pass


def start(bot, port: int | None = None) -> None:
    from . import config
    Handler.bot = bot
    srv = ThreadingHTTPServer(("0.0.0.0", port or config.FREEKASSA_PORT), Handler)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    print(f"FreeKassa webhook: порт {port or config.FREEKASSA_PORT}")
