import base64
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
import pytest

from kalshi_edge.bootstrap.polymarket_credentials import (
    secret_to_pem, balance_headers, balance_summary, make_vault, VaultError,
)
from kalshi_edge.bootstrap.polymarket_ui import render_polymarket_page, render_polymarket_api_page

KEY_ID = "00000000-0000-4000-8000-000000000001"
SEED = bytes(range(32))


@pytest.mark.parametrize("length", [32, 64])
def test_base64_secret_and_signature(length):
    secret = base64.b64encode(SEED + bytes(length-32)).decode()
    pem = secret_to_pem(KEY_ID, secret)
    key = serialization.load_pem_private_key(pem.encode(), password=None)
    expected = Ed25519PrivateKey.from_private_bytes(SEED)
    assert key.private_bytes_raw() == expected.private_bytes_raw()
    headers = balance_headers(KEY_ID, pem, 1234567890000)
    assert headers["X-PM-Access-Key"] == KEY_ID
    assert headers["X-PM-Timestamp"] == "1234567890000"
    expected.public_key().verify(base64.b64decode(headers["X-PM-Signature"]),
                                 b"1234567890000GET/v1/account/balances")


@pytest.mark.parametrize("secret", ["invalid", "AAAA", "", "A"*200])
def test_reject_invalid_secret(secret):
    with pytest.raises(VaultError):
        secret_to_pem(KEY_ID, secret)


def test_invalid_key_id():
    with pytest.raises(VaultError):
        secret_to_pem("invalid", base64.b64encode(SEED).decode())


def test_balance_only_allowlisted_fields():
    data = {"balances": [{"currency":"USD", "currentBalance":12.34,
        "buyingPower":10.5, "assetNotional":2, "pendingWithdrawals":[{"bankId":"private"}]}]}
    assert balance_summary(data) == {"connected": True, "cash":12.34,
        "buying_power":10.5, "asset_notional":2.0}
    with pytest.raises(ValueError):
        balance_summary({"balances": [{"currency":"USD", "currentBalance":float("nan")}]})
    with pytest.raises(ValueError):
        balance_summary({"unexpected": []})


def test_vault_never_overwrites_kalshi(monkeypatch, tmp_path):
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path))
    vault = make_vault()
    assert vault.path == tmp_path / "KalshiEdge" / "polymarket-us-credentials.dpapi"
    assert not vault.exists()


def test_api_navigation_and_secret_form():
    market = render_polymarket_page()
    page = render_polymarket_api_page()
    assert 'href="/polymarket/api"' in market
    assert 'type="password"' in page
    assert 'id="poly-test"' in page
    assert 'id="poly-delete"' in page
    assert "/api/polymarket/credentials/" in page
    assert "localStorage" not in page and "sessionStorage" not in page
    assert "/api/autotrader/" not in page
