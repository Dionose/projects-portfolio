"""
MOTION MT5 Bridge
─────────────────────────────────────────────────────────────────
Connects Motion's signal engine to MetaTrader 5.
Runs alongside server.py on the same machine as your MT5 terminal.

What it does:
  - Polls /api/signals/events every BRIDGE_POLL_INTERVAL seconds
  - NEW signal    → place pending Buy/Sell Limit order with SL + TP
  - UPDATE signal → cancel old pending order, place new one at new level
  - INVALID signal→ cancel pending order (swing broken, no longer valid)
  - Order fill    → detected via MT5, notifies server (mark_filled)
  - Order cancel  → detected via MT5, notifies server (mark_cancelled)

Requirements:
  pip install MetaTrader5
  MT5 terminal must be open and logged into your prop firm account
  Algorithmic trading must be enabled in MT5 Tools → Options → Expert Advisors

Run: python mt5_bridge.py
"""

import time
import json
import urllib.request
import urllib.parse
import threading
from datetime import datetime, timezone

try:
    import MetaTrader5 as mt5
    MT5_AVAILABLE = True
except ImportError:
    MT5_AVAILABLE = False
    print("⚠  MetaTrader5 package not installed. Run: pip install MetaTrader5")
    print("   Running in DRY RUN mode — orders will be logged but not placed.\n")

import config as cfg
from risk_manager import RiskManager

# Single shared instance — tracks state across all calls
_rm = RiskManager()

# ── Logging ───────────────────────────────────────────────────
def log(msg, level="INFO"):
    ts = datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M:%S")
    print(f"[{ts}] [{level}] {msg}")

# ── HTTP helpers ──────────────────────────────────────────────
def _get(path):
    url = cfg.SERVER_URL + path
    req = urllib.request.Request(url, headers={"User-Agent": "MotionBridge/1.0"})
    res = urllib.request.urlopen(req, timeout=10)
    return json.loads(res.read().decode())

def _post(path, body):
    url  = cfg.SERVER_URL + path
    data = json.dumps(body).encode()
    req  = urllib.request.Request(url, data=data, headers={
        "User-Agent":   "MotionBridge/1.0",
        "Content-Type": "application/json",
    })
    res  = urllib.request.urlopen(req, timeout=10)
    return json.loads(res.read().decode())

# ── MT5 helpers ───────────────────────────────────────────────

def mt5_connect():
    """Initialize MT5 connection."""
    if not MT5_AVAILABLE:
        return True   # dry run always "connected"

    kwargs = {}
    if cfg.MT5_LOGIN:    kwargs["login"]    = cfg.MT5_LOGIN
    if cfg.MT5_PASSWORD: kwargs["password"] = cfg.MT5_PASSWORD
    if cfg.MT5_SERVER:   kwargs["server"]   = cfg.MT5_SERVER
    if cfg.MT5_PATH:     kwargs["path"]     = cfg.MT5_PATH

    if not mt5.initialize(**kwargs):
        log(f"MT5 init failed: {mt5.last_error()}", "ERROR")
        return False

    info = mt5.account_info()
    if info is None:
        log(f"MT5 account info failed: {mt5.last_error()}", "ERROR")
        return False

    log(f"MT5 connected — Account #{info.login} | Balance: ${info.balance:,.2f} | Server: {info.server}")

    # Auto-sync account balance to risk manager peak tracker
    # This ensures drawdown is calculated from actual balance, not config
    if hasattr(_rm, '_peak_balance') and (_rm._peak_balance is None or _rm._peak_balance < info.balance):
        _rm._peak_balance = info.balance
        _rm._save_state()
        log(f"Peak balance set to ${info.balance:,.2f} from MT5")

    return True

def mt5_symbol(sym):
    """Convert Motion sym to MT5 broker symbol."""
    return cfg.MT5_SYMBOL_MAP.get(sym, sym.replace("=X","").replace("-",""))

def get_lot_size(sym_motion, sl_price, entry_price):
    """
    Calculate lot size to risk exactly RISK_PER_TRADE USD.
    lot_size = RISK_PER_TRADE / (pip_distance * pip_value_per_lot)
    """
    if not MT5_AVAILABLE:
        return 0.01   # dry run placeholder

    broker_sym = mt5_symbol(sym_motion)
    info       = mt5.symbol_info(broker_sym)
    if info is None:
        log(f"Symbol info not found for {broker_sym}", "WARN")
        return 0.01

    # Distance in price units between entry and SL
    sl_distance = abs(entry_price - sl_price)
    if sl_distance == 0:
        return info.volume_min

    # Tick value: how much 1 lot moves per tick
    # pip_value_per_lot = (tick_size / tick_size) * tick_value = tick_value
    # For a full pip: pip_value = (point * 10 / tick_size) * tick_value
    tick_value  = info.trade_tick_value   # USD per lot per tick move
    tick_size   = info.trade_tick_size    # price per tick

    if tick_size == 0:
        return info.volume_min

    # Value of 1 lot moving sl_distance in USD
    value_per_lot = (sl_distance / tick_size) * tick_value

    if value_per_lot == 0:
        return info.volume_min

    raw_lot = cfg.RISK_PER_TRADE / value_per_lot

    # Clamp to broker's allowed range and round to step
    # Use round() with decimal precision to avoid floating point artifacts
    step    = info.volume_step
    min_lot = info.volume_min
    max_lot = info.volume_max

    # Determine decimal places from step size (e.g. 0.01 → 2, 0.1 → 1)
    step_decimals = max(0, -int(f"{step:.10f}".rstrip('0').find('.')) + 1) if '.' in f"{step}" else 0
    step_decimals = len(f"{step:.10f}".rstrip('0').split('.')[-1]) if '.' in f"{step:.10f}".rstrip('0') else 0

    raw_stepped = round(raw_lot / step) * step
    lot         = round(max(min_lot, min(max_lot, raw_stepped)), step_decimals)

    log(f"  Lot calc {broker_sym}: SL dist={sl_distance:.5f} | val/lot=${value_per_lot:.2f} | raw={raw_lot:.4f} → {lot} lots")
    return lot

def place_pending_order(sym_motion, signal):
    """
    Place a Buy Limit (bull) or Sell Limit (bear) pending order.
    Returns MT5 order ticket number, or None on failure.
    """
    broker_sym = mt5_symbol(sym_motion)
    is_bull    = signal["type"] == "bull"
    order_type = mt5.ORDER_TYPE_BUY_LIMIT if is_bull else mt5.ORDER_TYPE_SELL_LIMIT
    entry      = signal["entry"]
    sl         = signal["sl"]
    tp         = signal["tp"]
    lot        = get_lot_size(sym_motion, sl, entry)

    log(f"  Placing {'BUY LIMIT' if is_bull else 'SELL LIMIT'} | {broker_sym} | "
        f"Entry={entry} SL={sl} TP={tp} | {lot} lots | Risk ~${cfg.RISK_PER_TRADE:,}")

    if not MT5_AVAILABLE:
        log(f"  [DRY RUN] Would place order — {broker_sym} {'BUY' if is_bull else 'SELL'} LIMIT @ {entry}", "DRY")
        return 999999   # fake ticket for dry run

    # Ensure symbol is visible in MT5
    if not mt5.symbol_select(broker_sym, True):
        log(f"  Cannot select symbol {broker_sym}: {mt5.last_error()}", "ERROR")
        return None

    # Normalize prices to broker's tick size — prevents "Invalid price" errors
    sym_info = mt5.symbol_info(broker_sym)
    if sym_info:
        digits = sym_info.digits
        entry  = round(entry, digits)
        sl     = round(sl,    digits)
        tp     = round(tp,    digits)
        log(f"  Prices normalized to {digits} digits: entry={entry} sl={sl} tp={tp}")

        # Validate pending order price makes sense vs current market
        # Buy Limit must be BELOW current ask
        # Sell Limit must be ABOVE current bid
        ask = sym_info.ask
        bid = sym_info.bid
        if is_bull and entry >= ask:
            log(f"  {broker_sym}: entry {entry} >= ask {ask} — Buy Limit would fill immediately or be rejected. Skipping.", "WARN")
            return None
        if not is_bull and entry <= bid:
            log(f"  {broker_sym}: entry {entry} <= bid {bid} — Sell Limit would fill immediately or be rejected. Skipping.", "WARN")
            return None

    request = {
        "action":       mt5.TRADE_ACTION_PENDING,
        "symbol":       broker_sym,
        "volume":       lot,
        "type":         order_type,
        "price":        entry,
        "sl":           sl,
        "tp":           tp,
        "magic":        cfg.BRIDGE_ORDER_MAGIC,
        "comment":      cfg.BRIDGE_COMMENT,
        "type_time":    mt5.ORDER_TIME_GTC,   # Good Till Cancelled
        "type_filling": mt5.ORDER_FILLING_IOC,
    }

    result = mt5.order_send(request)

    if result is None or result.retcode != mt5.TRADE_RETCODE_DONE:
        err = mt5.last_error() if result is None else result.comment
        log(f"  Order failed for {broker_sym}: {err}", "ERROR")
        return None

    log(f"  ✓ Order placed — ticket #{result.order} | {broker_sym}")
    return result.order

def cancel_pending_order(ticket):
    """Cancel a pending order by ticket number."""
    if not MT5_AVAILABLE:
        log(f"  [DRY RUN] Would cancel ticket #{ticket}", "DRY")
        return True

    if ticket is None:
        return False

    request = {
        "action": mt5.TRADE_ACTION_REMOVE,
        "order":  ticket,
        "magic":  cfg.BRIDGE_ORDER_MAGIC,
    }

    result = mt5.order_send(request)

    if result is None or result.retcode != mt5.TRADE_RETCODE_DONE:
        err = mt5.last_error() if result is None else result.comment
        log(f"  Cancel failed for ticket #{ticket}: {err}", "WARN")
        return False

    log(f"  ✓ Cancelled ticket #{ticket}")
    return True

def get_open_orders_by_magic():
    """Get all pending orders placed by this bridge (by magic number)."""
    if not MT5_AVAILABLE:
        return []
    orders = mt5.orders_get()
    if orders is None:
        return []
    return [o for o in orders if o.magic == cfg.BRIDGE_ORDER_MAGIC]

def get_open_positions_by_magic():
    """Get all open positions placed by this bridge."""
    if not MT5_AVAILABLE:
        return []
    positions = mt5.positions_get()
    if positions is None:
        return []
    return [p for p in positions if p.magic == cfg.BRIDGE_ORDER_MAGIC]

# ── Bridge state ──────────────────────────────────────────────
# Tracks which MT5 ticket corresponds to which signal sym
# { sym: { ticket: int, entry: float, type: str } }
_active_orders = {}
_state_lock    = threading.Lock()

# Tracks the last event timestamp we've already processed
_last_event_time = 0

def save_state():
    """Persist bridge state to disk so it survives restarts."""
    try:
        with open("bridge_state.json", "w") as f:
            json.dump({
                "orders":         _active_orders,
                "last_event_time": _last_event_time,
            }, f, indent=2)
    except Exception as e:
        log(f"State save failed: {e}", "WARN")

def load_state():
    """Reload bridge state on startup."""
    global _active_orders, _last_event_time
    try:
        with open("bridge_state.json") as f:
            data = json.load(f)
            _active_orders   = data.get("orders", {})
            _last_event_time = data.get("last_event_time", 0)
        log(f"State loaded — {len(_active_orders)} tracked orders, last event: {_last_event_time}")
    except FileNotFoundError:
        log("No saved state — fresh start")
    except Exception as e:
        log(f"State load failed: {e}", "WARN")

# ── Event handlers ────────────────────────────────────────────

def handle_new_signal(event):
    """NEW signal — place a pending limit order."""
    sym   = event["sym"]
    short = event["short"]

    # Fetch full signal details from server
    try:
        sig = _get(f"/api/signals/{urllib.parse.quote(sym, safe='')}")
    except Exception as e:
        log(f"Could not fetch signal for {short}: {e}", "ERROR")
        return

    with _state_lock:
        if sym in _active_orders:
            log(f"{short}: already have an active order (ticket #{_active_orders[sym]['ticket']}) — skipping NEW", "WARN")
            return

    # ── Risk check ────────────────────────────────────────────
    allowed, reason = _rm.check(sym)
    if not allowed:
        log(f"{short}: ORDER BLOCKED — {reason}", "WARN")
        return

    ticket = place_pending_order(sym, sig)
    if ticket:
        _rm.record_trade_placed()
        with _state_lock:
            _active_orders[sym] = {
                "ticket": ticket,
                "entry":  sig["entry"],
                "type":   sig["type"],
                "sym":    sym,
                "short":  short,
            }
            save_state()

def handle_update_signal(event):
    """
    UPDATE signal — swing shifted.
    Cancel old pending order, place new one at updated level.
    """
    sym   = event["sym"]
    short = event["short"]

    log(f"{short}: swing updated — cancelling old order and replacing")

    # Cancel existing order
    with _state_lock:
        existing = _active_orders.get(sym)

    if existing:
        cancelled = cancel_pending_order(existing["ticket"])
        if cancelled:
            try:
                _post("/api/signals/mark_cancelled", {"sym": sym})
            except Exception:
                pass
        with _state_lock:
            _active_orders.pop(sym, None)
            save_state()
    else:
        log(f"  {short}: no tracked order to cancel — placing fresh", "INFO")

    # Fetch updated signal and place new order
    try:
        sig = _get(f"/api/signals/{urllib.parse.quote(sym, safe='')}")
    except Exception as e:
        log(f"  Could not fetch updated signal for {short}: {e}", "ERROR")
        return

    # ── Risk check for replacement order ─────────────────────
    allowed, reason = _rm.check(sym)
    if not allowed:
        log(f"{short}: REPLACEMENT BLOCKED — {reason}", "WARN")
        return

    ticket = place_pending_order(sym, sig)
    if ticket:
        _rm.record_trade_placed()
        with _state_lock:
            _active_orders[sym] = {
                "ticket": ticket,
                "entry":  sig["entry"],
                "type":   sig["type"],
                "sym":    sym,
                "short":  short,
            }
            save_state()

def handle_invalid_signal(event):
    """
    INVALID signal — swing broken, structure gone.
    Cancel the pending order and wait for a new setup.
    """
    sym   = event["sym"]
    short = event["short"]

    log(f"{short}: signal invalid — cancelling pending order")

    with _state_lock:
        existing = _active_orders.get(sym)

    if existing:
        cancel_pending_order(existing["ticket"])
        try:
            _post("/api/signals/mark_cancelled", {"sym": sym})
        except Exception:
            pass
        with _state_lock:
            _active_orders.pop(sym, None)
            save_state()
    else:
        log(f"  {short}: no tracked order to cancel", "INFO")

# ── Fill detection ────────────────────────────────────────────

def check_for_fills():
    """
    Scan MT5 for orders that have transitioned from pending to filled.
    If a bridge order is no longer in the pending orders list but IS
    in open positions, it has filled. Notify the server.
    """
    with _state_lock:
        tracked = dict(_active_orders)

    if not tracked:
        return

    open_orders   = {o.ticket for o in get_open_orders_by_magic()}
    open_positions = {p.ticket for p in get_open_positions_by_magic()}

    for sym, order_info in tracked.items():
        ticket = order_info["ticket"]
        short  = order_info["short"]

        if ticket in open_orders:
            continue   # still pending, nothing to do

        if ticket in open_positions or ticket == 999999:
            # Filled — MT5 now owns this trade
            log(f"✓ {short} order #{ticket} FILLED — MT5 now managing trade")
            try:
                _post("/api/signals/mark_filled", {"sym": sym})
            except Exception as e:
                log(f"  Could not notify server of fill for {short}: {e}", "WARN")
            with _state_lock:
                _active_orders.pop(sym, None)
                save_state()

        else:
            # Order is gone and not in positions — was cancelled externally
            # Re-place immediately using current signal from server
            log(f"  {short} order #{ticket} disappeared — re-placing", "WARN")
            try:
                _post("/api/signals/mark_cancelled", {"sym": sym})
            except Exception:
                pass
            with _state_lock:
                _active_orders.pop(sym, None)
                save_state()

            # Fetch current signal and re-place
            try:
                sig = _get(f"/api/signals/{urllib.parse.quote(sym, safe='')}")
                if sig and sig.get("status") not in ("filled", "cancelled", "invalid"):
                    allowed, reason = _rm.check(sym)
                    if allowed:
                        new_ticket = place_pending_order(sym, sig)
                        if new_ticket:
                            _rm.record_trade_placed()
                            with _state_lock:
                                _active_orders[sym] = {
                                    "ticket": new_ticket,
                                    "entry":  sig["entry"],
                                    "type":   sig["type"],
                                    "sym":    sym,
                                    "short":  short,
                                }
                                save_state()
                    else:
                        log(f"  {short}: re-place blocked — {reason}", "WARN")
            except Exception as e:
                log(f"  {short}: re-place failed — {e}", "ERROR")

# ── Main poll loop ────────────────────────────────────────────

def poll_events():
    """
    Poll /api/signals/events and process any new events since last poll.
    """
    global _last_event_time

    try:
        data   = _get("/api/signals/events?limit=50")
        events = data.get("events", [])
    except Exception as e:
        log(f"Could not reach server: {e}", "WARN")
        return

    # Events come newest-first. Process in chronological order.
    new_events = [e for e in events if e["time"] > _last_event_time]
    new_events.reverse()   # oldest first

    if not new_events:
        return

    log(f"Processing {len(new_events)} new event(s)")

    for event in new_events:
        etype = event["type"]
        short = event["short"]

        log(f"  → {etype} | {short} | {event.get('detail','')}")

        try:
            if etype == "NEW":
                handle_new_signal(event)
            elif etype == "UPDATE":
                handle_update_signal(event)
            elif etype == "INVALID":
                handle_invalid_signal(event)
            elif etype in ("AT_ZONE", "FILL", "CANCEL"):
                pass   # informational only — no bridge action needed
        except Exception as e:
            log(f"  Error handling {etype} for {short}: {e}", "ERROR")

        _last_event_time = max(_last_event_time, event["time"])

    save_state()

def write_status():
    """Write bridge status to bot_status.json for the server /api/bot/status endpoint."""
    with _state_lock:
        orders = dict(_active_orders)

    open_positions = get_open_positions_by_magic()

    status = {
        "running":        True,
        "timestamp":      int(time.time() * 1000),
        "timeStr":        datetime.now(timezone.utc).strftime("%H:%M:%S UTC"),
        "pendingOrders":  len(orders),
        "openPositions":  len(open_positions),
        "riskPerTrade":   cfg.RISK_PER_TRADE,
        "accountBalance": cfg.ACCOUNT_BALANCE,
        "tracked_orders": [
            {"sym": v["sym"], "short": v["short"], "ticket": v["ticket"],
             "entry": v["entry"], "type": v["type"]}
            for v in orders.values()
        ],
        "open_positions": [
            {"ticket": p.ticket, "symbol": p.symbol, "type": "buy" if p.type==0 else "sell",
             "volume": p.volume, "price_open": p.price_open, "profit": round(p.profit, 2)}
            for p in open_positions
        ],
    }

    try:
        with open(cfg.BOT_STATUS_FILE, "w") as f:
            json.dump(status, f, indent=2)
    except Exception as e:
        log(f"Status write failed: {e}", "WARN")

# ── Entry point ───────────────────────────────────────────────

def main():
    log("═" * 60)
    log("  MOTION MT5 Bridge starting")
    log(f"  Risk per trade:   ${cfg.RISK_PER_TRADE:,}")
    log(f"  Account balance:  ${cfg.ACCOUNT_BALANCE:,}")
    log(f"  Max daily loss:   ${cfg.MAX_DAILY_LOSS:,}")
    log(f"  Max drawdown:     ${cfg.MAX_TOTAL_DRAWDOWN:,}")
    log(f"  Magic number:     {cfg.BRIDGE_ORDER_MAGIC}")
    log(f"  Poll interval:    {cfg.BRIDGE_POLL_INTERVAL}s")
    log(f"  Mode:             {'LIVE MT5' if MT5_AVAILABLE else 'DRY RUN'}")
    log("═" * 60)

    # Load persisted state
    load_state()

    # Connect to MT5
    if not mt5_connect():
        log("Failed to connect to MT5 — check terminal is open and logged in", "ERROR")
        if MT5_AVAILABLE:
            return

    # Verify server is reachable
    try:
        health = _get("/api/health")
        log(f"Server OK — {health.get('signals',0)} active signals, {health.get('pairs',0)} pairs")
    except Exception as e:
        log(f"Cannot reach Motion server at {cfg.SERVER_URL}: {e}", "ERROR")
        log("Start server.py first, then run this bridge", "ERROR")
        return

    log(f"Bridge running — polling every {cfg.BRIDGE_POLL_INTERVAL}s\n")

    loop_count = 0
    while True:
        try:
            poll_events()
            check_for_fills()

            # Write status every 5 loops (~75s)
            if loop_count % 5 == 0:
                write_status()

            loop_count += 1

        except KeyboardInterrupt:
            log("Bridge stopped by user")
            write_status()
            if MT5_AVAILABLE:
                mt5.shutdown()
            break
        except Exception as e:
            log(f"Unexpected error: {e}", "ERROR")

        time.sleep(cfg.BRIDGE_POLL_INTERVAL)

if __name__ == "__main__":
    main()