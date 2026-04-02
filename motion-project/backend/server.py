"""
Motion Backend v2 — Flask + Signal Engine
Run: python server.py
- Serves candle data (Binance + Yahoo Finance)
- Background signal engine: scans 9 pairs every 1h candle close
- Detects Fibonacci swings, tracks signal state changes
- Emits cancel/replace events when swing shifts
- /api/signals — live signal state for all pairs
- /api/signals/events — recent signal change log
"""

from flask import Flask, jsonify, request
from flask_cors import CORS
import urllib.request
import urllib.parse
import json
import time
import hmac
import hashlib
import os
import threading
from datetime import datetime, timezone
from copy import deepcopy

# ── Config ────────────────────────────────────────────────────────────────────
try:
    import config as _cfg
    API_KEY    = _cfg.API_KEY
    API_SECRET = _cfg.API_SECRET
    TESTNET    = _cfg.TESTNET
except:
    API_KEY    = ""
    API_SECRET = ""
    TESTNET    = True

# ── Cache ─────────────────────────────────────────────────────────────────────
CACHE_TTL         = 300
CACHE_TTL_LONG    = 3600
_cache            = {}
_cache_lock       = threading.Lock()

def cache_get(key, ttl=None):
    if ttl is None:
        ttl = CACHE_TTL_LONG if key.startswith("yahoo_") else CACHE_TTL
    with _cache_lock:
        if key in _cache:
            ts, data = _cache[key]
            if time.time() - ts < ttl:
                return data
    return None

def cache_set(key, data):
    with _cache_lock:
        _cache[key] = (time.time(), data)

app  = Flask(__name__)
CORS(app)

# ── Symbol maps ───────────────────────────────────────────────────────────────
SYMBOL_MAP = {
    "XAU-USD": "PAXGUSDT",
    "ETH-USD": "ETHUSDT",
    "BTC-USD": "BTCUSDT",
    "BNB-USD": "BNBUSDT",
    "SOL-USD": "SOLUSDT",
    "XRP-USD": "XRPUSDT",
}

INTERVAL_MAP = {
    "1m": "1m", "5m": "5m", "15m": "15m",
    "1h": "1h", "1d": "1d", "1wk": "1w",
}

LOOKBACK_DAYS = {
    "1m": 7, "5m": 60, "15m": 180,
    "1h": 730, "1d": 1825, "1wk": 3650,
}

BINANCE_SPOT    = "https://api.binance.com"
BINANCE_FUTURES = "https://testnet.binancefuture.com" if TESTNET else "https://fapi.binance.com"
BINANCE_KLINES  = f"{BINANCE_SPOT}/api/v3/klines"

# ═══════════════════════════════════════════════════════════════════════════════
# SIGNAL ENGINE — 9 live pairs, 1h timeframe
# Runs in a background thread, checks every closed 1h candle
# ═══════════════════════════════════════════════════════════════════════════════

# The 9 live pairs + their data source
SIGNAL_PAIRS = [
    {"sym": "XAU-USD",  "short": "XAU/USD", "src": "binance"},
    {"sym": "GBPJPY=X", "short": "GBP/JPY", "src": "yahoo"},
    {"sym": "EURCHF=X", "short": "EUR/CHF", "src": "yahoo"},
    {"sym": "GBPCHF=X", "short": "GBP/CHF", "src": "yahoo"},
    {"sym": "USDCAD=X", "short": "USD/CAD", "src": "yahoo"},
    {"sym": "CADCHF=X", "short": "CAD/CHF", "src": "yahoo"},
    {"sym": "AUDUSD=X", "short": "AUD/USD", "src": "yahoo"},
    {"sym": "EURGBP=X", "short": "EUR/GBP", "src": "yahoo"},
    {"sym": "AUDCHF=X", "short": "AUD/CHF", "src": "yahoo"},
]

# Signal store — keyed by sym
# Each entry: { sym, short, type (bull/bear), entry, sl, tp, rr, swingKey,
#               status (waiting/at_zone/filled/cancelled/invalid),
#               detectedAt, updatedAt }
_signals     = {}
_signal_lock = threading.Lock()

# Event log — recent signal changes (max 100)
_events      = []
_events_lock = threading.Lock()
MAX_EVENTS   = 100

def log_event(event_type, sym, short, detail="", old_entry=None, new_entry=None):
    """Log a signal change event."""
    evt = {
        "time":      int(time.time() * 1000),
        "timeStr":   datetime.now(timezone.utc).strftime("%H:%M:%S"),
        "type":      event_type,   # NEW / UPDATE / CANCEL / FILL / INVALID
        "sym":       sym,
        "short":     short,
        "detail":    detail,
        "oldEntry":  old_entry,
        "newEntry":  new_entry,
    }
    with _events_lock:
        _events.insert(0, evt)
        if len(_events) > MAX_EVENTS:
            _events.pop()
    print(f"[SIGNAL] {evt['timeStr']} {event_type} {short}: {detail}")

# ── Swing detection (mirrors backtest engine exactly) ─────────────────────────

PIVOT_N    = 3
SWING_WIN  = 200
MIN_SWING  = 0.003   # 0.3% minimum swing size
FIB_LEVEL  = 0.618

def get_pivots(candles, n):
    highs, lows = [], []
    for i in range(n, len(candles) - n):
        is_h = all(candles[i]["high"] > candles[i-j]["high"] and
                   candles[i]["high"] > candles[i+j]["high"]
                   for j in range(1, n+1))
        is_l = all(candles[i]["low"] < candles[i-j]["low"] and
                   candles[i]["low"] < candles[i+j]["low"]
                   for j in range(1, n+1))
        if is_h: highs.append({"i": i, "price": candles[i]["high"], "time": candles[i]["time"]})
        if is_l: lows.append( {"i": i, "price": candles[i]["low"],  "time": candles[i]["time"]})
    return highs, lows

def find_swing(candles):
    if len(candles) < SWING_WIN:
        return None
    sl     = candles[-SWING_WIN:]
    offset = len(candles) - SWING_WIN
    highs, lows = get_pivots(sl, PIVOT_N)
    if not highs or not lows:
        return None
    cur = candles[-1]["close"]

    # ── Bull setup ────────────────────────────────────────────
    # Conditions:
    #   1. Price is ABOVE the swing low (setup not invalidated)
    #   2. Price is BELOW the swing high (hasn't blown past TP already)
    #   3. Swing is large enough
    bull_swings = []
    for hi in reversed(highs):
        sh = hi
        prior_lows = [l for l in lows if l["i"] < sh["i"]]
        if not prior_lows:
            continue
        sl_pt     = min(prior_lows, key=lambda x: x["price"])
        swing_pct = (sh["price"] - sl_pt["price"]) / sl_pt["price"]
        if swing_pct < MIN_SWING:
            continue
        # Invalidated if price closed significantly below swing low (>0.5% past TP)
        if cur < sl_pt["price"] * 0.995:
            continue
        # Already ran past target if price is above swing high (>0.5% past entry)
        if cur > sh["price"] * 1.005:
            continue
        bull_swings.append({
            "type":      "bull",
            "swingHigh": {"price": sh["price"],    "time": candles[offset + sh["i"]]["time"]},
            "swingLow":  {"price": sl_pt["price"], "time": candles[offset + sl_pt["i"]]["time"]},
            "score":     swing_pct,
        })

    # ── Bear setup ────────────────────────────────────────────
    # Conditions:
    #   1. Price is BELOW the swing high (setup not invalidated)
    #   2. Price is ABOVE the swing low (hasn't blown past TP already)
    #   3. Swing is large enough
    bear_swings = []
    for li in reversed(lows):
        sl_pt = li
        prior_highs = [h for h in highs if h["i"] < sl_pt["i"]]
        if not prior_highs:
            continue
        sh        = max(prior_highs, key=lambda x: x["price"])
        swing_pct = (sh["price"] - sl_pt["price"]) / sh["price"]
        if swing_pct < MIN_SWING:
            continue
        # Invalidated if price closed significantly above swing high (>0.5% past TP)
        if cur > sh["price"] * 1.005:
            continue
        # Already ran past target if price is below swing low (>0.5% past entry)
        if cur < sl_pt["price"] * 0.995:
            continue
        bear_swings.append({
            "type":      "bear",
            "swingHigh": {"price": sh["price"],    "time": candles[offset + sh["i"]]["time"]},
            "swingLow":  {"price": sl_pt["price"], "time": candles[offset + sl_pt["i"]]["time"]},
            "score":     swing_pct,
        })

    # ── Pick best setup — skip played-out swings ─────────────
    # Try most recent bull first, then most recent bear.
    # For each candidate, check if it already played out (entry hit then SL/TP).
    # If yes, skip it and try the next one — automatic reset logic.
    all_candidates = bull_swings + bear_swings  # bull preferred, then bear

    for candidate in all_candidates:
        sw       = candidate
        is_bull  = sw["type"] == "bull"
        rng      = sw["swingHigh"]["price"] - sw["swingLow"]["price"]
        entry_p  = sw["swingHigh"]["price"] - FIB_LEVEL * rng if is_bull                    else sw["swingLow"]["price"] + FIB_LEVEL * rng
        sl_p     = sw["swingLow"]["price"]  if is_bull else sw["swingHigh"]["price"]
        tp_p     = sw["swingHigh"]["price"] if is_bull else sw["swingLow"]["price"]

        # Check candles after the swing was fully formed
        start_t  = max(sw["swingHigh"]["time"], sw["swingLow"]["time"])
        post     = [c for c in candles if c["time"] > start_t]

        entry_touched   = False
        played_out      = False
        for c in post:
            if not entry_touched:
                if is_bull  and c["low"]  <= entry_p * 1.001: entry_touched = True
                if not is_bull and c["high"] >= entry_p * 0.999: entry_touched = True
            else:
                if is_bull  and (c["low"] <= sl_p or c["high"] >= tp_p):
                    played_out = True; break
                if not is_bull and (c["high"] >= sl_p or c["low"] <= tp_p):
                    played_out = True; break

        if played_out:
            continue   # this swing is done — try next candidate

        # Found a valid unplayed swing
        return {
            "type":         sw["type"],
            "swingHigh":    sw["swingHigh"],
            "swingLow":     sw["swingLow"],
            "entryTouched": entry_touched,
        }

    return None

def fib_price(swing, r):
    rng = swing["swingHigh"]["price"] - swing["swingLow"]["price"]
    if swing["type"] == "bull":
        return swing["swingHigh"]["price"] - r * rng
    else:
        return swing["swingLow"]["price"] + r * rng

def swing_key(swing):
    """Unique fingerprint for a swing — changes when swing shifts."""
    if not swing:
        return None
    return f"{swing['type']}_{swing['swingLow']['price']:.6f}_{swing['swingHigh']['price']:.6f}"

def is_at_zone(current_price, entry_price, tolerance_pct=0.002):
    """Price is within 0.2% of the entry level."""
    return abs(current_price - entry_price) / entry_price < tolerance_pct

# ── Candle fetching (used by signal engine) ───────────────────────────────────

def _get(url):
    req  = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"})
    resp = urllib.request.urlopen(req, timeout=15)
    return json.loads(resp.read().decode())

def fetch_page(symbol, interval, start_ms, end_ms):
    params = {"symbol": symbol, "interval": interval,
              "startTime": start_ms, "endTime": end_ms, "limit": 1000}
    return _get(BINANCE_KLINES + "?" + urllib.parse.urlencode(params))

def fetch_all_klines(symbol, interval):
    days    = LOOKBACK_DAYS.get(interval, 60)
    now     = int(datetime.now(timezone.utc).timestamp() * 1000)
    start   = now - (days * 24 * 3600 * 1000)
    ms_per  = {"1m":60000,"5m":300000,"15m":900000,"1h":3600000,"1d":86400000,"1wk":604800000}.get(interval, 3600000)
    all_k   = []
    cur     = start
    while cur < now:
        end = min(cur + 1000 * ms_per, now)
        try:
            batch = fetch_page(symbol, interval, cur, end)
        except Exception as e:
            print(f"  [page error] {symbol} {interval}: {e}")
            break
        if not batch:
            break
        all_k.extend(batch)
        cur = int(batch[-1][0]) + ms_per
        if len(batch) < 1000:
            break
    return all_k

def klines_to_candles(klines):
    out = []
    for k in klines:
        try:
            out.append({"time": int(k[0]), "open": round(float(k[1]),6),
                        "high": round(float(k[2]),6), "low": round(float(k[3]),6),
                        "close": round(float(k[4]),6), "volume": round(float(k[5]),2)})
        except:
            continue
    return out

def fetch_yahoo_candles(symbol, interval="1h"):
    try:
        import yfinance as yf
        yf_iv     = {"1h":"1h","1d":"1d","15m":"15m"}.get(interval,"1h")
        yf_period = {"1h":"730d","1d":"5y","15m":"60d"}.get(interval,"730d")
        df = yf.Ticker(symbol).history(period=yf_period, interval=yf_iv, auto_adjust=True)
        if df.empty:
            return []
        out = []
        for ts, row in df.iterrows():
            out.append({"time": int(ts.timestamp()*1000),
                        "open": float(row["Open"]), "high": float(row["High"]),
                        "low": float(row["Low"]),   "close": float(row["Close"]),
                        "volume": float(row.get("Volume",0))})
        return out
    except Exception as e:
        print(f"  [yahoo error] {symbol}: {e}")
        return []

def fetch_candles_for_pair(pair_info, interval="1h"):
    """Fetch candles for a pair — uses cache if fresh enough."""
    sym = pair_info["sym"]
    src = pair_info["src"]
    key = f"sig_{sym}_{interval}"

    # For signal engine: cache for 55 minutes (refresh every closed candle)
    cached = cache_get(key, ttl=3300)
    if cached:
        return cached

    if src == "binance":
        b_sym = SYMBOL_MAP.get(sym, sym.replace("-",""))
        b_iv  = INTERVAL_MAP.get(interval, "1h")
        raw   = fetch_all_klines(b_sym, b_iv)
        candles = klines_to_candles(raw)
    else:
        candles = fetch_yahoo_candles(sym, interval)

    if candles:
        cache_set(key, candles)
    return candles

# ── Core signal scan — run for one pair ──────────────────────────────────────

def scan_pair(pair_info):
    """
    Scan one pair for a fib setup.
    Returns updated signal dict or None if no setup found.
    """
    sym   = pair_info["sym"]
    short = pair_info["short"]
    now   = int(time.time() * 1000)

    try:
        candles = fetch_candles_for_pair(pair_info, "1h")
        if len(candles) < SWING_WIN + 10:
            return None

        swing = find_swing(candles)
        if not swing:
            return None

        cur_price = candles[-1]["close"]
        entry     = fib_price(swing, FIB_LEVEL)
        sl        = swing["swingLow"]["price"]  if swing["type"] == "bull" else swing["swingHigh"]["price"]
        tp        = swing["swingHigh"]["price"] if swing["type"] == "bull" else swing["swingLow"]["price"]
        risk      = abs(entry - sl)
        reward    = abs(tp - entry)
        rr        = round(reward / risk, 2) if risk > 0 else 0
        at_zone   = is_at_zone(cur_price, entry)
        sk        = swing_key(swing)

        return {
            "sym":         sym,
            "short":       short,
            "type":        swing["type"],
            "entry":       round(entry, 6),
            "sl":          round(sl, 6),
            "tp":          round(tp, 6),
            "rr":          rr,
            "swingHigh":   round(swing["swingHigh"]["price"], 6),
            "swingLow":    round(swing["swingLow"]["price"], 6),
            "currentPrice":round(cur_price, 6),
            "atZone":      at_zone,
            "entryTouched":swing.get("entryTouched", False),
            "swingKey":    sk,
            "status":      "at_zone" if at_zone else "waiting",
            "updatedAt":   now,
        }

    except Exception as e:
        print(f"  [scan error] {short}: {e}")
        return None

# ── Signal engine — background thread ────────────────────────────────────────

def _ms_to_next_candle_close(interval_ms=3_600_000, buffer_ms=30_000):
    """Milliseconds until the next 1h candle close + 30s buffer."""
    now_ms    = int(time.time() * 1000)
    next_close = ((now_ms // interval_ms) + 1) * interval_ms
    return max(0, next_close - now_ms + buffer_ms)

def signal_engine_loop():
    """
    Background thread.
    - On startup: immediate full scan
    - Then: waits for next 1h candle close and scans again
    - Detects NEW / UPDATE (swing shifted) / CANCEL / INVALID events
    """
    print("\n⚙  Signal engine starting — initial scan…")
    time.sleep(5)   # Let Flask start first

    while True:
        try:
            _run_full_scan()
        except Exception as e:
            print(f"[engine error] {e}")

        # Sleep until just after next 1h candle close
        wait_ms = _ms_to_next_candle_close()
        print(f"  [engine] Next scan in {wait_ms/60000:.1f} min")
        time.sleep(wait_ms / 1000)

def _run_full_scan():
    """Scan all 9 pairs and update signal state."""
    print(f"\n  [scan] {datetime.now(timezone.utc).strftime('%H:%M:%S UTC')} — scanning {len(SIGNAL_PAIRS)} pairs")
    now = int(time.time() * 1000)

    # Purge any signals for pairs no longer in SIGNAL_PAIRS (e.g. EUR/JPY removed)
    valid_syms = {p["sym"] for p in SIGNAL_PAIRS}
    with _signal_lock:
        stale = [s for s in list(_signals.keys()) if s not in valid_syms]
        for s in stale:
            print(f"  [purge] Removing stale signal for {s}")
            del _signals[s]

    for pair_info in SIGNAL_PAIRS:
        sym   = pair_info["sym"]
        short = pair_info["short"]

        new_sig = scan_pair(pair_info)

        with _signal_lock:
            old_sig = _signals.get(sym)

            if new_sig is None:
                # No swing found — if we had a signal, mark it gone
                if old_sig and old_sig.get("status") not in ("cancelled", "invalid"):
                    old_sig["status"]    = "invalid"
                    old_sig["updatedAt"] = now
                    log_event("INVALID", sym, short,
                              detail="No valid swing detected",
                              old_entry=old_sig.get("entry"))
                    _signals[sym] = old_sig
                continue

            if old_sig is None:
                # Brand new signal
                new_sig["detectedAt"] = now
                _signals[sym] = new_sig
                log_event("NEW", sym, short,
                          detail=f"{new_sig['type'].upper()} entry {new_sig['entry']} SL {new_sig['sl']} TP {new_sig['tp']} R:R 1:{new_sig['rr']}",
                          new_entry=new_sig["entry"])

            elif new_sig["swingKey"] != old_sig.get("swingKey"):
                # Swing shifted — UPDATE (cancel old, place new)
                new_sig["detectedAt"] = old_sig.get("detectedAt", now)
                _signals[sym] = new_sig
                log_event("UPDATE", sym, short,
                          detail=f"Swing shifted → new entry {new_sig['entry']} (was {old_sig.get('entry')})",
                          old_entry=old_sig.get("entry"),
                          new_entry=new_sig["entry"])

            else:
                # Same swing — just refresh price + zone status
                old_sig["currentPrice"] = new_sig["currentPrice"]
                old_sig["atZone"]       = new_sig["atZone"]
                old_sig["updatedAt"]    = now
                if new_sig["atZone"] and old_sig["status"] == "waiting":
                    old_sig["status"] = "at_zone"
                    log_event("AT_ZONE", sym, short,
                              detail=f"Price entered 61.8% zone at {new_sig['currentPrice']}",
                              new_entry=old_sig["entry"])
                elif not new_sig["atZone"] and old_sig["status"] == "at_zone":
                    old_sig["status"] = "waiting"
                _signals[sym] = old_sig

    print(f"  [scan] done — {len(_signals)} active signals")

# ── HTTP helpers ──────────────────────────────────────────────────────────────
def _sign(params):
    query = urllib.parse.urlencode(params)
    return hmac.new(API_SECRET.encode(), query.encode(), hashlib.sha256).hexdigest()

def _private_get(path, params=None):
    params = params or {}
    params["timestamp"] = int(time.time() * 1000)
    params["signature"] = _sign(params)
    url  = BINANCE_FUTURES + path + "?" + urllib.parse.urlencode(params)
    req  = urllib.request.Request(url, headers={"User-Agent":"Mozilla/5.0","X-MBX-APIKEY":API_KEY})
    resp = urllib.request.urlopen(req, timeout=10)
    return json.loads(resp.read().decode())

# ═══════════════════════════════════════════════════════════════════════════════
# ROUTES — Signal Engine
# ═══════════════════════════════════════════════════════════════════════════════

@app.route("/api/signals")
def get_signals():
    """
    Live signal state for all 9 pairs.
    Motion polls this every 30s to update the Signals tab.
    Response: { signals: [...], scanTime: ms, count: N }
    """
    with _signal_lock:
        signals_out = list(_signals.values())
    return jsonify({
        "signals":  signals_out,
        "count":    len(signals_out),
        "scanTime": int(time.time() * 1000),
    })

@app.route("/api/signals/<sym>")
def get_signal(sym):
    """Signal for a specific pair."""
    sym = urllib.parse.unquote(sym)
    with _signal_lock:
        sig = _signals.get(sym)
    if not sig:
        return jsonify({"error": f"No signal for {sym}"}), 404
    return jsonify(sig)

@app.route("/api/signals/events")
def get_events():
    """
    Recent signal change events — used by Motion event log.
    Query: ?limit=20
    """
    limit = int(request.args.get("limit", 20))
    with _events_lock:
        events_out = _events[:limit]
    return jsonify({"events": events_out, "count": len(events_out)})

@app.route("/api/signals/scan", methods=["POST"])
def force_scan():
    """Force an immediate scan — useful for testing."""
    threading.Thread(target=_run_full_scan, daemon=True).start()
    return jsonify({"status": "scan triggered"})

@app.route("/api/signals/mark_filled", methods=["POST"])
def mark_filled():
    """
    Mark a signal as filled — called by MT5 bridge when order executes.
    Body: { sym: "GBPJPY=X" }
    """
    data = request.get_json() or {}
    sym  = data.get("sym","")
    with _signal_lock:
        if sym in _signals:
            _signals[sym]["status"] = "filled"
            _signals[sym]["filledAt"] = int(time.time() * 1000)
            short = _signals[sym].get("short", sym)
    log_event("FILL", sym, short, detail="Order filled by MT5 bridge")
    return jsonify({"status": "ok"})

@app.route("/api/signals/mark_cancelled", methods=["POST"])
def mark_cancelled():
    """
    Mark a signal as cancelled — called by MT5 bridge on order cancel.
    Body: { sym: "GBPJPY=X" }
    """
    data  = request.get_json() or {}
    sym   = data.get("sym","")
    short = sym
    with _signal_lock:
        if sym in _signals:
            short = _signals[sym].get("short", sym)
            _signals[sym]["status"]      = "cancelled"
            _signals[sym]["cancelledAt"] = int(time.time() * 1000)
    log_event("CANCEL", sym, short, detail="Cancelled by MT5 bridge")
    return jsonify({"status": "ok"})

# ═══════════════════════════════════════════════════════════════════════════════
# ROUTES — Market Data (unchanged from v1)
# ═══════════════════════════════════════════════════════════════════════════════

@app.route("/api/candles")
def candles():
    symbol   = request.args.get("symbol", "BTC-USD")
    interval = request.args.get("interval", "1h")
    b_sym    = SYMBOL_MAP.get(symbol, symbol.replace("-",""))
    b_iv     = INTERVAL_MAP.get(interval, "1h")
    key      = f"{b_sym}_{b_iv}"
    cached   = cache_get(key)
    if cached:
        return jsonify(cached)
    try:
        klines      = fetch_all_klines(b_sym, b_iv)
        candles_out = klines_to_candles(klines)
        if not candles_out:
            return jsonify({"error": f"No data for {symbol}"}), 404
        result = {"symbol": symbol, "interval": interval, "candles": candles_out}
        cache_set(key, result)
        return jsonify(result)
    except Exception as e:
        return jsonify({"error": str(e)}), 500

@app.route("/api/yahoo")
def yahoo_candles():
    symbol   = request.args.get("symbol", "EURUSD=X")
    interval = request.args.get("interval", "1h")
    key      = f"yahoo_{symbol}_{interval}"
    cached   = cache_get(key)
    if cached:
        return jsonify(cached)
    try:
        candles_out = fetch_yahoo_candles(symbol, interval)
        if not candles_out:
            return jsonify({"error": f"No data from Yahoo for {symbol}"}), 404
        result = {"symbol": symbol, "interval": interval, "candles": candles_out}
        cache_set(key, result)
        return jsonify(result)
    except Exception as e:
        return jsonify({"error": str(e)}), 500

@app.route("/api/quotes")
def quotes():
    symbols = request.args.get("symbols","").split(",")
    results = {}
    for sym in symbols:
        sym   = sym.strip()
        # Forex quotes via Yahoo
        if "=" in sym or sym.endswith("=X"):
            try:
                import yfinance as yf
                t = yf.Ticker(sym)
                info = t.fast_info
                results[sym] = {
                    "price":     round(float(info.last_price), 6),
                    "changePct": round(float(getattr(info,"regular_market_change_percent",0)), 4),
                }
            except:
                pass
            continue
        b_sym = SYMBOL_MAP.get(sym, sym.replace("-",""))
        try:
            data = _get(f"{BINANCE_SPOT}/api/v3/ticker/24hr?symbol={b_sym}")
            results[sym] = {"price": round(float(data["lastPrice"]),6),
                            "changePct": round(float(data["priceChangePercent"]),4)}
        except:
            pass
    return jsonify(results)

@app.route("/api/quote")
def quote():
    symbol = request.args.get("symbol","BTC-USD")
    b_sym  = SYMBOL_MAP.get(symbol, symbol.replace("-",""))
    try:
        data = _get(f"{BINANCE_SPOT}/api/v3/ticker/24hr?symbol={b_sym}")
        return jsonify({"symbol": symbol,
                        "price":     round(float(data["lastPrice"]),6),
                        "changePct": round(float(data["priceChangePercent"]),4),
                        "high":      round(float(data["highPrice"]),6),
                        "low":       round(float(data["lowPrice"]),6),
                        "volume":    round(float(data["volume"]),2)})
    except Exception as e:
        return jsonify({"error": str(e)}), 500

@app.route("/api/bot/status")
def bot_status():
    try:
        import config as _cfg
        status_file = _cfg.BOT_STATUS_FILE
    except:
        status_file = "bot_status.json"
    if os.path.exists(status_file):
        with open(status_file) as f:
            return jsonify(json.load(f))
    return jsonify({"running": False, "open_positions": [], "stats": {}, "recent_trades": []})

@app.route("/api/account/balance")
def account_balance():
    if not API_KEY:
        return jsonify({"error": "No API key configured"}), 401
    try:
        data = _private_get("/fapi/v2/balance")
        for asset in data:
            if asset["asset"] == "USDT":
                return jsonify({"balance":   round(float(asset["balance"]),2),
                                "available": round(float(asset["availableBalance"]),2),
                                "unrealized":round(float(asset["crossUnPnl"]),2)})
        return jsonify({"error": "USDT not found"}), 404
    except Exception as e:
        return jsonify({"error": str(e)}), 500

@app.route("/api/risk/status")
def risk_status():
    """
    Live risk manager state — balance, drawdown, daily P&L, halt status.
    Read from risk_state.json written by risk_manager.py via the bridge.
    """
    try:
        with open("risk_state.json") as f:
            data = json.load(f)
        return jsonify(data)
    except FileNotFoundError:
        return jsonify({"halted": False, "note": "Bridge not running yet"})
    except Exception as e:
        return jsonify({"error": str(e)}), 500

@app.route("/api/health")
def health():
    with _signal_lock:
        sig_count = len(_signals)
    with _events_lock:
        evt_count = len(_events)
    return jsonify({
        "status":       "ok",
        "time":         datetime.now(timezone.utc).isoformat(),
        "signals":      sig_count,
        "events":       evt_count,
        "pairs":        len(SIGNAL_PAIRS),
    })

# Serve Motion HTML directly
@app.route("/motion")
@app.route("/")
def serve_motion():
    """Serve Motion frontend — so you can access it at http://VPS_IP:5000"""
    import os
    # Look for motion_fib.html in same directory as server.py
    for name in ["motion_fib.html", "motion.html", "index.html"]:
        path = os.path.join(os.path.dirname(os.path.abspath(__file__)), name)
        if os.path.exists(path):
            with open(path, encoding="utf-8") as f:
                return f.read(), 200, {"Content-Type": "text/html"}
    return "Motion frontend not found. Place motion_fib.html in the same folder as server.py.", 404

# ── Cache warmup + engine start ───────────────────────────────────────────────

def warmup_cache():
    """Pre-load 1h candles for all 9 signal pairs."""
    def _load():
        print("\n🔄  Warming cache for 9 signal pairs…")
        for pair_info in SIGNAL_PAIRS:
            try:
                candles = fetch_candles_for_pair(pair_info, "1h")
                print(f"   ✓ {pair_info['short']}: {len(candles)} candles")
            except Exception as e:
                print(f"   ✗ {pair_info['short']}: {e}")
        print("✅  Cache warm\n")
        # Kick off first scan right after warmup
        _run_full_scan()
    threading.Thread(target=_load, daemon=True).start()

if __name__ == "__main__":
    print("\n✅  Motion Signal Engine v2")
    print("   http://localhost:5000")
    print("   http://localhost:5000/motion  ← serves the UI")
    print("   http://localhost:5000/api/signals  ← live signals")
    print("   Ctrl+C to stop\n")

    # Start signal engine background thread
    threading.Thread(target=signal_engine_loop, daemon=True).start()

    # Warm cache
    warmup_cache()

    app.run(host="0.0.0.0", port=5000, debug=False)