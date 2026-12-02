from pathlib import Path
from kalshi_edge.bootstrap.arctic_theme import apply_arctic_theme
from kalshi_edge.bootstrap import pbr_theme

def test_pbr_is_default_and_legacy_is_explicit_fallback():
    page = '<html><head></head><body><button id="buy">Buy</button></body></html>'
    result = apply_arctic_theme(page)
    assert result.count('<script>') == 1
    assert 'async function keLaunchPbr' in result
    assert 'renderer")==="legacy"' in result
    assert '<button id="buy">Buy</button>' in result
    assert apply_arctic_theme(result) == result
    assert pbr_theme.scene_bundle()

def test_vendored_renderer_is_pinned_and_local():
    assert pbr_theme.vendor_verified()
    assert pbr_theme.VENDOR_REVISION == "180"
    assert (Path(pbr_theme.__file__).parent / "pbr_assets" / "LICENSE").is_file()
