"""Optional isolated browser smoke: python tests/browser/pbr_smoke.py."""
from pathlib import Path
import sys
import tempfile
import threading
from functools import partial
from http.server import ThreadingHTTPServer, SimpleHTTPRequestHandler

from playwright.sync_api import sync_playwright

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "src"))
from kalshi_edge.bootstrap.arctic_theme import apply_arctic_theme
from kalshi_edge.bootstrap.pbr_theme import DASHBOARD_CSP, renderer_asset
from urllib.parse import urlsplit


class ProductionPolicyHandler(SimpleHTTPRequestHandler):
    def end_headers(self):
        self.send_header('Content-Security-Policy', DASHBOARD_CSP)
        self.send_header('X-Content-Type-Options', 'nosniff')
        super().end_headers()

    def do_GET(self):
        path = urlsplit(self.path).path
        if path.startswith('/assets/ke-pbr/'):
            data = renderer_asset(path)
            if data is None:
                self.send_error(404)
                return
            self.send_response(200)
            self.send_header('Content-Type', 'text/javascript; charset=utf-8')
            self.send_header('Content-Length', str(len(data)))
            self.end_headers()
            self.wfile.write(data)
            return
        super().do_GET()


with tempfile.TemporaryDirectory() as tmp:
    html = apply_arctic_theme('<html><head><meta charset="utf-8"></head><body data-page="trade"><main><div id="direction">DOWN</div><button id="buy" onclick="this.dataset.clicked=1">Test control</button><button id="change-tone" onclick="document.getElementById(&quot;direction&quot;).textContent=&quot;UP&quot;">Test forecast</button></main></body></html>')
    Path(tmp, "index.html").write_text(html, encoding="utf-8")
    server = ThreadingHTTPServer(("127.0.0.1", 0), partial(ProductionPolicyHandler, directory=tmp))
    threading.Thread(target=server.serve_forever, daemon=True).start()
    try:
        with sync_playwright() as pw:
            browser = pw.chromium.launch(args=["--use-angle=swiftshader", "--enable-unsafe-swiftshader"])
            page = browser.new_page(viewport={"width": 480, "height": 220})
            errors = []
            page.on("pageerror", lambda e: errors.append(str(e)))
            url = f"http://127.0.0.1:{server.server_port}/index.html"
            response = page.goto(url+"?motion=off")
            assert response.headers['content-security-policy'] == DASHBOARD_CSP
            page.locator('html[data-ke-renderer="three-pbr-r180"]').wait_for(state="attached", timeout=120000)
            assert page.locator("html").get_attribute("data-ke-forecast-tone") == "DOWN"
            assert page.locator('html').get_attribute('data-ke-architecture') == 'pbr-hall-v28'
            assert page.locator('html').get_attribute('data-ke-pbr-fallback') is None
            page.locator("#buy").click()
            assert page.locator("#buy").get_attribute("data-clicked") == "1"
            page.locator("#change-tone").click()
            page.locator('html[data-ke-accent="50 248 136"]').wait_for(state="attached", timeout=120000)
            assert not errors, errors
            page.set_viewport_size({"width": 1280, "height": 480})
            page.locator('html[data-ke-resolution="1280x480"]').wait_for(state="attached", timeout=120000)
            page.screenshot(path="pbr-smoke.png")
            page.goto(url+"?motion=off&renderer=legacy")
            page.locator('html[data-ke-renderer="webgl-3d"], html[data-ke-renderer="software-3d"]').wait_for(state="attached", timeout=120000)
            browser.close()
    finally:
        server.shutdown()
        server.server_close()
print("PBR browser smoke passed")
