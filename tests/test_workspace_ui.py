from kalshi_edge.bootstrap.arctic_theme import apply_arctic_theme, ARCTIC_WORLD
from kalshi_edge.bootstrap.workspace_ui import render_workspace, render_panel, is_workspace_panel

def test_panel_reuses_theme_without_recreating_renderer():
    page = apply_arctic_theme('<html><head></head><body data-page="trade"><script>window.tradeStarted=true;</script><div id="direction">UP</div></body></html>')
    panel = render_panel(page)
    assert 'id="ke-arctic-theme"' in panel
    assert ARCTIC_WORLD not in panel
    assert 'id="ke-ice-canvas"' not in panel
    assert 'function keLegacyStart()' not in panel
    assert 'window.tradeStarted=true;' in panel
    assert 'background:transparent!important' in panel
    assert 'data-ke-panel' in panel

def test_workspace_owns_single_scene_and_local_frame():
    page = render_workspace("/trade")
    # Count actual DOM elements, not selector strings embedded in JavaScript.
    from html.parser import HTMLParser
    class CanvasCounter(HTMLParser):
        count = 0
        def handle_starttag(self, tag, attrs):
            if tag == "canvas" and dict(attrs).get("id") == "ke-ice-canvas":
                self.count += 1
    parser = CanvasCounter()
    parser.feed(page)
    assert parser.count == 1
    assert '<iframe id="ke-panel"' in page
    assert 'src="/trade"' in page
    assert 'data-ke-workspace="true"' in page
    assert 'contentDocument' in page
    assert 'frame.addEventListener("load"' in page

def test_panel_mode_requires_same_origin_and_local_host():
    good={"Host":"127.0.0.1:8899","Sec-Fetch-Dest":"iframe","Sec-Fetch-Site":"same-origin"}
    assert is_workspace_panel(good,8899)
    for key in good:
        assert not is_workspace_panel({**good,key:"invalid"},8899)
    assert not is_workspace_panel({},8899)

def test_workspace_rejects_external_frame():
    import pytest
    with pytest.raises(ValueError):
        render_workspace("https://example.com")


def test_startup_loading_screen_blocks_panel_until_rendered_frame():
    page = render_workspace("/trade")
    assert 'id="ke-startup"' in page
    assert 'id="ke-startup-stage"' in page
    assert 'id="ke-startup-retry"' in page
    assert 'data-ke-workspace="true"' in page
    assert 'id="ke-panel" title="KalshiEdge dashboard" inert aria-hidden="true"' in page
    assert 'data-ke-startup="loading"' in page
    assert 'canvas.classList.contains("ke-ready")' in page
    assert 'Number(root.dataset.keFrame)>0' in page
    assert 'attached.readyState==="complete"' in page
    assert 'root.dataset.keStartup="ready"' in page
    assert 'frame.removeAttribute("inert")' in page
    assert 'data-ke-stage' in page

def test_panel_navigation_has_no_startup_overlay():
    page = apply_arctic_theme('<html><head></head><body>Panel</body></html>')
    panel = render_panel(page)
    assert 'id="ke-startup"' not in panel
    assert 'data-ke-startup="loading"' not in panel
