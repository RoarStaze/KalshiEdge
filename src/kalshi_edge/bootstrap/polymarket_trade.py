"""Manual Polymarket US orders. Independent venue, explicit preview/confirmation."""
from __future__ import annotations
import base64
import json
import os
import secrets
import threading
import time
from decimal import Decimal, ROUND_DOWN, ROUND_CEILING, InvalidOperation
import httpx
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from . import polymarket_us as p
from .polymarket_credentials import BASE_URL, make_vault, balance_summary, VaultError

D=Decimal
FEE=D("0.0695")
_lock=threading.RLock()
_pending={}
# Unknown placement results block further placement until a restart and manual reconciliation.
_uncertain=False

def dec(value):
    if isinstance(value,bool) or len(str(value))>32:
        raise ValueError("Invalid numeric value")
    try:
        v=D(str(value))
    except InvalidOperation as exc:
        raise ValueError("Invalid numeric value") from exc
    if not v.is_finite() or abs(v)>D("100000000") or (v and v.adjusted()<-10):
        raise ValueError("Invalid numeric value")
    return v

def build_order(slug,up_is_long,action,side,units,amount,price,minimum,tick):
    if type(up_is_long) is not bool or action not in ("buy","sell") or side not in ("up","down") or units not in ("dollars","shares"):
        raise ValueError("Unverified order parameters")
    amount,price,minimum,tick=map(dec,(amount,price,minimum,tick))
    long=(side=="up")==up_is_long
    yes_price=price if long else 1-price
    if not D(".01")<=price<=D(".99") or minimum<=0 or tick<=0 or yes_price%tick or amount<=0:
        raise ValueError("Invalid price, quantity or market increment")
    # Round conservatively to cents; buy dollars include estimated fees.
    if action=="sell" and units!="shares":
        raise ValueError("Sell quantities must be shares")
    if units=="dollars":
        budget=amount-D(".01")
        qty=(budget/(price+FEE*price*(1-price))/minimum).to_integral_value(rounding=ROUND_DOWN)*minimum
    else:
        qty=amount
    if qty<minimum or qty%minimum or qty>D("100000"):
        raise ValueError("Quantity below minimum or not aligned to increment")
    fee=(FEE*qty*price*(1-price)).quantize(D(".01"),rounding=ROUND_CEILING)
    total=qty*price+fee if action=="buy" else qty*price-fee
    if units=="dollars" and total>amount:
        raise ValueError("Estimated total exceeds budget")
    order={"marketSlug":slug,"intent":"ORDER_INTENT_"+action.upper()+"_"+("LONG" if long else "SHORT"),
           "type":"ORDER_TYPE_LIMIT","price":{"value":format(yes_price,"f"),"currency":"USD"},
           "quantity":float(qty),"tif":"TIME_IN_FORCE_IMMEDIATE_OR_CANCEL",
           "manualOrderIndicator":"MANUAL_ORDER_INDICATOR_MANUAL","synchronousExecution":True}
    return order,{"quantity":float(qty),"price":float(price),"estimated_fee":float(fee),
                  "estimated_total":float(total),"max_payout":float(qty) if action=="buy" else None}

def position_summary(payload,slug,up_is_long):
    rows=payload.get("positions")
    if not isinstance(rows,dict) or type(up_is_long) is not bool:
        raise ValueError("Unverified positions")
    if slug not in rows:
        if payload.get("nextCursor") or payload.get("eof") is False:
            raise ValueError("Incomplete positions response")
        return {"side":None,"shares":0.0,"available":0.0}
    row=rows[slug]
    if not isinstance(row,dict):
        raise ValueError("Invalid position")
    net=dec(row.get("netPositionDecimal",row.get("netPosition")))
    available=abs(dec(row.get("qtyAvailableDecimal",row.get("qtyAvailable"))))
    if available>abs(net) or row.get("expired") is True:
        raise ValueError("Invalid available position")
    return {"side":("up" if (net>0)==up_is_long else "down") if net else None,
            "shares":float(abs(net)),"available":float(available)}

def _headers(key_id,pem,method,path):
    key=serialization.load_pem_private_key(pem.encode(),password=None)
    if not isinstance(key,Ed25519PrivateKey):
        raise VaultError("Invalid Polymarket credentials")
    ts=str(int(time.time()*1000))
    return {"X-PM-Access-Key":key_id,"X-PM-Timestamp":ts,
            "X-PM-Signature":base64.b64encode(key.sign((ts+method+path).encode())).decode()}

def _private(client,credentials,method,path,*,body=None,params=None,idempotency=None):
    h=_headers(*credentials,method,path)
    if idempotency:
        h["Idempotency-Key"]=idempotency
    response=client.request(method,path,headers=h,json=body,params=params)
    response.raise_for_status()
    return response.json()

def _market():
    now=int(time.time())
    slug=p.round_slug(now)
    with httpx.Client(base_url=p.BASE,timeout=4,follow_redirects=False,trust_env=False) as c:
        r=c.get("/v1/market/slug/"+slug);r.raise_for_status();payload=r.json()
        m=p.parse_market(payload,slug,now)
        r=c.get("/v1/markets/"+slug+"/bbo");r.raise_for_status()
        m.update(p.parse_book(r.json(),slug,m["up_is_long"]))
        raw=payload["market"]
        m["minimum"]=str(dec(raw.get("minimumTradeQty")))
        m["tick"]=str(dec(raw.get("orderPriceMinTickSize")))
    if p.round_slug(time.time())!=slug or time.time()>=m["end"]-2:
        raise ValueError("Round closing; refresh")
    return m

def _enabled():
    return os.getenv("KALSHIEDGE_POLYMARKET_LIVE")=="1" and not _uncertain

def _account(c,creds,m):
    balance=balance_summary(_private(c,creds,"GET","/v1/account/balances"))
    pos=position_summary(_private(c,creds,"GET","/v1/portfolio/positions",params={"market":m["slug"]}),m["slug"],m["up_is_long"])
    return {**balance,"position":pos}

def status():
    creds=make_vault().load()
    with httpx.Client(base_url=BASE_URL,timeout=5,follow_redirects=False,trust_env=False) as c:
        balance=balance_summary(_private(c,creds,"GET","/v1/account/balances"))
        out={**balance,"enabled":_enabled(),"uncertain":_uncertain,"market":None,"position":None}
        try:
            m=_market()
            out["market"]=m
            out["position"]=position_summary(_private(c,creds,"GET","/v1/portfolio/positions",params={"market":m["slug"]}),m["slug"],m["up_is_long"])
        except (httpx.HTTPError,ValueError,KeyError,TypeError) as exc:
            out["market_error"]="Market or position unavailable: "+type(exc).__name__
        return out

def _check_position(account,action,side,estimate):
    pos=account["position"]
    if action=="sell":
        if pos["side"]!=side or dec(pos["available"])<dec(estimate["quantity"]):
            raise ValueError("Insufficient available shares on selected side")
    elif pos["shares"]>0 and pos["side"]!=side:
        raise ValueError("Close opposite position before buying")
    elif account["buying_power"] is None or dec(account["buying_power"])<dec(estimate["estimated_total"]):
        raise ValueError("Insufficient buying power")

def preview(data):
    if set(data)!={"slug","action","side","units","amount"}:
        raise ValueError("Invalid preview request")
    m=_market()
    if data["slug"]!=m["slug"]:
        raise ValueError("Round changed")
    action,side=data["action"],data["side"]
    if action not in ("buy","sell") or side not in ("up","down"):
        raise ValueError("Invalid side/action")
    price=m[side+("_ask" if action=="buy" else "_bid")]
    creds=make_vault().load()
    with httpx.Client(base_url=BASE_URL,timeout=6,follow_redirects=False,trust_env=False) as c:
        account=_account(c,creds,m)
        amount=account["position"]["available"] if action=="sell" else data["amount"]
        order,estimate=build_order(m["slug"],m["up_is_long"],action,side,"shares" if action=="sell" else data["units"],amount,price,m["minimum"],m["tick"])
        _check_position(account,action,side,estimate)
        response=_private(c,creds,"POST","/v1/order/preview",body={"request":order})
        check=response.get("order") or {}
        if check.get("marketSlug")!=m["slug"] or check.get("intent")!=order["intent"] or dec(check.get("quantity"))!=dec(order["quantity"]) or dec(p._usd(check.get("price")))!=dec(order["price"]["value"]) or check.get("state")=="ORDER_STATE_REJECTED":
            raise ValueError("Exchange preview did not verify the order")
        token=secrets.token_hex(24)
        with _lock:
            _pending.clear()
            _pending[token]=(time.monotonic()+10,creds[0],order,estimate,action,side)
        return {**estimate,"token":token,"slug":m["slug"],"action":action,"side":side,"enabled":_enabled()}

def submit(token):
    global _uncertain
    with _lock:
        if not _enabled():
            raise ValueError("Live Polymarket execution is not enabled or requires reconciliation")
        entry=_pending.pop(token,None)
        if not entry or time.monotonic()>entry[0]:
            raise ValueError("Preview expired; obtain another")
        _,key_id,order,estimate,action,side=entry
        creds=make_vault().load()
        if creds[0]!=key_id:
            raise ValueError("Credentials changed")
        m=_market()
        if m["slug"]!=order["marketSlug"] or (("LONG" if (side=="up")==m["up_is_long"] else "SHORT")!=order["intent"].rsplit("_",1)[1]):
            raise ValueError("Market changed")
        with httpx.Client(base_url=BASE_URL,timeout=8,follow_redirects=False,trust_env=False) as c:
            _check_position(_account(c,creds,m),action,side,estimate)
            if time.monotonic()>entry[0] or p.round_slug(time.time())!=m["slug"]:
                raise ValueError("Preview expired or round changed")
            # No automatic retries. A timeout might already have executed.
            _uncertain=True
            response=_private(c,creds,"POST","/v1/orders",body=order,idempotency=token)
            oid=response.get("id")
            executions=response.get("executions") or []
            matching=[e["order"] for e in executions if isinstance(e,dict) and isinstance(e.get("order"),dict) and e["order"].get("id")==oid and e["order"].get("marketSlug")==m["slug"]]
            if not oid or not matching:
                return {"status":"OUTCOME UNKNOWN","order_id":oid}
            last=matching[-1]
            state=last.get("state")
            if state not in ("ORDER_STATE_FILLED","ORDER_STATE_CANCELED","ORDER_STATE_REJECTED","ORDER_STATE_EXPIRED"):
                return {"status":"OUTCOME UNKNOWN","order_id":oid}
            filled=dec(last.get("cumQuantity"))
            if not 0<=filled<=dec(order["quantity"]):
                return {"status":"OUTCOME UNKNOWN","order_id":oid}
            _uncertain=False
            return {"status":state,"order_id":oid,"filled":float(filled)}

def handle(handler,method):
    host=f"127.0.0.1:{handler.server.server_port}"
    h=handler.headers
    if h.get("Host")!=host or h.get("Sec-Fetch-Site","same-origin") not in ("same-origin","none"):
        handler._json(403,{"error":"Local access required"});return
    try:
        if method=="GET" and handler.path=="/api/polymarket/trade/status":
            result=status()
        elif method=="POST" and h.get("Origin")=="http://"+host and h.get("Content-Type")=="application/json" and h.get("X-KalshiEdge-Action")=="polymarket-manual":
            length=int(h.get("Content-Length","0"))
            if not 0<length<=4096:
                raise ValueError("Invalid request length")
            data=json.loads(handler.rfile.read(length))
            if not isinstance(data,dict):
                raise ValueError("Invalid request")
            if handler.path=="/api/polymarket/trade/preview":
                result=preview(data)
            elif handler.path=="/api/polymarket/trade/submit" and set(data)=={"token"} and isinstance(data["token"],str):
                result=submit(data["token"])
            else:
                raise ValueError("Unknown action")
        else:
            handler._json(403,{"error":"Same-origin manual action required"});return
        handler._json(200,result)
    except httpx.HTTPStatusError as e:
        handler._json(502,{"error":"Polymarket HTTP "+str(e.response.status_code)+("; order outcome uncertain; reconcile in Polymarket" if _uncertain else "")})
    except httpx.HTTPError:
        handler._json(502,{"error":"Polymarket connection failed"+("; order outcome uncertain; reconcile in Polymarket" if _uncertain else "")})
    except (ValueError,TypeError,KeyError,OSError,VaultError,InvalidOperation) as e:
        handler._json(409,{"error":str(e)[:160] if type(e) is ValueError else "Polymarket credentials or response unavailable"})
