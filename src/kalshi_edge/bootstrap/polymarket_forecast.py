"""Read-only transfer of the promoted BTC model to verified US BRTI contracts."""
from __future__ import annotations

import math
import statistics
import threading
from pathlib import Path
from . import polymarket_us as p

NS = 10**9
_lock = threading.Lock()
_cached = None


def supported_rules(market):
    index = str(market.get("index_symbol") or "").upper()
    rules = str(market.get("rules") or "").lower()
    # Do not treat international Chainlink markets as US BRTI markets.
    return ("BRTI" in index and "chainlink" not in rules
            and "brti" in rules and ("60" in rules or "sixty" in rules)
            and ("average" in rules or "averaged" in rules)
            and ("greater than or equal" in rules or "at or above" in rules))


def matching_champion(market, live, now):
    if not supported_rules(market) or not isinstance(live, dict):
        return None
    if (live.get("status") != "LIVE" or not str(live.get("market_ticker") or "").startswith("KXBTC15M-")
            or live.get("market_close_ts_ns") != market["end"] * NS
            or live.get("strike") != market.get("strike") or market.get("strike") is None):
        return None
    rec = live.get("latest_prediction") or {}
    ts, score, digest = rec.get("prediction_ts_ns"), rec.get("p_yes"), rec.get("model_hash")
    if (rec.get("status") != "OK" or (rec.get("feed_quality") or {}).get("healthy") is not True
            or type(ts) is not int or not 0 <= now*NS-ts <= 6*NS
            or type(score) not in (float,int) or not math.isfinite(score) or not 0 <= score <= 1
            or not isinstance(digest,str) or len(digest)!=64 or any(c not in "0123456789abcdef" for c in digest)):
        return None
    return result(score, digest, "MATCHED_PROMOTED_MODEL", ts/NS)


def result(score, digest, method, timestamp):
    return {"forecast":"RESEARCH_FORECAST", "p_up":float(score),
            "direction":"UP" if score>=.5 else "DOWN",
            "confidence":max(score,1-score), "model_hash":digest,
            "forecast_method":method, "forecast_ts":timestamp,
            "reason":"TRANSFER_NOT_POLYMARKET_CALIBRATED"}


def reference_samples(payload, now, *, exact=False):
    series = [s for s in payload.get("series",[]) if s.get("asset")==p.ASSET
              and s.get("currency")=="USD" and s.get("bucket")==p.BUCKET]
    if len(series)!=1:
        return {}
    samples={}
    seen=set()
    ambiguous=set()
    for c in series[0].get("candles",[]):
        ts,ticks=p._integer(c.get("timestamp")),p._integer(c.get("tickCount",0))
        if ts is None or not now-600<=ts<now:
            continue
        if ts in seen:
            ambiguous.add(ts)
        seen.add(ts)
        # OHLC close is a usable observed price for research inference even
        # when multiple ticks populated the bucket. It is not an exact
        # single settlement observation in that case.
        if ticks is None or ticks<=0 or (exact and ticks!=1):
            continue
        samples[ts]=p._number(c.get("close"),positive=True)
    return {ts:value for ts,value in samples.items() if ts not in ambiguous}


def _structural_model(root):
    global _cached
    from .live import load_default_model
    pointer=(Path(root)/"models"/"default.json")
    signature=(str(pointer.resolve()),pointer.read_bytes())
    with _lock:
        if _cached is None or _cached[0]!=signature:
            bundle,pipeline=load_default_model(Path(root))
            _cached=(signature,bundle.bundle_sha256,pipeline.structural_model)
        return _cached[1:]


def forecast(root, market, samples, live, now, *, exact_samples=None):
    if not supported_rules(market):
        return {"reason":"UNVERIFIED_BRTI_SETTLEMENT_RULES"}
    if not market.get("strike"):
        return {"reason":"WAITING_FOR_OFFICIAL_STRIKE"}
    if not samples or now-max(samples)-1>6:
        return {"reason":"WAITING_FOR_FRESH_REFERENCE", "reference_sample_count":len(samples), "reference_sample_age":None if not samples else now-max(samples)-1}
    transferred=matching_champion(market,live,now)
    if transferred:
        return transferred
    last=max(samples)
    close=market["end"]
    if not last<close or now>=close:
        return {"reason":"ROUND_CLOSED"}
    returns=[math.log(samples[t]/samples[t-1]) for t in sorted(samples) if t-1 in samples]
    if len(returns)<120:
        return {"reason":"INSUFFICIENT_REFERENCE_HISTORY", "reference_sample_count":len(samples), "reference_return_count":len(returns)}
    volatility=statistics.stdev(returns)
    if not math.isfinite(volatility) or volatility<=0:
        return {"reason":"INVALID_REFERENCE_VOLATILITY"}
    try:
        digest,model=_structural_model(root)
        from .structural import StructuralState, FinalMinuteState, FinalMinuteObservation
        # Bounded research simulations; this is not the full stacked champion.
        model=model.model_copy(update={"simulations":min(512,model.simulations)})
        strike=float(market["strike"])-.005  # rounded-cent inclusive settlement threshold
        if last<close-60:
            score=model.predict_proba(StructuralState(
                current_value=samples[last],strike=strike,seconds_remaining=close-last-1,
                volatility_per_second=volatility,
                recent_return_5s=samples[last]/samples[last-5]-1 if last-5 in samples else 0))
        else:
            times=range(close-60,last+1)
            exact_samples=exact_samples or {}
            if any(t not in exact_samples for t in times):
                return {"reason":"INCOMPLETE_SETTLEMENT_MINUTE", "reference_sample_count":len(samples),
                        "settlement_sample_count":sum(t in exact_samples for t in times),
                        "settlement_samples_required":len(times)}
            observations=tuple(FinalMinuteObservation(second_index=t-(close-60),
                 value=exact_samples[t],source_ts_ns=t*NS) for t in times)
            score=model.predict_final_minute(FinalMinuteState(strike=strike,
                 current_value=samples[last],volatility_per_second=volatility,
                 elapsed_observations=len(observations),observations=observations))
        if not math.isfinite(score) or not 0<=score<=1:
            return {"reason":"INVALID_MODEL_OUTPUT"}
        return result(score,digest,"PROMOTED_STRUCTURAL_TRANSFER",last+1)
    except Exception as exc:
        return {"reason":"PROMOTED_MODEL_UNAVAILABLE: "+type(exc).__name__}
