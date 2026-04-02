# ═══════════════════════════════════════════════════════════════
# MOTION CONFIG — shared by server.py, mt5_bridge.py, risk_manager.py
# Edit this file to change account sizing, risk limits, and settings.
# ═══════════════════════════════════════════════════════════════

# ── Account sizing ────────────────────────────────────────────
# Set this to match your current funded account size
ACCOUNT_BALANCE      = 500_000   # USD — your prop firm account size

# Risk per trade in USD
# $500K account  → $2,000  (0.4% per trade)
# $100K account  → $750    (0.75% per trade)
# $50K account   → $400    (0.8% per trade)
# Forward test   → $200    (use small size to validate live signals)
RISK_PER_TRADE       = 2_000     # USD per trade

# ── Prop firm risk limits ─────────────────────────────────────
MAX_DAILY_LOSS       = 20_000    # USD — stop trading for the day if hit
MAX_TOTAL_DRAWDOWN   = 30_000    # USD — account blown if balance drops this far from peak
PROFIT_TARGET        = 45_000    # USD — notify when this profit is reached

# ── Position sizing ───────────────────────────────────────────
MAX_CONCURRENT_TRADES = 9        # max open trades at once (one per pair)
MAX_DAILY_TRADES      = 18       # max trades placed in a single day (2 per pair max)

# ── Signal engine ─────────────────────────────────────────────
SIGNAL_PAIRS_TF      = "1h"      # timeframe the signal engine scans
SIGNAL_FIB_LEVEL     = 0.618     # entry fib level
SIGNAL_PIVOT_N       = 3         # pivot detection sensitivity
SIGNAL_SWING_WIN     = 200       # candles to look back for swing
SIGNAL_MIN_SWING_PCT = 0.003     # minimum swing size (0.3%)
SIGNAL_ZONE_TOLERANCE= 0.002     # 0.2% — "at zone" threshold

# ── MT5 connection ────────────────────────────────────────────
MT5_LOGIN            = 266792        # your MT5 account number (integer)
MT5_PASSWORD         = "Oseabure03?"        # your MT5 account password
MT5_SERVER           = "FusionMarkets-Demo"        # your broker server name (e.g. "Axi-Server")
MT5_PATH             = ""        # path to MT5 terminal — leave "" for auto-detect
                                 # Windows example: "C:/Program Files/MetaTrader 5/terminal64.exe"

# ── Bridge behavior ───────────────────────────────────────────
BRIDGE_POLL_INTERVAL = 15        # seconds between event polls
BRIDGE_ORDER_MAGIC   = 20250101  # magic number stamped on all bridge orders
BRIDGE_COMMENT       = "MOTION"  # comment on MT5 orders

# ── Forex symbol mapping (MT5 broker symbol names) ───────────
# Some brokers append suffixes like "m" or use different formats.
# Edit these to match exactly what your broker shows in MT5.
MT5_SYMBOL_MAP = {
    "XAU-USD":  "XAUUSD",
    "GBPJPY=X": "GBPJPY",
    "EURCHF=X": "EURCHF",
    "GBPCHF=X": "GBPCHF",
    "USDCAD=X": "USDCAD",
    "CADCHF=X": "CADCHF",
    "AUDUSD=X": "AUDUSD",
    "EURGBP=X": "EURGBP",
    "AUDCHF=X": "AUDCHF",
}

# ── Server ────────────────────────────────────────────────────
SERVER_HOST          = "localhost"
SERVER_PORT          = 5000
SERVER_URL           = f"http://{SERVER_HOST}:{SERVER_PORT}"

# Bot status file (read by /api/bot/status endpoint)
BOT_STATUS_FILE      = "bot_status.json"

# ── Binance API (optional — only for account/order endpoints) ─
API_KEY              = ""
API_SECRET           = ""
TESTNET              = True