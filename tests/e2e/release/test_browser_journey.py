"""co browser drives a real Chrome from the installed co: open a tab, read a page, fill a form and send it."""

import threading
import uuid
from http.server import BaseHTTPRequestHandler, HTTPServer

import pytest

from connectonion.cli.browser_agent.transport import namespaced_address

pytestmark = [pytest.mark.slow, pytest.mark.timeout(300)]

PAGE = "<h1>Order 订单</h1><form action=/sent><input name=drink><button>Order</button></form>"


class _Shop(BaseHTTPRequestHandler):
    def do_GET(self):
        self.server.asked.append(self.path)
        self.send_response(200)
        self.send_header("Content-Type", "text/html; charset=utf-8")
        self.end_headers()
        self.wfile.write(PAGE.encode())

    def log_message(self, *args):
        pass


def test_a_form_is_read_filled_and_sent(computer):
    # HOME alone does not isolate the daemon. Never drive or close an existing browser.
    me = computer("me", CO_BROWSER_SOCK=namespaced_address(f"release-{uuid.uuid4().hex}"))
    me.env["CO_BROWSER_PROFILE_DIR"] = str(me.home / "profile")
    shop = HTTPServer(("127.0.0.1", 0), _Shop)
    shop.asked = []
    threading.Thread(target=shop.serve_forever, daemon=True).start()
    browser = ("browser", "--engine", "system", "--headless")
    try:
        me.co(*browser, "tab", "open", "shop", "--who", "release", "--for", "an order")
        me.co(*browser, "-t", "shop", "go_to", f"http://127.0.0.1:{shop.server_port}/")
        assert "Order 订单" in me.co(*browser, "-t", "shop", "get_text")
        me.co(*browser, "-t", "shop", "fill_text_by_selector", "input", "拿铁")
        me.co(*browser, "-t", "shop", "click_element_by_selector", "button")
        assert "/sent?drink=" in me.co(*browser, "-t", "shop", "get_current_url")
        assert "/sent?drink=%E6%8B%BF%E9%93%81" in shop.asked
    finally:
        me.co("browser", "close")
        shop.shutdown()
        shop.server_close()
