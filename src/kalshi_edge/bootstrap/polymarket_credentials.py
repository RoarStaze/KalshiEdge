"""Polymarket US credentials: separate DPAPI vault, read-only balance check."""
from __future__ import annotations

import base64
import binascii
import math
import os
import time
from pathlib import Path
from uuid import UUID

import httpx
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from kalshi_edge.trading.vault import CredentialVault, VaultError

BALANCE_PATH = "/v1/account/balances"
BASE_URL = "https://api.polymarket.us"


def make_vault():
    local = os.getenv("LOCALAPPDATA")
    if not local:
        raise VaultError("LOCALAPPDATA unavailable")
    return CredentialVault(Path(local) / "KalshiEdge" / "polymarket-us-credentials.dpapi")


def secret_to_pem(key_id, secret):
    if not isinstance(key_id, str) or not isinstance(secret, str) or len(secret) > 128:
        raise VaultError("Invalid key ID or secret")
    try:
        if str(UUID(key_id)) != key_id.lower():
            raise ValueError("noncanonical UUID")
        raw = base64.b64decode(secret, validate=True)
        if len(raw) not in (32, 64):
            raise ValueError("invalid seed length")
        key = Ed25519PrivateKey.from_private_bytes(raw[:32])
        return key.private_bytes(serialization.Encoding.PEM,
                                 serialization.PrivateFormat.PKCS8,
                                 serialization.NoEncryption()).decode("ascii")
    except (ValueError, TypeError, binascii.Error) as exc:
        raise VaultError("Invalid Polymarket US key ID or base64 secret") from exc


def balance_headers(key_id, pem, timestamp_ms=None):
    key = serialization.load_pem_private_key(pem.encode(), password=None)
    if not isinstance(key, Ed25519PrivateKey):
        raise VaultError("Expected Ed25519 credentials")
    ts = str(int(time.time()*1000) if timestamp_ms is None else timestamp_ms)
    sig = base64.b64encode(key.sign((ts+"GET"+BALANCE_PATH).encode())).decode()
    return {"X-PM-Access-Key":key_id, "X-PM-Timestamp":ts, "X-PM-Signature":sig}


def balance_summary(data):
    if not isinstance(data, dict) or not isinstance(data.get("balances"), list):
        raise ValueError("Invalid balance response")
    rows = [r for r in data["balances"] if isinstance(r, dict) and r.get("currency") == "USD"]
    if len(rows) > 1:
        raise ValueError("Ambiguous USD balances")
    result = {"connected":True, "cash":None, "buying_power":None, "asset_notional":None}
    if rows:
        for output, field in [("cash","currentBalance"),("buying_power","buyingPower"),("asset_notional","assetNotional")]:
            value = rows[0].get(field)
            if value is not None:
                if type(value) not in (int,float) or not math.isfinite(value):
                    raise ValueError("Invalid balance amount")
                result[output] = float(value)
    return result


def test_connection(vault):
    key_id, pem = vault.load()
    with httpx.Client(base_url=BASE_URL, timeout=8, follow_redirects=False, trust_env=False) as client:
        response = client.get(BALANCE_PATH, headers=balance_headers(key_id,pem))
        response.raise_for_status()
        return balance_summary(response.json())


def credential_get(handler):
    if handler.headers.get("Host") != f"127.0.0.1:{handler.server.server_port}" or handler.headers.get("Sec-Fetch-Site","same-origin") not in ("same-origin","none"):
        handler._json(403, {"error":"Local access required"})
        return
    try:
        vault = make_vault()
        handler._json(200, {"saved":vault.exists(), "supported":os.name == "nt"})
    except (VaultError,OSError):
        handler._json(200, {"saved":False,"supported":False})


def credential_post(handler):
    host = f"127.0.0.1:{handler.server.server_port}"
    h = handler.headers
    if (h.get("Host") != host or h.get("Origin") != "http://"+host
            or h.get("Content-Type") != "application/json"
            or h.get("X-KalshiEdge-Action") != "polymarket-credentials"
            or h.get("Sec-Fetch-Site","same-origin") not in ("same-origin","none")):
        handler._json(403, {"error":"Same-origin Polymarket action required"})
        return
    import json
    try:
        length = int(h.get("Content-Length","-1"))
        if not 0 < length <= 4096:
            raise ValueError()
        data = json.loads(handler.rfile.read(length))
        if not isinstance(data,dict):
            raise ValueError()
    except (ValueError,UnicodeError):
        handler._json(400, {"error":"Invalid request"})
        return
    if os.name != "nt":
        handler._json(503, {"error":"Windows encrypted storage unavailable"})
        return
    try:
        vault = make_vault()
        if handler.path == "/api/polymarket/credentials/save" and set(data) == {"key_id","secret"}:
            pem = secret_to_pem(data["key_id"],data["secret"])
            vault.save(data["key_id"],pem)
            handler._json(200,{"saved":True})
        elif handler.path == "/api/polymarket/credentials/delete" and not data:
            vault.delete()
            handler._json(200,{"saved":False})
        elif handler.path == "/api/polymarket/credentials/test" and not data:
            handler._json(200,test_connection(vault))
        else:
            handler._json(400,{"error":"Invalid credential action"})
    except httpx.HTTPStatusError as exc:
        handler._json(502,{"error":f"Polymarket returned HTTP {exc.response.status_code}; verify key and system clock"})
    except httpx.HTTPError:
        handler._json(502,{"error":"Polymarket connection unavailable"})
    except (VaultError,OSError,ValueError,TypeError):
        handler._json(400,{"error":"Invalid credentials, response, or encrypted storage unavailable"})
