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

with tempfile.TemporaryDirectory() as tmp:
    html = apply_arctic_theme('<html><head><meta charset="utf-8"></head><body data-page="trade"><main><div id="direction">DOWN</div><button id="buy" onclick="this.dataset.clicked=1">Test control</button></main></body></html>')
    Path(tmp, "index.html").write_text(html, encoding="utf-8")
    server = ThreadingHTTPServer(("127.0.0.1", 0), partial(SimpleHTTPRequestHandler, directory=tmp))
    threading.Thread(target=server.serve_forever, daemon=True).start()
    try:
        with sync_playwright() as pw:
            browser = pw.chromium.launch(args=["--use-angle=swiftshader", "--enable-unsafe-swiftshader"])
            page = browser.new_page(viewport={"width": 480, "height": 220})
            errors = []
            page.on("pageerror", lambda e: errors.append(str(e)))
            url = f"http://127.0.0.1:{server.server_port}/index.html"
            page.goto(url+"?motion=off")
            page.wait_for_function("document.documentElement.dataset.keRenderer==='three-pbr-r180'", timeout=120000)
            assert page.locator("html").get_attribute("data-ke-forecast-tone") == "DOWN"
            page.locator("#buy").click()
            assert page.locator("#buy").get_attribute("data-clicked") == "1"
            page.locator("#direction").evaluate("(n)=>n.textContent='UP'")
            page.wait_for_function("document.documentElement.dataset.keAccent==='50 248 136'", timeout=120000)
            assert not errors, errors
            page.screenshot(path="pbr-smoke.png")
            page.goto(url+"?motion=off&renderer=legacy")
            page.wait_for_function("document.documentElement.dataset.keRenderer==='webgl-3d'||document.documentElement.dataset.keRenderer==='software-3d'", timeout=120000)
            browser.close()
    finally:
        server.shutdown()
        server.server_close()
print("PBR browser smoke passed")
